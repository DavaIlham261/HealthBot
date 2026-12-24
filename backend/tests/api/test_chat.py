"""Test API chat dengan pipeline palsu + Postgres sungguhan (butuh TEST_DATABASE_URL)."""

import json
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, text

from app import main
from app.chat.service import ChatService
from app.core.config import Settings, get_settings
from app.core.ratelimit import SlidingWindowLimiter
from app.db.models import ChatMessage, ChatSession, LLMTrace, PromptVersion, Visitor
from app.db.session import get_db
from app.llm.errors import ProviderUnavailableError
from app.llm.types import Delta
from app.rag.types import RAGAnswer, RAGDone, RetrievedChunk


class FakePipeline:
    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.error: Exception | None = None

    def _result(self) -> RAGAnswer:
        chunk = RetrievedChunk(1, "isi", "https://x.test/a", "Judul", 0.9)
        return RAGAnswer(
            text="Halo dunia",
            sources=["https://x.test/a"],
            chunks=[chunk],
            standalone_question="q",
            model_id="fake-model",
            timings_ms={"rewrite_ms": 1, "retrieve_ms": 2, "generate_ms": 3},
        )

    async def answer(self, question, history=(), *, n_results=None, system_prompt=None):
        self.calls.append({"q": question, "history": list(history), "prompt": system_prompt})
        if self.error:
            raise self.error
        return self._result()

    async def stream(self, question, history=(), *, n_results=None, system_prompt=None):
        self.calls.append({"q": question, "history": list(history), "prompt": system_prompt})
        yield Delta("Halo ")
        if self.error:
            raise self.error
        yield Delta("dunia")
        yield RAGDone(self._result())


@pytest.fixture
def env(pg_engine, session_factory):
    with pg_engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE visitors, chat_sessions, chat_messages, llm_traces, "
                "usage_counters, prompt_versions CASCADE"
            )
        )

    def make(**overrides):
        params = {"visitor_daily_limit": 5, "global_daily_limit": 100, **overrides}
        settings = Settings(_env_file=None, **params)
        pipeline = FakePipeline()
        main.app.state.chat_service = ChatService(pipeline, session_factory, settings)
        main.app.state.visitor_create_limiter = SlidingWindowLimiter(
            settings.new_visitors_per_hour_per_ip, 3600
        )

        def _db():
            with session_factory() as s:
                yield s

        main.app.dependency_overrides[get_settings] = lambda: settings
        main.app.dependency_overrides[get_db] = _db
        return TestClient(main.app), pipeline, session_factory

    yield make
    main.app.dependency_overrides.clear()
    main.app.state.chat_service = None


