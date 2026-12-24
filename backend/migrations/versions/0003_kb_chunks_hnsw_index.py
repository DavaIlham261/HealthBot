"""indeks HNSW untuk pencarian vektor kb_chunks

Jalankan SETELAH data diimpor (lihat scripts/import_chroma.py). Pada ~200 ribu vektor
berdimensi 768 pembangunan indeks memakan beberapa menit sampai belasan menit dan
sekitar 1 GB memori kerja; hentikan aplikasi lama yang berat dulu.

PRASYARAT: shared memory Postgres harus >= 1 GB. Di Docker itu `shm_size` (lihat
docker-compose.yml); bawaan Docker hanya 64 MB. Jika kurang, build gagal dengan
"could not resize shared memory segment ... No space left on device" (menyesatkan: bukan
disk penuh). Alternatif tanpa mengubah container:
    ALTER DATABASE healthbot SET max_parallel_maintenance_workers = 0;
(lebih lambat), lalu RESET setelah selesai.

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-20
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Graf HNSW yang muat di memori kerja dibangun jauh lebih cepat.
    op.execute("SET LOCAL maintenance_work_mem = '1GB'")
    op.create_index(
        "ix_kb_chunks_embedding_hnsw",
        "kb_chunks",
        ["embedding"],
        unique=False,
        postgresql_using="hnsw",
        postgresql_with={"m": 16, "ef_construction": 64},
        postgresql_ops={"embedding": "vector_cosine_ops"},
    )


def downgrade() -> None:
    op.drop_index("ix_kb_chunks_embedding_hnsw", table_name="kb_chunks")
