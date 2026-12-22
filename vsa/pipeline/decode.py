"""Video decoding with OpenCV (its bundled FFmpeg handles files and rtsp:// streams)."""
from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from typing import Iterator

import cv2
import numpy as np

# Prefer TCP for RTSP: far fewer corrupted frames than UDP on busy networks.
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")


@dataclass
class VideoInfo:
    fps: float
    frames: int
    width: int
    height: int

    @property
    def duration(self) -> float:
        return self.frames / self.fps if self.fps and self.frames > 0 else 0.0


def open_capture(location: str) -> cv2.VideoCapture:
    cap = cv2.VideoCapture(location, cv2.CAP_FFMPEG)
    if not cap.isOpened():
        cap = cv2.VideoCapture(location)
    return cap


def probe(cap: cv2.VideoCapture) -> VideoInfo:
    fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    if not (0 < fps < 240):
        fps = 25.0
    return VideoInfo(
        fps=fps,
        frames=int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0),
        width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0),
        height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0),
    )


def iter_file_frames(
    cap: cv2.VideoCapture, info: VideoInfo, sample_fps: float, stop: threading.Event | None = None
) -> Iterator[tuple[int, float, np.ndarray]]:
    """Yield (frame_index, seconds, frame) at roughly sample_fps.

    Skipped frames are only grabbed (not decoded to images), which keeps long files fast.
    """
    step = max(1, round(info.fps / max(sample_fps, 0.1)))
    idx = 0
    while True:
        if stop is not None and stop.is_set():
            return
        if idx % step == 0:
            ok, frame = cap.read()
            if not ok:
                return
            yield idx, idx / info.fps, frame
        elif not cap.grab():
            return
        idx += 1


BROWSER_SAFE = {".mp4", ".m4v", ".mov", ".webm"}


def playback_path(data_dir: str, source: dict) -> str:
    """File the browser should play: the original, or a playable copy for AVI/MKV/etc."""
    from pathlib import Path

    proxy = Path(data_dir) / "proxies" / f"{source['id']}.mp4"
    if Path(source["location"]).suffix.lower() in BROWSER_SAFE or not proxy.exists():
        return source["location"]
    return str(proxy)


def ensure_proxy(data_dir: str, source: dict) -> str | None:
    """Make an H.264 MP4 playback copy of formats browsers can't play (the original is untouched)."""
    from pathlib import Path

    src = Path(source["location"])
    if src.suffix.lower() in BROWSER_SAFE:
        return None
    out = Path(data_dir) / "proxies" / f"{source['id']}.mp4"
    if out.exists() and out.stat().st_mtime >= src.stat().st_mtime:
        return str(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    cap = open_capture(str(src))
    info = probe(cap)
    tmp = out.with_suffix(".part.mp4")
    writer = None
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        if writer is None:
            h, w = frame.shape[:2]
            writer = cv2.VideoWriter(str(tmp), cv2.VideoWriter_fourcc(*"avc1"), info.fps, (w, h))
        writer.write(frame)
    cap.release()
    if writer is None:
        return None
    writer.release()
    tmp.replace(out)
    return str(out)
