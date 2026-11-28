#!/usr/bin/env python3
"""Nightly SQLite backup to a local file. S3 upload lands with persist."""

from __future__ import annotations

import argparse
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def backup(src: Path, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(src) as s, sqlite3.connect(dest) as d:
        s.backup(d)
    return dest


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", default="/home/sprite/pas/state.db")
    parser.add_argument("--out-dir", default="/home/sprite/pas/backups")
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d")
    dest = backup(Path(args.db), Path(args.out_dir) / f"state-{stamp}.db")
    print(f"backed up to {dest}")


if __name__ == "__main__":
    main()
