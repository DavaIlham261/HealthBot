# Deploy otomatis: GitHub Actions + GHCR + Portainer

Alur: `git push` ke `main` di GitHub -> Actions menjalankan test -> membangun image dan mendorongnya
ke GHCR (`ghcr.io`) -> Portainer memeriksa secara berkala dan menarik image baru. Tidak ada runner
yang dipasang di server dan tidak ada port yang dibuka. Image dibangun di CI (bukan di server),
karena stack Git Portainer dengan `build:` sering tidak membangun ulang.

Gitea tidak dipakai di alur ini. Bila ingin Gitea sebagai cadangan, buat *push mirror* dari
repo Gitea (Settings -> Repository -> Mirror settings) atau tambahkan remote kedua:
`git remote set-url --add --push origin <url-gitea>` (lalu juga `--add --push` url GitHub).

## 1. Push ke GitHub

```bash
git init -b main && git add -A
git status          # pastikan TIDAK ada .env, .env.tunnel, *.json kredensial
git commit -m "HealthBot"
git remote add origin git@github.com:<user>/healthbot.git
git push -u origin main
```

Tab **Actions** di repo akan menjalankan test dan, bila lulus, membangun dua image:
`ghcr.io/<user>/healthbot-backend` dan `ghcr.io/<user>/healthbot-frontend` (tag `latest` dan `<sha>`).
Nama pemilik selalu huruf kecil.

## 2. Akses GHCR dari Portainer

Package GHCR baru berstatus **privat**. Pilih salah satu:
- **Tetap privat (disarankan bila repo privat)**: GitHub -> Settings -> Developer settings ->
  Personal access tokens (classic) -> scope `read:packages` saja. Lalu Portainer -> Registries ->
  Add -> **GitHub/Custom** (`ghcr.io`), username GitHub, password token itu.
- **Publik**: GitHub -> profil -> Packages -> pilih image -> Package settings -> Change visibility.
  Image tidak berisi secret (semua lewat environment saat runtime), tapi isinya kode aplikasi.
  Setelah publik, Portainer tidak butuh kredensial.

Jangan commit token.

## 3. Portainer: stack dari Git

Stacks -> Add stack -> **Repository**:
- URL repo GitHub (kalau privat: aktifkan autentikasi dan pakai token `repo` read-only),
  branch `main`, compose path `docker-compose.yml`, nama `healthbot`.
- **GitOps updates**: aktifkan, mode *Polling*, interval 5 menit. Aktifkan *Re-pull image* dan
  *Force redeployment*. Dengan ini tiap interval Portainer menjalankan `compose up` dengan
  `pull_policy: always`, dan Compose hanya membuat ulang container bila digest image berubah.
  (Aku belum bisa memverifikasi detail opsi ini di dokumentasi Portainer; kalau setelah push
  image baru container tidak berganti dalam ~10 menit, cek log stack di Portainer.)
- Environment variables stack:

| Variabel | Isi |
|---|---|
| `POSTGRES_PASSWORD` | sandi (tanpa karakter khusus URL) |
| `POSTGRES_DATA_DIR` | path bind mount Postgres yang SAMA dengan sekarang |
| `BACKEND_IMAGE` | `ghcr.io/<user>/healthbot-backend:latest` (huruf kecil) |
| `FRONTEND_IMAGE` | `ghcr.io/<user>/healthbot-frontend:latest` |
| `PULL_POLICY` | `always` |
| `APP_ENV` / `COOKIE_SECURE` / `TRUST_PROXY_HEADERS` / `LOG_JSON` | `prod` / `true` / `true` / `true` |
| `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `GROQ_API_KEY` | kunci API |
| `OWNER_EMAILS`, `CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD` | seperti di `.env` |
| `GLOBAL_DAILY_LIMIT` dkk. | opsional (default aplikasi bila tak diisi) |

Setting lain (lihat `.env.example`) hanya perlu ditambahkan bila ingin menimpa default.

## 4. Pindah dari stack manual

```bash
cd /mnt/datafile/projects/HealthBot
docker volume ls | grep hf_cache     # catat namanya
docker compose down                  # JANGAN pakai -v
```

Compose sekarang memakai volume `healthbot_hf_cache`. Bila nama volume lama berbeda, salin isinya
sekali supaya model tidak diunduh ulang:

```bash
docker volume create healthbot_hf_cache
docker run --rm -v <nama_lama>:/from -v healthbot_hf_cache:/to alpine cp -a /from/. /to/
```

Lalu deploy stack di Portainer. Data Postgres aman karena memakai bind mount yang sama. Migrasi
berjalan otomatis saat backend start (`RUN_MIGRATIONS=false` untuk mematikan). Port 8000/8080
harus bebas. Tunnel tetap menunjuk ke `localhost:8080`.

## 5. Rollback

Di Portainer ubah `BACKEND_IMAGE` / `FRONTEND_IMAGE` ke tag `:<sha-commit>` yang lama (lihat
GitHub -> Packages), lalu *Update the stack*. Kembalikan ke `:latest` setelah perbaikan di-push.
Migrasi database tidak mundur otomatis; buat migrasi yang kompatibel ke belakang.

## 6. Perawatan

- Hapus tag lama di GitHub -> Packages (simpan beberapa SHA terakhir). `docker image prune -f`
  berkala di server.

## Pemecahan masalah

- **Job images gagal "denied"**: Settings repo -> Actions -> General -> Workflow permissions harus
  mengizinkan *Read and write* (atau biarkan `permissions: packages: write` di workflow bekerja).
- **Portainer "unauthorized" saat pull**: token `read:packages` salah/kedaluwarsa, atau nama image
  tidak huruf kecil.
- **Container tidak berganti setelah push**: pastikan `PULL_POLICY=always`, *Re-pull image* dan
  *Force redeployment* aktif; cek log stack. Alternatif cepat: tombol *Pull and redeploy*.
- **Backend restart terus**: `docker logs healthbot-backend`; biasanya `POSTGRES_PASSWORD` berbeda dari
  yang dipakai saat data Postgres dibuat.
