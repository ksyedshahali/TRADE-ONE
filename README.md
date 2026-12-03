# Trade One — Microservices Algorithmic Trading, Backtesting & AI Equity Analyst Platform (v2.0)

**Trade One** is a multi-user quantitative backtesting, stock scanning, automated order-execution, and AI equity research platform built on an **8-service Python microservices architecture** behind a centralized **FastAPI API Gateway**.

Designed for Docker, Kubernetes, Terraform, and Prometheus/Grafana observability—separating CPU-bound quantitative backtesting, mission-critical broker execution, and high-latency LLM research into independently scalable services (`ksyedshahali/TRADE-ONE`, AWS Account `<AWS_ACCOUNT_ID>`, Region `us-east-2`).

> **Build Status Key**
> - **Live (Days 1–2):** 8-microservice architecture, Dockerfiles & Compose stack (PostgreSQL, Redis, Prometheus, Grafana), GitHub Actions CI/CD (`pytest`, Trivy FS/image scans, Amazon ECR pushes, Terraform workflows), and keyless AWS OIDC authentication with zero static AWS secrets.
> - **Target (Days 3–4):** AWS VPC networking (Public/Private Subnets, ALB, NAT Gateway), Amazon EKS cluster deployment, managed RDS/Redis, and cluster-wide Prometheus + Grafana observability stack.

---

## Architecture & Workflows at a Glance

| Flow | Layer | Status | Core Components |
| :--- | :--- | :--- | :--- |
| **1. Application & Data Architecture** | Application & Data | **Live** | Streamlit Frontend (`:8501`), FastAPI Gateway (`:8000`) + 6 Backend Services, Redis, SQLite / PostgreSQL / MS SQL Server, `jugaad_data`, `yfinance`, Zerodha Kite, Gemini |
| **2. Docker, Local Observability & ECR Flow** | Container Packaging & Metrics | **Live** | 8 Dockerfiles, `docker-compose.yml` (`tradeone-net`, PostgreSQL, Redis, Prometheus, Grafana), Trivy (`v0.35.0`), 8 Private Amazon ECR Repos |
| **3. GitHub Actions CI/CD & Terraform** | Automation & IaC | **Live** | `ci.yml`, `tf-plan.yml`, `terraform.yml`, `pytest`, Trivy FS/IaC Scan, `aws-ephemeral` Environment |
| **4. AWS Keyless OIDC Flow** | Cloud Identity & Security | **Live** | GitHub OIDC Provider, Immutable Repo Subject Claim, AWS STS, 3 Least-Privilege IAM Roles, S3 Remote State, CloudTrail |
| **5. Cloud Runtime & Observability** | AWS Networking, EKS & Monitoring | **Target (Next Phase)** | AWS VPC (`us-east-2`), ALB (L7), NAT Gateway (IPv4 Egress), Amazon EKS Worker Nodes, Managed RDS, Prometheus, Grafana |

---

## 1. System Architecture — Application & Data Network Flow (Live)

The browser communicates only with the Streamlit `frontend`, which contains zero quantitative math or database code. All API calls travel over HTTP/JSON with Bearer JWTs through the FastAPI `gateway` (handling JWT validation, sliding-window auth rate limiting, safe scan-and-execute orchestration, and reverse-proxying) before reaching the six internal microservices.

