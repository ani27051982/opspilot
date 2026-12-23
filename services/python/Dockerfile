# Author: Animesh Kumar Dubey
# One image runs the agent service and, with another command, each worker (python -m app.worker telemetry).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home --uid 10001 appuser \
    && mkdir -p /data/lakehouse && chown -R appuser /data && pip uninstall -y pip
COPY app ./app
COPY models ./models
USER 10001
EXPOSE 8000
HEALTHCHECK --interval=5s --timeout=4s --retries=30 \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://localhost:8000/health', timeout=3)"]
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
