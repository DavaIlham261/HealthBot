from app.rag.dedupe import dedupe_chunks, unique_sources
from app.rag.types import RetrievedChunk


def chunk(i: int, content: str, url: str = "") -> RetrievedChunk:
    return RetrievedChunk(id=i, content=content, source_url=url, section_title=None, score=0.9)


def test_chunk_kembar_dibuang_urutan_dipertahankan():
    a = chunk(1, "Demam adalah peningkatan suhu tubuh di atas normal. " * 5)
    b = chunk(2, "Demam adalah peningkatan suhu tubuh di atas normal. " * 5 + " tambahan")
    c = chunk(3, "Diare adalah buang air besar encer lebih dari tiga kali sehari. " * 5)
    assert [x.id for x in dedupe_chunks([a, b, c])] == [1, 3]


def test_yang_peringkatnya_lebih_tinggi_dipertahankan():
    a = chunk(7, "teks yang sama persis di awal " * 10)
    b = chunk(8, "teks yang sama persis di awal " * 10)
    assert [x.id for x in dedupe_chunks([b, a])] == [8]


def test_hanya_awal_teks_yang_dibandingkan():
    awal = "kalimat pembuka identik untuk dua artikel berbeda. " * 4
    a = chunk(1, awal[:150] + "AAAA isi berbeda satu")
    b = chunk(2, awal[:150] + "ZZZZ isi berbeda dua")
    assert len(dedupe_chunks([a, b])) == 1  # sama di 150 karakter pertama


def test_daftar_kosong():
    assert dedupe_chunks([]) == []


def test_unique_sources_urut_unik_tanpa_kosong():
    chunks = [
        chunk(1, "a", "https://x/1"),
        chunk(2, "b", ""),
        chunk(3, "c", "https://x/2"),
        chunk(4, "d", " https://x/1 "),
    ]
    assert unique_sources(chunks) == ["https://x/1", "https://x/2"]
