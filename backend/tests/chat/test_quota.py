import threading
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import text

from app.chat import quota
from app.db.models import Visitor

TZ = "Asia/Jakarta"


@pytest.fixture
def db_factory(session_factory, pg_engine):
    with pg_engine.begin() as conn:
        conn.execute(text("TRUNCATE visitors, usage_counters CASCADE"))
    return session_factory


def _visitor(factory) -> uuid.UUID:
    with factory() as db:
        v = Visitor()
        db.add(v)
        db.commit()
        return v.id


def test_batas_per_pengunjung_dan_refund(db_factory):
    vid = _visitor(db_factory)
    with db_factory() as db:
        s1 = quota.consume(db, vid, visitor_limit=2, global_limit=100, tz=TZ)
        s2 = quota.consume(db, vid, visitor_limit=2, global_limit=100, tz=TZ)
        assert (s1.remaining, s2.remaining) == (1, 0)
        with pytest.raises(quota.QuotaExceeded) as exc:
            quota.consume(db, vid, visitor_limit=2, global_limit=100, tz=TZ)
        assert exc.value.scope == "visitor" and exc.value.retry_after_s >= 1
        quota.refund(db, vid, s2.day)
        assert quota.read_status(db, vid, visitor_limit=2, tz=TZ).remaining == 1
        quota.consume(db, vid, visitor_limit=2, global_limit=100, tz=TZ)


def test_batas_global_tidak_menghabiskan_jatah_pengunjung(db_factory):
    a, b = _visitor(db_factory), _visitor(db_factory)
    with db_factory() as db:
        quota.consume(db, a, visitor_limit=5, global_limit=1, tz=TZ)
        with pytest.raises(quota.QuotaExceeded) as exc:
            quota.consume(db, b, visitor_limit=5, global_limit=1, tz=TZ)
        assert exc.value.scope == "global"
        # Rollback: jatah pengunjung b tidak ikut terpakai.
        assert quota.read_status(db, b, visitor_limit=5, tz=TZ).used == 0


def test_batas_nol_menolak(db_factory):
    vid = _visitor(db_factory)
    with db_factory() as db, pytest.raises(quota.QuotaExceeded):
        quota.consume(db, vid, visitor_limit=0, global_limit=10, tz=TZ)


def test_pergantian_hari_mengikuti_zona_waktu(db_factory):
    vid = _visitor(db_factory)
    jkt = ZoneInfo(TZ)
    malam = datetime(2026, 12, 20, 23, 59, tzinfo=jkt)
    pagi = datetime(2026, 12, 21, 0, 1, tzinfo=jkt)
    with db_factory() as db:
        quota.consume(db, vid, visitor_limit=1, global_limit=10, tz=TZ, now=malam)
        with pytest.raises(quota.QuotaExceeded):
            quota.consume(db, vid, visitor_limit=1, global_limit=10, tz=TZ, now=malam)
        quota.consume(db, vid, visitor_limit=1, global_limit=10, tz=TZ, now=pagi)


def test_konkurensi_tidak_bisa_melewati_batas(db_factory):
    vid = _visitor(db_factory)
    ok, ditolak = [], []
    barrier = threading.Barrier(20)

    def worker() -> None:
        with db_factory() as db:
            barrier.wait()
            try:
                quota.consume(db, vid, visitor_limit=5, global_limit=1000, tz=TZ)
                ok.append(1)
            except quota.QuotaExceeded:
                ditolak.append(1)

    threads = [threading.Thread(target=worker) for _ in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(ok) == 5 and len(ditolak) == 15
