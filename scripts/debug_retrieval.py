"""Diagnosis retrieval: kenapa artikel yang jelas relevan tidak muncul?

Jalankan di server (dari folder backend/, venv aktif, extra `embed` terpasang):

    python ../scripts/debug_retrieval.py "apa penyebab demam berdarah?" \\
        --url-contains dbd demam-berdarah

Keluaran:
  1. Top-N chunk menurut pencarian EKSAK (tanpa indeks): skor kosinus, URL, awal teks.
     Bandingkan dengan sumber yang dipakai chatbot; kalau beda, indeks HNSW yang meleset.
  2. Untuk chunk yang URL-nya memuat salah satu kata di --url-contains: peringkat eksak
     terbaiknya di SELURUH tabel, skornya, dan panjang chunk. Peringkat jauh di bawah N
     = masalah embedding/chunking (bukan indeks), dan kandidat untuk pencarian hibrida.
"""

import argparse
import asyncio
import time

from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError

from app.db.session import get_engine, get_sessionmaker
from app.rag.embedder import SentenceTransformerEmbedder
from app.rag.retriever import PgVectorRetriever


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--top", type=int, default=15)
    parser.add_argument("--url-contains", nargs="*", default=[])
    parser.add_argument("--model", default="paraphrase-multilingual-mpnet-base-v2")
    args = parser.parse_args()

    embedder = SentenceTransformerEmbedder(args.model)
    vec = asyncio.run(embedder.embed_query(args.question))
    q = "[" + ",".join(f"{x:.6f}" for x in vec) + "]"

    with get_engine().connect() as conn:
        # Paksa pencarian eksak: tanpa indeks HNSW.
        conn.execute(text("SET enable_indexscan = off"))
        conn.execute(text("SET enable_bitmapscan = off"))

        print(f'Pertanyaan: "{args.question}"\n')
        print(f"Top {args.top} (pencarian eksak):")
        rows = conn.execute(
            text(
                "SELECT source_url, section_title, length(content) AS n, "
                "1 - (embedding <=> CAST(:q AS vector)) AS score, left(content, 90) AS head "
                "FROM kb_chunks ORDER BY embedding <=> CAST(:q AS vector) LIMIT :k"
            ),
            {"q": q, "k": args.top},
        ).all()
        for i, r in enumerate(rows, start=1):
            slug = r.source_url.removeprefix("https://www.alodokter.com/")
            print(f"{i:>3}. {r.score:.3f}  {slug[:58]:<58} [{r.n} char]")
            print(f"       {r.head.replace(chr(10), ' ')!r}")

        for word in args.url_contains:
            print(f"\nChunk dengan URL memuat '{word}':")
            best = conn.execute(
                text(
                    "SELECT source_url, section_title, length(content) AS n, "
                    "1 - (embedding <=> CAST(:q AS vector)) AS score, left(content, 90) AS head, "
                    "embedding <=> CAST(:q AS vector) AS dist "
                    "FROM kb_chunks WHERE source_url ILIKE :pat "
                    "ORDER BY embedding <=> CAST(:q AS vector) LIMIT 3"
                ),
                {"q": q, "pat": f"%{word}%"},
            ).all()
            if not best:
                print("  (tidak ada)")
            for r in best:
                rank = conn.execute(
                    text(
                        "SELECT count(*) + 1 FROM kb_chunks "
                        "WHERE embedding <=> CAST(:q AS vector) < :d"
                    ),
                    {"q": q, "d": r.dist},
                ).scalar()
                slug = r.source_url.removeprefix("https://www.alodokter.com/")
                print(f"  peringkat eksak #{rank:<6} skor {r.score:.3f}  {slug[:55]}  [{r.n} char]")
                print(f"       {r.head.replace(chr(10), ' ')!r}")

    print("\nRetriever yang dipakai chatbot (top 7 setelah dedup):")
    for lexical in (False, True):
        retriever = PgVectorRetriever(get_sessionmaker(), embedder, lexical=lexical)
        label = "hibrida     " if lexical else "vektor saja "
        try:
            asyncio.run(retriever.search(args.question, 7))  # pemanasan (cache)
            start = time.perf_counter()
            chunks = asyncio.run(retriever.search(args.question, 7))
        except ProgrammingError:
            print(f"  {label}: gagal; jalankan `alembic upgrade head` (migrasi 0005) dulu")
            continue
        ms = (time.perf_counter() - start) * 1000
        print(f"  {label}({ms:.0f} ms, termasuk embed):")
        for c in chunks:
            slug = c.source_url.removeprefix("https://www.alodokter.com/")
            print(f"     {c.score:.3f}  {slug[:60]}")


if __name__ == "__main__":
    main()
