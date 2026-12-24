import asyncio
import time
from collections.abc import Sequence
from typing import Any, Protocol

import structlog
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from app.db.kb_models import KBChunk
from app.rag.dedupe import dedupe_chunks
from app.rag.embedder import Embedder
from app.rag.lexical import query_terms, rrf
from app.rag.types import RetrievedChunk

log = structlog.get_logger()


class Retriever(Protocol):
    async def search(self, query: str, k: int) -> list[RetrievedChunk]: ...


class PgVectorRetriever:
    """Pencarian vektor (jarak kosinus) di tabel kb_chunks.

    Mengambil `candidate_multiplier * k` kandidat lalu membuang yang nyaris kembar
    (dedupe), supaya hasil akhir tetap k chunk yang beragam.

    Mode hibrida (`lexical=True`, bawaan): hasil vektor digabung dengan pencarian kata kunci
    (full-text Postgres atas slug URL, judul bagian, dan isi) lewat Reciprocal Rank Fusion.
    Ini menolong kata yang diabaikan embedding ("berdarah" pada "demam berdarah", singkatan
    "DBD"). Butuh migrasi 0005. `lexical=False` = vektor saja.
    """

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        embedder: Embedder,
        *,
        candidate_multiplier: int = 2,
        min_score: float | None = None,
        dedupe_threshold: float = 0.85,
        ef_search: int = 200,
        lexical: bool = True,
        lexical_candidates: int = 30,
    ) -> None:
        self._session_factory = session_factory
        self._embedder = embedder
        self._ef_search = ef_search
        self._multiplier = max(1, candidate_multiplier)
        self._min_score = min_score
        self._dedupe_threshold = dedupe_threshold
        self._lexical = lexical
        self._lexical_candidates = lexical_candidates

    def _lexical_ids(self, session: Session, terms: list[str], limit: int) -> list[int]:
        """id chunk menurut kecocokan kata kunci: semua kata dulu (AND), lalu sebagian (OR)."""
        stmt = text(
            "SELECT id FROM kb_chunks "
            "WHERE search_tsv @@ to_tsquery('simple', :tsq) AND id <> ALL(:seen) "
            "ORDER BY ts_rank_cd(search_tsv, to_tsquery('simple', :tsq)) DESC, id "
            "LIMIT :n"
        )
        ids: list[int] = []
        modes = [" & ", " | "] if len(terms) > 1 else [" & "]
        for joiner in modes:
            found = session.execute(
                stmt, {"tsq": joiner.join(terms), "seen": ids, "n": limit - len(ids)}
            ).scalars()
            ids.extend(found)
            if len(ids) >= limit:
                break
        return ids

    def _hybrid_query(self, query: str, vector: Sequence[float], limit: int) -> list[Any]:
        terms = query_terms(query)
        n = max(limit, self._lexical_candidates)
        with self._session_factory() as session:
            session.execute(text(f"SET LOCAL hnsw.ef_search = {max(int(self._ef_search), n)}"))
            by_id = {row.id: row for row in self._select_vector(session, vector, n)}
            vector_ids = list(by_id)
            lexical_ids = self._lexical_ids(session, terms, n) if terms else []

            missing = [i for i in lexical_ids if i not in by_id]
            if missing:
                distance = KBChunk.embedding.cosine_distance(list(vector))
                rows = session.execute(
                    select(
                        KBChunk.id,
                        KBChunk.content,
                        KBChunk.source_url,
                        KBChunk.section_title,
                        distance.label("distance"),
                    ).where(KBChunk.id.in_(missing))
                ).all()
                by_id.update({row.id: row for row in rows})

        fused = rrf([vector_ids, lexical_ids])[:limit]
        return [by_id[i] for i in fused]

    @staticmethod
    def _select_vector(session: Session, vector: Sequence[float], limit: int) -> Sequence[Any]:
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

    def _query(self, vector: Sequence[float], limit: int) -> Sequence[Any]:
        with self._session_factory() as session:
            # Makin besar ef_search makin akurat (dan lambat); minimal setara jumlah kandidat.
            # Ukur nilai yang pas untuk datamu dengan scripts/measure_recall.py.
            ef = max(int(self._ef_search), int(limit))
            session.execute(text(f"SET LOCAL hnsw.ef_search = {ef}"))
            return self._select_vector(session, vector, limit)

    async def search(self, query: str, k: int) -> list[RetrievedChunk]:
        if k < 1:
            return []
        start = time.perf_counter()
        vector = await self._embedder.embed_query(query)
        embed_ms = round((time.perf_counter() - start) * 1000)
        limit = k * self._multiplier
        start = time.perf_counter()
        if self._lexical:
            rows = await asyncio.to_thread(self._hybrid_query, query, vector, limit)
        else:
            rows = await asyncio.to_thread(self._query, vector, limit)
        # Metadata saja (tanpa isi query).
        log.info(
            "retrieval.done",
            embed_ms=embed_ms,
            search_ms=round((time.perf_counter() - start) * 1000),
            hybrid=self._lexical,
            n_candidates=len(rows),
        )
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
