const TOKEN_KEY = "tradeone_jwt";

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

let unauthorizedHandler: ((reason?: string) => void) | null = null;

export function setUnauthorizedHandler(fn: ((reason?: string) => void) | null): void {
  unauthorizedHandler = fn;
}

export function getStoredToken(): string | null {
  return sessionStorage.getItem(TOKEN_KEY);
}

export function setStoredToken(token: string): void {
  sessionStorage.setItem(TOKEN_KEY, token);
}

export function clearStoredToken(): void {
  sessionStorage.removeItem(TOKEN_KEY);
}

const BROKER_TOKEN_EXPIRED_KEYWORDS = ["api_key", "access_token", "expired", "invalid", "token"];

export function isBrokerTokenExpiredMessage(msg: string): boolean {
  const lower = msg.toLowerCase();
  return BROKER_TOKEN_EXPIRED_KEYWORDS.some((k) => lower.includes(k));
}

async function request<T>(path: string, init: RequestInit = {}, auth = true): Promise<T> {
  const headers = new Headers(init.headers);
  if (auth) {
    const token = getStoredToken();
    if (token) {
      headers.set("Authorization", `Bearer ${token}`);
    }
  }
  if (init.body && typeof init.body === "string" && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const resp = await fetch(path, { ...init, headers });
  const text = await resp.text();
  let parsed: unknown = null;
  if (text) {
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = text;
    }
  }

  if (!resp.ok) {
    const detail =
      typeof parsed === "object" && parsed !== null && "detail" in parsed
        ? String((parsed as { detail: unknown }).detail)
        : `Request failed with HTTP ${resp.status}`;

    if (resp.status === 401 && auth) {
      clearStoredToken();
      unauthorizedHandler?.(detail);
    }
    if (resp.status === 429) {
      throw new ApiError(429, detail || "Rate limit exceeded. Please wait a minute and retry.");
    }
    throw new ApiError(resp.status, detail);
  }

  return parsed as T;
}

export type MarketCode = "NSE" | "BSE" | "US";
export type TimeframeCode = "5m" | "15m" | "30m" | "1h" | "1d" | "1wk" | "1mo";

export interface MarketTickerItem {
  symbol: string;
  name?: string;
  exchange: string;
}

export interface MarketTickersResponse {
  market: string;
  source: string;
  cached: boolean;
  updated_at: string | null;
  count: number;
  tickers: MarketTickerItem[];
}
export type AllocationStrategy =
  | "Skip Capital Allocation"
  | "Fixed Limit Per Stock"
  | "Equal Split Across All Tickers";

export interface UserProfile {
  UserID: number;
  Username: string;
  FirstName: string;
  LastName: string;
  Email: string;
  DOB?: string;
  Role: string;
  KiteConnected: boolean;
}

export interface AdminUserRow {
  UserID: number;
  Username: string;
  Email: string | null;
  Role: string;
  KiteConnected: boolean;
}

export interface BacktestOhlcvPoint {
  Date: string;
  Open: number;
  High: number;
  Low: number;
  Close: number;
  Volume: number;
}

export interface BacktestTrade {
  Ticker: string;
  "Entry Date": string;
  "Entry Price": number;
  "Exit Date": string;
  "Exit Price": number;
  "Exit Reason"?: string;
  Status: string;
  "Bars Held"?: number;
  "Allocated ()"?: number;
  "P&L ()"?: number;
  "P&L (%)": number;
  "Return (%)"?: number;
}

export interface PortfolioSummary {
  "Skip Allocation": boolean;
  "Starting Capital": number;
  "Ending Portfolio Value": number;
  "Net Profit ()": number;
  "Unrealized P&L ()": number;
  "Portfolio Return (%)": number;
  "Idle Cash": number;
}

export interface BacktestItem {
  ticker: string;
  data_found: boolean;
  record_count: number;
  results: {
    total_trades: number;
    win_rate: number;
    cumulative_pnl: number;
    best_trade?: number;
    max_drawdown: number;
    sharpe_ratio: number;
    trades: BacktestTrade[];
  } | null;
  ohlcv: BacktestOhlcvPoint[];
}

export interface BacktestResponse {
  strategy_name: string;
  requested_count: number;
  successful_count: number;
  items: BacktestItem[];
  all_trades: BacktestTrade[];
  portfolio_summary: PortfolioSummary;
}

export interface SavedStrategy {
  StrategyID: number;
  Ticker: string;
  StrategyName: string;
  BuyRule: string;
  SellRule: string;
}

