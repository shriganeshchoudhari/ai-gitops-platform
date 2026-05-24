# =============================================================================
# AI GitOps Platform — Makefile
# Usage: make <target>
# =============================================================================

.PHONY: help bootstrap local-up local-down build test scan deploy rollback simulate docs

SERVICES         := frontend auth-service payment-service notification-service aiops-engine
CLUSTER_NAME     := ai-gitops-platform-local
ECR_REGISTRY     ?= $(AWS_ACCOUNT_ID).dkr.ecr.us-east-1.amazonaws.com
IMAGE_TAG        ?= $(shell git rev-parse --short HEAD)
NAMESPACE        ?= default

# ─── Colors ──────────────────────────────────────────────────────────────────
RED    := \033[0;31m
GREEN  := \033[0;32m
YELLOW := \033[1;33m
CYAN   := \033[0;36m
NC     := \033[0m

help: ## Show this help
	@echo ""
	@echo "$(CYAN)AI GitOps Platform — Make Targets$(NC)"
	@echo "──────────────────────────────────────────────────────"
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | \
		awk 'BEGIN {FS = ":.*?## "}; {printf "  $(GREEN)%-25s$(NC) %s\n", $$1, $$2}'
	@echo ""

# ─── Setup ───────────────────────────────────────────────────────────────────
bootstrap: ## Install all required tools (runs bootstrap.sh)
	@chmod +x scripts/setup/bootstrap.sh
	@./scripts/setup/bootstrap.sh --local

local-up: ## Start local kind cluster with full platform stack
	@chmod +x scripts/setup/local-cluster.sh
	@./scripts/setup/local-cluster.sh

local-down: ## Destroy local kind cluster
	@kind delete cluster --name $(CLUSTER_NAME)
	@echo "$(GREEN)✓ Local cluster deleted$(NC)"

# ─── Build ───────────────────────────────────────────────────────────────────
build: ## Build all Docker images
	@for svc in $(SERVICES); do \
		echo "$(CYAN)Building $$svc:$(IMAGE_TAG)...$(NC)"; \
		docker build \
			--build-arg VERSION=$(IMAGE_TAG) \
			--build-arg GIT_COMMIT=$(shell git rev-parse HEAD) \
			--build-arg BUILD_DATE=$(shell date -u +%Y-%m-%dT%H:%M:%SZ) \
			-t $(ECR_REGISTRY)/$$svc:$(IMAGE_TAG) \
			-t $(ECR_REGISTRY)/$$svc:latest \
			services/$$svc/ \
			&& echo "$(GREEN)✓ $$svc built$(NC)" \
			|| (echo "$(RED)✗ $$svc failed$(NC)" && exit 1); \
	done

build-service: ## Build a single service: make build-service SERVICE=auth-service
	@docker build \
		--build-arg VERSION=$(IMAGE_TAG) \
		-t $(ECR_REGISTRY)/$(SERVICE):$(IMAGE_TAG) \
		services/$(SERVICE)/
	@echo "$(GREEN)✓ $(SERVICE):$(IMAGE_TAG) built$(NC)"

# ─── Test ────────────────────────────────────────────────────────────────────
test: ## Run all tests
	@echo "$(CYAN)Running AIOps Engine tests...$(NC)"
	@cd services/aiops-engine && python -m pytest tests/ -v --tb=short
	@echo "$(CYAN)Running Auth Service tests...$(NC)"
	@cd services/auth-service/src && go test ./... -v
	@echo "$(CYAN)Running Payment Service tests...$(NC)"
	@cd services/payment-service/src && npm test
	@echo "$(GREEN)✓ All tests passed$(NC)"

test-aiops: ## Run AIOps Engine tests only
	@cd services/aiops-engine && python -m pytest tests/ -v --tb=short

test-auth: ## Run Auth Service tests only
	@cd services/auth-service/src && go test ./... -v

# ─── Security ────────────────────────────────────────────────────────────────
scan: ## Run security scans on all built images
	@for svc in $(SERVICES); do \
		echo "$(CYAN)Scanning $$svc...$(NC)"; \
		trivy image $(ECR_REGISTRY)/$$svc:$(IMAGE_TAG) \
			--severity HIGH,CRITICAL \
			--exit-code 1 \
			|| echo "$(RED)✗ $$svc has vulnerabilities$(NC)"; \
	done

scan-iac: ## Scan infrastructure as code with Trivy
	@trivy config . --severity HIGH,CRITICAL

scan-secrets: ## Scan for secrets with Gitleaks
	@gitleaks detect --source . --verbose

validate-policies: ## Validate Kyverno policies with test cases
	@kyverno test . --policy kubernetes/security/kyverno/policies.yaml || true

# ─── Deploy ──────────────────────────────────────────────────────────────────
argocd-sync: ## Sync all ArgoCD applications
	@for svc in $(SERVICES); do \
		argocd app sync $$svc-prod --prune || true; \
	done

rollback: ## Emergency rollback: make rollback SERVICE=auth-service ENV=prod
	@gh workflow run rollback.yaml \
		-f service=$(SERVICE) \
		-f environment=$(ENV) \
		-f target_revision=previous \
		-f reason="Manual rollback via make"

# ─── Simulation ──────────────────────────────────────────────────────────────
simulate: ## Run failure simulation: make simulate SCENARIO=crash-loop
	@chmod +x scripts/simulation/simulate-failures.sh
	@./scripts/simulation/simulate-failures.sh $(SCENARIO)

chaos: ## Run chaos engineering tests: make chaos SCENARIO=all
	@python3 scripts/simulation/chaos-scenarios.py run $(or $(SCENARIO),all) --dry-run

# ─── Monitoring ──────────────────────────────────────────────────────────────
port-forward: ## Start port-forwards for all monitoring tools
	@kubectl port-forward svc/argocd-server -n argocd 8080:443 &
	@kubectl port-forward svc/prometheus-grafana -n monitoring 3000:80 &
	@kubectl port-forward svc/prometheus-operated -n monitoring 9090:9090 &
	@kubectl port-forward svc/aiops-engine -n aiops 8001:8000 &
	@echo "$(GREEN)Port forwards started:$(NC)"
	@echo "  ArgoCD:     https://localhost:8080"
	@echo "  Grafana:    http://localhost:3000"
	@echo "  Prometheus: http://localhost:9090"
	@echo "  AIOps:      http://localhost:8001/docs"

# ─── Docker Compose (local dev) ──────────────────────────────────────────────
compose-up: ## Start full local stack with docker-compose
	@docker-compose up -d
	@echo "$(GREEN)✓ Local stack running$(NC)"
	@docker-compose ps

compose-down: ## Stop docker-compose stack
	@docker-compose down -v
	@echo "$(GREEN)✓ Local stack stopped$(NC)"

compose-logs: ## Follow logs for all services
	@docker-compose logs -f --tail=100

# ─── Docs ────────────────────────────────────────────────────────────────────
docs: ## Open documentation index
	@echo "$(CYAN)Documentation:$(NC)"
	@echo "  Architecture: docs/architecture/ARCHITECTURE.md"
	@echo "  Setup:        docs/onboarding/SETUP.md"
	@echo "  Runbooks:     docs/runbooks/"
	@echo "  Playbooks:    docs/playbooks/"

# ─── Cleanup ─────────────────────────────────────────────────────────────────
clean: ## Remove built artifacts and temp files
	@find . -name "__pycache__" -type d -exec rm -rf {} + 2>/dev/null || true
	@find . -name "*.pyc" -delete 2>/dev/null || true
	@find . -name "node_modules" -type d -exec rm -rf {} + 2>/dev/null || true
	@rm -rf /tmp/evidence-* /tmp/quarantine-* /tmp/chaos-report-* 2>/dev/null || true
	@echo "$(GREEN)✓ Cleaned$(NC)"
