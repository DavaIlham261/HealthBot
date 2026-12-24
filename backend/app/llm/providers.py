import time
from collections.abc import AsyncIterator, Sequence
from typing import Any, Protocol

import httpx
import openai
import structlog
from openai import AsyncOpenAI

from app.llm.errors import (
    AuthError,
    InvalidRequestError,
    LLMError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitError,
)
from app.llm.specs import ModelSpec
from app.llm.types import Completion, Delta, Done, Message, StreamItem

log = structlog.get_logger()


class LLMProvider(Protocol):
    """Kontrak yang dipakai router. Memudahkan test dengan provider palsu."""

    model_id: str

    async def complete(self, messages: Sequence[Message]) -> Completion: ...

    def stream(self, messages: Sequence[Message]) -> AsyncIterator[StreamItem]: ...

    async def aclose(self) -> None: ...


def build_client(
    *, api_key: str, base_url: str, timeout_s: float, force_ipv4: bool = False
) -> AsyncOpenAI:
    """Client dengan timeout jelas dan tanpa retry otomatis (retry/fallback diatur router).

    force_ipv4 menggantikan patch socket.getaddrinfo di kode lama: bind alamat lokal
    0.0.0.0 membuat koneksi keluar hanya memakai IPv4, khusus untuk client ini.
    """
    transport = httpx.AsyncHTTPTransport(local_address="0.0.0.0") if force_ipv4 else None  # noqa: S104
    http_client = httpx.AsyncClient(
        transport=transport,
        timeout=httpx.Timeout(timeout_s, connect=10.0),
    )
    return AsyncOpenAI(api_key=api_key, base_url=base_url, http_client=http_client, max_retries=0)


def _retry_after_seconds(response: httpx.Response | None) -> float | None:
    if response is None:
        return None
    raw = response.headers.get("retry-after")
    if not raw:
        return None
    try:
        return min(max(float(raw), 1.0), 3600.0)
    except ValueError:
        return None  # bentuk tanggal HTTP tidak didukung; pakai cooldown default


def map_openai_error(exc: Exception, model_id: str) -> Exception:
    """Ubah exception SDK menjadi error bertipe milik kita.

    Exception yang bukan dari SDK (bug kita sendiri) dikembalikan apa adanya
    agar tidak tersamarkan sebagai masalah provider.
    """
    if isinstance(exc, LLMError):
        return exc
    if isinstance(exc, openai.APITimeoutError):
        return ProviderTimeoutError("timeout menunggu provider", model_id=model_id)
    if isinstance(exc, openai.APIConnectionError):
        return ProviderUnavailableError("koneksi ke provider gagal", model_id=model_id)
    if isinstance(exc, openai.APIStatusError):
        status = exc.status_code
        if status == 429:
            return RateLimitError(
                "rate limit/kuota habis",
                model_id=model_id,
                retry_after_s=_retry_after_seconds(exc.response),
            )
        if status in (401, 403):
            return AuthError(f"API key ditolak (HTTP {status})", model_id=model_id)
        if status in (400, 413, 422):
            return InvalidRequestError(
                f"request ditolak provider (HTTP {status})", model_id=model_id
            )
        if status == 408:
            return ProviderTimeoutError("provider timeout (HTTP 408)", model_id=model_id)
        # 404 = model dihapus/berganti, 402 = kredit habis, 5xx = gangguan provider
        return ProviderUnavailableError(
            f"provider tidak tersedia (HTTP {status})", model_id=model_id
        )
    return exc


def _usage_from_chunk(chunk: Any) -> tuple[int | None, int | None] | None:
    """Token dari chunk stream, atau None bila chunk ini tidak membawa data pemakaian.

    Bentuk standar OpenAI/OpenRouter/Gemini: `chunk.usage`. Groq juga (atau hanya)
    menyertakannya di `x_groq.usage`, yang oleh SDK tersimpan sebagai field ekstra.
    """
    usage: Any = getattr(chunk, "usage", None)
    if usage is None:
        extra = getattr(chunk, "model_extra", None) or {}
        usage = (extra.get("x_groq") or {}).get("usage")
    if usage is None:
        return None
    if isinstance(usage, dict):
        return usage.get("prompt_tokens"), usage.get("completion_tokens")
    return getattr(usage, "prompt_tokens", None), getattr(usage, "completion_tokens", None)


