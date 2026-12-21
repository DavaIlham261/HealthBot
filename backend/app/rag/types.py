from dataclasses import dataclass, field


@dataclass(frozen=True, slots=True)
class RetrievedChunk:
    id: int
    content: str
    source_url: str
    section_title: str | None
    score: float  # kemiripan kosinus (1 - jarak kosinus); makin tinggi makin mirip


@dataclass(frozen=True, slots=True)
class RAGAnswer:
    text: str
    sources: list[str]  # URL unik, urut sesuai peringkat chunk
    chunks: list[RetrievedChunk]
    standalone_question: str
    # None bila tidak ada konteks relevan (LLM tidak dipanggil sama sekali).
    model_id: str | None
    fallback_depth: int = 0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    timings_ms: dict[str, int] = field(default_factory=dict)

    @property
    def grounded(self) -> bool:
        """True bila jawaban disusun dari konteks yang ditemukan."""
        return self.model_id is not None


@dataclass(frozen=True, slots=True)
class RAGDone:
    """Penutup streaming RAG: berisi jawaban lengkap beserta sumber dan timing."""

    answer: RAGAnswer
