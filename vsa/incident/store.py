"""Storage for incident reviews (shares the app's SQLite database)."""
from __future__ import annotations

import json
import time

import numpy as np

SCHEMA = """
CREATE TABLE IF NOT EXISTS incidents (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    notes       TEXT,
    status      TEXT NOT NULL DEFAULT 'new',     -- new | analysing | ready | error
    progress    REAL NOT NULL DEFAULT 0,
    message     TEXT,
    settings    TEXT,                            -- JSON snapshot of analysis settings
    created_at  REAL NOT NULL,
    analysed_at REAL
);
CREATE TABLE IF NOT EXISTS incident_sources (
    incident_id INTEGER NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    source_id   INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    offset      REAL NOT NULL DEFAULT 0,         -- add to video time to get incident time
    sync_t      REAL,                            -- video time of the shared sync moment
    sha256      TEXT,
    PRIMARY KEY (incident_id, source_id)
);
CREATE TABLE IF NOT EXISTS inc_people (
    id          INTEGER PRIMARY KEY,
    incident_id INTEGER NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    label       TEXT NOT NULL,                   -- Person A, Person B, ...
    rank        INTEGER,
    score       REAL NOT NULL DEFAULT 0,
    components  TEXT,                            -- JSON breakdown of the score
    was_down    INTEGER NOT NULL DEFAULT 0,      -- was on the ground (possible victim)
    status      TEXT NOT NULL DEFAULT 'unreviewed', -- unreviewed | confirmed | dismissed
    notes       TEXT,
    thumb       TEXT
);
CREATE TABLE IF NOT EXISTS inc_tracks (
    id          INTEGER PRIMARY KEY,
    incident_id INTEGER NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    source_id   INTEGER NOT NULL,
    track_id    INTEGER NOT NULL,
    person_id   INTEGER REFERENCES inc_people(id) ON DELETE SET NULL,
    t_start     REAL NOT NULL,                   -- video time
    t_end       REAL NOT NULL,
    n_obs       INTEGER NOT NULL DEFAULT 0,
    embedding   BLOB,
    thumb       TEXT,
    stats       TEXT                             -- JSON
);
CREATE TABLE IF NOT EXISTS inc_actions (
    id          INTEGER PRIMARY KEY,
    incident_id INTEGER NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    track_row   INTEGER NOT NULL REFERENCES inc_tracks(id) ON DELETE CASCADE,
    target_row  INTEGER REFERENCES inc_tracks(id) ON DELETE SET NULL,
    source_id   INTEGER NOT NULL,
    kind        TEXT NOT NULL,                   -- strike | kick | on_ground
    t           REAL NOT NULL,                   -- video time
    t_end       REAL,
    strength    REAL,
    target_down INTEGER NOT NULL DEFAULT 0,
    frame       TEXT                             -- annotated key frame
);
CREATE TABLE IF NOT EXISTS inc_segments (
    id          INTEGER PRIMARY KEY,
    incident_id INTEGER NOT NULL REFERENCES incidents(id) ON DELETE CASCADE,
    source_id   INTEGER NOT NULL,
    t_start     REAL NOT NULL,
    t_end       REAL NOT NULL,
    score       REAL NOT NULL,
    peak_t      REAL,
    frame       TEXT,
    description TEXT
);
CREATE INDEX IF NOT EXISTS idx_inc_tracks ON inc_tracks(incident_id, source_id);
CREATE INDEX IF NOT EXISTS idx_inc_actions ON inc_actions(incident_id, track_row);
"""


