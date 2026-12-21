import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.llm.errors import AllProvidersFailedError
from app.llm.factory import build_router
from app.llm.specs import DEFAULT_MODEL_SPECS, PROVIDER_BASE_URLS, ModelSpec
from app.llm.types import Message

# Daftar spec KHUSUS test: tidak bergantung DEFAULT_MODEL_SPECS yang akan sering diubah.
SPECS = [
    ModelSpec(id="m-groq", provider="groq", model="x/groq-model"),
    ModelSpec(id="m-gemini", provider="gemini", model="gemini-model"),
    ModelSpec(id="m-openrouter", provider="openrouter", model="x/or-model:free"),
]


def settings(**kwargs) -> Settings:
    # _env_file=None: jangan baca .env asli saat test
    return Settings(_env_file=None, **kwargs)


def ids(router) -> list[str]:
    return [row["model_id"] for row in router.snapshot()]


async def test_urutan_mengikuti_spec_dan_semua_key_terpasang():
    router = build_router(
        SPECS, settings(groq_api_key="q", gemini_api_key="g", openrouter_api_key="o")
    )
    assert ids(router) == ["m-groq", "m-gemini", "m-openrouter"]
    await router.aclose()


async def test_model_tanpa_api_key_dilewati():
    router = build_router(SPECS, settings(openrouter_api_key="o", groq_api_key="q"))
    assert ids(router) == ["m-groq", "m-openrouter"]
    await router.aclose()


async def test_model_dinonaktifkan_dilewati():
    specs = [
        spec.model_copy(update={"enabled": False}) if spec.provider == "gemini" else spec
        for spec in SPECS
    ]
    router = build_router(
        specs, settings(groq_api_key="q", gemini_api_key="g", openrouter_api_key="o")
    )
    assert ids(router) == ["m-groq", "m-openrouter"]
    await router.aclose()


async def test_tanpa_key_sama_sekali_error_jelas_saat_dipakai():
    router = build_router(SPECS, settings())
    assert ids(router) == []
    with pytest.raises(AllProvidersFailedError):
        await router.complete([Message("user", "halo")])


def test_setiap_provider_di_spec_punya_base_url():
    """Menambah provider di ModelSpec tapi lupa base URL-nya = KeyError saat start."""
    from typing import get_args

    providers = get_args(ModelSpec.model_fields["provider"].annotation)
    assert set(providers) == set(PROVIDER_BASE_URLS)


def test_default_specs_valid_dan_id_unik():
    ids_ = [s.id for s in DEFAULT_MODEL_SPECS]
    assert ids_, "DEFAULT_MODEL_SPECS tidak boleh kosong"
    assert len(ids_) == len(set(ids_)), "id model harus unik (dipakai sebagai kunci cooldown)"


@pytest.mark.parametrize(
    "bad",
    [
        {"temperature": 3.0},
        {"temperature": -0.1},
        {"max_tokens": 0},
        {"max_tokens": 100_000},
        {"id": ""},
    ],
)
def test_spec_menolak_nilai_ngawur(bad):
    base = {"id": "x", "provider": "gemini", "model": "m"}
    with pytest.raises(ValidationError):
        ModelSpec(**{**base, **bad})


def test_spec_menolak_provider_tidak_dikenal():
    with pytest.raises(ValidationError):
        ModelSpec(id="x", provider="lainnya", model="m")  # type: ignore[arg-type]
