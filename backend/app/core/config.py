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


@lru_cache
def get_settings() -> Settings:
    return Settings()
