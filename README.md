<h1 align="center">Zero-Downtime FinTech Lab</h1>

<p align="center">
  A real, fault-tolerant payment aggregator & DevSecOps lab built and deployed on <strong>Timeweb Cloud</strong>.<br>
  Terraform · HA Kubernetes · PostgreSQL 17 HA (3 Replicas) · Apache Kafka · Jenkins · Prometheus · Grafana · Loki · Telegram
</p>

<p align="center">
  <a href="https://www.youtube.com/watch?v=YXM0JoLv6lE"><img alt="YouTube Demo" src="https://img.shields.io/badge/YouTube-Live_Demo-FF0000?style=flat-square&logo=youtube&logoColor=white"></a>
  <img alt="Terraform" src="https://img.shields.io/badge/Terraform-IaC-7B42BC?style=flat-square&logo=terraform&logoColor=white">
  <img alt="Kubernetes" src="https://img.shields.io/badge/Kubernetes-HA_2_Nodes-14171B?style=flat-square&logo=kubernetes&logoColor=326CE5">
  <img alt="PostgreSQL" src="https://img.shields.io/badge/PostgreSQL-17_HA_(3_Replicas)-14171B?style=flat-square&logo=postgresql&logoColor=4169E1">
  <img alt="Apache Kafka" src="https://img.shields.io/badge/Apache_Kafka-Retry_%2B_DLQ-14171B?style=flat-square&logo=apachekafka&logoColor=white">
  <img alt="Jenkins" src="https://img.shields.io/badge/Jenkins-7_Stage_DevSecOps-E8334A?style=flat-square&logo=jenkins&logoColor=white">
  <img alt="Grafana" src="https://img.shields.io/badge/Grafana-Live_Canvas_%2B_Loki-14171B?style=flat-square&logo=grafana&logoColor=F46800">
  <img alt="Python FastAPI" src="https://img.shields.io/badge/FastAPI-Python_3.12-14171B?style=flat-square&logo=fastapi&logoColor=009688">
</p>

<p align="center">
  <a href="#why-i-built-this">Why I Built This</a> ·
  <a href="#architecture">Architecture</a> ·
  <a href="#live-screenshots">Live Screenshots</a> ·
  <a href="#devsecops-pipeline">DevSecOps Pipeline</a> ·
  <a href="#chaos-scenarios">Chaos Scenarios</a> ·
  <a href="#quick-start">Quick Start</a>
</p>

---

## Watch the Live Walkthrough

<p align="center">
  <a href="https://www.youtube.com/watch?v=YXM0JoLv6lE">
    <img src="docs/youtube-cover.jpg" alt="Watch Zero-Downtime FinTech DevOps Live Cloud Demo on YouTube" width="85%">
  </a><br>
  <sub>▶ <a href="https://www.youtube.com/watch?v=YXM0JoLv6lE"><strong>Watch the full walkthrough on YouTube</strong></a> · Subscribe to my channel: <a href="https://www.youtube.com/@itsec.meowness">@itsec.meowness</a></sub>
</p>

---

## Why I Built This

After a FinTech DevOps interview where I was honest about having less hands-on production mileage with **Kubernetes, Terraform, Jenkins, and Apache Kafka**, I decided to close that gap in practice instead of just reading docs.

In one day, I provisioned a real cloud environment on **Timeweb Cloud** via **Terraform** and built a minimal payment aggregator modeled around the exact reliability and security topics from that interview:
- **Handling sudden traffic spikes** — during the interview I initially thought of queuing all incoming traffic when 10,000 requests hit at once; after digging deeper, I implemented the proper pattern: **horizontal autoscaling (HPA `2 → 6` pods across 2 worker nodes)** for traffic spikes, while reserving **Apache Kafka** for decoupling unreliable external payment gateways.
- **Leaked AWS / API keys in Git** — caught automatically at Stage 1 of Jenkins (`Gitleaks --redact`) before any build or deploy runs.
- **Disk space vs. Inode exhaustion (`df -h` vs `df -i`)** — both tracked live in Grafana via `node-exporter` + Prometheus, with an automatic `HostOutOfInodes` alert firing into Telegram.
- **Zero-downtime releases** — transactional Alembic migrations before rollout, `/ready` probes, graceful shutdown (`preStop` + `SIGTERM`), and automatic `kubectl rollout undo` if a new container fails health checks.

