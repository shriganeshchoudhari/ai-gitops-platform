# Playbook: Pod Crash Loop

**Trigger alert**: `PodCrashLooping`
**Severity**: P2 → P1 if payment-service or auth-service
**Auto-remediation**: AIOps Engine will attempt rollback after 5 restarts

---

## Quick Reference

```bash
# 1-liner triage
kubectl get pods -A | grep -v Running | grep -v Completed
kubectl describe pod <pod> -n <ns> | tail -30
kubectl logs <pod> -n <ns> --previous --tail=100
```

---

## Diagnostic Decision Tree

```
Pod restarting?
│
├─ Exit code = 1 (app error)
│   ├─ Check logs: kubectl logs <pod> --previous
│   ├─ Common cause: missing env var, bad config, DB connection failed
│   └─ Fix: fix config → redeploy, or rollback
│
├─ Exit code = 137 (OOMKilled / SIGKILL)
│   ├─ Check: kubectl describe pod | grep OOM
│   ├─ Common cause: memory leak, insufficient limit
│   └─ Fix: increase memory limit or find leak
│
├─ Exit code = 139 (segfault)
│   ├─ App code bug, usually after deployment
│   └─ Fix: immediate rollback
│
├─ Exit code = 2 / CrashLoopBackOff
│   ├─ Check image: valid? Accessible from ECR?
│   ├─ Check secrets: kubectl get secret -n <ns>
│   └─ Fix: verify image, check secret mounts
│
└─ ImagePullBackOff
    ├─ Check image tag exists in ECR
    ├─ Check node IAM role has ECR pull permissions
    └─ Fix: correct tag, fix IAM
```

---

## Step-by-Step Investigation

### Step 1 — Identify affected pods
```bash
NS="<namespace>"
kubectl get pods -n $NS -o wide
# Look for: STATUS=CrashLoopBackOff, RESTARTS > 3
```

### Step 2 — Get exit code and last message
```bash
POD="<pod-name>"
kubectl describe pod $POD -n $NS | grep -A5 "Last State"
kubectl describe pod $POD -n $NS | grep -A10 "Events"
```

### Step 3 — Read crash logs
```bash
# Current container logs
kubectl logs $POD -n $NS --tail=200

# Previous container logs (BEFORE the crash — most useful)
kubectl logs $POD -n $NS --previous --tail=200

# If multiple containers
kubectl logs $POD -n $NS -c <container-name> --previous
```

### Step 4 — Check for resource issues
```bash
kubectl top pod $POD -n $NS 2>/dev/null || true
kubectl describe pod $POD -n $NS | grep -A4 "Limits\|Requests"
```

### Step 5 — Check secrets and configmaps
```bash
# Verify all referenced secrets exist
kubectl get secrets -n $NS
kubectl describe pod $POD -n $NS | grep -A5 "Environment\|Mounts"

# Check if secret has the expected keys
kubectl get secret <secret-name> -n $NS -o jsonpath='{.data}' | jq 'keys'
```

### Step 6 — Check recent deployment
```bash
kubectl rollout history deployment/<service> -n $NS
# Was there a recent deployment that correlates with the crash start?
kubectl describe deployment/<service> -n $NS | grep "Image:"
```

---

## Resolution Paths

### Path A — Config / Secret Issue
```bash
# Fix the missing secret
kubectl create secret generic <name> \
  --from-literal=key=value -n $NS

# Or patch existing secret
kubectl patch secret <name> -n $NS \
  --type='json' \
  -p='[{"op":"replace","path":"/data/key","value":"'$(echo -n newvalue | base64)'"}]'

# Restart pod to pick up new secret
kubectl rollout restart deployment/<service> -n $NS
```

### Path B — Bad Deployment (Rollback)
```bash
# ArgoCD rollback (recommended — maintains GitOps)
argocd app rollback <service>-prod

# Or kubectl rollback
kubectl rollout undo deployment/<service> -n $NS
kubectl rollout status deployment/<service> -n $NS --timeout=5m

# Verify
kubectl get pods -n $NS -w
```

### Path C — OOMKill (Increase Memory)
```bash
# Patch deployment with higher memory limit
kubectl patch deployment <service> -n $NS \
  --type='json' \
  -p='[{
    "op": "replace",
    "path": "/spec/template/spec/containers/0/resources/limits/memory",
    "value": "1Gi"
  }]'

# Monitor after patch
kubectl top pods -n $NS -w
```

### Path D — Image Issue
```bash
# Verify image exists in ECR
aws ecr describe-images \
  --repository-name <service> \
  --image-ids imageTag=<tag>

# Update image to known-good tag
kubectl set image deployment/<service> \
  <service>=ACCOUNT.dkr.ecr.us-east-1.amazonaws.com/<service>:KNOWN_GOOD_TAG \
  -n $NS
```

---

## Verification

```bash
# Pods should be Running with 0 restarts
kubectl get pods -n $NS -w

# Check error rate returned to normal
curl -s http://prometheus.monitoring.svc:9090/api/v1/query \
  --data-urlencode "query=rate(http_requests_total{namespace=\"$NS\",status=~\"5..\"}[5m])" | \
  jq '.data.result[0].value[1] // "0.0"'

# Close incident in AIOps Engine
curl -X PATCH http://aiops-engine.aiops.svc:8000/api/v1/incidents/<incident-id>/resolve
```

---

## Prevention

1. **Add startup probe** — gives app more time to initialize before liveness kicks in
2. **Set memory limits** — always set limits to catch leaks early
3. **Use readiness probes** — ensure traffic only routes to healthy pods
4. **External secret rotation alerts** — detect secret expiry before it causes crashes
5. **Load test after deployments** — catch OOM at staging, not production

---

## Related Runbooks

- [Deployment Rollback](../runbooks/DEPLOYMENT.md)
- [Security Incident](./SECURITY_INCIDENT.md)
- [OOM Investigation](./OOM_INVESTIGATION.md)
