"""Download every model the installers bundle into data/models (used by the release builds).

  python packaging/fetch_models.py
"""
import os
import shutil
import sys
from pathlib import Path

os.environ["YOLO_OFFLINE"] = "0"  # this script is the one place that may go online
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
MODELS = ROOT / "data" / "models"
MODELS.mkdir(parents=True, exist_ok=True)


def yolo(name: str):
    dest = MODELS / name
    if dest.exists():
        return
    from ultralytics.utils.downloads import attempt_download_asset

    got = Path(attempt_download_asset(name))
    shutil.move(str(got), dest)


def main():
    yolo("yolo11n.pt")
    yolo("yolo11n-pose.pt")

    from vsa.incident.reid import ReID
    from vsa.pipeline.faces import _ensure_model

    _ensure_model(MODELS, "detector")
    _ensure_model(MODELS, "recognizer")
    ReID(MODELS)

    from vsa.pipeline.ocr import TextReader

    TextReader(["en"], MODELS)
    for p in sorted(MODELS.rglob("*")):
        if p.is_file():
            print(f"{p.relative_to(MODELS)}  {p.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