class IncidentStore:
    def __init__(self, db):
        self.db = db
        with db.conn() as c:
            c.executescript(SCHEMA)

    # -- incidents -----------------------------------------------------------
    def create(self, name: str, notes: str | None, source_ids: list[int]) -> int:
        with self.db.conn() as c:
            iid = c.execute("INSERT INTO incidents (name, notes, created_at) VALUES (?,?,?)",
                            (name, notes, time.time())).lastrowid
            for sid in source_ids:
                c.execute("INSERT INTO incident_sources (incident_id, source_id) VALUES (?,?)", (iid, sid))
            return iid

    def update(self, iid: int, **fields):
        if "settings" in fields and not isinstance(fields["settings"], str):
            fields["settings"] = json.dumps(fields["settings"])
        cols = ", ".join(f"{k}=?" for k in fields)
        with self.db.conn() as c:
            c.execute(f"UPDATE incidents SET {cols} WHERE id=?", (*fields.values(), iid))

    def get(self, iid: int) -> dict | None:
        return self.db.one("SELECT * FROM incidents WHERE id=?", (iid,))

    def list(self) -> list[dict]:
        return self.db.query(
            """SELECT i.*, (SELECT COUNT(*) FROM incident_sources s WHERE s.incident_id=i.id) AS n_sources,
                      (SELECT COUNT(*) FROM inc_people p WHERE p.incident_id=i.id) AS n_people,
                      (SELECT COUNT(*) FROM inc_people p WHERE p.incident_id=i.id AND p.status='confirmed') AS n_confirmed
               FROM incidents i ORDER BY i.created_at DESC""")

    def delete(self, iid: int):
        with self.db.conn() as c:
            c.execute("DELETE FROM incidents WHERE id=?", (iid,))

    def sources(self, iid: int) -> list[dict]:
        return self.db.query(
            """SELECT s.*, x.offset, x.sync_t, x.sha256 FROM incident_sources x JOIN sources s ON s.id=x.source_id
               WHERE x.incident_id=? ORDER BY s.name""", (iid,))

    def set_source(self, iid: int, sid: int, **fields):
        cols = ", ".join(f"{k}=?" for k in fields)
        with self.db.conn() as c:
            c.execute(f"UPDATE incident_sources SET {cols} WHERE incident_id=? AND source_id=?",
                      (*fields.values(), iid, sid))

    def set_sync(self, iid: int, sid: int, sync_t: float):
        """Record the video time of the shared moment; offsets line every synced video up
        on the first synced video's clock."""
        self.set_source(iid, sid, sync_t=sync_t)
        rows = [r for r in self.sources(iid) if r["sync_t"] is not None]
        ref = min(rows, key=lambda r: r["id"])["sync_t"]
        for r in rows:
            self.set_source(iid, r["id"], offset=ref - r["sync_t"])

    # -- results -------------------------------------------------------------
    def clear_results(self, iid: int):
        with self.db.conn() as c:
            for t in ("inc_actions", "inc_segments", "inc_tracks", "inc_people"):
                c.execute(f"DELETE FROM {t} WHERE incident_id=?", (iid,))

    def add_track(self, iid, sid, track_id, t_start, t_end, n_obs, embedding, thumb, stats) -> int:
        blob = None if embedding is None else np.asarray(embedding, np.float32).tobytes()
        with self.db.conn() as c:
            return c.execute(
                """INSERT INTO inc_tracks (incident_id, source_id, track_id, t_start, t_end, n_obs, embedding, thumb, stats)
                   VALUES (?,?,?,?,?,?,?,?,?)""",
                (iid, sid, track_id, t_start, t_end, n_obs, blob, thumb, json.dumps(stats))).lastrowid

    def add_action(self, iid, track_row, target_row, sid, kind, t, t_end, strength, target_down, frame) -> int:
        with self.db.conn() as c:
            return c.execute(
                """INSERT INTO inc_actions (incident_id, track_row, target_row, source_id, kind, t, t_end, strength,
                   target_down, frame) VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (iid, track_row, target_row, sid, kind, t, t_end, strength, int(target_down), frame)).lastrowid

    def add_segment(self, iid, sid, t_start, t_end, score, peak_t, frame) -> int:
        with self.db.conn() as c:
            return c.execute(
                "INSERT INTO inc_segments (incident_id, source_id, t_start, t_end, score, peak_t, frame) VALUES (?,?,?,?,?,?,?)",
                (iid, sid, t_start, t_end, score, peak_t, frame)).lastrowid

    def set_segment_description(self, seg_id: int, text: str | None):
        with self.db.conn() as c:
            c.execute("UPDATE inc_segments SET description=? WHERE id=?", (text, seg_id))

    def tracks(self, iid: int) -> list[dict]:
        rows = self.db.query("SELECT * FROM inc_tracks WHERE incident_id=? ORDER BY source_id, t_start", (iid,))
        for r in rows:
            r["embedding"] = None if r["embedding"] is None else np.frombuffer(r["embedding"], np.float32)
            r["stats"] = json.loads(r["stats"] or "{}")
        return rows

    def actions(self, iid: int, person_id: int | None = None) -> list[dict]:
        sql = """SELECT a.*, t.person_id, tp.person_id AS target_person, s.name AS source_name, x.offset
                 FROM inc_actions a JOIN inc_tracks t ON t.id=a.track_row
                 LEFT JOIN inc_tracks tp ON tp.id=a.target_row
                 JOIN sources s ON s.id=a.source_id
                 JOIN incident_sources x ON x.incident_id=a.incident_id AND x.source_id=a.source_id
                 WHERE a.incident_id=?"""
        args: list = [iid]
        if person_id is not None:
            sql += " AND t.person_id=?"
            args.append(person_id)
        return self.db.query(sql + " ORDER BY a.t + x.offset", args)

    def segments(self, iid: int) -> list[dict]:
        return self.db.query(
            """SELECT g.*, s.name AS source_name, x.offset FROM inc_segments g JOIN sources s ON s.id=g.source_id
               JOIN incident_sources x ON x.incident_id=g.incident_id AND x.source_id=g.source_id
               WHERE g.incident_id=? ORDER BY g.t_start + x.offset""", (iid,))

    def add_person(self, iid, label, rank, score, components, was_down, thumb) -> int:
        with self.db.conn() as c:
            return c.execute(
                """INSERT INTO inc_people (incident_id, label, rank, score, components, was_down, thumb)
                   VALUES (?,?,?,?,?,?,?)""",
                (iid, label, rank, score, json.dumps(components), int(was_down), thumb)).lastrowid

    def assign_tracks(self, person_id: int, track_rows: list[int]):
        with self.db.conn() as c:
            c.executemany("UPDATE inc_tracks SET person_id=? WHERE id=?", [(person_id, r) for r in track_rows])

    def people(self, iid: int) -> list[dict]:
        rows = self.db.query(
            """SELECT p.*, (SELECT COUNT(DISTINCT source_id) FROM inc_tracks t WHERE t.person_id=p.id) AS n_cameras,
                      (SELECT GROUP_CONCAT(thumb, '|') FROM (SELECT thumb FROM inc_tracks t WHERE t.person_id=p.id
                        AND thumb IS NOT NULL ORDER BY n_obs DESC LIMIT 4)) AS thumbs
               FROM inc_people p WHERE p.incident_id=? ORDER BY p.rank""", (iid,))
        for r in rows:
            r["components"] = json.loads(r["components"] or "{}")
            r["thumbs"] = (r["thumbs"] or "").split("|") if r["thumbs"] else []
        return rows

    def person(self, pid: int) -> dict | None:
        r = self.db.one("SELECT * FROM inc_people WHERE id=?", (pid,))
        if r:
            r["components"] = json.loads(r["components"] or "{}")
        return r

    def person_tracks(self, pid: int) -> list[dict]:
        return self.db.query(
            """SELECT t.id, t.source_id, t.track_id, t.t_start, t.t_end, t.n_obs, t.thumb, s.name AS source_name, x.offset
               FROM inc_tracks t JOIN sources s ON s.id=t.source_id
               JOIN incident_sources x ON x.incident_id=t.incident_id AND x.source_id=t.source_id
               WHERE t.person_id=? ORDER BY t.t_start + x.offset""", (pid,))

    def review(self, pid: int, status: str | None = None, notes: str | None = None):
        fields = {}
        if status is not None:
            if status not in ("unreviewed", "confirmed", "dismissed"):
                raise ValueError("bad status")
            fields["status"] = status
        if notes is not None:
            fields["notes"] = notes
        if fields:
            cols = ", ".join(f"{k}=?" for k in fields)
            with self.db.conn() as c:
                c.execute(f"UPDATE inc_people SET {cols} WHERE id=?", (*fields.values(), pid))
