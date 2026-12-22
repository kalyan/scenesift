"""Licence plate / text reading with EasyOCR (runs locally; one shared reader)."""
from __future__ import annotations

import logging
import re
import threading
from pathlib import Path

import numpy as np

log = logging.getLogger(__name__)

# Plates: 4-10 letters/digits (spaces allowed), at least one letter and one digit.
_PLATE = re.compile(r"^(?=.*[A-Z])(?=.*\d)[A-Z0-9 ]{4,10}$")


def normalise_plate(text: str) -> str | None:
    t = re.sub(r"[^A-Z0-9 ]", "", text.upper()).strip()
    t = re.sub(r"\s+", " ", t)
    return t if _PLATE.match(t) else None


class TextReader:
    _instance = None
    _init_lock = threading.Lock()

    def __init__(self, languages: list[str], models_dir: str | Path | None = None):
        import easyocr
        import torch

        from .detect import mps_works

        gpu = bool(torch.cuda.is_available() or mps_works())
        kw = {}
        if models_dir:  # keep OCR weights with the app's other models (bundled in installers)
            store = Path(models_dir) / "easyocr"
            store.mkdir(parents=True, exist_ok=True)
            kw = {"model_storage_directory": str(store), "user_network_directory": str(store / "user_network")}
        try:
            self.reader = easyocr.Reader(languages, gpu=gpu, verbose=False, **kw)
        except Exception:  # fall back to CPU if the GPU path fails
            self.reader = easyocr.Reader(languages, gpu=False, verbose=False, **kw)
        self.lock = threading.Lock()

    @classmethod
    def shared(cls, languages: list[str], models_dir: str | Path | None = None) -> "TextReader":
        with cls._init_lock:
            if cls._instance is None:
                cls._instance = cls(languages, models_dir)
            return cls._instance

    def read(self, image: np.ndarray, min_conf: float = 0.3) -> list[tuple[str, float]]:
        if image is None or image.size == 0:
            return []
        h, w = image.shape[:2]
        if max(h, w) < 400:  # small crops read better upscaled
            scale = 400 / max(h, w)
            import cv2

            image = cv2.resize(image, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_CUBIC)
        with self.lock:
            results = self.reader.readtext(image, detail=1, paragraph=False)
        return [(text, float(conf)) for _box, text, conf in results if conf >= min_conf and text.strip()]

    def best_plate(self, crop: np.ndarray, min_conf: float) -> tuple[str, float] | None:
        reads = self.read(crop, min_conf=min_conf)
        best = None
        # try single pieces and adjacent pairs ("AB12" + "CDE")
        candidates = [(t, c) for t, c in reads]
        candidates += [(a[0] + " " + b[0], min(a[1], b[1])) for a, b in zip(reads, reads[1:])]
        for text, conf in candidates:
            plate = normalise_plate(text)
            if plate and (best is None or conf > best[1]):
                best = (plate, conf)
        return best
