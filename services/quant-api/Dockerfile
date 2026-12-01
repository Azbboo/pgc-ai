FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv

COPY services/quant-api/pyproject.toml services/quant-api/uv.lock /app/services/quant-api/
WORKDIR /app/services/quant-api
RUN uv sync --frozen --no-dev

COPY sql/schema.sql /app/sql/schema.sql
COPY services/quant-api/alembic.ini /app/services/quant-api/alembic.ini
COPY services/quant-api/migrations /app/services/quant-api/migrations
COPY services/quant-api/app /app/services/quant-api/app

EXPOSE 8000
CMD ["uv", "run", "--no-sync", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
