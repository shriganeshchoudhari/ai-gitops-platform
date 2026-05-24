"""
AIOps Engine — AI Analyzer Service
LangChain-powered incident analysis, root cause determination,
threat classification, and remediation recommendation.
"""

import logging
import time
from typing import Any, Dict, List, Optional

from langchain_openai import ChatOpenAI
from langchain_community.callbacks import get_openai_callback
from langchain_core.prompts import ChatPromptTemplate, SystemMessagePromptTemplate, HumanMessagePromptTemplate
from langchain_core.output_parsers import PydanticOutputParser
from langchain_community.llms import Ollama

from app.core.config import settings
from app.models.incident import (
    FalcoAlert, RootCauseAnalysis, IncidentType,
    Severity, RemediationAction
)

logger = logging.getLogger(__name__)


# =============================================================================
# System Prompts — carefully engineered for accurate, actionable responses
# =============================================================================

SYSTEM_PROMPT_RCA = """You are an expert Site Reliability Engineer (SRE) and 
Kubernetes platform engineer with 15+ years of experience in production incident 
response. You have deep expertise in:
- Kubernetes internals, pod lifecycle, scheduler behavior
- Distributed systems failure modes
- Security incident response and forensics
- Microservices observability (metrics, logs, traces)
- Auto-remediation playbooks

When analyzing incidents, you:
1. First identify the IMMEDIATE symptom
2. Trace back to the ROOT CAUSE (not just symptoms)
3. Identify contributing factors
4. Assess blast radius
5. Recommend specific, actionable remediation steps

Always respond with factual, technical analysis. If you're uncertain, say so.
Avoid vague suggestions like "check logs" — be specific about WHAT to check.
"""

SYSTEM_PROMPT_THREAT = """You are a Kubernetes Security Engineer specializing in 
container security and threat detection. You analyze Falco runtime security alerts 
and classify threats using MITRE ATT&CK for Containers framework.

When analyzing security events:
1. Classify the attack technique (MITRE ATT&CK ID)
2. Assess severity and confidence
3. Determine if it's a false positive
4. Recommend immediate containment actions
5. Suggest forensic investigation steps

Be conservative with false-positive classifications — if in doubt, treat as real.
"""

SYSTEM_PROMPT_SUMMARY = """You are a technical writer who specializes in incident 
summaries for engineering and leadership audiences. Create clear, concise summaries 
that cover: what happened, why it happened, impact, and what was done to fix it.
Keep executive summaries to 2-3 sentences. Technical details in separate section.
"""


# =============================================================================
# AI Analyzer Service
# =============================================================================

