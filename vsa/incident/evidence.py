"""Evidence pack: a self-contained folder (and zip) for handing to police.

Contains only persons a reviewer marked as confirmed. Original videos are never modified;
their SHA-256 hashes are recorded so the excerpts can be checked against the originals.
"""
from __future__ import annotations

import hashlib
import html
import json
import platform
import shutil
import time
import zipfile
from datetime import datetime
from pathlib import Path

import cv2

from .analyze import WEIGHTS, sha256_file
from .store import IncidentStore

DISCLAIMER = (
    "This pack was produced with automated video analysis software to help locate footage. "
    "Persons are labelled with arbitrary letters, not identified. Flags such as 'possible strike' are "
    "automated cues that a human reviewer has checked against the footage; they are not findings of fact "
    "and do not establish identity, intent or guilt. The original recordings are the primary evidence."
)

KIND_TEXT = {"strike": "Possible strike", "kick": "Possible kick", "on_ground": "On the ground"}
COMP_TEXT = {"strikes": "Possible strikes", "kicks": "Possible kicks",
             "on_downed": "Strikes/kicks at a person on the ground", "initiated": "First to act in a violent segment",
             "near_down_s": "Seconds close to a person on the ground", "violent_presence_s": "Seconds present during violence"}


def _fmt(t: float) -> str:
    t = max(0.0, t)
    m, s = divmod(t, 60)
    h, m = divmod(int(m), 60)
    return f"{h}:{m:02d}:{s:05.2f}" if h else f"{m}:{s:05.2f}"


def _img(path: str | None, link: bool = False) -> str:
    if not path:
        return ""
    tag = f'<img src="{path}">'
    return f'<a href="{path}">{tag}</a>' if link else tag


