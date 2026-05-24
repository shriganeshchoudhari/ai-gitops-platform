"""
AIOps Engine — Application Configuration
All settings loaded from environment variables with sensible defaults.
"""

from functools import lru_cache
from typing import List
from pydantic import Field
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    # -------------------------------------------------------------------------
    # App
    # -------------------------------------------------------------------------
    APP_NAME: str = "AIOps Engine"
    APP_VERSION: str = "1.0.0"
    DEBUG: bool = False
    LOG_LEVEL: str = "INFO"

    # -------------------------------------------------------------------------
    # API
    # -------------------------------------------------------------------------
    API_V1_PREFIX: str = "/api/v1"
    ALLOWED_ORIGINS: List[str] = ["*"]

    # -------------------------------------------------------------------------
    # LLM Configuration (OpenAI or Ollama)
    # -------------------------------------------------------------------------
    LLM_PROVIDER: str = "openai"          # "openai" | "ollama"
    OPENAI_API_KEY: str = ""
    OPENAI_MODEL: str = "gpt-4o"
    OPENAI_MAX_TOKENS: int = 2000
    OPENAI_TEMPERATURE: float = 0.1       # Low temp for deterministic RCA

    OLLAMA_BASE_URL: str = "http://ollama.aiops.svc.cluster.local:11434"
    OLLAMA_MODEL: str = "llama3.1:8b"

    # -------------------------------------------------------------------------
    # Vector Store (ChromaDB)
    # -------------------------------------------------------------------------
    CHROMA_HOST: str = "chromadb.aiops.svc.cluster.local"
    CHROMA_PORT: int = 8000
    CHROMA_COLLECTION_INCIDENTS: str = "incidents"
    CHROMA_COLLECTION_RUNBOOKS: str = "runbooks"

    # -------------------------------------------------------------------------
    # Prometheus
    # -------------------------------------------------------------------------
    PROMETHEUS_URL: str = "http://prometheus-operated.monitoring.svc.cluster.local:9090"

    # -------------------------------------------------------------------------
    # Loki
    # -------------------------------------------------------------------------
    LOKI_URL: str = "http://loki.monitoring.svc.cluster.local:3100"

    # -------------------------------------------------------------------------
    # Kubernetes
    # -------------------------------------------------------------------------
    K8S_IN_CLUSTER: bool = True
    K8S_KUBECONFIG_PATH: str = ""
    K8S_NAMESPACE_FILTER: str = ""   # Empty = all namespaces

    # -------------------------------------------------------------------------
    # Remediation
    # -------------------------------------------------------------------------
    AUTO_REMEDIATION_ENABLED: bool = True
    REMEDIATION_DRY_RUN: bool = False
    MAX_AUTO_RESTART_ATTEMPTS: int = 3
    QUARANTINE_NAMESPACE: str = "quarantine"

    # -------------------------------------------------------------------------
    # Alertmanager Webhook
    # -------------------------------------------------------------------------
    ALERTMANAGER_URL: str = "http://alertmanager.monitoring.svc.cluster.local:9093"

    # -------------------------------------------------------------------------
    # Slack / PagerDuty notifications
    # -------------------------------------------------------------------------
    SLACK_WEBHOOK_URL: str = ""
    PAGERDUTY_ROUTING_KEY: str = ""
    NOTIFICATION_CHANNEL: str = "slack"   # "slack" | "pagerduty" | "both"

    # -------------------------------------------------------------------------
    # Anomaly Detection
    # -------------------------------------------------------------------------
    ANOMALY_MODEL_PATH: str = "/app/models"
    ANOMALY_THRESHOLD: float = 0.85       # Confidence threshold for anomalies
    METRIC_WINDOW_MINUTES: int = 60       # Look-back window for metric analysis

    # -------------------------------------------------------------------------
    # Redis (incident deduplication cache)
    # -------------------------------------------------------------------------
    REDIS_URL: str = "redis://redis.aiops.svc.cluster.local:6379"
    INCIDENT_DEDUP_TTL_SECONDS: int = 300

    class Config:
        env_file = ".env"
        case_sensitive = True


@lru_cache()
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
