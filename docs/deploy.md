# Deploy otomatis: GitHub Actions + GHCR + Portainer

Alur: `git push` ke `main` di GitHub -> Actions menjalankan test -> membangun image dan mendorongnya
ke GHCR (`ghcr.io`) -> Watchtower di server memeriksa registry secara berkala dan mengganti container yang imagenya berubah. Tidak ada runner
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
- **GitOps updates**: biarkan mati. Di Portainer CE, polling/webhook hanya bereaksi pada commit baru
  di repo, sedangkan image baru muncul di registry (opsi *Re-pull image* hanya ada di Business
  Edition). Pembaruan image ditangani Watchtower (langkah 4).
- Environment variables stack:

| Variabel | Isi |
|---|---|
| `POSTGRES_PASSWORD` | sandi (tanpa karakter khusus URL) |
| `POSTGRES_DATA_DIR` | path bind mount Postgres yang SAMA dengan sekarang |
| `BACKEND_IMAGE` | `ghcr.io/<user>/healthbot-backend:latest` (huruf kecil) |
| `FRONTEND_IMAGE` | `ghcr.io/<user>/healthbot-frontend:latest` |
| `PULL_POLICY` | `always` (ikut menarik image saat stack di-redeploy manual) |
| `APP_ENV` / `COOKIE_SECURE` / `TRUST_PROXY_HEADERS` / `LOG_JSON` | `prod` / `true` / `true` / `true` |
| `GEMINI_API_KEY`, `OPENROUTER_API_KEY`, `GROQ_API_KEY` | kunci API |
| `OWNER_EMAILS`, `CF_ACCESS_TEAM_DOMAIN`, `CF_ACCESS_AUD` | seperti di `.env` |
| `GLOBAL_DAILY_LIMIT` dkk. | opsional (default aplikasi bila tak diisi) |

Setting lain (lihat `.env.example`) hanya perlu ditambahkan bila ingin menimpa default.

## 4. Auto-update image: Watchtower

Buat stack terpisah di Portainer (Web editor) bernama `watchtower`:

```yaml
services:
  watchtower:
    image: nickfedor/watchtower:latest   # fork yang dirawat; containrrr/watchtower sudah diarsipkan
    container_name: watchtower
    restart: unless-stopped
    environment:
      WATCHTOWER_LABEL_ENABLE: "true"    # hanya container berlabel (backend, frontend)
      WATCHTOWER_POLL_INTERVAL: "300"    # detik
      WATCHTOWER_CLEANUP: "true"         # hapus image lama
    volumes:
      - /var/run/docker.sock:/var/run/docker.sock
      - /root/.docker/config.json:/config.json:ro   # hanya bila image GHCR privat
```

Bila image privat: di host jalankan `docker login ghcr.io -u <user>` (password token `read:packages`),
lalu sesuaikan path `config.json` di atas dengan home user yang menjalankan perintah itu.
Bila image publik, hapus baris `config.json`.
Socket Docker memberi Watchtower akses setara root; image ini ditarik dari proyek pihak ketiga,
jadi pin ke versi tertentu setelah berjalan. Aku belum menguji image ini; bila gagal start,
lihat `docker logs watchtower` (masalah umum: versi API Docker).

Perilaku: Watchtower membuat ulang container dengan konfigurasi yang sama bila digest tag `latest`
berubah. Perubahan compose/variabel stack tetap lewat Portainer (*Update the stack*). Container
yang diganti Watchtower tetap tampil di stack `healthbot`.

## 5. Pindah dari stack manual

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

## 6. Rollback

Hentikan Watchtower dulu (`docker stop watchtower`), kalau tidak ia akan menarik `latest` lagi. Di Portainer ubah `BACKEND_IMAGE` / `FRONTEND_IMAGE` ke tag `:<sha-commit>` yang lama (lihat
GitHub -> Packages), lalu *Update the stack*. Kembalikan ke `:latest` setelah perbaikan di-push.
Migrasi database tidak mundur otomatis; buat migrasi yang kompatibel ke belakang.

## 7. Perawatan

- Hapus tag lama di GitHub -> Packages (simpan beberapa SHA terakhir). `docker image prune -f`
  berkala di server.

## Pemecahan masalah

- **Job images gagal "denied"**: Settings repo -> Actions -> General -> Workflow permissions harus
  mengizinkan *Read and write* (atau biarkan `permissions: packages: write` di workflow bekerja).
- **Portainer "unauthorized" saat pull**: token `read:packages` salah/kedaluwarsa, atau nama image
  tidak huruf kecil.
- **Container tidak berganti setelah push**: `docker logs watchtower`; pastikan label
  `com.centurylinklabs.watchtower.enable=true` ada di container (`docker inspect healthbot-backend`)
  dan kredensial GHCR terbaca. Cara manual: Portainer -> stack -> *Pull and redeploy*.
- **Backend restart terus**: `docker logs healthbot-backend`; biasanya `POSTGRES_PASSWORD` berbeda dari
  yang dipakai saat data Postgres dibuat.
