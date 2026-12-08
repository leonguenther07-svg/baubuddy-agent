FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    BAUBUDDY_DATA_DIR=/app/storage

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install .
COPY data ./data

RUN useradd --create-home baubuddy && mkdir -p /app/storage && chown -R baubuddy /app
USER baubuddy

EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request;urllib.request.urlopen('http://localhost:8000/api/health')"
CMD ["uvicorn", "baubuddy.api.app:app", "--host", "0.0.0.0", "--port", "8000"]
