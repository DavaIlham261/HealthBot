import asyncio
from collections.abc import Sequence
from typing import Any, Protocol

from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from app.db.kb_models import KBChunk
from app.rag.dedupe import dedupe_chunks
from app.rag.embedder import Embedder
from app.rag.types import RetrievedChunk


class Retriever(Protocol):
    async def search(self, query: str, k: int) -> list[RetrievedChunk]: ...


class PgVectorRetriever:
    """Pencarian vektor (jarak kosinus) di tabel kb_chunks.

    Mengambil `candidate_multiplier * k` kandidat lalu membuang yang nyaris kembar
    (dedupe), supaya hasil akhir tetap k chunk yang beragam.

    Belum ada pencarian leksikal (pengganti `$contains` di Chroma lama). Itu menunggu
    indeks full-text dan golden set untuk mengukur apakah benar-benar perlu.
    """

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        embedder: Embedder,
        *,
        candidate_multiplier: int = 2,
        min_score: float | None = None,
        dedupe_threshold: float = 0.85,
        ef_search: int = 100,
    ) -> None:
        self._session_factory = session_factory
        self._embedder = embedder
        self._ef_search = ef_search
        self._multiplier = max(1, candidate_multiplier)
        self._min_score = min_score
        self._dedupe_threshold = dedupe_threshold

    def _query(self, vector: Sequence[float], limit: int) -> Sequence[Any]:
        with self._session_factory() as session:
            # Makin besar ef_search makin akurat (dan lambat); minimal setara jumlah kandidat.
            # Ukur nilai yang pas untuk datamu dengan scripts/measure_recall.py.
            ef = max(int(self._ef_search), int(limit))
            session.execute(text(f"SET LOCAL hnsw.ef_search = {ef}"))
            distance = KBChunk.embedding.cosine_distance(list(vector))
            stmt = (
                select(
                    KBChunk.id,
                    KBChunk.content,
                    KBChunk.source_url,
                    KBChunk.section_title,
                    distance.label("distance"),
                )
                .order_by(distance)
                .limit(limit)
            )
            return session.execute(stmt).all()

    async def search(self, query: str, k: int) -> list[RetrievedChunk]:
        if k < 1:
            return []
        vector = await self._embedder.embed_query(query)
        rows = await asyncio.to_thread(self._query, vector, k * self._multiplier)
        chunks = [
            RetrievedChunk(
                id=row.id,
                content=row.content,
                source_url=row.source_url,
                section_title=row.section_title,
                score=1.0 - float(row.distance),
            )
            for row in rows
        ]
        if self._min_score is not None:
            chunks = [c for c in chunks if c.score >= self._min_score]
        return dedupe_chunks(chunks, threshold=self._dedupe_threshold)[:k]
