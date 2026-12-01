FROM python:3.12-slim

WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends curl && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir uv

COPY sql/schema.sql /app/sql/schema.sql
COPY services/quant-api/pyproject.toml /app/services/quant-api/pyproject.toml
COPY services/quant-api/app /app/services/quant-api/app

WORKDIR /app/services/quant-api
RUN uv sync --no-dev

EXPOSE 8000
CMD ["uv", "run", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
