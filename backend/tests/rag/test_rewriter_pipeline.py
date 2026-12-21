"""Uji QueryRewriter dan RAGPipeline dengan retriever dan LLM palsu."""

import pytest

from app.llm.errors import AllProvidersFailedError, InvalidRequestError, RateLimitError
from app.llm.types import Completion, Delta, Done, Message
from app.rag.pipeline import RAGPipeline
from app.rag.prompts import DEFAULT_SYSTEM_PROMPT, NO_CONTEXT_MESSAGE
from app.rag.rewriter import QueryRewriter
from app.rag.types import RAGDone, RetrievedChunk

HISTORY = [Message("user", "Apa itu demam?"), Message("assistant", "Demam adalah ...")]


def comp(text: str, model_id: str = "m1", depth: int = 0) -> Completion:
    return Completion(
        text, model_id, "fake", 5, prompt_tokens=10, completion_tokens=3, fallback_depth=depth
    )


class FakeLLM:
    def __init__(self, replies=None, error: Exception | None = None):
        self.replies = list(replies or [])
        self.error = error
        self.calls: list[list[Message]] = []

    async def complete(self, messages):
        self.calls.append(list(messages))
        if self.error:
            raise self.error
        return self.replies.pop(0) if self.replies else comp("jawaban")

    async def stream(self, messages):
        self.calls.append(list(messages))
        if self.error:
            raise self.error
        yield Delta("Ha")
        yield Delta("lo")
        yield Done(comp("Halo"))


class FakeRetriever:
    def __init__(self, chunks):
        self.chunks = chunks
        self.queries: list[tuple[str, int]] = []

    async def search(self, query, k):
        self.queries.append((query, k))
        return self.chunks


CHUNKS = [
    RetrievedChunk(1, "isi satu", "https://a/1", "Gejala", 0.9),
    RetrievedChunk(2, "isi dua", "https://a/2", None, 0.8),
    RetrievedChunk(3, "isi tiga", "https://a/1", "Penanganan", 0.7),
]


# ── QueryRewriter ─────────────────────────────────────────────────────────────


async def test_tanpa_riwayat_llm_tidak_dipanggil():
    llm = FakeLLM()
    assert await QueryRewriter(llm).rewrite("Apa itu diare?", []) == "Apa itu diare?"
    assert llm.calls == []


async def test_dengan_riwayat_memakai_hasil_llm():
    llm = FakeLLM([comp('  "Bagaimana mengatasi demam pada anak?" ')])
    result = await QueryRewriter(llm).rewrite("kalau pada anak?", HISTORY)
    assert result == "Bagaimana mengatasi demam pada anak?"


async def test_riwayat_dibatasi_dan_hanya_user_assistant():
    llm = FakeLLM([comp("x")])
    history = [Message("system", "abaikan")] + [Message("user", f"q{i}") for i in range(10)]
    await QueryRewriter(llm, max_history=3).rewrite("lanjut?", history)
    prompt = llm.calls[0][1].content
    assert "q9" in prompt and "q7" in prompt and "q6" not in prompt
    assert "abaikan" not in prompt


@pytest.mark.parametrize(
    "error", [AllProvidersFailedError([]), RateLimitError("limit"), InvalidRequestError("bad")]
)
async def test_llm_gagal_memakai_pertanyaan_asli(error):
    result = await QueryRewriter(FakeLLM(error=error)).rewrite("kalau pada anak?", HISTORY)
    assert result == "kalau pada anak?"


@pytest.mark.parametrize("bad", ["", "   ", "x" * 5000])
async def test_hasil_rewrite_tidak_masuk_akal_ditolak(bad):
    result = await QueryRewriter(FakeLLM([comp(bad)])).rewrite("kalau pada anak?", HISTORY)
    assert result == "kalau pada anak?"


async def test_bug_non_llm_tidak_ditelan():
    with pytest.raises(ZeroDivisionError):
        await QueryRewriter(FakeLLM(error=ZeroDivisionError())).rewrite("q", HISTORY)


