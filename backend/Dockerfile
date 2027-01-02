FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8000

RUN useradd --create-home --uid 1000 appuser
WORKDIR /app

# Railway and Render both build this service from the backend/ folder.
# The repo-root Dockerfile builds the same app from the repository root for Render.
COPY pyproject.toml ./pyproject.toml
COPY app ./app
COPY entrypoint.py ./entrypoint.py
RUN pip install .

RUN mkdir -p /app/data && chown -R appuser:appuser /app
USER appuser

# Render, Railway and Hugging Face set PORT. Bind 0.0.0.0 so the proxy reaches it.
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=25s --retries=3 \
    CMD ["python", "/app/entrypoint.py", "--check"]
# The entrypoint supervises uvicorn and restarts it if /api/health stops
# answering, so a stalled app recovers without a manual docker restart.
ENTRYPOINT ["python", "/app/entrypoint.py"]
