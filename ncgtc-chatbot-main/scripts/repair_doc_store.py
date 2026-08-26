#!/usr/bin/env python3
"""Deprecated wrapper — canonical re-key lives in repair_doc_store_keys.py."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "scripts" / "repair_doc_store_keys.py"


if __name__ == "__main__":
    print("repair_doc_store.py redirects to repair_doc_store_keys.py (re-key URLs).")
    raise SystemExit(subprocess.call([sys.executable, str(TARGET), *sys.argv[1:]]))