```mermaid
flowchart LR
    User["Trader / Browser"] -->|"HTTP / HTTPS"| UI["Streamlit Thin Client (:8501)<br/>Dashboard + @st.fragment AI Dock"]
    UI -->|"HTTP / JSON + Bearer JWT"| GW["FastAPI API Gateway (:8000)<br/>JWT Auth • Rate Limit • Orchestrator • /metrics"]

    subgraph Services["Internal Microservices (FastAPI)"]
        direction TB
        AUTH["Auth & User Service (:8001)<br/>bcrypt • PyJWT • RBAC"]
        MKT["Market Data Service (:8002)<br/>jugaad_data • yfinance"]
        ENG["Quant & Scanner Service (:8003)<br/>SMA / RSI / MACD • Backtester"]
        BRK["Broker Service (:8004)<br/>Zerodha Kite • Fernet Tokens"]
        LDG["Strategy & Trade Ledger (:8005)<br/>Strategies & Confirmed Trades"]
        AI["AI Analyst Service (:8006)<br/>Financials • Web Search • Gemini"]
    end

    GW --> AUTH
    GW --> MKT
    GW --> ENG
    GW --> BRK
    GW --> LDG
    GW --> AI

    subgraph Data["Data & Cache Layer"]
        direction TB
        Redis[("Redis Cache (:6379)<br/>+ Disk CSV Fallback")]
        DB[("Relational DB (SQLAlchemy + Alembic)<br/>SQLite (Local) / PostgreSQL (Compose) / MS SQL Server")]
        AICache[("24h SQLite Cache<br/>Schema-Versioned")]
    end

    subgraph Ext["External Market, Broker & LLM APIs"]
        direction TB
        MktAPIs["NSE (jugaad_data) & Yahoo Finance"]
        Kite["Zerodha Kite API<br/>(IPv4-Only Egress)"]
        LLM["Yahoo Finance + DuckDuckGo + Gemini"]
    end

    ENG -.->|"OHLCV Fetch"| MKT
    MKT --> Redis
    MKT --> MktAPIs
    AUTH --> DB
    BRK --> DB
    LDG --> DB
    BRK --> Kite
    AI --> LLM
    AI --> AICache
```

### Service & Port Map (8 Services)

| Service | Port | Module | Responsibility | Observability |
| :--- | :---: | :--- | :--- | :--- |
| **Streamlit UI** | `8501` | `frontend/` | Thin client (Auth, Admin, Charts, Scanner) + isolated `@st.fragment` resizable AI Analyst dock. Zero quant math or DB code. | Calls Gateway `:8000` only |
| **API Gateway** | `8000` | `gateway/` | Central async reverse proxy (`httpx`), JWT enforcement, per-IP auth rate limiting, safe scan-and-execute orchestration | `/health`, `/ready`, `/metrics` |
| **Auth & User Service** | `8001` | `services/auth_service/` | Registration, `bcrypt` login, `PyJWT` (`HS256`) tokens, RBAC admin console, guarded `/internal/seed` | `/health`, `/ready`, `/metrics` |
| **Market Data Service** | `8002` | `services/market_data_service/` | NSE `jugaad_data` + `yfinance` fallback for US/NSE equities, Redis + disk caching | `/health`, `/ready`, `/metrics` |
| **Quant & Scanner Service** | `8003` | `services/engine_service/` | Concurrent `SMA_9` & Listing Month backtester, Sharpe/Max Drawdown metrics, stock scanner | `/health`, `/ready`, `/metrics` |
| **Broker Service** | `8004` | `services/broker_service/` | IPv4-isolated Zerodha Kite OAuth, Fernet-encrypted token storage, live funds/orders | `/health`, `/ready`, `/metrics` |
| **Ledger Service** | `8005` | `services/ledger_service/` | `UserID`-scoped saved strategies (CRUD + delete) and confirmed trade audit logs | `/health`, `/ready`, `/metrics` |
| **AI Analyst Service** | `8006` | `services/ai_assistant/` | Quarterly & YoY financials (Revenue, PAT, Borrowings, Cash Flow), 6-tier Market Cap fallback, grounded Gemini briefs & Q&A | `/health`, 24h schema-versioned cache |

### Server-to-Server Connection Reference

