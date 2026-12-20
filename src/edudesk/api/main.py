"""FastAPI application factory: the HTTP edge of the modular monolith.

Each module exposes its own APIRouter. This file only wires them together, so a module
can later be extracted into its own service without touching the others. In
production the built console (frontend/dist) is served from the same process, so the
whole product is one deployable.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Awaitable, Callable
from pathlib import Path

import structlog
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from edudesk import __version__
from edudesk.core.config import get_settings
from edudesk.core.db import session_scope
from edudesk.core.logging import configure_logging, get_logger
from edudesk.modules.evals.api import router as evals_router
from edudesk.modules.knowledge.api import router as kb_router
from edudesk.modules.tickets.api import router as tickets_router
from edudesk.modules.tickets.api import webhooks as webhooks_router
from edudesk.modules.tools.api import router as tools_router

log = get_logger(__name__)

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}


def _mount_console(app: FastAPI, dist: Path) -> None:
    """Serve the single-page console; unknown non-API paths fall back to index.html
    so client-side routes (/tickets/123) survive a page reload."""
    index = dist / "index.html"
    if not index.is_file():
        log.info("console.not_built", path=str(dist))
        return
    app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        if path.startswith(("v1/", "webhooks/", "docs", "openapi.json")):
            raise HTTPException(404)
        candidate = (dist / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(dist.resolve()):
            return FileResponse(candidate)
        return FileResponse(index)


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    app = FastAPI(title="EduDesk AI", version=__version__)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["X-API-Key", "X-Operator", "Content-Type", "Idempotency-Key"],
        expose_headers=["x-request-id"],
    )

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
        structlog.contextvars.clear_contextvars()
        structlog.contextvars.bind_contextvars(request_id=request_id)
        start = time.perf_counter()
        response = await call_next(request)
        response.headers["x-request-id"] = request_id
        for k, v in _SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        log.info(
            "http.request",
            method=request.method,
            path=request.url.path,
            status=response.status_code,
            ms=round((time.perf_counter() - start) * 1000, 1),
        )
        return response

    @app.get("/healthz", tags=["ops"])
    def liveness() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz", tags=["ops"])
    def readiness(response: Response) -> dict[str, str]:
        try:
            with session_scope() as s:
                s.execute(text("SELECT 1"))
        except Exception:  # readiness must report, never raise
            response.status_code = 503
            return {"status": "unavailable"}
        return {"status": "ready"}

    app.include_router(kb_router)
    app.include_router(tickets_router)
    app.include_router(webhooks_router)
    app.include_router(tools_router)
    app.include_router(evals_router)
    _mount_console(app, settings.frontend_dist)
    return app


app = create_app()
