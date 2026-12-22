"""Incident analysis: pose tracking -> violence cues -> cross-camera linking -> ranked persons of interest.

The output is a ranked list for a human reviewer. Every score is broken down into its parts,
so the reviewer can see why someone was flagged and check it against the video.
"""
from __future__ import annotations

import hashlib
import json
import logging
import shutil
import string
import threading
import time
from collections import defaultdict
from pathlib import Path

import cv2
import numpy as np

from ..pipeline.decode import iter_file_frames, open_capture, probe
from ..pipeline.detect import TRACKER_CFG, _model_lock, pick_device
from .pose import ActionDetector, Obs, Thresholds, is_horizontal
from .reid import ReID
from .store import IncidentStore

log = logging.getLogger(__name__)

WEIGHTS = {"strikes": 3.0, "kicks": 3.0, "on_downed": 4.0, "initiated": 5.0, "near_down_s": 0.5,
           "violent_presence_s": 0.2}

SEGMENT_PROMPT = (
    "This is a frame from security camera footage of an incident. Describe objectively and briefly what each "
    "visible person is doing, referring to people only by position and clothing (e.g. 'man in grey hoodie, left'). "
    "Say if anyone appears to be hitting, kicking, pushing, holding an object, or lying on the ground. "
    "Do not guess anyone's identity, age, ethnicity or intent, and say if the image is unclear."
)


def sha256_file(path: str, chunk: int = 1 << 22) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while b := f.read(chunk):
            h.update(b)
    return h.hexdigest()


def person_label(i: int) -> str:
    letters = string.ascii_uppercase
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = letters[r] + s
    return f"Person {s}"


def _clip_box(box, w, h, pad=0.06):
    x1, y1, x2, y2 = box
    px, py = (x2 - x1) * pad, (y2 - y1) * pad
    return int(max(0, x1 - px)), int(max(0, y1 - py)), int(min(w, x2 + px)), int(min(h, y2 + py))


