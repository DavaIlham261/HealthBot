"""Uji OpenAICompatProvider memakai SDK openai asli terhadap server HTTP palsu."""

import pytest

from app.llm.errors import (
    AuthError,
    InvalidRequestError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    RateLimitError,
)
from app.llm.providers import OpenAICompatProvider, build_client
from app.llm.specs import ModelSpec
from app.llm.types import Delta, Done, Message

MESSAGES = [Message("system", "Anda asisten."), Message("user", "Halo")]


def make_provider(url: str, mode: str, *, timeout_s: float = 5.0, force_ipv4: bool = False):
    spec = ModelSpec(id=f"uji-{mode}", provider="openrouter", model=mode)
    client = build_client(api_key="k", base_url=url, timeout_s=timeout_s, force_ipv4=force_ipv4)
    return OpenAICompatProvider(spec, client)


async def test_complete_ok(fake_openai_url):
    provider = make_provider(fake_openai_url, "ok")
    result = await provider.complete(MESSAGES)
    await provider.aclose()
    assert result.text == "Halo dunia"
    assert result.model_id == "uji-ok"
    assert result.provider == "openrouter"
    assert result.prompt_tokens == 5
    assert result.completion_tokens == 2
    assert result.fallback_depth == 0


async def test_force_ipv4_tetap_bisa_konek(fake_openai_url):
    provider = make_provider(fake_openai_url, "ok", force_ipv4=True)
    result = await provider.complete(MESSAGES)
    await provider.aclose()
    assert result.text == "Halo dunia"


async def test_rate_limit_membawa_retry_after(fake_openai_url):
    provider = make_provider(fake_openai_url, "limited")
    with pytest.raises(RateLimitError) as info:
        await provider.complete(MESSAGES)
    await provider.aclose()
    assert info.value.retry_after_s == 7.0
    assert info.value.model_id == "uji-limited"


@pytest.mark.parametrize(
    ("mode", "expected"),
    [
        ("auth", AuthError),
        ("bad", InvalidRequestError),
        ("gone", ProviderUnavailableError),
        ("boom", ProviderUnavailableError),
        ("empty", ProviderUnavailableError),
    ],
)
async def test_error_dipetakan_ke_tipe_yang_benar(fake_openai_url, mode, expected):
    provider = make_provider(fake_openai_url, mode)
    with pytest.raises(expected):
        await provider.complete(MESSAGES)
    await provider.aclose()


async def test_timeout(fake_openai_url):
    provider = make_provider(fake_openai_url, "slow", timeout_s=0.5)
    with pytest.raises(ProviderTimeoutError):
        await provider.complete(MESSAGES)
    await provider.aclose()


async def test_stream_ok(fake_openai_url):
    provider = make_provider(fake_openai_url, "stream")
    items = [item async for item in provider.stream(MESSAGES)]
    await provider.aclose()
    deltas = [i.text for i in items if isinstance(i, Delta)]
    assert deltas == ["Ha", "lo ", "dunia"]
    assert isinstance(items[-1], Done)
    assert items[-1].completion.text == "Halo dunia"


async def test_stream_kosong_dianggap_gagal(fake_openai_url):
    provider = make_provider(fake_openai_url, "empty")
    with pytest.raises(ProviderUnavailableError):
        _ = [item async for item in provider.stream(MESSAGES)]
    await provider.aclose()


async def test_stream_error_status_dipetakan(fake_openai_url):
    provider = make_provider(fake_openai_url, "limited")
    with pytest.raises(RateLimitError):
        _ = [item async for item in provider.stream(MESSAGES)]
    await provider.aclose()
