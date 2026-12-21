"""kb_chunks.legacy_id: varchar(200) -> text

ID Chroma lama diturunkan dari judul artikel dan sebagian lebih panjang dari 200 karakter,
sehingga impor gagal dengan "value too long for type character varying(200)".

varchar -> text di PostgreSQL hanya mengubah metadata (tanpa menulis ulang tabel) dan
indeks unik tetap dipakai, jadi aman dijalankan walau tabel sudah terisi. Migrasi ini juga
aman dijalankan ulang (mengubah text menjadi text tidak melakukan apa-apa), sehingga
boleh dikombinasikan dengan perbaikan manual yang sama:

    ALTER TABLE kb_chunks ALTER COLUMN legacy_id TYPE text;

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-20
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column(
        "kb_chunks",
        "legacy_id",
        existing_type=sa.String(length=200),
        type_=sa.Text(),
        existing_nullable=True,
    )


def downgrade() -> None:
    # Gagal bila sudah ada legacy_id > 200 karakter; itu disengaja (jangan memotong ID diam-diam).
    op.alter_column(
        "kb_chunks",
        "legacy_id",
        existing_type=sa.Text(),
        type_=sa.String(length=200),
        existing_nullable=True,
    )
