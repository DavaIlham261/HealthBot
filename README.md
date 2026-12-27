# HealthBot

Chatbot RAG kesehatan (artikel Alodokter). Refactor dari versi Streamlit monolit
menjadi backend FastAPI + PostgreSQL/pgvector dengan frontend React (Vite + TypeScript).

## Status

| Bagian | Status |
|---|---|
| Kerangka repo, konfigurasi, logging terstruktur | selesai |
| Model DB + migrasi Alembic (Postgres 16 + pgvector) | selesai, sudah diuji |
| Layer `llm/` (Gemini, OpenRouter, Groq; fallback, streaming) | selesai, teruji |
| `rag/` (embedder, retriever pgvector, rewriter, pipeline, dedup) | selesai, teruji (embedder asli belum) |
| Impor Chroma -> pgvector + indeks HNSW (migrasi 0003) | selesai, teruji dengan 5 ribu vektor sintetis |
| API chat pengunjung anonim (cookie, sesi, kuota harian, rate limit, SSE) | selesai, teruji (LLM dan embedder asli belum di sandbox) |
| Pencarian hibrida: vektor + kata kunci (migrasi 0005, RRF) | selesai, teruji sintetis; belum diukur pada data asli |
| Dockerfile backend + Compose (postgres, backend, cloudflared opsional) | ditulis; Compose divalidasi `docker compose config`; BUILD belum teruji (tak ada daemon Docker di sandbox) |
| Frontend React + Vite + TypeScript (chat streaming, sesi, kuota) + nginx di Compose | selesai; typecheck, build, dan uji browser (Playwright, backend asli + pipeline palsu) lulus; BUILD Docker belum teruji |
| Mode pemilik: login Cloudflare Access (JWT diverifikasi backend), chat tanpa kuota, batas demo, urutan model, versi prompt, ringkasan trace | selesai; 153 tes backend + uji browser lulus; konfigurasi Access di dashboard belum dicoba di server |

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

## API (pengunjung anonim)

Semua di bawah `/api`. Identitas pengunjung = cookie `hb_visitor` (UUID acak, HttpOnly,
SameSite=Lax), dibuat otomatis saat pesan pertama. Di produksi set `COOKIE_SECURE=true`.

| Endpoint | Fungsi |
|---|---|
| `POST /api/chat` | `{"session_id": null atau uuid, "message": "..."}` -> jawaban lengkap (JSON) |
| `POST /api/chat/stream` | sama, tetapi SSE: event `session`, `delta` (berulang), `done` atau `error` |
| `GET /api/sessions`, `GET /api/sessions/{id}/messages` | riwayat milik pengunjung ini |
| `DELETE /api/sessions/{id}`, `DELETE /api/me` | hapus satu percakapan / semua data pengunjung |
| `GET /api/limits` | sisa jatah pesan hari ini |

Error berbentuk `{"error": {"code": "...", "message": "..."}}` (kode: `rate_limited`,
`quota_exceeded`, `demo_capacity`, `session_not_found`, `llm_unavailable`, ...); 429 membawa
`Retry-After`. Penolakan (kuota, rate limit, sesi bukan milikmu) selalu HTTP 4xx SEBELUM stream
dibuka. Kegagalan LLM di tengah stream datang sebagai event `error`.

Perilaku penting:
- Kuota harian per pengunjung dan global (melindungi kuota gratis LLM) dihitung atomik di
  Postgres; reset tengah malam `QUOTA_TIMEZONE`. Jatah dikembalikan bila penyedia LLM gagal.
- Rate limit per menit per pengunjung dan pembuatan pengunjung baru per IP ada di memori
  proses: jalankan uvicorn dengan SATU worker.
- Bila model embedding gagal dimuat saat start, API tetap hidup (`/health`), endpoint chat
  membalas 503 `service_unavailable`.
- Streaming: log `http.request` hanya mengukur sampai header terkirim; durasi tiap tahap
  RAG ada di log `rag.answered` dan tabel `llm_traces`.
- Tanpa CORS: frontend harus satu origin (atau lewat proxy dev Vite).
- Di balik Cloudflare Tunnel set `TRUST_PROXY_HEADERS=true` agar IP klien dibaca dari
  `CF-Connecting-IP`. Jangan aktifkan bila port API terbuka langsung.

## Pencarian hibrida

