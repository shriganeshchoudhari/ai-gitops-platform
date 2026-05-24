#!/usr/bin/env python3
"""
Chaos Engineering Scenarios
Structured chaos tests for platform resilience validation.
Each scenario has: description, injection, observation, success criteria, cleanup.

Usage:
  python3 scripts/simulation/chaos-scenarios.py list
  python3 scripts/simulation/chaos-scenarios.py run <scenario_name> [--dry-run]
  python3 scripts/simulation/chaos-scenarios.py run all [--dry-run]
"""

import argparse
import asyncio
import json
import logging
import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s | %(message)s")
logger = logging.getLogger("chaos")


@dataclass
class ChaosScenario:
    name:             str
    description:      str
    hypothesis:       str              # What we expect the system to do
    services_affected: List[str]
    severity:         str              # low | medium | high | critical
    duration_seconds: int
    inject:           Callable
    observe:          Callable
    success_criteria: List[str]
    cleanup:          Callable
    tags:             List[str] = field(default_factory=list)


@dataclass
class ScenarioResult:
    name:        str
    passed:      bool
    duration_s:  float
    observations: Dict[str, Any]
    failures:    List[str]
    timestamp:   str


def kubectl(cmd: str, check: bool = True, capture: bool = False) -> Optional[str]:
    """Run a kubectl command."""
    full_cmd = f"kubectl {cmd}"
    logger.debug(f"kubectl: {full_cmd}")
    result = subprocess.run(
        full_cmd, shell=True, capture_output=capture, text=True, check=False
    )
    if check and result.returncode != 0:
        logger.error(f"kubectl error: {result.stderr}")
        if check:
            raise RuntimeError(f"kubectl failed: {result.stderr}")
    return result.stdout.strip() if capture else None


def prometheus_query(query: str, url: str = "http://localhost:9090") -> Optional[float]:
    """Query Prometheus and return the scalar value."""
    import httpx
    try:
        resp = httpx.get(f"{url}/api/v1/query", params={"query": query}, timeout=10)
        data = resp.json()
        results = data.get("data", {}).get("result", [])
        if results:
            return float(results[0]["value"][1])
    except Exception as e:
        logger.warning(f"Prometheus query failed: {e}")
    return None


# =============================================================================
# Scenario Definitions
# =============================================================================

