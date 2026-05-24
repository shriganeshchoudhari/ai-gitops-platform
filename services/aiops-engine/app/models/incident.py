"""
AIOps Engine — Domain Models
All request/response schemas for incidents, Falco events, K8s events,
Prometheus alerts, and remediation actions.
"""

from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field


# =============================================================================
# Enums
# =============================================================================

class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH     = "high"
    MEDIUM   = "medium"
    LOW      = "low"
    INFO     = "info"


class IncidentStatus(str, Enum):
    OPEN         = "open"
    INVESTIGATING= "investigating"
    REMEDIATING  = "remediating"
    RESOLVED     = "resolved"
    FALSE_POSITIVE = "false_positive"


class IncidentType(str, Enum):
    CRASH_LOOP         = "crash_loop"
    OOM_KILL           = "oom_kill"
    HIGH_ERROR_RATE    = "high_error_rate"
    HIGH_LATENCY       = "high_latency"
    SECURITY_EVENT     = "security_event"
    DEPLOYMENT_FAILURE = "deployment_failure"
    NODE_FAILURE       = "node_failure"
    RESOURCE_EXHAUSTION= "resource_exhaustion"
    SECRET_EXPOSURE    = "secret_exposure"
    UNKNOWN            = "unknown"


class RemediationAction(str, Enum):
    ROLLBACK_DEPLOYMENT    = "rollback_deployment"
    RESTART_POD            = "restart_pod"
    SCALE_UP               = "scale_up"
    SCALE_DOWN             = "scale_down"
    QUARANTINE_POD         = "quarantine_pod"
    INCREASE_RESOURCE_LIMITS = "increase_resource_limits"
    REVOKE_CREDENTIALS     = "revoke_credentials"
    NOTIFY_ONLY            = "notify_only"
    MANUAL_INTERVENTION    = "manual_intervention"


class RemediationStatus(str, Enum):
    PENDING    = "pending"
    RUNNING    = "running"
    SUCCESS    = "success"
    FAILED     = "failed"
    SKIPPED    = "skipped"


# =============================================================================
# Inbound Events
# =============================================================================

class FalcoAlert(BaseModel):
    """Falco runtime security alert schema (matches falcosidekick output)."""
    uuid:       str             = Field(..., description="Unique alert UUID")
    output:     str             = Field(..., description="Formatted Falco output string")
    priority:   str             = Field(..., description="CRITICAL|WARNING|NOTICE")
    rule:       str             = Field(..., description="Falco rule name that fired")
    source:     str             = Field(default="syscall")
    time:       datetime        = Field(default_factory=datetime.utcnow)
    output_fields: Dict[str, Any] = Field(default_factory=dict,
                                          description="Structured fields from the event")

    class Config:
        json_schema_extra = {
            "example": {
                "uuid": "abc123",
                "output": "CRITICAL Reverse Shell Detected (user=root pod=payment-service-xxx)",
                "priority": "CRITICAL",
                "rule": "Reverse Shell Detected",
                "output_fields": {
                    "container.name": "payment-service",
                    "k8s.ns.name": "payment-service",
                    "k8s.pod.name": "payment-service-7d9fb8c-xxxxx",
                    "fd.rip": "192.168.1.100",
                    "fd.rport": "4444",
                }
            }
        }


class PrometheusAlert(BaseModel):
    """Alertmanager webhook payload schema."""
    version:     str                  = "4"
    groupKey:    str                  = ""
    status:      str                  = Field(..., description="firing|resolved")
    receiver:    str                  = ""
    groupLabels: Dict[str, str]       = Field(default_factory=dict)
    commonLabels: Dict[str, str]      = Field(default_factory=dict)
    commonAnnotations: Dict[str, str] = Field(default_factory=dict)
    externalURL:  str                 = ""
    alerts: List[Dict[str, Any]]      = Field(default_factory=list)


