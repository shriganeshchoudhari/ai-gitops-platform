#!/usr/bin/env bash
# =============================================================================
# Emergency Pod Quarantine Script
# Immediately isolates a compromised pod from all network traffic
# and removes it from service endpoints.
#
# Usage:
#   ./scripts/remediation/quarantine-pod.sh <namespace> <pod-name> [--dry-run]
#
# Example:
#   ./quarantine-pod.sh payment-service payment-service-abc123 --dry-run
# =============================================================================
set -euo pipefail

NAMESPACE="${1:-}"
POD_NAME="${2:-}"
DRY_RUN="${3:-}"

RED='\033[0;31m'; YELLOW='\033[1;33m'; GREEN='\033[0;32m'
CYAN='\033[0;36m'; NC='\033[0m'
alert()  { echo -e "${RED}[SECURITY]${NC} $*"; }
warn()   { echo -e "${YELLOW}[!]${NC} $*"; }
log()    { echo -e "${GREEN}[✓]${NC} $*"; }
info()   { echo -e "${CYAN}[i]${NC} $*"; }

# ─── Validation ──────────────────────────────────────────────────────────────
if [[ -z "$NAMESPACE" || -z "$POD_NAME" ]]; then
  echo "Usage: $0 <namespace> <pod-name> [--dry-run]"
  echo "Example: $0 payment-service payment-service-abc123 --dry-run"
  exit 1
fi

if ! kubectl get pod "$POD_NAME" -n "$NAMESPACE" &>/dev/null; then
  echo "ERROR: Pod $NAMESPACE/$POD_NAME not found"
  exit 1
fi

TIMESTAMP=$(date -u +"%Y%m%dT%H%M%SZ")
INCIDENT_ID="sec-quarantine-${TIMESTAMP}"

alert "═══════════════════════════════════════════════════"
alert "  SECURITY QUARANTINE INITIATED"
alert "  Pod:       ${NAMESPACE}/${POD_NAME}"
alert "  Time:      $(date -u)"
alert "  Incident:  ${INCIDENT_ID}"
alert "  Dry-run:   ${DRY_RUN:-false}"
alert "═══════════════════════════════════════════════════"

run() {
  if [[ "$DRY_RUN" == "--dry-run" ]]; then
    warn "DRY RUN: $*"
  else
    info "Executing: $*"
    eval "$*"
  fi
}

# ─── Step 1: Capture forensic evidence first ─────────────────────────────────
info ""
info "STEP 1: Capturing forensic evidence..."

EVIDENCE_DIR="/tmp/quarantine-${INCIDENT_ID}"
mkdir -p "$EVIDENCE_DIR"

info "  Saving pod description..."
kubectl describe pod "$POD_NAME" -n "$NAMESPACE" > "${EVIDENCE_DIR}/pod-describe.txt" 2>&1 || true

info "  Saving pod logs (last 2000 lines)..."
kubectl logs "$POD_NAME" -n "$NAMESPACE" --tail=2000 > "${EVIDENCE_DIR}/pod-logs.txt" 2>&1 || true
kubectl logs "$POD_NAME" -n "$NAMESPACE" --previous --tail=500 > "${EVIDENCE_DIR}/pod-logs-prev.txt" 2>&1 || true

info "  Saving pod YAML..."
kubectl get pod "$POD_NAME" -n "$NAMESPACE" -o yaml > "${EVIDENCE_DIR}/pod.yaml" 2>&1 || true

info "  Saving namespace events..."
kubectl get events -n "$NAMESPACE" --sort-by='.lastTimestamp' > "${EVIDENCE_DIR}/events.txt" 2>&1 || true

# Get pod metadata for the incident report
POD_IP=$(kubectl get pod "$POD_NAME" -n "$NAMESPACE" -o jsonpath='{.status.podIP}' 2>/dev/null || echo "unknown")
NODE_NAME=$(kubectl get pod "$POD_NAME" -n "$NAMESPACE" -o jsonpath='{.spec.nodeName}' 2>/dev/null || echo "unknown")
IMAGE=$(kubectl get pod "$POD_NAME" -n "$NAMESPACE" -o jsonpath='{.spec.containers[0].image}' 2>/dev/null || echo "unknown")