| Source | Destination | Purpose |
| :--- | :--- | :--- |
| **Trader / Browser** | `frontend` (`:8501`) | Renders interactive strategy builder, ticker inputs, backtest charts, and the AI Analyst dock |
| `frontend` | `gateway` (`:8000`) | Single entry point for all backend API calls; isolates the UI from internal services and databases |
| `gateway` | `auth`, `market-data`, `engine`, `broker`, `ledger`, `ai-assistant` | Enforces JWT auth, rate-limits auth routes, orchestrates scan-and-execute flows, and proxies requests |
| `engine` | `market-data` (`:8002`) | Fetches OHLCV price history for backtesting and stock scanning |
| `market-data` | `Redis` (`:6379`), `jugaad_data` & `yfinance` | Fetches historical market data and caches ticker frames in Redis with disk CSV fallback |
| `auth`, `broker`, `ledger` | Relational DB (`SQLite` / `PostgreSQL` / `MS SQL Server`) | Persists `bcrypt` user credentials, Fernet-encrypted Kite tokens, saved strategies, and confirmed trade logs |
| `broker` | `Zerodha Kite API` | Submits and tracks live broker orders over IPv4-only outbound connectivity |
| `ai-assistant` | `Yahoo Finance`, `DuckDuckGo`, `Gemini` & `SQLite` | Computes fundamentals, fetches news context, generates grounded research briefs, and caches payloads for 24h |

### Key Engineering Highlights

* **Safe Order Orchestration ("Ghost-Trade" Prevention):** `/api/orchestrator/scan-and-execute` scans via Engine (`:8003`), verifies an active broker session (`:8004`), places the order (`:8004`), and writes to the Trade Ledger (`:8005`) **only** after receiving a confirmed `broker_order_id`.
* **Defensive AI Data Pipeline:** Resolves missing Yahoo Finance market caps via a 6-tier fallback (`info` → `fast_info` → `sharesOutstanding × price` → balance sheet shares → income statement shares → `P/E × PAT`), caches payloads for 24 hours with automatic `CACHE_SCHEMA_VERSION` invalidation, and grounds Gemini summaries strictly on fetched data + web snippets.
* **Non-Blocking UI Architecture (`@st.fragment`):** Isolates the bottom-right AI Analyst drawer using `st.rerun(scope="fragment")` so opening, resizing, or chatting in the drawer never interrupts or wipes active dashboard backtests.
* **Security by Default:** Centralized Gateway JWT verification, sliding-window auth rate limiting (`429`), Fernet symmetric encryption for broker tokens at rest, and `ALLOW_SEED=false` + `X-Seed-Secret` protection on seed endpoints.

---

## 2. Docker Containerization, Local Observability & Amazon ECR Flow (Live)

Every microservice is packaged into its own `python:3.13-slim` container image running as a non-root `appuser`. Locally, `docker-compose.yml` wires all 8 application containers together with PostgreSQL 16, Redis 7, Prometheus (`:9090`), and Grafana (`:3000` with a provisioned overview dashboard) over the `tradeone-net` bridge network (while `SQLSERVER_ODBC_STR` remains supported for MS SQL Server). In CI on `main`, images are built cleanly on Ubuntu runners, scanned for `CRITICAL`/`HIGH` vulnerabilities by Trivy, and pushed with immutable Git-SHA tags to 8 private Amazon ECR repositories (with lifecycle policies retaining the last 5 images per service).

```mermaid
flowchart LR
    Code["8 Service Folders<br/>Dockerfile + requirements.txt"] -->|"docker build"| Img["8 Container Images<br/>Tagged with github.sha"]
    Img -->|"Local Compose (tradeone-net)"| Compose["Docker Compose Stack<br/>8 App Services + PostgreSQL + Redis<br/>+ Prometheus (:9090) + Grafana (:3000)"]
    Img -->|"CI on main push"| Trivy["Trivy Image Scanner<br/>aquasecurity/trivy-action v0.35.0<br/>(SHA-Pinned, ignore-unfixed)"]
    Trivy -->|"OIDC Push via ecr-push role"| ECR["Amazon ECR (us-east-2)<br/><AWS_ACCOUNT_ID>.dkr.ecr.us-east-2<br/>8 Private tradeone/* Repos (Immutable)"]
```

---

## 3. GitHub Actions CI/CD & Terraform Workflow (Live)