export interface BrokerConfig {
  key_configured: boolean;
  secret_configured: boolean;
  token_configured: boolean;
  using_global_fallback: boolean;
  auto_trade_enabled: boolean;
  auto_trade_mode: "PAPER" | "LIVE";
  live_eligible?: boolean;
  watchlist?: string[];
  auto_trade_strategy_id?: number | null;
  auto_trade_market?: MarketCode;
  last_watchlist_scan_at?: string | null;
  last_watchlist_scan?: UserScanResponse | null;
}

export interface BrokerOrder {
  order_id?: string;
  tradingsymbol?: string;
  transaction_type?: string;
  quantity?: number;
  price?: number;
  status?: string;
  order_type?: string;
  variety?: string;
  order_timestamp?: string;
  [key: string]: unknown;
}

export interface UserScanCandidate {
  strategy: string;
  ticker: string;
  market_ticker?: string;
  market?: string;
  data_found: boolean;
  close: number | null;
  limit_price: number | null;
  signal_date?: string | null;
  buy_signal: boolean;
  sell_signal: boolean;
  entry_met?: boolean;
  exit_met?: boolean;
  is_fresh_entry?: boolean;
  still_holding?: boolean;
  entry_trigger_date?: string | null;
  position_status?: string;
  preview_status?: string;
  error?: string | null;
  signal_reason?: string;
  buy_reason?: string;
  sell_reason?: string;
  reason: string;
  has_open_position?: boolean;
  entry_price?: number | null;
  entry_date?: string | null;
}

export interface UserScanExecution {
  user_id?: number;
  strategy?: string;
  ticker?: string;
  side?: string;
  mode?: string;
  price?: number;
  executed: boolean;
  order_id?: string | null;
  reason?: string;
}

export interface UserScanResponse {
  ran_at: string;
  mode: "PAPER" | "LIVE";
  market?: MarketCode;
  watchlist?: string[];
  auto_trade_enabled?: boolean;
  auto_executed?: boolean;
  kite_connected: boolean;
  strategies_evaluated: Array<{ strategy_id: number | null; strategy_name: string }>;
  evaluated: UserScanCandidate[];
  buy_candidates: UserScanCandidate[];
  sell_candidates: UserScanCandidate[];
  executions: UserScanExecution[];
  errors?: string[];
}

export interface TradeRow {
  TradeID: number;
  "Broker Order ID": string | null;
  Ticker: string;
  "Entry Date": string | null;
  "Entry Price": number | null;
  "Exit Date": string | null;
  "Exit Price": number | null;
  "P&L (%)": number | null;
  "Bars Held": number;
  "Order Status": string | null;
  Status: string | null;
}

export interface AiStockMetrics {
  symbol?: string;
  company_name?: string;
  sector?: string;
  industry?: string;
  currency?: string;
  current_price?: number | null;
  market_cap?: number | null;
  pe_ratio?: number | null;
  roe?: number | null;
  debt_to_equity?: number | null;
  week_52_high?: number | null;
  week_52_low?: number | null;
}

export interface AiFinancialRecord {
  period: string;
  revenue: number | null;
  pat: number | null;
  borrowings: number | null;
  operating_cash_flow: number | null;
  free_cash_flow: number | null;
}

export interface AiAnalyzeResponse {
  symbol: string;
  company_name: string;
  metrics: AiStockMetrics;
  quarterly_financials: AiFinancialRecord[];
  annual_financials: AiFinancialRecord[];
  holders?: {
    major?: Array<{ metric: string; value: string }>;
    institutional?: Array<{ holder: string; pct_held: string }>;
  };
  ai_report: string;
  sources: Array<{ title: string; url: string }>;
  cached: boolean;
  cache_age_hours?: number;
}