cat > "${EVIDENCE_DIR}/incident-report.json" <<EOF
{
  "incident_id": "${INCIDENT_ID}",
  "timestamp":   "${TIMESTAMP}",
  "pod": {
    "name":      "${POD_NAME}",
    "namespace": "${NAMESPACE}",
    "pod_ip":    "${POD_IP}",
    "node":      "${NODE_NAME}",
    "image":     "${IMAGE}"
  },
  "action":      "quarantine",
  "operator":    "$(whoami)",
  "hostname":    "$(hostname)"
}
EOF

log "Evidence saved to: ${EVIDENCE_DIR}/"

# ─── Step 2: Remove pod from service endpoints ────────────────────────────────
info ""
info "STEP 2: Removing pod from service endpoints (label change)..."
run "kubectl label pod '$POD_NAME' -n '$NAMESPACE' quarantine=true --overwrite"
run "kubectl label pod '$POD_NAME' -n '$NAMESPACE' 'app.kubernetes.io/name'-  --overwrite 2>/dev/null || true"
log "Pod removed from service selector"

# ─── Step 3: Apply deny-all NetworkPolicy ────────────────────────────────────
info ""
info "STEP 3: Applying deny-all NetworkPolicy to quarantine label..."
NETPOL_NAME="quarantine-${POD_NAME:0:40}"

run "kubectl apply -f - <<'NETPOL'
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: ${NETPOL_NAME}
  namespace: ${NAMESPACE}
  labels:
    security.ai-gitops-platform.io/quarantine: \"true\"
    security.ai-gitops-platform.io/incident: \"${INCIDENT_ID}\"
spec:
  podSelector:
    matchLabels:
      quarantine: \"true\"
  policyTypes:
    - Ingress
    - Egress
  ingress: []
  egress:  []
NETPOL"

log "Deny-all NetworkPolicy applied: ${NETPOL_NAME}"

# ─── Step 4: Cordon the node (optional for node-level compromise) ─────────────
info ""
info "STEP 4: Optionally cordon the node to prevent new pods..."
warn "Node cordoning NOT performed automatically — run manually if needed:"
warn "  kubectl cordon ${NODE_NAME}"

# ─── Step 5: Notify ───────────────────────────────────────────────────────────
info ""
info "STEP 5: Notifying security team..."
if [[ -n "${SLACK_WEBHOOK_URL:-}" ]]; then
  run "curl -s -X POST '${SLACK_WEBHOOK_URL}' \
    -H 'Content-type: application/json' \
    --data '{
      \"attachments\": [{
        \"color\": \"danger\",
        \"title\": \"🚨 SECURITY: Pod Quarantined\",
        \"fields\": [
          {\"title\": \"Pod\",       \"value\": \"${NAMESPACE}/${POD_NAME}\", \"short\": true},
          {\"title\": \"Node\",      \"value\": \"${NODE_NAME}\",             \"short\": true},
          {\"title\": \"Image\",     \"value\": \"${IMAGE}\",                 \"short\": false},
          {\"title\": \"Incident\",  \"value\": \"${INCIDENT_ID}\",           \"short\": true},
          {\"title\": \"Evidence\",  \"value\": \"${EVIDENCE_DIR}/\",         \"short\": false}
        ]
      }]
    }'"
fi

# ─── Summary ──────────────────────────────────────────────────────────────────
echo ""
alert "═══════════════════════════════════════════════════"
alert "  QUARANTINE COMPLETE"
log   "  ✓ Pod removed from service endpoints"
log   "  ✓ Deny-all NetworkPolicy applied"
log   "  ✓ Forensic evidence saved"
info  ""
info  "  Pod is now ISOLATED. Next steps:"
info  "  1. Investigate: cat ${EVIDENCE_DIR}/pod-logs.txt"
info  "  2. Report:      cat ${EVIDENCE_DIR}/incident-report.json"
info  "  3. Delete pod:  kubectl delete pod ${POD_NAME} -n ${NAMESPACE}"
info  "  4. Review:      kubectl describe networkpolicy ${NETPOL_NAME} -n ${NAMESPACE}"
alert "═══════════════════════════════════════════════════"
