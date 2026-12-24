"""Impor snapshot Chroma ke PostgreSQL (kb_chunks).

Jalankan dari folder backend/ dengan venv aktif (butuh `pip install -e ".[kb,embed]"`):

    python ../scripts/import_chroma.py --chroma-path /path/ke/chroma_db

Urutan yang benar untuk 200 ribu chunk:
    alembic upgrade 0002      # tabel ada, indeks vektor BELUM ada (impor jadi cepat)
    python ../scripts/import_chroma.py ...
    alembic upgrade head      # baru bangun indeks HNSW (lama, butuh ~1 GB RAM sementara)

Aman diulang: baris yang sudah ada dilewati.

Kenapa butuh extra `embed` (sentence-transformers) padahal tidak ada teks yang di-embed:
Chroma 1.x menyimpan embedding function di konfigurasi koleksi dan membangunnya ulang saat
koleksi dibuka. Koleksi lama memakai SentenceTransformer, jadi library dan modelnya harus
bisa dimuat (model dibaca dari cache Hugging Face lokal bila sudah pernah diunduh).
"""

import argparse
import sys

import chromadb

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import get_sessionmaker
from app.kb.importer import ImportStats, detect_distance_space, import_from_chroma


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--chroma-path", required=True, help="folder PersistentClient Chroma")
    parser.add_argument("--collection", default="health_knowledge")
    parser.add_argument("--embedding-model", default="paraphrase-multilingual-mpnet-base-v2")
    parser.add_argument("--batch-size", type=int, default=1000)
    parser.add_argument("--limit", type=int, default=None, help="hanya N baris pertama (uji coba)")
    args = parser.parse_args()

    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)

    client = chromadb.PersistentClient(path=args.chroma_path)
    # Tanpa embedding_function: kita hanya membaca vektor yang sudah tersimpan.
    try:
        collection = client.get_collection(name=args.collection, embedding_function=None)
    except Exception as exc:  # noqa: BLE001 - satu titik CLI; tampilkan petunjuk lalu berhenti
        raise SystemExit(
            f"Gagal membuka koleksi '{args.collection}': {exc}\n"
            "Bila pesannya menyebut sentence_transformers/embedding function, pasang dulu:\n"
            '    pip install -e ".[kb,embed]"\n'
            "(Chroma membangun ulang embedding function yang tersimpan di koleksi.)"
        ) from exc
    total = collection.count()
    space = detect_distance_space(collection)
    space_label = space or "tidak terdeteksi"
    print(f"Koleksi '{args.collection}': {total} chunk. Metrik jarak Chroma: {space_label}")
    if space in (None, "l2"):
        print(
            "CATATAN: Chroma memakai L2 secara bawaan, sedangkan pencarian di pgvector memakai\n"
            "kosinus. Peringkat bisa sedikit berbeda; bandingkan lewat golden set."
        )

    stats: ImportStats = import_from_chroma(
        collection,
        get_sessionmaker(),
        embedding_model=args.embedding_model,
        batch_size=args.batch_size,
        limit=args.limit,
    )
    print(
        f"Selesai. dibaca={stats.read} dimasukkan={stats.inserted} "
        f"sudah_ada={stats.already_present} kosong_dilewati={stats.skipped_empty} "
        f"tanpa_source_url={stats.missing_source_url}"
    )
    if stats.missing_source_url:
        print("PERINGATAN: ada chunk tanpa source_url; periksa metadata di Chroma.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
