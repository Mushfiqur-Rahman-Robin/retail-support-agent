# ---------------------------------------------------------------------------
# Retail Support Agent - multi stage image (ED-05, dockerfile-optimization skill)
# Stage 1 (builder): uv resolves the locked runtime requirements into a venv.
# Stage 2 (runtime): slim image, non-root user, no build tools.
# The seed data ships in the image (ED-06): the mock payments service runs
# data/seed/mock_payments.py unchanged.
# ---------------------------------------------------------------------------
FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

WORKDIR /build

COPY requirements.txt ./
RUN uv venv /opt/venv && uv pip install --python /opt/venv/bin/python -r requirements.txt

FROM python:3.13-slim-bookworm AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH"

# Non-root user (security-auditer skill)
RUN groupadd --system app && useradd --system --gid app --create-home appuser

COPY --from=builder /opt/venv /opt/venv
WORKDIR /srv/app

# Application source, pages, seed data, migrations
COPY src/ ./src/
COPY frontend/ ./frontend/
COPY data/seed/ ./data/seed/
COPY alembic.ini pyproject.toml ./

RUN chown -R appuser:app /srv/app

USER appuser

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=4).status == 200 else 1)"

CMD ["uvicorn", "src.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
