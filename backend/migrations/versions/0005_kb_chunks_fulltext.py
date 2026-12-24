"""kolom pencarian teks (tsvector) + indeks GIN untuk pencarian hibrida

Model embedding gagal membedakan "penyebab demam berdarah" dari "penyebab demam" (artikel
yang tepat jatuh ke peringkat ~50). Pencarian leksikal menutup celah itu tanpa embed ulang.

Kolom `search_tsv` dihasilkan otomatis oleh Postgres dari:
  A: slug URL ("5-ciri-ciri-demam-berdarah-beserta-penanganannya" -> kata-katanya)
  B: judul bagian
  C: isi chunk
Konfigurasi 'simple' (tanpa stemming/stopword; Postgres tidak punya konfigurasi Indonesia).

PERHATIAN: menambah kolom hasil-generate MENULIS ULANG seluruh tabel (~1 GB) dan menahan
kunci tabel selama berjalan; lalu membangun indeks GIN. Di HDD makan beberapa menit dan
butuh ruang disk kosong kira-kira seukuran tabel. Hentikan backend dulu.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-22
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SEARCH_TSV_EXPR = (
    "setweight(to_tsvector('simple', replace(regexp_replace(source_url, "
    "'^https?://[^/]+/', ''), '-', ' ')), 'A') || "
    "setweight(to_tsvector('simple', coalesce(section_title, '')), 'B') || "
    "setweight(to_tsvector('simple', content), 'C')"
)


def upgrade() -> None:
    op.execute("SET LOCAL maintenance_work_mem = '512MB'")
    op.execute(
        f"ALTER TABLE kb_chunks ADD COLUMN search_tsv tsvector "
        f"GENERATED ALWAYS AS ({SEARCH_TSV_EXPR}) STORED"
    )
    op.create_index("ix_kb_chunks_search_tsv", "kb_chunks", ["search_tsv"], postgresql_using="gin")


def downgrade() -> None:
    op.drop_index("ix_kb_chunks_search_tsv", table_name="kb_chunks")
    op.drop_column("kb_chunks", "search_tsv")
