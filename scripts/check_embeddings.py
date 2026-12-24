"""Apakah embedder kita menghasilkan vektor yang sama dengan yang tersimpan di kb_chunks?

Mengambil sampel chunk, meng-embed ulang teksnya, lalu membandingkan (kosinus) dengan vektor
di database. Hasilnya menjawab dua hal sekaligus:
  - ~1.000  : vektor lama = embed(teks chunk) dengan model yang sama. Judul/metadata TIDAK
              ikut di-embed, dan embedder kita cocok dengan data lama (aman).
  - < 0.99  : ada yang berbeda (awalan/judul ikut di-embed, model/versi lain, atau
              normalisasi). Retrieval bisa kurang akurat; jangan lanjut sebelum dipahami.

Jalankan dari folder backend/ (venv aktif, extra `embed` terpasang):
    python ../scripts/check_embeddings.py --n 30
"""

import argparse
import asyncio
import json
import math

from sqlalchemy import text

from app.db.session import get_engine
from app.rag.embedder import SentenceTransformerEmbedder


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--n", type=int, default=30)
    parser.add_argument("--model", default="paraphrase-multilingual-mpnet-base-v2")
    args = parser.parse_args()

    with get_engine().connect() as conn:
        rows = conn.execute(
            text(
                "SELECT id, source_url, content, embedding::text AS emb "
                "FROM kb_chunks ORDER BY random() LIMIT :n"
            ),
            {"n": args.n},
        ).all()
    if not rows:
        print("kb_chunks kosong.")
        return

    embedder = SentenceTransformerEmbedder(args.model)
    fresh = asyncio.run(embedder.embed_passages([r.content for r in rows]))
    sims = [cosine(json.loads(r.emb), v) for r, v in zip(rows, fresh, strict=True)]

    print(f"{len(rows)} chunk acak: kosinus(vektor tersimpan, embed ulang teks chunk)")
    print(f"  min {min(sims):.4f}   rata-rata {sum(sims) / len(sims):.4f}   maks {max(sims):.4f}")
    worst = sorted(zip(sims, rows, strict=True), key=lambda t: t[0])[:3]
    print("Terendah:")
    for sim, row in worst:
        slug = row.source_url.removeprefix("https://www.alodokter.com/")
        print(f"  {sim:.4f}  {slug[:60]}  {row.content[:50]!r}")
    if min(sims) >= 0.99:
        print("\nKESIMPULAN: cocok. Vektor lama = embed(teks chunk); metadata/judul tidak ikut.")
    else:
        print("\nKESIMPULAN: TIDAK cocok penuh. Kirim keluaran ini; jangan simpulkan dulu.")


if __name__ == "__main__":
    main()
