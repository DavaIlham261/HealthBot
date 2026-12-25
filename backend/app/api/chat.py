import uuid

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.api.deps import (
    VisitorContext,
    get_chat_service,
    get_demo_limits,
    optional_visitor,
    require_visitor,
    set_visitor_cookie,
)
from app.chat import quota
from app.chat.errors import ChatError
from app.chat.principal import Principal
from app.chat.schemas import (
    ChatRequest,
    ChatResponse,
    LimitsOut,
    MessageOut,
    SessionOut,
)
from app.chat.service import ChatService, Turn
from app.core.config import Settings, get_settings
from app.db.models import ChatMessage, ChatSession, Visitor
from app.db.session import get_db

router = APIRouter(prefix="/api")

MAX_MESSAGES_RETURNED = 500


@router.get("/limits", response_model=LimitsOut)
def limits(
    request: Request,
    visitor_id: uuid.UUID | None = Depends(optional_visitor),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> LimitsOut:
    status = quota.read_status(
        db,
        visitor_id,
        visitor_limit=get_demo_limits(request, settings).visitor_daily_limit,
        tz=settings.quota_timezone,
    )
    return LimitsOut(
        daily_limit=status.limit,
        used=status.used,
        remaining=status.remaining,
        resets_at=status.resets_at,
    )


# ── Fungsi bersama untuk pengunjung dan pemilik ─────────────────────────────────
# Dipakai juga oleh app/owner/api.py. Semuanya menerima Principal dan menyaring dengan
# principal.owns(), jadi satu pihak tidak pernah bisa menyentuh sesi pihak lain.


def sessions_of(db: Session, principal: Principal) -> list[ChatSession]:
    return list(
        db.scalars(
            select(ChatSession).where(principal.owns()).order_by(ChatSession.updated_at.desc())
        )
    )


def messages_of(db: Session, principal: Principal, session_id: uuid.UUID) -> list[ChatMessage]:
    owned = db.scalar(select(ChatSession.id).where(ChatSession.id == session_id, principal.owns()))
    if owned is None:
        raise ChatError("session_not_found", "Percakapan tidak ditemukan.", status=404)
    return list(
        db.scalars(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at)
            .limit(MAX_MESSAGES_RETURNED)
        )
    )


def delete_session_of(db: Session, principal: Principal, session_id: uuid.UUID) -> None:
    deleted = db.execute(
        delete(ChatSession).where(ChatSession.id == session_id, principal.owns())
    ).rowcount
    db.commit()
    if not deleted:
        raise ChatError("session_not_found", "Percakapan tidak ditemukan.", status=404)


def stream_response(service: ChatService, turn: Turn) -> StreamingResponse:
    return StreamingResponse(
        service.stream_events(turn),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/sessions", response_model=list[SessionOut])
def list_sessions(
    visitor_id: uuid.UUID | None = Depends(optional_visitor), db: Session = Depends(get_db)
) -> list[ChatSession]:
    if visitor_id is None:
        return []
    return sessions_of(db, Principal.visitor(visitor_id))


@router.get("/sessions/{session_id}/messages", response_model=list[MessageOut])
def list_messages(
    session_id: uuid.UUID,
    visitor_id: uuid.UUID | None = Depends(optional_visitor),
    db: Session = Depends(get_db),
) -> list[ChatMessage]:
    if visitor_id is None:
        raise ChatError("session_not_found", "Percakapan tidak ditemukan.", status=404)
    return messages_of(db, Principal.visitor(visitor_id), session_id)


@router.delete("/sessions/{session_id}", status_code=204)
def delete_session(
    session_id: uuid.UUID,
    visitor_id: uuid.UUID | None = Depends(optional_visitor),
    db: Session = Depends(get_db),
) -> Response:
    if visitor_id is None:
        raise ChatError("session_not_found", "Percakapan tidak ditemukan.", status=404)
    delete_session_of(db, Principal.visitor(visitor_id), session_id)
    return Response(status_code=204)


@router.delete("/me", status_code=204)
def delete_me(
    visitor_id: uuid.UUID | None = Depends(optional_visitor),
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> Response:
    """Hapus semua data pengunjung ini (sesi dan pesan ikut terhapus lewat CASCADE)."""
    if visitor_id is not None:
        db.execute(delete(Visitor).where(Visitor.id == visitor_id))
        db.commit()
    out = Response(status_code=204)
    out.delete_cookie(settings.cookie_name, path="/")
    return out


@router.post("/chat", response_model=ChatResponse)
async def chat(
    body: ChatRequest,
    response: Response,
    # service lebih dulu: bila layanan belum siap, jangan membuat pengunjung baru.
    service: ChatService = Depends(get_chat_service),
    ctx: VisitorContext = Depends(require_visitor),
    settings: Settings = Depends(get_settings),
) -> ChatResponse:
    set_visitor_cookie(response, ctx.id, settings)
    turn = await service.prepare(Principal.visitor(ctx.id), body.session_id, body.message)
    saved = await service.answer(turn)
    return ChatResponse(
        session_id=turn.session_id,
        answer=service.answer_out(saved),
        remaining=turn.quota.remaining if turn.quota else None,
    )


@router.post("/chat/stream")
async def chat_stream(
    body: ChatRequest,
    # service lebih dulu: bila layanan belum siap, jangan membuat pengunjung baru.
    service: ChatService = Depends(get_chat_service),
    ctx: VisitorContext = Depends(require_visitor),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    # Semua pemeriksaan (rate limit, kepemilikan sesi, kuota) terjadi SEBELUM stream dibuka,
    # sehingga penolakan berupa HTTP 4xx biasa, bukan event di tengah stream.
    turn = await service.prepare(Principal.visitor(ctx.id), body.session_id, body.message)
    response = stream_response(service, turn)
    # Response yang dikembalikan langsung tidak memakai header dari parameter Response,
    # jadi cookie dipasang di objek ini.
    set_visitor_cookie(response, ctx.id, settings)
    return response
