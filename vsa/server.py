"""Local web dashboard.  Run:  .venv/bin/uvicorn vsa.server:app --port 8000"""
from __future__ import annotations

import csv
import io
import json
import logging
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel

from . import RELEASE_DATE, __version__, licensing
from .config import load_config
from .db import DB
from .manager import Manager
from .pipeline.detect import pick_device

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

HERE = Path(__file__).parent
cfg = load_config()
DATA = Path(cfg["data_dir"])
db = DB(DATA / "vsa.db")
manager = Manager(cfg, db)
FACES_WANTED = bool(cfg["faces"]["enabled"])


def apply_licence():
    """Face recognition is a licensed add-on: switch it off for this run if the licence lacks it."""
    cfg["faces"]["enabled"] = FACES_WANTED and manager.licence["faces"]


apply_licence()


@asynccontextmanager
async def lifespan(_app):
    manager.start()
    yield
    manager.shutdown()


app = FastAPI(title="SceneSift", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
app.mount("/thumbs", StaticFiles(directory=DATA / "thumbs"), name="thumbs")
templates = Jinja2Templates(directory=HERE / "templates")


def page(request: Request, name: str, **ctx):
    return templates.TemplateResponse(request, name, {"faces_enabled": cfg["faces"]["enabled"], "faces_wanted": FACES_WANTED,
                                                      "lic": manager.licence, **ctx})


# -- pages ---------------------------------------------------------------------
@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return page(request, "index.html", active="sources")


@app.get("/source/{sid}", response_class=HTMLResponse)
def source_page(request: Request, sid: int):
    src = db.get_source(sid)
    if not src:
        raise HTTPException(404, "No such source")
    return page(request, "source.html", active="sources", src=src)


@app.get("/search", response_class=HTMLResponse)
def search_page(request: Request):
    return page(request, "search.html", active="search", sources=db.list_sources())


@app.get("/summary", response_class=HTMLResponse)
def summary_page(request: Request):
    return page(request, "summary.html", active="summary")


@app.get("/incidents", response_class=HTMLResponse)
def incidents_page(request: Request):
    files = [s for s in db.list_sources() if s["kind"] == "file"]
    return page(request, "incidents.html", active="incidents", files=files)


@app.get("/incident/{iid}", response_class=HTMLResponse)
def incident_page(request: Request, iid: int):
    inc = manager.incidents.get(iid)
    if not inc:
        raise HTTPException(404, "No such incident")
    return page(request, "incident.html", active="incidents", inc=inc)


@app.get("/people", response_class=HTMLResponse)
def people_page(request: Request):
    return page(request, "people.html", active="people")


@app.get("/licence", response_class=HTMLResponse)
def licence_page(request: Request):
    return page(request, "licence.html", active="licence", version=__version__, release_date=RELEASE_DATE,
                editions=licensing.EDITIONS)


# -- licence -------------------------------------------------------------------
def _licence_public(st: dict) -> dict:
    lic = st.get("licence") or {}
    return {k: v for k, v in st.items() if k != "licence"} | {
        "details": {k: lic[k] for k in licensing.FIELDS if k in lic},
        "version": __version__, "release_date": RELEASE_DATE,
        "cameras_running": len(manager.cameras),
    }


@app.get("/api/licence")
def get_licence():
    return _licence_public(manager.licence)


@app.post("/api/licence")
async def install_licence(file: UploadFile = File(...)):
    text = (await file.read(65536)).decode("utf-8", "replace")
    st = licensing.status(text)
    if not st["licensed"]:
        raise HTTPException(400, st["message"])
    dest = licensing.default_path(cfg)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text)
    manager.reload_licence()
    faces_before = cfg["faces"]["enabled"]
    apply_licence()
    out = _licence_public(manager.licence)
    out["restart_needed"] = cfg["faces"]["enabled"] != faces_before
    return out


# -- status / sources ----------------------------------------------------------
@app.get("/api/status")
def status():
    d = manager.describer
    return {
        "device": pick_device(cfg["detect"]["device"]),
        "describe": {"enabled": cfg["describe"]["enabled"], "available": d.available, "message": d.message},
        "ocr": cfg["ocr"]["enabled"],
        "faces": cfg["faces"]["enabled"],
        "pending_descriptions": db.one("SELECT COUNT(*) AS n FROM events WHERE desc_status='pending'")["n"],
        "licence": {k: manager.licence[k] for k in ("state", "licensed", "edition", "banner")},
    }


@app.get("/api/sources")
def sources():
    return db.list_sources()


class ScanReq(BaseModel):
    path: str


@app.post("/api/sources/scan")
def scan(req: ScanReq):
    p = Path(req.path).expanduser()
    if p.is_file():
        return {"added": [manager.add_file(p)]}
    if not p.is_dir():
        raise HTTPException(400, f"Not a file or folder: {p}")
    ids = manager.scan_folder(p)
    return {"added": ids, "message": f"{len(ids)} video file(s) found"}


_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


@app.post("/api/sources/upload")
async def upload(files: list[UploadFile] = File(...)):
    ids = []
    for f in files:
        name = _SAFE.sub("_", Path(f.filename or "upload").name)
        if Path(name).suffix.lower() not in cfg["video_extensions"]:
            raise HTTPException(400, f"{name}: not a supported video type")
        dest = DATA / "uploads" / f"{int(time.time())}_{name}"
        with dest.open("wb") as out:
            while chunk := await f.read(1 << 20):
                out.write(chunk)
        ids.append(manager.add_file(dest))
    return {"added": ids}


class CameraReq(BaseModel):
    name: str
    url: str


@app.post("/api/sources/camera")
def add_camera(req: CameraReq):
    if not req.name.strip() or not req.url.strip():
        raise HTTPException(400, "Name and URL are required")
    return {"id": manager.add_camera(req.name.strip(), req.url.strip())}


@app.post("/api/sources/{sid}/{action}")
def source_action(sid: int, action: str):
    src = db.get_source(sid)
    if not src:
        raise HTTPException(404)
    if action == "reprocess" and src["kind"] == "file":
        manager.submit_file(sid)
    elif action == "stop":
        manager.stop_camera(sid) if src["kind"] == "camera" else manager.stop_file(sid)
    elif action == "start" and src["kind"] == "camera":
        db.update_source(sid, enabled=1, error=None)
        if not manager.start_camera(sid):
            raise HTTPException(403, manager.camera_limit_message())
    else:
        raise HTTPException(400, "Unknown action")
    return {"ok": True}


@app.delete("/api/sources/{sid}")
def delete_source(sid: int):
    manager.remove_source(sid)
    return {"ok": True}


@app.get("/video/{sid}")
def video(sid: int):
    src = db.get_source(sid)
    if not src or src["kind"] != "file" or not Path(src["location"]).exists():
        raise HTTPException(404)
    from .pipeline.decode import playback_path

    return FileResponse(playback_path(cfg["data_dir"], src))  # supports HTTP range requests for seeking


@app.get("/snapshot/{sid}")
def snapshot(sid: int):
    p = DATA / "snapshots" / f"{sid}.jpg"
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, headers={"Cache-Control": "no-store"})


# -- events --------------------------------------------------------------------
def _parse_time(v: str | None) -> float | None:
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        return datetime.fromisoformat(v).timestamp()


def _filters(request: Request) -> dict:
    qp = request.query_params
    split = lambda k: [x for x in qp.get(k, "").split(",") if x] or None  # noqa: E731
    return dict(
        source_id=qp.get("source_id") or None, types=split("type"), labels=split("label"),
        q=qp.get("q") or None, wall_from=_parse_time(qp.get("from")), wall_to=_parse_time(qp.get("to")),
        order=qp.get("order", "asc"),
    )


