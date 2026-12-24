"""Alur satu giliran chat untuk pengunjung anonim.

prepare()  -> rate limit, sesi (milik pengunjung ini), kuota, riwayat.   [sebelum respons dimulai]
answer() / stream_events() -> jalankan RAG, simpan hasil.
Kegagalan penyedia LLM mengembalikan jatah kuota dan membuang sesi baru yang masih kosong.

Operasi database bersifat sinkron dan dijalankan di thread (asyncio.to_thread); tiap operasi
memakai session-nya sendiri, jadi aman dipakai dari generator streaming.
"""

import asyncio
import json
import math
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import structlog
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session, sessionmaker

from app.chat import quota
from app.chat.errors import ChatError
from app.chat.schemas import AnswerOut
from app.core.config import Settings
from app.core.ratelimit import SlidingWindowLimiter
from app.db.models import ChatMessage, ChatSession, LLMTrace, PromptVersion
from app.llm.errors import LLMError
from app.llm.types import Delta, Message
from app.rag.pipeline import RAGPipeline
from app.rag.types import RAGAnswer, RAGDone

log = structlog.get_logger()

SYSTEM_PROMPT_NAME = "system"
TITLE_MAX = 60


@dataclass(frozen=True, slots=True)
class Turn:
    session_id: uuid.UUID
    is_new_session: bool
    visitor_id: uuid.UUID
    message: str
    history: list[Message]
    system_prompt: str | None
    quota: quota.QuotaStatus
    request_id: str | None


@dataclass(frozen=True, slots=True)
class SavedAnswer:
    answer: RAGAnswer
    message_id: uuid.UUID


def sse(event: str, data: dict[str, Any]) -> str:
    # json.dumps menghasilkan satu baris (newline di-escape), aman untuk field "data:".
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def to_chat_error(exc: Exception) -> ChatError:
    if isinstance(exc, LLMError):
        return ChatError(
            "llm_unavailable",
            "Layanan AI sedang sibuk atau tidak tersedia. Coba lagi sebentar lagi.",
            status=503,
        )
    return ChatError("internal_error", "Terjadi kesalahan di server.", status=500)


