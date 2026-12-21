# HealthBot

Chatbot RAG kesehatan (artikel Alodokter). Refactor dari versi Streamlit monolit
menjadi backend FastAPI + PostgreSQL/pgvector. Frontend React menyusul.

## Status

| Bagian | Status |
|---|---|
| Kerangka repo, konfigurasi, logging terstruktur | selesai |
| Model DB + migrasi Alembic (Postgres 16 + pgvector) | selesai, sudah diuji |
| Layer `llm/` (Gemini + OpenRouter, fallback, streaming) | selesai, 43 test lolos |
| `rag/` (retriever, query rewriter, pipeline) | berikutnya |
| API chat + sesi berpemilik + rate limit | berikutnya |
| Impor 202 ribu chunk Chroma -> pgvector | berikutnya |
| Frontend React | setelah API |

## Menjalankan (dev)

```bash
cp .env.example .env          # isi password Postgres dan API key
mkdir -p /mnt/docker-data/healthbot/postgres   # sesuai POSTGRES_DATA_DIR, disk ext4
docker compose up -d postgres

cd backend
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
alembic upgrade head
uvicorn app.main:app --reload
```

Cek: `curl localhost:8000/health` (proses hidup) dan `/health/ready` (database terjangkau).

## Test dan lint

```bash
cd backend
pytest -q
ruff check . && ruff format --check .
```

Test layer LLM memakai server HTTP palsu lokal dan SDK `openai` asli, jadi tidak
butuh jaringan atau API key. Test API tidak butuh Postgres.

## Keputusan desain

- **Satu SDK untuk semua provider.** Gemini dan OpenRouter sama-sama dipanggil lewat SDK `openai`
  (endpoint OpenAI-compatible), tanpa LangChain.
- **Error bertipe + fallback.** `RateLimitError`, `ProviderTimeoutError`, `AuthError`, dst.
  Router mencoba model sesuai urutan, memberi cooldown pada model yang gagal (mengikuti
  `Retry-After`), dan tidak melakukan fallback untuk `InvalidRequestError`.
- **Streaming aman.** Fallback hanya terjadi sebelum potongan teks pertama dikirim.
- **IPv4 tanpa patch global.** `FORCE_IPV4=true` hanya mengikat client LLM (bukan seluruh proses).
- **Sesi selalu punya pemilik.** Constraint DB: tepat satu dari `visitor_id` atau `owner_email`.
- **Log tanpa isi chat.** Hanya metadata (model, durasi, jumlah token). `request_id` ikut di
  setiap baris log selama satu request.
- **Rahasia di environment.** API key tidak disimpan di database dan tidak diubah dari UI.

## Data Chroma lama

Folder Chroma di-ignore git. Lihat `data/chroma_manifest.md` untuk mencatat isinya.
Indeks vektor (HNSW) sengaja belum dibuat di migrasi: bangun setelah impor selesai.
