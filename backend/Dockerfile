# Backend HealthBot (FastAPI + model embedding lokal). Konteks build: folder backend/.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/models

WORKDIR /app

# 1) PyTorch versi CPU saja (jauh lebih kecil daripada build CUDA bawaan PyPI; server ini
#    tidak memakai GPU untuk inferensi). Dipasang lebih dulu agar sentence-transformers
#    memakainya, bukan menarik versi CUDA.
RUN pip install torch --index-url https://download.pytorch.org/whl/cpu

# 2) Dependensi dari pyproject (+ extra `embed`). Hanya pyproject.toml yang disalin dulu,
#    supaya layer ini tidak dibangun ulang tiap kali kode aplikasi berubah.
COPY pyproject.toml ./
RUN python -c "import tomllib; p = tomllib.load(open('pyproject.toml','rb'))['project']; print('\n'.join(p['dependencies'] + p['optional-dependencies']['embed']))" > /tmp/requirements.txt \
    && pip install -r /tmp/requirements.txt

# 3) Kode aplikasi dan migrasi.
COPY alembic.ini ./
COPY app ./app
COPY migrations ./migrations
COPY docker-entrypoint.sh ./

# Bukan root. /models = cache model HuggingFace (di-mount sebagai volume agar tidak
# diunduh ulang ~1 GB tiap container dibuat ulang).
RUN useradd --uid 1000 --create-home appuser \
    && mkdir -p /models \
    && chmod +x /app/docker-entrypoint.sh \
    && chown -R appuser:appuser /app /models
USER appuser

ENTRYPOINT ["/app/docker-entrypoint.sh"]

EXPOSE 8000

# /health = proses hidup. Model dimuat saat start, beri waktu (start-period) di CPU lambat.
HEALTHCHECK --interval=30s --timeout=5s --start-period=180s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

# SATU worker: rate limit dan model embedding ada di memori proses.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