def _annotate(frame, people: dict, actor: int | None, target: int | None, caption: str) -> np.ndarray:
    img = frame.copy()
    h, w = img.shape[:2]
    for tid, o in people.items():
        x1, y1, x2, y2 = _clip_box(o.box, w, h, 0)
        color, thick = (160, 160, 160), 1
        if tid == actor:
            color, thick = (40, 40, 255), 3
        elif tid == target:
            color, thick = (0, 190, 255), 3
        cv2.rectangle(img, (x1, y1), (x2, y2), color, thick)
    cv2.rectangle(img, (0, 0), (w, 26), (0, 0, 0), -1)
    cv2.putText(img, caption, (8, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
    return img


class _Track:
    __slots__ = ("first", "last", "n", "crops", "last_crop_t", "near_down_s", "best_area", "thumb_crop")

    def __init__(self, t):
        self.first = self.last = t
        self.n = 0
        self.crops: list[tuple[float, np.ndarray]] = []
        self.last_crop_t = -1e9
        self.near_down_s = 0.0
        self.best_area = 0.0
        self.thumb_crop = None


class IncidentAnalyzer:
    def __init__(self, cfg: dict, db, store: IncidentStore, iid: int, describer=None,
                 stop: threading.Event | None = None):
        self.cfg, self.db, self.store, self.iid = cfg, db, store, iid
        self.icfg = cfg["incident"]
        self.describer = describer
        self.stop = stop or threading.Event()
        self.data = Path(cfg["data_dir"])
        self.rel = f"incidents/{iid}"
        self.out = self.data / "thumbs" / self.rel
        self.th = Thresholds(strike_speed=float(self.icfg["strike_speed"]), kick_speed=float(self.icfg["kick_speed"]))
        self._n = 0

    def _save(self, img, kind, max_w=960) -> str:
        self._n += 1
        h, w = img.shape[:2]
        if w > max_w:
            img = cv2.resize(img, (max_w, int(h * max_w / w)), interpolation=cv2.INTER_AREA)
        name = f"{kind}_{self._n}.jpg"
        cv2.imwrite(str(self.out / name), img, [cv2.IMWRITE_JPEG_QUALITY, 85])
        return f"{self.rel}/{name}"

    def _progress(self, p, msg):
        self.store.update(self.iid, progress=round(min(p, 0.999), 3), message=msg)

    # -- run -----------------------------------------------------------------
    def run(self):
        st = self.store
        srcs = st.sources(self.iid)
        st.update(self.iid, status="analysing", progress=0, message="Checking files",
                  settings={"incident": self.icfg, "detect_device": pick_device(self.cfg["detect"]["device"])})
        try:
            from ..pipeline.decode import ensure_proxy

            for s in srcs:  # fingerprint originals for chain of custody (never modified)
                if not s["sha256"]:
                    st.set_source(self.iid, s["id"], sha256=sha256_file(s["location"]))
                ensure_proxy(self.cfg["data_dir"], s)  # reviewers must be able to play every recording
            st.clear_results(self.iid)
            shutil.rmtree(self.out, ignore_errors=True)
            self.out.mkdir(parents=True, exist_ok=True)
            from ultralytics import YOLO  # noqa: F401  (imported here so tests can run without it)

            reid = ReID.shared(self.data / "models")
            for i, s in enumerate(srcs):
                if self.stop.is_set():
                    raise InterruptedError
                self._analyse_source(s, i, len(srcs), reid)
            self._progress(0.9, "Linking people across cameras")
            link_and_score(self.store, self.iid, float(self.icfg["reid_threshold"]))
            self._describe_segments()
            st.update(self.iid, status="ready", progress=1.0, message=None, analysed_at=time.time())
        except InterruptedError:
            st.update(self.iid, status="new", message="Stopped")
        except Exception as e:
            log.exception("incident analysis failed")
            st.update(self.iid, status="error", message=str(e)[:500])

    def _pose_model(self):
        from ultralytics import YOLO

        name = self.icfg["pose_model"]
        local = self.data / "models" / name
        with _model_lock:
            if local.exists():
                return YOLO(str(local))
            m = YOLO(name)
            if Path(name).exists():
                Path(name).replace(local)
            return m

    def _analyse_source(self, src: dict, idx: int, total: int, reid: ReID):
        sid = src["id"]
        cap = open_capture(src["location"])
        if not cap.isOpened():
            raise RuntimeError(f"Cannot open {src['name']}")
        info = probe(cap)
        model = self._pose_model()
        device = pick_device(self.cfg["detect"]["device"])
        det = ActionDetector(self.th)
        tracks: dict[int, _Track] = {}
        actions: list[tuple] = []   # (Action, frame_path)
        grounds: dict[int, list] = defaultdict(list)  # tid -> [[t_start, t_end, frame]]
        bins: dict[int, float] = defaultdict(float)
        last_frame_save: dict[int, tuple[float, str]] = {}
        sample = float(self.icfg["sample_fps"])
        dt = max(1, round(info.fps / sample)) / info.fps
        last_report = 0.0
        for fidx, ts, frame in iter_file_frames(cap, info, sample, self.stop):
            res = model.track(frame, persist=True, tracker=str(TRACKER_CFG), classes=[0],
                              conf=float(self.icfg["conf"]), device=device, verbose=False)[0]
            people: dict[int, Obs] = {}
            if res.boxes is not None and res.boxes.id is not None and res.keypoints is not None:
                boxes = res.boxes.xyxy.cpu().numpy()
                ids = res.boxes.id.cpu().numpy().astype(int)
                kps = res.keypoints.data.cpu().numpy()
                for b, tid, kp in zip(boxes, ids, kps):
                    people[int(tid)] = Obs(ts, tuple(float(v) for v in b), kp)
            h, w = frame.shape[:2]
            for tid, o in people.items():
                tr = tracks.get(tid) or tracks.setdefault(tid, _Track(ts))
                tr.last, tr.n = ts, tr.n + 1
                x1, y1, x2, y2 = _clip_box(o.box, w, h)
                area = (x2 - x1) * (y2 - y1)
                upright = not is_horizontal(o, self.th)
                if upright and (y2 - y1) >= 64 and ts - tr.last_crop_t >= 0.5:
                    tr.crops.append((area, frame[y1:y2, x1:x2].copy()))
                    tr.crops = sorted(tr.crops, key=lambda c: -c[0])[:6]
                    tr.last_crop_t = ts
                if upright and area > tr.best_area:
                    tr.best_area, tr.thumb_crop = area, frame[y1:y2, x1:x2].copy()
            found, g_start, g_end = det.step(ts, people)
            near = det.near_down(people)
            for tid in near:
                tracks[tid].near_down_s += dt
                bins[int(ts)] += 0.15
            for a in found:
                prev = last_frame_save.get(a.actor)
                if prev and ts - prev[0] < 1.0:
                    path = prev[1]
                else:
                    cap_txt = f"{src['name']}  {ts:7.1f}s  possible {a.kind}" + (" on person on ground" if a.target_down else "")
                    path = self._save(_annotate(frame, people, a.actor, a.target, cap_txt), "act")
                    last_frame_save[a.actor] = (ts, path)
                actions.append((a, path))
                bins[int(ts)] += 1.0 + (1.0 if a.target_down else 0.0)
            for tid in g_start:
                since = det.state[tid].down_since
                cap_txt = f"{src['name']}  {ts:7.1f}s  person on the ground"
                grounds[tid].append([since, None, self._save(_annotate(frame, people, None, tid, cap_txt), "ground")])
                bins[int(ts)] += 1.0
            for tid, _since in g_end:
                if grounds[tid] and grounds[tid][-1][1] is None:
                    grounds[tid][-1][1] = ts
            if time.time() - last_report > 1.0 and info.frames:
                self._progress((idx + fidx / info.frames) / total * 0.9,
                               f"Analysing {src['name']} ({idx + 1}/{total})")
                last_report = time.time()
        cap.release()
        if self.stop.is_set():
            raise InterruptedError

        # -- save tracks (with appearance vectors), actions and violent segments
        involved = {a.actor for a, _ in actions} | {a.target for a, _ in actions if a.target is not None} | set(grounds)
        rows: dict[int, int] = {}
        for tid, tr in tracks.items():
            if tr.n < 3 and tid not in involved:
                continue
            emb = reid.embed([c for _, c in tr.crops]) if tr.crops else None
            thumb = self._save(tr.thumb_crop, "trk", 320) if tr.thumb_crop is not None else None
            rows[tid] = self.store.add_track(self.iid, sid, tid, tr.first, tr.last, tr.n, emb, thumb,
                                             {"near_down_s": round(tr.near_down_s, 1)})
        for a, path in actions:
            if a.actor in rows:
                self.store.add_action(self.iid, rows[a.actor], rows.get(a.target), sid, a.kind, a.t, None,
                                      a.strength, a.target_down, path)
        for tid, eps in grounds.items():
            for t0, t1, path in eps:
                if tid in rows:
                    self.store.add_action(self.iid, rows[tid], None, sid, "on_ground", t0,
                                          t1 if t1 is not None else tracks[tid].last, None, False, path)
        frames_by_t = sorted([(a.t, p) for a, p in actions] + [(e[0], e[2]) for eps in grounds.values() for e in eps])
        for seg in segments_from_bins(bins, gap=float(self.icfg["segment_gap"])):
            t0, t1, score, peak = seg
            frame = min(frames_by_t, key=lambda x: abs(x[0] - peak))[1] if frames_by_t else None
            self.store.add_segment(self.iid, sid, t0, t1, score, peak, frame)

    def _describe_segments(self):
        d = self.describer
        n = int(self.icfg["describe_segments"])
        if not d or n <= 0 or not d.check():
            return
        segs = sorted(self.store.segments(self.iid), key=lambda s: -s["score"])[:n]
        for i, s in enumerate(segs):
            if self.stop.is_set() or not s["frame"]:
                continue
            self._progress(0.92 + 0.07 * i / max(1, len(segs)), "Describing violent segments")
            try:
                text = d.describe_image(self.data / "thumbs" / s["frame"], SEGMENT_PROMPT)
                self.store.set_segment_description(s["id"], text or None)
            except Exception as e:
                log.warning("segment description failed: %s", e)


def segments_from_bins(bins: dict[int, float], gap: float = 3.0, min_score: float = 2.0):
    """Group 1-second activity bins into violent segments: (t_start, t_end, score, peak_t)."""
    secs = sorted(k for k, v in bins.items() if v > 0)
    out, cur = [], None
    for s in secs:
        if cur and s - cur[1] <= gap:
            cur[1] = s
            cur[2] += bins[s]
            if bins[s] > bins[cur[3]]:
                cur[3] = s
        else:
            if cur:
                out.append(cur)
            cur = [s, s, bins[s], s]
    if cur:
        out.append(cur)
    return [(a, b + 1.0, round(sc, 2), pk + 0.5) for a, b, sc, pk in out if sc >= min_score]


def cluster_tracks(emb: np.ndarray, cannot: np.ndarray, threshold: float) -> list[list[int]]:
    """Average-linkage agglomerative clustering on cosine similarity with cannot-link pairs."""
    n = len(emb)
    if n == 0:
        return []
    NEG = -1e9
    S = emb @ emb.T
    S[cannot] = NEG
    np.fill_diagonal(S, NEG)
    size = np.ones(n)
    members = {i: [i] for i in range(n)}
    alive = np.ones(n, bool)
    while True:
        i, j = np.unravel_index(np.argmax(S), S.shape)
        if S[i, j] < threshold:
            break
        blocked = (S[i] <= NEG / 2) | (S[j] <= NEG / 2)
        merged = (S[i] * size[i] + S[j] * size[j]) / (size[i] + size[j])
        merged[blocked] = NEG
        S[i, :] = merged
        S[:, i] = merged
        S[i, i] = NEG
        S[j, :] = NEG
        S[:, j] = NEG
        size[i] += size[j]
        members[i] += members.pop(j)
        alive[j] = False
    return [members[k] for k in sorted(members)]


def link_and_score(store: IncidentStore, iid: int, threshold: float):
    tracks = store.tracks(iid)
    offsets = {s["id"]: s["offset"] for s in store.sources(iid)}
    with_emb = [t for t in tracks if t["embedding"] is not None]
    without = [t for t in tracks if t["embedding"] is None]
    groups: list[list[dict]] = []
    if with_emb:
        E = np.stack([t["embedding"] for t in with_emb])
        n = len(with_emb)
        cannot = np.zeros((n, n), bool)
        for a in range(n):
            for b in range(a + 1, n):
                ta, tb = with_emb[a], with_emb[b]
                if ta["source_id"] == tb["source_id"]:
                    overlap = min(ta["t_end"], tb["t_end"]) - max(ta["t_start"], tb["t_start"])
                    if overlap > 0.3:  # two people on screen at once can't be the same person
                        cannot[a, b] = cannot[b, a] = True
        groups = [[with_emb[i] for i in g] for g in cluster_tracks(E, cannot, threshold)]
    groups += [[t] for t in without]

    for grp in groups:
        thumb = max(grp, key=lambda t: t["n_obs"])["thumb"]
        pid = store.add_person(iid, "?", 0, 0.0, {}, False, thumb)
        store.assign_tracks(pid, [t["id"] for t in grp])
    rescore(store, iid)
    # labels follow the initial ranking: Person A is the most involved
    with store.db.conn() as c:
        for pid, rank in c.execute("SELECT id, rank FROM inc_people WHERE incident_id=?", (iid,)).fetchall():
            c.execute("UPDATE inc_people SET label=? WHERE id=?", (person_label(rank), pid))


def merge_people(store: IncidentStore, iid: int, pid: int, into: int):
    """Reviewer correction: two labels are the same person. Moves tracks, then re-scores."""
    with store.db.conn() as c:
        c.execute("UPDATE inc_tracks SET person_id=? WHERE person_id=? AND incident_id=?", (into, pid, iid))
    rescore(store, iid)


def rescore(store: IncidentStore, iid: int):
    """Recompute scores for the current person grouping, keeping labels and reviews."""
    people = {p["id"]: p for p in store.people(iid)}
    tracks = store.tracks(iid)
    actions = store.actions(iid)
    segments = store.segments(iid)
    first_actor = {}
    for g in segments:
        cands = [a for a in actions if a["source_id"] == g["source_id"] and a["kind"] in ("strike", "kick")
                 and g["t_start"] <= a["t"] <= g["t_end"]]
        if cands:
            first_actor[g["id"]] = min(cands, key=lambda a: a["t"])["person_id"]
    offsets = {s["id"]: s["offset"] for s in store.sources(iid)}
    with store.db.conn() as c:
        for pid, p in people.items():
            grp = [t for t in tracks if t["person_id"] == pid]
            if not grp:
                c.execute("DELETE FROM inc_people WHERE id=?", (pid,))
                continue
            acts = [a for a in actions if a["person_id"] == pid]
            pres = sum(max(0.0, min(t["t_end"], g["t_end"]) - max(t["t_start"], g["t_start"]))
                       for t in grp for g in segments if g["source_id"] == t["source_id"])
            comp = {
                "strikes": sum(a["kind"] == "strike" for a in acts),
                "kicks": sum(a["kind"] == "kick" for a in acts),
                "on_downed": sum(a["kind"] in ("strike", "kick") and a["target_down"] for a in acts),
                "initiated": sum(v == pid for v in first_actor.values()),
                "near_down_s": round(sum(t["stats"].get("near_down_s", 0) for t in grp), 1),
                "violent_presence_s": round(pres, 1),
            }
            score = round(sum(WEIGHTS[k] * v for k, v in comp.items()), 1)
            comp["first_seen"] = round(min(t["t_start"] + offsets[t["source_id"]] for t in grp), 1)
            c.execute("UPDATE inc_people SET score=?, components=?, was_down=? WHERE id=?",
                      (score, json.dumps(comp), int(any(a["kind"] == "on_ground" for a in acts)), pid))
        rows = c.execute(
            """SELECT p.id FROM inc_people p WHERE p.incident_id=? ORDER BY p.score DESC,
               (SELECT SUM(t_end - t_start) FROM inc_tracks t WHERE t.person_id=p.id) DESC, p.id""", (iid,)).fetchall()
        for rank, (pid,) in enumerate(rows):
            c.execute("UPDATE inc_people SET rank=? WHERE id=?", (rank, pid))
