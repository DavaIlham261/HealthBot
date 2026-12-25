import re
import time
import uuid
from contextlib import asynccontextmanager

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.chat import router as chat_router
from app.chat.errors import ChatError
from app.container import init_chat
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.ratelimit import SlidingWindowLimiter
from app.db.session import get_engine
from app.owner.api import router as owner_router

settings = get_settings()
configure_logging(settings.log_level, settings.log_json)
log = structlog.get_logger()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_chat(app, settings)
    yield


# Di produksi dokumentasi interaktif tidak perlu terbuka untuk publik.
_docs = None if settings.app_env == "prod" else "/docs"
app = FastAPI(
    title="HealthBot API",
    version="0.1.0",
    lifespan=lifespan,
    docs_url=_docs,
    redoc_url=None,
    openapi_url=None if settings.app_env == "prod" else "/openapi.json",
)
app.state.visitor_create_limiter = SlidingWindowLimiter(settings.new_visitors_per_hour_per_ip, 3600)
app.include_router(chat_router)
app.include_router(owner_router)


@app.exception_handler(ChatError)
async def chat_error_handler(request: Request, exc: ChatError) -> JSONResponse:
    headers = {"Retry-After": str(exc.retry_after_s)} if exc.retry_after_s else None
    return JSONResponse(
        {"error": {"code": exc.code, "message": exc.message}},
        status_code=exc.status,
        headers=headers,
    )


# Hanya terima request id dari luar kalau bentuknya aman (cegah log injection).
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


@app.middleware("http")
async def request_context(request: Request, call_next) -> Response:
    incoming = request.headers.get("x-request-id", "")
    request_id = incoming if _SAFE_REQUEST_ID.match(incoming) else uuid.uuid4().hex

    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(request_id=request_id)

    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception(
            "http.unhandled_error",
            method=request.method,
            path=request.url.path,
        )
        raise
    duration_ms = round((time.perf_counter() - start) * 1000)
    response.headers["x-request-id"] = request_id
    log.info(
        "http.request",
        method=request.method,
        path=request.url.path,
        status=response.status_code,
        duration_ms=duration_ms,
    )
    return response


@app.get("/health")
async def health() -> dict[str, str]:
    """Liveness: proses hidup. Tidak menyentuh database."""
    return {"status": "ok"}


@app.get("/health/ready")
def ready() -> JSONResponse:
    """Readiness: database bisa dijangkau."""
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception:
        log.exception("health.db_unreachable")
        return JSONResponse({"status": "unavailable", "db": "down"}, status_code=503)
    return JSONResponse({"status": "ok", "db": "up"})
