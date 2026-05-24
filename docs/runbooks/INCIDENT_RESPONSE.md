# Runbook: Incident Response

## Overview

This runbook guides on-call engineers through the end-to-end incident response process for the AI GitOps Platform. Incidents are triaged by severity, investigated using the AIOps Engine, and resolved through automated or manual remediation.

**MTTR Target**: < 15 minutes for P1 | < 60 minutes for P2

---

## Severity Definitions

| Severity | Criteria | Response Time | On-Call Action |
|----------|----------|--------------|----------------|
| **P1 — Critical** | Service down, data loss risk, security breach | 5 minutes | Wake on-call immediately |
| **P2 — High** | Degraded performance, SLO at risk, partial outage | 15 minutes | Page on-call |
| **P3 — Medium** | Single component failure, non-critical alert | 2 hours | Slack notification |
| **P4 — Low** | Warning, capacity planning needed | Next business day | Ticket |

---

## Incident Response Phases

### Phase 1: DETECT (0-2 min)
Alert fires in Alertmanager → routed to Slack/PagerDuty.

```bash
# Check active alerts
curl -s http://alertmanager.monitoring.svc:9093/api/v2/alerts | jq '.[] | {name: .labels.alertname, ns: .labels.namespace, status: .status.state}'

# Check AIOps Engine for open incidents
curl -s http://aiops-engine.aiops.svc:8000/api/v1/incidents/?status_filter=open | jq '.[] | {id, title, severity, service}'
```

### Phase 2: TRIAGE (2-5 min)

```bash
# 1. Cluster overview
kubectl get nodes
kubectl get pods -A | grep -v Running | grep -v Completed

# 2. Check failing namespace
NAMESPACE="<affected-namespace>"
kubectl get pods -n $NAMESPACE
kubectl get events -n $NAMESPACE --sort-by='.lastTimestamp' | tail -20

# 3. Check recent deployments (common cause)
kubectl rollout history deployment/<service> -n $NAMESPACE

# 4. Get AI analysis
curl -s "http://aiops-engine.aiops.svc:8000/api/v1/analysis/logs" \
  -X POST \
  -H "Content-Type: application/json" \
  -d "{\"service\":\"${NAMESPACE}\",\"namespace\":\"${NAMESPACE}\",\"time_range_minutes\":30}"
```

### Phase 3: INVESTIGATE (5-15 min)

```bash
# Pod diagnostics
POD=$(kubectl get pods -n $NAMESPACE -l app.kubernetes.io/name=$NAMESPACE -o name | head -1)
kubectl describe $POD -n $NAMESPACE
kubectl logs $POD -n $NAMESPACE --tail=500
kubectl logs $POD -n $NAMESPACE --previous --tail=200

# Resource check
kubectl top pods -n $NAMESPACE
kubectl top nodes

# Check metrics in Grafana
# Navigate to: https://grafana.ai-gitops-platform.io/d/platform-overview
# Filter by namespace and time range

# Check for HPA decisions
kubectl describe hpa -n $NAMESPACE

# Check Falco for security events
kubectl logs -l app.kubernetes.io/name=falco -n falco --tail=100 | grep -E "CRITICAL|WARNING"
```

### Phase 4: REMEDIATE (15-30 min)

#### Option A — Auto-remediation (AI-triggered)
```bash
# Check if AIOps already triggered remediation
curl -s http://aiops-engine.aiops.svc:8000/api/v1/remediation/history | \
  jq '.[] | select(.status=="running") | {request_id, action, service: .target_service}'
```

#### Option B — Manual rollback
```bash
# Via ArgoCD (recommended — maintains GitOps)
argocd app rollback <service>-prod

# Via kubectl
kubectl rollout undo deployment/<service> -n <namespace>
kubectl rollout status deployment/<service> -n <namespace> --timeout=5m

# Via GitHub Actions (creates audit trail)
# Go to: Actions → Emergency Rollback workflow
```

#### Option C — Scale out (traffic spike)
```bash
kubectl scale deployment/<service> -n <namespace> --replicas=10
# HPA will take over after 5 minutes
```

#### Option D — Security incident (quarantine)
```bash
# Use the quarantine script
./scripts/remediation/quarantine-pod.sh <namespace> <pod-name>
# This: removes from service, applies deny-all NetworkPolicy, captures evidence
```

### Phase 5: VERIFY (30-45 min)

```bash
# Smoke tests
curl -f https://ai-gitops-platform.io/health
curl -f https://api.ai-gitops-platform.io/api/auth/health
curl -f https://api.ai-gitops-platform.io/api/payment/health

# Check SLO burn rate
curl -s "http://prometheus.monitoring.svc:9090/api/v1/query" \
  --data-urlencode "query=1 - (sum(rate(http_requests_total{status!~'5..'}[5m])) / sum(rate(http_requests_total[5m])))" | \
  jq '.data.result[0].value[1]'

# Check error rate is back to normal (< 1%)
kubectl exec -n monitoring deployment/prometheus -- \
  promtool query instant http://localhost:9090 \
  'sum(rate(http_requests_total{status=~"5.."}[5m])) / sum(rate(http_requests_total[5m]))'
```

### Phase 6: POST-INCIDENT (24-48 hours)

1. **Write blameless post-mortem** using template in `docs/playbooks/POST_MORTEM_TEMPLATE.md`
2. **Update runbooks** if new failure mode discovered
3. **Add Falco rule** if security-related
4. **Add alert rule** if detection was too slow
5. **Update chaos tests** to cover the failure scenario
6. **Close incident** in AIOps Engine:
   ```bash
   curl -X PATCH "http://aiops-engine.aiops.svc:8000/api/v1/incidents/<id>/resolve"
   ```

---

## Common Failure Patterns & Quick Fixes

| Alert | First Check | Quick Fix |
|-------|------------|-----------|
| `PodCrashLooping` | `kubectl logs <pod> --previous` | `kubectl rollout undo deployment/<name>` |
| `PodOOMKilled` | Check memory usage in Grafana | Increase memory limit, check for leaks |
| `HighErrorRate` | Check logs for 5xx pattern | Rollback if after deployment |
| `HighLatencyP99` | Check DB query times, downstream deps | Scale out, check DB connections |
| `NodeNotReady` | `kubectl describe node <name>` | Drain + terminate EC2 instance |
| `FalcoSecurityAlert` | Check alert output fields | Quarantine pod immediately |
| `PersistentVolumeFillingUp` | `kubectl exec -- df -h` | Increase PVC size or archive data |

---

## Key URLs

| Service | URL |
|---------|-----|
| ArgoCD | https://argocd.ai-gitops-platform.io |
| Grafana | https://grafana.ai-gitops-platform.io |
| Prometheus | http://prometheus.monitoring.svc:9090 |
| Alertmanager | http://alertmanager.monitoring.svc:9093 |
| AIOps Engine | https://aiops.ai-gitops-platform.io/docs |
| Runbooks | https://runbooks.ai-gitops-platform.io |

---

## Escalation Path

```
P4 → Slack #platform-alerts (async)
P3 → Slack #platform-alerts + ticket
P2 → PagerDuty → On-call engineer
P1 → PagerDuty → On-call → Engineering Manager → CTO (if > 30 min)
```
