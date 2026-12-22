"""Local face recognition (opt-in): OpenCV YuNet face detector + SFace embeddings.

Faces are only ever matched against identities stored in this app's own database:
  * known people the user enrols with photos, and
  * "Unknown #N" groups created automatically for faces that match nobody.
Nothing is looked up online. Turn on with `faces.enabled: true` in config.yaml.
"""
from __future__ import annotations

import logging
import threading
import urllib.request
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger(__name__)

MODELS = {
    "detector": ("face_detection_yunet_2023mar.onnx",
                 "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx"),
    "recognizer": ("face_recognition_sface_2021dec.onnx",
                   "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_recognition_sface/face_recognition_sface_2021dec.onnx"),
}


def _ensure_model(models_dir: Path, key: str) -> Path:
    name, url = MODELS[key]
    path = models_dir / name
    if not path.exists() or path.stat().st_size < 100_000:
        log.info("downloading face model %s", name)
        tmp = path.with_suffix(".part")
        urllib.request.urlretrieve(url, tmp)
        if tmp.stat().st_size < 100_000:
            tmp.unlink()
            raise RuntimeError(f"download of {name} failed")
        tmp.replace(path)
    return path


class FaceEngine:
    """Detect faces and compute 128-d embeddings. Thread-safe (one lock)."""

    _instance = None
    _init_lock = threading.Lock()

    def __init__(self, models_dir: str | Path, score_threshold: float = 0.8):
        models_dir = Path(models_dir)
        self.detector = cv2.FaceDetectorYN.create(
            str(_ensure_model(models_dir, "detector")), "", (320, 320), score_threshold, 0.3, 50)
        self.recognizer = cv2.FaceRecognizerSF.create(str(_ensure_model(models_dir, "recognizer")), "")
        self.lock = threading.Lock()

    @classmethod
    def shared(cls, models_dir) -> "FaceEngine":
        with cls._init_lock:
            if cls._instance is None:
                cls._instance = cls(models_dir)
            return cls._instance

    def detect(self, img: np.ndarray) -> np.ndarray:
        """Return Nx15 rows: x, y, w, h, 5 landmark pairs, score (sorted best first)."""
        if img is None or img.size == 0:
            return np.zeros((0, 15), np.float32)
        h, w = img.shape[:2]
        with self.lock:
            self.detector.setInputSize((w, h))
            _, faces = self.detector.detect(img)
        if faces is None:
            return np.zeros((0, 15), np.float32)
        return faces[np.argsort(-faces[:, 14] * faces[:, 2] * faces[:, 3])]

    def embed(self, img: np.ndarray, face_row: np.ndarray) -> np.ndarray:
        with self.lock:
            aligned = self.recognizer.alignCrop(img, face_row)
            feat = self.recognizer.feature(aligned).flatten().astype(np.float32)
        return feat / (np.linalg.norm(feat) + 1e-9)

    def best_face(self, img: np.ndarray, min_px: int) -> tuple[np.ndarray, np.ndarray, float] | None:
        """Largest confident face in img: (face_row, face_crop, quality) or None."""
        faces = self.detect(img)
        if len(faces) == 0:
            return None
        f = faces[0]
        if min(f[2], f[3]) < min_px:
            return None
        x, y, w, h = (int(v) for v in f[:4])
        pad = int(0.25 * max(w, h))
        H, W = img.shape[:2]
        crop = img[max(0, y - pad):min(H, y + h + pad), max(0, x - pad):min(W, x + w + pad)].copy()
        return f, crop, float(f[14]) * w * h


class Gallery:
    """Matches embeddings to identities held in the database."""

    _lock = threading.Lock()  # one matcher at a time, so unknown groups are not duplicated

    def __init__(self, db, threshold: float = 0.363, cluster_unknowns: bool = True):
        self.db = db
        self.threshold = threshold
        self.cluster_unknowns = cluster_unknowns

    def _best(self, emb: np.ndarray, kind: str) -> tuple[int | None, float]:
        rows = self.db.face_embeddings(kind)
        if not rows:
            return None, -1.0
        ids = np.array([r[0] for r in rows])
        mat = np.stack([r[1] for r in rows])
        sims = mat @ emb
        best_per: dict[int, float] = {}
        for i, s in zip(ids, sims):
            if s > best_per.get(int(i), -1.0):
                best_per[int(i)] = float(s)
        ident, sim = max(best_per.items(), key=lambda kv: kv[1])
        return ident, sim

    def match(self, emb: np.ndarray, thumb: str | None) -> tuple[int | None, str, float]:
        """Return (identity_id, display_name, similarity). Creates Unknown groups if enabled."""
        with self._lock:
            ident, sim = self._best(emb, "known")
            if ident is not None and sim >= self.threshold:
                return ident, self.db.identity_name(ident), sim
            if not self.cluster_unknowns:
                return None, "Unknown", max(sim, 0.0)
            uid, usim = self._best(emb, "unknown")
            if uid is not None and usim >= self.threshold:
                if self.db.count_embeddings(uid) < 20:  # keep a few samples per group
                    self.db.add_embedding(uid, emb, thumb, "auto")
                return uid, self.db.identity_name(uid), usim
            uid = self.db.new_unknown_identity()
            self.db.add_embedding(uid, emb, thumb, "auto")
            return uid, self.db.identity_name(uid), 1.0


def enrol_image(engine: FaceEngine, db, identity_id: int, img: np.ndarray, thumb_dir: Path) -> bool:
    """Add the largest face in a photo to an identity. Returns False if no face found."""
    hit = engine.best_face(img, min_px=40)
    if hit is None:
        return False
    row, crop, _ = hit
    emb = engine.embed(img, row)
    thumb_dir.mkdir(parents=True, exist_ok=True)
    name = f"enrol_{identity_id}_{db.count_embeddings(identity_id) + 1}_{np.random.randint(1e9)}.jpg"
    cv2.imwrite(str(thumb_dir / name), crop, [cv2.IMWRITE_JPEG_QUALITY, 88])
    db.add_embedding(identity_id, emb, f"{thumb_dir.name}/{name}", "enrol")
    return True
