"""Owns background work for the web app: the file queue, live cameras and the describer."""
from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import licensing
from .live import CameraWorker
from .pipeline.describe import Describer
from .pipeline.runner import process_file

log = logging.getLogger(__name__)


class Manager:
    def __init__(self, cfg: dict, db):
        self.cfg, self.db = cfg, db
        self.pool = ThreadPoolExecutor(max_workers=max(1, int(cfg["workers"])), thread_name_prefix="file")
        self.cameras: dict[int, CameraWorker] = {}
        self.stops: dict[int, threading.Event] = {}
        self.describer = Describer(cfg, db)
        self._lock = threading.Lock()
        from .incident.store import IncidentStore

        self.incidents = IncidentStore(db)
        self.inc_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="incident")
        self.inc_stops: dict[int, threading.Event] = {}
        self.licence = licensing.load(cfg)

    def reload_licence(self) -> dict:
        self.licence = licensing.load(self.cfg)
        return self.licence

    def camera_limit_message(self) -> str:
        n = self.licence["live_cameras"]
        return (f"Your licence ({self.licence['edition']}) allows {n} live camera{'s' if n != 1 else ''} at a time. "
                f"Stop another camera, or add cameras to your licence: {licensing.CONTACT}.")

    def start(self):
        self.describer.start()
        for cam in self.cfg.get("cameras") or []:
            sid = self.db.upsert_source("camera", cam["name"], cam["url"])
            self.db.update_source(sid, enabled=1)
        for s in self.db.list_sources():
            if s["kind"] == "camera" and s["enabled"]:
                self.start_camera(s["id"])
            elif s["kind"] == "file" and s["status"] in ("queued", "processing"):
                self.submit_file(s["id"])  # resume work interrupted by a restart
        for inc in self.incidents.list():
            if inc["status"] == "analysing":
                self.incidents.update(inc["id"], status="new", message="Interrupted by a restart: analyse again")

    def shutdown(self):
        for ev in self.stops.values():
            ev.set()
        for w in list(self.cameras.values()):
            w.stop(wait=2)
        self.describer.stop()
        for ev in self.inc_stops.values():
            ev.set()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.inc_pool.shutdown(wait=False, cancel_futures=True)

    # -- incidents -----------------------------------------------------------
    def analyse_incident(self, iid: int) -> bool:
        from .incident.analyze import IncidentAnalyzer

        with self._lock:
            ev = self.inc_stops.get(iid)
            if ev is not None and not ev.is_set():
                return False
            ev = self.inc_stops[iid] = threading.Event()
        self.incidents.update(iid, status="analysing", progress=0, message="Queued")

        def job():
            try:
                IncidentAnalyzer(self.cfg, self.db, self.incidents, iid, self.describer, ev).run()
            finally:
                with self._lock:
                    if self.inc_stops.get(iid) is ev:
                        del self.inc_stops[iid]

        self.inc_pool.submit(job)
        return True

    def stop_incident(self, iid: int):
        ev = self.inc_stops.get(iid)
        if ev:
            ev.set()

    # -- files ---------------------------------------------------------------
    def add_file(self, path: str | Path, force: bool = False) -> int:
        path = str(Path(path).resolve())
        sid = self.db.upsert_source("file", Path(path).name, path)
        src = self.db.get_source(sid)
        if force or src["status"] not in ("done", "processing"):
            self.submit_file(sid)
        return sid

    def scan_folder(self, folder: str | Path) -> list[int]:
        folder = Path(folder).expanduser()
        exts = set(self.cfg["video_extensions"])
        files = sorted(p for p in folder.rglob("*") if p.is_file() and p.suffix.lower() in exts)
        return [self.add_file(p) for p in files]

    def submit_file(self, sid: int):
        with self._lock:
            ev = self.stops.get(sid)
            if ev is not None and not ev.is_set():
                return  # already queued or running
            ev = self.stops[sid] = threading.Event()
        self.db.update_source(sid, status="queued", progress=0, error=None)

        def job():
            try:
                if not ev.is_set():
                    process_file(self.cfg, self.db, sid, stop=ev)
                    self.describer.poke()
            finally:
                with self._lock:
                    if self.stops.get(sid) is ev:
                        del self.stops[sid]

        self.pool.submit(job)

    def stop_file(self, sid: int):
        ev = self.stops.get(sid)
        if ev:
            ev.set()
            self.db.update_source(sid, status="stopped")

    # -- cameras -------------------------------------------------------------
    def add_camera(self, name: str, url: str) -> int:
        existing = self.db.one("SELECT id FROM sources WHERE kind='camera' AND location=?", (url,))
        if len(self.cameras) >= self.licence["live_cameras"] and not (existing and existing["id"] in self.cameras):
            raise ValueError(self.camera_limit_message())
        sid = self.db.upsert_source("camera", name, url)
        self.db.update_source(sid, enabled=1, name=name)
        self.start_camera(sid)
        return sid

    def start_camera(self, sid: int) -> bool:
        """Start a camera unless the licence's live-camera limit is reached. Returns True if it runs."""
        with self._lock:
            if sid in self.cameras:
                return True
            if len(self.cameras) >= self.licence["live_cameras"]:
                over = True
            else:
                over = False
                w = self.cameras[sid] = CameraWorker(self.cfg, self.db, sid)
        if over:
            self.db.update_source(sid, enabled=0, status="stopped", error=self.camera_limit_message())
            return False
        w.start()
        return True

    def stop_camera(self, sid: int, disable: bool = True, wait: bool = False):
        with self._lock:
            w = self.cameras.pop(sid, None)
        if w:
            if wait:  # needed before deleting the source: the worker saves its last events on stop
                w.stop()
            else:
                threading.Thread(target=w.stop, daemon=True).start()
        if disable:
            self.db.update_source(sid, enabled=0, status="stopped")

    def remove_source(self, sid: int):
        src = self.db.get_source(sid)
        if not src:
            return
        if src["kind"] == "camera":
            self.stop_camera(sid, wait=True)
        else:
            self.stop_file(sid)
        self.db.delete_source(sid)
        import shutil

        shutil.rmtree(Path(self.cfg["data_dir"]) / "thumbs" / str(sid), ignore_errors=True)
