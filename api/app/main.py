"""AirFone API application factory."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.errors import ApiError, api_error_handler
from app.api.routes import admin, auth, feedback, jobs, me, meta, plans
from app.core import observability
from app.core.config import get_settings
from app.db.session import engine, get_db

observability.setup_logging(get_settings())
log = logging.getLogger("airfone")


def _run_jobs_once() -> None:
    from app.db.session import SessionLocal
    from app.services import jobs

    with SessionLocal() as db:
        r = jobs.run_all(db)
    if not r.ran:
        log.info("scheduled jobs: skipped, another run is in progress")
        return
    log.info(
        "scheduled jobs: %s renewed, %s renewal failures, %s reminders, %s e-mails retried",
        r.renewed,
        r.renewal_failed,
        r.reminders,
        r.emails_retried,
    )


async def _jobs_loop(minutes: int) -> None:
    while True:
        try:
            await asyncio.to_thread(_run_jobs_once)
        except Exception:  # keep the loop alive; the next run retries
            log.exception("lifecycle jobs failed")
        await asyncio.sleep(minutes * 60)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    minutes = get_settings().jobs_interval_minutes
    task = asyncio.create_task(_jobs_loop(minutes)) if minutes > 0 else None
    yield
    if task:
        task.cancel()
    observability.shutdown()


def _mount_web_app(app: FastAPI, static_dir: str) -> None:
    """Serve the built Angular app from the same origin (single-container hosting)."""
    root = Path(static_dir).resolve()
    index = root / "index.html"
    if not index.is_file():
        log.warning("STATIC_DIR %s has no index.html; not serving the web app", root)
        return

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise ApiError(404, "Not found.")
        candidate = (root / path).resolve()
        if path and candidate.is_relative_to(root) and candidate.is_file():
            cache = "public, max-age=31536000, immutable" if "-" in candidate.stem else "no-cache"
            return FileResponse(candidate, headers={"Cache-Control": cache})
        # Client-side routes (/plans, /dashboard, …) get the app shell.
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


def create_app() -> FastAPI:
    settings = get_settings()
    observability.setup_sentry(settings)
    tracing = observability.setup_otel(settings)
    app = FastAPI(
        title=settings.project_title,
        version=settings.project_version,
        description="Telecom self-service: plans, registration, recharge, billing, support, admin.",
        lifespan=lifespan,
        telemetry=observability.fastapi_telemetry(),
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type", observability.REQUEST_ID_HEADER],
        expose_headers=[observability.REQUEST_ID_HEADER],
    )
    app.add_exception_handler(ApiError, api_error_handler)

    @app.middleware("http")
    async def security_headers(request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("X-Frame-Options", "DENY")
        return response

    # Added last so it runs first: every response, CORS and errors included, gets a request ID.
    app.add_middleware(observability.RequestContextMiddleware)

    api = APIRouter(prefix="/api/v1")
    for module in (auth, plans, me, feedback, admin, meta, jobs):
        api.include_router(module.router)
    app.include_router(api)

    @app.get("/health", tags=["meta"])
    def health() -> dict[str, str]:
        """Liveness: the process answers. Cheap enough for a probe every few seconds."""
        return {"status": "ok"}

    @app.get("/health/ready", tags=["meta"], response_model=None)
    def ready(db: Session = Depends(get_db)) -> dict[str, str] | JSONResponse:
        """Readiness: the database answers too."""
        try:
            db.execute(text("SELECT 1"))
        except Exception:
            log.exception("readiness check failed")
            return JSONResponse({"status": "unavailable", "database": "down"}, status_code=503)
        return {"status": "ok", "database": "up"}

    if tracing:
        observability.instrument_sql(engine)

    if settings.static_dir:
        _mount_web_app(app, settings.static_dir)

    return app


app = create_app()
