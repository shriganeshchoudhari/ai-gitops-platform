# Runbook: Deployment Guide

## Overview

All deployments follow the GitOps pattern. Code merged to `main` triggers the CI/CD pipeline, which updates Helm values in Git, and ArgoCD synchronizes the cluster state. Manual `kubectl` deployments are not permitted in production.

---

## Deployment Flow

```
1. Developer opens PR → CI runs (lint, test, scan)
2. PR approved + merged to main
3. CI pipeline:
   - Builds and scans Docker image
   - Signs image with Cosign
   - Updates helm/charts/<service>/values.yaml with new image tag
   - Commits "ci: update image tags" to main [skip ci]
4. ArgoCD detects Git change
5. ArgoCD syncs to staging (automatic)
6. Smoke tests run
7. Approval gate → deploy to production (canary)
8. Canary: 10% → 30% → 100% (5 min dwell at each step)
```

---

## Pre-Deployment Checklist

```bash
# 1. Verify CI passed
gh run list --workflow=ci-pipeline.yaml --limit=5

# 2. Check staging is healthy
argocd app get <service>-staging
kubectl get pods -n <service>

# 3. Verify image is signed
cosign verify \
  --key cosign.pub \
  ACCOUNT.dkr.ecr.us-east-1.amazonaws.com/<service>:<tag>

# 4. Check Trivy scan passed
trivy image ACCOUNT.dkr.ecr.us-east-1.amazonaws.com/<service>:<tag> \
  --severity HIGH,CRITICAL --exit-code 1

# 5. Review diff in ArgoCD
argocd app diff <service>-prod
```

---

## Standard Deployment (ArgoCD Auto-Sync)

ArgoCD auto-syncs when Helm values are updated by CI. No manual steps required.

```bash
# Monitor sync progress
argocd app wait <service>-prod --health --timeout 300

# If auto-sync is disabled (hotfix window):
argocd app sync <service>-prod --prune
argocd app wait <service>-prod --health --timeout 300
```

---

## Canary Deployment

Use for high-risk changes (database schema changes, auth changes, payment flow).

```bash
# Via GitHub Actions (recommended)
gh workflow run canary-deploy.yaml \
  -f service=payment-service \
  -f image_tag=<SHA> \
  -f canary_weight_steps=10,30,100 \
  -f pause_duration=10

# Monitor during canary
watch -n 5 'kubectl get pods -n payment-service -o wide'

# Check error rate at each step
kubectl exec -n monitoring deployment/prometheus -- \
  promtool query instant http://localhost:9090 \
  'sum(rate(http_requests_total{namespace="payment-service",status=~"5.."}[2m])) / sum(rate(http_requests_total{namespace="payment-service"}[2m]))'
```

---

## Emergency Rollback

```bash
# Option 1 — GitHub Actions (audit trail, approval)
gh workflow run rollback.yaml \
  -f service=payment-service \
  -f environment=prod \
  -f target_revision=previous \
  -f reason="High error rate after deployment"

# Option 2 — ArgoCD CLI (fastest)
argocd app rollback payment-service-prod
argocd app wait payment-service-prod --health --timeout 180

# Option 3 — kubectl (last resort, breaks GitOps sync)
kubectl rollout undo deployment/payment-service -n payment-service
# IMPORTANT: Also revert the Git commit to keep GitOps in sync
git revert HEAD~1 && git push
```

---

## Post-Deployment Verification

```bash
# 1. All pods healthy
kubectl get pods -n <service> -o wide

# 2. No new errors in logs
kubectl logs -n <service> -l app.kubernetes.io/name=<service> \
  --since=5m --tail=100 | grep -c ERROR

# 3. Error rate normal
curl -s "http://prometheus.monitoring.svc:9090/api/v1/query" \
  --data-urlencode "query=rate(http_requests_total{namespace=\"<service>\",status=~\"5..\"}[5m])" | \
  jq '.data.result[0].value[1] // "0"'

# 4. P99 latency in bounds
curl -s "http://prometheus.monitoring.svc:9090/api/v1/query" \
  --data-urlencode "query=histogram_quantile(0.99, rate(http_request_duration_seconds_bucket{namespace=\"<service>\"}[5m]))" | \
  jq '.data.result[0].value[1] // "0"'

# 5. ArgoCD shows Synced + Healthy
argocd app get <service>-prod --output json | jq '.status | {sync: .sync.status, health: .health.status}'
```

---

## Deployment Freeze

During freeze periods (holidays, major events), disable ArgoCD auto-sync:

```bash
# Disable auto-sync
argocd app set <service>-prod --sync-policy none

# Re-enable after freeze
argocd app set <service>-prod \
  --sync-policy automated \
  --auto-prune \
  --self-heal
```
