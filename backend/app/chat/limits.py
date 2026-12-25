"""Batas demo yang bisa diubah saat berjalan (dari halaman pemilik).

Nilai awal dari environment (Settings); bila pemilik pernah mengubahnya, nilai tersimpan di
tabel app_settings dan dimuat saat start. Satu proses uvicorn = satu objek LimitsHolder,
jadi perubahan berlaku seketika tanpa restart.
"""

import threading

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings


class DemoLimits(BaseModel):
    """Batas pemakaian untuk pengunjung anonim. Pemilik tidak terkena batas ini."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    # 0 = tutup total (berguna sebagai "saklar darurat" saat kuota LLM hampir habis).
    visitor_daily_limit: int = Field(ge=0, le=10_000)
    global_daily_limit: int = Field(ge=0, le=100_000)
    messages_per_minute: int = Field(ge=1, le=600)
    new_visitors_per_hour_per_ip: int = Field(ge=1, le=10_000)
    max_sessions_per_visitor: int = Field(ge=1, le=1_000)

    @classmethod
    def from_settings(cls, s: Settings) -> "DemoLimits":
        return cls(
            visitor_daily_limit=s.visitor_daily_limit,
            global_daily_limit=s.global_daily_limit,
            messages_per_minute=s.messages_per_minute,
            new_visitors_per_hour_per_ip=s.new_visitors_per_hour_per_ip,
            max_sessions_per_visitor=s.max_sessions_per_visitor,
        )


class LimitsHolder:
    """Penyimpan nilai batas yang aktif. Membaca/menulis satu referensi; aman antar-thread."""

    def __init__(self, initial: DemoLimits) -> None:
        self._value = initial
        self._lock = threading.Lock()

    def get(self) -> DemoLimits:
        return self._value

    def set(self, value: DemoLimits) -> None:
        with self._lock:
            self._value = value
