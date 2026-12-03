# Trade One — Microservices Algorithmic Trading, Backtesting & AI Equity Analyst Platform (v2.0)

**Trade One** is a multi-user quantitative backtesting, stock scanning, automated order-execution, and AI equity research platform built on an **8-service Python microservices architecture** behind a centralized **FastAPI API Gateway**.

Designed for Docker, Kubernetes, Terraform, Argo CD, and Prometheus/Grafana observability—separating CPU-bound quantitative backtesting, mission-critical broker execution, and high-latency LLM research into independently scalable services.

---

## System Architecture

```mermaid
flowchart LR
    User["Trader / Browser"] --> UI["Streamlit Thin Client<br/>(:8501)<br/>Dashboard + @st.fragment AI Dock"]
    UI -->|"HTTP / JSON + Bearer JWT"| GW["FastAPI API Gateway<br/>(:8000)<br/>JWT Auth • Rate Limit • Orchestrator • /metrics"]

    GW --> Auth["Auth & User Service<br/>(:8001)<br/>bcrypt • PyJWT • RBAC"]
    GW --> Mkt["Market Data Service<br/>(:8002)<br/>jugaad_data • yfinance"]
    GW --> Eng["Quant & Scanner Service<br/>(:8003)<br/>SMA / RSI / MACD • Backtester"]
    GW --> Brk["Broker Service<br/>(:8004)<br/>Zerodha Kite • Fernet Tokens"]
    GW --> Ldg["Strategy & Trade Ledger<br/>(:8005)<br/>Strategies & Confirmed Trades"]
    GW --> AI["AI Analyst Service<br/>(:8006)<br/>Financials • Web Search • Gemini"]

    Eng -.->|"OHLCV Fetch"| Mkt
    Mkt --> Redis[("Redis Cache (:6379)<br/>+ Disk Fallback")]
    Brk --> Kite["Zerodha Kite API<br/>(IPv4 Only)"]
    AI --> YF["Yahoo Finance + DuckDuckGo + Gemini"]
    AI --> AICache[("24h SQLite Cache<br/>Schema-Versioned")]

    Auth --> DB[("Relational DB (SQLAlchemy + Alembic)<br/>SQLite (Local) / MS SQL Server / PostgreSQL")]
    Ldg --> DB
    Brk --> DB
```

---

## Service & Port Map (8 Services)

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

---

## Key Engineering Highlights

* **Safe Order Orchestration ("Ghost-Trade" Prevention):** `/api/orchestrator/scan-and-execute` scans via Engine (`:8003`), verifies an active broker session (`:8004`), places the order (`:8004`), and writes to the Trade Ledger (`:8005`) **only** after receiving a confirmed `broker_order_id`.
* **Defensive AI Data Pipeline:** Resolves missing Yahoo Finance market caps via a 6-tier fallback (`info` → `fast_info` → `sharesOutstanding × price` → balance sheet shares → income statement shares → `P/E × PAT`), caches payloads for 24 hours with automatic `CACHE_SCHEMA_VERSION` invalidation, and grounds Gemini summaries strictly on fetched data + web snippets.
* **Non-Blocking UI Architecture (`@st.fragment`):** Isolates the bottom-right AI Analyst drawer using `st.rerun(scope="fragment")` so opening, resizing, or chatting in the drawer never interrupts or wipes active dashboard backtests.
* **Security by Default:** Centralized Gateway JWT verification, sliding-window auth rate limiting (`429`), Fernet symmetric encryption for broker tokens at rest, and `ALLOW_SEED=false` + `X-Seed-Secret` protection on seed endpoints.

---

## Quick Start (Run All 8 Services Locally)

### 1. Create a virtual environment and install dependencies
```bash
git clone [https://github.com/ksyedshahali/TRADE-ONE.git](https://github.com/ksyedshahali/TRADE-ONE.git)
cd TRADE-ONE
python -m venv .venv

# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / WSL / macOS:
# source .venv/bin/activate

pip install -r requirements.txt
```

### 2. Configure environment variables
```bash
cp .env.example .env
```
Edit `.env` to set `JWT_SECRET_KEY`, `TOKEN_ENCRYPTION_KEY`, `GEMINI_API_KEY`, and (optionally) `KITE_API_KEY` / `KITE_API_SECRET`.
* Uses SQLite (`trade_one_local.db`) by default for instant local testing.
* Uncomment `SQLSERVER_ODBC_STR` or `DATABASE_URL` to connect to MS SQL Server or PostgreSQL.

### 3. Run database migrations (optional — tables also auto-create locally)
```bash
alembic upgrade head
```

### 4. Start all 8 services in one command
```bash
python scripts/run_local.py
```

| Interface | URL |
| :--- | :--- |
| **Streamlit Dashboard** | `http://127.0.0.1:8501` |
| **API Gateway Swagger Docs** | `http://127.0.0.1:8000/docs` |
| **Gateway Health / Ready** | `http://127.0.0.1:8000/health` |
| **Prometheus Metrics** | `http://127.0.0.1:8000/metrics` |

### 5. Seed demo accounts (optional)
```bash
curl -X POST [http://127.0.0.1:8000/api/auth/internal/seed](http://127.0.0.1:8000/api/auth/internal/seed) -H "X-Seed-Secret: dev-seed-secret-change-me"
```
* **Admin:** `admin` / `Admin@123`
* **Trader:** `trader1` / `Trader@123`

### 6. Run automated tests
```bash
pytest -v
```

---

## Production Cloud & DevOps Roadmap (Active Next Phase)

- [ ] **Containerization & Observability:** Multi-stage Dockerfiles for all 8 services + `docker-compose.yml` with Redis, managed RDBMS, Prometheus, and Grafana dashboards.
- [ ] **Infrastructure as Code (AWS):** Modular Terraform provisioning VPC (public/private subnets, NAT, ALB), Amazon EKS, RDS, ECR, and AWS Secrets Manager with remote S3 state.
- [ ] **CI/CD & GitOps:** GitHub Actions pipeline with AWS OIDC running `pytest`, Trivy container scanning, ECR publishing, and Helm/Argo CD deployment.
- [ ] **Production Hardening:** Move Gateway rate limiting to Redis, enforce Kubernetes `NetworkPolicies`, and add broker-to-ledger idempotency reconciliation.

- CI/CD: Keyless AWS OIDC authentication enabled for ECR and Terraform.