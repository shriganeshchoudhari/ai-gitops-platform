"""
AIOps Engine — Test Suite
Tests: AI analyzer, anomaly detection, event ingestion, remediation logic.
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from datetime import datetime

from app.models.incident import (
    FalcoAlert, IncidentType, Severity, RemediationAction,
)
from app.services.ai_analyzer import AIAnalyzerService
from app.services.anomaly_detector import AnomalyDetectionService
from app.utils.dedup import DeduplicationService


# =============================================================================
# AI Analyzer Tests
# =============================================================================
class TestAIAnalyzer:
    @pytest.mark.asyncio
    async def test_analyze_incident_returns_rca(self):
        analyzer = AIAnalyzerService()
        mock_llm = MagicMock()
        mock_response = MagicMock()
        mock_response.content = '''{
            "summary": "Payment service crash-looped due to OOM.",
            "root_cause": "Memory leak in request handler accumulating unbounded cache.",
            "contributing_factors": ["No memory limit set", "Cache eviction disabled"],
            "affected_services": ["payment-service"],
            "timeline": [{"time": "-10m", "event": "Memory usage reached 512Mi"}],
            "confidence_score": 0.87,
            "recommended_actions": ["Roll back to previous version", "Increase memory limit"]
        }'''
        mock_llm.ainvoke = AsyncMock(return_value=mock_response)
        analyzer._llm = mock_llm
        analyzer._llm_initialized = True

        rca = await analyzer.analyze_incident(
            incident_type=IncidentType.OOM_KILL,
            service="payment-service",
            namespace="payment-service",
            logs=["ERROR: Out of memory", "WARN: Cache size 512MB"],
            metrics={"memory_bytes": 536870912, "cpu_usage": 0.45},
            k8s_events=[{"reason": "OOMKilling", "message": "Killed"}],
            alert_details={"alertname": "PodOOMKilled"},
        )

        assert rca.summary == "Payment service crash-looped due to OOM."
        assert rca.confidence_score == pytest.approx(0.87)
        assert len(rca.recommended_actions) == 2
        assert "payment-service" in rca.affected_services

    @pytest.mark.asyncio
    async def test_analyze_security_threat_reverse_shell(self):
        analyzer = AIAnalyzerService()
        mock_llm = MagicMock()
        mock_response = MagicMock()
        mock_response.content = '''{
            "is_false_positive": false,
            "mitre_technique": "T1059.004",
            "mitre_technique_name": "Unix Shell",
            "attack_stage": "Execution",
            "threat_classification": "reverse_shell",
            "severity_assessment": "critical",
            "immediate_actions": ["Quarantine pod immediately", "Isolate namespace"],
            "investigation_steps": ["Review network connections", "Examine bash history"],
            "containment_strategy": "Apply deny-all NetworkPolicy to the pod"
        }'''
        mock_llm.ainvoke = AsyncMock(return_value=mock_response)
        analyzer._llm = mock_llm
        analyzer._llm_initialized = True

        alert = FalcoAlert(
            uuid="test-123",
            output="CRITICAL Reverse Shell Detected (pod=frontend-abc)",
            priority="CRITICAL",
            rule="Reverse Shell Detected",
            output_fields={"k8s.ns.name": "frontend", "k8s.pod.name": "frontend-abc",
                           "fd.rip": "1.2.3.4", "fd.rport": "4444"},
        )
        result = await analyzer.analyze_security_threat(alert)
        assert result["is_false_positive"] is False
        assert result["mitre_technique"] == "T1059.004"
        assert result["severity_assessment"] == "critical"

    @pytest.mark.asyncio
    async def test_recommend_remediation_crash_loop(self):
        analyzer = AIAnalyzerService()
        from app.models.incident import RootCauseAnalysis
        rca = RootCauseAnalysis(
            incident_id="test-1",
            summary="Crash loop due to config error",
            root_cause="Missing env var DATABASE_URL causes panic on startup",
            confidence_score=0.9,
        )
        action = await analyzer.recommend_remediation(
            incident_type=IncidentType.CRASH_LOOP,
            rca=rca,
            service="auth-service",
            current_replicas=3,
        )
        assert action == RemediationAction.ROLLBACK_DEPLOYMENT

    @pytest.mark.asyncio
    async def test_recommend_remediation_security_quarantine(self):
        analyzer = AIAnalyzerService()
        from app.models.incident import RootCauseAnalysis
        rca = RootCauseAnalysis(
            incident_id="sec-1", summary="Reverse shell", root_cause="...", confidence_score=0.95,
        )
        action = await analyzer.recommend_remediation(
            incident_type=IncidentType.SECURITY_EVENT,
            rca=rca, service="frontend", current_replicas=2,
        )
        assert action == RemediationAction.QUARANTINE_POD


# =============================================================================
# Anomaly Detection Tests
# =============================================================================
class TestAnomalyDetection:
    @pytest.mark.asyncio
    async def test_zscore_detects_spike(self):
        detector = AnomalyDetectionService()
        await detector.load_models()

        # Historical: normal CPU ~0.2
        historical = [{"cpu_usage": 0.18 + i * 0.002, "error_rate": 0.01}
                      for i in range(30)]
        # Current: CPU suddenly 0.95 — clear anomaly
        current = {"cpu_usage": 0.95, "error_rate": 0.01}

        result = await detector._zscore_detection(current, historical)
        assert result["is_anomaly"] is True
        assert any(m["metric"] == "cpu_usage" for m in result["anomalous_metrics"])

    @pytest.mark.asyncio
    async def test_zscore_normal_no_anomaly(self):
        detector = AnomalyDetectionService()
        await detector.load_models()

        historical = [{"cpu_usage": 0.2 + (i % 5) * 0.01} for i in range(30)]
        current = {"cpu_usage": 0.22}   # Completely normal

        result = await detector._zscore_detection(current, historical)
        assert result["is_anomaly"] is False

    def test_rate_of_change_memory_leak(self):
        detector = AnomalyDetectionService()
        # Simulate monotonically growing memory (leak pattern)
        historical = [{"memory_bytes": 100 * (1 + i * 0.1)} for i in range(20)]
        current = {"memory_bytes": 350}
        result = detector._rate_of_change_analysis(historical, current)
        assert result.get("trending_metric") is not None


# =============================================================================
# Deduplication Tests
# =============================================================================
class TestDeduplication:
    @pytest.mark.asyncio
    async def test_first_event_not_duplicate(self):
        dedup = DeduplicationService()
        assert not await dedup.is_duplicate("test:event:pod-123")

    @pytest.mark.asyncio
    async def test_second_event_is_duplicate(self):
        dedup = DeduplicationService()
        key = "test:falco:reverse-shell:pod-abc"
        await dedup.mark_seen(key, ttl_seconds=60)
        assert await dedup.is_duplicate(key)

    @pytest.mark.asyncio
    async def test_expired_event_not_duplicate(self):
        import time
        dedup = DeduplicationService()
        key = "test:expired:event"
        dedup._local_cache[key] = time.time() - 1  # Expired 1 second ago
        assert not await dedup.is_duplicate(key)
