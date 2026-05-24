#!/usr/bin/env bash
# =============================================================================
# Local Kubernetes Cluster Setup using kind
# Creates a multi-node kind cluster and deploys the full platform stack
# =============================================================================
set -euo pipefail

CLUSTER_NAME="ai-gitops-platform-local"
KIND_VERSION="0.22.0"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"

GREEN='\033[0;32m'; BLUE='\033[0;34m'; CYAN='\033[0;36m'; NC='\033[0m'
log()     { echo -e "${GREEN}[✓]${NC} $*"; }
info()    { echo -e "${BLUE}[i]${NC} $*"; }
section() { echo -e "\n${CYAN}══ $* ══${NC}"; }

# ─── Install kind ────────────────────────────────────────────────────────────
install_kind() {
  info "Installing kind ${KIND_VERSION}..."
  ARCH=$(uname -m | sed 's/x86_64/amd64/; s/aarch64/arm64/')
  curl -fsSL "https://kind.sigs.k8s.io/dl/v${KIND_VERSION}/kind-linux-${ARCH}" \
    -o /usr/local/bin/kind
  chmod +x /usr/local/bin/kind
  log "kind $(kind --version)"
}

command -v kind &>/dev/null || install_kind

# ─── Kind Cluster Config ─────────────────────────────────────────────────────
section "Creating kind cluster: ${CLUSTER_NAME}"

if kind get clusters 2>/dev/null | grep -q "^${CLUSTER_NAME}$"; then
  info "Cluster ${CLUSTER_NAME} already exists — skipping creation"
else
  cat <<EOF | kind create cluster --name "${CLUSTER_NAME}" --config=-
kind: Cluster
apiVersion: kind.x-k8s.io/v1alpha4
nodes:
  - role: control-plane
    kubeadmConfigPatches:
      - |
        kind: InitConfiguration
        nodeRegistration:
          kubeletExtraArgs:
            node-labels: "ingress-ready=true"
    extraPortMappings:
      - containerPort: 80
        hostPort: 8080
        protocol: TCP
      - containerPort: 443
        hostPort: 8443
        protocol: TCP
  - role: worker
    labels:
      role: application
  - role: worker
    labels:
      role: application
  - role: worker
    labels:
      role: system
EOF
  log "Kind cluster created"
fi

kubectl cluster-info --context "kind-${CLUSTER_NAME}"

# ─── Core Platform Components ─────────────────────────────────────────────────
section "Installing NGINX Ingress Controller"
kubectl apply -f https://raw.githubusercontent.com/kubernetes/ingress-nginx/main/deploy/static/provider/kind/deploy.yaml
kubectl wait --namespace ingress-nginx \
  --for=condition=ready pod \
  --selector=app.kubernetes.io/component=controller \
  --timeout=90s
log "NGINX Ingress ready"

section "Installing cert-manager"
kubectl apply -f https://github.com/cert-manager/cert-manager/releases/download/v1.14.4/cert-manager.yaml
kubectl wait --namespace cert-manager \
  --for=condition=ready pod --all \
  --timeout=120s
log "cert-manager ready"

section "Installing ArgoCD"
kubectl create namespace argocd --dry-run=client -o yaml | kubectl apply -f -
kubectl apply -n argocd \
  -f https://raw.githubusercontent.com/argoproj/argo-cd/v2.10.0/manifests/install.yaml
kubectl wait --namespace argocd \
  --for=condition=ready pod --all \
  --timeout=180s
log "ArgoCD ready"

# Get initial admin password
ARGOCD_PASSWORD=$(kubectl -n argocd get secret argocd-initial-admin-secret \
  -o jsonpath="{.data.password}" | base64 -d)
info "ArgoCD admin password: ${ARGOCD_PASSWORD}"
info "ArgoCD UI: kubectl port-forward svc/argocd-server -n argocd 8080:443"

section "Applying Base Kubernetes Resources"
kubectl apply -f "${ROOT_DIR}/kubernetes/base/namespaces/"
kubectl apply -f "${ROOT_DIR}/kubernetes/base/rbac/"
kubectl apply -f "${ROOT_DIR}/kubernetes/base/network-policies/"
log "Base resources applied"

section "Installing Kyverno"
helm upgrade --install kyverno kyverno/kyverno \
  --namespace kyverno --create-namespace \
  --set replicaCount=1 \
  --wait --timeout 120s
kubectl apply -f "${ROOT_DIR}/kubernetes/security/kyverno/"
log "Kyverno policies installed"

section "Installing Monitoring Stack"
helm upgrade --install prometheus prometheus-community/kube-prometheus-stack \
  --namespace monitoring --create-namespace \
  -f "${ROOT_DIR}/kubernetes/monitoring/prometheus/values.yaml" \
  --set prometheus.prometheusSpec.retention=24h \
  --set alertmanager.enabled=true \
  --set grafana.adminPassword=admin \
  --timeout 300s
log "Prometheus stack installed"

helm upgrade --install loki grafana/loki-stack \
  --namespace monitoring \
  -f "${ROOT_DIR}/kubernetes/monitoring/loki/values.yaml" \
  --set loki.persistence.enabled=false \
  --timeout 120s
log "Loki installed"

section "Installing Falco"
helm upgrade --install falco falcosecurity/falco \
  --namespace falco --create-namespace \
  --set driver.kind=modern-bpf \
  --set falcosidekick.enabled=true \
  --timeout 180s || warn "Falco requires kernel headers — skipping in local env"

section "Bootstrap Complete!"
log "Local platform is ready"
echo ""
echo "  Services:"
echo "  ArgoCD:    kubectl port-forward svc/argocd-server -n argocd 8080:443"
echo "  Grafana:   kubectl port-forward svc/prometheus-grafana -n monitoring 3000:80"
echo "  Prometheus: kubectl port-forward svc/prometheus-operated -n monitoring 9090:9090"
echo ""
echo "  Apply ArgoCD apps: kubectl apply -f ${ROOT_DIR}/kubernetes/gitops/argocd/"
