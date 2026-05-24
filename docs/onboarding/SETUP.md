# Developer Onboarding Guide

Welcome to the **AI-Driven Secure GitOps Kubernetes Platform** team. This guide gets you from zero to fully productive in your local development environment.

---

## Prerequisites

Install the following tools before starting:

| Tool | Version | Install |
|------|---------|---------|
| Docker Desktop | ≥ 25.0 | https://docs.docker.com/get-docker/ |
| kubectl | ≥ 1.29 | `brew install kubectl` |
| Helm | ≥ 3.14 | `brew install helm` |
| Terraform | ≥ 1.7 | `brew install terraform` |
| ArgoCD CLI | ≥ 2.10 | `brew install argocd` |
| AWS CLI | ≥ 2.15 | https://aws.amazon.com/cli/ |
| Python | ≥ 3.11 | `brew install python@3.11` |
| Go | ≥ 1.21 | `brew install go` |
| Node.js | ≥ 20 | `brew install node` |
| Cosign | ≥ 2.2 | `brew install cosign` |
| Trivy | ≥ 0.49 | `brew install trivy` |
| kind | ≥ 0.22 | `brew install kind` |

---

## Quick Start (15 minutes)

```bash
# 1. Clone the repository
git clone https://github.com/your-org/ai-gitops-platform.git
cd ai-gitops-platform

# 2. Run the bootstrap script (installs missing tools)
chmod +x scripts/setup/bootstrap.sh
./scripts/setup/bootstrap.sh --local

# 3. Create local kind cluster with full platform stack
chmod +x scripts/setup/local-cluster.sh
./scripts/setup/local-cluster.sh

# 4. Verify everything is running
kubectl get pods -A | grep -v Completed
```

---

## Access Local Services

```bash
# ArgoCD UI — GitOps dashboard
kubectl port-forward svc/argocd-server -n argocd 8080:443 &
open https://localhost:8080
# Username: admin
# Password: $(kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath="{.data.password}" | base64 -d)

# Grafana — Metrics & dashboards
kubectl port-forward svc/prometheus-grafana -n monitoring 3000:80 &
open http://localhost:3000
# Username: admin / Password: admin

# Prometheus — Raw metrics
kubectl port-forward svc/prometheus-operated -n monitoring 9090:9090 &
open http://localhost:9090

# AIOps Engine API docs
kubectl port-forward svc/aiops-engine -n aiops 8000:8000 &
open http://localhost:8000/docs
```

---

## Local Development Workflow

### Running a Service Locally

```bash
# Auth Service (Go)
cd services/auth-service/src
go mod download
PORT=8080 JWT_SECRET=dev-secret go run main.go

# Payment Service (Node.js)
cd services/payment-service/src
npm install
NODE_ENV=development node index.js

# Notification Service (Python)
cd services/notification-service/src
pip install fastapi uvicorn httpx pydantic
uvicorn main:app --reload --port 8000

# AIOps Engine (Python)
cd services/aiops-engine
pip install -r requirements.txt
cp .env.example .env   # Fill in your OPENAI_API_KEY
uvicorn app.main:app --reload --port 8001
```

### Building Docker Images Locally

```bash
# Build a specific service
docker build -t auth-service:local services/auth-service/

# Scan before running
trivy image auth-service:local --severity HIGH,CRITICAL

# Run with docker compose
docker-compose up auth-service
```

### Running Tests

```bash
# AIOps Engine tests
cd services/aiops-engine
pip install pytest pytest-asyncio
pytest tests/ -v

# Auth service tests
cd services/auth-service/src
go test ./... -v

# Payment service tests
cd services/payment-service/src
npm test
```

---

## Git Workflow

We follow **trunk-based development** with short-lived feature branches.

```bash
# Always branch from main
git checkout main && git pull
git checkout -b feat/your-feature-name

# Commit with conventional commits format
git commit -m "feat(auth): add refresh token rotation"
git commit -m "fix(payment): handle Stripe timeout correctly"
git commit -m "docs(runbooks): add OOM investigation guide"

# Push and open PR
git push origin feat/your-feature-name
# PR requires: 1 approval + all CI checks green

# Never force-push to main
# Never commit directly to main
```

### Conventional Commit Types
| Type | Usage |
|------|-------|
| `feat` | New feature |
| `fix` | Bug fix |
| `docs` | Documentation |
| `chore` | Build/tooling changes |
| `test` | Test additions |
| `refactor` | Code restructure |
| `perf` | Performance improvement |
| `security` | Security fix |
| `ci` | CI/CD changes |

