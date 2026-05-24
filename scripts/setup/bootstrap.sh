#!/usr/bin/env bash
# =============================================================================
# Platform Bootstrap Script
# Installs all required tools and bootstraps the AI GitOps Platform locally.
# Supports: macOS (homebrew), Ubuntu/Debian (apt), Amazon Linux (yum)
# Usage: ./scripts/setup/bootstrap.sh [--local|--aws]
# =============================================================================
set -euo pipefail

MODE="${1:---local}"
PLATFORM_NAME="ai-gitops-platform"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"

# ─── Colors ──────────────────────────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
BLUE='\033[0;34m'; CYAN='\033[0;36m'; NC='\033[0m'

log()     { echo -e "${GREEN}[✓]${NC} $*"; }
info()    { echo -e "${BLUE}[i]${NC} $*"; }
warn()    { echo -e "${YELLOW}[!]${NC} $*"; }
error()   { echo -e "${RED}[✗]${NC} $*" >&2; }
section() { echo -e "\n${CYAN}══════════════════════════════════════${NC}"; echo -e "${CYAN}  $*${NC}"; echo -e "${CYAN}══════════════════════════════════════${NC}"; }

# ─── OS Detection ────────────────────────────────────────────────────────────
detect_os() {
  if [[ "$OSTYPE" == "darwin"* ]]; then
    echo "macos"
  elif [[ -f /etc/debian_version ]]; then
    echo "debian"
  elif [[ -f /etc/amazon-linux-release ]]; then
    echo "amazon"
  elif [[ -f /etc/redhat-release ]]; then
    echo "rhel"
  else
    echo "unknown"
  fi
}

OS=$(detect_os)
ARCH=$(uname -m | sed 's/x86_64/amd64/; s/aarch64/arm64/')

section "AI GitOps Platform Bootstrap (mode=${MODE}, os=${OS}, arch=${ARCH})"

# ─── Version Requirements ────────────────────────────────────────────────────
declare -A TOOL_VERSIONS=(
  [terraform]="1.7.0"
  [kubectl]="1.29.0"
  [helm]="3.14.0"
  [argocd]="2.10.0"
  [docker]="25.0.0"
  [aws]="2.15.0"
  [python3]="3.11.0"
  [go]="1.21.0"
  [node]="20.0.0"
  [cosign]="2.2.0"
  [trivy]="0.49.0"
)

check_tool() {
  local tool="$1"
  local min_version="${TOOL_VERSIONS[$tool]:-}"
  if command -v "$tool" &>/dev/null; then
    log "$tool found: $(command -v $tool)"
    return 0
  else
    warn "$tool NOT found — will install"
    return 1
  fi
}

# ─── Install Functions ────────────────────────────────────────────────────────
install_terraform() {
  info "Installing Terraform ${TOOL_VERSIONS[terraform]}..."
  local version="${TOOL_VERSIONS[terraform]}"
  local url="https://releases.hashicorp.com/terraform/${version}/terraform_${version}_linux_${ARCH}.zip"
  curl -fsSL "$url" -o /tmp/terraform.zip
  unzip -o /tmp/terraform.zip -d /tmp
  sudo mv /tmp/terraform /usr/local/bin/
  rm /tmp/terraform.zip
  log "Terraform $(terraform version -json | python3 -c 'import sys,json; print(json.load(sys.stdin)[\"terraform_version\"])')"
}

install_kubectl() {
  info "Installing kubectl..."
  local version="${TOOL_VERSIONS[kubectl]}"
  curl -fsSL "https://dl.k8s.io/release/v${version}/bin/linux/${ARCH}/kubectl" \
    -o /usr/local/bin/kubectl
  chmod +x /usr/local/bin/kubectl
  log "kubectl $(kubectl version --client -o json | python3 -c 'import sys,json; d=json.load(sys.stdin); print(d["clientVersion"]["gitVersion"])')"
}

install_helm() {
  info "Installing Helm..."
  curl -fsSL https://raw.githubusercontent.com/helm/helm/main/scripts/get-helm-3 | bash
  log "Helm $(helm version --short)"
}

