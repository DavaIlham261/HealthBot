"""Impor koleksi Chroma lama ke tabel kb_chunks (pgvector).

Sifat penting:
- Vektor disalin APA ADANYA (tidak di-embed ulang, tidak dinormalisasi).
- Aman diulang/dilanjutkan: baris dengan legacy_id yang sudah ada dilewati (ON CONFLICT).
- Memori terkendali: dibaca per batch.
- Tidak membuat indeks vektor; itu migrasi 0003, dijalankan SETELAH impor.
"""

import hashlib
import time
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.db.kb_models import EMBEDDING_DIM, KBChunk

log = structlog.get_logger()

# Kunci metadata yang dipetakan ke kolom sendiri; sisanya masuk kolom metadata (jsonb).
_COLUMN_KEYS = {"source_url", "section_title", "chunk_index"}


def _clean(value: Any) -> Any:
    """Buang karakter NUL (0x00) dari string, termasuk di dalam dict/list.

    Teks hasil scraping kadang memuatnya; PostgreSQL menolaknya baik di kolom text maupun
    di jsonb, dan satu baris saja membatalkan seluruh batch.
    """
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        return {_clean(k): _clean(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return value


@dataclass(frozen=True)
class ImportStats:
    read: int
    skipped_empty: int
    missing_source_url: int
    inserted: int  # selisih jumlah baris sebelum/sesudah (bukan rowcount, yang tidak andal)

    @property
    def already_present(self) -> int:
        return self.read - self.skipped_empty - self.inserted


def detect_distance_space(collection: Any) -> str | None:
    """Metrik jarak koleksi Chroma (best-effort; API-nya berbeda antar versi)."""
    metadata = getattr(collection, "metadata", None) or {}
    if metadata.get("hnsw:space"):
        return str(metadata["hnsw:space"])
    config = getattr(collection, "configuration", None)
    try:
        space = config["hnsw"]["space"]  # type: ignore[index]
        return str(space) if space else None
    except (TypeError, KeyError, AttributeError):
        return None


def iter_chroma_batches(collection: Any, batch_size: int) -> Iterator[dict[str, Any]]:
    offset = 0
    while True:
        batch = collection.get(
            limit=batch_size,
            offset=offset,
            include=["documents", "metadatas", "embeddings"],
        )
        ids = batch["ids"]
        if len(ids) == 0:
            return
        yield batch
        offset += len(ids)


def _to_rows(batch: dict[str, Any], embedding_model: str) -> tuple[list[dict[str, Any]], int, int]:
    rows: list[dict[str, Any]] = []
    skipped_empty = 0
    missing_url = 0
    documents = batch["documents"]
    metadatas = batch["metadatas"]
    embeddings = batch["embeddings"]
    for i, legacy_id in enumerate(batch["ids"]):
        content = documents[i] if documents is not None else None
        embedding = embeddings[i] if embeddings is not None else None
        if not content or not str(content).strip() or embedding is None:
            skipped_empty += 1
            continue
        vector = [float(x) for x in embedding]
        if len(vector) != EMBEDDING_DIM:
            raise ValueError(
                f"Dimensi embedding {len(vector)} != {EMBEDDING_DIM} pada id={legacy_id!r}. "
                "Kolom kb_chunks.embedding berdimensi tetap; model embedding salah?"
            )
        meta = _clean(dict(metadatas[i] or {})) if metadatas is not None else {}
        content = _clean(str(content))
        source_url = str(meta.get("source_url") or "")
        if not source_url:
            missing_url += 1
        chunk_index = meta.get("chunk_index")
        rows.append(
            {
                "legacy_id": _clean(str(legacy_id)),
                "source_url": source_url,
                "section_title": meta.get("section_title"),
                "content": content,
                "content_hash": hashlib.sha256(content.encode("utf-8")).hexdigest(),
                "chunk_index": chunk_index if isinstance(chunk_index, int) else None,
                "extra_metadata": {k: v for k, v in meta.items() if k not in _COLUMN_KEYS},
                "embedding": vector,
                "embedding_model": embedding_model,
            }
        )
    return rows, skipped_empty, missing_url


def _count(session_factory: sessionmaker[Session]) -> int:
    with session_factory() as session:
        return int(session.scalar(select(func.count()).select_from(KBChunk)) or 0)


def import_from_chroma(
    collection: Any,
    session_factory: sessionmaker[Session],
    *,
    embedding_model: str,
    batch_size: int = 1000,
    limit: int | None = None,
) -> ImportStats:
    before = _count(session_factory)
    read = skipped_empty = missing_url = 0
    started = time.perf_counter()

    for batch in iter_chroma_batches(collection, batch_size):
        ids: Sequence[str] = batch["ids"]
        if limit is not None and read + len(ids) > limit:
            keep = limit - read
            batch = {
                k: (v[:keep] if v is not None else None)
                for k, v in batch.items()
                if k != "included"
            }
            ids = batch["ids"]
        rows, empty, no_url = _to_rows(batch, embedding_model)
        read += len(ids)
        skipped_empty += empty
        missing_url += no_url

        if rows:
            try:
                with session_factory.begin() as session:
                    stmt = insert(KBChunk).on_conflict_do_nothing(index_elements=["legacy_id"])
                    session.execute(stmt, rows)
            except DBAPIError as exc:
                first, last = read - len(ids) + 1, read
                raise RuntimeError(
                    f"Gagal memasukkan batch baris {first}-{last} (id pertama: "
                    f"{rows[0]['legacy_id'][:80]!r}): {exc.orig}. Batch ini dibatalkan; "
                    "batch sebelumnya sudah tersimpan, jadi setelah masalahnya diperbaiki "
                    "jalankan ulang perintah yang sama untuk melanjutkan."
                ) from exc

        log.info(
            "kb.import_progress",
            read=read,
            elapsed_s=round(time.perf_counter() - started, 1),
        )
        if limit is not None and read >= limit:
            break

    inserted = _count(session_factory) - before
    return ImportStats(read, skipped_empty, missing_url, inserted)