All automation lives under `.github/workflows/` and runs with **zero static AWS keys**. Pull requests validate Python syntax, `pytest` suites, Trivy filesystem/IaC scans, and Terraform plans before merging into `main`; destructive Terraform actions (`apply`/`destroy`) are gated manually inside the `aws-ephemeral` GitHub environment.

```mermaid
flowchart TD
    Trigger["Developer Git Push / PR / Manual Dispatch<br/>Repo: ksyedshahali/TRADE-ONE"]

    subgraph CI[".github/workflows/ci.yml"]
        Test["Validate & Test<br/>(compileall + pytest across services)"]
        TrivyFS["Trivy Filesystem & IaC Scan<br/>(Requirements + infra/)"]
        Matrix["Matrix Build, Scan & Push (main only)<br/>All 8 Microservices -> Amazon ECR"]
        Test --> Matrix
        TrivyFS --> Matrix
    end

    subgraph TFPlan[".github/workflows/tf-plan.yml (infra/** changes)"]
        Fmt["terraform fmt -check & validate"]
        PlanAuto["terraform init & plan<br/>Working Dir: infra/bootstrap"]
        Fmt --> PlanAuto
    end

    subgraph TFApply[".github/workflows/terraform.yml (workflow_dispatch)"]
        ManualPlan["Action: plan<br/>Read-only dry run"]
        EnvGate["Environment: aws-ephemeral<br/>Action: apply or destroy"]
    end

    Trigger -->|"PR or Push to main"| Test
    Trigger -->|"PR or Push to main"| TrivyFS
    Trigger -->|"PR or Push touching infra/**"| Fmt
    Trigger -->|"Manual Run"| ManualPlan
    Trigger -->|"Manual Run"| EnvGate

    Matrix -->|"AssumeRoleWithWebIdentity"| RoleECR["IAM: github-tradeone-ecr-push"]
    PlanAuto -->|"AssumeRoleWithWebIdentity"| RolePlan["IAM: github-tradeone-tf-plan"]
    ManualPlan -->|"AssumeRoleWithWebIdentity"| RolePlan
    EnvGate -->|"AssumeRoleWithWebIdentity"| RoleApply["IAM: github-tradeone-tf-apply"]
```

---

## 4. AWS Keyless OIDC & IAM Security Flow (Live)

Static IAM access keys (`AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`) and the legacy `github-tradeone-cicd` IAM user have been completely decommissioned. Both GitHub Actions (configured via `infra/bootstrap/oidc_iam.tf` and `s3_state.tf`) and local CLI administration rely strictly on short-lived credentials.

```mermaid
sequenceDiagram
    autonumber
    participant Runner as GitHub Actions Runner<br/>(id-token: write)
    participant GH_OIDC as GitHub OIDC Provider<br/>(token.actions.githubusercontent.com)
    participant STS as AWS STS<br/>(AssumeRoleWithWebIdentity)
    participant IAM as AWS IAM Trust Policy<br/>(Account <AWS_ACCOUNT_ID>)
    participant AWS as AWS Services (us-east-2)<br/>ECR / S3 TF State / Infra

    Runner->>GH_OIDC: Request short-lived OIDC JWT
    GH_OIDC-->>Runner: Signed JWT with immutable sub claim<br/>ksyedshahali@237889435/TRADE-ONE@1464946957
    Runner->>STS: Present JWT + target role ARN (vars.AWS_ROLE_*)
    STS->>IAM: Verify JWT signature & immutable repo/env subject claim
    IAM-->>STS: Trust policy matched (least-privilege role approved)
    STS-->>Runner: Temporary STS credentials (AccessKey, SecretKey, SessionToken)
    Runner->>AWS: Execute scoped action (ECR push / TF plan / TF apply)
    Note over AWS: All API calls audited in AWS CloudTrail Event History
```

### IAM Identity & Access Matrix (Account `<AWS_ACCOUNT_ID>`)

