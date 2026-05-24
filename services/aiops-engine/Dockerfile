# =============================================================================
# AIOps Engine Dockerfile — multi-stage, non-root, minimal attack surface
# =============================================================================

# ---- Builder stage ----
FROM python:3.11-slim AS builder

WORKDIR /build

# Install build dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential gcc libffi-dev && \
    rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --upgrade pip && \
    pip wheel --no-cache-dir --wheel-dir /build/wheels -r requirements.txt

# ---- Runtime stage ----
FROM python:3.11-slim AS runtime

ARG BUILD_DATE
ARG GIT_COMMIT
ARG VERSION=1.0.0

LABEL org.opencontainers.image.title="AIOps Engine" \
      org.opencontainers.image.description="AI-powered incident analysis and auto-remediation" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.created="${BUILD_DATE}" \
      org.opencontainers.image.revision="${GIT_COMMIT}" \
      org.opencontainers.image.vendor="AI GitOps Platform"

# Non-root user
RUN groupadd -r aiops --gid=10001 && \
    useradd -r -g aiops --uid=10001 --no-create-home aiops

WORKDIR /app

# Copy wheels from builder and install without compiling
COPY --from=builder /build/wheels /wheels
COPY requirements.txt .
RUN pip install --no-cache-dir --no-index --find-links=/wheels -r requirements.txt && \
    rm -rf /wheels requirements.txt

# Copy application source
COPY app/ ./app/

# Ensure non-root owns the app directory
RUN chown -R aiops:aiops /app

USER aiops

EXPOSE 8000

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONPATH=/app

HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD python -c "import httpx; httpx.get('http://localhost:8000/api/v1/health/live').raise_for_status()"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", \
     "--workers", "2", "--log-config", "/dev/null"]