export const api = {
  async login(
    username: string,
    password: string
  ): Promise<{ access_token: string; role: string; user_id: number }> {
    const form = new URLSearchParams({ username, password });
    return request(
      "/api/auth/token",
      {
        method: "POST",
        headers: { "Content-Type": "application/x-www-form-urlencoded" },
        body: form.toString(),
      },
      false
    );
  },

  register(payload: {
    first_name: string;
    last_name: string;
    dob: string;
    email: string;
    username: string;
    password: string;
  }) {
    return request<{ message: string; user_id: number }>(
      "/api/auth/register",
      { method: "POST", body: JSON.stringify(payload) },
      false
    );
  },

  getMe() {
    return request<UserProfile>("/api/users/me");
  },

  runBacktest(payload: {
    tickers: string[];
    start_date?: string | null;
    end_date?: string | null;
    strategy_name: "SMA_9" | "Listing_Month" | "Custom";
    include_ohlcv: boolean;
    data_only: boolean;
    market: MarketCode;
    interval: TimeframeCode;
    from_listing: boolean;
    buy_rule?: string;
    sell_rule?: string;
    allocation_strategy: AllocationStrategy;
    total_capital: number;
    fixed_limit?: number | null;
  }) {
    return request<BacktestResponse>("/api/engine/backtest", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getStrategies() {
    return request<SavedStrategy[]>("/api/strategies");
  },

  saveStrategy(payload: {
    strategy_name: string;
    ticker: string;
    buy_rule?: string;
    sell_rule?: string;
  }) {
    return request<{ message: string; strategy_id: number }>("/api/strategies", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  deleteStrategy(id: number) {
    return request<{ message: string }>(`/api/strategies/${id}`, { method: "DELETE" });
  },

  getBrokerConfig() {
    return request<BrokerConfig>("/api/broker/config");
  },

  updateBrokerConfig(payload: {
    kite_api_key?: string;
    kite_api_secret?: string;
    request_token?: string;
    auto_trade_enabled?: boolean;
    auto_trade_mode?: "PAPER" | "LIVE";
    watchlist?: string[];
    auto_trade_strategy_id?: number | null;
    auto_trade_market?: MarketCode;
    clear_credentials?: boolean;
  }) {
    return request<BrokerConfig>("/api/broker/config", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  getBrokerLoginUrl() {
    return request<{ login_url: string }>("/api/broker/login-url");
  },

  setBrokerToken(request_token: string) {
    return request<{ message: string }>("/api/broker/set-token", {
      method: "POST",
      body: JSON.stringify({ request_token }),
    });
  },

  getBrokerStatus() {
    return request<{ connected: boolean }>("/api/broker/status");
  },

  getBrokerFunds() {
    return request<{ cash: number; net_margin: number }>("/api/broker/funds");
  },

  getBrokerOrders() {
    return request<BrokerOrder[]>("/api/broker/orders");
  },

  runUserScan(payload: {
    tickers?: string[];
    strategy_id?: number | null;
    auto_execute?: boolean;
    quantity?: number;
    variety?: "AMO" | "REGULAR";
    market?: MarketCode;
    save_watchlist?: boolean;
  }) {
    return request<UserScanResponse>("/api/broker/scan-now", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getWatchlistSignals(strategyId?: number | null) {
    const qs =
      strategyId !== null && strategyId !== undefined ? `?strategy_id=${strategyId}` : "";
    return request<UserScanResponse>(`/api/broker/watchlist/signals${qs}`);
  },

  runScanAndExecute(payload: {
    tickers: string[];
    window?: number;
    auto_execute?: boolean;
    quantity?: number;
    strategy_id?: number | null;
  }) {
    return request<{
      kite_connected: boolean;
      mode?: string;
      scanned: Array<Record<string, unknown>>;
      buy_candidates: Array<Record<string, unknown>>;
      executions: Array<Record<string, unknown>>;
    }>("/api/orchestrator/scan-and-execute", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  runScheduledScan(payload: { tickers?: string[]; quantity?: number } = {}) {
    return request<{
      ran_at: string;
      users_scanned: number;
      executions: UserScanExecution[];
    }>("/api/orchestrator/run-scheduled-scan", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getTrades() {
    return request<TradeRow[]>("/api/trades");
  },

  getMarketTickers(market: MarketCode = "NSE") {
    const params = new URLSearchParams({ market });
    return request<MarketTickersResponse>(`/api/market/tickers?${params.toString()}`);
  },

  analyzeStock(ticker: string, force_refresh = false) {
    return request<AiAnalyzeResponse>("/api/ai/analyze", {
      method: "POST",
      body: JSON.stringify({ ticker, force_refresh }),
    });
  },

  chatStock(
    ticker: string,
    question: string,
    history: Array<{ role: string; content: string }>
  ) {
    return request<{ answer: string; sources: Array<{ title: string; url: string }> }>(
      "/api/ai/chat",
      {
        method: "POST",
        body: JSON.stringify({ ticker, question, history }),
      }
    );
  },

  getUsers() {
    return request<AdminUserRow[]>("/api/users");
  },

  deleteUser(userId: number) {
    return request<{ message: string }>(`/api/users/${userId}`, { method: "DELETE" });
  },
};
