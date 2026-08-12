#!/usr/bin/env python3
"""Print chunk counts per source_url from the active knowledge-base collection."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

from ingestion.embedder import inspect_sources  # noqa: E402


def main() -> int:
    try:
        data = inspect_sources()
    except Exception as exc:
        print(f"inspect failed: {exc}", file=sys.stderr)
        return 1
    per_source = data.get("per_source") or {}
    ranked = sorted(per_source.items(), key=lambda kv: kv[1], reverse=True)
    report = {
        "total_chunks": data.get("total", 0),
        "unique_sources": len(ranked),
        "per_source_url": [{"source_url": u, "chunks": n} for u, n in ranked],
    }
    out = ROOT / "data" / "collection_inspect.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
