"""Uji LLMRouter dengan provider palsu dan jam palsu (tanpa jaringan, tanpa sleep)."""

import pytest

from app.llm.errors import (
    AllProvidersFailedError,
    AuthError,
    InvalidRequestError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitError,
)
from app.llm.router import LLMRouter
from app.llm.types import Completion, Delta, Done, Message

MESSAGES = [Message("user", "Halo")]


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class FakeProvider:
    """outcomes: daftar hasil per panggilan. complete(): str atau Exception.
    stream(): list langkah (str = potongan teks, Exception = gagal di titik itu).
    Hasil terakhir dipakai berulang kalau panggilan melebihi panjang daftar."""

    def __init__(self, model_id: str, outcomes: list) -> None:
        self.model_id = model_id
        self._outcomes = outcomes
        self.calls = 0

    def _next(self):
        outcome = self._outcomes[min(self.calls, len(self._outcomes) - 1)]
        self.calls += 1
        return outcome

    async def complete(self, messages):
        outcome = self._next()
        if isinstance(outcome, Exception):
            raise outcome
        return Completion(text=outcome, model_id=self.model_id, provider="fake", latency_ms=1)

    async def stream(self, messages):
        steps = self._next()
        parts = []
        for step in steps:
            if isinstance(step, Exception):
                raise step
            parts.append(step)
            yield Delta(step)
        yield Done(Completion("".join(parts), self.model_id, "fake", 1))

    async def aclose(self) -> None:
        pass


def make_router(*providers, clock=None, **kwargs):
    return LLMRouter(list(providers), clock=clock or FakeClock(), **kwargs)


# ── complete() ────────────────────────────────────────────────────────────────


async def test_model_utama_dipakai_bila_sehat():
    a, b = FakeProvider("a", ["jawaban a"]), FakeProvider("b", ["jawaban b"])
    result = await make_router(a, b).complete(MESSAGES)
    assert result.model_id == "a"
    assert result.fallback_depth == 0
    assert b.calls == 0


async def test_fallback_saat_rate_limit_lalu_cooldown_dipatuhi():
    clock = FakeClock()
    a = FakeProvider("a", [RateLimitError("limit", retry_after_s=30), "a pulih"])
    b = FakeProvider("b", ["jawaban b"])
    router = make_router(a, b, clock=clock)

    first = await router.complete(MESSAGES)
    assert (first.model_id, first.fallback_depth) == ("b", 1)
    assert a.calls == 1

    clock.advance(10)  # masih cooldown: a dilewati, tidak dipanggil
    second = await router.complete(MESSAGES)
    assert second.model_id == "b"
    assert second.fallback_depth == 0  # a dilewati, bukan dicoba lalu gagal
    assert a.calls == 1

    clock.advance(25)  # total 35 detik > 30: a dicoba lagi
    third = await router.complete(MESSAGES)
    assert (third.model_id, a.calls) == ("a", 2)
    assert router.snapshot()[0]["cooldown_remaining_s"] == 0.0


async def test_rate_limit_tanpa_retry_after_memakai_cooldown_default():
    clock = FakeClock()
    a = FakeProvider("a", [RateLimitError("limit"), "ok"])
    b = FakeProvider("b", ["b"])
    router = make_router(a, b, clock=clock, rate_limit_cooldown_s=60)
    await router.complete(MESSAGES)

    clock.advance(59)
    await router.complete(MESSAGES)
    assert a.calls == 1
    clock.advance(2)
    await router.complete(MESSAGES)
    assert a.calls == 2


async def test_cooldown_dibatasi_maksimum():
    clock = FakeClock()
    a = FakeProvider("a", [RateLimitError("limit", retry_after_s=100_000), "ok"])
    router = make_router(a, FakeProvider("b", ["b"]), clock=clock, max_cooldown_s=900)
    await router.complete(MESSAGES)
    assert router.snapshot()[0]["cooldown_remaining_s"] == 900


@pytest.mark.parametrize("error", [ProviderTimeoutError("t"), ProviderUnavailableError("u")])
async def test_gangguan_sementara_cooldown_singkat(error):
    clock = FakeClock()
    a = FakeProvider("a", [error, "ok"])
    router = make_router(a, FakeProvider("b", ["b"]), clock=clock, transient_cooldown_s=15)
    await router.complete(MESSAGES)
    assert router.snapshot()[0]["cooldown_remaining_s"] == 15
    clock.advance(16)
    assert (await router.complete(MESSAGES)).model_id == "a"


