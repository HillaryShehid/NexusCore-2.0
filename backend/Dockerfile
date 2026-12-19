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
RUN pip install .

RUN mkdir -p /app/data && chown -R appuser:appuser /app
USER appuser

# Render, Railway and Hugging Face set PORT. Bind 0.0.0.0 so the proxy reaches it.
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
