"""
AI-Driven GitOps Platform — AIOps Engine
FastAPI application providing AI-powered incident analysis,
root cause determination, and auto-remediation capabilities.
"""

from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from prometheus_fastapi_instrumentator import Instrumentator

from app.api.v1 import incidents, events, health, remediation, analysis
from app.core.config import settings
from app.core.logging import setup_logging
from app.services.vector_store import VectorStoreService
from app.services.anomaly_detector import AnomalyDetectionService
from app.core.kubernetes_client import KubernetesClientService

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan — startup and shutdown hooks."""
    # -------------------------------------------------------------------------
    # STARTUP
    # -------------------------------------------------------------------------
    setup_logging()
    logger.info("🚀 AIOps Engine starting up...")

    # Initialize vector store for incident memory
    app.state.vector_store = VectorStoreService()
    await app.state.vector_store.initialize()
    logger.info("✅ Vector store initialized")

    # Initialize anomaly detection models
    app.state.anomaly_detector = AnomalyDetectionService()
    await app.state.anomaly_detector.load_models()
    logger.info("✅ Anomaly detection models loaded")

    # Initialize Kubernetes client
    app.state.k8s_client = KubernetesClientService()
    await app.state.k8s_client.initialize()
    logger.info("✅ Kubernetes client initialized")

    logger.info("🎯 AIOps Engine ready to serve requests")

    yield

    # -------------------------------------------------------------------------
    # SHUTDOWN
    # -------------------------------------------------------------------------
    logger.info("⏹️ AIOps Engine shutting down...")
    await app.state.vector_store.close()
    await app.state.k8s_client.close()
    logger.info("✅ Clean shutdown complete")


# -----------------------------------------------------------------------------
# FastAPI Application
# -----------------------------------------------------------------------------
app = FastAPI(
    title="AIOps Engine",
    description="""
    AI-powered incident analysis and auto-remediation engine for the
    AI-Driven Secure GitOps Kubernetes Platform.

    ## Capabilities

    * **Incident Analysis** — Correlate alerts, logs, and metrics using LLM
    * **Root Cause Analysis** — AI-driven RCA with Kubernetes context
    * **Anomaly Detection** — ML-based anomaly detection on metrics
    * **Auto-Remediation** — Automated fixes for known failure patterns
    * **Event Ingestion** — Falco alerts, K8s events, Prometheus alerts
    * **Threat Analysis** — Security incident classification and response
    """,
    version="1.0.0",
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

# -----------------------------------------------------------------------------
# Middleware
# -----------------------------------------------------------------------------
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(GZipMiddleware, minimum_size=1000)

# -----------------------------------------------------------------------------
# Prometheus metrics instrumentation
# -----------------------------------------------------------------------------
Instrumentator(
    should_group_status_codes=False,
    should_ignore_untemplated=True,
    should_respect_env_var=True,
    should_instrument_requests_inprogress=True,
    excluded_handlers=[".*admin.*", "/metrics"],
    env_var_name="ENABLE_METRICS",
    inprogress_name="aiops_inprogress_requests",
    inprogress_labels=True,
).instrument(app).expose(app, include_in_schema=False, tags=["monitoring"])

# -----------------------------------------------------------------------------
# API Routers
# -----------------------------------------------------------------------------
app.include_router(health.router, prefix="/api/v1", tags=["health"])
app.include_router(events.router, prefix="/api/v1/events", tags=["events"])
app.include_router(incidents.router, prefix="/api/v1/incidents", tags=["incidents"])
app.include_router(analysis.router, prefix="/api/v1/analysis", tags=["analysis"])
app.include_router(remediation.router, prefix="/api/v1/remediation", tags=["remediation"])


@app.get("/", include_in_schema=False)
async def root():
    return {
        "service": "AIOps Engine",
        "version": "1.0.0",
        "status": "operational",
        "docs": "/docs",
    }
