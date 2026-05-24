# Troubleshooting Guide

Common issues and their solutions when working with the AI GitOps Platform.

---

## ArgoCD Issues

### App stuck in "Syncing" state
```bash
# Check sync operation status
argocd app get <app-name> --output json | jq '.status.operationState'

# Force a hard refresh (re-fetches from Git)
argocd app get <app-name> --refresh --hard-refresh

# If stuck on pruning, check for finalizers
kubectl get all -n <namespace> -o json | jq '.items[].metadata.finalizers'

# Nuclear option: delete and re-sync
argocd app delete <app-name> --cascade=false
argocd app sync <app-name>
```

### "ComparisonError" in ArgoCD
```bash
# Usually a Helm rendering error — check with helm template
helm template <chart-dir> -f helm/charts/<service>/values.yaml 2>&1

# Check for invalid YAML
yamllint helm/charts/<service>/templates/
```

### Image signature verification failing
```bash
# Verify image was actually signed
cosign verify \
  --key cosign.pub \
  ACCOUNT.dkr.ecr.us-east-1.amazonaws.com/<service>:<tag> 2>&1

# If image is legitimate but unsigned (emergency), temporarily disable Kyverno policy
kubectl patch clusterpolicy verify-image-signatures \
  --type='json' \
  -p='[{"op":"replace","path":"/spec/validationFailureAction","value":"Audit"}]'
# REMEMBER to re-enable: value":"Enforce"
```

---

## Kubernetes Issues

### Pods in Pending state
```bash
# Check events for scheduling failures
kubectl describe pod <pod> -n <namespace> | grep -A20 "Events:"

# Common causes:
# 1. Insufficient resources
kubectl describe node | grep -A5 "Allocated resources"
kubectl top nodes

# 2. Taint mismatch
kubectl describe node | grep Taint
kubectl describe pod <pod> | grep Toleration

# 3. PVC not bound
kubectl get pvc -n <namespace>
kubectl describe pvc <pvc-name> -n <namespace>
```

### Kyverno blocking a deployment
```bash
# See why it was blocked
kubectl get events -n <namespace> | grep kyverno

# Check which policy blocked
kubectl describe pod <pod> -n <namespace> | grep "admission webhook"

# Test a manifest against policies
kyverno apply kubernetes/security/kyverno/policies.yaml \
  --resource kubernetes/apps/<service>/deployment.yaml

# Temporarily audit (not enforce) for debugging
kubectl patch clusterpolicy <policy-name> \
  --type='json' \
  -p='[{"op":"replace","path":"/spec/validationFailureAction","value":"Audit"}]'
```

### NetworkPolicy blocking traffic
```bash
# Test connectivity between pods
kubectl exec -it <source-pod> -n <source-ns> -- \
  wget -qO- http://<service>.<target-ns>.svc.cluster.local/health

# Visualize active policies
kubectl get networkpolicies -A -o yaml | grep -A20 "spec:"

# Temporarily allow all (DANGER — dev only)
kubectl apply -f - <<EOF
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: debug-allow-all
  namespace: <namespace>
spec:
  podSelector: {}
  policyTypes: [Ingress, Egress]
  ingress: [{}]
  egress: [{}]
EOF
# MUST delete after debugging: kubectl delete networkpolicy debug-allow-all -n <ns>
```

### HPA not scaling
```bash
# Check HPA status
kubectl describe hpa <name> -n <namespace>

# Common causes:
# 1. Metrics server not running
kubectl get deployment metrics-server -n kube-system

# 2. No resource requests set on deployment
kubectl get deployment <name> -n <ns> -o jsonpath='{.spec.template.spec.containers[0].resources}'

# 3. HPA min/max incorrectly set
kubectl get hpa -n <ns> -o yaml | grep -A5 "minReplicas\|maxReplicas"
```

---

## CI/CD Pipeline Issues

### Trivy scan failing but image seems clean
```bash
# Run scan locally to see full output
trivy image --severity HIGH,CRITICAL \
  ACCOUNT.dkr.ecr.us-east-1.amazonaws.com/<service>:<tag>

# Check if it's a false positive (known/accepted)
# Add to .trivyignore if justified:
echo "CVE-2023-XXXXX" >> .trivyignore

# Update base image if patched version available
# In Dockerfile: FROM python:3.11-slim  →  FROM python:3.11.9-slim
```

