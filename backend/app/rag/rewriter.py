from collections.abc import Sequence
from typing import Protocol

import structlog

from app.llm.errors import LLMError
from app.llm.types import Completion, Message
from app.rag.prompts import build_rewrite_messages

log = structlog.get_logger()


class Completer(Protocol):
    async def complete(self, messages: Sequence[Message]) -> Completion: ...


class QueryRewriter:
    """Ubah pertanyaan lanjutan ("kalau untuk anak?") jadi pertanyaan mandiri.

    Beda dari kode lama: kalau LLM gagal, pencarian tetap jalan memakai pertanyaan
    asli (log warning), bukan membuat seluruh request gagal.
    """

    def __init__(self, llm: Completer, *, max_history: int = 4) -> None:
        self._llm = llm
        self._max_history = max_history

    async def rewrite(self, question: str, history: Sequence[Message]) -> str:
        recent = [m for m in history if m.role in ("user", "assistant")][-self._max_history :]
        if not recent:
            return question
        try:
            completion = await self._llm.complete(build_rewrite_messages(question, recent))
        except LLMError as exc:
            log.warning("rag.rewrite_failed", error=type(exc).__name__)
            return question

        rewritten = completion.text.strip().strip("\"'").strip()
        # Jaga-jaga model "menjawab" alih-alih menulis ulang: hasil yang kosong atau jauh
        # lebih panjang dari pertanyaan dianggap gagal.
        if not rewritten or len(rewritten) > max(300, 4 * len(question)):
            log.warning("rag.rewrite_rejected", length=len(rewritten))
            return question
        return rewritten
