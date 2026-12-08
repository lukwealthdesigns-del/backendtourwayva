# --- Tour-Wayva Backend — production container image ---
FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# System deps needed by psycopg2 / cryptography wheels, plus the
# Tesseract OCR binary (pytesseract is only a Python wrapper around it —
# see app/providers/extraction/local_provider.py).
RUN apt-get update \
    && apt-get install -y --no-install-recommends gcc libpq-dev curl tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Run as an unprivileged user: a bug in the app must not give an attacker root inside the container.
RUN useradd --system --uid 10001 --no-create-home app && chown -R app:app /app
USER app

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 CMD curl -fsS http://localhost:8000/health || exit 1

# Run Alembic migrations, then start the API. In production, prefer
# running migrations as a separate release-phase step instead of on
# every container boot.
# WEB_CONCURRENCY = number of worker processes (one process uses one CPU core; bcrypt and the AI calls benefit from more than one).
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers ${WEB_CONCURRENCY:-2}"]
