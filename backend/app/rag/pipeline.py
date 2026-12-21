import time
from collections.abc import AsyncIterator, Sequence
from typing import Protocol

import structlog

from app.llm.types import Completion, Delta, Done, Message, StreamItem
from app.rag.dedupe import unique_sources
from app.rag.prompts import DEFAULT_SYSTEM_PROMPT, NO_CONTEXT_MESSAGE, build_generation_messages
from app.rag.retriever import Retriever
from app.rag.rewriter import QueryRewriter
from app.rag.types import RAGAnswer, RAGDone, RetrievedChunk

log = structlog.get_logger()


class LLM(Protocol):
    async def complete(self, messages: Sequence[Message]) -> Completion: ...

    def stream(self, messages: Sequence[Message]) -> AsyncIterator[StreamItem]: ...


def _ms(start: float) -> int:
    return round((time.perf_counter() - start) * 1000)


class RAGPipeline:
    """rewrite -> retrieve -> generate, dengan timing per tahap.

    Mengembalikan objek bertipe (RAGAnswer), jadi tidak ada lagi bug "kadang return 2
    nilai, kadang 3" seperti `rag.ask()` lama. Error LLM (LLMError) dibiarkan naik ke
    pemanggil (API), yang memetakannya ke respons yang ramah.
    """

    def __init__(
        self,
        *,
        retriever: Retriever,
        llm: LLM,
        rewriter: QueryRewriter | None = None,
        default_n_results: int = 7,
    ) -> None:
        self._retriever = retriever
        self._llm = llm
        self._rewriter = rewriter or QueryRewriter(llm)
        self._default_n = default_n_results

    async def _prepare(
        self, question: str, history: Sequence[Message], n_results: int | None
    ) -> tuple[str, list[RetrievedChunk], dict[str, int]]:
        timings: dict[str, int] = {}
        start = time.perf_counter()
        standalone = await self._rewriter.rewrite(question, history)
        timings["rewrite_ms"] = _ms(start)

        start = time.perf_counter()
        chunks = await self._retriever.search(standalone, n_results or self._default_n)
        timings["retrieve_ms"] = _ms(start)
        return standalone, chunks, timings

    def _no_context(self, standalone: str, timings: dict[str, int]) -> RAGAnswer:
        log.info("rag.no_context", **timings)
        return RAGAnswer(
            text=NO_CONTEXT_MESSAGE,
            sources=[],
            chunks=[],
            standalone_question=standalone,
            model_id=None,
            timings_ms=timings,
        )

    def _finish(
        self,
        completion: Completion,
        standalone: str,
        chunks: list[RetrievedChunk],
        timings: dict[str, int],
    ) -> RAGAnswer:
        answer = RAGAnswer(
            text=completion.text,
            sources=unique_sources(chunks),
            chunks=chunks,
            standalone_question=standalone,
            model_id=completion.model_id,
            fallback_depth=completion.fallback_depth,
            prompt_tokens=completion.prompt_tokens,
            completion_tokens=completion.completion_tokens,
            timings_ms=timings,
        )
        # Metadata saja; tidak ada isi pertanyaan, konteks, atau jawaban di log.
        log.info(
            "rag.answered",
            model_id=answer.model_id,
            n_chunks=len(chunks),
            fallback_depth=answer.fallback_depth,
            **timings,
        )
        return answer

    async def answer(
        self,
        question: str,
        history: Sequence[Message] = (),
        *,
        n_results: int | None = None,
        system_prompt: str | None = None,
    ) -> RAGAnswer:
        standalone, chunks, timings = await self._prepare(question, history, n_results)
        if not chunks:
            return self._no_context(standalone, timings)

        messages = build_generation_messages(
            system_prompt or DEFAULT_SYSTEM_PROMPT, standalone, chunks
        )
        start = time.perf_counter()
        completion = await self._llm.complete(messages)
        timings["generate_ms"] = _ms(start)
        return self._finish(completion, standalone, chunks, timings)

    async def stream(
        self,
        question: str,
        history: Sequence[Message] = (),
        *,
        n_results: int | None = None,
        system_prompt: str | None = None,
    ) -> AsyncIterator[Delta | RAGDone]:
        standalone, chunks, timings = await self._prepare(question, history, n_results)
        if not chunks:
            answer = self._no_context(standalone, timings)
            yield Delta(answer.text)
            yield RAGDone(answer)
            return

        messages = build_generation_messages(
            system_prompt or DEFAULT_SYSTEM_PROMPT, standalone, chunks
        )
        start = time.perf_counter()
        async for item in self._llm.stream(messages):
            if isinstance(item, Delta):
                yield item
            elif isinstance(item, Done):
                timings["generate_ms"] = _ms(start)
                yield RAGDone(self._finish(item.completion, standalone, chunks, timings))
