from app.rag.lexical import query_terms, rrf


def test_query_terms_membuang_stopword_dan_duplikat():
    assert query_terms("Apa penyebab demam berdarah?") == ["penyebab", "demam", "berdarah"]
    assert query_terms("demam DEMAM  demam") == ["demam"]


def test_query_terms_angka_dipertahankan_huruf_tunggal_dibuang():
    assert query_terms("demam 40 derajat x") == ["demam", "40", "derajat"]


def test_query_terms_aman_untuk_tsquery():
    # Karakter sintaks tsquery tidak boleh lolos.
    terms = query_terms("demam & (berdarah) | !x:* 'a' -- ;")
    assert terms == ["demam", "berdarah"]
    assert all(t.isalnum() for t in terms)


def test_query_terms_dibatasi_dan_kosong_bila_hanya_stopword():
    assert len(query_terms(" ".join(f"kata{i}" for i in range(20)))) == 8
    assert query_terms("apa itu yang?") == []


def test_rrf_item_di_dua_daftar_naik_dan_seri_dimenangkan_daftar_pertama():
    # 5 ada di kedua daftar; 1 dan 9 sama-sama peringkat 1 -> daftar pertama menang seri.
    assert rrf([[1, 2, 5], [9, 5]]) == [5, 1, 9, 2]


def test_rrf_daftar_kosong():
    assert rrf([[], []]) == []
    assert rrf([[3, 4], []]) == [3, 4]
