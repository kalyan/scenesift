"""Person / vehicle detection and tracking with Ultralytics YOLO (MPS on Apple silicon)."""
from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np

_model_lock = threading.Lock()
TRACKER_CFG = Path(__file__).resolve().parent.parent / "trackers" / "cctv.yaml"


_mps_ok: bool | None = None


def mps_works() -> bool:
    """True if the Apple GPU backend actually runs kernels on this macOS.

    Recent PyTorch builds report MPS as available on older macOS versions but then fail
    with "language version ... incompatible with this OS", so test a real operation.
    """
    global _mps_ok
    if _mps_ok is None:
        import platform

        mac = platform.mac_ver()[0]
        if mac and int(mac.split(".")[0]) < 15:
            # Current PyTorch Metal kernels need Metal 3.2 (macOS 15+). The probe below can pass on
            # macOS 14 and real work then fails, so don't use the GPU there at all.
            _mps_ok = False
            return _mps_ok
        try:
            import torch

            _mps_ok = bool(torch.backends.mps.is_available())
            if _mps_ok:
                x = torch.arange(12, dtype=torch.uint8, device="mps").reshape(3, 4).permute(1, 0).contiguous()
                y = (x.float() / 255.0).half().sum().item()
                _mps_ok = y > 0
        except Exception:
            _mps_ok = False
    return _mps_ok


def pick_device(pref: str = "auto") -> str:
    if pref and pref != "auto":
        return pref
    try:
        import torch

        if torch.cuda.is_available():
            return "cuda"
    except Exception:
        pass
    return "mps" if mps_works() else "cpu"


@dataclass
class Detection:
    track_id: int | None
    label: str
    conf: float
    box: tuple[int, int, int, int]  # x1, y1, x2, y2


class Detector:
    """One instance per video/stream: the tracker keeps state between frames."""

    def __init__(self, cfg: dict, models_dir: str | Path):
        from ultralytics import YOLO

        dcfg = cfg["detect"]
        weights = dcfg["model"]
        local = Path(models_dir) / weights
        with _model_lock:  # avoid parallel first-time downloads
            if local.exists():
                self.model = YOLO(str(local))
            else:
                self.model = YOLO(weights)
                src = Path(weights)
                if src.exists() and not local.exists():
                    src.replace(local)
        self.device = pick_device(dcfg.get("device", "auto"))
        self.conf = float(dcfg["conf"])
        names = self.model.names
        wanted = set(dcfg["classes"])
        self.class_ids = [i for i, n in names.items() if n in wanted]
        self.names = names

    def track(self, frame: np.ndarray) -> list[Detection]:
        res = self.model.track(
            frame, persist=True, tracker=str(TRACKER_CFG), classes=self.class_ids,
            conf=self.conf, device=self.device, verbose=False,
        )[0]
        out: list[Detection] = []
        boxes = res.boxes
        if boxes is None or len(boxes) == 0:
            return out
        xyxy = boxes.xyxy.cpu().numpy().astype(int)
        confs = boxes.conf.cpu().numpy()
        clss = boxes.cls.cpu().numpy().astype(int)
        ids = boxes.id.cpu().numpy().astype(int) if boxes.id is not None else [None] * len(clss)
        for b, c, k, t in zip(xyxy, confs, clss, ids):
            out.append(Detection(track_id=None if t is None else int(t), label=self.names[int(k)],
                                 conf=float(c), box=tuple(int(v) for v in b)))
        return out
