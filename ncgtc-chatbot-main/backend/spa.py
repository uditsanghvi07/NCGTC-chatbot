"""Serve the widget UI (chat + /staff admin) from widget/dist in production."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.staticfiles import StaticFiles

from config import WIDGET_DIST_DIR

logger = logging.getLogger("ncgtc.backend.spa")


class _SpaStaticFiles(StaticFiles):
    """Unknown paths (e.g. /staff/login) return index.html for React Router."""

    async def get_response(self, path: str, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code == 404:
                return await super().get_response("index.html", scope)
            raise


def mount_widget_ui(app: FastAPI) -> None:
    dist = Path(WIDGET_DIST_DIR)
    index = dist / "index.html"
    if not index.is_file():
        logger.warning(
            "Widget UI not found at %s — API only. Build widget/dist or set WIDGET_DIST.",
            dist,
        )
        return
    # Must be registered AFTER /chat, /admin, /health so those stay API routes.
    app.mount("/", _SpaStaticFiles(directory=str(dist), html=True), name="widget")
    logger.info("Widget UI mounted from %s (chat=/  admin=/staff)", dist)