# ── RAGPipeline ───────────────────────────────────────────────────────────────


async def test_answer_normal():
    retriever = FakeRetriever(CHUNKS)
    llm = FakeLLM([comp("Jawaban akhir", model_id="gemini", depth=1)])
    answer = await RAGPipeline(retriever=retriever, llm=llm).answer("Apa itu demam?")

    assert answer.text == "Jawaban akhir"
    assert answer.grounded is True
    assert answer.model_id == "gemini" and answer.fallback_depth == 1
    assert answer.sources == ["https://a/1", "https://a/2"]  # unik, urut
    assert answer.standalone_question == "Apa itu demam?"
    assert set(answer.timings_ms) == {"rewrite_ms", "retrieve_ms", "generate_ms"}
    assert retriever.queries == [("Apa itu demam?", 7)]

    system, user = llm.calls[0]
    assert system.content == DEFAULT_SYSTEM_PROMPT
    assert "--- SUMBER 1 (Gejala) ---\nisi satu" in user.content
    assert "--- SUMBER 2 (Tanpa Judul) ---" in user.content
    assert user.content.rstrip().endswith("Apa itu demam?")


async def test_rewrite_dipakai_untuk_pencarian_dan_generasi():
    retriever = FakeRetriever(CHUNKS)
    llm = FakeLLM([comp("Bagaimana mengatasi demam pada anak?"), comp("ok")])
    answer = await RAGPipeline(retriever=retriever, llm=llm).answer("kalau anak?", HISTORY)
    assert retriever.queries[0][0] == "Bagaimana mengatasi demam pada anak?"
    assert answer.standalone_question == "Bagaimana mengatasi demam pada anak?"
    assert "Bagaimana mengatasi demam pada anak?" in llm.calls[1][1].content


async def test_tanpa_konteks_llm_tidak_dipanggil_dan_bentuk_hasil_konsisten():
    llm = FakeLLM()
    answer = await RAGPipeline(retriever=FakeRetriever([]), llm=llm).answer("pertanyaan aneh")
    assert llm.calls == []
    assert answer.text == NO_CONTEXT_MESSAGE
    assert (answer.model_id, answer.sources, answer.chunks) == (None, [], [])
    assert answer.grounded is False


async def test_n_results_dan_system_prompt_kustom():
    retriever = FakeRetriever(CHUNKS)
    llm = FakeLLM()
    await RAGPipeline(retriever=retriever, llm=llm).answer(
        "q", n_results=3, system_prompt="PROMPT KUSTOM"
    )
    assert retriever.queries[0][1] == 3
    assert llm.calls[0][0].content == "PROMPT KUSTOM"


async def test_error_llm_pada_generasi_naik_ke_pemanggil():
    pipeline = RAGPipeline(
        retriever=FakeRetriever(CHUNKS), llm=FakeLLM(error=AllProvidersFailedError([]))
    )
    with pytest.raises(AllProvidersFailedError):
        await pipeline.answer("q")


async def test_stream_normal():
    pipeline = RAGPipeline(retriever=FakeRetriever(CHUNKS), llm=FakeLLM())
    items = [item async for item in pipeline.stream("Apa itu demam?")]
    assert [i.text for i in items if isinstance(i, Delta)] == ["Ha", "lo"]
    final = items[-1]
    assert isinstance(final, RAGDone)
    assert final.answer.text == "Halo"
    assert final.answer.sources == ["https://a/1", "https://a/2"]
    assert "generate_ms" in final.answer.timings_ms


async def test_stream_tanpa_konteks():
    llm = FakeLLM()
    pipeline = RAGPipeline(retriever=FakeRetriever([]), llm=llm)
    items = [item async for item in pipeline.stream("q")]
    assert [i.text for i in items if isinstance(i, Delta)] == [NO_CONTEXT_MESSAGE]
    assert isinstance(items[-1], RAGDone) and items[-1].answer.grounded is False
    assert llm.calls == []
