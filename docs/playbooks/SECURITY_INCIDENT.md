# Playbook: Security Incident Response

**Trigger**: Falco CRITICAL alert, KyvernoPolicyViolation, Gitleaks finding
**Severity**: P1 — immediate response required
**Owner**: Security Team + On-call Engineer

> **ASSUME BREACH** — treat every Falco CRITICAL as real until proven otherwise.

---

## Immediate Actions (First 5 Minutes)

```bash
# 1. Identify the threat
kubectl logs -l app.kubernetes.io/name=falco -n falco --tail=50 | \
  grep -E "CRITICAL|WARNING" | tail -10

# 2. Get affected pod details
NS="<namespace>"
POD="<pod-name>"
kubectl describe pod $POD -n $NS
kubectl top pod $POD -n $NS

# 3. QUARANTINE IMMEDIATELY if CRITICAL
./scripts/remediation/quarantine-pod.sh $NS $POD

# 4. Page security team
curl -X POST "$PAGERDUTY_EVENTS_URL" \
  -H "Content-Type: application/json" \
  -d '{"routing_key":"'$PD_KEY'","event_action":"trigger",
       "payload":{"summary":"Security incident: '$POD' in '$NS'",
                  "severity":"critical","source":"falco"}}'
```

---

## Threat Classification Matrix

| Falco Rule | MITRE Technique | Severity | Immediate Action |
|------------|-----------------|----------|-----------------|
| Reverse Shell Detected | T1059.004 | CRITICAL | Quarantine pod |
| Crypto Mining Detected | T1496 | CRITICAL | Quarantine pod |
| Container Namespace Escape | T1611 | CRITICAL | Quarantine + cordon node |
| Privilege Escalation | T1548 | WARNING | Quarantine + investigate |
| Read Sensitive Files | T1083 | NOTICE | Investigate |
| K8s Secret Accessed | T1528 | NOTICE | Audit + rotate secrets |
| Payment Unexpected Connection | Exfiltration | CRITICAL | Quarantine + rotate all creds |

---

## Forensic Evidence Collection

```bash
INCIDENT_ID="sec-$(date -u +%Y%m%dT%H%M%S)"
EVIDENCE_DIR="/tmp/evidence-${INCIDENT_ID}"
mkdir -p $EVIDENCE_DIR

# Pod state
kubectl describe pod $POD -n $NS                  > $EVIDENCE_DIR/pod-describe.txt
kubectl get pod $POD -n $NS -o yaml               > $EVIDENCE_DIR/pod.yaml
kubectl logs $POD -n $NS --tail=5000              > $EVIDENCE_DIR/pod-logs.txt
kubectl logs $POD -n $NS --previous --tail=2000   > $EVIDENCE_DIR/pod-logs-prev.txt 2>/dev/null || true

# Namespace state
kubectl get all -n $NS                            > $EVIDENCE_DIR/ns-resources.txt
kubectl get events -n $NS --sort-by='.lastTimestamp' > $EVIDENCE_DIR/ns-events.txt
kubectl get networkpolicies -n $NS -o yaml        > $EVIDENCE_DIR/netpolicies.yaml

# Cluster-wide security state
kubectl get clusterrolebindings -o wide           > $EVIDENCE_DIR/clusterrolebindings.txt
kubectl auth can-i --list --as=system:serviceaccount:$NS:$NS > $EVIDENCE_DIR/sa-permissions.txt

# Falco alerts for this pod (last 1 hour)
kubectl logs -l app.kubernetes.io/name=falco -n falco \
  --since=1h | grep "$POD"                        > $EVIDENCE_DIR/falco-events.txt

# Save metadata
cat > $EVIDENCE_DIR/metadata.json <<JSON
{
  "incident_id": "$INCIDENT_ID",
  "pod": "$POD",
  "namespace": "$NS",
  "node": "$(kubectl get pod $POD -n $NS -o jsonpath='{.spec.nodeName}')",
  "image": "$(kubectl get pod $POD -n $NS -o jsonpath='{.spec.containers[0].image}')",
  "pod_ip": "$(kubectl get pod $POD -n $NS -o jsonpath='{.status.podIP}')",
  "collected_by": "$(whoami)",
  "collected_at": "$(date -u)"
}
JSON

echo "✅ Evidence saved to: $EVIDENCE_DIR"
ls -la $EVIDENCE_DIR
```

---

## Investigation Checklist

### Is It Real or False Positive?
```bash
# Review the Falco alert in full
kubectl logs -l app.kubernetes.io/name=falco -n falco | grep "$POD" | tail -5

# Check pod's expected behavior
# - Is this a debug/maintenance pod that might legitimately run shell?
# - Is the destination IP internal or external?
# - Was there a recent deployment that could explain the behavior?
```

