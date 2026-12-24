"""Pengunjung anonim: identitas = UUID acak di cookie HttpOnly.

UUID4 punya 122 bit acak sehingga tidak bisa ditebak; server tidak pernah memakai ID
buatan klien untuk MEMBUAT pengunjung (ID yang tidak dikenal diabaikan dan diganti baru).
"""

import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.models import Visitor


def parse_visitor_id(raw: str | None) -> uuid.UUID | None:
    if not raw:
        return None
    try:
        return uuid.UUID(raw)
    except ValueError:
        return None


def find_visitor(session: Session, visitor_id: uuid.UUID) -> Visitor | None:
    visitor = session.get(Visitor, visitor_id)
    if visitor is not None:
        # Perbarui last_seen paling sering sekali per jam (hindari tulis di tiap request).
        session.execute(
            text(
                "UPDATE visitors SET last_seen_at = now() "
                "WHERE id = :id AND last_seen_at < now() - interval '1 hour'"
            ),
            {"id": visitor_id},
        )
        session.commit()
    return visitor


def create_visitor(session: Session) -> Visitor:
    visitor = Visitor()
    session.add(visitor)
    session.commit()
    return visitor
