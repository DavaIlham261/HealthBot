"""Fixture database untuk test integrasi.

Test yang butuh Postgres + pgvector dilewati (skip) bila TEST_DATABASE_URL tidak diisi,
jadi `pytest` biasa tetap jalan tanpa database. Contoh (database KHUSUS test, isinya
akan dihapus/dibuat ulang!):

    TEST_DATABASE_URL=postgresql+psycopg://healthbot:pw@localhost:5432/healthbot_test pytest
"""

import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.db import kb_models, models  # noqa: F401  (mendaftarkan tabel ke metadata)
from app.db.base import Base


@pytest.fixture(scope="session")
def pg_engine():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL tidak diisi; test database dilewati")
    db_name = make_url(url).database or ""
    if not db_name.endswith("_test"):
        pytest.fail(
            f"Database test harus berakhiran _test (sekarang: {db_name!r}); test ini drop_all"
        )
    engine = create_engine(url)
    with engine.begin() as conn:
        conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def session_factory(pg_engine):
    factory = sessionmaker(bind=pg_engine, expire_on_commit=False)
    with pg_engine.begin() as conn:
        conn.execute(text("TRUNCATE kb_chunks RESTART IDENTITY"))
    return factory
