#!/usr/bin/env python3
"""Embed official ncgtc.in PDFs that were downloaded but never indexed."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from ingestion.embedder import embed_missing_linked_docs  # noqa: E402
from ingestion.logging_config import setup_logging  # noqa: E402


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Embed downloaded PDFs missing from the KB")
    p.add_argument(
        "--contains",
        action="append",
        default=[],
        help="Only embed URLs containing this substring (repeatable)",
    )
    p.add_argument("--limit", type=int, default=None, help="Max documents to embed")
    return p.parse_args()


def main() -> int:
    args = parse_args()
    setup_logging()
    stats = embed_missing_linked_docs(
        limit=args.limit,
        url_contains=tuple(args.contains) if args.contains else None,
    )
    print(json.dumps(stats, indent=2))
    return 0 if stats.get("errors", 0) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
