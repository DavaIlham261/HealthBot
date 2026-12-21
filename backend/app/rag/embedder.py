"""Embedder: teks -> vektor.

Dibuat sebagai Protocol supaya retriever/pipeline bisa diuji tanpa model asli, dan
supaya model embedding bisa diganti (mis. multilingual-e5) tanpa mengubah kode lain.
Implementasi asli memuat sentence-transformers secara lazy (dependensi opsional
`embed`), jadi mengimpor modul ini tidak menarik PyTorch.
"""

import asyncio
from collections.abc import Sequence
from typing import Protocol


class Embedder(Protocol):
    model_name: str
    dim: int

    async def embed_query(self, text: str) -> list[float]: ...

    async def embed_passages(self, texts: Sequence[str]) -> list[list[float]]: ...


class SentenceTransformerEmbedder:
    """Embedding lokal lewat sentence-transformers (CPU).

    `query_prefix`/`passage_prefix` disiapkan untuk model keluarga e5 yang mewajibkan
    awalan "query: " / "passage: ". Untuk paraphrase-multilingual-mpnet-base-v2
    biarkan kosong.
    """

    def __init__(
        self,
        model_name: str = "paraphrase-multilingual-mpnet-base-v2",
        *,
        device: str = "cpu",
        query_prefix: str = "",
        passage_prefix: str = "",
    ) -> None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:  # pragma: no cover - bergantung lingkungan
            raise RuntimeError(
                "sentence-transformers belum terpasang. Jalankan: pip install -e '.[embed]'"
            ) from exc
        self.model_name = model_name
        self._model = SentenceTransformer(model_name, device=device)
        self.dim = int(self._model.get_sentence_embedding_dimension())
        self._query_prefix = query_prefix
        self._passage_prefix = passage_prefix

    def _encode(self, texts: list[str]) -> list[list[float]]:
        vectors = self._model.encode(
            texts, normalize_embeddings=True, show_progress_bar=False, convert_to_numpy=True
        )
        return [[float(x) for x in row] for row in vectors]

    async def embed_query(self, text: str) -> list[float]:
        # Inferensi blocking: jalankan di thread agar event loop tidak macet.
        result = await asyncio.to_thread(self._encode, [self._query_prefix + text])
        return result[0]

    async def embed_passages(self, texts: Sequence[str]) -> list[list[float]]:
        prefixed = [self._passage_prefix + t for t in texts]
        return await asyncio.to_thread(self._encode, prefixed)
