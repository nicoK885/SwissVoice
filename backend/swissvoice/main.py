"""FastAPI application factory."""

from __future__ import annotations

import json
import logging
import shutil
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from . import __version__
from .api import AppContext, public_router, router
from .config import Settings, get_settings
from .db import create_db_engine, create_session_factory
from .errors import install_error_handlers
from .providers import ProviderRegistry, build_registry
from .service import purge_expired

logger = logging.getLogger("swissvoice.app")

_DOC_PATHS = ("/docs", "/redoc", "/openapi.json")
_FRONTEND_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: blob:; "
    "media-src 'self' blob:; connect-src 'self'; worker-src 'self'; manifest-src 'self'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)


class UploadLimitMiddleware:
    """Reject oversized upload bodies before they are parsed and spooled to disk.

    The endpoint also enforces the exact limit while streaming the file; this outer
    guard stops multi-gigabyte bodies early (Content-Length check, plus a running byte
    count for chunked uploads without Content-Length).
    """

    # Room for the multipart boundaries and the small form fields.
    FORM_OVERHEAD = 64 * 1024

    def __init__(self, app: ASGIApp, max_bytes: int, paths: tuple[str, ...]) -> None:
        self.app = app
        self.limit = max_bytes + self.FORM_OVERHEAD
        self.max_bytes = max_bytes
        self.paths = paths

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] not in self.paths:
            await self.app(scope, receive, send)
            return

        length = dict(scope["headers"]).get(b"content-length", b"")
        if length.isdigit() and int(length) > self.limit:
            await self._reject(send)
            return

        received = 0
        exceeded = False
        response_started = False

        async def limited_receive() -> Message:
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.limit:
                    exceeded = True
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal response_started
            if exceeded:
                return  # the app saw a disconnect; we answer with 413 below
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except Exception:
            if not exceeded:
                raise
        if exceeded and not response_started:
            await self._reject(send)

    async def _reject(self, send: Send) -> None:
        limit_mb = self.max_bytes / (1024 * 1024)
        body = json.dumps(
            {
                "error": {
                    "code": "upload_too_large",
                    "message": f"The audio file exceeds the maximum size of {limit_mb:g} MB.",
                    "details": {"max_bytes": self.max_bytes},
                    "request_id": None,
                }
            }
        ).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"connection", b"close"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


def create_app(
    settings: Settings | None = None,
    registry: ProviderRegistry | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    registry = registry or build_registry(settings)

    settings.data_dir.mkdir(parents=True, exist_ok=True)
    engine = create_db_engine(settings.resolved_database_url)
    ctx = AppContext(
        settings=settings,
        registry=registry,
        session_factory=create_session_factory(engine),
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        # Leftover scratch files from an interrupted request are never needed again.
        if settings.tmp_dir.exists():
            shutil.rmtree(settings.tmp_dir, ignore_errors=True)
        settings.tmp_dir.mkdir(parents=True, exist_ok=True)
        with ctx.session_factory() as session:
            purge_expired(session, settings)
        logger.info(
            "startup",
            extra={
                "version": __version__,
                "providers": {p.id: p.status().available for p in registry.all()},
                "retain_audio": settings.retain_audio,
                "auth_required": settings.access_token is not None,
            },
        )
        yield
        engine.dispose()

    app = FastAPI(
        title="SwissVoice API",
        version=__version__,
        description=(
            "Swiss German speech recognition prototype. Upload a recording, choose a "
            "provider, and receive the raw transcript. Errors use the shape "
            "`{error: {code, message, details, request_id}}`."
        ),
        lifespan=lifespan,
    )
    app.state.ctx = ctx
    install_error_handlers(app)

    if settings.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origins,
            allow_methods=["GET", "POST", "PATCH", "DELETE"],
            allow_headers=["Authorization", "Content-Type"],
            allow_credentials=False,
        )

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = uuid.uuid4().hex[:12]
        request.state.request_id = request_id
        started = time.perf_counter()
        response = await call_next(request)
        path = request.url.path
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "microphone=(self), camera=(), geolocation=()"
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        elif not path.startswith(_DOC_PATHS):
            response.headers["Content-Security-Policy"] = _FRONTEND_CSP
            response.headers["X-Frame-Options"] = "DENY"
        if path.startswith("/api/"):
            logger.info(
                "request",
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "path": path,
                    "status": response.status_code,
                    "duration_ms": round((time.perf_counter() - started) * 1000),
                },
            )
        return response

    # Added last, so it is the outermost layer and runs before body parsing.
    app.add_middleware(
        UploadLimitMiddleware,
        max_bytes=settings.max_upload_bytes,
        paths=("/api/transcriptions", "/api/comparisons"),
    )

    app.include_router(public_router)
    app.include_router(router)

    index = settings.frontend_dist / "index.html"
    if settings.serve_frontend and index.is_file():
        app.mount("/", StaticFiles(directory=settings.frontend_dist, html=True), name="frontend")

    return app
