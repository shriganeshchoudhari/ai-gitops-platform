# Architecture Guide — AI-Driven Secure GitOps Kubernetes Platform

## Overview

This platform is a production-grade, cloud-native architecture that integrates DevSecOps, GitOps, AIOps, and self-healing automation on AWS EKS. Every component is chosen to satisfy specific operational requirements and fits into a coherent whole.

---

## Architectural Principles

| Principle | Implementation |
|-----------|----------------|
| **GitOps = single source of truth** | All cluster state declared in Git; ArgoCD enforces convergence |
| **Defense in depth** | 7 security layers from supply chain to runtime |
| **Observability by default** | Every service emits metrics, structured logs, and traces |
| **AI-augmented operations** | LLM-based RCA reduces MTTR from hours to minutes |
| **Self-healing** | Automated remediation for known failure patterns |
| **Everything is code** | Infrastructure, policies, dashboards, runbooks in version control |

---

## System Layers

```
┌─────────────────────────────────────────────────────────────────────┐
│  LAYER 0: DEVELOPER EXPERIENCE                                      │
│  Git push → GitHub Actions → Automated quality gates                │
└────────────────────────────┬────────────────────────────────────────┘
                             │
┌────────────────────────────▼────────────────────────────────────────┐
│  LAYER 1: CI/CD PIPELINE (GitHub Actions)                           │
│  Secret scan → SAST → Dependency scan → Build → Container scan →    │
│  Image sign (Cosign) → Push ECR → Update GitOps manifests          │
└────────────────────────────┬────────────────────────────────────────┘
                             │
┌────────────────────────────▼────────────────────────────────────────┐
│  LAYER 2: GITOPS (ArgoCD)                                           │
│  App-of-Apps pattern → Sync wave ordering → Drift detection →       │
│  Auto-sync with self-heal → Rollback on failure                     │
└────────────────────────────┬────────────────────────────────────────┘
                             │
┌────────────────────────────▼────────────────────────────────────────┐
│  LAYER 3: ADMISSION CONTROL                                         │
│  Kyverno policies (image verify, resource limits, non-root) →       │
│  OPA Gatekeeper (label requirements) → PSA (restricted/baseline)    │
└────────────────────────────┬────────────────────────────────────────┘
                             │
┌────────────────────────────▼────────────────────────────────────────┐
│  LAYER 4: KUBERNETES WORKLOADS                                      │
│  frontend | auth-service | payment-service | notification-service   │
│  All: non-root, read-only FS, seccomp, NetworkPolicies, HPA, PDB    │
└────────────────────────────┬────────────────────────────────────────┘
                             │
┌────────────────────────────▼────────────────────────────────────────┐
│  LAYER 5: RUNTIME SECURITY (Falco)                                  │
│  eBPF syscall monitoring → Custom rules → falcosidekick webhook →   │
│  AIOps Engine → Quarantine or alert                                 │
└────────────────────────────┬────────────────────────────────────────┘
                             │
┌────────────────────────────▼────────────────────────────────────────┐
│  LAYER 6: OBSERVABILITY                                             │
│  Prometheus (metrics) → Loki (logs) → Jaeger (traces) →            │
│  Grafana (dashboards) → Alertmanager (routing)                      │
└────────────────────────────┬────────────────────────────────────────┘
                             │
┌────────────────────────────▼────────────────────────────────────────┐
│  LAYER 7: AIOPS ENGINE                                              │
│  Event ingestion → Anomaly detection → LLM RCA → Remediation →     │
│  Vector DB (incident memory) → Notification                         │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Infrastructure Architecture

### AWS Account Structure
```
AWS Account
├── VPC (10.0.0.0/16)
│   ├── Public Subnets  (us-east-1a/b/c) — Load balancers only
│   ├── Private Subnets (us-east-1a/b/c) — EKS nodes
│   ├── NAT Gateways    (one per AZ for HA)
│   └── VPC Endpoints   (ECR, S3 — avoid NAT costs)
├── EKS Cluster
│   ├── Node Group: system   (m6i.xlarge × 2-4,  ON_DEMAND, tainted)
│   ├── Node Group: app      (m6i.2xlarge × 3-10, ON_DEMAND)
│   └── Node Group: spot     (m6i.xlarge × 0-20,  SPOT, fault-tolerant workloads)
├── ECR Repositories (one per service, image scanning enabled)
├── S3 Buckets       (terraform-state, artifacts, audit-logs)
├── KMS Keys         (EKS secrets, S3, EBS)
└── IAM Roles        (IRSA: per service account, least privilege)
```

### Networking Design
- **Zero-trust within cluster**: Default-deny NetworkPolicies, explicit allow rules only
- **External access**: NGINX Ingress → TLS termination → ClusterIP services
- **Service-to-service**: NetworkPolicies enforce allowed communication matrix
- **No NodePort exposure**: All external access via Ingress or LoadBalancer type services

---

## CI/CD Pipeline Architecture

```
Developer pushes code
        │
        ▼