@app.get("/api/events")
def events(request: Request, limit: int = 500, offset: int = 0):
    return db.search_events(**_filters(request), limit=min(limit, 5000), offset=offset)


EXPORT_COLS = ["id", "source_name", "type", "label", "text", "description", "confidence", "t_start", "t_end",
               "wall_start_iso", "track_id", "thumb"]


@app.get("/api/export")
def export(request: Request, format: str = "csv"):
    rows = db.search_events(**_filters(request), limit=1_000_000)
    for r in rows:
        r["wall_start_iso"] = datetime.fromtimestamp(r["wall_start"]).isoformat(timespec="seconds") if r["wall_start"] else ""
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    if format == "json":
        return Response(json.dumps(rows, default=str, indent=1), media_type="application/json",
                        headers={"Content-Disposition": f'attachment; filename="events-{stamp}.json"'})
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=EXPORT_COLS, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="events-{stamp}.csv"'})


@app.get("/api/summary")
def summary(source_id: int | None = None):
    return db.summary(source_id)


# -- people (face recognition, opt-in) -----------------------------------------
def _face_engine():
    from .pipeline.faces import FaceEngine

    return FaceEngine.shared(DATA / "models")


@app.get("/api/identities")
def identities():
    return db.list_identities()


async def _enrol(identity_id: int, files: list[UploadFile]) -> tuple[int, list[str]]:
    from .pipeline.faces import enrol_image

    _need_faces_licence()
    engine, ok, bad = _face_engine(), 0, []
    for f in files:
        data = np.frombuffer(await f.read(), np.uint8)
        img = cv2.imdecode(data, cv2.IMREAD_COLOR)
        if img is None or not enrol_image(engine, db, identity_id, img, DATA / "thumbs" / "people"):
            bad.append(f.filename or "photo")
        else:
            ok += 1
    return ok, bad


def _need_faces_licence():
    if not manager.licence["faces"]:
        raise HTTPException(403, f"Face recognition is a licensed add-on. Enrolled people stay listed. {licensing.CONTACT}.")


@app.post("/api/identities")
async def create_identity(name: str = Form(...), notes: str = Form(""), files: list[UploadFile] = File(...)):
    _need_faces_licence()
    name = name.strip()
    if not name:
        raise HTTPException(400, "Name is required")
    if db.one("SELECT id FROM identities WHERE kind='known' AND name=?", (name,)):
        raise HTTPException(400, f"{name} is already enrolled: add photos to that person instead")
    iid = db.add_identity(name, "known", notes or None)
    ok, bad = await _enrol(iid, files)
    if not ok:
        db.delete_identity(iid)
        raise HTTPException(400, "No clear face found in the photo(s). Use a sharp, front-facing photo.")
    return {"id": iid, "added": ok, "no_face": bad}


@app.post("/api/identities/{iid}/photos")
async def add_photos(iid: int, files: list[UploadFile] = File(...)):
    if not db.one("SELECT id FROM identities WHERE id=?", (iid,)):
        raise HTTPException(404)
    ok, bad = await _enrol(iid, files)
    return {"added": ok, "no_face": bad}


class RenameReq(BaseModel):
    name: str


@app.post("/api/identities/{iid}/rename")
def rename_identity(iid: int, req: RenameReq):
    if not req.name.strip():
        raise HTTPException(400, "Name is required")
    return {"id": db.rename_identity(iid, req.name)}


@app.delete("/api/identities/{iid}")
def delete_identity(iid: int):
    db.delete_identity(iid)
    return {"ok": True}


@app.exception_handler(ValueError)
def value_error(_req, exc):
    return JSONResponse({"detail": str(exc)}, status_code=400)


# -- incident review -----------------------------------------------------------
class IncidentReq(BaseModel):
    name: str
    notes: str = ""
    source_ids: list[int]


@app.get("/api/incidents")
def list_incidents():
    return manager.incidents.list()


