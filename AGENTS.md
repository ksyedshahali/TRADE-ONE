# AGENTS.md

## Architecture (Trade One v5)
- **Active Frontend (`frontend-react/`):** React + TypeScript + Vite SPA served by Caddy (`Caddyfile`), routing `/api/*` and `/kite/callback*` to `gateway/` port `8000` (behind `cloudflared` in production). **Never edit legacy `frontend/`**.
- **Backend (`gateway/` + `services/`):** FastAPI gateway (`gateway/`, port `8000`) fronting 6 microservices:
  - `services/auth_service` (`8001`)
  - `services/market_data_service` (`8002`)
  - `services/engine_service` (`8003`)
  - `services/broker_service` (`8004`)
  - `services/ledger_service` (`8005`)
  - `services/ai_assistant` (`8006`)
- **Database & Cache:** SQLAlchemy tables in `shared/models.py` migrated by `alembic/versions/` (PostgreSQL, SQL Server, or local SQLite `trade_one_local.db`), plus a separate SQLite cache (`ai_analysis_cache`, `AI_CACHE_DB`) in `services/ai_assistant/main.py` and optional Redis.
- **External Watchdog (`infra/watchdog/`):** AWS EventBridge + Lambdas + Bedrock Converse monitor `/api/health/deep` externally (in-app AIOps has been removed).

## Verification Commands
Run these checks before completing changes (on Windows use `.\.venv\Scripts\python.exe` for Python commands):
- Python syntax: `python3 -m compileall -q .`
- Backend test suite: `pytest -q` (or targeted subset during iteration, e.g. `pytest tests/test_security.py tests/test_engine.py -q`)
- Frontend typecheck & build: `cd frontend-react && npx tsc --noEmit && npm run build`

## Code & Architecture Rules
- Mirror any new trading rule metric, keyword, or indicator in both `frontend-react/src/components/RuleBuilderField.tsx` and `shared/rule_parser.py`.
- Match gateway route rewriting in `gateway/main.py`: `/api/auth/*` and `/api/ai/*` drop their prefix when forwarded, while `/api/market/*`, `/api/engine/*`, `/api/broker/*`, `/api/strategies*`, and `/api/trades` keep `/market`, `/engine`, `/broker`, `/strategies`, and `/trades`.
- Pair every change in `shared/models.py` with a new `alembic/versions/` migration (`alembic upgrade head`), and quote `"Table"`/`"Column"` names in startup `ALTER TABLE` helpers (`shared/database.py`, `services/ledger_service/main.py`).
- Set `DATABASE_URL` before importing `shared.config` or `shared.database` (settings cache and engine bind on import).
- Keep `services/ai_assistant/main.py` cache data in its own SQLite `ai_analysis_cache` table (`AI_CACHE_DB`) rather than `shared/models.py`.
- Never write a `TradeLog` row without a confirmed `PAPER-...` or Kite `order_id`, and keep `LIVE` trading locked unless the user has personal encrypted Kite keys plus a daily `request_token`.

## Hard Boundaries
- **Secrets & Untracked Files:** Never commit `.env`, `*.pem`, `HEALTH_CHECK_TOKEN`, API secrets, or `Resume-TradeOne.ps1`. Never add `VITE_*` variables or secrets to `frontend-react/`.
- **Health Endpoint Security:** Never expose `/api/health/deep` or `/health/deep` without enforcing `X-Health-Token` validation.
- **Legacy Frontend:** Never modify `frontend/`; all UI work belongs in `frontend-react/`. Do not invent JS test scripts (`frontend-react/package.json` only has `typecheck` and `build`) or call backend microservices directly from the browser.
- **Test & Service Isolation:** Set `ENABLE_AUTO_TRADE_SCHEDULER=false` when importing or starting `services/broker_service/main.py` in scripts/tests, never import `services/broker_service/kite_client.py` into other services (forces IPv4-only lookups process-wide), and isolate `tests/test_api_integration.py` when passing custom `DATABASE_URL` across DB tests (it resets schema on setup/teardown).
