"""AIOps Engine — Remediation API Router
Executes: rollback, pod restart, scale, quarantine, credential revocation.
All actions are logged, optionally dry-run, and limited by auto-attempt caps.
"""
import logging, uuid
from datetime import datetime
from typing import List
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, status
from app.models.incident import (
    RemediationRequest, RemediationResult, RemediationAction, RemediationStatus,
)

logger = logging.getLogger(__name__)
router = APIRouter()

_remediation_history: List[RemediationResult] = []
_attempt_counter: dict = {}   # service → count, capped to prevent loops


@router.post("/", response_model=RemediationResult, status_code=status.HTTP_202_ACCEPTED,
             summary="Execute an automated remediation action")
async def execute_remediation(
    payload: RemediationRequest,
    background_tasks: BackgroundTasks,
    request: Request,
):
    """
    Execute one of the available auto-remediation actions.
    Dry-run mode (payload.dry_run=true) performs all checks without touching the cluster.
    """
    request_id = str(uuid.uuid4())
    svc_key = f"{payload.target_namespace}/{payload.target_service}"

    # Cap automatic restarts — prevent infinite remediation loops
    _attempt_counter[svc_key] = _attempt_counter.get(svc_key, 0) + 1
    if _attempt_counter[svc_key] > 5 and payload.initiated_by == "aiops-engine":
        logger.warning(f"Remediation cap reached for {svc_key}. Escalating to on-call.")
        result = RemediationResult(
            request_id=request_id,
            action=payload.action,
            status=RemediationStatus.SKIPPED,
            message=f"Auto-remediation cap (5) reached for {svc_key}. Manual intervention required.",
            executed_at=datetime.utcnow(),
            duration_ms=0,
        )
        _remediation_history.append(result)
        return result

    background_tasks.add_task(_execute_action, request_id, payload, request)
    return RemediationResult(
        request_id=request_id,
        action=payload.action,
        status=RemediationStatus.PENDING,
        message=f"Remediation {payload.action.value} queued for {svc_key}",
        executed_at=datetime.utcnow(),
        duration_ms=0,
    )


@router.get("/history", response_model=List[RemediationResult],
            summary="Get remediation action history")
async def get_history(limit: int = 50):
    return sorted(_remediation_history, key=lambda x: x.executed_at, reverse=True)[:limit]


@router.post("/reset-counter/{namespace}/{service}",
             summary="Reset the auto-remediation attempt counter for a service")
async def reset_counter(namespace: str, service: str):
    key = f"{namespace}/{service}"
    old = _attempt_counter.pop(key, 0)
    return {"service": key, "previous_count": old, "reset_to": 0}


async def _execute_action(request_id: str, payload: RemediationRequest, request: Request):
    start = datetime.utcnow()
    k8s = request.app.state.k8s_client
    action = payload.action
    ns     = payload.target_namespace
    svc    = payload.target_service
    dry    = payload.dry_run
    affected = []
    result_status = RemediationStatus.SUCCESS
    message = ""

    try:
        logger.info(f"[{request_id}] Executing {action.value} on {ns}/{svc} (dry_run={dry})")

        if action == RemediationAction.ROLLBACK_DEPLOYMENT:
            result = await k8s.rollback_deployment(ns, svc, dry_run=dry)
            message = result.get("message", "")
            affected = [f"deployment/{svc}"]

        elif action == RemediationAction.RESTART_POD:
            pods = await k8s.list_pods(ns, f"app.kubernetes.io/name={svc}")
            crash_pods = sorted(pods, key=lambda p: p.get("restarts", 0), reverse=True)
            if crash_pods:
                result = await k8s.delete_pod(ns, crash_pods[0]["name"], dry_run=dry)
                message = result.get("message", "")
                affected = [f"pod/{crash_pods[0]['name']}"]
            else:
                message = "No pods found to restart"
                result_status = RemediationStatus.SKIPPED

        elif action == RemediationAction.SCALE_UP:
            target_replicas = payload.parameters.get("replicas", 5)
            result = await k8s.scale_deployment(ns, svc, target_replicas, dry_run=dry)
            message = result.get("message", "")
            affected = [f"deployment/{svc}"]

        elif action == RemediationAction.SCALE_DOWN:
            target_replicas = payload.parameters.get("replicas", 2)
            result = await k8s.scale_deployment(ns, svc, target_replicas, dry_run=dry)
            message = result.get("message", "")
            affected = [f"deployment/{svc}"]

        elif action == RemediationAction.QUARANTINE_POD:
            pod = payload.target_pod or (
                (await k8s.list_pods(ns, f"app.kubernetes.io/name={svc}") or [{}])[0].get("name")
            )
            if pod:
                result = await k8s.quarantine_pod(ns, pod, dry_run=dry)
                message = result.get("message", "")
                affected = [f"pod/{pod}"]
            else:
                message = "No target pod found for quarantine"
                result_status = RemediationStatus.SKIPPED

        elif action == RemediationAction.INCREASE_RESOURCE_LIMITS:
            # Patch deployment to increase memory limit by 50%
            new_memory = payload.parameters.get("memory_limit", "1Gi")
            new_cpu    = payload.parameters.get("cpu_limit", "1000m")
            patch = {
                "spec": {"template": {"spec": {"containers": [{
                    "name": svc,
                    "resources": {"limits": {"memory": new_memory, "cpu": new_cpu}}
                }]}}}
            }
            if not dry and k8s._apps_v1:
                k8s._apps_v1.patch_namespaced_deployment(name=svc, namespace=ns, body=patch)
            message = f"Resource limits updated: memory={new_memory}, cpu={new_cpu}"
            affected = [f"deployment/{svc}"]

        elif action == RemediationAction.NOTIFY_ONLY:
            message = f"Alert: {payload.parameters.get('alert_message', 'Manual review required for ' + svc)}"
            result_status = RemediationStatus.SUCCESS

        elif action == RemediationAction.MANUAL_INTERVENTION:
            message = "Auto-remediation halted. Paging on-call engineer."
            result_status = RemediationStatus.SKIPPED

        else:
            message = f"Unknown action: {action.value}"
            result_status = RemediationStatus.FAILED

    except Exception as e:
        logger.error(f"[{request_id}] Remediation failed: {e}", exc_info=True)
        message = str(e)
        result_status = RemediationStatus.FAILED

    duration_ms = int((datetime.utcnow() - start).total_seconds() * 1000)
    result = RemediationResult(
        request_id=request_id,
        action=action,
        status=result_status,
        message=message,
        executed_at=start,
        duration_ms=duration_ms,
        kubernetes_resources_affected=affected,
        rollback_available=(action == RemediationAction.ROLLBACK_DEPLOYMENT
                            and result_status == RemediationStatus.SUCCESS),
    )
    _remediation_history.append(result)
    logger.info(f"[{request_id}] Remediation {result_status.value}: {message}")
