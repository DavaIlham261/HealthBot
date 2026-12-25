import uuid
from dataclasses import dataclass

import structlog
from fastapi import Depends, Request, Response
from sqlalchemy.orm import Session

from app.chat.errors import ChatError
from app.chat.limits import DemoLimits
from app.chat.service import ChatService
from app.chat.visitors import create_visitor, find_visitor, parse_visitor_id
from app.core.config import Settings, get_settings
from app.core.ratelimit import SlidingWindowLimiter
from app.db.session import get_db


@dataclass(frozen=True, slots=True)
class VisitorContext:
    id: uuid.UUID
    is_new: bool


def client_ip(request: Request, settings: Settings) -> str:
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("cf-connecting-ip", "").strip()
        if forwarded:
            return forwarded
    return request.client.host if request.client else "unknown"


def get_demo_limits(request: Request, settings: Settings) -> DemoLimits:
    """Batas demo yang berlaku sekarang (bisa sudah diubah pemilik); bila layanan belum
    siap, nilai dari environment."""
    service = getattr(request.app.state, "chat_service", None)
    return service.limits.get() if service is not None else DemoLimits.from_settings(settings)


def get_chat_service(request: Request) -> ChatService:
    service = getattr(request.app.state, "chat_service", None)
    if service is None:
        raise ChatError(
            "service_unavailable",
            "Layanan chat belum siap. Coba lagi beberapa saat lagi.",
            status=503,
            retry_after_s=15,
        )
    return service


def optional_visitor(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> uuid.UUID | None:
    """Pengunjung dari cookie yang valid dan dikenal; None bila tidak (tidak membuat baru)."""
    vid = parse_visitor_id(request.cookies.get(settings.cookie_name))
    if vid is None:
        return None
    visitor = find_visitor(db, vid)
    if visitor is None:
        return None
    structlog.contextvars.bind_contextvars(visitor=str(visitor.id)[:8])
    return visitor.id


def require_visitor(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> VisitorContext:
    """Pengunjung dari cookie, atau buat baru (dibatasi per IP agar tabel tidak dibanjiri)."""
    vid = optional_visitor(request, db, settings)
    if vid is not None:
        return VisitorContext(vid, is_new=False)

    limiter: SlidingWindowLimiter = request.app.state.visitor_create_limiter
    limiter.set_limit(get_demo_limits(request, settings).new_visitors_per_hour_per_ip)
    wait = limiter.check(client_ip(request, settings))
    if wait is not None:
        raise ChatError(
            "too_many_visitors",
            "Terlalu banyak permintaan dari jaringan ini. Coba lagi nanti.",
            status=429,
            retry_after_s=max(int(wait), 1),
        )
    visitor = create_visitor(db)
    structlog.contextvars.bind_contextvars(visitor=str(visitor.id)[:8])
    return VisitorContext(visitor.id, is_new=True)


def set_visitor_cookie(response: Response, visitor_id: uuid.UUID, settings: Settings) -> None:
    response.set_cookie(
        settings.cookie_name,
        str(visitor_id),
        max_age=settings.cookie_max_age_days * 86400,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )
