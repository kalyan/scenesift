"""SQLite storage: sources, events and a full-text index over labels, text and descriptions.

Time fields on events:
  t_start / t_end   seconds into the video for files; Unix epoch seconds for live cameras
  wall_start        Unix epoch seconds (for files: estimated recording start + offset)
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import numpy as np

SCHEMA = """
CREATE TABLE IF NOT EXISTS sources (
    id          INTEGER PRIMARY KEY,
    kind        TEXT NOT NULL CHECK (kind IN ('file', 'camera')),
    name        TEXT NOT NULL,
    location    TEXT NOT NULL,           -- file path or stream URL
    status      TEXT NOT NULL DEFAULT 'queued',
    progress    REAL NOT NULL DEFAULT 0,
    error       TEXT,
    fps         REAL,
    duration    REAL,
    width       INTEGER,
    height      INTEGER,
    base_time   REAL,                    -- epoch of t=0 for files
    enabled     INTEGER NOT NULL DEFAULT 1,
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL,
    UNIQUE (kind, location)
);

CREATE TABLE IF NOT EXISTS events (
    id           INTEGER PRIMARY KEY,
    source_id    INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
    type         TEXT NOT NULL,          -- motion | object | plate | text
    label        TEXT,                   -- e.g. person, car, motion, plate
    t_start      REAL NOT NULL,
    t_end        REAL NOT NULL,
    wall_start   REAL,
    confidence   REAL,
    track_id     INTEGER,
    text         TEXT,                   -- OCR text (plates, signs)
    description  TEXT,                   -- vision-model description
    desc_status  TEXT,                   -- NULL | pending | done | failed
    thumb        TEXT,                   -- path relative to data/thumbs
    extra        TEXT                    -- JSON
);
CREATE INDEX IF NOT EXISTS idx_events_source ON events(source_id, t_start);
CREATE INDEX IF NOT EXISTS idx_events_wall ON events(wall_start);
CREATE INDEX IF NOT EXISTS idx_events_desc ON events(desc_status);

CREATE VIRTUAL TABLE IF NOT EXISTS events_fts USING fts5(
    label, text, description, content='events', content_rowid='id', tokenize='unicode61'
);
CREATE TRIGGER IF NOT EXISTS events_ai AFTER INSERT ON events BEGIN
    INSERT INTO events_fts(rowid, label, text, description)
    VALUES (new.id, new.label, new.text, new.description);
END;
CREATE TRIGGER IF NOT EXISTS events_ad AFTER DELETE ON events BEGIN
    INSERT INTO events_fts(events_fts, rowid, label, text, description)
    VALUES ('delete', old.id, old.label, old.text, old.description);
END;
CREATE TRIGGER IF NOT EXISTS events_au AFTER UPDATE ON events BEGIN
    INSERT INTO events_fts(events_fts, rowid, label, text, description)
    VALUES ('delete', old.id, old.label, old.text, old.description);
    INSERT INTO events_fts(rowid, label, text, description)
    VALUES (new.id, new.label, new.text, new.description);
END;