class ChatService:
    def __init__(
        self,
        pipeline: RAGPipeline,
        session_factory: sessionmaker[Session],
        settings: Settings,
    ) -> None:
        self._pipeline = pipeline
        self._sf = session_factory
        self._settings = settings
        self._limiter = SlidingWindowLimiter(settings.messages_per_minute, 60)

    # ── persiapan ─────────────────────────────────────────────────────────────
    async def prepare(
        self, visitor_id: uuid.UUID, session_id: uuid.UUID | None, message: str
    ) -> Turn:
        wait = self._limiter.check(str(visitor_id))
        if wait is not None:
            raise ChatError(
                "rate_limited",
                "Terlalu cepat. Tunggu sebentar sebelum mengirim pesan lagi.",
                status=429,
                retry_after_s=max(math.ceil(wait), 1),
            )
        request_id = structlog.contextvars.get_contextvars().get("request_id")
        return await asyncio.to_thread(
            self._prepare_sync, visitor_id, session_id, message, request_id
        )

    def _prepare_sync(
        self,
        visitor_id: uuid.UUID,
        session_id: uuid.UUID | None,
        message: str,
        request_id: str | None,
    ) -> Turn:
        s = self._settings
        with self._sf() as db:
            is_new = session_id is None
            if session_id is None:
                count = db.scalar(
                    select(func.count())
                    .select_from(ChatSession)
                    .where(ChatSession.visitor_id == visitor_id)
                )
                if (count or 0) >= s.max_sessions_per_visitor:
                    raise ChatError(
                        "session_limit",
                        "Jumlah percakapan sudah mencapai batas. Hapus yang lama dulu.",
                        status=409,
                    )
                chat = ChatSession(visitor_id=visitor_id)
                db.add(chat)
                db.flush()
            else:
                # Filter pemilik di query yang sama: sesi orang lain = "tidak ada".
                chat = db.scalar(
                    select(ChatSession).where(
                        ChatSession.id == session_id, ChatSession.visitor_id == visitor_id
                    )
                )
                if chat is None:
                    raise ChatError("session_not_found", "Percakapan tidak ditemukan.", status=404)

            try:
                status = quota.consume(
                    db,
                    visitor_id,
                    visitor_limit=s.visitor_daily_limit,
                    global_limit=s.global_daily_limit,
                    tz=s.quota_timezone,
                )
            except quota.QuotaExceeded as exc:
                if exc.scope == "global":
                    raise ChatError(
                        "demo_capacity",
                        "Kuota demo hari ini untuk semua pengunjung sudah habis. Coba lagi besok.",
                        status=429,
                        retry_after_s=exc.retry_after_s,
                    ) from exc
                raise ChatError(
                    "quota_exceeded",
                    "Batas pesan harianmu sudah tercapai. Coba lagi besok.",
                    status=429,
                    retry_after_s=exc.retry_after_s,
                ) from exc

            history: list[Message] = []
            if not is_new:
                rows = db.execute(
                    select(ChatMessage.role, ChatMessage.content)
                    .where(ChatMessage.session_id == chat.id, ChatMessage.is_error.is_(False))
                    .order_by(ChatMessage.created_at.desc())
                    .limit(s.history_messages)
                ).all()
                history = [Message(r.role, r.content) for r in reversed(rows)]  # type: ignore[arg-type]

            prompt = db.scalar(
                select(PromptVersion.content).where(
                    PromptVersion.name == SYSTEM_PROMPT_NAME, PromptVersion.is_active.is_(True)
                )
            )
            return Turn(
                session_id=chat.id,
                is_new_session=is_new,
                visitor_id=visitor_id,
                message=message,
                history=history,
                system_prompt=prompt,
                quota=status,
                request_id=request_id,
            )

    # ── eksekusi ──────────────────────────────────────────────────────────────
    async def answer(self, turn: Turn) -> SavedAnswer:
        try:
            result = await self._pipeline.answer(
                turn.message, turn.history, system_prompt=turn.system_prompt
            )
        except Exception as exc:
            await self._fail(turn, exc)
            raise to_chat_error(exc) from exc
        return await self._save(turn, result)

    async def stream_events(self, turn: Turn) -> AsyncIterator[str]:
        # Konteks log tidak selalu terbawa ke generator streaming; ikat ulang.
        structlog.contextvars.bind_contextvars(
            request_id=turn.request_id, visitor=str(turn.visitor_id)[:8]
        )
        yield sse("session", {"session_id": str(turn.session_id)})
        result: RAGAnswer | None = None
        try:
            async for item in self._pipeline.stream(
                turn.message, turn.history, system_prompt=turn.system_prompt
            ):
                if isinstance(item, Delta):
                    yield sse("delta", {"text": item.text})
                elif isinstance(item, RAGDone):
                    result = item.answer
            if result is None:
                raise RuntimeError("stream selesai tanpa jawaban")
            saved = await self._save(turn, result)
        except asyncio.CancelledError:
            # Klien menutup koneksi di tengah jalan: jatah tidak dikembalikan.
            log.info("chat.client_disconnected", session_id=str(turn.session_id))
            raise
        except Exception as exc:
            await self._fail(turn, exc)
            err = to_chat_error(exc)
            yield sse("error", {"code": err.code, "message": err.message})
            return
        yield sse("done", self._done_payload(saved, turn))

    @staticmethod
    def _done_payload(saved: SavedAnswer, turn: Turn) -> dict[str, Any]:
        return {
            "message_id": str(saved.message_id),
            "sources": saved.answer.sources,
            "model_id": saved.answer.model_id,
            "grounded": saved.answer.grounded,
            "remaining": turn.quota.remaining,
        }

    @staticmethod
    def answer_out(saved: SavedAnswer) -> AnswerOut:
        return AnswerOut(
            id=saved.message_id,
            content=saved.answer.text,
            sources=saved.answer.sources,
            model_id=saved.answer.model_id,
            grounded=saved.answer.grounded,
        )

    # ── penyimpanan ───────────────────────────────────────────────────────────
    async def _save(self, turn: Turn, result: RAGAnswer) -> SavedAnswer:
        message_id = await asyncio.to_thread(self._save_sync, turn, result)
        return SavedAnswer(answer=result, message_id=message_id)

    def _save_sync(self, turn: Turn, result: RAGAnswer) -> uuid.UUID:
        with self._sf() as db:
            db.add(ChatMessage(session_id=turn.session_id, role="user", content=turn.message))
            assistant = ChatMessage(
                session_id=turn.session_id,
                role="assistant",
                content=result.text,
                model_id=result.model_id,
                sources=result.sources,
                # Hanya rujukan (id/URL/skor); isi chunk bisa dibaca ulang dari kb_chunks.
                retrieval_context=[
                    {
                        "chunk_id": c.id,
                        "source_url": c.source_url,
                        "section_title": c.section_title,
                        "score": round(c.score, 4),
                    }
                    for c in result.chunks
                ],
                latency_ms=sum(result.timings_ms.values()),
            )
            db.add(assistant)
            db.add(
                LLMTrace(
                    request_id=turn.request_id,
                    session_id=turn.session_id,
                    model_id=result.model_id,
                    fallback_depth=result.fallback_depth,
                    prompt_tokens=result.prompt_tokens,
                    completion_tokens=result.completion_tokens,
                    timings_ms=result.timings_ms,
                )
            )
            chat = db.get(ChatSession, turn.session_id)
            if chat is not None:
                if chat.title is None:
                    chat.title = turn.message[:TITLE_MAX]
                chat.updated_at = func.now()
            db.commit()
            return assistant.id

    async def _fail(self, turn: Turn, exc: Exception) -> None:
        if isinstance(exc, LLMError):
            log.warning(
                "chat.llm_failed", error=type(exc).__name__, session_id=str(turn.session_id)
            )
        else:
            log.exception("chat.failed", session_id=str(turn.session_id))
        await asyncio.to_thread(self._fail_sync, turn, exc)

    def _fail_sync(self, turn: Turn, exc: Exception) -> None:
        try:
            with self._sf() as db:
                quota.refund(db, turn.visitor_id, turn.quota.day)
                db.add(
                    LLMTrace(
                        request_id=turn.request_id,
                        session_id=turn.session_id,
                        error=type(exc).__name__[:200],
                    )
                )
                if turn.is_new_session:
                    # Sesi baru yang tak pernah mendapat jawaban tidak perlu muncul di daftar.
                    # Trace-nya dipertahankan (FK SET NULL), jadi hapus setelah trace tersimpan.
                    db.flush()
                    db.execute(delete(ChatSession).where(ChatSession.id == turn.session_id))
                db.commit()
        except Exception:
            log.exception("chat.fail_cleanup_error", session_id=str(turn.session_id))