### Network Activity
```bash
# Check active connections (via AIOps analysis)
curl -X POST http://aiops-engine.aiops.svc:8000/api/v1/analysis/threats \
  -H "Content-Type: application/json" \
  -d "{
    \"uuid\": \"$INCIDENT_ID\",
    \"output\": \"$(kubectl logs $POD -n $NS --tail=20 | tr '\n' ' ')\",
    \"priority\": \"CRITICAL\",
    \"rule\": \"Security Investigation\",
    \"output_fields\": {\"k8s.ns.name\": \"$NS\", \"k8s.pod.name\": \"$POD\"}
  }"
```

### Credential Exposure Check
```bash
# Check if service account token could have been stolen
SA=$(kubectl get pod $POD -n $NS -o jsonpath='{.spec.serviceAccountName}')
echo "Service Account: $SA"

# Review what the SA can do
kubectl auth can-i --list --as=system:serviceaccount:$NS:$SA

# If compromised, immediately rotate
kubectl delete secret -n $NS -l kubernetes.io/service-account.name=$SA
kubectl delete serviceaccount $SA -n $NS
kubectl create serviceaccount $SA -n $NS
```

---

## Containment Strategies

### Reverse Shell / Active Exploit
```bash
# 1. Quarantine pod (already done in immediate actions)
./scripts/remediation/quarantine-pod.sh $NS $POD

# 2. Scale down to 0 (prevent new pods with same image)
kubectl scale deployment <service> -n $NS --replicas=0

# 3. Block image in Kyverno
kubectl patch clusterpolicy disallow-latest-tag \
  --type=merge \
  -p '{"spec":{"rules":[{"name":"block-compromised-image","match":{"any":[{"resources":{"kinds":["Pod"]}}]},"validate":{"message":"Compromised image blocked","deny":{"conditions":[{"key":"{{ request.object.spec.containers[].image }}","operator":"Contains","value":"'$(kubectl get pod $POD -n $NS -o jsonpath='{.spec.containers[0].image}')'"
}]}}}]}}'
```

### Secret Rotation (if credentials were exposed)
```bash
# Rotate all secrets in affected namespace
for SECRET in $(kubectl get secrets -n $NS -o name); do
  echo "Review and rotate: $SECRET"
done

# Rotate AWS credentials if IRSA role was compromised
aws iam delete-role-policy --role-name <role-name> --policy-name <policy>
# Then re-create with new least-privilege policy
```

### Node Compromise (Container Escape Detected)
```bash
NODE=$(kubectl get pod $POD -n $NS -o jsonpath='{.spec.nodeName}')

# 1. Cordon (no new pods)
kubectl cordon $NODE

# 2. Drain (evict existing pods)
kubectl drain $NODE --ignore-daemonsets --delete-emptydir-data --grace-period=60

# 3. Terminate the EC2 instance (Auto Scaling Group will replace it)
INSTANCE_ID=$(kubectl get node $NODE -o jsonpath='{.spec.providerID}' | cut -d'/' -f5)
aws ec2 terminate-instances --instance-ids $INSTANCE_ID
```

---

## Post-Incident: Recovery

```bash
# 1. Deploy clean image (after security review)
kubectl scale deployment <service> -n $NS --replicas=3
kubectl rollout status deployment/<service> -n $NS

# 2. Remove quarantine NetworkPolicy
kubectl delete networkpolicy -n $NS -l "security.ai-gitops-platform.io/quarantine=true"

# 3. Verify service health
kubectl get pods -n $NS
curl -f https://api.ai-gitops-platform.io/api/${NS}/health

# 4. Close incident
curl -X PATCH http://aiops-engine.aiops.svc:8000/api/v1/incidents/<incident-id>/resolve
```

---

## Post-Incident Report Template

```markdown
## Security Incident Report: [INCIDENT_ID]

**Date**: [DATE]
**Severity**: [P1/P2]
**Affected Service**: [SERVICE/NAMESPACE]
**Falco Rule**: [RULE_NAME]

### Timeline
- HH:MM — Falco alert fired
- HH:MM — On-call paged
- HH:MM — Pod quarantined
- HH:MM — Investigation started
- HH:MM — Root cause identified
- HH:MM — Service restored
- HH:MM — Incident closed

### Root Cause
[Description]

### Impact
- Services affected:
- Duration:
- Data exposure: Yes/No

### Remediation Actions
1. [Action taken]
2. [Action taken]

### Prevention
1. [Control added]
2. [Rule/policy updated]
```
