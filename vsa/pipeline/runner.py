"""Per-source analysis: motion gate -> object tracking -> plate OCR -> events in the database."""
from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from .decode import iter_file_frames, open_capture, probe
from .motion import MotionEvent, MotionSegmenter

log = logging.getLogger(__name__)

VEHICLES = {"car", "truck", "bus", "motorcycle"}


@dataclass
class Track:
    track_id: int
    label: str
    first: float
    last: float
    hits: int = 0
    best_conf: float = 0.0
    best_area: int = 0
    best_crop: np.ndarray | None = field(default=None, repr=False)
    plate: tuple[str, float] | None = None
    ocr_attempts: int = 0
    last_ocr: float = -1e9
    best_ocr_area: int = 0
    face_emb: np.ndarray | None = field(default=None, repr=False)
    face_crop: np.ndarray | None = field(default=None, repr=False)
    face_quality: float = 0.0
    face_attempts: int = 0
    last_face: float = -1e9
    best_face_area: int = 0


def _crop(frame: np.ndarray, box, pad: float = 0.08) -> np.ndarray:
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = box
    px, py = int((x2 - x1) * pad), int((y2 - y1) * pad)
    x1, y1 = max(0, x1 - px), max(0, y1 - py)
    x2, y2 = min(w, x2 + px), min(h, y2 + py)
    return frame[y1:y2, x1:x2].copy()


def _fit(img: np.ndarray, max_w: int) -> np.ndarray:
    h, w = img.shape[:2]
    if w <= max_w:
        return img
    return cv2.resize(img, (max_w, int(h * max_w / w)), interpolation=cv2.INTER_AREA)


