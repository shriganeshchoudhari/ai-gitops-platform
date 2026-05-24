"""
Notification Service — Python FastAPI
Channels: Email (SMTP), Slack webhook, PagerDuty, Generic webhook
Used by: AIOps Engine, CI/CD pipeline, alert manager
"""
import logging, os, smtplib
from email.message import EmailMessage
from typing import List, Optional
import httpx
from fastapi import FastAPI, BackgroundTasks, HTTPException
from pydantic import BaseModel, EmailStr
from prometheus_client import Counter, Histogram, generate_latest, CONTENT_TYPE_LATEST
from fastapi.responses import Response

logging.basicConfig(level=logging.INFO,
                    format='%(asctime)s %(levelname)s %(name)s %(message)s')
logger = logging.getLogger(__name__)

# ─── Config ──────────────────────────────────────────────────────────────────
SMTP_HOST     = os.getenv("SMTP_HOST", "smtp.example.com")
SMTP_PORT     = int(os.getenv("SMTP_PORT", "587"))
SMTP_USER     = os.getenv("SMTP_USER", "")
SMTP_PASSWORD = os.getenv("SMTP_PASSWORD", "")
SLACK_WEBHOOK = os.getenv("SLACK_WEBHOOK_URL", "")
FROM_EMAIL    = os.getenv("FROM_EMAIL", "platform@ai-gitops-platform.io")

# ─── Metrics ─────────────────────────────────────────────────────────────────
notifications_sent = Counter("notifications_sent_total",
                              "Total notifications sent", ["channel", "status"])
notification_latency = Histogram("notification_duration_seconds",
                                  "Notification send latency", ["channel"])

# ─── Models ──────────────────────────────────────────────────────────────────
class NotificationPayload(BaseModel):
    title: str
    message: str
    severity: str = "info"           # info | warning | critical
    service: Optional[str] = None
    namespace: Optional[str] = None
    channels: List[str] = ["slack"]  # slack | email | pagerduty | webhook
    recipients: List[str] = []       # email addresses or webhook URLs
    metadata: dict = {}

class NotificationResult(BaseModel):
    channels_attempted: List[str]
    channels_succeeded: List[str]
    channels_failed: List[str]
    message: str

# ─── App ─────────────────────────────────────────────────────────────────────
app = FastAPI(title="Notification Service", version="1.0.0")

@app.get("/health/live")
def liveness(): return {"status": "alive"}

@app.get("/health/ready")
def readiness(): return {"status": "ready"}

@app.get("/metrics")
def metrics(): return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

@app.post("/api/notifications/send", response_model=NotificationResult)
async def send_notification(payload: NotificationPayload, background_tasks: BackgroundTasks):
    background_tasks.add_task(_dispatch_notification, payload)
    return NotificationResult(
        channels_attempted=payload.channels,
        channels_succeeded=[], channels_failed=[],
        message="Notifications queued",
    )

@app.post("/api/notifications/alert")
async def send_alert(payload: NotificationPayload):
    """Synchronous endpoint for critical alerts that need immediate dispatch."""
    succeeded, failed = [], []
    for channel in payload.channels:
        ok = await _send_to_channel(channel, payload)
        (succeeded if ok else failed).append(channel)
    return NotificationResult(channels_attempted=payload.channels,
                               channels_succeeded=succeeded, channels_failed=failed,
                               message="Alert dispatched")

# ─── Dispatch Logic ──────────────────────────────────────────────────────────
async def _dispatch_notification(payload: NotificationPayload):
    for channel in payload.channels:
        await _send_to_channel(channel, payload)

async def _send_to_channel(channel: str, payload: NotificationPayload) -> bool:
    with notification_latency.labels(channel=channel).time():
        try:
            if channel == "slack":
                ok = await _send_slack(payload)
            elif channel == "email":
                ok = _send_email(payload)
            elif channel == "webhook":
                ok = await _send_webhook(payload)
            else:
                logger.warning(f"Unknown channel: {channel}")
                ok = False
            notifications_sent.labels(channel=channel, status="success" if ok else "failure").inc()
            return ok
        except Exception as e:
            logger.error(f"Channel {channel} failed: {e}")
            notifications_sent.labels(channel=channel, status="error").inc()
            return False

async def _send_slack(payload: NotificationPayload) -> bool:
    if not SLACK_WEBHOOK:
        logger.warning("SLACK_WEBHOOK_URL not configured")
        return False
    color = {"critical": "danger", "warning": "warning"}.get(payload.severity, "good")
    body = {
        "attachments": [{
            "color": color,
            "title": f"[{payload.severity.upper()}] {payload.title}",
            "text": payload.message,
            "fields": [
                {"title": "Service",   "value": payload.service or "N/A",   "short": True},
                {"title": "Namespace", "value": payload.namespace or "N/A", "short": True},
            ],
            "footer": "AI GitOps Platform",
            "ts": __import__('time').time(),
        }]
    }
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(SLACK_WEBHOOK, json=body)
        return resp.status_code == 200

def _send_email(payload: NotificationPayload) -> bool:
    if not payload.recipients:
        return False
    msg = EmailMessage()
    msg["Subject"] = f"[{payload.severity.upper()}] {payload.title}"
    msg["From"]    = FROM_EMAIL
    msg["To"]      = ", ".join(payload.recipients)
    msg.set_content(
        f"{payload.message}\n\nService: {payload.service}\nNamespace: {payload.namespace}"
    )
    try:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=10) as smtp:
            smtp.starttls()
            if SMTP_USER and SMTP_PASSWORD:
                smtp.login(SMTP_USER, SMTP_PASSWORD)
            smtp.send_message(msg)
        return True
    except Exception as e:
        logger.error(f"Email send failed: {e}")
        return False

async def _send_webhook(payload: NotificationPayload) -> bool:
    if not payload.recipients:
        return False
    body = {"title": payload.title, "message": payload.message,
            "severity": payload.severity, "service": payload.service,
            "namespace": payload.namespace, "metadata": payload.metadata}
    async with httpx.AsyncClient(timeout=10) as client:
        for url in payload.recipients:
            await client.post(url, json=body)
    return True

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.getenv("PORT", "8000")))
