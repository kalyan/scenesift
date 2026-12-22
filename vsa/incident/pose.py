"""Pose-based cues for physical violence, from COCO-17 keypoints.

These are cues for a human reviewer, not judgements:
  strike     a wrist moves fast, with the arm extending, and ends within reach of another person
  kick       an ankle moves fast and ends within reach of another person
  on_ground  a person's body is horizontal for a sustained time (fallen / knocked down)

Speeds are measured in torso-lengths per second, so they don't depend on how far the
person is from the camera.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np

# COCO keypoint indices
L_SHO, R_SHO, L_ELB, R_ELB, L_WRI, R_WRI = 5, 6, 7, 8, 9, 10
L_HIP, R_HIP, L_KNE, R_KNE, L_ANK, R_ANK = 11, 12, 13, 14, 15, 16
ARMS = ((L_SHO, L_ELB, L_WRI), (R_SHO, R_ELB, R_WRI))
LEGS = ((L_HIP, L_KNE, L_ANK), (R_HIP, R_KNE, R_ANK))


@dataclass
class Thresholds:
    kp_conf: float = 0.3
    limb_conf: float = 0.5         # wrists/ankles must be at least this confident to count
    max_overlap: float = 0.45      # skip when the actor's box overlaps another's this much (occlusion)
    max_torso_jump: float = 0.8    # skip when the torso itself jumps this many torso lengths between frames
    min_torso_px: float = 18       # people too small to judge limb movement
    kick_raise: float = 0.35       # kicking foot raised this far (torso lengths) above the standing foot
    strike_speed: float = 3.5      # torso lengths / second
    kick_speed: float = 3.5
    min_elbow_angle: float = 110   # degrees: arm opening up / extended at the end of a punch
    reach: float = 0.6             # torso lengths from the limb to the other person's box
    max_dt: float = 0.4            # ignore speed between observations further apart than this
    cooldown: float = 0.6          # seconds between counted actions of the same limb
    down_aspect: float = 1.2       # box width / height above this counts as horizontal
    down_torso_angle: float = 55   # torso this many degrees from vertical counts as horizontal
    down_min_seconds: float = 1.0
    near_down: float = 1.5         # box heights: "close to a person on the ground"


@dataclass
class Obs:
    t: float
    box: tuple[float, float, float, float]
    kp: np.ndarray  # (17, 3): x, y, conf


def _ok(kp, i, th):
    return kp[i, 2] >= th.kp_conf


def _mid(kp, a, b):
    return (kp[a, :2] + kp[b, :2]) / 2


def torso_len(o: Obs, th: Thresholds) -> float:
    kp = o.kp
    if all(_ok(kp, i, th) for i in (L_SHO, R_SHO, L_HIP, R_HIP)):
        d = float(np.linalg.norm(_mid(kp, L_SHO, R_SHO) - _mid(kp, L_HIP, R_HIP)))
        if d > 1:
            return d
    x1, y1, x2, y2 = o.box
    return max(1.0, 0.3 * max(y2 - y1, x2 - x1))


def angle(a, b, c) -> float:
    """Angle at b, in degrees."""
    v1, v2 = a - b, c - b
    n = np.linalg.norm(v1) * np.linalg.norm(v2)
    if n < 1e-6:
        return 0.0
    return math.degrees(math.acos(float(np.clip(np.dot(v1, v2) / n, -1, 1))))


def box_distance(p, box) -> float:
    x1, y1, x2, y2 = box
    dx = max(x1 - p[0], 0, p[0] - x2)
    dy = max(y1 - p[1], 0, p[1] - y2)
    return math.hypot(dx, dy)


def iou(a, b) -> float:
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    if inter <= 0:
        return 0.0
    area = lambda r: max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])  # noqa: E731
    return inter / min(area(a), area(b))  # overlap relative to the smaller box


def body_centre(o: Obs, th: "Thresholds"):
    kp = o.kp
    pts = [kp[i, :2] for i in (L_SHO, R_SHO, L_HIP, R_HIP) if kp[i, 2] >= th.kp_conf]
    if len(pts) >= 2:
        return np.mean(pts, axis=0)
    x1, y1, x2, y2 = o.box
    return np.array([(x1 + x2) / 2, (y1 + y2) / 2])


def is_horizontal(o: Obs, th: Thresholds) -> bool:
    x1, y1, x2, y2 = o.box
    w, h = x2 - x1, max(1.0, y2 - y1)
    if w / h >= th.down_aspect:
        return True
    kp = o.kp
    if all(_ok(kp, i, th) for i in (L_SHO, R_SHO, L_HIP, R_HIP)):
        v = _mid(kp, L_SHO, R_SHO) - _mid(kp, L_HIP, R_HIP)
        from_vertical = math.degrees(math.atan2(abs(v[0]), abs(v[1]) + 1e-6))
        return from_vertical >= th.down_torso_angle
    return False


@dataclass
class Action:
    kind: str           # strike | kick
    actor: int          # track id
    target: int | None
    t: float
    strength: float     # limb speed in torso lengths / s
    target_down: bool


@dataclass
class _TrackState:
    last: Obs | None = None
    cool: dict = field(default_factory=dict)   # limb -> last action time
    down_since: float | None = None
    down_reported: bool = False
    horizontal_hist: deque = field(default_factory=lambda: deque(maxlen=50))


class ActionDetector:
    """Feed every sampled frame's poses (track_id -> Obs). Returns actions and ground events."""

    def __init__(self, th: Thresholds | None = None):
        self.th = th or Thresholds()
        self.state: dict[int, _TrackState] = {}
        self.down_now: set[int] = set()

    def step(self, t: float, people: dict[int, Obs]):
        th = self.th
        actions: list[Action] = []
        ground_started: list[int] = []
        ground_ended: list[tuple[int, float]] = []

        # 1. who is on the ground (horizontal for down_min_seconds)
        for tid, o in people.items():
            st = self.state.setdefault(tid, _TrackState())
            if is_horizontal(o, th):
                if st.down_since is None:
                    st.down_since = t
                if not st.down_reported and t - st.down_since >= th.down_min_seconds:
                    st.down_reported = True
                    ground_started.append(tid)
            else:
                if st.down_reported:
                    ground_ended.append((tid, st.down_since))
                st.down_since, st.down_reported = None, False
        self.down_now = {tid for tid in people if self.state[tid].down_reported}

        # 2. fast limb movements ending within reach of someone else
        for tid, o in people.items():
            st = self.state[tid]
            prev = st.last
            st.last = o
            if prev is None or not (0 < t - prev.t <= th.max_dt) or tid in self.down_now:
                continue
            dt = t - prev.t
            scale = (torso_len(o, th) + torso_len(prev, th)) / 2
            if scale < th.min_torso_px or max(torso_len(o, th), torso_len(prev, th)) / max(1.0, min(torso_len(o, th), torso_len(prev, th))) > 1.4:
                continue  # too small, or the pose estimate changed shape: keypoints unreliable
            c_now, c_prev = body_centre(o, th), body_centre(prev, th)
            if np.linalg.norm(c_now - c_prev) / scale > th.max_torso_jump:
                continue  # torso jumped: likely a mix-up with someone else's keypoints
            if any(iou(o.box, other.box) > th.max_overlap for oid, other in people.items() if oid != tid):
                continue  # one person behind another: limbs are often assigned to the wrong body
            body_move = c_now - c_prev
            for kind, chains, min_speed in (("strike", ARMS, th.strike_speed), ("kick", LEGS, th.kick_speed)):
                for root, mid, end in chains:
                    if not (o.kp[end, 2] >= th.limb_conf and prev.kp[end, 2] >= th.limb_conf):
                        continue
                    move = (o.kp[end, :2] - prev.kp[end, :2]) - body_move  # limb movement relative to the body
                    speed = float(np.linalg.norm(move)) / dt / scale
                    if speed < min_speed or t - st.cool.get(end, -1e9) < th.cooldown:
                        continue
                    if kind == "strike" and _ok(o.kp, root, th) and _ok(o.kp, mid, th):
                        if angle(o.kp[root, :2], o.kp[mid, :2], o.kp[end, :2]) < th.min_elbow_angle:
                            continue
                    # nearest other person within reach of the moving limb
                    target, best = None, th.reach * scale
                    for oid, other in people.items():
                        if oid == tid:
                            continue
                        d = box_distance(o.kp[end, :2], other.box)
                        if d <= best:
                            target, best = oid, d
                    if target is None:
                        continue
                    tb = people[target].box
                    to_target = np.array([(tb[0] + tb[2]) / 2, (tb[1] + tb[3]) / 2]) - prev.kp[end, :2]
                    if np.dot(move, to_target) <= 0.4 * np.linalg.norm(move) * np.linalg.norm(to_target):
                        continue  # limb isn't moving towards the other person
                    if kind == "kick" and target not in self.down_now:
                        other_ankle = R_ANK if end == L_ANK else L_ANK
                        if o.kp[other_ankle, 2] < th.kp_conf or (o.kp[other_ankle, 1] - o.kp[end, 1]) / scale < th.kick_raise:
                            continue  # foot not raised: probably a walking step
                    st.cool[end] = t
                    actions.append(Action(kind, tid, target, t, round(speed, 2), target in self.down_now))

        # forget tracks not seen for a while
        for tid in [k for k, s in self.state.items() if s.last is not None and t - s.last.t > 5 and k not in people]:
            st = self.state.pop(tid)
            if st.down_reported:
                ground_ended.append((tid, st.down_since))
        return actions, ground_started, ground_ended

    def near_down(self, people: dict[int, Obs]) -> list[int]:
        """Track ids standing close to someone currently on the ground."""
        out = set()
        for did in self.down_now:
            d = people.get(did)
            if d is None:
                continue
            dh = max(d.box[3] - d.box[1], d.box[2] - d.box[0])
            c = ((d.box[0] + d.box[2]) / 2, (d.box[1] + d.box[3]) / 2)
            for oid, o in people.items():
                if oid == did or oid in self.down_now:
                    continue
                if box_distance(c, o.box) <= self.th.near_down * dh:
                    out.add(oid)
        return sorted(out)
