"""Test API mode pemilik: autentikasi, pengaturan, prompt, dan chat tanpa kuota.

Pipeline palsu + Postgres sungguhan (butuh TEST_DATABASE_URL), seperti test_chat.py.
"""

import json
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app import main
from app.chat.service import ChatService
from app.core.config import Settings, get_settings
from app.core.ratelimit import SlidingWindowLimiter
from app.db.models import AppSetting, ChatSession
from app.db.session import get_db
from app.llm.router import LLMRouter
from app.llm.types import Delta
from app.owner.access import AccessVerifier
from app.owner.api import router as owner_router
from app.rag.types import RAGAnswer, RAGDone, RetrievedChunk

OWNER = "dava@example.com"
TEAM = "tim.cloudflareaccess.com"
AUD = "aud-tag"
LONG_PROMPT = "Kamu asisten kesehatan yang ringkas dan sopan. Jawab hanya dari konteks."


class FakePipeline:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def _result(self) -> RAGAnswer:
        chunk = RetrievedChunk(1, "isi", "https://x.test/a", "Judul", 0.9)
        return RAGAnswer(
            text="Halo dunia",
            sources=["https://x.test/a"],
            chunks=[chunk],
            standalone_question="q",
            model_id="model-a",
            timings_ms={"rewrite_ms": 1, "retrieve_ms": 2, "generate_ms": 3},
            prompt_tokens=10,
            completion_tokens=4,
        )

    async def answer(self, question, history=(), *, n_results=None, system_prompt=None):
        self.calls.append({"q": question, "prompt": system_prompt})
        return self._result()

    async def stream(self, question, history=(), *, n_results=None, system_prompt=None):
        self.calls.append({"q": question, "prompt": system_prompt})
        yield Delta("Halo ")
        yield Delta("dunia")
        yield RAGDone(self._result())


class FakeProvider:
    def __init__(self, model_id: str) -> None:
        self.model_id = model_id

    async def aclose(self) -> None:  # pragma: no cover
        return None


@pytest.fixture(scope="module")
def rsa_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _jwt(key, email: str = OWNER, **claims) -> str:
    now = int(time.time())
    payload = {"aud": [AUD], "iss": f"https://{TEAM}", "email": email, "exp": now + 600}
    payload.update(claims)
    return jwt.encode(payload, key, algorithm="RS256", headers={"kid": "k"})


@pytest.fixture
def env(pg_engine, session_factory, rsa_key):
    with pg_engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE visitors, chat_sessions, chat_messages, llm_traces, "
                "usage_counters, prompt_versions, app_settings CASCADE"
            )
        )

    def make(**overrides):
        params = {
            "visitor_daily_limit": 5,
            "global_daily_limit": 100,
            "owner_emails": OWNER,
            "cf_access_team_domain": TEAM,
            "cf_access_aud": AUD,
            **overrides,
        }
        settings = Settings(_env_file=None, **params)
        pipeline = FakePipeline()
        router = LLMRouter([FakeProvider("model-a"), FakeProvider("model-b")])
        main.app.state.chat_service = ChatService(
            pipeline, session_factory, settings, router=router
        )
        main.app.state.visitor_create_limiter = SlidingWindowLimiter(
            settings.new_visitors_per_hour_per_ip, 3600
        )
        public = rsa_key.public_key()
        main.app.state.access_verifier = AccessVerifier(
            TEAM, AUD, settings.owner_email_set, key_resolver=lambda _t: public
        )

        def _db():
            with session_factory() as s:
                yield s

        main.app.dependency_overrides[get_settings] = lambda: settings
        main.app.dependency_overrides[get_db] = _db
        return TestClient(main.app), pipeline, router, session_factory

    yield make
    main.app.dependency_overrides.clear()
    main.app.state.chat_service = None
    main.app.state.access_verifier = None


def _auth(rsa_key, email: str = OWNER) -> dict[str, str]:
    return {"Cf-Access-Jwt-Assertion": _jwt(rsa_key, email)}


def _events(body: str) -> list[tuple[str, dict]]:
    out = []
    for block in body.strip().split("\n\n"):
        lines = block.split("\n")
        out.append((lines[0].removeprefix("event: "), json.loads(lines[1].removeprefix("data: "))))
    return out


# ── autentikasi ─────────────────────────────────────────────────────────────────


def test_tanpa_login_401(env):
    client, *_ = env()
    for path in ("/api/owner/me", "/api/owner/overview", "/api/owner/prompts", "/api/owner/traces"):
        r = client.get(path)
        assert r.status_code == 401, path
        assert r.json()["error"]["code"] == "owner_auth_required"


