"""Endpoint mode pemilik (/api/owner/*).

Semua jalur di sini dijaga `require_owner` (JWT Cloudflare Access + daftar email).
Isinya: chat tanpa kuota, ubah batas demo, urutan model, versi prompt, dan ringkasan trace.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any

import structlog
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy.orm import Session

from app.api.chat import delete_session_of, messages_of, sessions_of, stream_response
from app.api.deps import get_chat_service
from app.chat.errors import ChatError
from app.chat.limits import DemoLimits
from app.chat.principal import Principal
from app.chat.schemas import ChatRequest, MessageOut, SessionOut
from app.chat.service import ChatService
from app.core.config import Settings, get_settings
from app.db.models import ChatMessage, ChatSession
from app.db.session import get_db
from app.owner import store
from app.owner.access import OwnerContext, require_owner
from app.rag.prompts import DEFAULT_SYSTEM_PROMPT

log = structlog.get_logger()

# Dependency tingkat router: tidak ada satu pun jalur di sini yang bisa lupa dijaga.
router = APIRouter(prefix="/api/owner", dependencies=[Depends(require_owner)])

PromptText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=20, max_length=20000)
]


# ── skema ───────────────────────────────────────────────────────────────────────


class PromptIn(BaseModel):
    content: PromptText
    activate: bool = False


class PromptOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    content: str
    is_active: bool
    created_at: datetime
    created_by: str | None


class ModelItem(BaseModel):
    id: str = Field(min_length=1, max_length=100)
    enabled: bool


class ModelOrderIn(BaseModel):
    models: list[ModelItem] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def _check(self) -> "ModelOrderIn":
        ids = [m.id for m in self.models]
        if len(set(ids)) != len(ids):
            raise ValueError("id model tidak boleh ganda")
        if not any(m.enabled for m in self.models):
            raise ValueError("minimal satu model harus aktif")
        return self


class TraceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    request_id: str | None
    model_id: str | None
    fallback_depth: int
    prompt_tokens: int | None
    completion_tokens: int | None
    timings_ms: dict[str, Any]
    error: str | None
    created_at: datetime


def _service(request: Request) -> ChatService | None:
    return getattr(request.app.state, "chat_service", None)


# ── identitas dan ringkasan ─────────────────────────────────────────────────────


@router.get("/me")
def me(owner: OwnerContext = Depends(require_owner)) -> dict[str, str]:
    return {"email": owner.email}


@router.get("/overview")
def overview(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    service = _service(request)
    defaults = DemoLimits.from_settings(settings)
    current = service.limits.get() if service else store.saved_demo_limits(db, defaults)
    prompts = store.list_prompts(db)
    active = next((p for p in prompts if p.is_active), None)
    return {
        "service_ready": service is not None,
        "limits": current.model_dump(),
        "limits_defaults": defaults.model_dump(),
        "usage_today": store.usage_today(db, settings.quota_timezone),
        "models": service.router.snapshot() if service and service.router else [],
        "prompt": {"active_id": active.id if active else None, "versions": len(prompts)},
        "traces": store.trace_summary(db, hours=24),
    }


# ── batas demo ──────────────────────────────────────────────────────────────────


@router.put("/settings/demo-limits")
def set_demo_limits(
    body: DemoLimits,
    request: Request,
    owner: OwnerContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    store.save_setting(db, store.DEMO_LIMITS_KEY, body.model_dump(), owner.email)
    db.commit()
    service = _service(request)
    if service:
        service.limits.set(body)  # berlaku seketika
    log.info("owner.demo_limits_updated", **body.model_dump())
    return body.model_dump()


@router.delete("/settings/demo-limits")
def reset_demo_limits(
    request: Request,
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    """Kembali ke nilai dari environment (.env)."""
    store.delete_setting(db, store.DEMO_LIMITS_KEY)
    db.commit()
    defaults = DemoLimits.from_settings(settings)
    service = _service(request)
    if service:
        service.limits.set(defaults)
    log.info("owner.demo_limits_reset")
    return defaults.model_dump()


# ── model ───────────────────────────────────────────────────────────────────────


@router.put("/settings/model-order")
def set_model_order(
    body: ModelOrderIn,
    request: Request,
    owner: OwnerContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    service = _service(request)
    if service is None or service.router is None:
        raise ChatError("service_unavailable", "Layanan chat belum siap.", status=503)
    known = {row["model_id"] for row in service.router.snapshot()}
    unknown = [m.id for m in body.models if m.id not in known]
    if unknown:
        raise ChatError("model_unknown", f"Model tidak dikenal: {', '.join(unknown)}.", status=422)
    store.save_setting(
        db,
        store.MODEL_ORDER_KEY,
        [{"id": m.id, "enabled": m.enabled} for m in body.models],
        owner.email,
    )
    db.commit()
    service.router.set_order([(m.id, m.enabled) for m in body.models])
    log.info("owner.model_order_updated", order=[(m.id, m.enabled) for m in body.models])
    return service.router.snapshot()


# ── prompt ──────────────────────────────────────────────────────────────────────


@router.get("/prompts")
def list_prompts(db: Session = Depends(get_db)) -> dict[str, Any]:
    versions = [PromptOut.model_validate(p) for p in store.list_prompts(db)]
    return {"default": DEFAULT_SYSTEM_PROMPT, "versions": versions}


@router.post("/prompts", status_code=201)
def create_prompt(
    body: PromptIn,
    owner: OwnerContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> PromptOut:
    row = store.create_prompt(db, body.content, owner.email, activate=body.activate)
    log.info("owner.prompt_created", prompt_id=row.id, active=row.is_active)
    return PromptOut.model_validate(row)


@router.post("/prompts/deactivate", status_code=204)
def deactivate_prompts(db: Session = Depends(get_db)) -> Response:
    """Kembali memakai prompt bawaan di kode."""
    store.deactivate_prompts(db)
    log.info("owner.prompt_reset_to_default")
    return Response(status_code=204)


@router.post("/prompts/{prompt_id}/activate")
def activate_prompt(prompt_id: int, db: Session = Depends(get_db)) -> PromptOut:
    row = store.activate_prompt(db, prompt_id)
    log.info("owner.prompt_activated", prompt_id=row.id)
    return PromptOut.model_validate(row)


# ── trace ───────────────────────────────────────────────────────────────────────


@router.get("/traces", response_model=list[TraceOut])
def traces(limit: int = Query(50, ge=1, le=200), db: Session = Depends(get_db)):
    return store.recent_traces(db, limit)


# ── chat pemilik: sesi atas nama email, tanpa kuota ─────────────────────────────


@router.get("/sessions", response_model=list[SessionOut])
def list_sessions(
    owner: OwnerContext = Depends(require_owner), db: Session = Depends(get_db)
) -> list[ChatSession]:
    return sessions_of(db, Principal.owner(owner.email))


@router.get("/sessions/{session_id}/messages", response_model=list[MessageOut])
def list_messages(
    session_id: uuid.UUID,
    owner: OwnerContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> list[ChatMessage]:
    return messages_of(db, Principal.owner(owner.email), session_id)


@router.delete("/sessions/{session_id}", status_code=204)
def delete_session(
    session_id: uuid.UUID,
    owner: OwnerContext = Depends(require_owner),
    db: Session = Depends(get_db),
) -> Response:
    delete_session_of(db, Principal.owner(owner.email), session_id)
    return Response(status_code=204)


@router.post("/chat/stream")
async def chat_stream(
    body: ChatRequest,
    service: ChatService = Depends(get_chat_service),
    owner: OwnerContext = Depends(require_owner),
) -> StreamingResponse:
    turn = await service.prepare(Principal.owner(owner.email), body.session_id, body.message)
    return stream_response(service, turn)
