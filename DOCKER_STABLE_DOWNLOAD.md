# Stable Download Deployment Settings

Use these settings in `.env` when deploying with Docker. They match the current `docker-compose.yml` defaults.

```env
PAPER_PIPELINE_WORKERS=8
PAPER_PIPELINE_SCIHUB_MIRROR_LIMIT=5
PAPER_PIPELINE_DIRECT_GET_ATTEMPTS=2
PAPER_PIPELINE_SCIHUB_RETRY_BACKOFF=2
PAPER_PIPELINE_OPENALEX_WORKERS=4
PAPER_PIPELINE_HTTP_RETRIES=3
PAPER_PIPELINE_HTTP_BACKOFF_SECONDS=2
PAPER_PIPELINE_CONTACT_EMAIL=paper.pipeline@example.com
SEMANTIC_SCHOLAR_API_KEY=
PAPER_PIPELINE_LIBRARY_WORKERS=1
```

Behavior summary:

- Sci-Hub keeps the most recently successful mirror first, then continues through later mirrors on failure.
- Direct Sci-Hub GET retries only transient errors such as timeout, connection reset, 502/503/504, and TLS/SSL failures.
- OpenAlex/OA uses lower concurrency, honors `Retry-After`, and falls back to exponential backoff for `429/500/502/503/504` and transient network failures.
- Semantic Scholar adds `x-api-key` when `SEMANTIC_SCHOLAR_API_KEY` is configured.
- Failure reports include categories such as `rate_limit_429`, `no_pdf_link`, `not_pdf_html`, and `pdf_validation_broken`.
