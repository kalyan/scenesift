"""Live camera workers: one grabber thread keeps the newest frame, one analyser thread
processes it at sample_fps. Reconnects with back-off when the stream drops.

A local video file can be used as a "camera" for testing: it is played at real-time speed
and loops when it ends.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

import cv2

from .pipeline.decode import open_capture, probe
from .pipeline.runner import SourceAnalyzer, make_models

log = logging.getLogger(__name__)


class CameraWorker:
    def __init__(self, cfg: dict, db, source_id: int):
        self.cfg, self.db, self.source_id = cfg, db, source_id
        src = db.get_source(source_id)
        self.url = src["location"]
        self.is_file = os.path.exists(self.url)
        self.stop_event = threading.Event()
        self._frame = None
        self._frame_ts = 0.0
        self._lock = threading.Lock()
        self._threads: list[threading.Thread] = []
        self.snapshot = Path(cfg["data_dir"]) / "snapshots" / f"{source_id}.jpg"
        self.connected = False

    # -- grabbing ------------------------------------------------------------
    def _grab_loop(self):
        backoff = 2.0
        while not self.stop_event.is_set():
            self.db.update_source(self.source_id, status="connecting")
            cap = open_capture(self.url)
            if not cap.isOpened():
                self.connected = False
                self.db.update_source(self.source_id, status="reconnecting",
                                      error=f"Cannot open stream; retrying in {int(backoff)}s")
                self.stop_event.wait(backoff)
                backoff = min(backoff * 2, 30)
                continue
            info = probe(cap)
            self.db.update_source(self.source_id, status="live", error=None, fps=info.fps,
                                  width=info.width, height=info.height)
            self.connected, backoff = True, 2.0
            frame_gap = 1.0 / info.fps if self.is_file else 0.0
            fails = 0
            while not self.stop_event.is_set():
                t0 = time.time()
                ok, frame = cap.read()
                if not ok:
                    fails += 1
                    if fails > 25 or self.is_file:  # file ended -> loop; stream dead -> reconnect
                        break
                    time.sleep(0.05)
                    continue
                fails = 0
                with self._lock:
                    self._frame, self._frame_ts = frame, time.time()
                if frame_gap:
                    time.sleep(max(0.0, frame_gap - (time.time() - t0)))
            cap.release()
            self.connected = False
            if not self.stop_event.is_set() and not self.is_file:
                self.db.update_source(self.source_id, status="reconnecting", error="Stream dropped; reconnecting")
                self.stop_event.wait(backoff)

    # -- analysing -----------------------------------------------------------
    def _analyse_loop(self):
        try:
            models = make_models(self.cfg, self.db)
        except Exception as e:
            log.exception("model load failed")
            self.db.update_source(self.source_id, status="error", error=f"Model load failed: {e}")
            return
        an = SourceAnalyzer(self.cfg, self.db, self.source_id, base_time=0.0, **models)
        period = 1.0 / max(self.cfg["sample_fps"], 0.1)
        last_ts, last_snap = 0.0, 0.0
        while not self.stop_event.is_set():
            t0 = time.time()
            with self._lock:
                frame, fts = self._frame, self._frame_ts
            if frame is not None and fts > last_ts:
                last_ts = fts
                try:
                    an.step(fts, frame)
                except Exception:
                    log.exception("live analysis step failed")
                if t0 - last_snap > 2.0:
                    cv2.imwrite(str(self.snapshot), frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
                    last_snap = t0
            else:
                an.flush(time.time())
            self.stop_event.wait(max(0.0, period - (time.time() - t0)))
        try:
            an.finish()
        except Exception as e:  # source removed while stopping
            log.warning("camera %s: final events not saved: %s", self.source_id, e)

    def start(self):
        for target, name in ((self._grab_loop, "grab"), (self._analyse_loop, "analyse")):
            t = threading.Thread(target=target, name=f"cam{self.source_id}-{name}", daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self, wait: float = 5.0):
        self.stop_event.set()
        for t in self._threads:
            t.join(timeout=wait)
        self.db.update_source(self.source_id, status="stopped")
