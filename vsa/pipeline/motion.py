"""Motion detection with background subtraction, grouped into motion events."""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np


@dataclass
class MotionEvent:
    start: float
    end: float
    peak_ratio: float = 0.0
    peak_ts: float = 0.0
    peak_frame: np.ndarray | None = field(default=None, repr=False)


class MotionSegmenter:
    """Feed frames in time order; get back finished motion events.

    `active` is True while a motion event is open (including the short merge gap), which the
    pipeline uses to decide when to run the heavier object detector.
    """

    def __init__(self, min_area_ratio=0.002, gap_seconds=2.0, min_duration=0.5, warmup_seconds=2.0,
                 max_event_seconds=60.0, work_width=320):
        self.min_area_ratio = min_area_ratio
        self.gap = gap_seconds
        self.min_duration = min_duration
        self.warmup = warmup_seconds
        self.max_event = max_event_seconds  # busy scenes are split so each part gets its own key frame
        self.work_width = work_width
        self.bg = cv2.createBackgroundSubtractorMOG2(history=500, varThreshold=25, detectShadows=True)
        self.kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        self.first_ts: float | None = None
        self.current: MotionEvent | None = None
        self.last_ratio = 0.0

    @property
    def active(self) -> bool:
        return self.current is not None

    def _ratio(self, frame: np.ndarray) -> float:
        h, w = frame.shape[:2]
        if w > self.work_width:
            frame = cv2.resize(frame, (self.work_width, int(h * self.work_width / w)), interpolation=cv2.INTER_AREA)
        gray = cv2.GaussianBlur(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame, (5, 5), 0)
        mask = self.bg.apply(gray)
        _, mask = cv2.threshold(mask, 200, 255, cv2.THRESH_BINARY)  # drop shadows (127)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, self.kernel)
        return float(np.count_nonzero(mask)) / mask.size

    def update(self, frame: np.ndarray, ts: float) -> tuple[bool, float, MotionEvent | None]:
        """Returns (moving_now, changed_fraction, finished_event_or_None)."""
        if self.first_ts is None:
            self.first_ts = ts
        ratio = self._ratio(frame)
        self.last_ratio = ratio
        moving = ratio >= self.min_area_ratio and (ts - self.first_ts) >= self.warmup
        finished = None
        if moving and self.current is not None and ts - self.current.start >= self.max_event:
            finished = self._close()
        if moving:
            if self.current is None:
                self.current = MotionEvent(start=ts, end=ts)
            self.current.end = ts
            if ratio > self.current.peak_ratio:
                self.current.peak_ratio = ratio
                self.current.peak_ts = ts
                self.current.peak_frame = frame.copy()
        elif self.current is not None and ts - self.current.end > self.gap:
            finished = self._close()
        return moving, ratio, finished

    def _close(self) -> MotionEvent | None:
        ev, self.current = self.current, None
        if ev is None or ev.end - ev.start < self.min_duration:
            return None
        return ev

    def finish(self) -> MotionEvent | None:
        return self._close()
