# Catatan retrieval (DIPARKIR sampai aplikasi selesai)

Status: ditunda dengan sengaja. Pemicu untuk melanjutkan: aplikasi (API + frontend + akses
publik) sudah berjalan di server. Sampai saat itu, jangan mengubah model embedding/chunking.

## Yang sudah terukur (data asli, 194.660 chunk)
- Indeks HNSW sehat: recall@10 0,94 pada `ef_search=200`; pencarian hangat ~7 ms.
- Embedder kita identik dengan data lama: kosinus(vektor tersimpan, embed ulang teks) = 1,0000
  (`scripts/check_embeddings.py`). Judul/metadata TIDAK ikut di-embed.
- Embedding query di CPU: ~115 ms. Total retrieval hangat ~130-165 ms (hibrida).
- Cold cache (HDD): query pertama bisa 18 detik. Mitigasi: autoprewarm (Compose), atau pindah
  data ke SSD.

## Masalah (diagnosis dengan `scripts/debug_retrieval.py`)
Pertanyaan "apa penyebab demam berdarah?":
- Pencarian eksak (bukan salah indeks) menaruh chunk "Penyebab Demam Berdarah" di peringkat 54;
  chunk dengan "dbd" di slug jatuh ke peringkat 287-516.
- Penyebab 1, model embedding (paraphrase-multilingual-mpnet, max_seq_length 128) lemah pada kata
  pembeda ("berdarah") dan singkatan ("DBD"). Bukan salah scraping.
- Penyebab 2, chunk artikel kehilangan konteks: judul bagian hanya "# 3. Demam" tanpa nama
  artikel. 29% chunk >128 token terpotong.
- Penyebab 3, kualitas scraping: BELUM ada bukti. `item_name = 'unknown'` pada ~35 ribu chunk
  (penyakit 71%, lainnya 86%, obat 38%); pada kategori artikel (kesehatan, hidup_sehat, keluarga)
  item_name terisi (diduga judul artikel; verifikasi dulu).

## Sudah dikerjakan
- Pencarian hibrida (vektor + full-text Postgres, RRF), migrasi 0005. Pada contoh tadi artikel
  yang tepat naik dari peringkat 54 ke 4; 4 dari 7 sumber relevan (sebelumnya 1 dari 7).

## Rencana, urutan dari yang termurah (tanpa embed ulang) ke termahal
1. Golden set 15-20 pertanyaan + slug artikel yang diharapkan -> `scripts/eval_retrieval.py`
   (hit@7, MRR; vektor vs hibrida). Tanpa ini semua penyetelan hanya tebakan.
2. Reranker (cross-encoder) pada 30-50 kandidat hibrida; teks yang dibaca reranker diawali
   judul (metadata item_name/item_id, section_title). Perhatikan RAM 8 GB dan CPU Athlon.
3. Setel RRF (bobot) dan stopword; pertimbangkan perluasan singkatan (DBD = demam berdarah).
4. Baru bila masih lemah: embed ulang di Colab/Kaggle dari teks yang sudah ada di `kb_chunks`
   (tidak perlu file artikel): (a) model retrieval lain, (b) judul ditempel ke teks chunk.
5. Pipeline scraping/chunking baru: proyek belajar tersendiri, setelah 1-4 menunjukkan
   chunking memang penyebab utama.

## Cek yang masih terbuka
- `SELECT metadata->>'item_name', source_url, left(content, 40) FROM kb_chunks
   WHERE metadata->>'category' = 'kesehatan' LIMIT 5;` (apakah item_name = judul artikel?)
- `shared_preload_libraries` harus memuat pg_prewarm setelah `docker compose up -d postgres`.
