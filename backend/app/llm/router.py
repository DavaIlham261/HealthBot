"""Router LLM: coba model berurutan, lewati yang sedang bermasalah.

Aturan:
- Model dicoba sesuai urutan prioritas.
- Gagal karena rate limit / timeout / provider down / key salah -> model berikutnya.
- Model yang gagal masuk "cooldown" sehingga request berikutnya tidak membuang
  waktu (dan kuota) mencoba lagi selama masa itu. Cooldown rate limit mengikuti
  header Retry-After kalau ada.
- InvalidRequestError (request kita yang salah) tidak di-fallback.
- Streaming: fallback hanya sebelum potongan teks pertama terkirim ke pemanggil.
  Setelah itu, kegagalan diteruskan (jawaban separuh jalan tidak bisa "diganti").

Log berisi metadata saja (model, jenis error, durasi); tidak pernah isi chat.
"""

import dataclasses
import time
from collections.abc import AsyncIterator, Callable, Sequence

import structlog

from app.llm.errors import (
    AllProvidersFailedError,
    Attempt,
    AuthError,
    InvalidRequestError,
    LLMError,
    ProviderUnavailableError,
    RateLimitError,
)
from app.llm.providers import LLMProvider
from app.llm.types import Completion, Delta, Done, Message, StreamItem

log = structlog.get_logger()


class LLMRouter:
    def __init__(
        self,
        providers: Sequence[LLMProvider],
        *,
        rate_limit_cooldown_s: float = 60.0,
        transient_cooldown_s: float = 15.0,
        auth_cooldown_s: float = 600.0,
        max_cooldown_s: float = 900.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._providers = list(providers)
        self._rate_limit_cooldown_s = rate_limit_cooldown_s
        self._transient_cooldown_s = transient_cooldown_s
        self._auth_cooldown_s = auth_cooldown_s
        self._max_cooldown_s = max_cooldown_s
        self._clock = clock
        self._cooldown_until: dict[str, float] = {}
        self._disabled: set[str] = set()

    # ── status dan pengaturan ─────────────────────────────────────────────────
    def snapshot(self) -> list[dict[str, object]]:
        """Status tiap model sesuai urutan prioritas (untuk halaman pemilik di UI)."""
        now = self._clock()
        rows: list[dict[str, object]] = []
        for p in self._providers:
            spec = getattr(p, "spec", None)
            rows.append(
                {
                    "model_id": p.model_id,
                    "provider": getattr(spec, "provider", None),
                    "model": getattr(spec, "model", None),
                    "enabled": p.model_id not in self._disabled,
                    "cooldown_remaining_s": max(
                        0.0, self._cooldown_until.get(p.model_id, 0.0) - now
                    ),
                }
            )
        return rows

    def set_order(self, order: Sequence[tuple[str, bool]]) -> None:
        """Atur urutan prioritas dan status aktif saat berjalan (tanpa restart).

        `order` = [(model_id, enabled), ...]. Id yang tidak dikenal diabaikan; model yang
        ada di router tetapi tidak disebut tetap dipakai, di urutan paling akhir (mis. model
        baru yang ditambahkan di kode setelah urutan tersimpan). Cooldown dipertahankan.
        """
        by_id = {p.model_id: p for p in self._providers}
        ordered: list[LLMProvider] = []
        seen: set[str] = set()
        for model_id, _ in order:
            if model_id in by_id and model_id not in seen:
                ordered.append(by_id[model_id])
                seen.add(model_id)
        ordered.extend(p for p in self._providers if p.model_id not in seen)
        # Objek list baru: panggilan yang sedang berjalan tetap memakai urutan lamanya.
        self._providers = ordered
        self._disabled = {mid for mid, enabled in order if not enabled and mid in by_id}

    def _cooldown_remaining(self, model_id: str) -> float:
        return max(0.0, self._cooldown_until.get(model_id, 0.0) - self._clock())

    def _penalize(self, model_id: str, exc: LLMError) -> None:
        if isinstance(exc, RateLimitError):
            seconds = exc.retry_after_s or self._rate_limit_cooldown_s
        elif isinstance(exc, AuthError):
            seconds = self._auth_cooldown_s
        else:
            seconds = self._transient_cooldown_s
        seconds = min(seconds, self._max_cooldown_s)
        self._cooldown_until[model_id] = self._clock() + seconds

    def _on_failure(self, model_id: str, exc: LLMError, attempts: list[Attempt]) -> None:
        self._penalize(model_id, exc)
        attempts.append(Attempt(model_id, type(exc).__name__, str(exc)))
        level = log.error if isinstance(exc, AuthError) else log.warning
        level("llm.attempt_failed", model_id=model_id, error=type(exc).__name__)

    def _skip(self, model_id: str, attempts: list[Attempt]) -> bool:
        remaining = self._cooldown_remaining(model_id)
        if remaining > 0:
            attempts.append(
                Attempt(model_id, "Cooldown", f"cooldown {remaining:.0f}s", skipped=True)
            )
            return True
        return False

    def _on_success(self, model_id: str, completion: Completion) -> None:
        self._cooldown_until.pop(model_id, None)
        log.info(
            "llm.completed",
            model_id=model_id,
            latency_ms=completion.latency_ms,
            fallback_depth=completion.fallback_depth,
            prompt_tokens=completion.prompt_tokens,
            completion_tokens=completion.completion_tokens,
        )

    # ── pemanggilan ───────────────────────────────────────────────────────────
    async def complete(self, messages: Sequence[Message]) -> Completion:
        attempts: list[Attempt] = []
        tried = 0
        for provider in self._providers:
            if provider.model_id in self._disabled or self._skip(provider.model_id, attempts):
                continue
            try:
                result = await provider.complete(messages)
            except InvalidRequestError:
                raise
            except LLMError as exc:
                self._on_failure(provider.model_id, exc, attempts)
                tried += 1
                continue
            result = dataclasses.replace(result, fallback_depth=tried)
            self._on_success(provider.model_id, result)
            return result
        log.error("llm.all_failed", attempts=len(attempts))
        raise AllProvidersFailedError(attempts)

    async def stream(self, messages: Sequence[Message]) -> AsyncIterator[StreamItem]:
        attempts: list[Attempt] = []
        tried = 0
        for provider in self._providers:
            if provider.model_id in self._disabled or self._skip(provider.model_id, attempts):
                continue
            started = False
            try:
                async for item in provider.stream(messages):
                    if isinstance(item, Delta):
                        started = True
                        yield item
                    elif isinstance(item, Done):
                        completion = dataclasses.replace(item.completion, fallback_depth=tried)
                        self._on_success(provider.model_id, completion)
                        yield Done(completion)
                        return
                raise ProviderUnavailableError(
                    "stream berakhir tanpa penutup", model_id=provider.model_id
                )
            except InvalidRequestError:
                raise
            except LLMError as exc:
                if started:
                    # Sebagian jawaban sudah sampai ke pemanggil: tidak bisa fallback.
                    self._penalize(provider.model_id, exc)
                    log.warning(
                        "llm.stream_failed_midway",
                        model_id=provider.model_id,
                        error=type(exc).__name__,
                    )
                    raise
                self._on_failure(provider.model_id, exc, attempts)
                tried += 1
        log.error("llm.all_failed", attempts=len(attempts))
        raise AllProvidersFailedError(attempts)

    async def aclose(self) -> None:
        for provider in self._providers:
            await provider.aclose()
