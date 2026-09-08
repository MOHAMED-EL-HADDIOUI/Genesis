"""FastAPI application factory for the Genesis API."""

from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

# Make sibling `<root>/packages/*` importable when running from apps/api.
_REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent
_PACKAGES_DIR = _REPO_ROOT / "packages"
if _PACKAGES_DIR.is_dir() and str(_PACKAGES_DIR) not in sys.path:
    sys.path.insert(0, str(_PACKAGES_DIR))

from genesis_api.config import get_settings  # noqa: E402
from genesis_api.routers import auth, cloud, deploys, export, git, governance, intel, knowledge, prodops, projects, repos, runtime, safety, system, trust, workflows, workspace  # noqa: E402

log = logging.getLogger("genesis_api")


def _error_body(code: str, message: str) -> dict:
    return {"error": {"code": code, "message": message}}


def create_app() -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        from genesis_api import db as dbmod

        try:
            dbmod.init_db()
            log.info("database initialized path=%s", dbmod.resolve_db_path())
        except Exception as exc:  # noqa: BLE001 — boot must not crash on DB hiccups
            log.error("database init failed: %s", exc)
        yield

    app = FastAPI(
        title=settings.api_title,
        version=settings.api_version,
        docs_url="/api/v1/docs",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    # --- CORS allowlist -----------------------------------------------------
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins or [],
        allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
        max_age=600,
    )

    # --- security headers + request-id + JSON access logging ----------------
    @app.middleware("http")
    async def _headers_and_logging(request: Request, call_next):
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        request.state.request_id = request_id
        started = time.monotonic()
        try:
            response = await call_next(request)
        except Exception:
            log.exception(
                json.dumps({"request_id": request_id, "method": request.method,
                            "path": request.url.path, "status": 500})
            )
            raise
        elapsed_ms = round((time.monotonic() - started) * 1000, 2)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        log.info(
            json.dumps({"request_id": request_id, "method": request.method,
                        "path": request.url.path, "status": response.status_code,
                        "elapsed_ms": elapsed_ms})
        )
        return response

    # --- exception handlers returning {error:{code,message}} ----------------
    @app.exception_handler(HTTPException)
    async def _http_handler(request: Request, exc: HTTPException):
        detail = exc.detail
        if isinstance(detail, dict) and "message" in detail:
            body = {"error": {"code": str(detail.get("code", "error")),
                              "message": str(detail.get("message", ""))}}
        else:
            body = _error_body("http_error", str(detail))
        return JSONResponse(status_code=exc.status_code, content=body)

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(request: Request, exc: RequestValidationError):
        try:
            first = exc.errors()[0]
            where = ".".join(str(x) for x in first.get("loc", ()))
            message = f"{where}: {first.get('msg', 'invalid value')}"
        except Exception:
            message = "Invalid request body"
        return JSONResponse(status_code=422, content=_error_body("validation_error", message))

    @app.exception_handler(Exception)
    async def _unhandled_handler(request: Request, exc: Exception):
        log.exception("unhandled error request_id=%s", getattr(request.state, "request_id", "-"))
        return JSONResponse(status_code=500, content=_error_body("internal_error", "Internal server error"))

    # --- routes --------------------------------------------------------------
    app.include_router(auth.router)
    app.include_router(cloud.router)
    app.include_router(projects.router)
    app.include_router(runtime.router)
    app.include_router(deploys.router)
    app.include_router(export.router)
    app.include_router(git.router)
    app.include_router(governance.router)
    app.include_router(intel.router)
    app.include_router(knowledge.router)
    app.include_router(prodops.router)
    app.include_router(repos.router)
    app.include_router(safety.router)
    app.include_router(trust.router)
    app.include_router(system.router)
    app.include_router(workspace.router)
    app.include_router(workflows.router)

    @app.get("/", include_in_schema=False)
    def root():
        return {"name": settings.api_title, "version": settings.api_version, "docs": "/api/v1/docs"}

    # Eager init so the DB is usable even when the ASGI lifespan is not
    # executed (e.g. plain TestClient usage or notebooks). Lifespan re-runs
    # it idempotently on real server boot.
    try:
        from genesis_api import db as _dbmod

        _dbmod.init_db()
    except Exception as exc:  # noqa: BLE001 — boot must not crash on DB hiccups
        log.error("eager database init failed: %s", exc)

    return app


app = create_app()