class SourceAnalyzer:
    """Analyses one video or stream. Call step() per sampled frame, then finish()."""

    def __init__(self, cfg: dict, db, source_id: int, base_time: float = 0.0, detector=None, reader=None,
                 faces=None, gallery=None):
        self.cfg, self.db, self.source_id = cfg, db, source_id
        self.base_time = base_time  # wall clock = base_time + t
        m = cfg["motion"]
        self.motion = MotionSegmenter(m["min_area_ratio"], m["gap_seconds"], m["min_duration"], m["warmup_seconds"],
                                      m.get("max_event_seconds", 60.0))
        self.detector = detector
        self.reader = reader
        self.tracks: dict[int, Track] = {}
        self.thumb_dir = Path(cfg["data_dir"]) / "thumbs" / str(source_id)
        self.thumb_dir.mkdir(parents=True, exist_ok=True)
        self._n = 0
        dc = cfg["detect"]
        self.min_frames = int(dc["min_frames"])
        self.track_timeout = float(dc["track_timeout"])
        oc = cfg["ocr"]
        self.ocr_on = bool(oc["enabled"]) and reader is not None
        self.ocr_min_conf = float(oc["min_conf"])
        self.ocr_max = int(oc["max_attempts"])
        self.scene_text = bool(oc.get("scene_text")) and reader is not None
        self.describe_on = bool(cfg["describe"].get("enabled", True))
        fc = cfg["faces"]
        self.faces, self.gallery = faces, gallery
        self.faces_on = bool(fc["enabled"]) and faces is not None and gallery is not None
        self.face_min_px = int(fc["min_face_px"])
        self.face_max = int(fc["max_attempts"])
        self.counts = {"motion": 0, "object": 0, "plate": 0, "face": 0}

    # -- helpers -------------------------------------------------------------
    def _save_thumb(self, img: np.ndarray, kind: str, max_w: int) -> str:
        self._n += 1
        name = f"{kind}_{int(time.time() * 1000)}_{self._n}.jpg"
        cv2.imwrite(str(self.thumb_dir / name), _fit(img, max_w), [cv2.IMWRITE_JPEG_QUALITY, 82])
        return f"{self.source_id}/{name}"

    def _wall(self, t: float) -> float:
        return self.base_time + t

    # -- per frame -----------------------------------------------------------
    def step(self, ts: float, frame: np.ndarray) -> None:
        _moving, _ratio, finished = self.motion.update(frame, ts)
        if finished:
            self._save_motion(finished)
        if self.motion.active and self.detector is not None:
            for det in self.detector.track(frame):
                if det.track_id is None:
                    continue
                self._update_track(det, ts, frame)
        self._close_stale(ts)

    def _update_track(self, det, ts: float, frame: np.ndarray) -> None:
        tr = self.tracks.get(det.track_id)
        if tr is None:
            tr = self.tracks[det.track_id] = Track(det.track_id, det.label, ts, ts)
        tr.last = ts
        tr.hits += 1
        x1, y1, x2, y2 = det.box
        area = max(0, x2 - x1) * max(0, y2 - y1)
        # best thumbnail: biggest, reasonably confident view
        if area * det.conf > tr.best_area * max(tr.best_conf, 0.01) or tr.best_crop is None:
            tr.best_area, tr.best_conf = area, max(tr.best_conf, det.conf)
            tr.best_crop = _crop(frame, det.box)
        tr.best_conf = max(tr.best_conf, det.conf)
        if (self.ocr_on and tr.label in VEHICLES and tr.ocr_attempts < self.ocr_max
                and ts - tr.last_ocr >= 1.0 and area > tr.best_ocr_area * 1.1 and (x2 - x1) >= 60):
            tr.ocr_attempts += 1
            tr.last_ocr = ts
            tr.best_ocr_area = area
            try:
                read = self.reader.best_plate(_crop(frame, det.box, pad=0.02), self.ocr_min_conf)
            except Exception as e:
                log.warning("OCR failed: %s", e)
                read = None
            if read and (tr.plate is None or read[1] > tr.plate[1]):
                tr.plate = read
        if (self.faces_on and tr.label == "person" and tr.face_attempts < self.face_max
                and ts - tr.last_face >= 0.5 and area > tr.best_face_area * 1.1):
            tr.face_attempts += 1
            tr.last_face = ts
            tr.best_face_area = area
            self._try_face(tr, frame, det.box)

    def _try_face(self, tr: Track, frame: np.ndarray, box) -> None:
        x1, y1, x2, y2 = box
        head = _crop(frame, (x1, y1, x2, y1 + int((y2 - y1) * 0.6)), pad=0.1)  # upper body
        if head.size == 0:
            return
        scale = 1.0
        if head.shape[1] < 200:  # small people: upscale so the detector can find the face
            scale = 200 / head.shape[1]
            head = cv2.resize(head, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
        try:
            hit = self.faces.best_face(head, int(self.face_min_px * scale))
            if hit is None:
                return
            row, crop, quality = hit
            if quality > tr.face_quality:
                tr.face_emb = self.faces.embed(head, row)
                tr.face_crop, tr.face_quality = crop, quality
        except Exception as e:
            log.warning("face step failed: %s", e)

    def _close_stale(self, ts: float) -> None:
        for tid in [t for t, tr in self.tracks.items() if ts - tr.last > self.track_timeout]:
            self._save_track(self.tracks.pop(tid))

    # -- saving --------------------------------------------------------------
    def _save_motion(self, ev: MotionEvent) -> None:
        thumb = self._save_thumb(ev.peak_frame, "motion", 960) if ev.peak_frame is not None else None
        eid = self.db.add_event(
            source_id=self.source_id, type="motion", label="motion", t_start=ev.start, t_end=ev.end,
            wall_start=self._wall(ev.start), confidence=round(ev.peak_ratio, 4), thumb=thumb,
            desc_status="pending" if (self.describe_on and thumb) else None,
            extra={"peak_t": ev.peak_ts},
        )
        self.counts["motion"] += 1
        if self.scene_text and ev.peak_frame is not None:
            try:
                reads = self.reader.read(ev.peak_frame, min_conf=self.ocr_min_conf)
            except Exception as e:
                log.warning("scene OCR failed: %s", e)
                reads = []
            text = " ".join(t for t, _ in reads)
            if text:
                self.db.add_event(
                    source_id=self.source_id, type="text", label="text", t_start=ev.peak_ts, t_end=ev.peak_ts,
                    wall_start=self._wall(ev.peak_ts), confidence=max(c for _, c in reads), text=text,
                    thumb=thumb, extra={"motion_event": eid},
                )

    def _save_track(self, tr: Track) -> None:
        if tr.hits < self.min_frames:
            return
        thumb = self._save_thumb(tr.best_crop, tr.label, 320) if tr.best_crop is not None else None
        self.db.add_event(
            source_id=self.source_id, type="object", label=tr.label, t_start=tr.first, t_end=tr.last,
            wall_start=self._wall(tr.first), confidence=round(tr.best_conf, 3), track_id=tr.track_id,
            text=tr.plate[0] if tr.plate else None, thumb=thumb, extra={"hits": tr.hits},
        )
        self.counts["object"] += 1
        if tr.plate:
            self.db.add_event(
                source_id=self.source_id, type="plate", label="plate", t_start=tr.first, t_end=tr.last,
                wall_start=self._wall(tr.first), confidence=round(tr.plate[1], 3), track_id=tr.track_id,
                text=tr.plate[0], thumb=thumb, extra={"vehicle": tr.label},
            )
            self.counts["plate"] += 1
        if tr.face_emb is not None:
            fthumb = self._save_thumb(tr.face_crop, "face", 200)
            ident, name, sim = self.gallery.match(tr.face_emb, fthumb)
            self.db.add_event(
                source_id=self.source_id, type="face", label=name, t_start=tr.first, t_end=tr.last,
                wall_start=self._wall(tr.first), confidence=round(sim, 3), track_id=tr.track_id,
                text=name, thumb=fthumb, extra={"identity_id": ident, "person_thumb": thumb},
            )
            self.counts["face"] += 1

    def flush(self, now: float) -> None:
        """Close tracks that went quiet (live streams call this when no motion)."""
        self._close_stale(now)

    def finish(self) -> None:
        ev = self.motion.finish()
        if ev:
            self._save_motion(ev)
        for tr in list(self.tracks.values()):
            self._save_track(tr)
        self.tracks.clear()


def make_models(cfg: dict, db) -> dict:
    """Create the detector (one per source) and the shared OCR / face models."""
    from .detect import Detector

    models_dir = Path(cfg["data_dir"]) / "models"
    m = {"detector": Detector(cfg, models_dir), "reader": None, "faces": None, "gallery": None}
    if cfg["ocr"]["enabled"]:
        try:
            from .ocr import TextReader

            m["reader"] = TextReader.shared(cfg["ocr"]["languages"], models_dir)
        except Exception as e:  # keep going without plates rather than failing the video
            log.error("OCR unavailable, plates will be skipped: %s", e)
    if cfg["faces"]["enabled"]:
        try:
            from .faces import FaceEngine, Gallery

            m["faces"] = FaceEngine.shared(models_dir)
            m["gallery"] = Gallery(db, cfg["faces"]["match_threshold"], cfg["faces"]["cluster_unknowns"])
        except Exception as e:
            log.error("face recognition unavailable: %s", e)
    return m


def process_file(cfg: dict, db, source_id: int, stop: threading.Event | None = None,
                 models: dict | None = None, progress_every: float = 1.0) -> dict:
    """Analyse a recorded video file start to finish, updating source status/progress."""
    src = db.get_source(source_id)
    path = src["location"]
    if not os.path.exists(path):
        db.update_source(source_id, status="error", error="File not found")
        return {}
    cap = open_capture(path)
    if not cap.isOpened():
        db.update_source(source_id, status="error", error="Could not open video (unsupported format?)")
        return {}
    info = probe(cap)
    # mtime is usually when recording finished: estimate the start time from it
    base_time = os.path.getmtime(path) - info.duration
    db.clear_events(source_id)
    db.update_source(source_id, status="processing", progress=0, error=None, fps=info.fps,
                     duration=info.duration, width=info.width, height=info.height, base_time=base_time)
    models = models or make_models(cfg, db)
    an = SourceAnalyzer(cfg, db, source_id, base_time=base_time, **models)
    last_report, t0 = 0.0, time.time()
    try:
        for idx, ts, frame in iter_file_frames(cap, info, cfg["sample_fps"], stop):
            an.step(ts, frame)
            if time.time() - last_report > progress_every and info.frames:
                db.update_source(source_id, progress=min(0.999, idx / info.frames))
                last_report = time.time()
        an.finish()
    except Exception as e:
        log.exception("processing failed: %s", path)
        db.update_source(source_id, status="error", error=str(e)[:500])
        return an.counts
    finally:
        cap.release()
    if stop is not None and stop.is_set():
        db.update_source(source_id, status="stopped")
    else:
        try:
            from .decode import ensure_proxy

            ensure_proxy(cfg["data_dir"], src)  # browser-playable copy for AVI/MKV etc.
        except Exception as e:
            log.warning("playback copy failed for %s: %s", path, e)
        db.update_source(source_id, status="done", progress=1.0)
    log.info("%s: %s in %.1fs", Path(path).name, an.counts, time.time() - t0)
    return an.counts
