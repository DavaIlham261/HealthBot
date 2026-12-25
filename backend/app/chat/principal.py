"""Siapa yang sedang chat: pengunjung anonim atau pemilik.

Sesi chat dimiliki TEPAT SATU dari keduanya (lihat constraint exactly_one_owner di
chat_sessions). Semua query sesi/pesan difilter lewat `owned_by()` supaya satu pihak tidak
pernah bisa membaca sesi pihak lain.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import ColumnElement

from app.db.models import ChatSession


@dataclass(frozen=True, slots=True)
class Principal:
    visitor_id: uuid.UUID | None = None
    owner_email: str | None = None

    def __post_init__(self) -> None:
        if (self.visitor_id is None) == (self.owner_email is None):
            raise ValueError("Principal harus punya tepat satu: visitor_id atau owner_email")

    @classmethod
    def visitor(cls, visitor_id: uuid.UUID) -> "Principal":
        return cls(visitor_id=visitor_id)

    @classmethod
    def owner(cls, email: str) -> "Principal":
        return cls(owner_email=email.strip().lower())

    @property
    def is_owner(self) -> bool:
        return self.owner_email is not None

    @property
    def key(self) -> str:
        """Kunci stabil untuk rate limit per menit."""
        return f"owner:{self.owner_email}" if self.owner_email else f"v:{self.visitor_id}"

    @property
    def log_id(self) -> str:
        """Penanda pendek untuk log (tanpa email penuh)."""
        return "owner" if self.owner_email else str(self.visitor_id)[:8]

    def owns(self) -> ColumnElement[bool]:
        """Kondisi SQL: sesi milik pihak ini."""
        if self.owner_email is not None:
            return ChatSession.owner_email == self.owner_email
        return ChatSession.visitor_id == self.visitor_id