Pencarian vektor saja gagal pada kata yang diabaikan embedding: untuk "apa penyebab demam
berdarah?" artikel yang tepat ada di peringkat eksak ~50 (diukur dengan
`scripts/debug_retrieval.py` pada data asli), dan singkatan "DBD" di peringkat 300-500.
Retriever sekarang menggabungkan dua daftar dengan Reciprocal Rank Fusion:
vektor (pgvector) dan kata kunci (full-text Postgres atas slug URL bobot A, judul bagian B,
isi C; konfigurasi `simple`). Kata kunci dicari semua-cocok (AND) dulu, lalu sebagian (OR).
Tidak perlu embed ulang.

```bash
cd backend
alembic upgrade head      # 0005: menulis ULANG tabel (~1 GB) + indeks GIN; beberapa menit di HDD,
                          # butuh ruang disk kosong seukuran tabel; hentikan backend dulu
python ../scripts/debug_retrieval.py "apa penyebab demam berdarah?" --url-contains demam-berdarah
```

Skrip terakhir membandingkan top-7 "vektor saja" vs "hibrida" beserta waktunya. Matikan
dengan `HYBRID_SEARCH=false` bila perlu. Log `retrieval.done` mencatat `embed_ms` dan `search_ms`.
Bobot gabungan (RRF sama rata) dan daftar stopword (`app/rag/lexical.py`) belum disetel;
setel dengan golden set, bukan dengan satu contoh.

## Penghitungan token (streaming)

Provider diminta mengirim pemakaian token di akhir stream (`stream_options.include_usage`),
dibaca dari `usage` standar atau `x_groq.usage` (Groq), lalu masuk ke log `llm.completed`,
`rag.answered`, dan tabel `llm_traces`. Bila suatu provider menolak opsi itu (HTTP 400), request
diulang sekali tanpa opsi dan diingat selama proses hidup (log `llm.stream_usage_disabled`);
tokennya kosong tetapi jawaban tetap sampai. Jadi menambah/mengganti model tidak perlu
konfigurasi tambahan. `stream_usage=False` pada `ModelSpec` bisa mematikannya secara permanen.

## Menjalankan semuanya dengan Docker

```bash
cp .env.example .env            # isi password, API key; JANGAN commit
docker compose up -d postgres   # data tetap di POSTGRES_DATA_DIR (ext4)
docker compose build backend frontend  # backend pertama kali lama: PyTorch CPU + sentence-transformers

# Migrasi dari dalam container (DATABASE_URL otomatis menunjuk ke service `postgres`):
docker compose run --rm backend alembic upgrade head

docker compose up -d backend frontend
docker compose logs -f backend  # tunggu `chat.ready` (start pertama mengunduh model ~1 GB
                                # ke volume hf_cache; start berikutnya cepat)
curl localhost:8000/health/ready
# Halaman web: http://localhost:8080 (nginx; meneruskan /api ke backend)
```

Hentikan dulu `uvicorn` yang kamu jalankan manual dari venv (port 8000 yang sama).
`DATABASE_URL` di `.env` (localhost) tetap dipakai untuk alembic/skrip yang dijalankan dari
host; container backend menimpanya dengan alamat `postgres:5432`. Port backend hanya dibuka di
loopback (127.0.0.1), jadi tidak terjangkau dari LAN. Batas memori backend 3 GB.

Jika log backend memuat `Temporary failure in name resolution` (model gagal diunduh,
`chat.init_failed`): periksa `docker compose exec backend cat /etc/resolv.conf`. Tulisan
`NO EXTERNAL NAMESERVERS DEFINED` berarti Docker tidak punya DNS upstream (resolv.conf host
hanya loopback, mis. Pi-hole di host); service backend sudah memakai `dns: 1.1.1.1, 8.8.8.8`.
Bila akses keluar dari container tetap gagal, periksa firewalld (bridge Compose perlu zona yang
boleh meneruskan lalu lintas). Setelah `chat.ready` muncul, set `HF_HUB_OFFLINE=1` di `.env`.

### Akses publik lewat Cloudflare Tunnel

Yang diarahkan ke tunnel adalah **frontend** (nginx, port 8080), bukan backend langsung:
nginx melayani halaman web dan meneruskan `/api` ke backend, jadi browser hanya bicara ke satu
alamat (satu origin, cookie bekerja tanpa CORS).