install_argocd_cli() {
  info "Installing ArgoCD CLI..."
  local version="${TOOL_VERSIONS[argocd]}"
  curl -fsSL "https://github.com/argoproj/argo-cd/releases/download/v${version}/argocd-linux-${ARCH}" \
    -o /usr/local/bin/argocd
  chmod +x /usr/local/bin/argocd
  log "ArgoCD CLI $(argocd version --client --short 2>/dev/null || echo 'installed')"
}

install_cosign() {
  info "Installing Cosign..."
  local version="${TOOL_VERSIONS[cosign]}"
  curl -fsSL "https://github.com/sigstore/cosign/releases/download/v${version}/cosign-linux-${ARCH}" \
    -o /usr/local/bin/cosign
  chmod +x /usr/local/bin/cosign
  log "Cosign $(cosign version 2>/dev/null | head -1)"
}

install_trivy() {
  info "Installing Trivy..."
  curl -fsSL https://aquasecurity.github.io/trivy-repo/deb/public.key | \
    gpg --dearmor -o /usr/share/keyrings/trivy.gpg
  echo "deb [signed-by=/usr/share/keyrings/trivy.gpg] https://aquasecurity.github.io/trivy-repo/deb generic main" \
    | tee /etc/apt/sources.list.d/trivy.list
  apt-get update -qq && apt-get install -y trivy
  log "Trivy $(trivy --version | head -1)"
}

install_gitleaks() {
  info "Installing Gitleaks..."
  local version="8.18.2"
  curl -fsSL "https://github.com/gitleaks/gitleaks/releases/download/v${version}/gitleaks_${version}_linux_x64.tar.gz" \
    -o /tmp/gitleaks.tar.gz
  tar -xzf /tmp/gitleaks.tar.gz -C /tmp
  sudo mv /tmp/gitleaks /usr/local/bin/
  log "Gitleaks $(gitleaks version)"
}

# ─── Main Installation ────────────────────────────────────────────────────────
section "Checking & Installing Required Tools"

check_tool "terraform"  || install_terraform
check_tool "kubectl"    || install_kubectl
check_tool "helm"       || install_helm
check_tool "argocd"     || install_argocd_cli
check_tool "cosign"     || install_cosign
check_tool "trivy"      || install_trivy
check_tool "gitleaks"   || install_gitleaks
check_tool "docker"     || warn "Docker not found — install manually: https://docs.docker.com/get-docker/"
check_tool "aws"        || warn "AWS CLI not found — install: https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html"
check_tool "python3"    || warn "Python3 not found"
check_tool "go"         || warn "Go not found"
check_tool "node"       || warn "Node.js not found"

# ─── Helm Repositories ────────────────────────────────────────────────────────
section "Adding Helm Repositories"
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo add grafana              https://grafana.github.io/helm-charts
helm repo add falcosecurity        https://falcosecurity.github.io/charts
helm repo add kyverno              https://kyverno.github.io/kyverno/
helm repo add argoproj             https://argoproj.github.io/argo-helm
helm repo add bitnami              https://charts.bitnami.com/bitnami
helm repo update
log "Helm repos updated"

# ─── Local Mode: kind cluster ─────────────────────────────────────────────────
if [[ "$MODE" == "--local" ]]; then
  section "Local Development Setup"
  "${SCRIPT_DIR}/local-cluster.sh"
fi

# ─── AWS Mode ─────────────────────────────────────────────────────────────────
if [[ "$MODE" == "--aws" ]]; then
  section "AWS Deployment Checklist"
  info "Ensure the following before proceeding:"
  echo "  1. AWS credentials configured: aws configure --profile ${PLATFORM_NAME}"
  echo "  2. S3 bucket for TF state created manually first"
  echo "  3. Run: cd terraform/environments/prod && terraform init -backend-config=backend.hcl"
  echo "  4. Run: terraform plan -var-file=prod.tfvars"
  echo "  5. Run: terraform apply"
  echo "  6. Run: ./scripts/setup/deploy-platform.sh"
fi

section "Bootstrap Complete"
log "AI GitOps Platform bootstrap finished!"
echo ""
echo "  Next steps:"
echo "  - Local:  ./scripts/setup/local-cluster.sh"
echo "  - AWS:    cd terraform/environments/prod && terraform init"
echo "  - Docs:   cat docs/onboarding/SETUP.md"
