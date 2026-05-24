# Playbook: OOM Investigation & Resolution

**Trigger alert**: `PodOOMKilled` or `NodeHighMemoryUsage`
**Severity**: P2
**Auto-remediation**: AIOps Engine patches resource limits after 2nd OOMKill

---

## Quick Identification

```bash
# Find OOMKilled pods
kubectl get pods -A -o json | jq -r '
  .items[] |
  select(.status.containerStatuses != null) |
  .status.containerStatuses[] |
  select(.lastState.terminated.reason == "OOMKilled") |
  "\(.name) OOMKilled at \(.lastState.terminated.finishedAt)"'

# Node memory pressure
kubectl get nodes -o custom-columns=\
  'NAME:.metadata.name,STATUS:.status.conditions[-1].type,MEM-PRESS:.status.conditions[?(@.type=="MemoryPressure")].status'

# Top memory consumers
kubectl top pods -A --sort-by=memory | head -20
```

---

## Root Cause Categories

| Pattern | Likely Cause | Fix |
|---------|-------------|-----|
| Memory grows steadily over hours | Memory leak in application | Roll back + fix leak |
| Memory spikes at peak traffic | Insufficient limit for load | Increase limit |
| OOM on startup | JVM/Python heap init exceeds limit | Increase limit |
| Periodic OOM (every N hours) | Cache not evicting | Fix eviction policy |
| Multiple pods OOM same time | Node over-committed | Reduce node count or add nodes |

---

## Investigation Steps

### Step 1 — Collect memory data
```bash
POD="<pod-name>"
NS="<namespace>"

# Current container memory limits
kubectl get pod $POD -n $NS -o jsonpath='{.spec.containers[0].resources}' | jq .

# Memory at time of OOM (from events)
kubectl describe pod $POD -n $NS | grep -A5 "OOM\|memory"

# Node memory at OOM time
NODE=$(kubectl get pod $POD -n $NS -o jsonpath='{.spec.nodeName}')
kubectl describe node $NODE | grep -A10 "Allocated resources"
```

### Step 2 — Analyze memory trend
```bash
# Query Prometheus for memory growth (requires port-forward to prometheus:9090)
curl -s "http://localhost:9090/api/v1/query_range" \
  --data-urlencode "query=container_memory_working_set_bytes{namespace=\"$NS\",pod=~\"${NS}.*\"}" \
  --data-urlencode "start=$(date -d '2 hours ago' +%s)" \
  --data-urlencode "end=$(date +%s)" \
  --data-urlencode "step=60s" | \
  jq '.data.result[0].values | [.[] | {t: .[0] | todate, mb: (.[1] | tonumber / 1048576 | round)}]'
```

### Step 3 — Check for leak patterns in logs
```bash
# Look for memory-related log messages
kubectl logs $POD -n $NS --previous --tail=500 | \
  grep -iE "memory|heap|gc|garbage|leak|oom" | tail -20

# Python-specific: check for unbounded data structures
kubectl logs $POD -n $NS --previous --tail=100 | \
  grep -E "size=[0-9]{6,}|len=[0-9]{6,}"
```

---

## Resolution Paths

### Path A — Increase Memory Limit (immediate fix)
```bash
# Calculate new limit: current_limit * 1.5, round up to nearest 256Mi
NEW_LIMIT="1Gi"   # Adjust based on your calculation

kubectl patch deployment $NS -n $NS \
  --type='json' \
  -p="[{
    \"op\": \"replace\",
    \"path\": \"/spec/template/spec/containers/0/resources/limits/memory\",
    \"value\": \"${NEW_LIMIT}\"
  }, {
    \"op\": \"replace\",
    \"path\": \"/spec/template/spec/containers/0/resources/requests/memory\",
    \"value\": \"$(echo $NEW_LIMIT | sed 's/Gi//'| awk '{print int($1*0.5)"Gi"}')\"
  }]"

# Monitor after increase
kubectl top pods -n $NS -w
```

### Path B — Fix Memory Leak (permanent fix)
```bash
# 1. Identify which component is leaking (look for unbounded growth)
# Python services: check for global lists/dicts being appended without clear
# Node.js: check for event listener accumulation (process.on without removeListener)
# Go: check for goroutine leaks (goroutine count growing)

# 2. Roll back while fix is developed
kubectl rollout undo deployment/$NS -n $NS

# 3. After fix deployed, verify memory stabilizes
# Run load test for 30 mins and watch for growth
```

### Path C — Reduce Memory Pressure via Eviction Policy
```bash
# For Redis (common cause)
kubectl exec -n $NS deployment/$NS -- redis-cli CONFIG SET maxmemory 512mb
kubectl exec -n $NS deployment/$NS -- redis-cli CONFIG SET maxmemory-policy allkeys-lru
```

---

## Prevention

```yaml
# Always set BOTH requests and limits
resources:
  requests:
    memory: "256Mi"   # Scheduler uses this for placement
  limits:
    memory: "512Mi"   # OOMKill fires here — set 2x request

# Add Prometheus alert before OOM
- alert: PodMemoryHigh
  expr: container_memory_working_set_bytes / (container_spec_memory_limit_bytes > 0) > 0.85
  for: 5m
  annotations:
    summary: "Pod {{ $labels.pod }} memory at 85% — OOMKill risk"
```

---

## Related Playbooks
- [Pod Crash Loop](./POD_CRASH_LOOP.md)
- [Incident Response](../runbooks/INCIDENT_RESPONSE.md)
