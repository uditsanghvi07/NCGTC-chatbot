#!/usr/bin/env python3
"""Ingest locally saved NCGTC registered-MLI PDFs into the document store and KB.

Copies each file onto the official (or scheme-specific) PDF URL so citations use
the real ncgtc.in link and a human title, then re-embeds.

Usage:
  python scripts/ingest_mli_lists.py
  python scripts/ingest_mli_lists.py --folder "C:\\Users\\ITPL0121\\Documents\\Product_mli_lists_ncgtc"
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

from config import DOWNLOADED_DOCS_DIR, DOWNLOADED_DOCS_INDEX_PATH, SCRAPED_PAGES_PATH
from ingestion.chunker import chunk_units
from ingestion.doc_extract import docs_to_units
from ingestion.doc_store import DocStore
from ingestion.mli_lists import (
    find_official_mli_url,
    is_duplicate_copy,
    local_mli_store_url,
    parse_mli_list_filename,
    product_parent_url,
)
from ingestion.sqlite_kb import patch_doc_hierarchy, upsert_source, warm_index
from ingestion.store import PageStore

DEFAULT_FOLDER = Path(r"C:\Users\ITPL0121\Documents\Product_mli_lists_ncgtc")


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Ingest local MLI list PDFs into the KB")
    p.add_argument(
        "--folder",
        type=Path,
        default=DEFAULT_FOLDER,
        help="Folder of MLI_List_*.pdf files",
    )
    p.add_argument(
        "--files",
        nargs="*",
        default=[],
        help="Specific MLI_List_*.pdf paths (overrides --folder glob)",
    )
    p.add_argument(
        "--dry-run",
        action="store_true",
        help="Print mapping only; do not copy or embed",
    )
    return p.parse_args()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    args = parse_args()
    load_dotenv(ROOT / ".env")
    folder = args.folder
    if args.files:
        files = [Path(p) for p in args.files]
        missing = [str(p) for p in files if not p.is_file()]
        if missing:
            print("File not found:\n  " + "\n  ".join(missing), file=sys.stderr)
            return 1
    else:
        if not folder.is_dir():
            print(f"Folder not found: {folder}", file=sys.stderr)
            return 1
        files = sorted(folder.glob("*.pdf"))

    page_store = PageStore(SCRAPED_PAGES_PATH)
    pages = {url: True for url in page_store.urls()}
    doc_store = DocStore(DOWNLOADED_DOCS_INDEX_PATH, DOWNLOADED_DOCS_DIR)
    existing = doc_store.all_docs()
    planned: list[dict[str, str]] = []
    skipped: list[str] = []
    for path in files:
        if is_duplicate_copy(path):
            skipped.append(f"duplicate {path.name}")
            continue
        parsed = parse_mli_list_filename(path.name)
        if not parsed:
            skipped.append(f"unparsed {path.name}")
            continue
        code, title = parsed
        parent = product_parent_url(pages, code)
        official = find_official_mli_url(
            existing, scheme_code=code, parent_url=parent
        )
        url = official or local_mli_store_url(code)
        planned.append(
            {
                "file": str(path),
                "scheme_code": code,
                "title": title,
                "url": url,
                "parent_url": parent,
                "official": "yes" if official else "local-store",
            }
        )

    print(json.dumps({"planned": planned, "skipped": skipped}, indent=2))
    if args.dry_run:
        return 0

    embedded = 0
    chunks_total = 0
    global_ids: list[str] = []
    for item in planned:
        src = Path(item["file"])
        url = item["url"]
        if not url:
            print(f"  SKIP {item['scheme_code']} no store URL {src.name}")
            continue
        dest = doc_store.local_path_for(url, ".pdf")
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        content_hash = _sha256(dest)
        rec = doc_store.upsert_doc(
            url=url,
            title=item["title"],
            local_path=dest,
            content_hash=content_hash,
            doc_type="pdf",
            parent_url=item["parent_url"],
            scheme_code=item["scheme_code"],
        )["record"]
        units, _flagged = docs_to_units([rec])
        chunks = chunk_units(units)
        if not chunks:
            print(f"  EMPTY {item['scheme_code']} {src.name}")
            continue
        ids = [str(c.metadata.get("chunk_id")) for c in chunks]
        n = upsert_source(chunks, ids, source_url=url, refresh_index=False)
        doc_store.mark_embedded(url, ids)
        embedded += 1
        chunks_total += n
        print(
            f"  OK {item['scheme_code']:10} chunks={n:3} "
            f"{item['official']:10} {src.name}"
        )

    doc_store.save()
    patched = patch_doc_hierarchy(doc_store.all_docs())
    warm_index()
    print(
        json.dumps(
            {
                "embedded_docs": embedded,
                "chunks": chunks_total,
                "global_doc_ids": global_ids,
                "skipped": skipped,
                "hierarchy_patched": patched,
            },
            indent=2,
        )
    )
    return 0 if embedded else 1


if __name__ == "__main__":
    raise SystemExit(main())
