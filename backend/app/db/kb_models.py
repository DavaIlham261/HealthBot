"""Basis pengetahuan (KB): chunk artikel beserta embedding-nya (pgvector).

Catatan desain:
- Kolom embedding berdimensi tetap (768, sesuai paraphrase-multilingual-mpnet-base-v2).
  Kalau nanti ganti model dengan dimensi lain, buat tabel/kolom baru, jangan
  mengubah kolom ini.
- `embedding_model` dicatat per baris agar versi embedding bisa dibedakan.
- Indeks vektor (HNSW) SENGAJA dibuat di migrasi terpisah (0003), bukan di 0002:
  membangun indeks setelah data dimasukkan jauh lebih cepat daripada memasukkan
  data ke tabel yang sudah berindeks. Urutan: upgrade 0002 -> impor -> upgrade head.
"""

from datetime import datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Computed,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

EMBEDDING_DIM = 768

# Dihasilkan otomatis oleh Postgres (migrasi 0005). Bobot: A = slug URL, B = judul bagian,
# C = isi. Harus identik dengan ekspresi di migrasi.
SEARCH_TSV_EXPR = (
    "setweight(to_tsvector('simple', replace(regexp_replace(source_url, "
    "'^https?://[^/]+/', ''), '-', ' ')), 'A') || "
    "setweight(to_tsvector('simple', coalesce(section_title, '')), 'B') || "
    "setweight(to_tsvector('simple', content), 'C')"
)


class KBChunk(Base):
    __tablename__ = "kb_chunks"
    __table_args__ = (
        Index("ix_kb_chunks_source_url", "source_url"),
        Index("ix_kb_chunks_search_tsv", "search_tsv", postgresql_using="gin"),
        # Dibuat di migrasi 0003 (SETELAH impor data). Kosinus: cocok dengan
        # retriever yang memakai cosine_distance.
        Index(
            "ix_kb_chunks_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_with={"m": 16, "ef_construction": 64},
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    # ID asli di Chroma; membuat impor bisa diulang tanpa duplikat (ON CONFLICT).
    # Text, bukan varchar(200): ID Chroma diturunkan dari judul artikel dan bisa sangat panjang.
    legacy_id: Mapped[str | None] = mapped_column(Text, unique=True, nullable=True)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    section_title: Mapped[str | None] = mapped_column(Text, nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    chunk_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    extra_metadata: Mapped[dict[str, Any]] = mapped_column(
        "metadata", JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIM), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    search_tsv: Mapped[Any] = mapped_column(
        TSVECTOR, Computed(SEARCH_TSV_EXPR, persisted=True), deferred=True
    )
