# One image for both the web app (uvicorn) and the MCP server (python -m sentineldb.server).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src:/app \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY config ./config
COPY src ./src
COPY api ./api
COPY frontend ./frontend
COPY sessions ./sessions
COPY scripts ./scripts

# Run as an unprivileged user; the audit log directory is a mounted volume.
RUN useradd --create-home --uid 10001 sentinel && mkdir -p /app/logs && chown -R sentinel /app/logs
USER sentinel

EXPOSE 8000 8001
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s CMD \
  python -c "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')" || exit 1
CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000"]
