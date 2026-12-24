"""Perakitan komponen produksi (model, embedder, retriever, pipeline, service)."""

import asyncio

import structlog
from fastapi import FastAPI

from app.chat.service import ChatService
from app.core.config import Settings
from app.db.session import get_sessionmaker
from app.llm.factory import build_router
from app.llm.specs import DEFAULT_MODEL_SPECS
from app.rag.embedder import SentenceTransformerEmbedder
from app.rag.pipeline import RAGPipeline
from app.rag.retriever import PgVectorRetriever

log = structlog.get_logger()

EXPECTED_DIM = 768


def build_chat_service(settings: Settings) -> tuple[ChatService, SentenceTransformerEmbedder]:
    # Nanti daftar model dibaca dari app_settings (bisa diubah dari UI).
    llm = build_router(DEFAULT_MODEL_SPECS, settings)
    embedder = SentenceTransformerEmbedder(settings.embedding_model)
    if embedder.dim != EXPECTED_DIM:
        raise RuntimeError(
            f"Dimensi embedding {embedder.dim} != {EXPECTED_DIM} (kolom kb_chunks.embedding)"
        )
    session_factory = get_sessionmaker()
    retriever = PgVectorRetriever(session_factory, embedder, lexical=settings.hybrid_search)
    pipeline = RAGPipeline(retriever=retriever, llm=llm)
    return ChatService(pipeline, session_factory, settings), embedder


async def init_chat(app: FastAPI, settings: Settings) -> None:
    """Muat model embedding saat start (beberapa detik) agar pertanyaan pertama tidak lambat.

    Gagal = API tetap hidup (health jalan), tetapi endpoint chat membalas 503.
    """
    if getattr(app.state, "chat_service", None) is not None:
        return  # sudah dipasang (mis. oleh test)
    try:
        service, embedder = await asyncio.to_thread(build_chat_service, settings)
        await embedder.embed_query("pemanasan")
    except Exception:
        log.exception("chat.init_failed")
        app.state.chat_service = None
        return
    app.state.chat_service = service
    log.info("chat.ready", embedding_model=settings.embedding_model)
