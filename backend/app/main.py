import re
import time
import uuid

import structlog
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import get_engine

settings = get_settings()
configure_logging(settings.log_level, settings.log_json)
log = structlog.get_logger()

app = FastAPI(title="HealthBot API", version="0.1.0")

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