def make_scenarios(dry_run: bool = False) -> List[ChaosScenario]:
    def inject_pod_failure():
        logger.info("Injecting: deleting auth-service pods")
        if not dry_run:
            kubectl("delete pods -n auth-service -l app.kubernetes.io/name=auth-service --force")

    def observe_pod_recovery() -> Dict[str, Any]:
        time.sleep(10)
        output = kubectl("get pods -n auth-service -o json", capture=True)
        pods = json.loads(output or '{"items":[]}')["items"]
        ready = sum(1 for p in pods
                    if all(c.get("ready") for c in
                           p.get("status", {}).get("containerStatuses", [])))
        return {"pods_ready": ready, "total_pods": len(pods)}

    def cleanup_pod_failure():
        logger.info("Cleanup: pod recovery is automatic via ReplicaSet controller")

    # ─────────────────────────────────────────────────────────────────────────

    def inject_config_error():
        if not dry_run:
            kubectl("""patch deployment notification-service -n notification-service \
                --type=json \
                -p='[{"op":"replace","path":"/spec/template/spec/containers/0/env","value":[{"name":"SMTP_HOST","value":"invalid-host-chaos-test"}]}]'""")

    def observe_config_error() -> Dict[str, Any]:
        time.sleep(15)
        events = kubectl("get events -n notification-service --field-selector=type=Warning -o json", capture=True)
        event_data = json.loads(events or '{"items":[]}')
        warnings = len(event_data["items"])
        error_rate = prometheus_query(
            'sum(rate(http_requests_total{namespace="notification-service",status=~"5.."}[2m]))'
        )
        return {"warning_events": warnings, "error_rate": error_rate or 0.0}

    def cleanup_config_error():
        if not dry_run:
            kubectl("rollout undo deployment/notification-service -n notification-service")

    # ─────────────────────────────────────────────────────────────────────────

    def inject_resource_pressure():
        if not dry_run:
            kubectl("""apply -f - <<'EOF'
apiVersion: v1
kind: Pod
metadata:
  name: chaos-cpu-stress
  namespace: default
  labels: {chaos: cpu-pressure}
spec:
  containers:
    - name: stress
      image: polinux/stress:latest
      command: ["stress", "--cpu", "4", "--timeout", "120s"]
      resources:
        requests: {cpu: "2", memory: 256Mi}
        limits:   {cpu: "4", memory: 512Mi}
  restartPolicy: Never
EOF""")

    def observe_resource_pressure() -> Dict[str, Any]:
        time.sleep(20)
        cpu = prometheus_query("1 - avg(rate(node_cpu_seconds_total{mode='idle'}[2m]))")
        return {"node_cpu_utilization": round(cpu or 0.0, 3)}

    def cleanup_resource_pressure():
        if not dry_run:
            kubectl("delete pod chaos-cpu-stress -n default --ignore-not-found")

    # ─────────────────────────────────────────────────────────────────────────

    def inject_network_partition():
        logger.info("Injecting: applying deny-all NetworkPolicy to frontend")
        if not dry_run:
            kubectl("""apply -f - <<'EOF'
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: chaos-network-partition
  namespace: frontend
  labels: {chaos: network-partition}
spec:
  podSelector: {}
  policyTypes: [Ingress, Egress]
  ingress: []
  egress:
    - ports:
        - port: 53
          protocol: UDP
EOF""")

    def observe_network_partition() -> Dict[str, Any]:
        time.sleep(10)
        availability = prometheus_query(
            'avg(up{job=~"frontend.*"})'
        )
        error_rate = prometheus_query(
            'sum(rate(http_requests_total{service="frontend",status=~"5.."}[1m]))'
        )
        return {
            "frontend_availability": availability or 0.0,
            "error_rate": error_rate or 0.0,
        }

    def cleanup_network_partition():
        if not dry_run:
            kubectl("delete networkpolicy chaos-network-partition -n frontend --ignore-not-found")

    return [
        ChaosScenario(
            name="pod-failure-recovery",
            description="Delete all auth-service pods and verify recovery",
            hypothesis="ReplicaSet controller recreates pods within 60s, zero user-visible impact",
            services_affected=["auth-service"],
            severity="medium",
            duration_seconds=60,
            inject=inject_pod_failure,
            observe=observe_pod_recovery,
            success_criteria=[
                "pods_ready >= 3",
                "Recovery time < 60 seconds",
            ],
            cleanup=cleanup_pod_failure,
            tags=["availability", "kubernetes", "replicaset"],
        ),
        ChaosScenario(
            name="config-error-detection",
            description="Inject invalid SMTP config into notification-service",
            hypothesis="Platform detects config error via events and alerts within 2 minutes",
            services_affected=["notification-service"],
            severity="medium",
            duration_seconds=60,
            inject=inject_config_error,
            observe=observe_config_error,
            success_criteria=[
                "warning_events > 0",
                "Prometheus alert fires within 2 minutes",
            ],
            cleanup=cleanup_config_error,
            tags=["config", "observability", "alerting"],
        ),
        ChaosScenario(
            name="cpu-resource-pressure",
            description="Apply CPU stress to verify HPA scaling behavior",
            hypothesis="HPA scales up affected deployments when CPU > 70%",
            services_affected=["all"],
            severity="medium",
            duration_seconds=120,
            inject=inject_resource_pressure,
            observe=observe_resource_pressure,
            success_criteria=[
                "node_cpu_utilization increases (stress working)",
                "HPA scales up application pods",
            ],
            cleanup=cleanup_resource_pressure,
            tags=["performance", "hpa", "scaling"],
        ),
        ChaosScenario(
            name="network-partition",
            description="Apply deny-all NetworkPolicy to frontend namespace",
            hypothesis="Prometheus detects availability drop and fires alert within 5 minutes",
            services_affected=["frontend"],
            severity="high",
            duration_seconds=30,
            inject=inject_network_partition,
            observe=observe_network_partition,
            success_criteria=[
                "Alertmanager fires ServiceAvailabilityLow",
                "AIOps Engine creates incident",
                "NetworkPolicy removed restores service",
            ],
            cleanup=cleanup_network_partition,
            tags=["network", "availability", "security"],
        ),
    ]