---

## Architecture

<p align="center">
  <img src="docs/architecture.jpg" alt="Zero-Downtime FinTech Payment Architecture" width="100%"><br>
  <sub>Full payment flow ① → ⑤ inside a private Timeweb VPC (<code>10.20.0.0/24</code>), with active and HPA standby pods inside both worker nodes.</sub>
</p>

### How a payment flows (`① → ⑤`)

1. **① Entry (`Load Balancer` → `payment-api`):** Nginx Ingress is the single public entry point. It routes traffic only to pods passing `/ready`, balancing evenly across `Node 1` and `Node 2`.
2. **② Idempotent write (`PostgreSQL 17 HA` — 3 replicas):** `payment-api` checks `UNIQUE(idempotency_key)` to block double spending and saves the transaction as `PENDING` in a 3-replica quorum cluster (`Master` + `Sync` + `Standby`).
3. **③ Durable buffer (`Apache Kafka`):** `payment-api` publishes the event to `payments.created` and immediately returns `202 Accepted` (~20ms) — clients never block on slow or failing external banks.
4. **④ Background processing (`payment-worker`):** Workers on both nodes consume from Kafka in a shared Consumer Group and call the external gateway (`mock-bank`).
5. **⑤ Resilient delivery:** If the bank responds `200 OK`, status becomes `SUCCESS`. If the external bank goes down (`503`), the worker moves the payment to `payments.retry` and retries with backoff (and `payments.dlq` after max attempts) — **zero lost transactions**.

---

## Live Screenshots

All screenshots below were captured from the live Timeweb Cloud cluster during real load, failure, and CI/CD runs.

### 1. Timeweb Cloud Infrastructure (Provisioned via Terraform)

Everything in the `FinTech ZeroDowntime` project was provisioned declaratively from [`terraform/`](terraform/) — HA Kubernetes (2 worker nodes), Managed PostgreSQL 17 HA (3 replicas), Managed Kafka, Load Balancer, and Jenkins VPS inside a private VPC.

<p align="center">
  <img src="docs/screenshots/timeweb-project-overview.png" alt="Timeweb Cloud Project Overview" width="100%"><br>
  <sub><strong>Timeweb Cloud project:</strong> Kubernetes HA, PostgreSQL 17 HA, Apache Kafka, Load Balancer, and Jenkins server — all managed by Terraform.</sub>
</p>

<p align="center">
  <img src="docs/screenshots/timeweb-k8s-nodes.png" alt="Timeweb Cloud Kubernetes Worker Nodes" width="100%"><br>
  <sub><strong>Kubernetes HA worker group (<code>fintech-lab-workers</code>):</strong> 2 separate cloud nodes (<code>10.20.0.10</code> and <code>10.20.0.11</code>) inside the private VPC.</sub>
</p>

<p align="center">
  <img src="docs/screenshots/timeweb-postgres-ha.png" alt="Timeweb Cloud PostgreSQL 17 HA — 3 Replicas" width="100%"><br>
  <sub><strong>PostgreSQL 17 HA (3 replicas):</strong> live quorum cluster (<code>10.20.0.5</code>, <code>10.20.0.7</code>, <code>10.20.0.6</code>) to prevent split-brain and data loss.</sub>
</p>

### 2. Live Cluster Topology Map in Grafana (Healthy, Chaos & Kafka Retries)

Built with Grafana's native **Canvas** panel (5-second auto-refresh) backed by live Prometheus queries — showing active pods (`green`), HPA standby slots (`dark grey`), and failing services (`red`), plus all 3 PostgreSQL HA replicas, Kafka, External Bank, and the Prometheus/Loki/Alertmanager stack.

<p align="center">
  <img src="docs/screenshots/grafana-live-map-healthy.png" alt="Grafana Live Cluster Map — Healthy State" width="100%"><br>
  <sub><strong>Steady state:</strong> 2 active API pods (<code>api-1</code>, <code>api-2</code>), 4 HPA standby slots off, both workers/exporters/promtail healthy, 3 PostgreSQL replicas up.</sub>
</p>