class KubernetesEvent(BaseModel):
    """Structured Kubernetes event (from K8s API)."""
    namespace:   str
    name:        str
    reason:      str            = Field(..., description="e.g., BackOff, Killing, OOMKilling")
    message:     str
    involved_object_kind: str   = Field(..., description="Pod|Deployment|Node")
    involved_object_name: str
    event_type:  str            = Field(..., description="Normal|Warning")
    count:       int            = 1
    first_time:  Optional[datetime] = None
    last_time:   Optional[datetime] = None


class LogBatch(BaseModel):
    """Batch of logs for analysis (from Loki query or direct push)."""
    service:    str
    namespace:  str
    start_time: datetime
    end_time:   datetime
    logs:       List[str]       = Field(..., min_length=1)
    context:    Dict[str, Any]  = Field(default_factory=dict)


class MetricSnapshot(BaseModel):
    """Point-in-time metric snapshot for anomaly detection."""
    service:    str
    namespace:  str
    timestamp:  datetime
    metrics: Dict[str, float]   = Field(
        ...,
        description="metric_name → value, e.g. {'cpu_usage': 0.87, 'error_rate': 0.12}"
    )


# =============================================================================
# Incidents
# =============================================================================

class IncidentCreate(BaseModel):
    title:          str
    description:    str
    severity:       Severity
    incident_type:  IncidentType
    service:        str
    namespace:      str
    source_alerts:  List[str]   = Field(default_factory=list,
                                        description="List of source alert IDs/names")
    raw_context:    Dict[str, Any] = Field(default_factory=dict)


class RootCauseAnalysis(BaseModel):
    """AI-generated root cause analysis for an incident."""
    incident_id:        str
    summary:            str     = Field(..., description="1-2 sentence executive summary")
    root_cause:         str     = Field(..., description="Detailed root cause explanation")
    contributing_factors: List[str] = Field(default_factory=list)
    affected_services:  List[str] = Field(default_factory=list)
    timeline:           List[Dict[str, str]] = Field(default_factory=list)
    confidence_score:   float   = Field(..., ge=0.0, le=1.0)
    recommended_actions: List[str] = Field(default_factory=list)
    ai_model_used:      str     = ""
    analysis_duration_ms: int   = 0


class IncidentResponse(BaseModel):
    id:             str
    title:          str
    severity:       Severity
    status:         IncidentStatus
    incident_type:  IncidentType
    service:        str
    namespace:      str
    created_at:     datetime
    updated_at:     datetime
    rca:            Optional[RootCauseAnalysis]   = None
    remediations:   List[Dict[str, Any]]          = Field(default_factory=list)
    similar_past_incidents: List[str]             = Field(default_factory=list)


# =============================================================================
# Remediation
# =============================================================================

class RemediationRequest(BaseModel):
    incident_id:    str
    action:         RemediationAction
    target_service: str
    target_namespace: str
    target_pod:     Optional[str]    = None
    parameters:     Dict[str, Any]   = Field(default_factory=dict)
    dry_run:        bool             = False
    initiated_by:   str              = "aiops-engine"


class RemediationResult(BaseModel):
    request_id:     str
    action:         RemediationAction
    status:         RemediationStatus
    message:        str
    executed_at:    datetime
    duration_ms:    int
    kubernetes_resources_affected: List[str] = Field(default_factory=list)
    rollback_available: bool = False


# =============================================================================
# Analysis Requests
# =============================================================================

class LogAnalysisRequest(BaseModel):
    service:    str
    namespace:  str
    time_range_minutes: int = Field(default=30, ge=1, le=1440)
    max_lines:  int         = Field(default=500, ge=10, le=5000)
    context:    str         = ""


class AnomalyDetectionRequest(BaseModel):
    service:    str
    namespace:  str
    metrics:    Dict[str, float]
    window_minutes: int = Field(default=60, ge=5, le=360)


class CapacityForecastRequest(BaseModel):
    service:        str
    namespace:      str
    metric:         str = Field(default="cpu", description="cpu|memory|requests")
    forecast_hours: int = Field(default=24, ge=1, le=168)
