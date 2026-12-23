# Author: Animesh Kumar Dubey
# The sandbox. Its services are made up, unless it is told to use a namespace of a cluster.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
RUN apt-get update && apt-get upgrade -y && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home --uid 10001 appuser \
    && mkdir /data && chown appuser /data && pip uninstall -y pip
COPY app ./app
USER 10001
EXPOSE 8092
HEALTHCHECK --interval=5s --timeout=4s --retries=20 \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://localhost:8092/health', timeout=3)"]
CMD ["uvicorn", "--factory", "app.main:create_app", "--host", "0.0.0.0", "--port", "8092", "--no-access-log"]
