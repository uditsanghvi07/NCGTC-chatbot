#!/usr/bin/env python3
"""Single contract for local files that have NO official ncgtc.in URL.

Uses documents.processor.ingest_global_file() → embed_documents() with
scope="global", doc_id, and filename. Never invents a source_url.

Do not write one-off ingest scripts that copy files onto fabricated
https://www.ncgtc.in/... paths. If the file exists on the live website,
crawl/download it through ingestion/crawler.py instead.

Usage:
  python scripts/ingest_local_docs.py path/to/file.pdf
  python scripts/ingest_local_docs.py folder/ --glob "*.pdf"
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

from documents.processor import ingest_global_file


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Ingest local files without fabricating website URLs"
    )
    p.add_argument("path", type=Path, help="File or folder")
    p.add_argument("--glob", default="*.pdf", help="When path is a folder, file glob")
    p.add_argument("--uploaded-by", default="local-ingest")
    return p.parse_args()


def main() -> int:
    load_dotenv(ROOT / ".env")
    args = parse_args()
    path = args.path
    files: list[Path] = []
    if path.is_file():
        files = [path]
    elif path.is_dir():
        files = sorted(path.glob(args.glob))
    else:
        print(f"Not found: {path}", file=sys.stderr)
        return 1

    if not files:
        print("No files matched", file=sys.stderr)
        return 1

    ok = 0
    for src in files:
        try:
            doc_id = ingest_global_file(
                src, filename=src.name, uploaded_by=args.uploaded_by
            )
            print(f"OK {src.name} doc_id={doc_id}")
            ok += 1
        except Exception as exc:
            print(f"FAIL {src.name}: {exc}", file=sys.stderr)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