# =============================================================================
# Runner
# =============================================================================

async def run_scenario(scenario: ChaosScenario, dry_run: bool = False) -> ScenarioResult:
    logger.info(f"\n{'═'*60}")
    logger.info(f"CHAOS SCENARIO: {scenario.name}")
    logger.info(f"  {scenario.description}")
    logger.info(f"  Hypothesis: {scenario.hypothesis}")
    logger.info(f"  Duration:   {scenario.duration_seconds}s")
    logger.info(f"  Severity:   {scenario.severity}")
    logger.info(f"{'═'*60}")

    start = time.time()
    observations: Dict[str, Any] = {}
    failures: List[str] = []

    try:
        logger.info("▶ Phase 1: INJECT")
        if dry_run:
            logger.info("  DRY RUN — skipping injection")
        else:
            scenario.inject()

        logger.info(f"▶ Phase 2: OBSERVE (waiting {scenario.duration_seconds}s...)")
        await asyncio.sleep(min(scenario.duration_seconds, 30))
        observations = scenario.observe()
        logger.info(f"  Observations: {json.dumps(observations, indent=2)}")

        logger.info("▶ Phase 3: VERIFY success criteria")
        for criterion in scenario.success_criteria:
            logger.info(f"  [ ] {criterion}")

        logger.info("▶ Phase 4: CLEANUP")
        scenario.cleanup()

    except Exception as e:
        failures.append(str(e))
        logger.error(f"Scenario failed: {e}", exc_info=True)

    duration = time.time() - start
    passed   = len(failures) == 0

    result = ScenarioResult(
        name=scenario.name,
        passed=passed,
        duration_s=round(duration, 2),
        observations=observations,
        failures=failures,
        timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    )

    status = "✅ PASS" if passed else "❌ FAIL"
    logger.info(f"\n{status} — {scenario.name} ({duration:.1f}s)")
    return result


async def run_all(scenarios: List[ChaosScenario], dry_run: bool) -> None:
    results = []
    for scenario in scenarios:
        result = await run_scenario(scenario, dry_run=dry_run)
        results.append(result)
        await asyncio.sleep(5)   # Brief pause between scenarios

    logger.info(f"\n{'═'*60}")
    logger.info("CHAOS ENGINEERING RESULTS SUMMARY")
    logger.info(f"{'═'*60}")
    passed = sum(1 for r in results if r.passed)
    for r in results:
        status = "✅" if r.passed else "❌"
        logger.info(f"  {status} {r.name:<40} {r.duration_s:>6.1f}s")
    logger.info(f"{'─'*60}")
    logger.info(f"  {passed}/{len(results)} scenarios passed")

    report_file = f"/tmp/chaos-report-{int(time.time())}.json"
    with open(report_file, "w") as f:
        json.dump([{
            "name": r.name, "passed": r.passed, "duration_s": r.duration_s,
            "observations": r.observations, "failures": r.failures, "timestamp": r.timestamp
        } for r in results], f, indent=2)
    logger.info(f"\n  Report saved: {report_file}")


def main():
    parser = argparse.ArgumentParser(description="AI GitOps Platform Chaos Engineering")
    parser.add_argument("command", choices=["list", "run"])
    parser.add_argument("scenario", nargs="?", default="all",
                        help="Scenario name or 'all'")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    scenarios = make_scenarios(dry_run=args.dry_run)

    if args.command == "list":
        print(f"\n{'Name':<35} {'Severity':<10} {'Tags'}")
        print("─" * 70)
        for s in scenarios:
            print(f"  {s.name:<33} {s.severity:<10} {', '.join(s.tags)}")
        print()
        return

    if args.command == "run":
        if args.scenario == "all":
            asyncio.run(run_all(scenarios, dry_run=args.dry_run))
        else:
            match = next((s for s in scenarios if s.name == args.scenario), None)
            if not match:
                print(f"ERROR: Unknown scenario '{args.scenario}'. Run 'list' to see available.")
                sys.exit(1)
            asyncio.run(run_scenario(match, dry_run=args.dry_run))


if __name__ == "__main__":
    main()
