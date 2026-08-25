# syntax=docker/dockerfile:1

FROM node:22-bookworm-slim AS frontend-build

WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build


FROM python:3.12-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PAPER_PIPELINE_DATA_DIR=/app/data \
    PAPER_PIPELINE_INTERNAL_PORT=8012 \
    PAPER_PIPELINE_USE_PROXY=0

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY paper_web ./paper_web
COPY web_app.py ./
COPY generate_paper_metadata.py ./
COPY validate_pdfs.py ./
COPY manage_library_profile.py ./
COPY try_library_channel.py ./
COPY stp2_down_ipidea_multi.py ./
COPY --from=frontend-build /app/paper_web/static ./paper_web/static

RUN mkdir -p /app/data/uploads /app/data/pdfs /app/data/paper_metadata /app/data/exports \
    /app/data/failure_details /app/data/audit_reports /app/data/quarantine /app/data/staging

EXPOSE 8012

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:%s/' % os.environ.get('PAPER_PIPELINE_INTERNAL_PORT', '8012'), timeout=3).read(1)"

CMD ["sh", "-c", "python web_app.py --host 0.0.0.0 --port ${PAPER_PIPELINE_INTERNAL_PORT:-8012}"]
