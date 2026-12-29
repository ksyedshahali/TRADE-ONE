# Trade One — Microservices Algorithmic Trading, Backtesting & AI Equity Analyst Platform (v2.0)

**Trade One** is a multi-user quantitative backtesting, stock scanning, automated order-execution, and AI equity research platform built on an **8-service Python microservices architecture** behind a centralized **FastAPI API Gateway**.

Designed for Docker, Kubernetes, Terraform, and Prometheus/Grafana observability—separating CPU-bound quantitative backtesting, mission-critical broker execution, and high-latency LLM research into independently scalable services (`ksyedshahali/TRADE-ONE`, AWS Account `<AWS_ACCOUNT_ID>`, Region `us-east-2`).

> **Build Status Key**
> - **Live (Days 1–2):** 8-microservice architecture, normalized 3NF relational schema with Alembic migrations, Dockerfiles & Compose stack (PostgreSQL, Redis, Prometheus, Grafana), GitHub Actions CI/CD (`pytest`, Trivy FS/image scans, Amazon ECR pushes, Terraform workflows), and keyless AWS OIDC authentication with zero static AWS secrets.
> - **Target (Days 3–4):** AWS VPC networking (Public/Private Subnets, ALB, NAT Gateway), Amazon EKS cluster deployment, managed RDS/Redis, and cluster-wide Prometheus + Grafana observability stack.

---

## Production Benchmarks (2 vCPU / 4 GB Lightsail)

