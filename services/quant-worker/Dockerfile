FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
RUN pip install --no-cache-dir uv

COPY services/quant-api/pyproject.toml services/quant-api/uv.lock /app/services/quant-api/
WORKDIR /app/services/quant-api
RUN uv sync --frozen --no-dev

COPY sql/schema.sql /app/sql/schema.sql
COPY services/quant-api/app /app/services/quant-api/app
COPY services/quant-worker/worker /app/services/quant-worker/worker

ENV PYTHONPATH=/app/services/quant-api:/app/services/quant-worker
WORKDIR /app/services/quant-worker
CMD ["/app/services/quant-api/.venv/bin/python", "-m", "worker.main"]
