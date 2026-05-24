"""
AIOps Engine — Kubernetes Client Service
Provides cluster introspection and remediation capabilities:
- Fetch pod logs, events, deployment status
- Execute remediations: rollback, scale, quarantine, delete pods
- Watch for real-time K8s events
"""

import logging
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from kubernetes import client, config, watch
from kubernetes.client.rest import ApiException

from app.core.config import settings

logger = logging.getLogger(__name__)


class KubernetesClientService:
    """Kubernetes API wrapper with high-level operations for AIOps use cases."""

    def __init__(self):
        self._core_v1: Optional[client.CoreV1Api] = None
        self._apps_v1: Optional[client.AppsV1Api] = None
        self._batch_v1: Optional[client.BatchV1Api] = None
        self._networking_v1: Optional[client.NetworkingV1Api] = None
        self._initialized = False

    async def initialize(self):
        """Load kubeconfig — in-cluster or local."""
        try:
            if settings.K8S_IN_CLUSTER:
                config.load_incluster_config()
                logger.info("Loaded in-cluster kubeconfig")
            else:
                config.load_kube_config(
                    config_file=settings.K8S_KUBECONFIG_PATH or None
                )
                logger.info("Loaded local kubeconfig")

            self._core_v1      = client.CoreV1Api()
            self._apps_v1      = client.AppsV1Api()
            self._batch_v1     = client.BatchV1Api()
            self._networking_v1 = client.NetworkingV1Api()
            self._initialized  = True

        except Exception as e:
            logger.error(f"K8s client initialization failed: {e}")
            # Allow service to start even without K8s access (for testing)

    # -----------------------------------------------------------------------
    # Cluster Introspection
    # -----------------------------------------------------------------------

    async def get_pod_logs(
        self,
        namespace: str,
        pod_name: str,
        container: Optional[str] = None,
        tail_lines: int = 200,
        since_seconds: int = 3600,
    ) -> List[str]:
        """Fetch recent pod logs."""
        if not self._core_v1:
            return []
        try:
            logs = self._core_v1.read_namespaced_pod_log(
                name=pod_name,
                namespace=namespace,
                container=container,
                tail_lines=tail_lines,
                since_seconds=since_seconds,
            )
            return logs.splitlines() if logs else []
        except ApiException as e:
            logger.warning(f"Failed to get logs for {namespace}/{pod_name}: {e}")
            return []

    async def get_namespace_events(
        self,
        namespace: str,
        field_selector: str = "",
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Fetch recent K8s events for a namespace."""
        if not self._core_v1:
            return []
        try:
            events = self._core_v1.list_namespaced_event(
                namespace=namespace,
                field_selector=field_selector,
                limit=limit,
            )
            return [
                {
                    "reason":         e.reason,
                    "message":        e.message,
                    "count":          e.count,
                    "type":           e.type,
                    "involved_object": f"{e.involved_object.kind}/{e.involved_object.name}",
                    "last_timestamp": str(e.last_timestamp),
                }
                for e in events.items
                if e.type == "Warning"   # Focus on warnings for incident analysis
            ]
        except ApiException as e:
            logger.warning(f"Failed to get events for {namespace}: {e}")
            return []

    async def get_deployment_status(
        self, namespace: str, deployment_name: str
    ) -> Dict[str, Any]:
        """Get current deployment status and history."""
        if not self._apps_v1:
            return {}
        try:
            dep = self._apps_v1.read_namespaced_deployment(
                name=deployment_name, namespace=namespace
            )
            return {
                "name":               dep.metadata.name,
                "namespace":          dep.metadata.namespace,
                "replicas":           dep.spec.replicas,
                "ready_replicas":     dep.status.ready_replicas or 0,
                "available_replicas": dep.status.available_replicas or 0,
                "current_revision":   dep.metadata.annotations.get(
                    "deployment.kubernetes.io/revision", "unknown"
                ),
                "conditions":         [
                    {"type": c.type, "status": c.status, "reason": c.reason}
                    for c in (dep.status.conditions or [])
                ],
                "image": dep.spec.template.spec.containers[0].image
                         if dep.spec.template.spec.containers else "unknown",
            }
        except ApiException as e:
            logger.warning(f"Failed to get deployment {namespace}/{deployment_name}: {e}")
            return {}

    async def list_pods(
        self, namespace: str, label_selector: str = ""
    ) -> List[Dict[str, Any]]:
        """List pods with their status."""
        if not self._core_v1:
            return []
        try:
            pods = self._core_v1.list_namespaced_pod(
                namespace=namespace,
                label_selector=label_selector,
            )
            return [
                {
                    "name":      p.metadata.name,
                    "phase":     p.status.phase,
                    "ready":     all(
                        c.ready for c in (p.status.container_statuses or [])
                    ),
                    "restarts":  sum(
                        c.restart_count for c in (p.status.container_statuses or [])
                    ),
                    "node":      p.spec.node_name,
                    "age_minutes": int(
                        (datetime.utcnow() - p.metadata.creation_timestamp.replace(tzinfo=None)).total_seconds() / 60
                    ) if p.metadata.creation_timestamp else 0,
                }
                for p in pods.items
            ]
        except ApiException as e:
            logger.warning(f"Failed to list pods in {namespace}: {e}")
            return []

    # -----------------------------------------------------------------------
    # Remediation Actions
    # -----------------------------------------------------------------------

    async def rollback_deployment(
        self,
        namespace: str,
        deployment_name: str,
        revision: Optional[int] = None,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """
        Roll back a deployment to its previous revision.
        Uses kubectl rollout undo semantics via patch.
        """
        if not self._apps_v1:
            return {"status": "error", "message": "K8s client not initialized"}

        if dry_run:
            logger.info(f"DRY RUN: Would rollback {namespace}/{deployment_name}")
            return {"status": "dry_run", "message": "Dry run — no action taken"}

        try:
            # Get ReplicaSet history
            replicasets = self._apps_v1.list_namespaced_replica_set(
                namespace=namespace,
                label_selector=f"app.kubernetes.io/name={deployment_name}",
            )

            # Sort by revision annotation
            rs_list = sorted(
                [rs for rs in replicasets.items
                 if rs.metadata.annotations.get("deployment.kubernetes.io/revision")],
                key=lambda r: int(r.metadata.annotations["deployment.kubernetes.io/revision"]),
            )

            if len(rs_list) < 2:
                return {"status": "error", "message": "No previous revision to rollback to"}

            # Get the previous ReplicaSet template
            target_rs = rs_list[-2] if revision is None else next(
                (rs for rs in rs_list
                 if int(rs.metadata.annotations.get("deployment.kubernetes.io/revision", 0)) == revision),
                rs_list[-2]
            )

            # Patch deployment with the previous template spec
            from kubernetes.client import ApiClient
            api_client = ApiClient()
            sanitized_template = api_client.sanitize_for_serialization(target_rs.spec.template)

            patch = {
                "spec": {
                    "template": sanitized_template
                }
            }

            self._apps_v1.patch_namespaced_deployment(
                name=deployment_name,
                namespace=namespace,
                body=patch,
            )

            logger.info(f"Rolled back {namespace}/{deployment_name}")
            return {
                "status": "success",
                "message": f"Rollback initiated for {namespace}/{deployment_name}",
                "target_revision": target_rs.metadata.annotations.get(
                    "deployment.kubernetes.io/revision", "unknown"
                ),
            }

        except ApiException as e:
            logger.error(f"Rollback failed: {e}")
            return {"status": "error", "message": str(e)}

    async def delete_pod(
        self,
        namespace: str,
        pod_name: str,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Delete a pod — Kubernetes will recreate it via the ReplicaSet controller."""
        if not self._core_v1:
            return {"status": "error", "message": "K8s client not initialized"}

        if dry_run:
            return {"status": "dry_run", "message": f"Would delete pod {namespace}/{pod_name}"}

        try:
            self._core_v1.delete_namespaced_pod(
                name=pod_name,
                namespace=namespace,
                grace_period_seconds=30,
            )
            logger.info(f"Deleted pod {namespace}/{pod_name}")
            return {"status": "success", "message": f"Pod {pod_name} deleted for restart"}
        except ApiException as e:
            return {"status": "error", "message": str(e)}

    async def scale_deployment(
        self,
        namespace: str,
        deployment_name: str,
        replicas: int,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """Scale a deployment to the specified replica count."""
        if not self._apps_v1:
            return {"status": "error", "message": "K8s client not initialized"}

        if dry_run:
            return {"status": "dry_run", "message": f"Would scale {deployment_name} to {replicas}"}

        try:
            self._apps_v1.patch_namespaced_deployment_scale(
                name=deployment_name,
                namespace=namespace,
                body={"spec": {"replicas": replicas}},
            )
            logger.info(f"Scaled {namespace}/{deployment_name} to {replicas} replicas")
            return {
                "status": "success",
                "message": f"Scaled {deployment_name} to {replicas} replicas",
            }
        except ApiException as e:
            return {"status": "error", "message": str(e)}

    async def quarantine_pod(
        self,
        namespace: str,
        pod_name: str,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """
        Quarantine a compromised pod by applying a deny-all NetworkPolicy label
        and removing it from service endpoints via label manipulation.
        """
        if not self._core_v1:
            return {"status": "error", "message": "K8s client not initialized"}

        if dry_run:
            return {"status": "dry_run", "message": f"Would quarantine {namespace}/{pod_name}"}

        try:
            # 1. Label the pod as quarantined (removes it from service selectors)
            self._core_v1.patch_namespaced_pod(
                name=pod_name,
                namespace=namespace,
                body={
                    "metadata": {
                        "labels": {
                            "quarantine": "true",
                            "app.kubernetes.io/name": f"quarantined-{pod_name[:20]}",
                        }
                    }
                },
            )

            # 2. Apply deny-all NetworkPolicy for this pod
            network_policy = {
                "apiVersion": "networking.k8s.io/v1",
                "kind": "NetworkPolicy",
                "metadata": {
                    "name": f"quarantine-{pod_name[:40]}",
                    "namespace": namespace,
                },
                "spec": {
                    "podSelector": {"matchLabels": {"quarantine": "true"}},
                    "policyTypes": ["Ingress", "Egress"],
                    "ingress": [],
                    "egress": [],
                },
            }

            self._networking_v1.create_namespaced_network_policy(
                namespace=namespace,
                body=network_policy,
            )

            logger.warning(f"QUARANTINED pod {namespace}/{pod_name}")
            return {
                "status": "success",
                "message": f"Pod {pod_name} quarantined — network access blocked",
                "actions": [
                    "Removed from service endpoints via label change",
                    "Applied deny-all NetworkPolicy",
                ],
            }
        except ApiException as e:
            return {"status": "error", "message": str(e)}

    async def close(self):
        """Cleanup."""
        logger.info("Kubernetes client closed")