- **Cloudflared di host** (cara yang dipakai di endk-server): di dashboard Cloudflare Zero Trust
  -> Networks -> Tunnels -> tunnel-mu -> Public Hostname, arahkan `healthbot.domainmu.com` ke
  `HTTP` `localhost:8080`. Bila tunnel pernah diatur lewat dashboard, bagian `ingress:` di
  `config.yml` lokal DIABAIKAN; ubah aturannya di dashboard.
- **Cloudflared di Compose** (opsional): `cp .env.tunnel.example .env.tunnel`, isi `TUNNEL_TOKEN`
  (berkas terpisah agar token tidak terbaca container backend), tambahkan Public hostname dengan
  service `HTTP` ke `frontend:80`, lalu `docker compose --profile tunnel up -d`.

Sebelum membagikan URL, di `.env`: `APP_ENV=prod` (mematikan /docs), `LOG_JSON=true`,
`COOKIE_SECURE=true`, `TRUST_PROXY_HEADERS=true` (aman karena backend dan frontend hanya
terjangkau lewat loopback/cloudflared), dan `GLOBAL_DAILY_LIMIT` yang konservatif: endpoint chat
terbuka untuk siapa pun. Lalu `docker compose up -d backend`.

## Frontend

React 18 + Vite + TypeScript, ditulis sederhana dan penuh komentar. Isi `frontend/src/`:

| Berkas | Fungsi |
|---|---|
| `api.ts` | semua panggilan ke backend, termasuk pembaca SSE untuk jawaban streaming |
| `useChat.ts` | seluruh state dan aksi (kirim, pilih/hapus sesi, kuota) di satu tempat |
| `components/` | `Sidebar`, `ChatView`, `Message`, `Composer` |
| `styles.css` | token warna/ukuran di atas, mode gelap otomatis, tata letak responsif |

