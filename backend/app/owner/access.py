"""Autentikasi pemilik lewat Cloudflare Access.

Cloudflare Access berdiri di depan path /owner dan /api/owner: pengunjung tanpa login
dialihkan ke halaman login (email OTP) dan tidak pernah sampai ke server ini. Request yang
lolos membawa JWT bertanda tangan di header `Cf-Access-Jwt-Assertion`.

Backend TIDAK mempercayai header itu begitu saja. Ia memeriksa:
  - tanda tangan RS256 dengan kunci publik dari https://<tim>.cloudflareaccess.com/cdn-cgi/access/certs
    (kunci berotasi; PyJWKClient mencocokkan `kid` dan mengambil ulang bila perlu),
  - `iss` = domain tim, `aud` = tag aplikasi Access kita, `exp`/`nbf`,
  - email di JWT ada di daftar OWNER_EMAILS (service token tidak punya email -> ditolak).

Jadi kalau aturan path di dashboard Cloudflare salah (jalur terbuka), hasilnya aman:
request tanpa JWT yang sah ditolak di sini. Dua lapis, tidak bergantung pada satu konfigurasi.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import jwt
import structlog
from fastapi import Depends, Request
from jwt import PyJWKClient, PyJWKClientConnectionError, PyJWKClientError

from app.chat.errors import ChatError
from app.core.config import Settings, get_settings

log = structlog.get_logger()

JWT_HEADER = "cf-access-jwt-assertion"
# Header ini selalu ada pada request yang lewat Cloudflare dan tidak bisa dihapus oleh klien.
_VIA_CLOUDFLARE_HEADERS = ("cf-ray", "cf-connecting-ip")


@dataclass(frozen=True, slots=True)
class OwnerContext:
    email: str


class AccessVerifier:
    """Memeriksa JWT Cloudflare Access dan mengembalikan email pemiliknya."""

    def __init__(
        self,
        team_domain: str,
        aud: str,
        allowed_emails: frozenset[str],
        *,
        key_resolver: Callable[[str], Any] | None = None,
    ) -> None:
        self._issuer = f"https://{team_domain}"
        self._aud = aud
        self._allowed = allowed_emails
        if key_resolver is None:
            client = PyJWKClient(
                f"https://{team_domain}/cdn-cgi/access/certs",
                cache_keys=True,
                lifespan=3600,
                timeout=5,
            )

            def key_resolver(token: str) -> Any:
                return client.get_signing_key_from_jwt(token).key

        self._resolve = key_resolver

    def verify(self, token: str) -> str:
        try:
            key = self._resolve(token)
            claims = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=self._aud,
                issuer=self._issuer,
                options={"require": ["exp", "iss", "aud"]},
                leeway=10,
            )
        except PyJWKClientConnectionError as exc:
            # Gagal mengambil kunci dari Cloudflare: bukan salah pengguna, bukan login salah.
            log.error("owner.certs_unreachable", error=type(exc).__name__)
            raise ChatError(
                "owner_auth_unavailable",
                "Verifikasi login sementara tidak tersedia. Coba lagi sebentar lagi.",
                status=503,
                retry_after_s=10,
            ) from exc
        except (jwt.PyJWTError, PyJWKClientError) as exc:
            log.warning("owner.jwt_invalid", error=type(exc).__name__)
            raise _login_required() from exc

        email = claims.get("email")
        if not isinstance(email, str) or not email:
            log.warning("owner.jwt_without_email")  # mis. service token
            raise _forbidden()
        email = email.strip().lower()
        if email not in self._allowed:
            log.warning("owner.email_not_allowed")
            raise _forbidden()
        return email


def _login_required() -> ChatError:
    return ChatError("owner_auth_required", "Login pemilik diperlukan.", status=401)


def _forbidden() -> ChatError:
    return ChatError("owner_forbidden", "Akun ini tidak diizinkan.", status=403)


def _disabled() -> ChatError:
    # 404, bukan 403: jangan mengiklankan bahwa jalur ini ada.
    return ChatError("not_found", "Tidak ditemukan.", status=404)


def _verifier(request: Request, settings: Settings) -> AccessVerifier | None:
    existing = getattr(request.app.state, "access_verifier", None)
    if existing is not None:
        return existing
    allowed = settings.owner_email_set
    if not (settings.cf_access_team_domain and settings.cf_access_aud and allowed):
        return None
    verifier = AccessVerifier(settings.cf_access_team_domain, settings.cf_access_aud, allowed)
    request.app.state.access_verifier = verifier  # disimpan agar cache kunci terpakai ulang
    return verifier


def require_owner(request: Request, settings: Settings = Depends(get_settings)) -> OwnerContext:
    """Dependency FastAPI: hanya pemilik yang lolos."""
    email: str | None = None

    dev_email = settings.owner_dev_email.strip().lower()
    via_cloudflare = any(request.headers.get(h) for h in _VIA_CLOUDFLARE_HEADERS)
    if dev_email and settings.app_env != "prod" and not via_cloudflare:
        # Pengembangan lokal tanpa Cloudflare. Tidak berlaku di prod, dan tidak berlaku untuk
        # request yang lewat Cloudflare (jaga-jaga bila APP_ENV lupa diisi prod).
        email = dev_email
    else:
        verifier = _verifier(request, settings)
        if verifier is None:
            raise _disabled()
        token = request.headers.get(JWT_HEADER, "").strip()
        if not token:
            raise _login_required()
        email = verifier.verify(token)

    structlog.contextvars.bind_contextvars(owner=True)
    return OwnerContext(email=email)
