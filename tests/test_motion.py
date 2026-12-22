import numpy as np

from vsa.pipeline.motion import MotionSegmenter


def frames(seconds, fps, moving):
    """Grey background; a white square moves while moving(t) is true."""
    for i in range(int(seconds * fps)):
        t = i / fps
        f = np.full((240, 320, 3), 60, np.uint8)
        if moving(t):
            x = int((t * 80) % 260)
            f[100:160, x:x + 50] = 255
        yield t, f


def run(seg, gen):
    out = []
    for t, f in gen:
        _, _, ev = seg.update(f, t)
        if ev:
            out.append(ev)
    ev = seg.finish()
    if ev:
        out.append(ev)
    return out


def test_two_separate_motion_events():
    seg = MotionSegmenter(min_area_ratio=0.002, gap_seconds=1.0, min_duration=0.5, warmup_seconds=1.0)
    evs = run(seg, frames(20, 5, lambda t: 4 <= t < 7 or 12 <= t < 15))
    assert len(evs) == 2
    assert abs(evs[0].start - 4) < 0.6 and abs(evs[0].end - 7) < 0.6
    assert abs(evs[1].start - 12) < 0.6
    assert evs[0].peak_frame is not None


def test_no_motion_in_static_scene():
    seg = MotionSegmenter(warmup_seconds=1.0)
    assert run(seg, frames(10, 5, lambda t: False)) == []


def test_short_gap_merges():
    seg = MotionSegmenter(gap_seconds=2.0, min_duration=0.5, warmup_seconds=1.0)
    evs = run(seg, frames(15, 5, lambda t: 3 <= t < 6 or 7 <= t < 10))
    assert len(evs) == 1


def test_long_motion_is_split():
    seg = MotionSegmenter(gap_seconds=1.0, warmup_seconds=1.0, max_event_seconds=5.0)
    evs = run(seg, frames(20, 5, lambda t: t >= 2))
    assert len(evs) >= 3 and all(e.end - e.start <= 5.0 for e in evs)
