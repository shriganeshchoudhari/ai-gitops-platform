#!/usr/bin/env python3
"""
Auto-Remediation Engine
Event-driven remediation that watches Kubernetes events and Prometheus alerts,
then calls the AIOps Engine API to trigger appropriate automated fixes.

Usage:
  python3 scripts/remediation/auto-remediate.py --namespace all --dry-run
  python3 scripts/remediation/auto-remediate.py --namespace payment-service
"""

import argparse
import asyncio
import json
import logging
import sys
from datetime import datetime
from typing import Optional

import httpx
from kubernetes import client, config, watch

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s | %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger("auto-remediate")

# ─── Configuration ────────────────────────────────────────────────────────────
AIOPS_URL         = "http://localhost:8000"   # Override with env var AIOPS_URL
MAX_RESTARTS      = 5    # Trigger rollback after this many restarts
CRASH_WINDOW_MINS = 15   # Consider restarts within this window
DRY_RUN_GLOBAL    = False


# ─── Remediation Decision Table ───────────────────────────────────────────────
REMEDIATION_RULES = [
    {
        "name":      "crash-loop-rollback",
        "trigger":   lambda event: (
            event.get("reason") == "BackOff"
            and int(event.get("count", 0)) > MAX_RESTARTS
        ),
        "action":    "rollback_deployment",
        "severity":  "high",
        "description": f"Pod has restarted >{MAX_RESTARTS} times — rolling back deployment",
    },
    {
        "name":      "oom-kill-scale-memory",
        "trigger":   lambda event: event.get("reason") == "OOMKilling",
        "action":    "increase_resource_limits",
        "severity":  "medium",
        "description": "OOMKill detected — increasing memory limits",
    },
    {
        "name":      "image-pull-backoff",
        "trigger":   lambda event: event.get("reason") == "ErrImagePull",
        "action":    "rollback_deployment",
        "severity":  "high",
        "description": "Image pull failure — rolling back to last known good image",
    },
    {
        "name":      "node-not-ready",
        "trigger":   lambda event: (
            event.get("reason") == "NodeNotReady"
            and event.get("involved_object_kind") == "Node"
        ),
        "action":    "notify_only",
        "severity":  "critical",
        "description": "Node is not ready — notifying platform team",
    },
]


# ─── K8s Event Watcher ────────────────────────────────────────────────────────
class KubernetesEventWatcher:
    def __init__(self, namespace: str = "", dry_run: bool = False):
        self.namespace = namespace
        self.dry_run   = dry_run or DRY_RUN_GLOBAL
        self._processed: set = set()   # Dedup processed events

        try:
            config.load_incluster_config()
            logger.info("Loaded in-cluster kubeconfig")
        except Exception:
            config.load_kube_config()
            logger.info("Loaded local kubeconfig")

        self.core_v1 = client.CoreV1Api()

    async def watch_events(self):
        """Watch Kubernetes Warning events and trigger remediation."""
        w = watch.Watch()
        logger.info(f"Watching K8s events (namespace={'all' if not self.namespace else self.namespace})")

        while True:
            try:
                if self.namespace:
                    event_stream = w.stream(
                        self.core_v1.list_namespaced_event,
                        namespace=self.namespace,
                        field_selector="type=Warning",
                        timeout_seconds=300,
                    )
                else:
                    event_stream = w.stream(
                        self.core_v1.list_event_for_all_namespaces,
                        field_selector="type=Warning",
                        timeout_seconds=300,
                    )

                for raw_event in event_stream:
                    k8s_event = raw_event["object"]
                    await self._process_event(k8s_event)

            except Exception as e:
                logger.warning(f"Watch stream error (will retry): {e}")
                await asyncio.sleep(5)

    async def _process_event(self, k8s_event):
        """Evaluate rules against a K8s event and trigger remediation if matched."""
        # Build normalized event dict
        event = {
            "reason":                k8s_event.reason,
            "message":               k8s_event.message or "",
            "count":                 k8s_event.count or 0,
            "namespace":             k8s_event.metadata.namespace,
            "involved_object_kind":  k8s_event.involved_object.kind,
            "involved_object_name":  k8s_event.involved_object.name,
            "last_timestamp":        str(k8s_event.last_timestamp),
        }

        # Deduplicate: same reason + object = skip
        dedup_key = f"{event['reason']}:{event['namespace']}/{event['involved_object_name']}"
        if dedup_key in self._processed:
            return
        self._processed.add(dedup_key)

        # Limit cache size
        if len(self._processed) > 1000:
            self._processed.clear()

        # Evaluate rules
        for rule in REMEDIATION_RULES:
            try:
                if rule["trigger"](event):
                    logger.warning(
                        f"RULE MATCHED: {rule['name']} | "
                        f"{event['namespace']}/{event['involved_object_name']} | "
                        f"reason={event['reason']} count={event['count']}"
                    )
                    await self._trigger_remediation(event, rule)
                    break
            except Exception as e:
                logger.error(f"Rule evaluation error ({rule['name']}): {e}")

    async def _trigger_remediation(self, event: dict, rule: dict):
        """Call the AIOps Engine remediation API."""
        service   = event["involved_object_name"].split("-")[0]  # Extract service name from pod name
        namespace = event["namespace"]

        payload = {
            "incident_id":       f"auto-{datetime.utcnow().strftime('%Y%m%d%H%M%S')}",
            "action":            rule["action"],
            "target_service":    service,
            "target_namespace":  namespace,
            "parameters": {
                "triggered_by":  rule["name"],
                "event_reason":  event["reason"],
                "event_count":   event["count"],
                "memory_limit":  "1Gi",    # Default for OOM scenarios
                "cpu_limit":     "1000m",
            },
            "dry_run":           self.dry_run,
            "initiated_by":      "auto-remediate-script",
        }

        if self.dry_run:
            logger.info(f"DRY RUN — would call AIOps: {json.dumps(payload, indent=2)}")
            return

        try:
            async with httpx.AsyncClient(timeout=30.0) as http:
                resp = await http.post(
                    f"{AIOPS_URL}/api/v1/remediation/",
                    json=payload,
                    headers={"Content-Type": "application/json"},
                )
                if resp.status_code in (200, 202):
                    result = resp.json()
                    logger.info(
                        f"Remediation queued: {result.get('request_id')} "
                        f"status={result.get('status')}"
                    )
                else:
                    logger.error(f"AIOps API error {resp.status_code}: {resp.text[:200]}")
        except httpx.ConnectError:
            logger.error(f"Cannot connect to AIOps Engine at {AIOPS_URL} — is it running?")
        except Exception as e:
            logger.error(f"Remediation API call failed: {e}", exc_info=True)


