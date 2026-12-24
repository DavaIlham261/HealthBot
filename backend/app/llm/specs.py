from typing import Literal

from pydantic import BaseModel, Field

# Endpoint OpenAI-compatible tiap provider. Satu SDK (openai) dipakai untuk keduanya.
PROVIDER_BASE_URLS: dict[str, str] = {
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai/",
    "openrouter": "https://openrouter.ai/api/v1",
    "groq": "https://api.groq.com/openai/v1",
}


class ModelSpec(BaseModel):
    """Satu model dalam rantai fallback.

    Urutan di list = prioritas. Nanti list ini dibaca dari tabel app_settings
    sehingga bisa diubah dari UI tanpa restart; validasi di sini juga yang
    melindungi dari input UI yang ngawur.
    """

    id: str = Field(min_length=1, max_length=100)  # label internal, tampil di UI/log
    provider: Literal["gemini", "openrouter", "groq"]
    model: str = Field(min_length=1, max_length=200)  # nama model di sisi provider
    enabled: bool = True
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    max_tokens: int = Field(default=1024, ge=1, le=8192)
    # Minta penghitungan token pada streaming (stream_options.include_usage). Bila provider
    # menolak opsi itu (HTTP 400), provider otomatis mencoba ulang tanpa opsi dan mengingatnya;
    # jadi biasanya tidak perlu diubah saat menambah/mengganti model.
    stream_usage: bool = True


# Model gratis di OpenRouter sering berganti nama atau hilang. Cek daftar terbaru
# di https://openrouter.ai/models?q=free sebelum mengandalkannya.
DEFAULT_MODEL_SPECS: list[ModelSpec] = [
    ModelSpec(
        id="qwen-3.8-27b",
        provider="groq",
        model="qwen/qwen3.8-27b",
    ),
    ModelSpec(
        id="lfm-3-1.7b",
        provider="openrouter",
        model="liquid/lfm-3-1.7b:free",
    ),
    ModelSpec(id="gemini-3.5-flash-lite", provider="gemini", model="gemini-3.5-flash-lite"),
]