CREATE TABLE IF NOT EXISTS identities (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('known', 'unknown')),
    notes       TEXT,
    created_at  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS face_embeddings (
    id           INTEGER PRIMARY KEY,
    identity_id  INTEGER NOT NULL REFERENCES identities(id) ON DELETE CASCADE,
    embedding    BLOB NOT NULL,
    thumb        TEXT,
    origin       TEXT NOT NULL,           -- enrol | auto
    created_at   REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_emb_identity ON face_embeddings(identity_id);
"""

EVENT_COLS = ("source_id", "type", "label", "t_start", "t_end", "wall_start", "confidence",
              "track_id", "text", "description", "desc_status", "thumb", "extra")


def _fts_query(q: str) -> str | None:
    """Turn free text into an FTS5 query: every word must match as a prefix."""
    words = re.findall(r"\w+", q, flags=re.UNICODE)
    if not words:
        return None
    return " ".join(f'"{w}"*' for w in words)


class DB:
    def __init__(self, path: str | Path):
        self.path = str(path)
        self._local = threading.local()
        self._write_lock = threading.Lock()
        with self.conn() as c:
            c.executescript(SCHEMA)

    # -- connection handling -------------------------------------------------
    def _connect(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA foreign_keys=ON")
            c.execute("PRAGMA busy_timeout=30000")
            self._local.conn = c
        return c

    @contextmanager
    def conn(self):
        c = self._connect()
        with self._write_lock:
            try:
                yield c
                c.commit()
            except Exception:
                c.rollback()
                raise

    def query(self, sql: str, args=()) -> list[dict]:
        return [dict(r) for r in self._connect().execute(sql, args).fetchall()]

    def one(self, sql: str, args=()) -> dict | None:
        r = self._connect().execute(sql, args).fetchone()
        return dict(r) if r else None

    # -- sources -------------------------------------------------------------
    def upsert_source(self, kind: str, name: str, location: str) -> int:
        now = time.time()
        with self.conn() as c:
            row = c.execute("SELECT id FROM sources WHERE kind=? AND location=?", (kind, location)).fetchone()
            if row:
                return row["id"]
            cur = c.execute(
                "INSERT INTO sources (kind, name, location, status, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                (kind, name, location, "queued" if kind == "file" else "stopped", now, now),
            )
            return cur.lastrowid

    def update_source(self, source_id: int, **fields) -> None:
        if not fields:
            return
        fields["updated_at"] = time.time()
        cols = ", ".join(f"{k}=?" for k in fields)
        with self.conn() as c:
            c.execute(f"UPDATE sources SET {cols} WHERE id=?", (*fields.values(), source_id))

    def get_source(self, source_id: int) -> dict | None:
        return self.one("SELECT * FROM sources WHERE id=?", (source_id,))

    def list_sources(self) -> list[dict]:
        return self.query(
            """SELECT s.*,
                      (SELECT COUNT(*) FROM events e WHERE e.source_id=s.id) AS n_events,
                      (SELECT COUNT(*) FROM events e WHERE e.source_id=s.id AND e.type='object' AND e.label='person') AS n_people,
                      (SELECT COUNT(*) FROM events e WHERE e.source_id=s.id AND e.type='object' AND e.label!='person') AS n_vehicles,
                      (SELECT COUNT(*) FROM events e WHERE e.source_id=s.id AND e.type='plate') AS n_plates
               FROM sources s ORDER BY s.kind, s.created_at DESC"""
        )

    def delete_source(self, source_id: int) -> None:
        with self.conn() as c:
            c.execute("DELETE FROM events WHERE source_id=?", (source_id,))
            c.execute("DELETE FROM sources WHERE id=?", (source_id,))

    def clear_events(self, source_id: int) -> None:
        with self.conn() as c:
            c.execute("DELETE FROM events WHERE source_id=?", (source_id,))

    # -- events --------------------------------------------------------------
    def add_event(self, **ev) -> int:
        if isinstance(ev.get("extra"), (dict, list)):
            ev["extra"] = json.dumps(ev["extra"])
        vals = [ev.get(k) for k in EVENT_COLS]
        with self.conn() as c:
            cur = c.execute(
                f"INSERT INTO events ({', '.join(EVENT_COLS)}) VALUES ({', '.join('?' * len(EVENT_COLS))})", vals
            )
            return cur.lastrowid

    def set_description(self, event_id: int, description: str | None, status: str) -> None:
        with self.conn() as c:
            c.execute("UPDATE events SET description=?, desc_status=? WHERE id=?", (description, status, event_id))

    def next_pending_description(self) -> dict | None:
        return self.one(
            "SELECT id, thumb FROM events WHERE desc_status='pending' AND thumb IS NOT NULL ORDER BY id LIMIT 1"
        )

    def search_events(self, *, source_id=None, types=None, labels=None, q=None, wall_from=None,
                      wall_to=None, limit=500, offset=0, order="asc") -> list[dict]:
        where, args = [], []
        if source_id:
            where.append("e.source_id=?")
            args.append(int(source_id))
        if types:
            where.append(f"e.type IN ({','.join('?' * len(types))})")
            args += list(types)
        if labels:
            where.append(f"e.label IN ({','.join('?' * len(labels))})")
            args += list(labels)
        if wall_from is not None:
            where.append("e.wall_start >= ?")
            args.append(float(wall_from))
        if wall_to is not None:
            where.append("e.wall_start <= ?")
            args.append(float(wall_to))
        if q and q.strip():
            fts = _fts_query(q)
            compact = re.sub(r"[^0-9A-Za-z]", "", q).upper()
            parts = []
            if fts:
                parts.append("e.id IN (SELECT rowid FROM events_fts WHERE events_fts MATCH ?)")
                args.append(fts)
            if compact:
                # plate fragments match even across spaces: "B12C" finds "AB12 CDE"
                parts.append("REPLACE(UPPER(COALESCE(e.text,'')),' ','') LIKE ?")
                args.append(f"%{compact}%")
            if parts:
                where.append("(" + " OR ".join(parts) + ")")
        sql = ("SELECT e.*, s.name AS source_name, s.kind AS source_kind FROM events e "
               "JOIN sources s ON s.id=e.source_id")
        if where:
            sql += " WHERE " + " AND ".join(where)
        direction = "DESC" if order == "desc" else "ASC"
        sql += f" ORDER BY e.wall_start {direction}, e.t_start {direction}, e.id LIMIT ? OFFSET ?"
        args += [int(limit), int(offset)]
        rows = self.query(sql, args)
        for r in rows:
            if r.get("extra"):
                try:
                    r["extra"] = json.loads(r["extra"])
                except ValueError:
                    pass
        return rows

    def summary(self, source_id=None) -> dict:
        args: list = []
        flt = ""
        if source_id:
            flt = "WHERE e.source_id=?"
            args = [int(source_id)]
        by_label = self.query(
            f"""SELECT s.id AS source_id, s.name AS source_name, e.type, e.label, COUNT(*) AS n
                FROM events e JOIN sources s ON s.id=e.source_id {flt}
                GROUP BY s.id, e.type, e.label ORDER BY s.name, n DESC""",
            args,
        )
        by_hour = self.query(
            f"""SELECT strftime('%Y-%m-%d %H:00', e.wall_start, 'unixepoch', 'localtime') AS hour,
                       e.label, COUNT(*) AS n
                FROM events e {flt} {'AND' if flt else 'WHERE'} e.type='object' AND e.wall_start IS NOT NULL
                GROUP BY hour, e.label ORDER BY hour""",
            args,
        )
        return {"by_label": by_label, "by_hour": by_hour}

    # -- face identities (opt-in) ---------------------------------------------
    def face_embeddings(self, kind: str):
        rows = self._connect().execute(
            "SELECT f.identity_id, f.embedding FROM face_embeddings f JOIN identities i ON i.id=f.identity_id "
            "WHERE i.kind=?", (kind,)).fetchall()
        return [(r[0], np.frombuffer(r[1], dtype=np.float32)) for r in rows]

    def identity_name(self, identity_id: int) -> str:
        r = self.one("SELECT name FROM identities WHERE id=?", (identity_id,))
        return r["name"] if r else "Unknown"

    def count_embeddings(self, identity_id: int) -> int:
        return self.one("SELECT COUNT(*) AS n FROM face_embeddings WHERE identity_id=?", (identity_id,))["n"]

    def add_identity(self, name: str, kind: str = "known", notes: str | None = None) -> int:
        with self.conn() as c:
            return c.execute("INSERT INTO identities (name, kind, notes, created_at) VALUES (?,?,?,?)",
                             (name, kind, notes, time.time())).lastrowid

    def new_unknown_identity(self) -> int:
        with self.conn() as c:
            mx = c.execute("SELECT MAX(id) FROM identities").fetchone()[0] or 0
            cur = c.execute("INSERT INTO identities (name, kind, created_at) VALUES (?,?,?)",
                            (f"Unknown #{mx + 1}", "unknown", time.time()))
            return cur.lastrowid

    def add_embedding(self, identity_id: int, emb, thumb: str | None, origin: str) -> int:
        blob = np.asarray(emb, dtype=np.float32).tobytes()
        with self.conn() as c:
            return c.execute(
                "INSERT INTO face_embeddings (identity_id, embedding, thumb, origin, created_at) VALUES (?,?,?,?,?)",
                (identity_id, blob, thumb, origin, time.time())).lastrowid

    def list_identities(self) -> list[dict]:
        return self.query(
            """SELECT i.*,
                      (SELECT COUNT(*) FROM face_embeddings f WHERE f.identity_id=i.id) AS n_samples,
                      (SELECT thumb FROM face_embeddings f WHERE f.identity_id=i.id AND thumb IS NOT NULL
                        ORDER BY f.origin='enrol' DESC, f.id LIMIT 1) AS thumb,
                      (SELECT COUNT(*) FROM events e WHERE e.type='face'
                        AND json_extract(e.extra,'$.identity_id')=i.id) AS n_sightings,
                      (SELECT MAX(wall_start) FROM events e WHERE e.type='face'
                        AND json_extract(e.extra,'$.identity_id')=i.id) AS last_seen
               FROM identities i ORDER BY i.kind, CASE i.kind WHEN 'known' THEN i.name END, i.id""")

    def rename_identity(self, identity_id: int, name: str) -> int:
        """Name an identity. Naming an Unknown makes it known; reusing an existing known
        name merges the two. Returns the surviving identity id."""
        name = name.strip()
        with self.conn() as c:
            other = c.execute("SELECT id FROM identities WHERE kind='known' AND name=? AND id!=?",
                              (name, identity_id)).fetchone()
            target = identity_id
            if other:
                target = other[0]
                c.execute("UPDATE face_embeddings SET identity_id=? WHERE identity_id=?", (target, identity_id))
                c.execute("""UPDATE events SET extra=json_set(extra,'$.identity_id',?)
                             WHERE type='face' AND json_extract(extra,'$.identity_id')=?""", (target, identity_id))
                c.execute("DELETE FROM identities WHERE id=?", (identity_id,))
            else:
                c.execute("UPDATE identities SET name=?, kind='known' WHERE id=?", (name, identity_id))
            c.execute("""UPDATE events SET label=?, text=? WHERE type='face'
                         AND json_extract(extra,'$.identity_id')=?""", (name, name, target))
            return target

    def delete_identity(self, identity_id: int) -> None:
        """Remove an identity, its stored face samples and its sightings."""
        with self.conn() as c:
            c.execute("DELETE FROM events WHERE type='face' AND json_extract(extra,'$.identity_id')=?",
                      (identity_id,))
            c.execute("DELETE FROM face_embeddings WHERE identity_id=?", (identity_id,))
            c.execute("DELETE FROM identities WHERE id=?", (identity_id,))
