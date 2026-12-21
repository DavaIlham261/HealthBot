"""kb_chunks: potongan artikel + embedding (pgvector)

Indeks vektor (HNSW) dan indeks full-text SENGAJA belum dibuat di sini.
Bangun keduanya SETELAH data Chroma selesai diimpor (migrasi 0003 nanti):
membangun indeks pada tabel yang sudah terisi jauh lebih cepat daripada
memasukkan 200 ribu baris ke tabel yang sudah berindeks.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import pgvector.sqlalchemy
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Ekstensi tidak dibuat oleh autogenerate; harus eksplisit.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "kb_chunks",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False),
        sa.Column("legacy_id", sa.String(length=200), nullable=True),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("section_title", sa.Text(), nullable=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=True),
        sa.Column("chunk_index", sa.Integer(), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("embedding", pgvector.sqlalchemy.vector.VECTOR(dim=768), nullable=False),
        sa.Column("embedding_model", sa.String(length=100), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_kb_chunks")),
        sa.UniqueConstraint("legacy_id", name=op.f("uq_kb_chunks_legacy_id")),
    )
    op.create_index("ix_kb_chunks_source_url", "kb_chunks", ["source_url"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_kb_chunks_source_url", table_name="kb_chunks")
    op.drop_table("kb_chunks")
    # Ekstensi sengaja tidak di-drop: bisa dipakai objek lain.
