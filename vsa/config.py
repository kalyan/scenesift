"""Configuration loading: config.yaml merged over built-in defaults."""
from __future__ import annotations

import copy
import os
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent

DEFAULTS: dict = {
    "data_dir": "data",
    "sample_fps": 5,
    "workers": 1,
    "video_extensions": [".mp4", ".avi", ".mkv", ".mov", ".m4v", ".ts", ".mpg", ".mpeg", ".wmv", ".flv"],
    "motion": {"min_area_ratio": 0.002, "gap_seconds": 2.0, "min_duration": 0.5, "warmup_seconds": 2.0,
               "max_event_seconds": 60.0},
    "detect": {
        "model": "yolo11n.pt",
        "device": "auto",
        "conf": 0.35,
        "classes": ["person", "bicycle", "car", "motorcycle", "bus", "truck"],
        "min_frames": 2,
        "track_timeout": 3.0,
    },
    "ocr": {"enabled": True, "languages": ["en"], "min_conf": 0.4, "max_attempts": 6, "scene_text": False},
    "describe": {
        "enabled": True,
        "ollama_url": "http://127.0.0.1:11434",
        "model": "qwen2.5vl:3b",
        "timeout": 600,
        "prompt": "This is a frame from a security camera. In one or two short sentences, describe what is happening.",
    },
    "faces": {"enabled": False, "match_threshold": 0.363, "min_face_px": 28, "max_attempts": 5,
              "cluster_unknowns": True},
    "incident": {
        "sample_fps": 10,
        "pose_model": "yolo11n-pose.pt",
        "conf": 0.3,
        "reid_threshold": 0.55,
        "segment_gap": 3.0,
        "describe_segments": 8,
        "clip_seconds": 4,
        "strike_speed": 3.5,
        "kick_speed": 3.5,
    },
    "cameras": [],
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path: str | os.PathLike | None = None) -> dict:
    path = Path(path or os.environ.get("VSA_CONFIG") or ROOT / "config.yaml")
    user = {}
    if path.exists():
        user = yaml.safe_load(path.read_text()) or {}
    cfg = _merge(DEFAULTS, user)
    data_dir = Path(cfg["data_dir"])
    if not data_dir.is_absolute():
        data_dir = path.parent / data_dir
    cfg["data_dir"] = str(data_dir.resolve())
    for sub in ("thumbs", "uploads", "snapshots", "models"):
        (data_dir / sub).mkdir(parents=True, exist_ok=True)
    cfg["video_extensions"] = [e.lower() for e in cfg["video_extensions"]]
    return cfg
