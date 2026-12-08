FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    BAUBUDDY_DATA_DIR=/app/storage \
    BAUBUDDY_MODEL_CACHE_DIR=/opt/models

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install .

# Embedding-Modell schon beim Build laden – der Container startet dann ohne Download
RUN python -c "from fastembed import TextEmbedding; \
TextEmbedding('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2', cache_dir='/opt/models')"

COPY data ./data
RUN useradd --create-home baubuddy && mkdir -p /app/storage \
    && chown -R baubuddy /app /opt/models
USER baubuddy

# Hosting-Plattformen (Render, Railway, Fly.io …) geben den Port über $PORT vor
ENV PORT=8000
EXPOSE 8000
HEALTHCHECK CMD python -c "import os,urllib.request;urllib.request.urlopen(f'http://localhost:{os.environ[\"PORT\"]}/api/health')"
CMD ["sh", "-c", "uvicorn baubuddy.api.app:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
