"""Kuota pesan harian (per pengunjung dan global), atomik di Postgres.

Satu pernyataan INSERT ... ON CONFLICT DO UPDATE ... WHERE count < limit menaikkan
hitungan hanya bila masih di bawah batas, sehingga dua request bersamaan tidak bisa
sama-sama lolos melewati batas (tanpa read-then-write).
"""

import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.db.models import UsageCounter


@dataclass(frozen=True, slots=True)
class QuotaStatus:
    used: int
    limit: int
    day: date
    resets_at: datetime

    @property
    def remaining(self) -> int:
        return max(self.limit - self.used, 0)


class QuotaExceeded(Exception):
    def __init__(self, scope: str, resets_at: datetime, retry_after_s: int) -> None:
        super().__init__(f"kuota {scope} habis")
        self.scope = scope  # "visitor" atau "global"
        self.resets_at = resets_at
        self.retry_after_s = retry_after_s


def day_bounds(tz: str, now: datetime | None = None) -> tuple[date, datetime, int]:
    """Hari kuota (zona waktu `tz`), waktu reset (tengah malam berikutnya), sisa detik."""
    zone = ZoneInfo(tz)
    current = (now or datetime.now(zone)).astimezone(zone)
    today = current.date()
    resets = datetime.combine(today + timedelta(days=1), time.min, tzinfo=zone)
    return today, resets, max(int((resets - current).total_seconds()), 1)


def _bump(session: Session, scope: str, scope_id: str, day: date, limit: int) -> int | None:
    if limit <= 0:
        return None
    stmt = (
        pg_insert(UsageCounter)
        .values(scope=scope, scope_id=scope_id, day=day, message_count=1)
        .on_conflict_do_update(
            index_elements=[UsageCounter.scope, UsageCounter.scope_id, UsageCounter.day],
            set_={"message_count": UsageCounter.message_count + 1},
            where=UsageCounter.message_count < limit,
        )
        .returning(UsageCounter.message_count)
    )
    return session.execute(stmt).scalar()


def consume(
    session: Session,
    visitor_id: uuid.UUID,
    *,
    visitor_limit: int,
    global_limit: int,
    tz: str,
    now: datetime | None = None,
) -> QuotaStatus:
    """Pakai satu jatah pesan. Commit bila berhasil; rollback + QuotaExceeded bila habis.

    Perhatian: rollback juga membatalkan apa pun yang sudah di-flush pada session ini
    sebelum pemanggilan (mis. sesi chat baru), memang itu yang diinginkan.
    """
    day, resets, retry_after = day_bounds(tz, now)
    used = _bump(session, "visitor", str(visitor_id), day, visitor_limit)
    if used is None:
        session.rollback()
        raise QuotaExceeded("visitor", resets, retry_after)
    if _bump(session, "global", "", day, global_limit) is None:
        session.rollback()
        raise QuotaExceeded("global", resets, retry_after)
    session.commit()
    return QuotaStatus(used=used, limit=visitor_limit, day=day, resets_at=resets)


def refund(session: Session, visitor_id: uuid.UUID, day: date) -> None:
    """Kembalikan satu jatah (dipakai bila penyedia LLM gagal, bukan salah pengguna)."""
    for scope, scope_id in (("visitor", str(visitor_id)), ("global", "")):
        session.execute(
            update(UsageCounter)
            .where(
                UsageCounter.scope == scope,
                UsageCounter.scope_id == scope_id,
                UsageCounter.day == day,
            )
            .values(message_count=func.greatest(UsageCounter.message_count - 1, 0))
        )
    session.commit()


def read_status(
    session: Session,
    visitor_id: uuid.UUID | None,
    *,
    visitor_limit: int,
    tz: str,
    now: datetime | None = None,
) -> QuotaStatus:
    day, resets, _ = day_bounds(tz, now)
    used = 0
    if visitor_id is not None:
        used = (
            session.scalar(
                select(UsageCounter.message_count).where(
                    UsageCounter.scope == "visitor",
                    UsageCounter.scope_id == str(visitor_id),
                    UsageCounter.day == day,
                )
            )
            or 0
        )
    return QuotaStatus(used=used, limit=visitor_limit, day=day, resets_at=resets)
