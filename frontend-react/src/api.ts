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
  Email: string;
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
  "P&L (%)": number;
}

export interface BacktestItem {
  ticker: string;
  data_found: boolean;
  record_count: number;
  results: {
    total_trades: number;
    win_rate: number;
    cumulative_pnl: number;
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
  portfolio_summary: Record<string, unknown>;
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

export interface AiOpsDiagnosis {
  summary: string;
  root_cause: string;
  evidence: string[];
  recommended_fix: string;
  tools_called: string[];
}

export const api = {
  async login(username: string, password: string): Promise<{ access_token: string; role: string; user_id: number }> {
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
    start_date?: string;
    end_date?: string;
    strategy_name: "SMA_9" | "Listing_Month" | "Custom";
    include_ohlcv: boolean;
    market: "NSE" | "BSE" | "US";
    buy_rule?: string;
    sell_rule?: string;
  }) {
    return request<BacktestResponse>("/api/engine/backtest", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  getStrategies() {
    return request<SavedStrategy[]>("/api/strategies");
  },

  saveStrategy(payload: { strategy_name: string; ticker: string; buy_rule?: string; sell_rule?: string }) {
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

  runScanAndExecute(payload: { tickers: string[]; window?: number; auto_execute?: boolean; quantity?: number }) {
    return request<{
      kite_connected: boolean;
      scanned: Array<Record<string, unknown>>;
      buy_candidates: Array<Record<string, unknown>>;
      executions: Array<Record<string, unknown>>;
    }>("/api/orchestrator/scan-and-execute", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  runScheduledScan(payload: { tickers?: string[]; quantity?: number } = {}) {
    return request<{ ran_at: string; users_scanned: number; executions: Array<Record<string, unknown>> }>(
      "/api/orchestrator/run-scheduled-scan",
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },

  getTrades() {
    return request<TradeRow[]>("/api/trades");
  },

  analyzeStock(ticker: string, force_refresh = false) {
    return request<{
      symbol: string;
      company_name: string;
      metrics: Record<string, unknown>;
      ai_report: string;
      sources: Array<{ title: string; url: string }>;
      cached: boolean;
    }>("/api/ai/analyze", {
      method: "POST",
      body: JSON.stringify({ ticker, force_refresh }),
    });
  },

  chatStock(ticker: string, question: string, history: Array<{ role: string; content: string }>) {
    return request<{ answer: string; sources: Array<{ title: string; url: string }> }>("/api/ai/chat", {
      method: "POST",
      body: JSON.stringify({ ticker, question, history }),
    });
  },

  getUsers() {
    return request<AdminUserRow[]>("/api/users");
  },

  deleteUser(userId: number) {
    return request<{ message: string }>(`/api/users/${userId}`, { method: "DELETE" });
  },

  diagnoseAiOps(question: string) {
    return request<AiOpsDiagnosis>("/api/ai/aiops/diagnose", {
      method: "POST",
      body: JSON.stringify({ question }),
    });
  },
};
