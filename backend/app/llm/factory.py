from collections.abc import Sequence

import structlog

from app.core.config import Settings
from app.llm.providers import OpenAICompatProvider, build_client
from app.llm.router import LLMRouter
from app.llm.specs import PROVIDER_BASE_URLS, ModelSpec

log = structlog.get_logger()


def _api_key_for(provider: str, settings: Settings) -> str | None:
    secret = {
        "gemini": settings.gemini_api_key,
        "openrouter": settings.openrouter_api_key,
        "groq": settings.groq_api_key,
    }.get(provider)
    return secret.get_secret_value() if secret else None


def build_router(specs: Sequence[ModelSpec], settings: Settings) -> LLMRouter:
    """Bangun router dari daftar model (urutan = prioritas).

    Model yang dimatikan (enabled=False) atau yang API key-nya belum diisi dilewati,
    dengan log, bukan membuat aplikasi gagal start.
    """
    providers: list[OpenAICompatProvider] = []
    for spec in specs:
        if not spec.enabled:
            continue
        api_key = _api_key_for(spec.provider, settings)
        if not api_key:
            log.warning("llm.model_skipped_no_key", model_id=spec.id, provider=spec.provider)
            continue
        client = build_client(
            api_key=api_key,
            base_url=PROVIDER_BASE_URLS[spec.provider],
            timeout_s=settings.llm_timeout_s,
            force_ipv4=settings.force_ipv4,
        )
        providers.append(OpenAICompatProvider(spec, client))
    if not providers:
        log.error("llm.no_providers_configured")
    return LLMRouter(providers)
