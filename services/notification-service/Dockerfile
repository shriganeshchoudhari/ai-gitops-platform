# Notification Service Dockerfile — Python slim, non-root
FROM python:3.11-slim AS builder
WORKDIR /build
RUN pip install fastapi uvicorn httpx pydantic prometheus-client python-multipart
COPY src/ .

FROM python:3.11-slim AS runtime
ARG VERSION=1.0.0 BUILD_DATE GIT_COMMIT
LABEL org.opencontainers.image.title="Notification Service" \
      org.opencontainers.image.version="${VERSION}"
RUN groupadd -r notify --gid 10001 && useradd -r -g notify --uid 10001 notify
WORKDIR /app
RUN pip install --no-cache-dir fastapi uvicorn[standard] httpx pydantic \
    prometheus-client python-multipart
COPY src/ .
RUN chown -R notify:notify /app
USER notify
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import httpx; httpx.get('http://localhost:8000/health/live').raise_for_status()"
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