| Identity | Auth Method | Static Keys? | Scope / Guardrail |
| :--- | :--- | :---: | :--- |
| `github-tradeone-ecr-push` (IAM Role) | GitHub OIDC JWT | **None** | Push container images to the 8 private `tradeone/*` ECR repos on `main` |
| `github-tradeone-tf-plan` (IAM Role) | GitHub OIDC JWT | **None** | `ReadOnlyAccess` + S3 `.tflock` locking for Terraform `plan` runs |
| `github-tradeone-tf-apply` (IAM Role) | GitHub OIDC JWT | **None** | `PowerUserAccess` + scoped `tradeone*` IAM management, gated to GitHub `aws-ephemeral` environment |
| `<IAM_ADMIN_USER>` (IAM User) | Local `aws login` + MFA | **None** | Temporary local CLI sessions with incremental permissions |
| ~~`github-tradeone-cicd`~~ | ~~Static Access Key~~ | **Deleted** | Decommissioned; keys removed from GitHub Secrets and AWS IAM |

---

## 5. Target Cloud Runtime — AWS VPC, EKS & Observability (Target — Next Phase)

This is the target production cloud runtime architecture to be provisioned via Terraform (`infra/live`). All application workloads and databases run in **Private Subnets** with no public IPs; only the Application Load Balancer (Layer 7 ingress) and NAT Gateway (IPv4 egress) live in **Public Subnets**.

```mermaid
flowchart LR
    Client["End Users / Traders"] -->|"HTTPS (L7)"| IGW["Internet Gateway"]

    subgraph VPC["AWS VPC (us-east-2) — Target Next Phase"]
        subgraph PubSub["Public Subnets"]
            ALB["Application Load Balancer<br/>(Layer 7 Ingress)"]
            NAT["NAT Gateway<br/>(Static IPv4 Egress)"]
        end

        subgraph PrivSub["Private Subnets — Amazon EKS Cluster"]
            subgraph AppPods["Application Namespace (8 Pods pulled from ECR)"]
                FE_Pod["frontend Pod"]
                GW_Pod["gateway Pod"]
                BE_Pods["6 Backend Pods<br/>auth | ledger | engine<br/>ai-assistant | market-data | broker"]
                FE_Pod --> GW_Pod --> BE_Pods
            end

            subgraph DataTier["Private Data Layer"]
                EKS_Redis[("Redis")]
                EKS_DB[("Managed Relational DB<br/>(RDS PostgreSQL / MS SQL Server)")]
            end

            subgraph Obs["Monitoring Namespace"]
                Prom["Prometheus Server<br/>Scrapes /metrics + Alert Rules"]
                Graf["Grafana<br/>PromQL Dashboards"]
                Prom -->|"PromQL Queries"| Graf
            end

            BE_Pods --> EKS_Redis
            BE_Pods --> EKS_DB
            GW_Pod --> EKS_Redis
            Prom -.->|"Pull /metrics"| AppPods
        end
    end

    ECR_Pull["Amazon ECR<br/>(8 Private Images)"] -.->|"Image Pull"| AppPods
    IGW --> ALB --> FE_Pod
    BE_Pods -->|"Outbound API Calls"| NAT --> ExtNet["NSE / yfinance & Zerodha Kite API<br/>(IPv4 Internet Egress)"]
```

### Observability & Network Layer Summary

| Layer / Component | Network Role | Design & Security Rationale |
| :--- | :--- | :--- |
| **VPC + Public/Private Subnets (L3)** | IP isolation & routing tables | Worker nodes and databases never receive public IP addresses; route tables force private outbound traffic through the NAT Gateway. |
| **Security Groups & NACL (L4)** | Stateful & stateless port filtering | Only the ALB can reach `frontend` / `gateway` target ports; only internal backend pods can reach Redis and the relational database. |
| **Application Load Balancer (L7)** | HTTP/HTTPS routing & health checks | Terminates TLS, routes requests by path/host, and automatically stops routing traffic to unhealthy pods. |
| **NAT Gateway (L3/L4 Egress)** | Controlled outbound IPv4 | Allows `market-data` (`jugaad_data` / `yfinance`) and `broker` (Zerodha Kite IPv4 requirement) to reach external APIs without exposing private pods to inbound internet traffic. |
| **Prometheus** | Pull-based metrics scraper & TSDB | Scrapes `/metrics` endpoints from microservice pods, `kube-state-metrics`, and node exporters on a fixed interval and evaluates alert rules (latency, 5xx errors, pod restarts). |
| **Grafana** | Visualization & SRE dashboards | Queries Prometheus via PromQL to display real-time RED metrics (Rate, Errors, Duration) and resource utilization for rapid incident triage. |

