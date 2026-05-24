"""AIOps Engine — Incidents API Router"""
import logging, uuid
from datetime import datetime
from typing import List, Optional
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, status
from app.models.incident import (
    IncidentCreate, IncidentResponse, IncidentStatus, IncidentType,
    Severity, RootCauseAnalysis,
)
from app.services.ai_analyzer import AIAnalyzerService

logger = logging.getLogger(__name__)
router = APIRouter()

# In-memory store — replace with PostgreSQL in production
_incidents: dict = {}


@router.post("/", status_code=status.HTTP_201_CREATED, response_model=IncidentResponse,
             summary="Create and analyze a new incident")
async def create_incident(
    payload: IncidentCreate,
    background_tasks: BackgroundTasks,
    request: Request,
):
    incident_id = str(uuid.uuid4())
    now = datetime.utcnow()
    incident = IncidentResponse(
        id=incident_id,
        title=payload.title,
        severity=payload.severity,
        status=IncidentStatus.INVESTIGATING,
        incident_type=payload.incident_type,
        service=payload.service,
        namespace=payload.namespace,
        created_at=now,
        updated_at=now,
    )
    _incidents[incident_id] = incident
    # Trigger AI analysis in background
    background_tasks.add_task(_run_rca, incident_id, payload, request)
    return incident


@router.get("/", response_model=List[IncidentResponse], summary="List all incidents")
async def list_incidents(
    status_filter: Optional[IncidentStatus] = None,
    severity: Optional[Severity] = None,
    limit: int = 50,
):
    items = list(_incidents.values())
    if status_filter:
        items = [i for i in items if i.status == status_filter]
    if severity:
        items = [i for i in items if i.severity == severity]
    return sorted(items, key=lambda x: x.created_at, reverse=True)[:limit]


@router.get("/{incident_id}", response_model=IncidentResponse, summary="Get incident by ID")
async def get_incident(incident_id: str):
    if incident_id not in _incidents:
        raise HTTPException(status_code=404, detail=f"Incident {incident_id} not found")
    return _incidents[incident_id]


@router.patch("/{incident_id}/resolve", response_model=IncidentResponse)
async def resolve_incident(incident_id: str):
    if incident_id not in _incidents:
        raise HTTPException(status_code=404, detail="Incident not found")
    _incidents[incident_id].status = IncidentStatus.RESOLVED
    _incidents[incident_id].updated_at = datetime.utcnow()
    return _incidents[incident_id]


async def _run_rca(incident_id: str, payload: IncidentCreate, request: Request):
    """Background task: fetch context and run AI root-cause analysis."""
    try:
        analyzer = AIAnalyzerService()
        k8s = request.app.state.k8s_client

        logs, events = [], []
        if k8s and k8s._initialized:
            pods = await k8s.list_pods(payload.namespace,
                                       f"app.kubernetes.io/name={payload.service}")
            if pods:
                logs = await k8s.get_pod_logs(payload.namespace, pods[0]["name"])
            events = await k8s.get_namespace_events(payload.namespace)

        rca = await analyzer.analyze_incident(
            incident_type=payload.incident_type,
            service=payload.service,
            namespace=payload.namespace,
            logs=logs,
            metrics=payload.raw_context.get("metrics", {}),
            k8s_events=events,
            alert_details=payload.raw_context,
        )

        if incident_id in _incidents:
            _incidents[incident_id].rca = rca
            _incidents[incident_id].status = IncidentStatus.REMEDIATING
            _incidents[incident_id].updated_at = datetime.utcnow()

        # Store in vector DB for future similarity search
        vs = request.app.state.vector_store
        if vs:
            await vs.store_incident(
                incident_id=incident_id,
                incident_text=f"{payload.title} {rca.root_cause}",
                metadata={"service": payload.service, "type": payload.incident_type.value,
                          "severity": payload.severity.value},
            )
    except Exception as e:
        logger.error(f"RCA failed for {incident_id}: {e}", exc_info=True)
