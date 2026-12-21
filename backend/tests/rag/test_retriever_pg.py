"""Uji PgVectorRetriever terhadap Postgres + pgvector sungguhan (butuh TEST_DATABASE_URL)."""

import pytest

from app.db.kb_models import EMBEDDING_DIM, KBChunk
from app.rag.retriever import PgVectorRetriever


def basis(i: int, strength: float = 1.0, other: int | None = None) -> list[float]:
    """Vektor 768 dimensi: sumbu i, opsional dicampur sedikit sumbu lain."""
    v = [0.0] * EMBEDDING_DIM
    v[i] = strength
    if other is not None:
        v[other] = 0.3
    return v


class FakeEmbedder:
    model_name = "fake"
    dim = EMBEDDING_DIM

    def __init__(self, mapping: dict[str, list[float]]):
        self.mapping = mapping

    async def embed_query(self, text):
        return self.mapping[text]

    async def embed_passages(self, texts):
        return [self.mapping[t] for t in texts]


def add_chunks(session_factory, rows):
    with session_factory.begin() as session:
        for i, (content, url, vec) in enumerate(rows):
            session.add(
                KBChunk(
                    legacy_id=f"c{i}",
                    source_url=url,
                    section_title=f"bagian {i}",
                    content=content,
                    embedding=vec,
                    embedding_model="fake",
                )
            )


async def test_urut_berdasarkan_kemiripan_dan_membawa_metadata(session_factory):
    add_chunks(
        session_factory,
        [
            ("tentang demam " * 20, "https://x/demam", basis(0)),
            ("tentang diare " * 20, "https://x/diare", basis(1)),
            ("tentang batuk " * 20, "https://x/batuk", basis(2)),
        ],
    )
    retriever = PgVectorRetriever(session_factory, FakeEmbedder({"q": basis(1, other=2)}))
    result = await retriever.search("q", 2)

    assert [c.source_url for c in result] == ["https://x/diare", "https://x/batuk"]
    assert result[0].section_title == "bagian 1"
    assert result[0].score > result[1].score > 0.0
    assert result[0].score == pytest.approx(0.958, abs=0.01)  # cos = 1/sqrt(1.09)


async def test_chunk_kembar_dibuang_tetapi_tetap_k_hasil(session_factory):
    kembar = "teks pembuka yang persis sama untuk dua chunk berbeda. " * 6
    add_chunks(
        session_factory,
        [
            (kembar, "https://x/a", basis(0)),
            (kembar + " (salinan)", "https://x/b", basis(0, other=5)),
            ("topik lain sama sekali " * 10, "https://x/c", basis(1)),
            ("topik ketiga yang juga berbeda " * 10, "https://x/d", basis(2)),
        ],
    )
    retriever = PgVectorRetriever(
        session_factory, FakeEmbedder({"q": basis(0)}), candidate_multiplier=3
    )
    result = await retriever.search("q", 2)
    assert len(result) == 2
    assert "https://x/b" not in [c.source_url for c in result]


async def test_min_score_menyaring(session_factory):
    add_chunks(
        session_factory,
        [("dekat " * 20, "https://x/1", basis(0)), ("jauh " * 20, "https://x/2", basis(9))],
    )
    retriever = PgVectorRetriever(session_factory, FakeEmbedder({"q": basis(0)}), min_score=0.5)
    assert [c.source_url for c in await retriever.search("q", 5)] == ["https://x/1"]


async def test_tabel_kosong_dan_k_nol(session_factory):
    retriever = PgVectorRetriever(session_factory, FakeEmbedder({"q": basis(0)}))
    assert await retriever.search("q", 5) == []
    assert await retriever.search("q", 0) == []
