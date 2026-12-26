"""Penjaga: setiap setting aplikasi harus diteruskan ke container backend di docker-compose.yml.

Compose tidak memakai `env_file`, jadi setting baru yang lupa ditambahkan ke daftar
`environment:` akan diam-diam diabaikan di produksi (aplikasi memakai default-nya).
"""

from pathlib import Path

import pytest
import yaml

from app.core.config import Settings

COMPOSE = Path(__file__).resolve().parents[2] / "docker-compose.yml"


@pytest.mark.skipif(not COMPOSE.exists(), reason="docker-compose.yml tidak ada (di luar repo)")
def test_semua_setting_diteruskan_ke_container():
    env = yaml.safe_load(COMPOSE.read_text())["services"]["backend"]["environment"]
    passed = set(env) if isinstance(env, dict) else {e.split("=")[0] for e in env}
    wajib = {name.upper() for name in Settings.model_fields}
    hilang = wajib - passed
    pesan = f"Tambahkan ke services.backend.environment di docker-compose.yml: {sorted(hilang)}"
    assert not hilang, pesan
