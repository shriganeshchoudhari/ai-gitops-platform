"""
AIOps Engine — Health API Router
Provides liveness, readiness, and startup probes for Kubernetes.
"""

import logging
from datetime import datetime
from fastapi import APIRouter, Request, status
from pydantic import BaseModel
from typing import Dict, Any

logger = logging.getLogger(__name__)
router = APIRouter()


class HealthResponse(BaseModel):
    status: str
    timestamp: str
    version: str
    components: Dict[str, Any] = {}


@router.get("/health/live", response_model=HealthResponse,
            summary="Liveness probe — is the process alive?")
async def liveness():
    """Returns 200 if the process is running. Used by Kubernetes liveness probe."""
    return HealthResponse(
        status="alive",
        timestamp=datetime.utcnow().isoformat(),
        version="1.0.0",
    )


@router.get("/health/ready", response_model=HealthResponse,
            summary="Readiness probe — is the service ready to serve traffic?")
async def readiness(request: Request):
    """
    Checks all critical dependencies before reporting ready.
    Kubernetes will remove the pod from service endpoints if this returns non-200.
    """
    components: Dict[str, Any] = {}
    overall_status = "ready"

    # Check vector store connectivity
    try:
        vs = request.app.state.vector_store
        if vs and vs._client:
            components["vector_store"] = {"status": "ok"}
        else:
            components["vector_store"] = {"status": "degraded", "detail": "client not initialized"}
    except Exception as e:
        components["vector_store"] = {"status": "degraded", "detail": str(e)}

    # Check Kubernetes client
    try:
        k8s = request.app.state.k8s_client
        if k8s and k8s._initialized:
            components["kubernetes"] = {"status": "ok"}
        else:
            components["kubernetes"] = {"status": "degraded", "detail": "not initialized"}
            overall_status = "degraded"   # K8s is required for remediation
    except Exception as e:
        components["kubernetes"] = {"status": "error", "detail": str(e)}
        overall_status = "degraded"

    # Check anomaly detector
    try:
        ad = request.app.state.anomaly_detector
        components["anomaly_detector"] = {
            "status": "ok" if ad and ad._initialized else "degraded"
        }
    except Exception as e:
        components["anomaly_detector"] = {"status": "degraded", "detail": str(e)}

    http_status = status.HTTP_200_OK if overall_status == "ready" else status.HTTP_503_SERVICE_UNAVAILABLE

    from fastapi.responses import JSONResponse
    return JSONResponse(
        content=HealthResponse(
            status=overall_status,
            timestamp=datetime.utcnow().isoformat(),
            version="1.0.0",
            components=components,
        ).model_dump(),
        status_code=http_status,
    )


@router.get("/health/startup", summary="Startup probe")
async def startup():
    """Startup probe — allows the service extra time to initialize."""
    return {"status": "started", "timestamp": datetime.utcnow().isoformat()}
