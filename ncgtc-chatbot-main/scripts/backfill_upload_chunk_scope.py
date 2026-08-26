#!/usr/bin/env python3
"""One-time backfill: untagged uploaded_chunks get an explicit scope.

Legacy rows with no scope used to be treated as global at search time, which
could leak session uploads. After this script, search fails closed on missing
scope. Rules:
  - has session_id → scope=session
  - no session_id → scope=global (old admin-era uploads)

Usage:
  python scripts/backfill_upload_chunk_scope.py
  python scripts/backfill_upload_chunk_scope.py --dry-run
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from documents.vectorstore import SQLITE_VECTOR_PATH, invalidate_upload_index


def backfill(*, dry_run: bool) -> int:
    if not SQLITE_VECTOR_PATH.exists():
        print(f"No DB at {SQLITE_VECTOR_PATH} — nothing to do")
        return 0

    tagged_session = 0
    tagged_global = 0
    skipped = 0
    with sqlite3.connect(str(SQLITE_VECTOR_PATH)) as conn:
        rows = conn.execute(
            "SELECT id, metadata_json FROM uploaded_chunks"
        ).fetchall()
        for row_id, raw in rows:
            try:
                meta = json.loads(raw or "{}")
            except json.JSONDecodeError:
                skipped += 1
                continue
            if not isinstance(meta, dict):
                skipped += 1
                continue
            if str(meta.get("scope") or "").strip():
                skipped += 1
                continue
            sid = str(meta.get("session_id") or "").strip()
            meta["scope"] = "session" if sid else "global"
            if meta["scope"] == "session":
                tagged_session += 1
            else:
                tagged_global += 1
            if not dry_run:
                conn.execute(
                    "UPDATE uploaded_chunks SET metadata_json = ? WHERE id = ?",
                    (json.dumps(meta, ensure_ascii=False), row_id),
                )
        if not dry_run:
            conn.commit()

    print(
        f"{'DRY-RUN ' if dry_run else ''}backfill: "
        f"session={tagged_session} global={tagged_global} skipped={skipped}"
    )
    if not dry_run and (tagged_session or tagged_global):
        invalidate_upload_index()
        print("Upload ANN index invalidated — restart API or wait for next warm-up")
    return 0


def main() -> int:
    p = argparse.ArgumentParser(description="Backfill missing upload chunk scope")
    p.add_argument("--dry-run", action="store_true")
    return backfill(dry_run=p.parse_args().dry_run)


if __name__ == "__main__":
    raise SystemExit(main())