def _cut_clip(src: str, t0: float, t1: float, dest: Path) -> bool:
    cap = cv2.VideoCapture(src)
    if not cap.isOpened():
        return False
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    cap.set(cv2.CAP_PROP_POS_MSEC, max(0.0, t0) * 1000)
    ok, frame = cap.read()
    if not ok:
        return False
    h, w = frame.shape[:2]
    out = cv2.VideoWriter(str(dest), cv2.VideoWriter_fourcc(*"avc1"), fps, (w, h))
    if not out.isOpened():
        out = cv2.VideoWriter(str(dest), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    n = int((t1 - max(0.0, t0)) * fps)
    for _ in range(n):
        out.write(frame)
        ok, frame = cap.read()
        if not ok:
            break
    out.release()
    cap.release()
    return dest.exists() and dest.stat().st_size > 0


def build_pack(cfg: dict, store: IncidentStore, iid: int, reviewer: str = "") -> Path:
    inc = store.get(iid)
    people = [p for p in store.people(iid) if p["status"] == "confirmed"]
    if not people:
        raise ValueError("Confirm at least one person after reviewing their footage before exporting.")
    data = Path(cfg["data_dir"])
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    root = data / "exports" / f"incident-{iid}-{stamp}"
    (root / "frames").mkdir(parents=True)
    (root / "clips").mkdir()
    sources = store.sources(iid)
    by_sid = {s["id"]: s for s in sources}
    clip_s = float(cfg["incident"]["clip_seconds"])

    # re-hash originals now: shows they are unchanged since analysis
    for s in sources:
        s["sha256_now"] = sha256_file(s["location"])

    def copy_frame(rel: str | None) -> str | None:
        if not rel:
            return None
        srcp = data / "thumbs" / rel
        if not srcp.exists():
            return None
        dst = root / "frames" / srcp.name
        if not dst.exists():
            shutil.copy2(srcp, dst)
        return f"frames/{srcp.name}"

    labels = {p["id"]: p["label"] for p in store.people(iid)}
    sections = []
    for p in people:
        tracks = store.person_tracks(p["id"])
        acts = store.actions(iid, p["id"])
        rows, clips = [], []
        for i, a in enumerate(acts):
            s = by_sid[a["source_id"]]
            frame = copy_frame(a["frame"])
            clip = None
            if a["kind"] in ("strike", "kick") and len(clips) < 6:
                name = f"{p['label'].replace(' ', '_')}_{i + 1}_{a['kind']}.mp4"
                if _cut_clip(s["location"], a["t"] - clip_s, a["t"] + clip_s, root / "clips" / name):
                    clip = f"clips/{name}"
                    clips.append(clip)
            target = labels.get(a["target_person"]) if a["target_person"] else None
            rows.append(
                f"<tr><td>{_fmt(a['t'] + a['offset'])}</td><td>{html.escape(s['name'])}<br><span class=m>"
                f"video {_fmt(a['t'])}</span></td><td>{KIND_TEXT.get(a['kind'], a['kind'])}"
                f"{' towards ' + html.escape(target) if target else ''}{' (person on ground)' if a['target_down'] else ''}</td>"
                f"<td>{_img(frame, link=True)}</td>"
                f"<td>{'<a href=\"' + clip + '\">clip</a>' if clip else ''}</td></tr>")
        seen = "".join(
            f"<li>{html.escape(t['source_name'])}: video {_fmt(t['t_start'])}–{_fmt(t['t_end'])} "
            f"(incident time {_fmt(t['t_start'] + t['offset'])}–{_fmt(t['t_end'] + t['offset'])})</li>" for t in tracks)
        thumbs = "".join(f'<img class=t src="{copy_frame(t["thumb"])}">' for t in tracks[:6] if t["thumb"])
        comp = "".join(f"<tr><td>{COMP_TEXT[k]}</td><td class=n>{p['components'].get(k, 0)}</td>"
                       f"<td class=n>× {w:g}</td></tr>" for k, w in WEIGHTS.items())
        sections.append(f"""
<section class=person>
  <h2>{html.escape(p['label'])}{' <span class=tag>was on the ground (possible victim)</span>' if p['was_down'] else ''}</h2>
  <div class=thumbs>{thumbs}</div>
  <p><b>Reviewer notes:</b> {html.escape(p['notes'] or '—')}</p>
  <h3>Seen on</h3><ul>{seen}</ul>
  <h3>Why flagged (score {p['score']:g})</h3><table class=c>{comp}</table>
  <h3>Timeline</h3>
  <table><tr><th>Incident time</th><th>Camera</th><th>Event</th><th>Frame</th><th>Clip</th></tr>{''.join(rows) or '<tr><td colspan=5>No actions recorded</td></tr>'}</table>
</section>""")

    segs = store.segments(iid)
    seg_rows = "".join(
        f"<tr><td>{_fmt(g['t_start'] + g['offset'])}–{_fmt(g['t_end'] + g['offset'])}</td><td>{html.escape(g['source_name'])}</td>"
        f"<td class=n>{g['score']:g}</td><td>{html.escape(g['description'] or '')}</td>"
        f"<td>{_img(copy_frame(g['frame']))}</td></tr>" for g in segs)
    src_rows = "".join(
        f"<tr><td>{html.escape(s['name'])}</td><td class=m>{html.escape(s['location'])}</td><td>{_fmt(s['duration'] or 0)}</td>"
        f"<td class=n>{s['offset']:+.2f}s</td><td class=m>{s['sha256']}</td>"
        f"<td>{'unchanged' if s['sha256'] == s['sha256_now'] else '<b style=color:#b00>CHANGED since analysis</b>'}</td></tr>"
        for s in sources)
    settings = json.loads(inc["settings"] or "{}")
    report = f"""<!doctype html><html lang=en><head><meta charset=utf-8>
<title>Evidence pack: {html.escape(inc['name'])}</title>
<style>
 body{{font:14px/1.45 -apple-system,Segoe UI,Arial,sans-serif;color:#111;max-width:1100px;margin:24px auto;padding:0 20px}}
 h1{{font-size:22px}} h2{{font-size:18px;border-bottom:2px solid #222;padding-bottom:4px;margin-top:36px}} h3{{font-size:14px;margin:16px 0 6px}}
 table{{border-collapse:collapse;width:100%;margin:6px 0}} th,td{{border:1px solid #ccc;padding:5px 7px;text-align:left;vertical-align:top}}
 th{{background:#f2f2f2}} td img{{max-width:220px;display:block}} .n{{text-align:right}} .m{{font-family:Menlo,monospace;font-size:11px;word-break:break-all;color:#444}}
 .disc{{border:2px solid #b07d00;background:#fff8e1;padding:10px 14px}} .tag{{font-size:12px;background:#e3f2fd;padding:2px 8px;border-radius:4px;font-weight:normal}}
 .thumbs img.t{{height:150px;margin:0 6px 6px 0;border:1px solid #ccc}} table.c{{width:auto}} .person{{page-break-before:always}}
</style></head><body>
<h1>Evidence pack: {html.escape(inc['name'])}</h1>
<p>Generated {datetime.now().strftime('%d %B %Y %H:%M:%S')}{' by ' + html.escape(reviewer) if reviewer else ''}.
 Incident notes: {html.escape(inc['notes'] or '—')}</p>
<p class=disc>{DISCLAIMER}</p>
<h2 style="page-break-before:avoid">Source recordings</h2>
<p>Incident time is the shared timeline after aligning the recordings (offset = added to each video's own time).</p>
<table><tr><th>File</th><th>Original location</th><th>Length</th><th>Offset</th><th>SHA-256 at analysis</th><th>Check now</th></tr>{src_rows}</table>
<h2 style="page-break-before:avoid">Violent segments detected</h2>
<table><tr><th>Incident time</th><th>Camera</th><th>Activity score</th><th>Automated description</th><th>Frame</th></tr>{seg_rows or '<tr><td colspan=5>None</td></tr>'}</table>
<h2 style="page-break-before:avoid">Persons of interest confirmed by reviewer ({len(people)})</h2>
<p>Red box in frames: person acting. Orange box: person acted towards. Clips are re-encoded excerpts of
 ±{clip_s:g}s around each event; times refer to the original files above.</p>
{''.join(sections)}
<h2>Method and limitations</h2>
<ul>
 <li>People were detected and their body posture estimated with a YOLO11 pose model, then tracked frame to frame.</li>
 <li>“Possible strike/kick”: a wrist or ankle moving faster than {settings.get('incident', {}).get('strike_speed', '?')} torso-lengths per second,
  ending within reach of another person. Hugs, waving, pushing through a crowd or sport can also trigger this.</li>
 <li>“On the ground”: body horizontal for at least one second.</li>
 <li>The same person was linked across cameras and broken tracks by clothing and build (appearance re-identification),
  not by face. Links can be wrong when people dress alike; letters can split one person or merge two.</li>
 <li>Recording alignment was set manually by the reviewer from a shared moment in each recording.</li>
 <li>Software: SceneSift, Python {platform.python_version()}, settings: <span class=m>{html.escape(json.dumps(settings))}</span></li>
</ul>
</body></html>"""
    (root / "report.html").write_text(report, encoding="utf-8")

    manifest = {"incident": inc["name"], "generated": time.time(), "sources": [
        {"file": s["name"], "location": s["location"], "sha256": s["sha256"], "sha256_at_export": s["sha256_now"],
         "offset_seconds": s["offset"]} for s in sources], "files": {}}
    for f in sorted(root.rglob("*")):
        if f.is_file():
            manifest["files"][str(f.relative_to(root))] = hashlib.sha256(f.read_bytes()).hexdigest()
    (root / "manifest.json").write_text(json.dumps(manifest, indent=1))
    (root / "README.txt").write_text(
        f"Evidence pack: {inc['name']}\n\nOpen report.html in a web browser (it can be printed to PDF).\n"
        "manifest.json lists the SHA-256 hash of every file in this pack and of each original recording.\n\n"
        + DISCLAIMER + "\n")
    zpath = root.with_suffix(".zip")
    with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(root.rglob("*")):
            if f.is_file():
                z.write(f, f"{root.name}/{f.relative_to(root)}")
    return zpath