def _need_incident_licence():
    if not manager.licence["incident_review"]:
        raise HTTPException(403, f"Incident analysis needs a Professional or Site licence ({manager.licence['edition']} "
                                 f"now). Existing incidents and evidence packs stay available. {licensing.CONTACT}.")


@app.post("/api/incidents")
def create_incident(req: IncidentReq):
    _need_incident_licence()
    if not req.name.strip() or not req.source_ids:
        raise HTTPException(400, "Give the incident a name and choose at least one recording")
    for sid in req.source_ids:
        s = db.get_source(sid)
        if not s or s["kind"] != "file":
            raise HTTPException(400, "Incidents use recorded files only")
    return {"id": manager.incidents.create(req.name.strip(), req.notes or None, req.source_ids)}


@app.get("/api/incidents/{iid}")
def get_incident(iid: int):
    st = manager.incidents
    inc = st.get(iid)
    if not inc:
        raise HTTPException(404)
    return {"incident": inc, "sources": st.sources(iid), "people": st.people(iid), "segments": st.segments(iid)}


@app.delete("/api/incidents/{iid}")
def delete_incident(iid: int):
    manager.stop_incident(iid)
    manager.incidents.delete(iid)
    import shutil

    shutil.rmtree(DATA / "thumbs" / "incidents" / str(iid), ignore_errors=True)
    return {"ok": True}


class SyncReq(BaseModel):
    source_id: int
    sync_t: float | None = None
    offset: float | None = None


@app.post("/api/incidents/{iid}/sync")
def sync_incident(iid: int, req: SyncReq):
    st = manager.incidents
    if req.sync_t is not None:
        st.set_sync(iid, req.source_id, req.sync_t)
    elif req.offset is not None:
        st.set_source(iid, req.source_id, offset=req.offset, sync_t=None)
    return {"sources": st.sources(iid)}


@app.post("/api/incidents/{iid}/analyse")
def analyse_incident(iid: int):
    if not manager.incidents.get(iid):
        raise HTTPException(404)
    _need_incident_licence()
    if not manager.analyse_incident(iid):
        raise HTTPException(409, "Already analysing")
    return {"ok": True}


@app.post("/api/incidents/{iid}/stop")
def stop_incident(iid: int):
    manager.stop_incident(iid)
    return {"ok": True}


@app.get("/api/incidents/{iid}/people/{pid}")
def incident_person(iid: int, pid: int):
    st = manager.incidents
    p = st.person(pid)
    if not p or p["incident_id"] != iid:
        raise HTTPException(404)
    return {"person": p, "tracks": st.person_tracks(pid), "actions": st.actions(iid, pid)}


class ReviewReq(BaseModel):
    status: str | None = None
    notes: str | None = None


@app.post("/api/incidents/{iid}/people/{pid}")
def review_person(iid: int, pid: int, req: ReviewReq):
    manager.incidents.review(pid, req.status, req.notes)
    return {"ok": True}


class MergeReq(BaseModel):
    into: int


@app.post("/api/incidents/{iid}/people/{pid}/merge")
def merge_person(iid: int, pid: int, req: MergeReq):
    from .incident.analyze import merge_people

    if pid == req.into:
        raise HTTPException(400, "Choose a different person")
    merge_people(manager.incidents, iid, pid, req.into)
    return {"ok": True}


class ExportReq(BaseModel):
    reviewer: str = ""


@app.post("/api/incidents/{iid}/export")
def export_incident(iid: int, req: ExportReq):
    from .incident.evidence import build_pack

    z = build_pack(cfg, manager.incidents, iid, req.reviewer.strip())
    return {"zip": f"/exports/{z.name}", "report": f"/exports/{z.stem}/report.html"}


@app.get("/exports/{path:path}")
def exports(path: str):
    base = (DATA / "exports").resolve()
    p = (base / path).resolve()
    if not p.is_relative_to(base) or not p.is_file():
        raise HTTPException(404)
    return FileResponse(p)
