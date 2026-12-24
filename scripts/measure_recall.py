"""Ukur recall indeks HNSW terhadap pencarian eksak, pada data kb_chunks yang sebenarnya.

Jalankan SETELAH impor dan `alembic upgrade head` (dari folder backend/, venv aktif):

    python ../scripts/measure_recall.py --queries 100 --k 10 --ef 40 100 200

Cara kerja: tiap query adalah titik BARU di antara dua vektor acak dari tabel (rata-rata
keduanya). Memakai vektor tersimpan apa adanya akan terlalu optimistis, karena vektor itu
sudah menjadi simpul di graf dan pasti ketemu. Top-k hasil indeks HNSW (untuk tiap nilai
hnsw.ef_search) dibandingkan dengan top-k hasil pencarian eksak (tanpa indeks).
Recall 1.0 = indeks mengembalikan persis hasil eksak. Pilih ef_search terkecil yang
recall-nya cukup (mis. >= 0.95) dan latensinya masih nyaman.

Ini mengukur kualitas INDEKS, bukan kualitas jawaban chatbot; untuk itu pakai golden set.
"""

import argparse
import json
import statistics
import time

import numpy as np
from sqlalchemy import text

from app.db.session import get_engine

TOPK = "SELECT id FROM kb_chunks ORDER BY embedding <=> CAST(:q AS vector) LIMIT :k"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--queries", type=int, default=100)
    parser.add_argument("--k", type=int, default=10)
    parser.add_argument("--ef", type=int, nargs="+", default=[40, 100, 200])
    args = parser.parse_args()

    with get_engine().connect() as conn:
        total = conn.execute(text("SELECT count(*) FROM kb_chunks")).scalar() or 0
        if total == 0:
            raise SystemExit("Tabel kb_chunks kosong; impor data dulu.")
        has_index = conn.execute(
            text("SELECT 1 FROM pg_indexes WHERE indexname = 'ix_kb_chunks_embedding_hnsw'")
        ).scalar()
        if not has_index:
            raise SystemExit("Indeks HNSW belum ada; jalankan `alembic upgrade head`.")

        if total < 2:
            raise SystemExit("Butuh minimal 2 baris untuk membuat query.")
        stored = np.array(
            [
                json.loads(row[0])
                for row in conn.execute(
                    text("SELECT embedding::text FROM kb_chunks ORDER BY random() LIMIT :n"),
                    {"n": args.queries * 2},
                )
            ]
        )
        half = len(stored) // 2
        mixed = (stored[:half] + stored[half : 2 * half]) / 2.0
        queries = ["[" + ",".join(f"{x:.6f}" for x in vec) + "]" for vec in mixed]

        conn.execute(text("SET enable_indexscan = off"))
        conn.execute(text("SET enable_seqscan = on"))
        exact = [{r[0] for r in conn.execute(text(TOPK), {"q": q, "k": args.k})} for q in queries]
        conn.execute(text("RESET enable_indexscan"))
        conn.execute(text("SET enable_seqscan = off"))  # paksa indeks, walau tabel kecil

        # Pass pemanasan (tidak dihitung recall-nya): tanpa ini, ef pertama
        # menanggung seluruh biaya baca disk dingin dan terlihat jauh lebih lambat.
        conn.execute(text(f"SET hnsw.ef_search = {int(max(args.ef))}"))
        cold = []
        for q in queries:
            start = time.perf_counter()
            conn.execute(text(TOPK), {"q": q, "k": args.k}).fetchall()
            cold.append((time.perf_counter() - start) * 1000)

        print(f"{total} baris, {len(queries)} query, top-{args.k}")
        print(
            f"pass pemanasan (ef={max(args.ef)}): "
            f"p50 {statistics.median(cold):.1f} ms, "
            f"query pertama {cold[0]:.1f} ms, "
            f"query terakhir {cold[-1]:.1f} ms"
        )
        print(f"{'ef_search':>10} {'recall':>8} {'p50 ms':>8} {'p95 ms':>8}")
        for ef in args.ef:
            conn.execute(text(f"SET hnsw.ef_search = {int(ef)}"))
            hits, times = 0, []
            for q, truth in zip(queries, exact, strict=True):
                start = time.perf_counter()
                got = {r[0] for r in conn.execute(text(TOPK), {"q": q, "k": args.k})}
                times.append((time.perf_counter() - start) * 1000)
                hits += len(got & truth)
            times.sort()
            p95 = times[min(len(times) - 1, int(len(times) * 0.95))]
            recall = hits / (len(queries) * args.k)
            print(f"{ef:>10} {recall:>8.3f} {statistics.median(times):>8.1f} {p95:>8.1f}")


if __name__ == "__main__":
    main()
