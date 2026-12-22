"""Person re-identification by appearance (clothing, build): OpenCV Zoo YouTu ReID model.

Used only to link the same person across cameras and across broken tracks within one
incident. It does not use faces and cannot name anyone.
"""
from __future__ import annotations

import threading
import urllib.request
from pathlib import Path

import cv2
import numpy as np

URL = ("https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/"
       "person_reid_youtureid/person_reid_youtu_2021nov.onnx")
NAME = "person_reid_youtu_2021nov.onnx"


class ReID:
    _instance = None
    _init_lock = threading.Lock()
    SIZE = (128, 256)  # w, h
    MEAN = np.array([0.485, 0.456, 0.406], np.float32)
    STD = np.array([0.229, 0.224, 0.225], np.float32)

    def __init__(self, models_dir: str | Path):
        path = Path(models_dir) / NAME
        if not path.exists() or path.stat().st_size < 1_000_000:
            tmp = path.with_suffix(".part")
            urllib.request.urlretrieve(URL, tmp)
            tmp.replace(path)
        self.net = cv2.dnn.readNet(str(path))
        self.lock = threading.Lock()

    @classmethod
    def shared(cls, models_dir) -> "ReID":
        with cls._init_lock:
            if cls._instance is None:
                cls._instance = cls(models_dir)
            return cls._instance

    def embed(self, crops: list[np.ndarray]) -> np.ndarray | None:
        """Mean, L2-normalised appearance vector over several crops of one person."""
        imgs = []
        for c in crops:
            if c is None or c.size == 0:
                continue
            x = cv2.resize(c, self.SIZE, interpolation=cv2.INTER_LINEAR)[:, :, ::-1].astype(np.float32) / 255.0
            imgs.append((x - self.MEAN) / self.STD)
        if not imgs:
            return None
        blob = cv2.dnn.blobFromImages(imgs)
        with self.lock:
            self.net.setInput(blob)
            feats = self.net.forward().reshape(len(imgs), -1)
        feats /= np.linalg.norm(feats, axis=1, keepdims=True) + 1e-9
        v = feats.mean(axis=0)
        return (v / (np.linalg.norm(v) + 1e-9)).astype(np.float32)
