"""Verifikasi JWT Cloudflare Access (tanpa database dan tanpa jaringan).

Token ditandatangani dengan kunci RSA yang dibuat di test; kunci publiknya disuntikkan
lewat key_resolver sehingga tidak perlu menghubungi Cloudflare.
"""

import base64
import hashlib
import hmac
import json
import time

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt import PyJWKClientConnectionError

from app.chat.errors import ChatError
from app.owner.access import AccessVerifier

TEAM = "tim.cloudflareaccess.com"
AUD = "aud-tag-123"
ISS = f"https://{TEAM}"
ALLOWED = frozenset({"dava@example.com"})


@pytest.fixture(scope="module")
def key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="module")
def other_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _token(key, **overrides) -> str:
    now = int(time.time())
    claims = {
        "aud": [AUD],
        "iss": ISS,
        "email": "dava@example.com",
        "iat": now,
        "nbf": now,
        "exp": now + 600,
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k1"})


@pytest.fixture
def verifier(key):
    public = key.public_key()
    return AccessVerifier(TEAM, AUD, ALLOWED, key_resolver=lambda _token: public)


def _status(verifier, token) -> tuple[int, str]:
    with pytest.raises(ChatError) as info:
        verifier.verify(token)
    return info.value.status, info.value.code


def test_token_sah_mengembalikan_email(verifier, key):
    assert verifier.verify(_token(key)) == "dava@example.com"


def test_email_dibandingkan_tanpa_peduli_huruf_besar(verifier, key):
    assert verifier.verify(_token(key, email="  Dava@Example.COM ")) == "dava@example.com"


def test_audience_salah_ditolak(verifier, key):
    assert _status(verifier, _token(key, aud=["aplikasi-lain"])) == (401, "owner_auth_required")


def test_issuer_salah_ditolak(verifier, key):
    token = _token(key, iss="https://penyerang.cloudflareaccess.com")
    assert _status(verifier, token) == (401, "owner_auth_required")


def test_token_kedaluwarsa_ditolak(verifier, key):
    token = _token(key, exp=int(time.time()) - 3600)
    assert _status(verifier, token) == (401, "owner_auth_required")


def test_token_belum_berlaku_ditolak(verifier, key):
    now = int(time.time())
    assert _status(verifier, _token(key, nbf=now + 3600, exp=now + 7200)) == (
        401,
        "owner_auth_required",
    )


def test_tanda_tangan_dari_kunci_lain_ditolak(verifier, other_key):
    assert _status(verifier, _token(other_key)) == (401, "owner_auth_required")


def test_tanpa_exp_ditolak(verifier, key):
    assert _status(verifier, _token(key, exp=None)) == (401, "owner_auth_required")


def test_algoritma_none_ditolak(verifier):
    forged = jwt.encode(
        {"aud": [AUD], "iss": ISS, "email": "dava@example.com", "exp": int(time.time()) + 600},
        key=None,
        algorithm="none",
    )
    assert _status(verifier, forged) == (401, "owner_auth_required")


def test_hs256_dengan_kunci_publik_sebagai_rahasia_ditolak(verifier, key):
    # Serangan klasik "algorithm confusion": tanda tangan HMAC memakai kunci publik sebagai
    # rahasia. PyJWT menolak membuatnya, jadi token disusun manual.
    public_pem = key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    )

    def b64(raw: bytes) -> bytes:
        return base64.urlsafe_b64encode(raw).rstrip(b"=")

    claims = {"aud": [AUD], "iss": ISS, "email": "dava@example.com", "exp": int(time.time()) + 600}
    head = b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = b64(json.dumps(claims).encode())
    sig = b64(hmac.new(public_pem, head + b"." + body, hashlib.sha256).digest())
    forged = (head + b"." + body + b"." + sig).decode()
    assert _status(verifier, forged) == (401, "owner_auth_required")


def test_email_tidak_diizinkan_403(verifier, key):
    assert _status(verifier, _token(key, email="orang@lain.com")) == (403, "owner_forbidden")


def test_service_token_tanpa_email_403(verifier, key):
    token = _token(key, email=None, common_name="abc.access")
    assert _status(verifier, token) == (403, "owner_forbidden")


def test_sampah_bukan_jwt_401(verifier):
    assert _status(verifier, "bukan-jwt") == (401, "owner_auth_required")


def test_gagal_mengambil_kunci_cloudflare_503_bukan_401(key):
    def boom(_token: str):
        raise PyJWKClientConnectionError("tidak bisa terhubung")

    verifier = AccessVerifier(TEAM, AUD, ALLOWED, key_resolver=boom)
    assert _status(verifier, _token(key)) == (503, "owner_auth_unavailable")
