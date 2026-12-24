"""Bagian murni (tanpa database) dari pencarian hibrida: istilah query dan fusi peringkat."""

import re
from collections.abc import Sequence

# Kata tanya/penghubung yang tidak membantu pencarian kata kunci. Sengaja pendek dan
# tidak memuat kata bermakna medis ("penyebab", "gejala", "obat" tetap dipakai).
STOPWORDS = frozenset(
    """
    apa apakah apaan yang dan di ke dari untuk dengan adalah itu ini bagaimana gimana cara
    kenapa mengapa saya aku kita kami anda bisa dapat atau pada dalam karena jika kalau
    sih dong deh ya nya akan sedang telah sudah juga lebih sangat agar supaya oleh bagi
    tentang mohon tolong jelaskan sebutkan berikan
    """.split()
)

_TOKEN = re.compile(r"[^\W_]+")


def query_terms(query: str, *, max_terms: int = 8) -> list[str]:
    """Kata kunci dari pertanyaan: huruf kecil, tanpa stopword/duplikat, hanya [huruf/angka].

    Hanya karakter huruf/angka yang lolos, jadi aman disusun menjadi tsquery.
    """
    terms: list[str] = []
    for token in _TOKEN.findall(query.lower()):
        if token in STOPWORDS or (len(token) < 2 and not token.isdigit()) or token in terms:
            continue
        terms.append(token)
    return terms[:max_terms]


def rrf(rankings: Sequence[Sequence[int]], *, k: int = 60) -> list[int]:
    """Reciprocal Rank Fusion: skor = jumlah 1/(k + peringkat) di tiap daftar.

    Item yang muncul di beberapa daftar naik; seri dimenangkan daftar yang lebih awal
    (urutan `rankings` = prioritas). Mengembalikan id terurut dari skor tertinggi.
    """
    scores: dict[int, float] = {}
    for ranking in rankings:
        for rank, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + rank)
    return sorted(scores, key=lambda item: -scores[item])
