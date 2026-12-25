from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Konfigurasi dari environment / file .env.

    Yang masuk sini: infrastruktur dan rahasia (API key). Pengaturan yang
    boleh diubah lewat UI (urutan model, prompt, batas demo) akan disimpan
    di tabel app_settings, bukan di sini.
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"
    log_level: str = "INFO"
    log_json: bool = False

    database_url: str = "postgresql+psycopg://healthbot:healthbot@localhost:5432/healthbot"

    gemini_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    groq_api_key: SecretStr | None = None
    force_ipv4: bool = False
    llm_timeout_s: float = 45.0

    embedding_model: str = "paraphrase-multilingual-mpnet-base-v2"
    # Pencarian hibrida (vektor + kata kunci). Butuh migrasi 0005; matikan bila belum dijalankan.
    hybrid_search: bool = True

    # ── pengunjung anonim ─────────────────────────────────────────────────────
    cookie_name: str = "hb_visitor"
    cookie_secure: bool = False  # WAJIB True di produksi (HTTPS lewat Cloudflare)
    cookie_max_age_days: int = 30
    # True bila API hanya bisa dijangkau lewat Cloudflare Tunnel: IP klien dibaca dari
    # header CF-Connecting-IP. JANGAN aktifkan bila port API terbuka langsung ke internet
    # (header bisa dipalsukan).
    trust_proxy_headers: bool = False

    # ── batas demo (nanti bisa diubah dari UI lewat tabel app_settings) ───────
    quota_timezone: str = "Asia/Jakarta"
    visitor_daily_limit: int = 20  # pesan per pengunjung per hari
    global_daily_limit: int = 300  # pesan seluruh pengunjung per hari (melindungi kuota gratis)
    messages_per_minute: int = 6  # per pengunjung
    new_visitors_per_hour_per_ip: int = 10
    max_sessions_per_visitor: int = 20
    history_messages: int = 6  # pesan terakhir yang dikirim ke penulis ulang pertanyaan

    # ── mode pemilik (Cloudflare Access) ──────────────────────────────────────
    # Jalur /api/owner/* hanya menerima request yang membawa JWT dari Cloudflare Access
    # (header Cf-Access-Jwt-Assertion) DAN emailnya ada di OWNER_EMAILS. Bila salah satu
    # pengaturan di bawah kosong, mode pemilik nonaktif (semua jalurnya membalas 404).
    owner_emails: str = ""  # dipisah koma, mis. "kamu@gmail.com,lain@mail.com"
    cf_access_team_domain: str = ""  # mis. "namatim.cloudflareaccess.com"
    cf_access_aud: str = ""  # "Application Audience (AUD) Tag" dari aplikasi Access
    # HANYA untuk pengembangan lokal (tanpa Cloudflare): dianggap login sebagai email ini.
    # Diabaikan sepenuhnya bila APP_ENV=prod.
    owner_dev_email: str = ""

    @property
    def owner_email_set(self) -> frozenset[str]:
        return frozenset(e.strip().lower() for e in self.owner_emails.split(",") if e.strip())


@lru_cache
def get_settings() -> Settings:
    return Settings()
