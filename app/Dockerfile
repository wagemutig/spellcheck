FROM python:3.12-slim AS base
RUN apt-get update && apt-get install -y --no-install-recommends \
      tesseract-ocr tesseract-ocr-deu poppler-utils fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /tmp/
RUN pip install --no-cache-dir -r /tmp/requirements.txt
RUN useradd -r -u 10001 -m app && mkdir -p /data && chown app /data && chmod 700 /data
WORKDIR /app
COPY extract.py lt.py llm.py changelog.py store.py typo.py eta.py jobs.py main.py index.html VERSION CHANGELOG.md ./
USER app
ENV PYTHONDONTWRITEBYTECODE=1 OMP_THREAD_LIMIT=2
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s CMD python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/healthz')"
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--proxy-headers"]

FROM base AS test
USER root
RUN pip install --no-cache-dir pytest==8.3.4
COPY tests ./tests
USER app
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests"]
