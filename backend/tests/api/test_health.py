from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app import main


def test_health_tidak_butuh_database():
    client = TestClient(main.app)
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_request_id_dibuat_jika_tidak_ada():
    client = TestClient(main.app)
    rid = client.get("/health").headers["x-request-id"]
    assert len(rid) == 32


def test_request_id_aman_dipakai_ulang():
    client = TestClient(main.app)
    response = client.get("/health", headers={"x-request-id": "abc12345-def"})
    assert response.headers["x-request-id"] == "abc12345-def"


def test_request_id_berbahaya_diganti():
    client = TestClient(main.app)
    response = client.get("/health", headers={"x-request-id": "x\nINJECT level=error"})
    assert response.headers["x-request-id"] != "x\nINJECT level=error"
    assert len(response.headers["x-request-id"]) == 32


def test_ready_503_jika_database_mati(monkeypatch):
    dead = create_engine(
        "postgresql+psycopg://u:p@127.0.0.1:1/db", connect_args={"connect_timeout": 1}
    )
    monkeypatch.setattr(main, "get_engine", lambda: dead)
    response = TestClient(main.app).get("/health/ready")
    assert response.status_code == 503
    assert response.json()["db"] == "down"
