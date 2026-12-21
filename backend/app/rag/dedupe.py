import difflib
from collections.abc import Sequence

from app.rag.types import RetrievedChunk


def dedupe_chunks(
    chunks: Sequence[RetrievedChunk],
    *,
    threshold: float = 0.85,
    prefix_chars: int = 150,
) -> list[RetrievedChunk]:
    """Buang chunk yang awalnya nyaris sama dengan chunk yang peringkatnya lebih tinggi.

    Port dari `is_duplicate` di rag_service.py lama: hanya `prefix_chars` karakter
    pertama yang dibandingkan (murah), urutan input dipertahankan.
    """
    kept: list[RetrievedChunk] = []
    for chunk in chunks:
        head = chunk.content[:prefix_chars]
        duplicate = any(
            difflib.SequenceMatcher(None, head, other.content[:prefix_chars]).ratio() > threshold
            for other in kept
        )
        if not duplicate:
            kept.append(chunk)
    return kept


def unique_sources(chunks: Sequence[RetrievedChunk]) -> list[str]:
    """URL sumber unik, urut sesuai peringkat chunk, tanpa yang kosong."""
    seen: dict[str, None] = {}
    for chunk in chunks:
        url = chunk.source_url.strip()
        if url:
            seen.setdefault(url, None)
    return list(seen)