<p align="center">
  <img src="docs/screenshots/grafana-live-map-chaos.png" alt="Grafana Live Cluster Map — Live Chaos & Autoscaling" width="100%"><br>
  <sub><strong>Live chaos + scaling test:</strong> <code>worker-1</code> killed on Node 1 (instantly turns <strong>RED</strong> while <code>worker-2</code> keeps draining Kafka), and <code>api-3</code> / <code>api-4</code> light up <strong>GREEN</strong> as active API pods scale to 4.</sub>
</p>

<p align="center">
  <img src="docs/screenshots/grafana-retries-live.png" alt="Grafana Live Map with Kafka Retries and Zero 5xx" width="100%"><br>
  <sub><strong>After external bank outage test:</strong> 426 Kafka retries processed cleanly, <strong>HTTP 5xx = 0.00%</strong>, and duplicate double-spend attempts blocked.</sub>
</p>

### 3. Interactive Control Panel & HPA Load Test (`2 → 6` Pods, `0.00%` 5xx)

I added a lightweight control panel directly at `GET /` of `payment-api` to trigger live tests from the browser: single payments, 10× parallel double-spend attacks, 100-payment load bursts, and breaking/fixing the external bank.

<p align="center">
  <img src="docs/screenshots/control-panel.png" alt="Live Payment Control Panel" width="100%"><br>
  <sub>Live control panel showing real transactions, idempotency keys, statuses (<code>SUCCESS</code> / <code>RETRY</code>), and attempt counts.</sub>
</p>

<p align="center">
  <img src="docs/screenshots/grafana-hpa-load.png" alt="Grafana HPA Scaling and Double Spend Protection" width="100%"><br>
  <sub>Under sustained load: RPS spikes, <strong>HTTP 5xx stays at 0.00%</strong>, <strong>9 duplicate double-spend attempts blocked</strong>, and Kubernetes HPA scales <code>payment-api</code> from <strong>2 → 6 pods</strong> evenly across both nodes.</sub>
</p>

### 4. Disk Space (`df -h`) & Inode Exhaustion (`df -i`) Monitoring

`node-exporter` scrapes host metrics into Prometheus and `promtail` ships container logs into Loki. Both disk usage (`df -h`) and inode usage (`df -i`) are graphed side by side, with `HostOutOfInodes` alerting to Telegram at >80%.

<p align="center">
  <img src="docs/screenshots/grafana-disk-inodes.png" alt="Grafana Disk and Inodes Monitoring" width="100%"><br>
  <sub>Dedicated panels for disk capacity (<code>df -h</code>) and inode usage (<code>df -i</code>) across both worker nodes.</sub>
</p>

### 5. Apache Kafka Topics (`created` / `retry` / `dlq`)

<p align="center">
  <img src="docs/screenshots/kafka-ui.png" alt="Kafka UI Topics" width="100%"><br>
  <sub>Kafka UI showing live message counts across <code>payments.created</code>, <code>payments.retry</code>, and <code>payments.dlq</code>.</sub>
</p>

---

## DevSecOps Pipeline

Every push to `main` triggers a 7-stage [`Jenkinsfile`](Jenkinsfile) via GitHub webhook:

<p align="center">
  <img src="docs/screenshots/jenkins-pipeline.png" alt="Jenkins 7-Stage DevSecOps Pipeline" width="100%"><br>
  <sub>Full 7-stage DevSecOps pipeline passing end-to-end in Jenkins (Build #6).</sub>
</p>

1. **Secret Detection (`Gitleaks --redact`)** — blocks the pipeline immediately if any AWS/API key or secret is committed.
2. **Lint & Unit Tests (`Ruff` + `Pytest`)** — validates formatting, imports, and payment logic.
3. **SAST (`Bandit`)** — static analysis for unsafe Python patterns (e.g. insecure `pickle` deserialization, shell injection).
4. **Build, `Trivy` CVE Scan & Push (`GHCR`)** — builds the Docker image, scans OS & Python dependencies against CVE databases, and pushes to GitHub Container Registry.
5. **Transactional DB Migrations (`Alembic` K8s Job)** — runs a one-shot Kubernetes `Job` (`alembic upgrade head`) inside the private VPC. If a migration fails, PostgreSQL rolls back the transaction and production pods are never touched.
6. **Zero-Downtime Rolling Update & Auto-Rollback** — Kubernetes starts the new pod alongside the old one, waits for `/ready`, switches Ingress traffic, and gracefully drains the old pod (`preStop` + `SIGTERM`). If the new container becomes unhealthy, Jenkins runs `kubectl rollout undo`.
7. **DAST (`OWASP ZAP Baseline`)** — active security scan against the live deployed endpoint.

<details>
<summary><strong>Incident Runbook: What if an AWS / API token leaks into Git?</strong></summary>

1. **Revoke & rotate immediately** at the cloud provider — assume compromise from the first second of push.
2. **Audit access logs** (e.g. AWS CloudTrail) for unauthorized calls during the exposure window.
3. **Purge from full Git history** with `git-filter-repo` + force push (a simple follow-up delete commit leaves the secret in history).
4. **Prevent recurrence:** enforce `Gitleaks` in CI (Stage 1), local `pre-commit` hooks, and GitHub Push Protection.

</details>

---

## Chaos Scenarios

All failure and security scenarios can be reproduced via the Control Panel UI or [`tests/demo.sh`](tests/demo.sh):

| # | Scenario | How it is triggered | Verified outcome |
| --- | --- | --- | --- |
| **1** | **Broken DB migration** | Push invalid Alembic SQL migration | Jenkins halts at Stage 5; PostgreSQL rolls back; production untouched (`5xx = 0%`). |
| **2** | **Broken container on release** | Deploy with `FAIL_READINESS=true` | New pod never receives traffic; Jenkins executes `kubectl rollout undo` (`0s` downtime). |
| **3** | **Deploy under live load** | Load burst during Rolling Update | Graceful shutdown finishes all in-flight payments (`0` errors `502/504`). |
| **4** | **Traffic spike (HPA)** | Sustained load burst | Kubernetes HPA scales `payment-api` from `2` → `6` pods automatically across both nodes. |
| **5** | **Worker / Pod failure** | Scale down or delete a pod under load | Surviving node continues processing; failed pod lights up red on the live Grafana map. |
| **6** | **Double spending** | 10 parallel requests with the same `Idempotency-Key` | Exactly **1** row written in PostgreSQL; 9 duplicates safely blocked. |
| **7** | **External bank outage** | `POST /demo/break-bank` → `fix-bank` | Zero API 5xx; payments buffer in Kafka `payments.retry`; auto-drain to `SUCCESS` on recovery. |
| **8** | **Leaked AWS key** | Commit dummy `AKIA...` key | `Gitleaks` fails Stage 1 immediately and blocks deployment. |
| **9** | **Inode exhaustion (`df -i`)** | Create burst of empty files | `df -h` barely changes, `df -i` spikes in Grafana → `HostOutOfInodes` alert in Telegram. |

---

## Quick Start

### Local (Docker Compose)

```bash
# 1. Start PostgreSQL, Kafka (KRaft), Kafka UI, mock-bank, payment-api & payment-worker
docker compose up -d --build

# 2. Run Alembic database migrations
docker compose exec payment-api alembic upgrade head

# 3. Open the live control panel at http://localhost:8000 (or run CLI demos)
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

# Tear down all cloud resources when finished
terraform destroy
```

---

## Structure

```text
├── docs/
│   ├── architecture.jpg           # Main architecture diagram
│   ├── architecture-simple.drawio # Editable draw.io diagram
│   └── screenshots/               # Live screenshots from Timeweb Cloud
├── terraform/                     # Timeweb Cloud IaC (VPC, HA K8s, PG HA 3x, Kafka, Jenkins VPS)
├── app/
│   ├── payment-api/               # FastAPI: /, /pay, /health, /ready, /metrics, Alembic migrations
│   ├── payment-worker/            # Kafka consumer with retry backoff & DLQ
│   └── mock-bank/                 # External bank simulator (/admin/break, /admin/fix)
├── k8s/                           # HA manifests (PodAntiAffinity, PDB, HPA, Migration Job, Ingress)
├── monitoring/                    # Prometheus, Grafana (Canvas + df -h/df -i), Loki, Kafka UI, Telegram
├── Jenkinsfile                    # 7-stage DevSecOps pipeline with automatic rollback
├── docker-compose.yml             # Full local stack
└── tests/                         # Pytest suite, load_test.py & demo.sh
```
