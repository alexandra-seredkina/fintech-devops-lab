<h1 align="center">Zero-Downtime FinTech Lab</h1>

<p align="center">
  High-availability payment aggregator & DevSecOps infrastructure lab on <strong>Timeweb Cloud</strong>.<br>
  Terraform IaC · HA Kubernetes · PostgreSQL HA · Apache Kafka · DevSecOps Jenkins · Prometheus/Grafana/Telegram
</p>

<p align="center">
  <img alt="Terraform" src="https://img.shields.io/badge/Terraform-IaC-7B42BC?style=flat-square&logo=terraform&logoColor=white">
  <img alt="Kubernetes" src="https://img.shields.io/badge/Kubernetes-HA_2+_Nodes-14171B?style=flat-square&logo=kubernetes&logoColor=326CE5">
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-17_HA-14171B?style=flat-square&logo=postgresql&logoColor=4169E1">
  <img alt="Apache Kafka" src="https://img.shields.io/badge/Apache_Kafka-Retry_%2B_DLQ-14171B?style=flat-square&logo=apachekafka&logoColor=white">
  <img alt="Jenkins" src="https://img.shields.io/badge/Jenkins-DevSecOps-E8334A?style=flat-square&logo=jenkins&logoColor=white">
  <img alt="Prometheus & Grafana" src="https://img.shields.io/badge/Grafana-Loki_%2B_Telegram-14171B?style=flat-square&logo=grafana&logoColor=F46800">
  <img alt="Python FastAPI" src="https://img.shields.io/badge/FastAPI-Python_3.12-14171B?style=flat-square&logo=fastapi&logoColor=009688">
</p>

<p align="center">
  <a href="#architecture">Architecture</a> ·
  <a href="#principles">Principles</a> ·
  <a href="#devsecops-pipeline">DevSecOps Pipeline</a> ·
  <a href="#chaos-scenarios">Chaos Scenarios</a> ·
  <a href="#quick-start">Quick Start</a> ·
  <a href="#structure">Structure</a>
</p>

---

## Architecture

<p align="center">
  <img src="docs/architecture.jpg" alt="Zero-Downtime FinTech Payment Architecture — Step-by-Step Flow" width="100%"><br>
  <sub>Full payment flow ① → ⑤ inside a private Timeweb VPC: Load Balancer → HA Kubernetes → PostgreSQL HA & Kafka → External Bank Gateway, backed by DevSecOps Jenkins and full-stack observability.</sub>
</p>

### How a payment flows (`① → ⑤`)

1. **① Entry (`Load Balancer` → `payment-api`):** the only public entry point. Traffic is routed exclusively to pods passing `/ready`. Everything else stays inside a private VPC (`10.20.0.0/24`).
2. **② Idempotent persistence (`PostgreSQL HA`):** `payment-api` checks `UNIQUE(idempotency_key)` to prevent double spending and writes the transaction as `PENDING` to the HA PostgreSQL cluster (Master + Replicas).
3. **③ Durable buffer (`Apache Kafka`):** the payment event is pushed to `payments.created` and the API immediately responds `202 Accepted` — clients never block on slow or failing external banks.
4. **④ Background processing (`payment-worker`):** workers on both nodes consume events from Kafka and call the external gateway (`mock-bank`).
5. **⑤ Resilient delivery:** if the bank responds `200 OK`, status becomes `SUCCESS`. If the bank is down, events move to `payments.retry` with backoff (and `payments.dlq` after max retries) — **zero lost payments**.

---

## Principles

| | Rule | Why |
| --- | --- | --- |
| 🛡️ | **No single point of failure** — `PodAntiAffinity`, `PDB (minAvailable: 1)`, `HPA (2→6)` | Even if a pod crashes or an entire node dies under load, traffic shifts seamlessly to the surviving node (`5xx = 0%`). |
| 🔄 | **Zero-downtime releases** — `maxUnavailable: 0`, `/ready` probes, `preStop` + `Graceful Shutdown` | In-flight payments always finish cleanly before an old container terminates; unhealthy pods never receive traffic. |
| 💳 | **Strict idempotency** — `Idempotency-Key` header + PostgreSQL `UNIQUE` index | 10 parallel identical `POST /pay` requests create exactly **1** transaction — double spending is impossible. |
| 📨 | **Decoupled external banks** — Kafka (`created` / `retry` / `dlq`) | External payment gateway outages never take down our API; queued transactions drain automatically upon recovery. |
| 🔐 | **Shift-left DevSecOps** — Gitleaks, Ruff, Pytest, Bandit, Trivy, OWASP ZAP | Leaked AWS/API tokens or critical code defects block the build before any container is pushed or deployed. |
| 💾 | **Disk & Inode observability** — both `df -h` and `df -i` (`HostOutOfInodes`) | Catches inode exhaustion early in Grafana & Telegram long before `No space left on device` hits production. |

---

## DevSecOps Pipeline