def test_cookie_pengunjung_tidak_memberi_akses_pemilik(env):
    client, *_ = env()
    assert client.post("/api/chat", json={"message": "halo"}).status_code == 200  # cookie terpasang
    assert client.get("/api/owner/me").status_code == 401


def test_semua_jalur_pemilik_dijaga(env):
    client, *_ = env()
    # Dibaca dari objek router (bukan main.app.routes) supaya jalur baru otomatis ikut diuji.
    guarded = [r for r in owner_router.routes if r.path.startswith("/api/owner")]
    assert len(guarded) >= 10
    for route in guarded:
        for method in route.methods - {"HEAD", "OPTIONS"}:
            path = route.path.replace("{session_id}", "00000000-0000-0000-0000-000000000000")
            path = path.replace("{prompt_id}", "1")
            r = client.request(method, path, json={})
            assert r.status_code == 401, f"{method} {route.path} tidak dijaga ({r.status_code})"


def test_mode_pemilik_nonaktif_bila_belum_dikonfigurasi_404(env):
    client, *_ = env(owner_emails="", cf_access_aud="")
    main.app.state.access_verifier = None  # tanpa verifier suntikan
    r = client.get("/api/owner/me", headers={"Cf-Access-Jwt-Assertion": "x"})
    assert r.status_code == 404


def test_jwt_sah_lolos(env, rsa_key):
    client, *_ = env()
    r = client.get("/api/owner/me", headers=_auth(rsa_key))
    assert r.status_code == 200
    assert r.json() == {"email": OWNER}


def test_email_lain_403(env, rsa_key):
    client, *_ = env()
    r = client.get("/api/owner/me", headers=_auth(rsa_key, "orang@lain.com"))
    assert r.status_code == 403


def test_jwt_audience_salah_401(env, rsa_key):
    client, *_ = env()
    token = _jwt(rsa_key, aud=["lain"])
    r = client.get("/api/owner/me", headers={"Cf-Access-Jwt-Assertion": token})
    assert r.status_code == 401


def test_header_email_cloudflare_tidak_dipercaya(env):
    client, *_ = env()
    r = client.get("/api/owner/me", headers={"Cf-Access-Authenticated-User-Email": OWNER})
    assert r.status_code == 401


def test_dev_bypass_hanya_di_luar_prod_dan_di_luar_cloudflare(env, rsa_key):
    client, *_ = env(owner_dev_email=OWNER, app_env="dev")
    assert client.get("/api/owner/me").json() == {"email": OWNER}
    # Lewat Cloudflare (ada cf-ray): bypass tidak berlaku, JWT diwajibkan.
    assert client.get("/api/owner/me", headers={"cf-ray": "abc"}).status_code == 401
    assert client.get("/api/owner/me", headers={"cf-connecting-ip": "1.2.3.4"}).status_code == 401
    # Di prod: bypass diabaikan sepenuhnya.
    client, *_ = env(owner_dev_email=OWNER, app_env="prod")
    assert client.get("/api/owner/me").status_code == 401


# ── batas demo ──────────────────────────────────────────────────────────────────


