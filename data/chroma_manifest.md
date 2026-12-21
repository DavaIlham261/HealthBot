# Manifest snapshot Chroma (folder datanya di-ignore git)

Isi bagian bertanda `?` saat folder dibawa ke repo ini. Tanpa catatan ini, folder yang
di-ignore tidak punya konteks beberapa bulan lagi.

- Lokasi folder asli: `src/database/chroma_db` (aplikasi lama)
- Nama koleksi: `health_knowledge`
- Model embedding: `paraphrase-multilingual-mpnet-base-v2` (768 dimensi)
- Jumlah chunk: sekitar 202.057 (angka dari pemilik; hitung ulang dengan `collection.count()`) `?`
- Jumlah artikel: sekitar 24.000 `?`
- Ukuran chunk: sekitar 900 (satuan karakter/token belum dipastikan) `?`
- Tanggal snapshot: `?`
- Salinan cadangan (di luar repo dan di luar server ini): `?`

Metadata yang diketahui dipakai kode lama: `source_url`, `section_title`.
Cek kunci metadata lain dengan `collection.get(limit=5, include=["metadatas"])`.