Verified live against [`https://www.1tradeone.com`](https://www.1tradeone.com) via [`infra/loadtest/smoke-load.js`](infra/loadtest/smoke-load.js) (**5m02s**, **8,726 HTTP requests** at **28.88 req/s**, **1,246 iterations**, **988 MB** transferred across a `10 → 25 → 50 VU` ramp). Hits public SPA/asset routes plus authenticated cached APIs (`/api/market/search`, `/api/market/historical/AAPL`, `/api/strategies`) using a single `setup()` login so Cloudflare edge rate limiting on `/api/auth` (`>10 req/10s`) stays unskewed.

| Metric | Target Threshold | 10 VUs | 25 VUs | 50 VUs | First Bottleneck / Notes |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **p50 Latency (`k6` E2E)** | `< 150 ms` (cached routes) | **137.09 ms** | **294.24 ms** | **897.23 ms** | Meets target at 10 VUs; 25–50 VU client-side tail driven by re-downloading the `721 KB` JS bundle each iteration (`988 MB` total) + per-request `httpx.AsyncClient` creation in `gateway` |
| **p95 Latency (`k6` E2E)** | `< 500 ms` (cached routes) | **1,950 ms** | **3,740 ms** | **4,640 ms** | Overall `k6` `p95 = 3.27 s`; see server-side Prometheus breakdown below |
| **Server-Side p95 (Prometheus 5m)** | `< 500 ms` (backend) | **95.0 ms** (`ledger-service`) / **97.4 ms** (`market-data-service`) / **380.9 ms** (`gateway`) | ← 5m rolling | ← 5m rolling | All 3 backend services stayed **under `< 500 ms`** through 50 VUs with **100.0%** market cache hit ratio (`Redis` + `disk`) |
| **HTTP Error Rate (%)** | `< 1%` (excl. intentional 429) | **0.00%** (`0/1,953`) | **0.00%** (`0/2,676`) | **0.00%** (`0/3,276`) | **0 / 8,726** total failed HTTP requests (`8,722 / 8,722` checks passed) |
| **Peak Host CPU (%)** | `< 80%` sustained | **43%** | **54%** | **38%** | Well below `80%` (AWS Lightsail CloudWatch 5-min avg `22.0%`, max `34.0%`) |
| **Peak Host RAM (GB / 3.74 GB)** | `< 3.2 GB` (0 OOM kills) | **1.82 GB** | **1.68 GB** | **1.68 GB** | `~49%` max utilization across all **13 containers** (including Prometheus + Grafana) |
| **Container Restarts** | `0` restarts during ramp | **0** | **0** | **0** | `RestartCount = 0` across all 13 containers; post-test Watchdog (`tradeone-watchdog-fetch-health`) returned `overall_healthy: true` (`HTTP 200`) |

### Keyless OIDC → AWS SSM Production CI/CD Flow

Production runs on a single hardened **Ubuntu-1** Lightsail instance (`2 vCPU / 4 GB`) with **Port 22 closed**, Cloudflare edge rate limiting, `cloudflared` tunnel ingress into Caddy (`frontend-react/`), nightly encrypted PostgreSQL backups to S3, explicit `mem_limit` caps + Redis backtest concurrency semaphore (`max 2`, HTTP `429` on 3rd), and **keyless GitHub OIDC → AWS SSM** deployments:

```mermaid
flowchart LR
    Dev["Push to main (GitHub)"] -->|"Triggers CI"| CI["GitHub Actions (ci.yml)\nvalidate + frontend-build + trivy-fs"]
    CI -->|"id-token: write (OIDC JWT)"| OIDC["GitHub OIDC Provider\n(repo:ksyedshahali/TRADE-ONE:ref:refs/heads/main)"]
    OIDC -->|"AssumeRoleWithWebIdentity"| IAM["AWS STS / IAM Role\n(github-tradeone-ssm-deploy)"]
    IAM -->|"aws ssm send-command\n(Port 22 Closed)"| SSM["AWS Systems Manager (SSM)\nUbuntu-1 Hybrid Node"]
    SSM -->|"Fetches main + runs\nscripts/ssm-deploy.sh"| Compose["Smart Path-Aware Compose\nRebuilds only changed services\n+ reconciles mem_limit caps"]
    Compose -->|"13 Hardened Containers\nZero SSH / Zero Static Keys"| Prod["Live Production\nCloudflare Edge -> cloudflared -> Caddy -> Gateway"]
```

---

## Architecture & Workflows at a Glance

| Flow | Layer | Status | Core Components |
| :--- | :--- | :--- | :--- |
| **1. Application & Data Architecture** | Application & Microservices | **Live** | Streamlit Frontend (`:8501`), FastAPI Gateway (`:8000`) + 6 Backend Services, Redis, SQLite / PostgreSQL / MS SQL Server, `jugaad_data`, `yfinance`, Zerodha Kite, Gemini |
| **2. Database, Migrations & Normalization** | Persistence, Schema & Caching | **Live** | SQLAlchemy ORM, Alembic Migrations (`0001_initial` → `0002_strategy_rules`), Normalized 3NF Schema (`Users`, `UserStrategies`, `TradeLogs`), Redis/CSV Market Cache & 24h SQLite AI Cache |
| **3. Docker, Local Observability & ECR Flow** | Container Packaging & Metrics | **Live** | 8 Dockerfiles, `docker-compose.yml` (`tradeone-net`, PostgreSQL, Redis, Prometheus, Grafana), Trivy (`v0.35.0`), 8 Private Amazon ECR Repos |
| **4. GitHub Actions CI/CD & Terraform** | Automation & IaC | **Live** | `ci.yml`, `tf-plan.yml`, `terraform.yml`, `pytest`, Trivy FS/IaC Scan, `aws-ephemeral` Environment |
| **5. AWS Keyless OIDC Flow** | Cloud Identity & Security | **Live** | GitHub OIDC Provider, Immutable Repo Subject Claim, AWS STS, 3 Least-Privilege IAM Roles, S3 Remote State, CloudTrail |
| **6. Cloud Runtime & Observability** | AWS Networking, EKS & Monitoring | **Target (Next Phase)** | AWS VPC (`us-east-2`), ALB (L7), NAT Gateway (IPv4 Egress), Amazon EKS Worker Nodes, Managed RDS, Prometheus, Grafana |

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

## 2. Database Architecture, Data Flow & Normalization (Live)

Financial and trading workloads require **ACID transactions** and strict referential integrity for user accounts, strategy rules, and trade audit logs, whereas market OHLCV series and AI equity briefs prioritize **low-latency reads**. Trade One separates persistence across purpose-built storage tiers and keeps its core relational schema (`shared/models.py`) normalized to **Third Normal Form (3NF)** under version-controlled **Alembic** migrations (`alembic/versions/`).

### 2A. Database Access, Migration & Multi-Tier Storage Flow

```mermaid
flowchart LR
    subgraph Writers["Relational Domain Services"]
        direction TB
        S_AUTH["auth-service (:8001)<br/>Users & RBAC"]
        S_BRK["broker-service (:8004)<br/>Fernet Kite Token Storage"]
        S_LDG["ledger-service (:8005)<br/>Strategies & Confirmed Trades"]
    end

    subgraph SchemaOps["Schema Lifecycle"]
        ALEMBIC["Alembic Migrations<br/>(alembic/versions/)<br/>0001_initial → 0002_strategy_rules"]
    end

    subgraph RelDB["Primary Relational DB (SQLAlchemy — ACID / 3NF)"]
        direction TB
        T_USERS["Users"]
        T_STRAT["UserStrategies"]
        T_TRD["TradeLogs"]
    end

    subgraph FastTiers["Non-Relational Cache Tiers (Read-Optimized)"]
        direction TB
        L1["Layer 1: Redis (:6379)<br/>Hot OHLCV Frames (TTL)"]
        L2["Layer 2: Local CSV<br/>Incremental Disk Cache (data/)"]
        L3["SQLite 24h Cache<br/>ai_analysis_cache (schema_version=4)"]
    end

    S_AUTH -->|"SQLAlchemy ORM"| T_USERS
    S_BRK -->|"KiteAccessTokenEncrypted"| T_USERS
    S_LDG -->|"SQLAlchemy ORM"| T_STRAT
    S_LDG -->|"ACID Write"| T_TRD
    ALEMBIC -.->|"alembic upgrade head"| RelDB

    MKT_SVC["market-data-service (:8002)"] -->|"Cache Hit / Miss"| L1 --> L2
    AI_SVC["ai-assistant (:8006)"] -->|"24h Lookup"| L3
```

### 2B. Normalized Entity-Relationship Diagram (ERD — 3NF)

Matches the exact SQLAlchemy models in `shared/models.py` and Alembic migrations `0001_initial_schema.py` + `0002_add_strategy_rules.py`. Foreign keys enforce `ON DELETE CASCADE` (with `PRAGMA foreign_keys=ON` enabled on SQLite in `shared/database.py`), and composite indexes accelerate per-user queries (`ix_user_strategies_user_ticker`, `ix_trade_logs_user_created`).

```mermaid
erDiagram
    Users ||--o{ UserStrategies : "owns (ON DELETE CASCADE)"
    Users ||--o{ TradeLogs : "logs (ON DELETE CASCADE)"

    Users {
        int UserID PK "autoincrement"
        varchar FirstName "max 50, nullable"
        varchar LastName "max 50, nullable"
        varchar DOB "max 20, nullable"
        varchar Email UK "max 100, indexed, nullable"
        varchar Username UK "max 50, indexed, NOT NULL"
        varchar PasswordHash "max 255, bcrypt hash"
        varchar Role "max 20, default user"
        varchar KiteAccessTokenEncrypted "max 512, Fernet-encrypted"
        datetime CreatedAt "UTC timestamp"
    }

    UserStrategies {
        int StrategyID PK "autoincrement"
        int UserID FK "FK to Users.UserID, indexed"
        varchar Ticker "max 50, default PORTFOLIO"
        varchar StrategyName "max 120, NOT NULL"
        text BuyRule "nullable (0002 migration)"
        text SellRule "nullable (0002 migration)"
        datetime CreatedAt "UTC timestamp"
    }

    TradeLogs {
        int TradeID PK "autoincrement"
        int UserID FK "FK to Users.UserID, indexed"
        varchar BrokerOrderID "max 100, indexed, nullable"
        varchar Ticker "max 50, NOT NULL"
        varchar EntryDate "max 20, nullable"
        float EntryPrice "nullable"
        varchar ExitDate "max 20, nullable"
        float ExitPrice "nullable"
        float PnL "nullable"
        int BarsHeld "default 0, NOT NULL"
        varchar OrderStatus "max 50, nullable"
        varchar Status "max 50, nullable"
        datetime CreatedAt "UTC timestamp"
    }
```

> **Standalone SQLite Cache Table (`services/ai_assistant/main.py`):** The AI Analyst service maintains an independent `ai_analysis_cache` table (`ticker TEXT PRIMARY KEY`, `payload_json TEXT NOT NULL`, `updated_at REAL NOT NULL`) outside the relational core with a 24-hour TTL and `CACHE_SCHEMA_VERSION = 4` invalidation.

### 2C. Database Normalization Flow (Unnormalized → 1NF → 2NF → 3NF)

How Trade One structures persistence to eliminate insert, update, and delete anomalies while keeping read-heavy time-series and LLM payloads out of the transactional database:

```mermaid
flowchart TD
    UNF["Unnormalized Flat Record (UNF)<br/>Single flat sheet mixing Username, Email, Role,<br/>encrypted Kite token, comma-separated strategies, and trade fills"]

    NF1["First Normal Form (1NF) — Atomic Values<br/>- Remove repeating groups and multi-valued cells<br/>- Store one atomic value per column<br/>- Assign integer autoincrement Primary Keys (UserID, StrategyID, TradeID)"]

    NF2["Second Normal Form (2NF) — Remove Partial Dependencies<br/>- Every non-key column depends on the table's full Primary Key<br/>- Isolate identity and encrypted broker session in Users<br/>- Separate rule definitions into UserStrategies and executions into TradeLogs"]

    NF3["Third Normal Form (3NF) — Remove Transitive Dependencies<br/>- Non-key columns depend ONLY on their own table's PK<br/>- Updating Email, Role, or KiteAccessTokenEncrypted in Users never rewrites TradeLogs<br/>- Updating BuyRule/SellRule in UserStrategies stays decoupled from historical TradeLogs"]

    CACHE["Polyglot Caching Outside the Relational Core<br/>- High-volume OHLCV series stay in Redis + incremental CSV (data/)<br/>- High-latency AI briefs stay in ai_analysis_cache (SQLite, 24h TTL)"]

    UNF -->|"Eliminate repeating groups"| NF1
    NF1 -->|"Eliminate partial dependencies"| NF2
    NF2 -->|"Eliminate transitive dependencies"| NF3
    NF3 -.->|"Offload non-ACID read workloads"| CACHE
```

### Database Normalization & Storage Rationale

| Stage / Decision | Problem Prevented | How Trade One Applies It |
| :--- | :--- | :--- |
| **1NF (Atomicity)** | Storing comma-separated tickers, rule sets, or multiple trades in one row prevents SQL indexing and reliable PnL queries | Each user (`UserID`), strategy (`StrategyID`), and trade log (`TradeID`) is an atomic row with typed columns and a surrogate primary key. |
| **2NF (No Partial Dependencies)** | Repeating `Username`, `PasswordHash`, `Role`, and `KiteAccessTokenEncrypted` on every strategy or trade row causes bloat and update drift | User credentials and encrypted Kite tokens live exclusively in `Users`; `UserStrategies` and `TradeLogs` link back via indexed `UserID` foreign keys (`ON DELETE CASCADE`). |
| **3NF (No Transitive Dependencies)** | Changing a user's `Role` or broker token, or editing a strategy's `BuyRule`/`SellRule`, should never mutate historical trade audit records | `Users`, `UserStrategies`, and `TradeLogs` store facts strictly about their own entity key (`BrokerOrderID`, `EntryPrice`/`ExitPrice`, `PnL`, `OrderStatus` live directly on `TradeLogs`). |
| **Alembic Migrations** | Manual `ALTER TABLE` statements cause schema drift across local SQLite, Docker PostgreSQL, and MS SQL Server | `alembic/versions/` tracks DDL history (`0001_initial` → `0002_strategy_rules` using `batch_alter_table` for cross-dialect compatibility). |
| **Polyglot Caching (Redis + CSV + SQLite)** | Storing millions of OHLCV bars or LLM JSON payloads in the primary RDBMS bloats transaction logs and slows order writes | `market-data` caches OHLCV in Redis (`:6379`) + incremental disk CSV (`data/<TICKER>.csv`), and `ai-assistant` caches briefs for 24h in SQLite (`ai_analysis_cache`). |

---

## 3. Docker Containerization, Local Observability & Amazon ECR Flow (Live)

Every microservice is packaged into its own `python:3.13-slim` container image running as a non-root `appuser`. Locally, `docker-compose.yml` wires all 8 application containers together with PostgreSQL 16, Redis 7, Prometheus (`:9090`), and Grafana (`:3000` with a provisioned overview dashboard) over the `tradeone-net` bridge network (while `SQLSERVER_ODBC_STR` remains supported for MS SQL Server). In CI on `main`, images are built cleanly on Ubuntu runners, scanned for `CRITICAL`/`HIGH` vulnerabilities by Trivy, and pushed with immutable Git-SHA tags to 8 private Amazon ECR repositories (with lifecycle policies retaining the last 5 images per service).

```mermaid
flowchart LR
    Code["8 Service Folders<br/>Dockerfile + requirements.txt"] -->|"docker build"| Img["8 Container Images<br/>Tagged with github.sha"]
    Img -->|"Local Compose (tradeone-net)"| Compose["Docker Compose Stack<br/>8 App Services + PostgreSQL + Redis<br/>+ Prometheus (:9090) + Grafana (:3000)"]
    Img -->|"CI on main push"| Trivy["Trivy Image Scanner<br/>aquasecurity/trivy-action v0.35.0<br/>(SHA-Pinned, ignore-unfixed)"]
    Trivy -->|"OIDC Push via ecr-push role"| ECR["Amazon ECR (us-east-2)<br/>AWS_ACCOUNT_ID.dkr.ecr.us-east-2<br/>8 Private tradeone/* Repos (Immutable)"]
```

---

## 4. GitHub Actions CI/CD & Terraform Workflow (Live)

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

## 5. AWS Keyless OIDC & IAM Security Flow (Live)

Static IAM access keys (`AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`) and the legacy `github-tradeone-cicd` IAM user have been completely decommissioned. Both GitHub Actions (configured via `infra/bootstrap/oidc_iam.tf` and `s3_state.tf`) and local CLI administration rely strictly on short-lived credentials.

```mermaid
sequenceDiagram
    autonumber
    participant Runner as GitHub Actions Runner<br/>(id-token: write)
    participant GH_OIDC as GitHub OIDC Provider<br/>(token.actions.githubusercontent.com)
    participant STS as AWS STS<br/>(AssumeRoleWithWebIdentity)
    participant IAM as AWS IAM Trust Policy<br/>(Account AWS_ACCOUNT_ID)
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

## 6. Target Cloud Runtime — AWS VPC, EKS & Observability (Target — Next Phase)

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
