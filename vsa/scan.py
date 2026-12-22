"""Command line: analyse video files or folders without the web app.

    python -m vsa.scan samples/ footage.mp4 [--force] [--describe]
"""
from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .config import load_config
from .db import DB
from .pipeline.describe import Describer
from .pipeline.runner import process_file


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Analyse surveillance videos into the local database.")
    ap.add_argument("paths", nargs="+", help="video files or folders")
    ap.add_argument("--force", action="store_true", help="re-analyse files already done")
    ap.add_argument("--describe", action="store_true", help="write scene descriptions now (needs Ollama)")
    ap.add_argument("--config", help="path to config.yaml")
    args = ap.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    cfg = load_config(args.config)
    db = DB(Path(cfg["data_dir"]) / "vsa.db")
    exts = set(cfg["video_extensions"])
    files: list[Path] = []
    for p in map(Path, args.paths):
        if p.is_dir():
            files += sorted(f for f in p.rglob("*") if f.suffix.lower() in exts)
        elif p.is_file():
            files.append(p)
        else:
            print(f"skipping {p}: not found", file=sys.stderr)
    for i, f in enumerate(files, 1):
        sid = db.upsert_source("file", f.name, str(f.resolve()))
        if db.get_source(sid)["status"] == "done" and not args.force:
            print(f"[{i}/{len(files)}] {f.name}: already analysed (use --force)")
            continue
        print(f"[{i}/{len(files)}] {f.name} ...", flush=True)
        counts = process_file(cfg, db, sid)
        src = db.get_source(sid)
        print(f"    {src['status']}: {counts}" + (f" ({src['error']})" if src["error"] else ""))
    if args.describe:
        d = Describer(cfg, db)
        if not d.drain():
            print(f"descriptions skipped: {d.message}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