---

## Quick Start

### Option A: Run All 8 Services Locally (Python `.venv`)

#### 1. Create a virtual environment and install dependencies
```bash
git clone https://github.com/ksyedshahali/TRADE-ONE.git
cd TRADE-ONE
python -m venv .venv

# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / WSL / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
```

#### 2. Configure environment variables
```bash
cp .env.example .env
```
Edit `.env` to set `JWT_SECRET_KEY`, `TOKEN_ENCRYPTION_KEY`, `GEMINI_API_KEY`, and (optionally) `KITE_API_KEY` / `KITE_API_SECRET`.
* Uses SQLite (`trade_one_local.db`) by default for instant local testing.
* Uncomment `SQLSERVER_ODBC_STR` or `DATABASE_URL` to connect to MS SQL Server or PostgreSQL.

#### 3. Run database migrations (optional — tables also auto-create locally)
```bash
alembic upgrade head
```

#### 4. Start all 8 services in one command
```bash
python scripts/run_local.py
```

| Interface | URL |
| :--- | :--- |
| **Streamlit Dashboard** | `http://127.0.0.1:8501` |
| **API Gateway Swagger Docs** | `http://127.0.0.1:8000/docs` |
| **Gateway Health / Ready** | `http://127.0.0.1:8000/health` |
| **Prometheus Metrics** | `http://127.0.0.1:8000/metrics` |

#### 5. Seed demo accounts (optional)
```bash
curl -X POST http://127.0.0.1:8000/api/auth/internal/seed -H "X-Seed-Secret: dev-seed-secret-change-me"
```
* **Admin:** `admin` / `Admin@123`
* **Trader:** `trader1` / `Trader@123`

#### 6. Run automated tests
```bash
pytest -v
```

### Option B: Run Full Containerized Stack + Prometheus & Grafana (`docker-compose.yml`)

```bash
cp .env.example .env
# Set POSTGRES_PASSWORD, GRAFANA_ADMIN_PASSWORD, JWT_SECRET_KEY, TOKEN_ENCRYPTION_KEY, GEMINI_API_KEY in .env
docker compose up --build
```

| Container Interface | URL |
| :--- | :--- |
| **Streamlit Dashboard** | `http://127.0.0.1:8501` |
| **API Gateway Swagger Docs** | `http://127.0.0.1:8000/docs` |
| **Prometheus** | `http://127.0.0.1:9090` |
| **Grafana** | `http://127.0.0.1:3000` |

---

## Production Cloud & DevOps Roadmap

- [x] **Containerization & Local Observability:** Per-service Dockerfiles (`python:3.13-slim`) + `docker-compose.yml` with PostgreSQL, Redis, Prometheus, and provisioned Grafana dashboards.
- [x] **CI/CD & Keyless AWS OIDC Bootstrap:** GitHub Actions pipelines (`ci.yml`, `tf-plan.yml`, `terraform.yml`) with `pytest`, Trivy FS/image scanning, immutable ECR publishing, and Terraform OIDC/S3 state bootstrap (`infra/bootstrap/`).
- [ ] **Infrastructure as Code (AWS Live Runtime):** Modular Terraform (`infra/live`) provisioning VPC (public/private subnets, NAT, ALB), Amazon EKS, managed RDS, and AWS Secrets Manager backed by remote S3 state.
- [ ] **GitOps & Production Hardening:** Helm/Argo CD deployment to EKS, move Gateway auth rate limiting from in-memory to Redis, enforce Kubernetes `NetworkPolicies`, and add broker-to-ledger idempotency reconciliation.