Dev (backend harus jalan di :8000; Vite meneruskan `/api` ke sana):

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173
npm run typecheck  # periksa tipe TypeScript
npm run build      # hasil di frontend/dist
```

Huruf (Instrument Sans, Source Serif 4) dikemas lewat npm; halaman tidak memuat apa pun dari
luar, sehingga CSP di `frontend/nginx.conf` bisa ketat.

## Mode pemilik

Halaman `/owner` (tab: Chat, Ringkasan, Batas demo, Model, Prompt) dan API `/api/owner/*`.
Pemilik chat tanpa kuota (riwayat tersimpan atas emailmu), dan bisa mengubah dari UI, tanpa restart:
batas demo, urutan/aktif-nonaktif model, serta versi system prompt (bisa rollback; tanpa versi aktif
sistem memakai prompt bawaan di kode). API key tetap hanya di environment variable.

**Keamanan, dua lapis.** (1) Cloudflare Access berdiri di depan `/owner` dan `/api/owner`: tanpa
login email OTP, request tidak pernah sampai ke server. (2) Backend tidak mempercayai itu begitu
saja: ia memverifikasi JWT di header `Cf-Access-Jwt-Assertion` (tanda tangan RS256 dari kunci publik
Cloudflare, `iss`, `aud`, `exp`) dan mencocokkan email dengan `OWNER_EMAILS`. Header
`Cf-Access-Authenticated-User-Email` tidak dipakai. Bila aturan path di dashboard salah, hasilnya
ditolak (401), bukan terbuka. Bila variabel di bawah kosong, mode pemilik mati (404).

### Menyalakan di server

1. Cloudflare Zero Trust -> Access -> Applications -> Add an application -> Self-hosted.
   Isi dua tujuan (destination) pada hostname `healthbot.domainmu.com`: path `owner` dan path
   `api/owner`. (Aturan di path induk berlaku juga untuk turunannya; wildcard di ujung seperti
   `owner/*` justru TIDAK mencakup `/owner` itu sendiri.)
2. Tambah policy Allow: Include -> Emails -> emailmu saja. Login method: One-time PIN.
3. Dari halaman aplikasi itu salin **Application Audience (AUD) Tag**; domain tim ada di
   Settings -> Custom pages (bentuk `namatim.cloudflareaccess.com`).
4. Di `.env`: `OWNER_EMAILS`, `CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD`, lalu
   `docker compose build backend && docker compose up -d backend` (dependensi baru: PyJWT).
5. Uji: `curl -I https://healthbot.domainmu.com/api/owner/me` TANPA login harus dialihkan ke
   halaman login Cloudflare (302) atau ditolak (401), TIDAK PERNAH 200. Lalu buka
   `https://healthbot.domainmu.com/owner` di browser dan masuk dengan OTP.

Dev lokal tanpa Cloudflare: `OWNER_DEV_EMAIL=kamu@example.com` dengan `APP_ENV=dev`, lalu buka
`http://localhost:5173/owner`. Diabaikan di prod, dan diabaikan untuk request yang membawa header
Cloudflare (`cf-ray`).

Catatan: urutan model hanya mencakup model yang API key-nya terisi; menambah model baru tetap
lewat `backend/app/llm/specs.py`. Batas demo yang diubah dari UI disimpan di tabel `app_settings`
dan menang atas nilai `.env` sampai kamu menekan "Kembalikan ke nilai .env".

## Memindahkan data Chroma lama (sekali jalan)

Urutannya penting: indeks vektor dibangun SETELAH data masuk (jauh lebih cepat).

```bash
cd backend
pip install -e ".[kb,embed]"            # chromadb + sentence-transformers (dibutuhkan Chroma untuk membuka koleksi lama)
alembic upgrade 0002                    # tabel ada, indeks vektor belum ada
python ../scripts/import_chroma.py --chroma-path /path/ke/chroma_db
alembic upgrade head                    # membangun indeks HNSW (menit; ~1 GB RAM sementara)
python ../scripts/measure_recall.py --queries 100 --ef 40 100 200   # pilih ef_search
```

Jika impor berhenti dengan `value too long for type character varying(200)`, kolom `legacy_id`
masih versi lama. Perbaiki sekali (aman pada tabel yang sudah terisi, tanpa menulis ulang data),
lalu jalankan ulang perintah impor yang sama:

```sql
ALTER TABLE kb_chunks ALTER COLUMN legacy_id TYPE text;
```

Jika `alembic upgrade head` gagal dengan `could not resize shared memory segment ... No space left
on device`, itu BUKAN disk penuh: `/dev/shm` container terlalu kecil untuk build indeks (butuh
>= 1 GB). Pastikan `shm_size: 2gb` di `docker-compose.yml`, jalankan `docker compose up -d postgres`
(container dibuat ulang, data aman di bind mount), cek `docker compose exec postgres df -h /dev/shm`,
lalu ulangi `alembic upgrade head`. Migrasi yang gagal dibatalkan utuh, jadi aman diulang.

Hasil ukur pada data asli (195 ribu baris, indeks 760 MB, data di HDD): recall@10 0,94 pada
`ef_search=200`, latensi hangat p50 ~4 ms. Query pertama saat cache dingin bisa beberapa detik,
karena itu Compose memuat `pg_prewarm` (autoprewarm). Setelah mengubah Compose:
`docker compose up -d postgres`. Selalu matikan dengan `docker compose stop`, bukan kill.

Impor bisa diulang atau dilanjutkan kalau terputus (baris yang sudah ada dilewati). Vektor
disalin apa adanya, tanpa embed ulang. Hentikan aplikasi lama yang berat dulu saat membangun
indeks. Chroma lama memakai metrik L2 secara bawaan sedangkan pgvector di sini memakai
kosinus, jadi bandingkan hasil retrieval dengan golden set.

## Test dan lint

```bash
cd backend
pytest -q                               # test database dilewati tanpa TEST_DATABASE_URL
ruff check . ../scripts && ruff format --check . ../scripts
```

Test layer LLM memakai server HTTP palsu lokal dan SDK `openai` asli, jadi tidak
butuh jaringan atau API key. Test retriever dan importer butuh Postgres + pgvector:

```bash
# database KHUSUS test, nama harus berakhiran _test (isinya di-drop/dibuat ulang!)
TEST_DATABASE_URL=postgresql+psycopg://healthbot:pw@localhost:5432/healthbot_test pytest -q
```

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
Indeks vektor (HNSW) dibuat di migrasi 0003, sengaja terpisah dari tabelnya: jalankan setelah impor.

## Deploy otomatis (CI/CD)

Push ke `main` di GitHub -> test, build image ke GHCR, Watchtower mengganti container dengan image baru. Panduan lengkap: [docs/deploy.md](docs/deploy.md).
Pengembangan lokal tetap `docker compose up -d --build` (memakai `docker-compose.override.yml`).
