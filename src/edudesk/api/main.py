"""FastAPI application factory: the HTTP edge of the modular monolith.

Each module exposes its own APIRouter. This file only wires them together, so a module
can later be extracted into its own service without touching the others.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Awaitable, Callable

import structlog
from fastapi import FastAPI, Request, Response
from sqlalchemy import text

from edudesk import __version__
from edudesk.core.config import get_settings
from edudesk.core.db import session_scope
from edudesk.core.logging import configure_logging, get_logger
from edudesk.modules.knowledge.api import router as kb_router

log = get_logger(__name__)


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    app = FastAPI(title="EduDesk AI", version=__version__)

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
    return app


app = create_app()