Every push to `main` triggers a 7-stage `Jenkinsfile` via GitHub Webhook:

```text
GitHub push
  └─▶ 1. Secret Detection (Gitleaks --redact)   ──❌ Leaked token? Instant fail!
  └─▶ 2. Lint & Unit Tests (Ruff + Pytest)
  └─▶ 3. SAST (Bandit)
  └─▶ 4. Build, Trivy CVE Scan & Push (GHCR)
  └─▶ 5. DB Migrations (Alembic K8s Job)        ──❌ Bad migration? Prod untouched!
  └─▶ 6. Rolling Update + Auto-Rollback         ──❌ Unhealthy pod? kubectl rollout undo!
  └─▶ 7. DAST (OWASP ZAP Baseline Scan)
```

<details>
<summary><strong>Incident Runbook: What if an AWS / API token leaks into Git?</strong></summary>

1. **Revoke & rotate immediately** at the cloud provider — assume compromise from the first second of push.
2. **Audit access logs** (e.g., AWS CloudTrail) for unauthorized usage during the exposure window.
3. **Purge from full Git history** using `git-filter-repo` + force push (a simple follow-up delete commit leaves the secret in history).
4. **Prevent recurrence:** enforce `Gitleaks` in CI (Stage 1), local `pre-commit` hooks, and GitHub Secret Scanning / Push Protection.

</details>

---

## Chaos Scenarios

All 10 failure & security scenarios can be reproduced via [`tests/demo.sh`](tests/demo.sh):

| # | Scenario | How it is triggered | Verified outcome |
| --- | --- | --- | --- |
| **1** | **Broken DB migration** | Push invalid Alembic SQL migration | Jenkins stops at Stage 5; production stays up (`5xx = 0%`). |
| **2** | **Broken container on release** | Deploy with `FAIL_READINESS=true` | New pod never gets traffic; Jenkins runs `kubectl rollout undo` (`0s` downtime). |
| **3** | **Deploy under live load** | `demo.sh load` during Rolling Update | `Graceful Shutdown` finishes all in-flight payments (`0` errors `502/504`). |
| **4** | **Traffic spike (HPA)** | Sustained load burst | Kubernetes HPA scales `payment-api` from `2` → `6` pods automatically. |
| **5** | **Pod / Node failure** | `kubectl delete pod` under load | Instant failover to Node 2, self-healing pod replacement, Telegram alert. |
| **6** | **Double spending** | `demo.sh double-spend` (10 parallel identical requests) | Exactly **1** row created in PostgreSQL; 9 duplicates safely blocked. |
| **7** | **External bank outage** | `demo.sh break-bank` → `fix-bank` | Zero API 5xx; queue visible in Kafka UI & Grafana; all payments drain to `SUCCESS`. |
| **8** | **Primary DB failover** | HA PostgreSQL failover | Automatic switch to replica with zero loss of committed transactions. |
| **9** | **Leaked AWS key** | Commit dummy `AKIA...` key | `Gitleaks` immediately fails Stage 1 and blocks deployment. |
| **10** | **Inode exhaustion (`df -i`)** | Generate burst of empty files | `df -h` barely moves, `Inodes Usage` spikes in Grafana → `HostOutOfInodes` alert in Telegram. |

---

## Quick Start

### Local (Docker Compose)

```bash
# 1. Start Postgres, Kafka (KRaft), Kafka UI, mock-bank, payment-api & payment-worker
docker compose up -d --build

# 2. Run Alembic database migrations
docker compose exec payment-api alembic upgrade head

# 3. Run live chaos demos
./tests/demo.sh double-spend
./tests/demo.sh break-bank     # open Kafka UI at http://localhost:8080
./tests/demo.sh fix-bank
```

### Cloud (Timeweb Cloud via Terraform)

```bash
cd terraform
cp terraform.tfvars.example terraform.tfvars
# Set twc_token & db_password (ignored by .gitignore)
terraform init
terraform apply

# Tear down everything after testing
terraform destroy
```

---

## Structure

```text
├── docs/architecture.jpg     # Step-by-step architecture diagram
├── terraform/                # Timeweb Cloud IaC (VPC, HA K8s, PG HA, Kafka, Jenkins VPS)
├── app/
│   ├── payment-api/          # FastAPI: /pay, /health, /ready, /metrics, Alembic migrations
│   ├── payment-worker/       # Kafka consumer with retry backoff & DLQ
│   └── mock-bank/            # External bank simulator (/admin/break, /admin/fix)
├── k8s/                      # HA manifests (AntiAffinity, PDB, HPA, Migration Job, Ingress)
├── monitoring/               # Prometheus + Grafana (df -h / df -i) + Loki + Kafka UI + Telegram
├── Jenkinsfile               # 7-stage DevSecOps pipeline with automatic rollback
├── docker-compose.yml        # Full local stack
└── tests/                    # Pytest suite, load_test.py & demo.sh
```