---

## Understanding the CI/CD Pipeline

Every push triggers `.github/workflows/ci-pipeline.yaml`:

```
1. detect-changes    — identifies which services changed
2. secret-scan       — Gitleaks scans for secrets (blocks merge if found)
3. sast              — Semgrep static analysis (OWASP Top 10)
4. iac-scan          — Trivy scans Terraform/Kubernetes configs
5. dependency-scan   — OWASP checks all dependencies
6. build-test        — unit + integration tests per service
7. container-scan    — Trivy scans the built Docker image
8. sign-image        — Cosign signs + attaches SBOM
9. update-gitops     — Updates helm values.yaml with new tag
```

**What causes CI to fail?**
- Any `HIGH` or `CRITICAL` vulnerability in container image
- Any secret detected in code or git history
- Semgrep SAST violations
- Unit test failures
- Image not signed (prod deployments)

---

## Adding a New Service

```bash
# 1. Create service directory
mkdir -p services/my-service/src

# 2. Add Dockerfile (non-root, multi-stage, HEALTHCHECK required)
cp services/notification-service/Dockerfile services/my-service/Dockerfile
# Edit as needed

# 3. Create Helm chart
cp -r helm/charts/auth-service helm/charts/my-service
# Update Chart.yaml and values.yaml

# 4. Create Kubernetes manifests
cp kubernetes/apps/auth-service/deployment.yaml \
   kubernetes/apps/my-service/deployment.yaml
# Update service name, ports, env vars

# 5. Add ArgoCD Application
# Edit kubernetes/gitops/argocd/applications.yaml
# Add new Application manifest pointing to helm/charts/my-service

# 6. Add namespace
# Edit kubernetes/base/namespaces/namespaces.yaml

# 7. Add NetworkPolicies
# Edit kubernetes/base/network-policies/network-policies.yaml

# 8. Open PR — CI will build and scan automatically
```

---

## Environment Variables Reference

Create `.env` in `services/aiops-engine/` for local dev:

```bash
# LLM (required for AI features)
LLM_PROVIDER=openai              # or: ollama
OPENAI_API_KEY=sk-...            # Get from 1Password: "OpenAI Dev Key"
OPENAI_MODEL=gpt-4o

# Optional: use local Ollama instead
# OLLAMA_BASE_URL=http://localhost:11434
# OLLAMA_MODEL=llama3.1:8b

# Kubernetes (local dev — uses your current kubeconfig)
K8S_IN_CLUSTER=false
K8S_KUBECONFIG_PATH=~/.kube/config

# Development settings
DEBUG=true
LOG_LEVEL=DEBUG
AUTO_REMEDIATION_ENABLED=false   # Safety: disable auto-remediation locally
REMEDIATION_DRY_RUN=true

# Prometheus (via port-forward)
PROMETHEUS_URL=http://localhost:9090
LOKI_URL=http://localhost:3100

# Disable external deps for pure local dev
REDIS_URL=redis://localhost:6379
CHROMA_HOST=localhost
```

---

## Useful Commands Reference

```bash
# View ArgoCD app status
argocd app list
argocd app get frontend-prod

# Watch pod logs across namespace
kubectl logs -n auth-service -l app.kubernetes.io/name=auth-service -f --tail=100

# Port-forward a service
kubectl port-forward svc/auth-service -n auth-service 8080:80

# Execute into a pod (debugging)
kubectl exec -it <pod> -n <namespace> -- sh

# Check resource usage
kubectl top pods -A --sort-by=memory
kubectl top nodes

# Describe a failing pod
kubectl describe pod <pod> -n <ns> | tail -30

# Check HPA status
kubectl get hpa -A

# Trigger AIOps log analysis manually
curl -X POST http://localhost:8001/api/v1/analysis/logs \
  -H "Content-Type: application/json" \
  -d '{"service":"auth-service","namespace":"auth-service","time_range_minutes":30}'

# Run failure simulation
./scripts/simulation/simulate-failures.sh crash-loop

# Run chaos tests (dry-run)
python3 scripts/simulation/chaos-scenarios.py run all --dry-run
```

---

## Getting Help

| Resource | Link |
|----------|------|
| Architecture guide | `docs/architecture/ARCHITECTURE.md` |
| Incident response | `docs/runbooks/INCIDENT_RESPONSE.md` |
| Deployment guide | `docs/runbooks/DEPLOYMENT.md` |
| Slack channel | `#platform-engineering` |
| On-call rotation | PagerDuty schedule |
| API docs | http://localhost:8000/docs (AIOps Engine) |
