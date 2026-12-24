"""Uji importer dengan koleksi Chroma ASLI (di folder sementara) + Postgres sungguhan."""

import pytest
from sqlalchemy import func, select

from app.db.kb_models import EMBEDDING_DIM, KBChunk
from app.kb.importer import detect_distance_space, import_from_chroma

chromadb = pytest.importorskip("chromadb")


def vec(i: int) -> list[float]:
    v = [0.0] * EMBEDDING_DIM
    v[i % EMBEDDING_DIM] = 1.0
    v[(i + 1) % EMBEDDING_DIM] = 0.5
    return v


@pytest.fixture
def collection(tmp_path):
    client = chromadb.PersistentClient(path=str(tmp_path / "chroma"))
    col = client.create_collection("health_knowledge", embedding_function=None)
    ids = [f"id-{i}" for i in range(25)]
    col.add(
        ids=ids,
        documents=[f"isi chunk {i} " * 10 for i in range(25)],
        metadatas=[
            {
                "source_url": f"https://alodokter.test/{i // 5}",
                "section_title": f"Bagian {i}",
                "kategori": "uji",
                "chunk_index": i,
            }
            for i in range(25)
        ],
        embeddings=[vec(i) for i in range(25)],
    )
    return col


def count(session_factory) -> int:
    with session_factory() as s:
        return s.scalar(select(func.count()).select_from(KBChunk))


def test_impor_lengkap_menyalin_vektor_dan_metadata(collection, session_factory):
    stats = import_from_chroma(
        collection, session_factory, embedding_model="uji-model", batch_size=10
    )
    assert (stats.read, stats.inserted, stats.already_present) == (25, 25, 0)
    assert stats.skipped_empty == 0 and stats.missing_source_url == 0

    with session_factory() as s:
        row = s.scalars(select(KBChunk).where(KBChunk.legacy_id == "id-7")).one()
    assert row.source_url == "https://alodokter.test/1"
    assert row.section_title == "Bagian 7"
    assert row.chunk_index == 7
    assert row.extra_metadata == {"kategori": "uji"}  # kunci berkolom tidak diduplikasi
    assert row.embedding_model == "uji-model"
    assert len(row.content_hash) == 64
    assert row.embedding[7] == pytest.approx(1.0) and row.embedding[8] == pytest.approx(0.5)


def test_impor_ulang_tidak_menggandakan(collection, session_factory):
    import_from_chroma(collection, session_factory, embedding_model="m", batch_size=10)
    stats = import_from_chroma(collection, session_factory, embedding_model="m", batch_size=10)
    assert (stats.read, stats.inserted, stats.already_present) == (25, 0, 25)
    assert count(session_factory) == 25


def test_melanjutkan_impor_yang_terputus(collection, session_factory):
    first = import_from_chroma(collection, session_factory, embedding_model="m", limit=12)
    assert (first.read, first.inserted) == (12, 12)
    rest = import_from_chroma(collection, session_factory, embedding_model="m", batch_size=10)
    assert (rest.read, rest.inserted, rest.already_present) == (25, 13, 12)
    assert count(session_factory) == 25


def test_limit_di_tengah_batch(collection, session_factory):
    stats = import_from_chroma(
        collection, session_factory, embedding_model="m", batch_size=10, limit=15
    )
    assert (stats.read, stats.inserted) == (15, 15)


def test_dokumen_kosong_dilewati_dan_url_hilang_dihitung(tmp_path, session_factory):
    col = chromadb.PersistentClient(path=str(tmp_path / "c2")).create_collection(
        "koleksi-kosong", embedding_function=None
    )
    col.add(
        ids=["a", "b", "c"],
        documents=["isi normal", "   ", "tanpa url"],
        metadatas=[{"source_url": "https://u/1"}, {"source_url": "https://u/2"}, {"x": 1}],
        embeddings=[vec(1), vec(2), vec(3)],
    )
    stats = import_from_chroma(col, session_factory, embedding_model="m")
    assert (stats.read, stats.skipped_empty, stats.inserted, stats.missing_source_url) == (
        3,
        1,
        2,
        1,
    )


def test_dimensi_salah_ditolak_dengan_pesan_jelas(tmp_path, session_factory):
    col = chromadb.PersistentClient(path=str(tmp_path / "c3")).create_collection(
        "koleksi-dim-salah", embedding_function=None
    )
    col.add(ids=["a"], documents=["isi"], metadatas=[{"source_url": "u"}], embeddings=[[0.1] * 384])
    with pytest.raises(ValueError, match="384"):
        import_from_chroma(col, session_factory, embedding_model="m")
    assert count(session_factory) == 0


def test_deteksi_metrik_jarak(tmp_path):
    client = chromadb.PersistentClient(path=str(tmp_path / "c4"))
    cosine = client.create_collection(
        "cos", embedding_function=None, metadata={"hnsw:space": "cosine"}
    )
    default = client.create_collection("def", embedding_function=None)
    assert detect_distance_space(cosine) == "cosine"
    assert detect_distance_space(default) in (None, "l2")


def test_legacy_id_sangat_panjang_tidak_membuat_impor_gagal(tmp_path, session_factory):
    """Regresi: legacy_id dulu varchar(200); ID dari judul artikel panjang bisa melebihinya."""
    long_id = "obat_" + "judul_artikel_yang_sangat_panjang_" * 12 + "bagian_1"
    assert len(long_id) > 300
    col = chromadb.PersistentClient(path=str(tmp_path / "c5")).create_collection(
        "koleksi-id-panjang", embedding_function=None
    )
    col.add(
        ids=["pendek", long_id],
        documents=["isi satu", "isi dua"],
        metadatas=[{"source_url": "https://u/1"}, {"source_url": "https://u/2"}],
        embeddings=[vec(1), vec(2)],
    )
    stats = import_from_chroma(col, session_factory, embedding_model="m")
    assert (stats.read, stats.inserted) == (2, 2)
    with session_factory() as s:
        stored = s.scalars(
            select(KBChunk.legacy_id).where(KBChunk.source_url == "https://u/2")
        ).one()
    assert stored == long_id  # tersimpan utuh, tidak dipotong


def test_karakter_nul_dibuang_agar_tidak_ditolak_postgres(tmp_path, session_factory):
    col = chromadb.PersistentClient(path=str(tmp_path / "c6")).create_collection(
        "koleksi-nul", embedding_function=None
    )
    col.add(
        ids=["a"],
        documents=["isi\x00dengan nul"],
        metadatas=[
            {"source_url": "https://u/1", "section_title": "Ju\x00dul", "catatan": "x\x00y"}
        ],
        embeddings=[vec(1)],
    )
    stats = import_from_chroma(col, session_factory, embedding_model="m")
    assert stats.inserted == 1
    with session_factory() as s:
        row = s.scalars(select(KBChunk)).one()
    assert row.content == "isidengan nul"
    assert row.section_title == "Judul"
    assert row.extra_metadata == {"catatan": "xy"}
