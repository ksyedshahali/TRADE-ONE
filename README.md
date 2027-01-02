# Trade One (v5)

**Live Production:** [`https://www.1tradeone.com`](https://www.1tradeone.com)

**Trade One** is a multi-user algorithmic backtesting, rule-based stock scanning, automated order-execution (paper & Zerodha Kite live), and AI equity research platform. Built as a **React + TypeScript SPA** behind **Caddy**, a **FastAPI API Gateway**, and **6 isolated Python microservices** running in Docker Compose on AWS Lightsail (`Ubuntu-1`, `us-east-2`), with keyless GitHub OIDC-to-SSM deploys and an external AWS Bedrock SRE Watchdog.

---

## v5 Production Architecture

```mermaid
flowchart LR
    User["Trader / Browser"] -->|"HTTPS"| CF["Cloudflare Edge + Tunnel<br/>(cloudflared)"]

    subgraph Lightsail["AWS Lightsail Ubuntu-1 (2 vCPU / 4 GB • Port 22 Closed)"]
        direction TB
        Caddy["Caddy + React SPA (:80)<br/>frontend-react/"] -->|"/api/* & /kite/callback*"| GW["FastAPI Gateway (:8000)<br/>JWT Auth • Rate Limits • /health/deep"]

        subgraph Services["6 FastAPI Microservices"]
            direction TB
            AUTH["auth-service (:8001)<br/>bcrypt • PyJWT • RBAC"]
            MKT["market-data-service (:8002)<br/>NSE jugaad_data • yfinance"]
            ENG["engine-service (:8003)<br/>Backtester • Rule Scanner"]
            BRK["broker-service (:8004)<br/>Kite IPv4 • Auto-Trader"]
            LDG["ledger-service (:8005)<br/>Strategies • TradeLogs"]
            AI["ai-assistant (:8006)<br/>Financials • DDG • Gemini"]
        end

        subgraph Data["Persistence & Caching"]
            direction TB
            PG[("PostgreSQL 16<br/>3NF + Alembic")]
            REDIS[("Redis 7<br/>Market Cache + Lua Lock")]
            AICACHE[("SQLite<br/>24h AI Cache")]
        end

        OBS["Prometheus (:9090) + Grafana (:3000)"]

        GW --> Services
        AUTH --> PG
        BRK --> PG
        LDG --> PG
        MKT --> REDIS
        ENG --> REDIS
        AI --> AICACHE
        OBS -.->|"Scrape /metrics"| GW
        OBS -.->|"Scrape /metrics"| Services
    end

    CF --> Caddy

    subgraph CICD["GitHub Actions -> Keyless OIDC / SSM"]
        GH["ci.yml: validate • frontend-build • trivy-fs"] -->|"OIDC JWT -> AWS SSM"| SSM["scripts/ssm-deploy.sh<br/>Path-Aware Docker Rebuild"]
    end
    SSM -.->|"Deploy main"| Lightsail

    subgraph Watchdog["AWS Bedrock Watchdog (infra/watchdog/)"]
        EB["EventBridge (5m) -> Lambda"] -->|"Bedrock Converse on Failure"| Alerts["SNS Email + Discord"]
    end
    EB -->|"GET /api/health/deep"| CF
```

---

## Production Load-Test Benchmarks (`2 vCPU / 4 GB` Lightsail)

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

---

## Tech Stack (v5)

| Layer | Technologies & Modules |
| :--- | :--- |
| **Frontend & Edge** | React 18, TypeScript, Vite, Recharts (`frontend-react/`), served by Caddy (`Caddyfile`) behind `cloudflared` |
| **Gateway & Microservices** | Python 3.13, FastAPI, `httpx`, `uvicorn` across `gateway/` (`:8000`) and 6 services (`:8001`–`:8006`) |
| **Quant & AI Engine** | `pandas`, `numpy`, `shared/rule_parser.py` allowlist evaluator, `jugaad_data`, `yfinance`, `ddgs`, `google-genai` |
| **Data & Migrations** | PostgreSQL 16 (prod/Compose), SQLite (`trade_one_local.db` dev), MS SQL Server (`pyodbc`), SQLAlchemy 2, Alembic (`0001`→`0004`), Redis 7, SQLite AI cache (`ai_analysis_cache`) |
| **Observability & SRE** | Prometheus (`prometheus-fastapi-instrumentator` + custom metrics), Grafana, CloudWatch `awslogs` (`/tradeone/v5/*`), `k6` (`infra/loadtest/`), AWS Bedrock Watchdog (`infra/watchdog/`) |
| **CI/CD & IaC** | GitHub Actions (`.github/workflows/ci.yml`), Trivy FS scan, AWS OIDC → SSM (`scripts/ssm-deploy.sh`), Terraform (`infra/watchdog/`, `infra/bootstrap/`, `infra/always-on/`) |

---

## Security & Reliability Highlights

- **Redis Lua Concurrency Lock (`services/engine_service/concurrency.py`):** Atomic Redis `ZSET` Lua semaphore (`_ACQUIRE_LUA`) prunes stale entries (`ZREMRANGEBYSCORE`), caps concurrent backtests (`BACKTEST_MAX_CONCURRENCY=2`, `180s` self-healing TTL, in-process fallback), and returns HTTP `429` (`Retry-After: 5`) when saturated to protect host RAM.
- **Keyless OIDC-to-SSM Deploys (`.github/workflows/ci.yml`, `scripts/ssm-deploy.sh`):** Pushes to `main` pass `validate`, `frontend-build`, and `trivy-fs`, then exchange a GitHub OIDC JWT for `github-tradeone-ssm-deploy` via AWS STS (`Port 22` closed, zero static SSH/AWS CI keys). `ssm-deploy.sh` runs path-aware builds for changed services while enforcing `mem_limit` and `oom_score_adj` caps (`docker-compose.prod.yml`).
- **AWS Bedrock Watchdog (`infra/watchdog/`):** EventBridge Scheduler (`rate(5 minutes)`) invokes an orchestrator Lambda to probe `/api/health/deep` (HMAC-verified `X-Health-Token`) and Lightsail status. State deduplication in SSM (`/tradeone/v5/watchdog/state`) ensures Amazon Bedrock Converse (`us.amazon.nova-lite-v1:0`) is invoked only on failures—calling `fetch_health`, `fetch_metrics`, and secret-redacted `fetch_logs` before sending SNS/Discord alerts (guarded by a `$5/month` AWS Budget alert).
- **Execution & Credential Safety:** `gateway` enforces `PyJWT` (`HS256`) auth and sliding-window rate limits (`/api/auth/*`, `/api/engine/backtest`, `/api/ai/*`). `TradeLogs` rows are written only with a confirmed `PAPER-...` or Zerodha Kite `order_id`; `LIVE` execution stays locked unless the user supplies per-user Fernet-encrypted Kite keys (`KiteApiKeyEncrypted`/`KiteApiSecretEncrypted`) and a daily `request_token` over IPv4-pinned `socket.getaddrinfo` (`kite_client.py`).

---

## Quick Start

### Option A: Docker Compose Stack (Recommended)

```bash
cp .env.example .env
# Set POSTGRES_PASSWORD, GRAFANA_ADMIN_PASSWORD, JWT_SECRET_KEY, TOKEN_ENCRYPTION_KEY, GEMINI_API_KEY
docker compose up --build
```

| Local Endpoint | URL |
| :--- | :--- |
| **React Frontend (Caddy)** | `http://127.0.0.1:80` |
| **API Gateway Swagger / Health** | `http://127.0.0.1:8000/docs` • `/health` |
| **Prometheus / Grafana** | `http://127.0.0.1:9090` • `http://127.0.0.1:3000` |

### Option B: Local Python `.venv` + Vite Dev Server

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env

# Optional: run migrations & bootstrap an admin account (SQLite trade_one_local.db auto-creates)
alembic upgrade head
python -m services.auth_service.create_admin --username admin
```

Start the 7 Python FastAPI processes (`gateway.main:app --port 8000`, `services.auth_service.main:app --port 8001`, `services.market_data_service.main:app --port 8002`, `services.engine_service.main:app --port 8003`, `services.broker_service.main:app --port 8004`, `services.ledger_service.main:app --port 8005`, `services.ai_assistant.main:app --port 8006` with `uvicorn`), then start the React dev UI (`http://127.0.0.1:5173`, proxying `/api/*` & `/kite/*` to `:8000`):

```powershell
cd frontend-react; npm ci; npm run dev
```

### Verification Commands

```powershell
.\.venv\Scripts\python.exe -m compileall -q .
.\.venv\Scripts\pytest.exe -q
cd frontend-react; npx tsc --noEmit; npm run build
```