def _events(text_body: str) -> list[tuple[str, dict]]:
    out = []
    for block in text_body.strip().split("\n\n"):
        lines = block.split("\n")
        out.append((lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: "))))
    return out


def test_chat_membuat_pengunjung_sesi_dan_menyimpan(env):
    client, pipeline, sf = env()
    r = client.post("/api/chat", json={"message": "  apa itu demam?  "})
    assert r.status_code == 200
    body = r.json()
    assert body["answer"]["content"] == "Halo dunia"
    assert body["answer"]["sources"] == ["https://x.test/a"]
    assert body["remaining"] == 4

    cookie = r.headers["set-cookie"]
    assert "hb_visitor=" in cookie and "HttpOnly" in cookie and "SameSite=lax" in cookie

    assert pipeline.calls[0]["q"] == "apa itu demam?"  # di-strip
    with sf() as db:
        msgs = db.scalars(select(ChatMessage).order_by(ChatMessage.created_at)).all()
        assert [m.role for m in msgs] == ["user", "assistant"]
        chat = db.scalars(select(ChatSession)).one()
        assert chat.title == "apa itu demam?"
        trace = db.scalars(select(LLMTrace)).one()
        assert trace.model_id == "fake-model" and trace.error is None
        assert trace.timings_ms["retrieve_ms"] == 2
        # Isi chat tidak ikut tersimpan di trace.
        assert "Halo" not in json.dumps(trace.timings_ms)


def test_lanjut_sesi_membawa_riwayat_dan_prompt_aktif(env):
    client, pipeline, sf = env()
    with sf() as db:
        db.add(PromptVersion(name="system", content="PROMPT-DB", is_active=True))
        db.commit()
    sid = client.post("/api/chat", json={"message": "satu"}).json()["session_id"]
    client.post("/api/chat", json={"session_id": sid, "message": "dua"})
    second = pipeline.calls[1]
    assert [(m.role, m.content) for m in second["history"]] == [
        ("user", "satu"),
        ("assistant", "Halo dunia"),
    ]
    assert second["prompt"] == "PROMPT-DB"
    msgs = client.get(f"/api/sessions/{sid}/messages").json()
    assert [m["role"] for m in msgs] == ["user", "assistant", "user", "assistant"]
    assert len(client.get("/api/sessions").json()) == 1


def test_sesi_orang_lain_tidak_bisa_diakses(env):
    a, _, _ = env()
    sid = a.post("/api/chat", json={"message": "rahasia"}).json()["session_id"]
    b = TestClient(main.app)
    assert b.post("/api/chat", json={"session_id": sid, "message": "x"}).status_code == 404
    assert b.get(f"/api/sessions/{sid}/messages").status_code == 404
    assert b.delete(f"/api/sessions/{sid}").status_code == 404
    assert b.get("/api/sessions").json() == []
    assert a.get(f"/api/sessions/{sid}/messages").status_code == 200


def test_cookie_palsu_tidak_membuat_pengunjung_dengan_id_pilihan_klien(env):
    client, _, sf = env()
    forged = str(uuid.uuid4())
    client.cookies.set("hb_visitor", forged)
    r = client.post("/api/chat", json={"message": "halo"})
    assert r.status_code == 200
    with sf() as db:
        ids = {str(v) for v in db.scalars(select(Visitor.id))}
    assert forged not in ids and len(ids) == 1
    assert forged not in r.headers["set-cookie"]


def test_get_tanpa_cookie_tidak_membuat_baris(env):
    client, _, sf = env()
    assert client.get("/api/sessions").json() == []
    limits = client.get("/api/limits").json()
    assert limits["remaining"] == 5 and limits["used"] == 0
    assert "set-cookie" not in client.get("/api/sessions").headers
    with sf() as db:
        assert db.scalar(select(func.count()).select_from(Visitor)) == 0


def test_kuota_harian_habis_429_dengan_retry_after(env):
    client, _, _ = env(visitor_daily_limit=2, messages_per_minute=100)
    for _ in range(2):
        assert client.post("/api/chat", json={"message": "x"}).status_code == 200
    r = client.post("/api/chat", json={"message": "x"})
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "quota_exceeded"
    assert int(r.headers["retry-after"]) >= 1
    assert client.get("/api/limits").json()["remaining"] == 0


def test_rate_limit_per_menit(env):
    client, _, _ = env(messages_per_minute=2)
    assert client.post("/api/chat", json={"message": "x"}).status_code == 200
    assert client.post("/api/chat", json={"message": "x"}).status_code == 200
    r = client.post("/api/chat", json={"message": "x"})
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    assert "retry-after" in r.headers


def test_pembuatan_pengunjung_dibatasi_per_ip(env):
    client, _, sf = env(new_visitors_per_hour_per_ip=2)
    for _ in range(2):
        assert TestClient(main.app).post("/api/chat", json={"message": "x"}).status_code == 200
    r = TestClient(main.app).post("/api/chat", json={"message": "x"})
    assert r.status_code == 429 and r.json()["error"]["code"] == "too_many_visitors"
    with sf() as db:
        assert db.scalar(select(func.count()).select_from(Visitor)) == 2


@pytest.mark.parametrize("message", ["", "   ", "x" * 1001])
def test_pesan_tidak_valid_422(env, message):
    client, pipeline, _ = env()
    assert client.post("/api/chat", json={"message": message}).status_code == 422
    assert pipeline.calls == []


def test_llm_gagal_mengembalikan_kuota_dan_membuang_sesi_baru(env):
    client, pipeline, sf = env()
    pipeline.error = ProviderUnavailableError("down")
    r = client.post("/api/chat", json={"message": "x"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "llm_unavailable"
    assert client.get("/api/limits").json()["remaining"] == 5
    assert client.get("/api/sessions").json() == []
    with sf() as db:
        trace = db.scalars(select(LLMTrace)).one()
        assert trace.error == "ProviderUnavailableError"
        assert db.scalar(select(func.count()).select_from(ChatMessage)) == 0


def test_stream_urutan_event_dan_penyimpanan(env):
    client, _, sf = env()
    r = client.post("/api/chat/stream", json={"message": "halo"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/event-stream")
    assert "hb_visitor=" in r.headers["set-cookie"]
    events = _events(r.text)
    assert [e for e, _ in events] == ["session", "delta", "delta", "done"]
    assert "".join(d["text"] for e, d in events if e == "delta") == "Halo dunia"
    done = events[-1][1]
    assert done["remaining"] == 4 and done["sources"] == ["https://x.test/a"]
    with sf() as db:
        assert db.scalar(select(func.count()).select_from(ChatMessage)) == 2


def test_stream_error_di_tengah_jalan_jadi_event_dan_kuota_kembali(env):
    client, pipeline, sf = env()
    pipeline.error = ProviderUnavailableError("putus")
    r = client.post("/api/chat/stream", json={"message": "halo"})
    assert r.status_code == 200
    events = _events(r.text)
    assert [e for e, _ in events] == ["session", "delta", "error"]
    assert events[-1][1]["code"] == "llm_unavailable"
    assert client.get("/api/limits").json()["remaining"] == 5


def test_stream_ditolak_sebagai_http_biasa_saat_kuota_habis(env):
    client, _, _ = env(visitor_daily_limit=1, messages_per_minute=100)
    assert client.post("/api/chat/stream", json={"message": "a"}).status_code == 200
    r = client.post("/api/chat/stream", json={"message": "b"})
    assert r.status_code == 429 and r.json()["error"]["code"] == "quota_exceeded"


def test_hapus_sesi_dan_hapus_semua_data(env):
    client, _, sf = env()
    sid = client.post("/api/chat", json={"message": "x"}).json()["session_id"]
    assert client.delete(f"/api/sessions/{sid}").status_code == 204
    assert client.get("/api/sessions").json() == []
    client.post("/api/chat", json={"message": "y"})
    assert client.delete("/api/me").status_code == 204
    with sf() as db:
        assert db.scalar(select(func.count()).select_from(Visitor)) == 0
        assert db.scalar(select(func.count()).select_from(ChatSession)) == 0
        assert db.scalar(select(func.count()).select_from(ChatMessage)) == 0


def test_batas_jumlah_sesi(env):
    client, _, _ = env(max_sessions_per_visitor=2, messages_per_minute=100)
    for _ in range(2):
        assert client.post("/api/chat", json={"message": "x"}).status_code == 200
    r = client.post("/api/chat", json={"message": "x"})
    assert r.status_code == 409 and r.json()["error"]["code"] == "session_limit"


def test_layanan_belum_siap_503():
    main.app.state.chat_service = None
    main.app.state.visitor_create_limiter = SlidingWindowLimiter(5, 3600)
    r = TestClient(main.app).post("/api/chat", json={"message": "x"})
    assert r.status_code == 503 and r.json()["error"]["code"] == "service_unavailable"