### Gitleaks finding false positives
```bash
# See what was detected
gitleaks detect --source . --verbose

# Add to .gitleaksignore if it's a test fixture or example
cat >> .gitleaksignore << EOF
# Test fixture, not a real secret
[sha of commit]
EOF
```

### GitHub Actions OIDC / AWS authentication failing
```bash
# Check the OIDC provider configuration in AWS
aws iam list-open-id-connect-providers

# Verify the role trust policy
aws iam get-role --role-name ai-gitops-platform-ci-role | \
  jq '.Role.AssumeRolePolicyDocument'

# Common issue: wrong GitHub repo/org in trust policy
# Trust policy should contain: "token.actions.githubusercontent.com:sub": "repo:your-org/ai-gitops-platform:*"
```

---

## AIOps Engine Issues

### LLM returning malformed JSON
```bash
# Check the raw response
curl -X POST http://localhost:8001/api/v1/analysis/logs \
  -H "Content-Type: application/json" \
  -d '{"service":"auth-service","namespace":"auth-service","time_range_minutes":5}' \
  -v 2>&1 | tail -50

# Increase temperature slightly for better JSON formatting
# In services/aiops-engine/app/core/config.py:
# OPENAI_TEMPERATURE: float = 0.2   (increase from 0.1)
```

### ChromaDB connection refused
```bash
# Check if ChromaDB is running
kubectl get pod -n aiops -l app=chromadb

# Port-forward for local testing
kubectl port-forward svc/chromadb -n aiops 8000:8000

# The AIOps engine degrades gracefully without ChromaDB
# Check logs for: "ChromaDB unavailable: ... Similarity search disabled"
```

### Kubernetes client unauthorized
```bash
# Check service account has correct ClusterRole
kubectl get clusterrolebinding aiops-reader-binding -o yaml

# Test permissions
kubectl auth can-i list pods -n auth-service \
  --as=system:serviceaccount:aiops:aiops-engine

# If missing, re-apply RBAC
kubectl apply -f kubernetes/base/rbac/rbac.yaml
```

---

## Terraform Issues

### State lock stuck
```bash
# Check who has the lock
aws dynamodb get-item \
  --table-name ai-gitops-platform-terraform-locks \
  --key '{"LockID":{"S":"prod/terraform.tfstate"}}'

# Force unlock (only if you're SURE it's orphaned)
terraform force-unlock <LOCK_ID>
```

### EKS node group update failing
```bash
# Check the node group update status
aws eks describe-nodegroup \
  --cluster-name ai-gitops-platform-prod \
  --nodegroup-name application

# If AMI update stuck, drain nodes manually first
kubectl cordon <node>
kubectl drain <node> --ignore-daemonsets --delete-emptydir-data
# Then retry terraform apply
```

---

## Monitoring Issues

### Prometheus targets down
```bash
# Check Prometheus targets
curl -s http://localhost:9090/api/v1/targets | jq '.data.activeTargets[] | select(.health=="down") | {job: .labels.job, error: .lastError}'

# Common: ServiceMonitor selector mismatch
kubectl get servicemonitor -n monitoring -o yaml | grep selector

# Re-check service labels match ServiceMonitor selector
kubectl get svc -n <namespace> --show-labels
```

### Grafana dashboard showing "No Data"
```bash
# 1. Verify Loki datasource
curl http://localhost:3000/api/datasources -u admin:admin | jq '.[].name'

# 2. Check Promtail is shipping logs
kubectl logs -l app=promtail -n monitoring --tail=50 | grep -E "error|warn"

# 3. Verify log format matches Loki query
kubectl logs -n auth-service -l app.kubernetes.io/name=auth-service --tail=5
# Should be JSON: {"level":"info","msg":"...","service":"auth-service"}
```

---

## Quick Diagnostics Script

```bash
#!/usr/bin/env bash
# Run: ./troubleshoot.sh <namespace>
NS="${1:-default}"
echo "=== Pods ===" && kubectl get pods -n $NS
echo "=== Events ===" && kubectl get events -n $NS --sort-by='.lastTimestamp' | tail -10
echo "=== HPA ===" && kubectl get hpa -n $NS
echo "=== Resources ===" && kubectl top pods -n $NS 2>/dev/null || echo "metrics-server unavailable"
echo "=== ArgoCD ===" && argocd app list 2>/dev/null || echo "argocd CLI not connected"
```
