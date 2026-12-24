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


def make_provider(
    url: str,
    mode: str,
    *,
    timeout_s: float = 5.0,
    force_ipv4: bool = False,
    stream_usage: bool = True,
):
    spec = ModelSpec(id=f"uji-{mode}", provider="openrouter", model=mode, stream_usage=stream_usage)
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


# ── penghitungan token pada streaming ─────────────────────────────────────────


async def test_stream_meminta_dan_membaca_token(fake_openai_url, received_bodies):
    provider = make_provider(fake_openai_url, "stream")
    items = [item async for item in provider.stream(MESSAGES)]
    await provider.aclose()
    assert received_bodies[0]["stream_options"] == {"include_usage": True}
    done = items[-1]
    assert isinstance(done, Done)
    assert (done.completion.prompt_tokens, done.completion.completion_tokens) == (11, 4)
    assert done.completion.text == "Halo dunia"  # chunk usage (tanpa choices) tidak merusak teks


async def test_stream_membaca_token_bentuk_x_groq(fake_openai_url):
    provider = make_provider(fake_openai_url, "xgroq")
    items = [item async for item in provider.stream(MESSAGES)]
    await provider.aclose()
    assert (items[-1].completion.prompt_tokens, items[-1].completion.completion_tokens) == (11, 4)


async def test_provider_menolak_stream_options_dicoba_ulang_dan_diingat(
    fake_openai_url, received_bodies
):
    provider = make_provider(fake_openai_url, "no_stream_options")
    first = [item async for item in provider.stream(MESSAGES)]
    assert [i.text for i in first if isinstance(i, Delta)] == ["Ha", "lo ", "dunia"]
    assert first[-1].completion.prompt_tokens is None  # jawaban tetap sampai, token tidak ada

    # Percobaan 1 (ditolak, membawa stream_options) + percobaan 2 (tanpa).
    assert ["stream_options" in b for b in received_bodies] == [True, False]

    received_bodies.clear()
    _ = [item async for item in provider.stream(MESSAGES)]
    await provider.aclose()
    assert ["stream_options" in b for b in received_bodies] == [False]  # diingat


async def test_stream_usage_bisa_dimatikan_lewat_spec(fake_openai_url, received_bodies):
    provider = make_provider(fake_openai_url, "stream", stream_usage=False)
    _ = [item async for item in provider.stream(MESSAGES)]
    await provider.aclose()
    assert "stream_options" not in received_bodies[0]


async def test_400_karena_hal_lain_tidak_menelan_error(fake_openai_url, received_bodies):
    # Mode "bad" selalu 400: percobaan ulang tanpa stream_options gagal sama, error tetap naik.
    provider = make_provider(fake_openai_url, "bad")
    with pytest.raises(InvalidRequestError):
        _ = [item async for item in provider.stream(MESSAGES)]
    await provider.aclose()
    assert len(received_bodies) == 2