async def test_api_key_salah_cooldown_panjang():
    a = FakeProvider("a", [AuthError("key")])
    router = make_router(a, FakeProvider("b", ["b"]), auth_cooldown_s=600)
    result = await router.complete(MESSAGES)
    assert result.model_id == "b"
    assert router.snapshot()[0]["cooldown_remaining_s"] == 600


async def test_request_tidak_valid_tidak_di_fallback():
    a = FakeProvider("a", [InvalidRequestError("bad")])
    b = FakeProvider("b", ["b"])
    with pytest.raises(InvalidRequestError):
        await make_router(a, b).complete(MESSAGES)
    assert b.calls == 0
    # dan model a tidak dihukum cooldown karena bukan salahnya
    router = make_router(a, b)
    with pytest.raises(InvalidRequestError):
        await router.complete(MESSAGES)
    assert router.snapshot()[0]["cooldown_remaining_s"] == 0


async def test_semua_gagal_melaporkan_tiap_percobaan():
    a = FakeProvider("a", [RateLimitError("limit")])
    b = FakeProvider("b", [ProviderTimeoutError("t")])
    with pytest.raises(AllProvidersFailedError) as info:
        await make_router(a, b).complete(MESSAGES)
    attempts = info.value.attempts
    assert [(x.model_id, x.error_type, x.skipped) for x in attempts] == [
        ("a", "RateLimitError", False),
        ("b", "ProviderTimeoutError", False),
    ]


async def test_semua_cooldown_tidak_memanggil_provider():
    a = FakeProvider("a", [RateLimitError("limit")])
    router = make_router(a)
    with pytest.raises(AllProvidersFailedError):
        await router.complete(MESSAGES)
    with pytest.raises(AllProvidersFailedError) as info:
        await router.complete(MESSAGES)
    assert a.calls == 1
    assert info.value.attempts[0].skipped is True


async def test_tanpa_provider():
    with pytest.raises(AllProvidersFailedError) as info:
        await make_router().complete(MESSAGES)
    assert info.value.attempts == []
    assert "tidak ada provider" in str(info.value)


# ── stream() ──────────────────────────────────────────────────────────────────


async def collect(router):
    return [item async for item in router.stream(MESSAGES)]


async def test_stream_normal():
    a = FakeProvider("a", [["Ha", "lo"]])
    items = await collect(make_router(a))
    assert [i.text for i in items if isinstance(i, Delta)] == ["Ha", "lo"]
    assert items[-1].completion.text == "Halo"
    assert items[-1].completion.fallback_depth == 0


async def test_stream_fallback_jika_gagal_sebelum_potongan_pertama():
    a = FakeProvider("a", [[RateLimitError("limit")]])
    b = FakeProvider("b", [["Ha", "lo"]])
    items = await collect(make_router(a, b))
    assert [i.text for i in items if isinstance(i, Delta)] == ["Ha", "lo"]
    done = items[-1]
    assert (done.completion.model_id, done.completion.fallback_depth) == ("b", 1)


async def test_stream_tidak_fallback_setelah_potongan_terkirim():
    a = FakeProvider("a", [["Ha", ProviderTimeoutError("putus")]])
    b = FakeProvider("b", [["jawaban b"]])
    router = make_router(a, b)
    received = []
    with pytest.raises(ProviderTimeoutError):
        async for item in router.stream(MESSAGES):
            received.append(item)
    assert [i.text for i in received] == ["Ha"]
    assert b.calls == 0  # tidak ada jawaban ganda/campur
    assert router.snapshot()[0]["cooldown_remaining_s"] > 0  # a tetap dihukum


async def test_stream_semua_gagal():
    a = FakeProvider("a", [[ProviderUnavailableError("down")]])
    b = FakeProvider("b", [[RateLimitError("limit")]])
    with pytest.raises(AllProvidersFailedError) as info:
        await collect(make_router(a, b))
    assert len(info.value.attempts) == 2


async def test_stream_request_tidak_valid_tidak_di_fallback():
    a = FakeProvider("a", [[InvalidRequestError("bad")]])
    b = FakeProvider("b", [["b"]])
    with pytest.raises(InvalidRequestError):
        await collect(make_router(a, b))
    assert b.calls == 0
