"""
AIOps Engine — Events Ingestion API
Receives: Falco security alerts, Prometheus Alertmanager webhooks, K8s events.
Each event is deduplicated, analyzed, and triggers incident creation if warranted.
"""

import logging
import uuid
from datetime import datetime
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from typing import Any, Dict

from app.models.incident import (
    FalcoAlert, PrometheusAlert, KubernetesEvent,
    IncidentType, Severity, IncidentCreate,
)
from app.services.ai_analyzer import AIAnalyzerService
from app.utils.dedup import DeduplicationService

logger = logging.getLogger(__name__)
router = APIRouter()


def get_analyzer(request: Request) -> AIAnalyzerService:
    if not hasattr(request.app.state, "_ai_analyzer"):
        request.app.state._ai_analyzer = AIAnalyzerService()
    return request.app.state._ai_analyzer


def get_dedup(request: Request) -> DeduplicationService:
    if not hasattr(request.app.state, "_dedup"):
        request.app.state._dedup = DeduplicationService()
    return request.app.state._dedup


# ---------------------------------------------------------------------------
# Falco Runtime Security Alerts
# ---------------------------------------------------------------------------
@router.post(
    "/falco",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Ingest Falco runtime security alert",
    description="Receives alerts from falcosidekick webhook output. "
                "Triggers AI threat analysis and potential auto-remediation.",
)
async def ingest_falco_alert(
    alert: FalcoAlert,
    background_tasks: BackgroundTasks,
    request: Request,
    analyzer: AIAnalyzerService = Depends(get_analyzer),
    dedup: DeduplicationService = Depends(get_dedup),
):
    logger.warning(
        "Falco alert received",
        extra={
            "rule": alert.rule,
            "priority": alert.priority,
            "output": alert.output[:200],
        }
    )

    # Deduplicate — same rule + pod within 5 minutes = ignore
    dedup_key = f"falco:{alert.rule}:{alert.output_fields.get('k8s.pod.name', 'unknown')}"
    if await dedup.is_duplicate(dedup_key):
        logger.debug(f"Duplicate Falco alert suppressed: {dedup_key}")
        return {"status": "deduplicated", "alert_id": alert.uuid}

    await dedup.mark_seen(dedup_key)

    # Process in background — don't block the webhook response
    background_tasks.add_task(
        _process_falco_alert,
        alert=alert,
        analyzer=analyzer,
        k8s_client=request.app.state.k8s_client,
    )

    return {
        "status": "accepted",
        "alert_id": alert.uuid,
        "message": "Alert queued for AI analysis",
    }


async def _process_falco_alert(alert: FalcoAlert, analyzer, k8s_client):
    """Background task: analyze Falco alert and trigger remediation."""
    try:
        namespace = alert.output_fields.get("k8s.ns.name", "unknown")
        pod_name  = alert.output_fields.get("k8s.pod.name", "unknown")

        # AI threat analysis
        threat = await analyzer.analyze_security_threat(alert)
        logger.warning(
            "Falco threat analysis complete",
            extra={
                "is_false_positive": threat.get("is_false_positive"),
                "mitre": threat.get("mitre_technique"),
                "severity": threat.get("severity_assessment"),
                "pod": pod_name,
                "namespace": namespace,
            }
        )

        if threat.get("is_false_positive"):
            logger.info(f"False positive: {threat.get('false_positive_reason')}")
            return

        # Auto-remediate critical threats
        if alert.priority == "CRITICAL" and not threat.get("is_false_positive"):
            logger.warning(f"CRITICAL threat — quarantining pod {namespace}/{pod_name}")
            if k8s_client and pod_name != "unknown":
                result = await k8s_client.quarantine_pod(namespace, pod_name)
                logger.warning(f"Quarantine result: {result}")

    except Exception as e:
        logger.error(f"Falco alert processing failed: {e}", exc_info=True)


# ---------------------------------------------------------------------------
# Prometheus Alertmanager Webhook
# ---------------------------------------------------------------------------
@router.post(
    "/prometheus",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Ingest Prometheus Alertmanager webhook",
)
async def ingest_prometheus_alert(
    alert: PrometheusAlert,
    background_tasks: BackgroundTasks,
    request: Request,
    dedup: DeduplicationService = Depends(get_dedup),
):
    firing_alerts = [a for a in alert.alerts if a.get("status") == "firing"]
    logger.info(f"Alertmanager webhook: {len(firing_alerts)} firing alerts")

    for a in firing_alerts:
        labels = a.get("labels", {})
        dedup_key = f"prometheus:{labels.get('alertname')}:{labels.get('namespace')}:{labels.get('pod', '')}"

        if await dedup.is_duplicate(dedup_key):
            continue
        await dedup.mark_seen(dedup_key)

        background_tasks.add_task(
            _process_prometheus_alert,
            alert_data=a,
            k8s_client=request.app.state.k8s_client,
            analyzer=AIAnalyzerService(),
        )

    return {"status": "accepted", "processed": len(firing_alerts)}


async def _process_prometheus_alert(alert_data: Dict, k8s_client, analyzer):
    """Correlate Prometheus alert with K8s state and determine remediation."""
    labels = alert_data.get("labels", {})
    alert_name = labels.get("alertname", "Unknown")
    namespace  = labels.get("namespace", "")
    service    = labels.get("service", namespace)

    logger.info(f"Processing Prometheus alert: {alert_name} in {namespace}")

    # Auto-remediation for known crash loop pattern
    if alert_name == "PodCrashLooping" and namespace and k8s_client:
        pods = await k8s_client.list_pods(namespace=namespace,
                                          label_selector=f"app.kubernetes.io/name={service}")
        crash_pods = [p for p in pods if p.get("restarts", 0) > 3]

        if crash_pods and service:
            logger.warning(f"Auto-rolling back {service} in {namespace} due to crash loop")
            result = await k8s_client.rollback_deployment(
                namespace=namespace,
                deployment_name=service,
                dry_run=False,
            )
            logger.info(f"Rollback result: {result}")


# ---------------------------------------------------------------------------
# Kubernetes Events
# ---------------------------------------------------------------------------
@router.post(
    "/kubernetes",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Ingest Kubernetes cluster event",
)
async def ingest_k8s_event(
    event: KubernetesEvent,
    background_tasks: BackgroundTasks,
    request: Request,
):
    logger.info(
        f"K8s event: {event.reason} — {event.involved_object_kind}/{event.involved_object_name}",
        extra={"namespace": event.namespace, "count": event.count},
    )

    if event.reason in ("OOMKilling", "BackOff", "Failed", "Killing"):
        background_tasks.add_task(
            _process_k8s_event,
            event=event,
            k8s_client=request.app.state.k8s_client,
        )

    return {"status": "accepted", "event_reason": event.reason}


async def _process_k8s_event(event: KubernetesEvent, k8s_client):
    """React to critical K8s events."""
    if event.reason == "OOMKilling":
        logger.warning(
            f"OOMKill in {event.namespace}/{event.involved_object_name} — "
            "consider increasing memory limits"
        )
