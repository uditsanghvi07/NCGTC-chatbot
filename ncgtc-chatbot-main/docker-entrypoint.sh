#!/bin/sh
set -e
mkdir -p /app/data /app/uploads /app/data/csv_store /app/data/curated
if [ -d /app/seed/curated ] && [ ! -f /app/data/curated/ncgtc_all_schemes_overview.txt ]; then
  cp -a /app/seed/curated/. /app/data/curated/
fi
exec python -m backend.main
