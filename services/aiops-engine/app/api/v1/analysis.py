"""AIOps Engine — Analysis API Router
Endpoints: log summarization, anomaly detection, capacity forecast, threat analysis.
"""
import logging
from datetime import datetime, timedelta
from fastapi import APIRouter, HTTPException, Request, status
from app.models.incident import (
    LogAnalysisRequest, AnomalyDetectionRequest, CapacityForecastRequest, FalcoAlert,
)
from app.services.ai_analyzer import AIAnalyzerService
from app.services.anomaly_detector import AnomalyDetectionService

logger = logging.getLogger(__name__)
router = APIRouter()


@router.post("/logs", summary="Summarize service logs with AI")
async def analyze_logs(payload: LogAnalysisRequest, request: Request):
    """
    Fetches logs from Loki for the given service/time window,
    then uses the LLM to surface errors, patterns, and anomalies.
    """
    k8s = request.app.state.k8s_client
    logs = []
    if k8s and k8s._initialized:
        pods = await k8s.list_pods(payload.namespace,
                                   f"app.kubernetes.io/name={payload.service}")
        for pod in pods[:3]:
            pod_logs = await k8s.get_pod_logs(
                payload.namespace, pod["name"],
                tail_lines=payload.max_lines // max(len(pods), 1),
                since_seconds=payload.time_range_minutes * 60,
            )
            logs.extend(pod_logs)

    if not logs:
        raise HTTPException(status_code=404,
                            detail=f"No logs found for {payload.service} in {payload.namespace}")

    analyzer = AIAnalyzerService()
    result = await analyzer.summarize_logs(payload.service, logs, payload.context)
    return {
        "service": payload.service,
        "namespace": payload.namespace,
        "log_lines_analyzed": len(logs),
        "time_range_minutes": payload.time_range_minutes,
        "analysis": result,
        "analyzed_at": datetime.utcnow().isoformat(),
    }


@router.post("/anomalies", summary="Run anomaly detection on service metrics")
async def detect_anomalies(payload: AnomalyDetectionRequest, request: Request):
    """
    Runs Isolation Forest + Z-score anomaly detection on the provided metrics
    against a historical baseline fetched from Prometheus.
    """
    detector: AnomalyDetectionService = request.app.state.anomaly_detector
    result = await detector.detect_anomalies(
        service=payload.service,
        namespace=payload.namespace,
        current_metrics=payload.metrics,
        window_minutes=payload.window_minutes,
    )
    return {
        "service": payload.service,
        "namespace": payload.namespace,
        "metrics_analyzed": list(payload.metrics.keys()),
        "result": result,
        "analyzed_at": datetime.utcnow().isoformat(),
    }


@router.post("/threats", summary="Analyze a Falco alert for threat classification")
async def analyze_threat(alert: FalcoAlert):
    """Classify a Falco security alert using MITRE ATT&CK for Containers."""
    analyzer = AIAnalyzerService()
    result = await analyzer.analyze_security_threat(alert)
    return {
        "alert_id": alert.uuid,
        "rule": alert.rule,
        "priority": alert.priority,
        "analysis": result,
        "analyzed_at": datetime.utcnow().isoformat(),
    }


@router.get("/similar-incidents", summary="Find past incidents similar to a description")
async def find_similar_incidents(query: str, service: str = "", limit: int = 5,
                                  request: Request = None):
    """Semantic search over past incidents stored in the vector database."""
    vs = request.app.state.vector_store
    if not vs:
        return {"similar": [], "message": "Vector store not available"}
    results = await vs.find_similar_incidents(
        query=query,
        n_results=limit,
        filter_service=service or None,
    )
    return {"query": query, "similar_incidents": results}


@router.get("/capacity-forecast/{namespace}/{service}",
            summary="AI capacity forecast for a service")
async def capacity_forecast(namespace: str, service: str, metric: str = "cpu",
                             forecast_hours: int = 24, request: Request = None):
    """
    Fetches historical metric data from Prometheus and uses trend analysis
    to forecast resource usage. Useful for proactive capacity planning.
    """
    detector: AnomalyDetectionService = request.app.state.anomaly_detector
    # Fetch historical data
    history = await detector._fetch_prometheus_history(
        service=service, namespace=namespace, window_minutes=360
    )
    if not history or len(history) < 10:
        return {"message": "Insufficient data for forecast", "data_points": len(history or [])}

    import numpy as np
    values = [h.get(f"{metric}_usage", h.get("cpu_usage", 0)) for h in history]
    x = np.arange(len(values))
    slope, intercept = np.polyfit(x, values, 1)

    forecast_points = forecast_hours * 12  # 5-min intervals
    future = [float(max(0, intercept + slope * (len(values) + i)))
              for i in range(forecast_points)]

    return {
        "service": service,
        "namespace": namespace,
        "metric": metric,
        "forecast_hours": forecast_hours,
        "current_value": round(float(values[-1]), 4),
        "forecast_peak": round(float(max(future)), 4),
        "forecast_trend": "increasing" if slope > 0 else "stable",
        "slope_per_interval": round(float(slope), 6),
        "recommendation": (
            f"Consider scaling up {service} — {metric} projected to reach "
            f"{max(future)*100:.1f}% in {forecast_hours}h"
            if slope > 0 and max(future) > 0.8 else "No scaling action required"
        ),
    }