def test_ubah_batas_demo_berlaku_seketika_dan_tersimpan(env, rsa_key):
    client, _pipeline, _router, sf = env()
    h = _auth(rsa_key)
    r = client.get("/api/owner/overview", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["limits"]["visitor_daily_limit"] == 5 and body["service_ready"] is True

    new = {**body["limits"], "visitor_daily_limit": 1}
    assert client.put("/api/owner/settings/demo-limits", json=new, headers=h).status_code == 200

    visitor = TestClient(main.app)
    assert visitor.post("/api/chat", json={"message": "satu"}).status_code == 200
    r2 = visitor.post("/api/chat", json={"message": "dua"})
    assert r2.status_code == 429 and r2.json()["error"]["code"] == "quota_exceeded"
    assert visitor.get("/api/limits").json()["daily_limit"] == 1

    with sf() as db:
        saved = db.scalar(select(AppSetting.value).where(AppSetting.key == "demo_limits"))
        by = db.scalar(select(AppSetting.updated_by).where(AppSetting.key == "demo_limits"))
    assert saved["visitor_daily_limit"] == 1 and by == OWNER

    # Reset: kembali ke nilai environment (5).
    r3 = client.delete("/api/owner/settings/demo-limits", headers=h)
    assert r3.json()["visitor_daily_limit"] == 5
    assert visitor.get("/api/limits").json()["daily_limit"] == 5


def test_batas_demo_tidak_valid_422(env, rsa_key):
    client, *_ = env()
    h = _auth(rsa_key)
    ok = client.get("/api/owner/overview", headers=h).json()["limits"]
    for bad in (
        {**ok, "visitor_daily_limit": -1},
        {**ok, "messages_per_minute": 0},
        {**ok, "global_daily_limit": 10**9},
        {**ok, "bidang_asing": 1},
    ):
        assert client.put("/api/owner/settings/demo-limits", json=bad, headers=h).status_code == 422


def test_saklar_darurat_kuota_nol_menutup_demo_tetapi_pemilik_tetap_bisa(env, rsa_key):
    client, *_ = env()
    h = _auth(rsa_key)
    limits = client.get("/api/owner/overview", headers=h).json()["limits"]
    client.put(
        "/api/owner/settings/demo-limits", json={**limits, "global_daily_limit": 0}, headers=h
    )
    visitor = TestClient(main.app)
    r = visitor.post("/api/chat", json={"message": "halo"})
    assert r.status_code == 429 and r.json()["error"]["code"] == "demo_capacity"
    assert (
        client.post("/api/owner/chat/stream", json={"message": "halo"}, headers=h).status_code
        == 200
    )


# ── model ───────────────────────────────────────────────────────────────────────


def test_urutan_dan_status_model(env, rsa_key):
    client, _p, router, sf = env()
    h = _auth(rsa_key)
    assert [
        m["model_id"] for m in client.get("/api/owner/overview", headers=h).json()["models"]
    ] == [
        "model-a",
        "model-b",
    ]
    body = {"models": [{"id": "model-b", "enabled": True}, {"id": "model-a", "enabled": False}]}
    r = client.put("/api/owner/settings/model-order", json=body, headers=h)
    assert r.status_code == 200
    assert [(m["model_id"], m["enabled"]) for m in r.json()] == [
        ("model-b", True),
        ("model-a", False),
    ]
    assert [m["model_id"] for m in router.snapshot()] == ["model-b", "model-a"]
    with sf() as db:
        saved = db.scalar(select(AppSetting.value).where(AppSetting.key == "model_order"))
    assert saved == body["models"]


def test_urutan_model_tidak_valid(env, rsa_key):
    client, *_ = env()
    h = _auth(rsa_key)
    url = "/api/owner/settings/model-order"
    unknown = {"models": [{"id": "hantu", "enabled": True}]}
    assert client.put(url, json=unknown, headers=h).status_code == 422
    all_off = {"models": [{"id": "model-a", "enabled": False}, {"id": "model-b", "enabled": False}]}
    assert client.put(url, json=all_off, headers=h).status_code == 422
    dup = {"models": [{"id": "model-a", "enabled": True}, {"id": "model-a", "enabled": True}]}
    assert client.put(url, json=dup, headers=h).status_code == 422
    assert client.put(url, json={"models": []}, headers=h).status_code == 422


# ── prompt ──────────────────────────────────────────────────────────────────────


def test_siklus_versi_prompt_dan_dipakai_chat(env, rsa_key):
    client, pipeline, *_ = env()
    h = _auth(rsa_key)
    visitor = TestClient(main.app)

    first = client.get("/api/owner/prompts", headers=h).json()
    assert first["versions"] == [] and "Asisten Kesehatan" in first["default"]
    visitor.post("/api/chat", json={"message": "satu"})
    assert pipeline.calls[-1]["prompt"] is None  # bawaan di kode

    v1 = client.post("/api/owner/prompts", json={"content": LONG_PROMPT}, headers=h)
    assert v1.status_code == 201 and v1.json()["is_active"] is False
    visitor.post("/api/chat", json={"message": "dua"})
    assert pipeline.calls[-1]["prompt"] is None  # dibuat tapi belum aktif

    v2 = client.post(
        "/api/owner/prompts",
        json={"content": LONG_PROMPT + " Versi dua.", "activate": True},
        headers=h,
    ).json()
    assert v2["is_active"] is True and v2["created_by"] == OWNER
    visitor.post("/api/chat", json={"message": "tiga"})
    assert pipeline.calls[-1]["prompt"].endswith("Versi dua.")

    # Aktifkan versi lama (rollback): hanya satu yang aktif.
    r = client.post(f"/api/owner/prompts/{v1.json()['id']}/activate", headers=h)
    assert r.status_code == 200
    versions = client.get("/api/owner/prompts", headers=h).json()["versions"]
    assert [v["is_active"] for v in versions].count(True) == 1
    visitor.post("/api/chat", json={"message": "empat"})
    assert pipeline.calls[-1]["prompt"] == LONG_PROMPT

    # Kembali ke bawaan.
    assert client.post("/api/owner/prompts/deactivate", headers=h).status_code == 204
    visitor.post("/api/chat", json={"message": "lima"})
    assert pipeline.calls[-1]["prompt"] is None


def test_prompt_tidak_valid_dan_id_tak_dikenal(env, rsa_key):
    client, *_ = env()
    h = _auth(rsa_key)
    assert (
        client.post("/api/owner/prompts", json={"content": "pendek"}, headers=h).status_code == 422
    )
    too_long = {"content": "x" * 20001}
    assert client.post("/api/owner/prompts", json=too_long, headers=h).status_code == 422
    r = client.post("/api/owner/prompts/9999/activate", headers=h)
    assert r.status_code == 404 and r.json()["error"]["code"] == "prompt_not_found"


# ── chat pemilik ────────────────────────────────────────────────────────────────


def test_chat_pemilik_tanpa_kuota_dan_sesi_atas_email(env, rsa_key):
    client, _p, _r, sf = env(visitor_daily_limit=1, messages_per_minute=100)
    h = _auth(rsa_key)
    session_id = None
    for i in range(4):  # lebih banyak dari kuota pengunjung (1)
        r = client.post(
            "/api/owner/chat/stream",
            json={"message": f"tanya {i}", "session_id": session_id},
            headers=h,
        )
        assert r.status_code == 200
        events = _events(r.text)
        assert [e for e, _ in events] == ["session", "delta", "delta", "done"]
        assert events[-1][1]["remaining"] is None
        session_id = events[0][1]["session_id"]

    listed = client.get("/api/owner/sessions", headers=h).json()
    assert [s["id"] for s in listed] == [session_id]
    assert len(client.get(f"/api/owner/sessions/{session_id}/messages", headers=h).json()) == 8
    with sf() as db:
        row = db.scalar(select(ChatSession).where(ChatSession.id == session_id))
    assert row.owner_email == OWNER and row.visitor_id is None
    # Tidak ada hitungan kuota untuk pemilik.
    with sf() as db:
        assert db.execute(text("SELECT count(*) FROM usage_counters")).scalar() == 0


def test_sesi_pemilik_dan_pengunjung_saling_tertutup(env, rsa_key):
    client, *_ = env()
    h = _auth(rsa_key)
    owner_sid = _events(
        client.post("/api/owner/chat/stream", json={"message": "rahasia pemilik"}, headers=h).text
    )[0][1]["session_id"]

    visitor = TestClient(main.app)
    visitor_sid = visitor.post("/api/chat", json={"message": "halo"}).json()["session_id"]

    # Pengunjung tidak bisa membaca/mengirim ke sesi pemilik.
    assert visitor.get(f"/api/sessions/{owner_sid}/messages").status_code == 404
    r = visitor.post("/api/chat", json={"message": "x", "session_id": owner_sid})
    assert r.status_code == 404
    assert visitor.delete(f"/api/sessions/{owner_sid}").status_code == 404
    # Pemilik tidak melihat sesi pengunjung lewat jalur pemilik.
    assert client.get(f"/api/owner/sessions/{visitor_sid}/messages", headers=h).status_code == 404
    assert all(s["id"] != visitor_sid for s in client.get("/api/owner/sessions", headers=h).json())
    # Hapus sesi pemilik.
    assert client.delete(f"/api/owner/sessions/{owner_sid}", headers=h).status_code == 204
    assert client.get("/api/owner/sessions", headers=h).json() == []


def test_trace_dan_ringkasan_setelah_chat(env, rsa_key):
    client, *_ = env()
    h = _auth(rsa_key)
    visitor = TestClient(main.app)
    visitor.post("/api/chat", json={"message": "halo"})
    rows = client.get("/api/owner/traces?limit=10", headers=h).json()
    assert len(rows) == 1 and rows[0]["model_id"] == "model-a"
    assert rows[0]["prompt_tokens"] == 10 and rows[0]["completion_tokens"] == 4
    ov = client.get("/api/owner/overview", headers=h).json()
    assert ov["usage_today"] == {"messages": 1, "active_visitors": 1}
    t = ov["traces"]
    assert t["answered"] == 1 and t["errors"] == 0 and t["avg_latency_ms"] == 6
    assert t["by_model"][0]["model_id"] == "model-a" and t["by_model"][0]["prompt_tokens"] == 10
    assert client.get("/api/owner/traces?limit=0", headers=h).status_code == 422
