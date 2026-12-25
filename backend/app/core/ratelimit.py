"""Pembatas laju (sliding window) di memori.

Cukup untuk satu proses uvicorn (kasus di sini). Kalau nanti dijalankan dengan beberapa
worker, hitungan tiap worker terpisah; saat itu pindahkan ke Postgres/Redis.
"""

import threading
import time
from collections import deque
from collections.abc import Callable


class SlidingWindowLimiter:
    def __init__(
        self, limit: int, window_s: float, *, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._limit = limit
        self._window_s = window_s
        self._clock = clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._calls = 0

    def set_limit(self, limit: int) -> None:
        """Ubah batas saat berjalan (pengaturan dari UI); hitungan yang ada dipertahankan."""
        self._limit = limit

    def check(self, key: str) -> float | None:
        """Catat satu kejadian untuk `key`.

        Mengembalikan None bila diizinkan, atau berapa detik lagi harus menunggu bila
        sudah mencapai batas (kejadian yang ditolak tidak dicatat).
        """
        now = self._clock()
        with self._lock:
            self._calls += 1
            if self._calls % 1000 == 0:
                self._purge(now)
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] >= self._window_s:
                hits.popleft()
            if len(hits) >= self._limit:
                return max(self._window_s - (now - hits[0]), 0.0)
            hits.append(now)
            return None

    def _purge(self, now: float) -> None:
        stale = [k for k, h in self._hits.items() if not h or now - h[-1] >= self._window_s]
        for key in stale:
            del self._hits[key]