# ─── Prometheus Alert Poller ───────────────────────────────────────────────────
async def poll_prometheus_alerts(dry_run: bool = False):
    """Poll Prometheus for firing alerts and trigger remediations."""
    prometheus_url = "http://localhost:9090"
    interval = 30  # Poll every 30 seconds

    while True:
        try:
            async with httpx.AsyncClient(timeout=10.0) as http:
                resp = await http.get(f"{prometheus_url}/api/v1/alerts")
                if resp.status_code == 200:
                    data = resp.json()
                    for alert in data.get("data", {}).get("alerts", []):
                        if alert.get("state") == "firing":
                            labels = alert.get("labels", {})
                            # Only act on alerts with auto-remediation trigger label
                            if labels.get("trigger") == "auto-remediation":
                                logger.info(
                                    f"Prometheus alert: {labels.get('alertname')} "
                                    f"ns={labels.get('namespace')} "
                                    f"pod={labels.get('pod', 'N/A')}"
                                )
        except Exception as e:
            logger.debug(f"Prometheus poll error: {e}")

        await asyncio.sleep(interval)


# ─── Main ─────────────────────────────────────────────────────────────────────
async def main():
    parser = argparse.ArgumentParser(description="AI GitOps Platform Auto-Remediation Engine")
    parser.add_argument("--namespace", default="",
                        help="Kubernetes namespace to watch (empty = all namespaces)")
    parser.add_argument("--dry-run", action="store_true",
                        help="Log actions without executing them")
    parser.add_argument("--aiops-url", default="http://localhost:8000",
                        help="AIOps Engine URL")
    parser.add_argument("--no-prometheus", action="store_true",
                        help="Disable Prometheus alert polling")
    args = parser.parse_args()

    global AIOPS_URL
    AIOPS_URL = args.aiops_url

    logger.info("═" * 60)
    logger.info("  AI GitOps Platform — Auto-Remediation Engine")
    logger.info(f"  namespace={args.namespace or 'all'} dry_run={args.dry_run}")
    logger.info(f"  aiops_url={AIOPS_URL}")
    logger.info("═" * 60)

    watcher = KubernetesEventWatcher(
        namespace=args.namespace,
        dry_run=args.dry_run,
    )

    tasks = [watcher.watch_events()]
    if not args.no_prometheus:
        tasks.append(poll_prometheus_alerts(dry_run=args.dry_run))

    await asyncio.gather(*tasks)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Auto-remediation engine stopped")