┌───────────────────────────────────────────────────────┐
│  GitHub Actions — ci-pipeline.yaml                    │
│                                                       │
│  Parallel gates:                                      │
│  ├── Gitleaks (secret scanning)                       │
│  ├── Semgrep  (SAST, OWASP Top 10)                   │
│  └── Trivy   (IaC scanning)                           │
│                                                       │
│  Sequential gates:                                    │
│  1. Unit + integration tests                          │
│  2. OWASP Dependency Check                           │
│  3. Docker build (multi-stage, SBOM generated)        │
│  4. Trivy container scan (block on CRITICAL)          │
│  5. Push to ECR (only if all gates pass)              │
│  6. Cosign image signing + SBOM attestation           │
│  7. Update Helm values.yaml with new tag (GitOps)     │
└───────────────────────────────────────────────────────┘
        │
        ▼ (ArgoCD detects change in Git)
┌───────────────────────────────────────────────────────┐
│  cd-pipeline.yaml                                     │
│  1. Deploy to staging (auto)                          │
│  2. Run smoke tests                                   │
│  3. Approval gate for prod                            │
│  4. Canary deploy: 10% → 30% → 100%                  │
│  5. Monitor error rate at each step                   │
│  6. Auto-rollback if error rate > 5%                  │
└───────────────────────────────────────────────────────┘
```

---

## AIOps Engine Architecture

```
Event Sources                Processing               Actions
─────────────────────────────────────────────────────────────────
Falco alerts   ──┐
Prom alerts    ──┼──► Event Router ──► Deduplication (Redis TTL)
K8s Events     ──┘          │
                            ▼
                    Incident Correlator
                    (groups related events)
                            │
                    ┌───────┴──────────┐
                    ▼                  ▼
             Anomaly Detector    AI Analyzer (LLM)
             (Isolation Forest   (LangChain + GPT-4)
              + Z-score)                │
                    │                  ▼
                    └──────► Root Cause Analysis
                                       │
                            Vector DB similarity search
                            (find past similar incidents)
                                       │
                    ┌──────────────────▼────────────────────┐
                    │         Remediation Engine            │
                    │  rollback | scale | quarantine | alert │
                    └───────────────────────────────────────┘
```

### AI Prompt Engineering Strategy
- **System prompt**: Role-based (SRE with 15 years experience)
- **Context injection**: Logs (last 200 lines) + metrics + K8s events + past incidents
- **Temperature**: 0.1 (low randomness for deterministic RCA)
- **Output format**: Structured JSON for reliable downstream parsing
- **Fallback**: Deterministic rules for known patterns; LLM only for novel situations

---

## Security Architecture

### Supply Chain Security
```
Code → SAST (Semgrep) → Dependencies (OWASP) → Build → Trivy Scan
                                                           │
                                                    Cosign Sign
                                                           │
                                                    SBOM Attest
                                                           │
                                                  ECR Push (signed)
                                                           │
                                            Kyverno verifyImages policy
                                            (blocks unsigned images at deploy)
```

### Defense-in-Depth Matrix

| Threat | Control Layer | Tool |
|--------|--------------|------|
| Vulnerable dependencies | CI gate | OWASP Dependency Check |
| Secrets in code | Pre-push + CI | Gitleaks |
| Container vulnerabilities | CI gate | Trivy |
| Unsigned images | Admission | Kyverno + Cosign |
| Privileged pods | Admission | Kyverno + PSA |
| Missing resource limits | Admission | Kyverno |
| Lateral movement | Runtime network | NetworkPolicies |
| Privilege escalation | Runtime | Falco + seccomp |
| Reverse shell | Runtime | Falco |
| Crypto mining | Runtime | Falco |
| Secrets at rest | Encryption | KMS (EKS, EBS, S3) |
| Credential access | IRSA | IAM least-privilege per SA |

---

## High Availability Strategy

| Component | HA Mechanism |
|-----------|-------------|
| EKS Control Plane | AWS-managed, multi-AZ |
| Worker Nodes | 3 AZs, topology spread constraints |
| Application Pods | `minReplicas: 3`, PodDisruptionBudget |
| Prometheus | 2 replicas with remote_write |
| ArgoCD | 3-replica HA install |
| Alertmanager | 2 replicas with gossip |
| Loki | Distributed mode for prod |

---

## Disaster Recovery

| Scenario | RTO | RPO | Mechanism |
|----------|-----|-----|-----------|
| Pod failure | < 60s | 0 | ReplicaSet auto-recovery |
| Node failure | < 5m | 0 | Cluster Autoscaler + rescheduling |
| AZ failure | < 10m | 0 | Multi-AZ node groups + pod redistribution |
| Bad deployment | < 2m | 0 | ArgoCD rollback / GitHub Actions rollback.yaml |
| Cluster loss | < 1h | 15m | Terraform re-provision + GitOps re-sync |
| Region failure | < 4h | 1h | DR runbook + secondary region |

---

## Performance and Scalability

### Request Flow
```
Internet → Route53 → ALB → NGINX Ingress → Service → Pod
                                              │
                                         Sidecar (optional: Istio)
```

### HPA Configuration
- **Trigger metrics**: CPU (70%), Memory (80%), custom (RPS per pod)
- **Scale-up**: Fast (30s window, +4 pods/min max)
- **Scale-down**: Conservative (300s window, -1 pod/min) to prevent flapping

### Load Testing Targets (from SLOs)

| Service | RPS Target | P99 Latency | Error Rate |
|---------|-----------|-------------|-----------|
| Frontend | 5,000 | < 500ms | < 0.1% |
| Auth | 2,000 | < 100ms | < 0.05% |
| Payment | 500 | < 500ms | < 0.01% |
| Notification | 200 | < 2s | < 0.5% |