class OpenAICompatProvider:
    """Satu model di satu provider yang berbicara dialek OpenAI (Gemini, OpenRouter, ...)."""

    def __init__(self, spec: ModelSpec, client: Any) -> None:
        self.spec = spec
        self.model_id = spec.id
        self._client = client
        # Bisa dimatikan otomatis saat provider menolak stream_options (lihat _open_stream).
        self._stream_usage = spec.stream_usage

    def _payload(self, messages: Sequence[Message]) -> dict[str, Any]:
        return {
            "model": self.spec.model,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
            "temperature": self.spec.temperature,
            "max_tokens": self.spec.max_tokens,
        }

    async def complete(self, messages: Sequence[Message]) -> Completion:
        start = time.perf_counter()
        try:
            resp = await self._client.chat.completions.create(**self._payload(messages))
        except Exception as exc:
            mapped = map_openai_error(exc, self.model_id)
            if mapped is exc:
                raise
            raise mapped from exc

        text = ""
        if resp.choices:
            text = resp.choices[0].message.content or ""
        if not text.strip():
            # Model gratis kadang mengembalikan jawaban kosong; perlakukan sebagai gagal.
            raise ProviderUnavailableError("jawaban kosong dari provider", model_id=self.model_id)

        usage = getattr(resp, "usage", None)
        return Completion(
            text=text,
            model_id=self.model_id,
            provider=self.spec.provider,
            latency_ms=round((time.perf_counter() - start) * 1000),
            prompt_tokens=getattr(usage, "prompt_tokens", None),
            completion_tokens=getattr(usage, "completion_tokens", None),
        )

    async def _open_stream(self, messages: Sequence[Message]) -> Any:
        """Buka stream. Bila provider menolak stream_options dengan 400, ulangi tanpa itu."""
        while True:
            extra: dict[str, Any] = {}
            if self._stream_usage:
                extra["stream_options"] = {"include_usage": True}
            try:
                return await self._client.chat.completions.create(
                    **self._payload(messages), stream=True, **extra
                )
            except Exception as exc:
                mapped = map_openai_error(exc, self.model_id)
                if self._stream_usage and isinstance(mapped, InvalidRequestError):
                    # Bisa jadi opsi ini yang ditolak; coba sekali lagi tanpa opsi. Bila 400
                    # itu karena hal lain, percobaan kedua gagal dengan error yang sama.
                    self._stream_usage = False
                    log.warning("llm.stream_usage_disabled", model_id=self.model_id)
                    continue
                if mapped is exc:
                    raise
                raise mapped from exc

    async def stream(self, messages: Sequence[Message]) -> AsyncIterator[StreamItem]:
        start = time.perf_counter()
        parts: list[str] = []
        prompt_tokens: int | None = None
        completion_tokens: int | None = None
        try:
            response = await self._open_stream(messages)
            async for chunk in response:
                usage = _usage_from_chunk(chunk)
                if usage is not None:
                    prompt_tokens, completion_tokens = usage
                if not chunk.choices:
                    continue
                piece = chunk.choices[0].delta.content
                if piece:
                    parts.append(piece)
                    yield Delta(piece)
        except Exception as exc:
            mapped = map_openai_error(exc, self.model_id)
            if mapped is exc:
                raise
            raise mapped from exc

        text = "".join(parts)
        if not text.strip():
            raise ProviderUnavailableError("jawaban kosong dari provider", model_id=self.model_id)
        yield Done(
            Completion(
                text=text,
                model_id=self.model_id,
                provider=self.spec.provider,
                latency_ms=round((time.perf_counter() - start) * 1000),
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
            )
        )

    async def aclose(self) -> None:
        close = getattr(self._client, "close", None)
        if close is not None:
            await close()