class AIAnalyzerService:
    """
    Core AI service for incident analysis using LangChain.
    Supports OpenAI GPT-4 and local Ollama models.
    """

    def __init__(self):
        self._llm = None
        self._llm_initialized = False

    def _get_llm(self):
        """Lazy-initialize LLM to avoid startup latency."""
        if self._llm_initialized:
            return self._llm

        if settings.LLM_PROVIDER == "openai":
            self._llm = ChatOpenAI(
                model=settings.OPENAI_MODEL,
                temperature=settings.OPENAI_TEMPERATURE,
                max_tokens=settings.OPENAI_MAX_TOKENS,
                openai_api_key=settings.OPENAI_API_KEY,
                request_timeout=60,
            )
            logger.info(f"Using OpenAI: {settings.OPENAI_MODEL}")
        else:
            self._llm = Ollama(
                base_url=settings.OLLAMA_BASE_URL,
                model=settings.OLLAMA_MODEL,
                temperature=settings.OPENAI_TEMPERATURE,
            )
            logger.info(f"Using Ollama: {settings.OLLAMA_MODEL}")

        self._llm_initialized = True
        return self._llm

    # -----------------------------------------------------------------------
    # Root Cause Analysis
    # -----------------------------------------------------------------------
    async def analyze_incident(
        self,
        incident_type: IncidentType,
        service: str,
        namespace: str,
        logs: List[str],
        metrics: Dict[str, Any],
        k8s_events: List[Dict],
        alert_details: Dict[str, Any],
    ) -> RootCauseAnalysis:
        """
        Perform AI-driven root cause analysis for an incident.
        Correlates logs, metrics, and K8s events into a coherent diagnosis.
        """
        start_time = time.time()
        incident_id = f"{service}-{int(start_time)}"

        # Build structured context for the LLM
        context = self._build_incident_context(
            service=service,
            namespace=namespace,
            incident_type=incident_type,
            logs=logs,
            metrics=metrics,
            k8s_events=k8s_events,
            alert_details=alert_details,
        )

        prompt = ChatPromptTemplate.from_messages([
            SystemMessagePromptTemplate.from_template(SYSTEM_PROMPT_RCA),
            HumanMessagePromptTemplate.from_template(
                """Analyze this Kubernetes production incident and provide root cause analysis.

INCIDENT CONTEXT:
{context}

Respond in this exact JSON format:
{{
    "summary": "<1-2 sentence executive summary>",
    "root_cause": "<detailed root cause explanation>",
    "contributing_factors": ["<factor1>", "<factor2>"],
    "affected_services": ["<service1>"],
    "timeline": [
        {{"time": "<relative time>", "event": "<what happened>"}}
    ],
    "confidence_score": <0.0-1.0>,
    "recommended_actions": [
        "<specific action 1>",
        "<specific action 2>"
    ]
}}"""
            ),
        ])

        try:
            llm = self._get_llm()
            chain = prompt | llm
            response = await chain.ainvoke({"context": context})
            content = response.content if hasattr(response, "content") else str(response)

            # Parse structured response
            parsed = self._parse_rca_response(content)
            duration_ms = int((time.time() - start_time) * 1000)

            return RootCauseAnalysis(
                incident_id=incident_id,
                summary=parsed.get("summary", "Analysis unavailable"),
                root_cause=parsed.get("root_cause", ""),
                contributing_factors=parsed.get("contributing_factors", []),
                affected_services=parsed.get("affected_services", [service]),
                timeline=parsed.get("timeline", []),
                confidence_score=float(parsed.get("confidence_score", 0.7)),
                recommended_actions=parsed.get("recommended_actions", []),
                ai_model_used=settings.OPENAI_MODEL if settings.LLM_PROVIDER == "openai" else settings.OLLAMA_MODEL,
                analysis_duration_ms=duration_ms,
            )

        except Exception as e:
            logger.error(f"RCA analysis failed: {e}", exc_info=True)
            return RootCauseAnalysis(
                incident_id=incident_id,
                summary=f"AI analysis failed: {str(e)[:100]}. Manual review required.",
                root_cause="Analysis error — please review logs and metrics manually.",
                confidence_score=0.0,
                analysis_duration_ms=int((time.time() - start_time) * 1000),
            )

    # -----------------------------------------------------------------------
    # Security Threat Analysis
    # -----------------------------------------------------------------------
    async def analyze_security_threat(self, alert: FalcoAlert) -> Dict[str, Any]:
        """
        Classify Falco security alert using MITRE ATT&CK framework.
        Returns threat classification, false positive assessment, and response plan.
        """
        prompt = ChatPromptTemplate.from_messages([
            SystemMessagePromptTemplate.from_template(SYSTEM_PROMPT_THREAT),
            HumanMessagePromptTemplate.from_template(
                """Analyze this Falco runtime security alert:

ALERT RULE: {rule}
PRIORITY: {priority}
OUTPUT: {output}
FIELDS: {fields}

Respond in JSON:
{{
    "is_false_positive": <true|false>,
    "false_positive_reason": "<reason if false positive>",
    "mitre_technique": "<T1234.001>",
    "mitre_technique_name": "<technique name>",
    "attack_stage": "<Initial Access|Execution|Persistence|Privilege Escalation|Defense Evasion|Credential Access|Discovery|Lateral Movement|Collection|Exfiltration|Impact>",
    "threat_classification": "<reverse_shell|crypto_mining|privilege_escalation|data_exfiltration|reconnaissance|other>",
    "severity_assessment": "<critical|high|medium|low>",
    "immediate_actions": ["<action1>", "<action2>"],
    "investigation_steps": ["<step1>", "<step2>"],
    "containment_strategy": "<immediate containment recommendation>"
}}"""
            ),
        ])

        try:
            llm = self._get_llm()
            chain = prompt | llm
            response = await chain.ainvoke({
                "rule": alert.rule,
                "priority": alert.priority,
                "output": alert.output,
                "fields": str(alert.output_fields),
            })
            content = response.content if hasattr(response, "content") else str(response)
            return self._parse_json_response(content)

        except Exception as e:
            logger.error(f"Threat analysis failed: {e}")
            return {
                "is_false_positive": False,
                "severity_assessment": "high",
                "immediate_actions": ["Quarantine affected pod", "Notify security team"],
                "error": str(e),
            }

    # -----------------------------------------------------------------------
    # Log Summarization
    # -----------------------------------------------------------------------
    async def summarize_logs(
        self, service: str, logs: List[str], context: str = ""
    ) -> Dict[str, Any]:
        """
        Summarize application logs to surface errors, patterns, and anomalies.
        Reduces MTTR by giving on-call engineers a quick snapshot.
        """
        # Truncate logs to avoid token limits
        truncated_logs = logs[-200:] if len(logs) > 200 else logs
        log_text = "\n".join(truncated_logs)

        prompt = ChatPromptTemplate.from_messages([
            SystemMessagePromptTemplate.from_template(SYSTEM_PROMPT_SUMMARY),
            HumanMessagePromptTemplate.from_template(
                """Analyze these application logs from service '{service}':

CONTEXT: {context}

LOGS:
{logs}

Provide:
1. A 2-sentence summary of log patterns
2. Top 3 errors or warnings
3. Any anomalies or patterns suggesting a problem
4. Suggested investigation focus

Format as JSON:
{{
    "summary": "<2 sentence summary>",
    "top_errors": ["<error1>", "<error2>", "<error3>"],
    "anomalies": ["<anomaly1>"],
    "investigation_focus": "<specific recommendation>",
    "error_count": <integer>,
    "warning_count": <integer>
}}"""
            ),
        ])

        try:
            llm = self._get_llm()
            chain = prompt | llm
            response = await chain.ainvoke({
                "service": service,
                "context": context,
                "logs": log_text,
            })
            content = response.content if hasattr(response, "content") else str(response)
            return self._parse_json_response(content)
        except Exception as e:
            logger.error(f"Log summarization failed: {e}")
            return {"summary": f"Summarization failed: {e}", "error": True}

    # -----------------------------------------------------------------------
    # Remediation Recommendation
    # -----------------------------------------------------------------------
    async def recommend_remediation(
        self,
        incident_type: IncidentType,
        rca: RootCauseAnalysis,
        service: str,
        current_replicas: int,
    ) -> RemediationAction:
        """
        Given an RCA, recommend the most appropriate automated remediation action.
        This is deterministic-first with AI fallback for unknown patterns.
        """
        # Deterministic rules for common patterns
        deterministic_map = {
            IncidentType.CRASH_LOOP:          RemediationAction.ROLLBACK_DEPLOYMENT,
            IncidentType.OOM_KILL:            RemediationAction.INCREASE_RESOURCE_LIMITS,
            IncidentType.RESOURCE_EXHAUSTION: RemediationAction.SCALE_UP,
            IncidentType.SECRET_EXPOSURE:     RemediationAction.REVOKE_CREDENTIALS,
        }

        if incident_type in deterministic_map:
            action = deterministic_map[incident_type]
            logger.info(f"Deterministic remediation: {incident_type} → {action}")
            return action

        # Security events always quarantine first
        if incident_type == IncidentType.SECURITY_EVENT:
            return RemediationAction.QUARANTINE_POD

        # AI-driven decision for ambiguous cases
        prompt = ChatPromptTemplate.from_messages([
            SystemMessagePromptTemplate.from_template(SYSTEM_PROMPT_RCA),
            HumanMessagePromptTemplate.from_template(
                """Given this incident analysis, recommend ONE automated remediation action:

SERVICE: {service}
INCIDENT TYPE: {incident_type}
ROOT CAUSE: {root_cause}
CURRENT REPLICAS: {current_replicas}

Available actions:
- rollback_deployment: Roll back to previous Kubernetes deployment revision
- restart_pod: Delete and recreate specific failing pods
- scale_up: Increase replica count to handle load
- quarantine_pod: Isolate pod with NetworkPolicy (security incidents)
- increase_resource_limits: Patch deployment with higher CPU/memory limits
- notify_only: Alert humans, no automated action (complex issues)
- manual_intervention: Stop automation, page on-call immediately

Respond with ONLY the action name, nothing else."""
            ),
        ])

        try:
            llm = self._get_llm()
            chain = prompt | llm
            response = await chain.ainvoke({
                "service": service,
                "incident_type": incident_type.value,
                "root_cause": rca.root_cause,
                "current_replicas": current_replicas,
            })
            action_str = (response.content if hasattr(response, "content") else str(response)).strip().lower()
            return RemediationAction(action_str)
        except Exception:
            return RemediationAction.NOTIFY_ONLY

    # -----------------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------------
    def _build_incident_context(
        self,
        service: str,
        namespace: str,
        incident_type: IncidentType,
        logs: List[str],
        metrics: Dict[str, Any],
        k8s_events: List[Dict],
        alert_details: Dict[str, Any],
    ) -> str:
        """Build a structured context string for the LLM prompt."""
        recent_logs = logs[-50:] if len(logs) > 50 else logs

        return f"""
SERVICE: {service}
NAMESPACE: {namespace}
INCIDENT TYPE: {incident_type.value}

ALERT DETAILS:
{alert_details}

RECENT METRICS:
{metrics}

RECENT KUBERNETES EVENTS:
{k8s_events[:10]}

RECENT LOG LINES (last {len(recent_logs)}):
{chr(10).join(recent_logs)}
"""

    def _parse_rca_response(self, content: str) -> Dict[str, Any]:
        """Extract JSON from LLM response, handling markdown code blocks."""
        import json, re
        # Strip markdown code fences if present
        cleaned = re.sub(r"```(?:json)?\s*|\s*```", "", content).strip()
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            logger.warning("Could not parse RCA JSON response, returning empty")
            return {}

    def _parse_json_response(self, content: str) -> Dict[str, Any]:
        """Same as _parse_rca_response, generalized."""
        return self._parse_rca_response(content)
