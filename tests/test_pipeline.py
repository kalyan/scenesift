"""End-to-end pipeline on a synthetic clip with a fake detector (no model downloads)."""
import cv2
import numpy as np

from vsa.pipeline.detect import Detection
from vsa.pipeline.runner import process_file


class FakeDetector:
    """Reports the white square as a 'car' with a stable track id."""

    def track(self, frame):
        mask = (frame[:, :, 0] > 200).astype(np.uint8)
        ys, xs = np.nonzero(mask)
        if len(xs) == 0:
            return []
        return [Detection(7, "car", 0.9, (int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())))]


class FakeReader:
    def best_plate(self, crop, min_conf):
        return ("AB12 CDE", 0.8)

    def read(self, img, min_conf=0.3):
        return []


def make_clip(path, seconds=12, fps=10):
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (320, 240))
    for i in range(seconds * fps):
        t = i / fps
        f = np.full((240, 320, 3), 60, np.uint8)
        if 4 <= t < 8:
            x = int((t - 4) * 60)
            f[90:170, x:x + 80] = 255
        w.write(f)
    w.release()


def test_process_file_end_to_end(cfg, db, tmp_path):
    clip = tmp_path / "clip.mp4"
    make_clip(clip)
    sid = db.upsert_source("file", clip.name, str(clip))
    counts = process_file(cfg, db, sid, models={"detector": FakeDetector(), "reader": FakeReader(),
                                                "faces": None, "gallery": None})
    src = db.get_source(sid)
    assert src["status"] == "done", src["error"]
    assert counts["motion"] == 1 and counts["object"] == 1 and counts["plate"] == 1
    motion = db.search_events(types=["motion"])[0]
    assert 3.5 <= motion["t_start"] <= 4.6 and motion["desc_status"] == "pending"
    car = db.search_events(types=["object"])[0]
    assert car["label"] == "car" and car["text"] == "AB12 CDE"
    assert db.search_events(q="AB12")[0]["type"] in ("object", "plate")
