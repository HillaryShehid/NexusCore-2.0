FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8000

RUN useradd --create-home --uid 1000 appuser
WORKDIR /app

COPY backend/pyproject.toml ./pyproject.toml
COPY backend/app ./app
COPY backend/entrypoint.py ./entrypoint.py
RUN pip install .

RUN mkdir -p /app/data && chown -R appuser:appuser /app
USER appuser

# Render provides PORT. Hugging Face Spaces expects 7860, so set PORT=7860 there.
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=5s --start-period=25s --retries=3 \
    CMD ["python", "/app/entrypoint.py", "--check"]
# The entrypoint supervises uvicorn and restarts it if /api/health stops
# answering, so a stalled app recovers without a manual docker restart.
ENTRYPOINT ["python", "/app/entrypoint.py"]
