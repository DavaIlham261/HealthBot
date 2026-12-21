from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True, slots=True)
class Message:
    role: Literal["system", "user", "assistant"]
    content: str


@dataclass(frozen=True, slots=True)
class Completion:
    text: str
    model_id: str
    provider: str
    latency_ms: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    # Berapa provider yang dicoba dan gagal sebelum yang ini berhasil (0 = langsung berhasil).
    fallback_depth: int = 0


@dataclass(frozen=True, slots=True)
class Delta:
    """Potongan teks dari streaming."""

    text: str


@dataclass(frozen=True, slots=True)
class Done:
    """Penutup streaming: berisi jawaban lengkap dan metadata."""

    completion: Completion


StreamItem = Delta | Done
