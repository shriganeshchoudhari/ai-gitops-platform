# Post-Mortem: [Incident Title]

**Incident ID**: INC-YYYY-NNNN
**Date**: YYYY-MM-DD
**Duration**: HH:MM – HH:MM UTC (X minutes)
**Severity**: P1 / P2 / P3
**Services Affected**: [list]
**On-call Engineer**: [name]
**Authors**: [names]
**Status**: Draft / In Review / Final

---

> **Blameless Culture**: This document is for learning, not punishment.
> The goal is to understand what happened, why, and how to prevent recurrence.
> Systems and processes are at fault — not individuals.

---

## Executive Summary

*2-3 sentences maximum. What happened? What was the impact? How was it resolved?*

[Example: On DATE, the payment-service experienced a 23-minute complete outage due to a bad deployment that introduced a nil pointer dereference. Approximately 1,400 payment transactions failed. The service was restored via automated rollback triggered by the AIOps Engine after detecting the error rate spike.]

---

## Impact

| Dimension | Value |
|-----------|-------|
| Duration | X minutes |
| Services affected | frontend, payment-service |
| Users affected | ~X (estimated from traffic data) |
| Failed transactions | X |
| Revenue impact | $X (if quantifiable) |
| SLO impact | Burned X% of monthly error budget |
| Data loss | None / [description] |

---

## Timeline

All times in UTC.

| Time | Event |
|------|-------|
| HH:MM | Deployment of version X initiated via ArgoCD |
| HH:MM | First 5xx errors detected in Prometheus |
| HH:MM | Alertmanager fired `HighErrorRate` alert |
| HH:MM | PagerDuty page sent to on-call |
| HH:MM | On-call acknowledged alert |
| HH:MM | On-call began investigation |
| HH:MM | Root cause identified: [short description] |
| HH:MM | Rollback initiated via `argocd app rollback` |
| HH:MM | Error rate returned to normal |
| HH:MM | Incident declared resolved |
| HH:MM | Post-mortem initiated |

---

## Root Cause

*Be specific. "Human error" is not a root cause — it's a symptom. What systemic condition allowed this to happen?*

**Primary cause**: [Specific technical description]

**Contributing factors**:
1. [Factor 1 — e.g., "No staging load test for this code path"]
2. [Factor 2 — e.g., "Insufficient unit test coverage for nil inputs"]
3. [Factor 3 — e.g., "Rollback took 8 minutes because the approval gate added delay"]

---

## Detection

- **How was the incident detected?** [Alert / Customer report / Internal monitoring]
- **Time from failure to detection**: X minutes
- **Was detection faster or slower than expected?** [Analysis]
- **What could have detected this earlier?** [Suggestions]

---

## Response

- **Time from detection to acknowledgement**: X minutes
- **Time from acknowledgement to resolution**: X minutes
- **Was the runbook helpful?** Yes / No / Partially — [notes]
- **Did AIOps Engine assist?** [What analysis/remediation it triggered]
- **What slowed down the response?** [Honest assessment]

---

## What Went Well

*Genuine positives — helps reinforce good practices.*

- [ ] Alerting fired within expected window (< 5 minutes)
- [ ] On-call responded within SLA
- [ ] AIOps Engine correctly identified root cause and suggested rollback
- [ ] Rollback procedure worked as designed
- [ ] Communication to stakeholders was timely
- [Add more]

---

## What Went Poorly

*Honest assessment — no blame, but specific.*

- [ ] [Specific thing that didn't work]
- [ ] [Process gap]
- [ ] [Tool limitation]

---

## Action Items

Each action item must have: what, who, when.

| # | Action | Owner | Due Date | Status |
|---|--------|-------|----------|--------|
| 1 | Add nil-check to payment handler for X field | @engineer | YYYY-MM-DD | Open |
| 2 | Add integration test for nil input scenario | @engineer | YYYY-MM-DD | Open |
| 3 | Reduce rollback approval gate timeout from 10m to 2m | @platform | YYYY-MM-DD | Open |
| 4 | Add Prometheus alert for nil pointer panics in logs | @platform | YYYY-MM-DD | Open |
| 5 | Add this failure mode to chaos test suite | @platform | YYYY-MM-DD | Open |

---

## Lessons Learned

*What should the entire engineering team take away from this?*

1. [Lesson 1]
2. [Lesson 2]
3. [Lesson 3]

---

## Supporting Data

- Grafana snapshot: [link]
- Prometheus query for error rate: `rate(http_requests_total{namespace="payment-service",status=~"5.."}[5m])`
- ArgoCD deployment history: [link]
- AIOps Engine incident ID: [INC-ID]
- Falco alerts during incident: None / [link]
- Relevant logs: [Loki query link]
