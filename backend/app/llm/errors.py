"""Error bertipe untuk layer LLM.

Kode lama mencocokkan string ("429" in str(e)). Di sini setiap jenis kegagalan
punya kelas sendiri, sehingga router dan API bisa memutuskan tindakan dengan
isinstance(), bukan menebak dari teks.
"""

from dataclasses import dataclass


class LLMError(Exception):
    def __init__(self, message: str, *, model_id: str | None = None) -> None:
        super().__init__(message)
        self.model_id = model_id


class RateLimitError(LLMError):
    """Kuota/rate limit provider habis (HTTP 429)."""

    def __init__(
        self, message: str, *, model_id: str | None = None, retry_after_s: float | None = None
    ) -> None:
        super().__init__(message, model_id=model_id)
        self.retry_after_s = retry_after_s


class ProviderTimeoutError(LLMError):
    """Provider tidak menjawab dalam batas waktu."""


class ProviderUnavailableError(LLMError):
    """Provider/ model tidak bisa dipakai sekarang: 5xx, koneksi putus, model
    dihapus (404), kredit habis (402), atau jawaban kosong."""


class AuthError(LLMError):
    """API key salah/ditolak (401/403)."""


class InvalidRequestError(LLMError):
    """Request kita sendiri yang bermasalah (400/413/422). Tidak ada gunanya
    dicoba di provider lain, jadi router tidak melakukan fallback."""


@dataclass(frozen=True)
class Attempt:
    model_id: str
    error_type: str
    message: str
    skipped: bool = False  # True = dilewati karena provider sedang cooldown


class AllProvidersFailedError(LLMError):
    """Semua provider gagal atau sedang cooldown (atau tidak ada yang terpasang)."""

    def __init__(self, attempts: list[Attempt]) -> None:
        if attempts:
            detail = "; ".join(
                f"{a.model_id}: {'dilewati (cooldown)' if a.skipped else a.error_type}"
                for a in attempts
            )
        else:
            detail = "tidak ada provider yang terkonfigurasi"
        super().__init__(f"Semua model gagal: {detail}")
        self.attempts = attempts
