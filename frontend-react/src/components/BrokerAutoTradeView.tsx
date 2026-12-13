import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  ApiError,
  BrokerConfig,
  BrokerOrder,
  MarketCode,
  SavedStrategy,
  TradeRow,
  UserProfile,
  UserScanExecution,
  UserScanResponse,
  api,
  isBrokerTokenExpiredMessage,
} from "../api";
import {
  ActivityIcon,
  AlertCircleIcon,
  AlertTriangleIcon,
  ArrowLeftIcon,
  BookOpenIcon,
  BrandLogoIcon,
  CheckCircleIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  DownloadIcon,
  ExternalLinkIcon,
  InfoIcon,
  PanelLeftCloseIcon,
  PlugIcon,
  RefreshIcon,
  SaveIcon,
  SearchIcon,
  SettingsIcon,
  TrashIcon,
  XIcon,
  ZapIcon,
} from "./Icons";
import { TickerMultiSelect } from "./TickerMultiSelect";

const MARKET_OPTIONS: Array<{ label: string; code: MarketCode }> = [
  { label: "India (NSE)", code: "NSE" },
  { label: "India (BSE)", code: "BSE" },
  { label: "US (NASDAQ/NYSE)", code: "US" },
];

interface BrokerAutoTradeViewProps {
  currentUser: UserProfile;
  sidebarCollapsed: boolean;
  onCollapseSidebar: () => void;
  onBackToDashboard: () => void;
  onLoadStrategy: (strategy: SavedStrategy) => void;
  onBrokerBannerSync: () => void;
  externalNotice?: string | null;
  externalError?: string | null;
  topHeader: React.ReactNode;
}

export const BrokerAutoTradeView: React.FC<BrokerAutoTradeViewProps> = ({
  currentUser,
  sidebarCollapsed,
  onCollapseSidebar,
  onBackToDashboard,
  onLoadStrategy,
  onBrokerBannerSync,
  externalNotice,
  externalError,
  topHeader,
}) => {
  const [config, setConfig] = useState<BrokerConfig | null>(null);
  const [connected, setConnected] = useState(false);
  const [loginUrl, setLoginUrl] = useState<string | null>(null);
  const [loginUrlWarn, setLoginUrlWarn] = useState<string | null>(null);

  const [requestToken, setRequestToken] = useState("");
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [apiSecretInput, setApiSecretInput] = useState("");
  const [autoEnabled, setAutoEnabled] = useState(false);
  const [autoMode, setAutoMode] = useState<"PAPER" | "LIVE">("PAPER");
  const [credsOpen, setCredsOpen] = useState(false);

  const [strategies, setStrategies] = useState<SavedStrategy[]>([]);
  const [selectedStratId, setSelectedStratId] = useState<number | "">("");

  const [scannerMarket, setScannerMarket] = useState<MarketCode>("NSE");
  const [scannerStocks, setScannerStocks] = useState<string[]>([]);
  const [savedWatchlist, setSavedWatchlist] = useState<string[]>([]);
  const [scanAutoExec, setScanAutoExec] = useState(true);
  const [scanOutput, setScanOutput] = useState<UserScanResponse | null>(null);
  const watchlistHydratedRef = useRef(false);
  const [adminExecutions, setAdminExecutions] = useState<{
    ran_at: string;
    users_scanned: number;
    executions: UserScanExecution[];
  } | null>(null);

  const [trades, setTrades] = useState<TradeRow[]>([]);
  const [orders, setOrders] = useState<BrokerOrder[]>([]);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);

  const refreshAll = useCallback(async (skipSignals = false) => {
    setError(null);
    setWarning(null);

    const [cfgRes, statusRes, stratRes, tradeRes, signalsRes] = await Promise.allSettled([
      api.getBrokerConfig(),
      api.getBrokerStatus(),
      api.getStrategies(),
      api.getTrades(),
      skipSignals ? Promise.resolve(null) : api.getWatchlistSignals(),
    ]);

    const errors: string[] = [];
    let loadedStrategies: SavedStrategy[] = [];

    if (stratRes.status === "fulfilled") {
      loadedStrategies = stratRes.value;
      setStrategies(loadedStrategies);
      if (loadedStrategies.length > 0) {
        setSelectedStratId((prev) =>
          prev !== "" && loadedStrategies.some((s) => s.StrategyID === prev)
            ? prev
            : loadedStrategies[0].StrategyID
        );
      } else {
        setSelectedStratId("");
      }
    } else {
      errors.push(
        stratRes.reason instanceof ApiError
          ? `Strategies: ${stratRes.reason.message}`
          : "Failed to load saved strategies."
      );
    }

    if (tradeRes.status === "fulfilled") {
      setTrades(tradeRes.value);
    } else {
      errors.push(
        tradeRes.reason instanceof ApiError
          ? `Trades: ${tradeRes.reason.message}`
          : "Failed to load trade ledger."
      );
    }

    if (cfgRes.status === "fulfilled") {
      const cfg = cfgRes.value;
      setConfig(cfg);
      setAutoEnabled(cfg.auto_trade_enabled);
      setAutoMode(cfg.auto_trade_mode);
      setSavedWatchlist(cfg.watchlist || []);
      if (!watchlistHydratedRef.current) {
        setScannerStocks(cfg.watchlist || []);
        if (cfg.auto_trade_market) {
          setScannerMarket(cfg.auto_trade_market);
        }
        if (
          cfg.auto_trade_strategy_id &&
          loadedStrategies.some((s) => s.StrategyID === cfg.auto_trade_strategy_id)
        ) {
          setSelectedStratId(cfg.auto_trade_strategy_id);
        }
        watchlistHydratedRef.current = true;
      }
    } else {
      setConfig(null);
      const reason = cfgRes.reason;
      if (reason instanceof ApiError && reason.status === 404) {
        setWarning(
          "Broker auto-trade config (/api/broker/config) is unavailable on the running backend container; rebuild backend services to enable 8:40 AM config."
        );
      } else {
        errors.push(reason instanceof ApiError ? reason.message : "Failed to load broker config.");
      }
    }

    if (!skipSignals && signalsRes.status === "fulfilled" && signalsRes.value) {
      const sig = signalsRes.value;
      if (sig.watchlist) {
        setSavedWatchlist((prev) => (prev.length > 0 ? prev : sig.watchlist || []));
      }
      if (sig.evaluated && sig.evaluated.length > 0) {
        setScanOutput(sig);
      }
    }

    if (statusRes.status === "fulfilled") {
      const status = statusRes.value;
      if (status.connected) {
        try {
          const liveOrders = await api.getBrokerOrders();
          setOrders(liveOrders);
          setConnected(true);
        } catch (ordErr) {
          const detail = ordErr instanceof ApiError ? ordErr.message : "";
          if (isBrokerTokenExpiredMessage(detail)) {
            setConnected(false);
            setOrders([]);
            setWarning("Your Kite session has expired or is invalid. Please reconnect.");
          } else {
            setConnected(true);
            setOrders([]);
          }
        }
      } else {
        setConnected(false);
        setOrders([]);
        try {
          const loginRes = await api.getBrokerLoginUrl();
          setLoginUrl(loginRes.login_url);
          setLoginUrlWarn(null);
        } catch (urlErr) {
          setLoginUrl(null);
          setLoginUrlWarn(
            urlErr instanceof ApiError ? urlErr.message : "Kite API key not configured."
          );
        }
      }
    } else {
      setConnected(false);
      setOrders([]);
      const reason = statusRes.reason;
      errors.push(reason instanceof ApiError ? reason.message : "Failed to check broker status.");
    }

    if (errors.length > 0) {
      setError(errors.join(" | "));
    }
  }, []);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  const selectedStrategy =
    strategies.find((s) => s.StrategyID === selectedStratId) || null;

  async function handleConnectAccount(e: React.FormEvent) {
    e.preventDefault();
    if (!requestToken.trim()) return;
    setError(null);
    setNotice(null);
    setLoading(true);
    try {
      await api.setBrokerToken(requestToken.trim());
      setRequestToken("");
      setNotice("✅ Connected to Kite!");
      await refreshAll();
      onBrokerBannerSync();
    } catch (err) {
      setError(
        `Failed to connect: ${err instanceof ApiError ? err.message : "Unknown error"}`
      );
    } finally {
      setLoading(false);
    }
  }

  async function handleSaveConfig(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setNotice(null);
    setLoading(true);
    try {
      const updated = await api.updateBrokerConfig({
        kite_api_key: apiKeyInput.trim() || undefined,
        kite_api_secret: apiSecretInput.trim() || undefined,
        auto_trade_enabled: autoEnabled,
        auto_trade_mode: autoMode,
      });
      setConfig(updated);
      setApiKeyInput("");
      setApiSecretInput("");
      setNotice(
        `Saved broker config (8:40 AM IST: ${updated.auto_trade_enabled ? "ON" : "OFF"}, Mode: ${
          updated.auto_trade_mode
        }).`
      );
      await refreshAll();
      onBrokerBannerSync();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save broker config.");
    } finally {
      setLoading(false);
    }
  }

  async function handleClearCredentials() {
    setError(null);
    setNotice(null);
    setLoading(true);
    try {
      const updated = await api.updateBrokerConfig({ clear_credentials: true });
      setConfig(updated);
      setNotice("Saved Kite credentials cleared.");
      await refreshAll();
      onBrokerBannerSync();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to clear credentials.");
    } finally {
      setLoading(false);
    }
  }

  async function handleDeleteStrategy() {
    if (!selectedStrategy) return;
    setError(null);
    setNotice(null);
    setLoading(true);
    try {
      await api.deleteStrategy(selectedStrategy.StrategyID);
      setNotice(`Deleted strategy "${selectedStrategy.StrategyName}".`);
      await refreshAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete strategy.");
    } finally {
      setLoading(false);
    }
  }

  async function runScannerFlow(executeOrders: boolean) {
    if (scannerStocks.length === 0) {
      setWarning("Select at least one stock in the Scanner before running.");
      return;
    }
    setError(null);
    setWarning(null);
    setNotice(null);
    setAdminExecutions(null);
    setLoading(true);
    try {
      const res = await api.runUserScan({
        tickers: scannerStocks,
        strategy_id: selectedStrategy ? selectedStrategy.StrategyID : null,
        auto_execute: executeOrders,
        quantity: 1,
        variety: "AMO",
        market: scannerMarket,
        save_watchlist: true,
      });
      setScanOutput(res);
      if (res.watchlist && res.watchlist.length > 0) {
        setSavedWatchlist(res.watchlist);
      } else {
        setSavedWatchlist(scannerStocks);
      }
      if (executeOrders) {
        const placedCount = res.executions.filter((e) => e.executed).length;
        setNotice(
          `Automated trade run finished (${res.mode} mode): ${placedCount} order(s) placed across ${res.evaluated.length} watchlist stock(s).`
        );
      } else {
        setNotice(
          `Watchlist saved (${scannerStocks.length} stock(s)) & scanned: ${res.buy_candidates.length} met entry, ${res.sell_candidates.length} met exit.`
        );
      }
      await refreshAll(true);
    } catch (err) {
      if (err instanceof ApiError && err.status === 404) {
        try {
          const legacy = await api.runScanAndExecute({
            tickers: scannerStocks,
            auto_execute: executeOrders,
            quantity: 1,
          });
          setScanOutput({
            ran_at: new Date().toISOString(),
            mode: (legacy.mode as "PAPER" | "LIVE") || autoMode,
            market: scannerMarket,
            watchlist: scannerStocks,
            kite_connected: legacy.kite_connected,
            strategies_evaluated: [{ strategy_id: null, strategy_name: "SMA(9)" }],
            evaluated: legacy.scanned.map((s) => ({
              strategy: "SMA(9)",
              ticker: String(s.ticker ?? ""),
              data_found: Boolean(s.data_found),
              close: s.close !== undefined && s.close !== null ? Number(s.close) : null,
              limit_price: s.close !== undefined && s.close !== null ? Number(s.close) : null,
              buy_signal: Boolean(s.buy_signal),
              sell_signal: false,
              buy_reason: s.buy_signal ? "Close > SMA(9)" : "",
              sell_reason: "",
              reason: "",
            })),
            buy_candidates: legacy.buy_candidates.map((c) => ({
              strategy: "SMA(9)",
              ticker: String(c.ticker ?? ""),
              data_found: true,
              close: c.close !== undefined && c.close !== null ? Number(c.close) : null,
              limit_price:
                c.limit_price !== undefined && c.limit_price !== null
                  ? Number(c.limit_price)
                  : c.close !== undefined && c.close !== null
                  ? Number(c.close)
                  : null,
              buy_signal: true,
              sell_signal: false,
              buy_reason: "Close > SMA(9)",
              sell_reason: "",
              reason: "",
            })),
            sell_candidates: [],
            executions: legacy.executions.map((ex) => ({
              ticker: String(ex.ticker ?? ""),
              side: "BUY",
              mode: (ex.mode as string) || autoMode,
              executed: Boolean(ex.executed),
              order_id: ex.order_id ? String(ex.order_id) : null,
              reason: ex.reason ? String(ex.reason) : undefined,
            })),
          });
          setWarning(
            "Running backend lacks /api/broker/scan-now (404); executed default SMA(9) scan via /api/orchestrator/scan-and-execute instead."
          );
          await refreshAll(true);
          return;
        } catch (fallbackErr) {
          setError(
            `Scanner failed: ${
              fallbackErr instanceof ApiError ? fallbackErr.message : "Unknown error"
            }`
          );
          return;
        }
      }
      setError(`Scanner failed: ${err instanceof ApiError ? err.message : "Unknown error"}`);
    } finally {
      setLoading(false);
    }
  }

  async function handleSaveWatchlist(overrideList?: string[]) {
    const nextList = overrideList ?? scannerStocks;
    setError(null);
    setWarning(null);
    setNotice(null);
    setLoading(true);
    try {
      const updated = await api.updateBrokerConfig({
        watchlist: nextList,
        auto_trade_strategy_id: selectedStrategy ? selectedStrategy.StrategyID : null,
        auto_trade_market: scannerMarket,
      });
      setConfig(updated);
      const saved = updated.watchlist || nextList;
      setSavedWatchlist(saved);
      setScannerStocks(saved);
      if (saved.length === 0) {
        setScanOutput(null);
        setNotice("Watchlist cleared.");
      } else {
        const sig = await api.getWatchlistSignals(selectedStrategy ? selectedStrategy.StrategyID : null);
        setScanOutput(sig);
        setNotice(
          `Saved watchlist (${saved.length} stock(s)) and evaluated triggers: ${sig.buy_candidates.length} entry, ${sig.sell_candidates.length} exit.`
        );
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save watchlist.");
    } finally {
      setLoading(false);
    }
  }

  async function handleStrategySelectionChange(nextId: number) {
    setSelectedStratId(nextId);
    if (savedWatchlist.length === 0) return;
    try {
      await api.updateBrokerConfig({ auto_trade_strategy_id: nextId });
      const sig = await api.getWatchlistSignals(nextId);
      setScanOutput(sig);
    } catch {
      // Non-fatal if user is previewing offline
    }
  }

  async function handleRunScanner() {
    await runScannerFlow(false);
  }

  async function handleAutomateTrades() {
    if (scannerStocks.length === 0) {
      setWarning("Select at least one stock in the Scanner before automating trades.");
      return;
    }
    setError(null);
    setWarning(null);
    setNotice(null);
    setLoading(true);
    try {
      const updated = await api.updateBrokerConfig({
        auto_trade_enabled: true,
        auto_trade_mode: autoMode,
        watchlist: scannerStocks,
        auto_trade_strategy_id: selectedStrategy ? selectedStrategy.StrategyID : null,
        auto_trade_market: scannerMarket,
      });
      setConfig(updated);
      setAutoEnabled(updated.auto_trade_enabled);
      setAutoMode(updated.auto_trade_mode);
      setSavedWatchlist(updated.watchlist || scannerStocks);
    } catch (err) {
      if (!(err instanceof ApiError && err.status === 404)) {
        setError(err instanceof ApiError ? err.message : "Failed to enable automated trading.");
        setLoading(false);
        return;
      }
    }
    await runScannerFlow(scanAutoExec);
  }

  async function handlePauseAutomation() {
    setError(null);
    setNotice(null);
    setLoading(true);
    try {
      const updated = await api.updateBrokerConfig({ auto_trade_enabled: false });
      setConfig(updated);
      setAutoEnabled(updated.auto_trade_enabled);
      setNotice("Daily 8:40 AM automated trading paused.");
      await refreshAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to pause auto-trading.");
    } finally {
      setLoading(false);
    }
  }

  async function handleAdminScheduledScan() {
    setError(null);
    setNotice(null);
    setScanOutput(null);
    setLoading(true);
    try {
      const res = await api.runScheduledScan();
      setAdminExecutions(res);
      setNotice(`Scheduled 8:40 AM scan completed (${res.users_scanned} user(s) scanned).`);
      await refreshAll();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Scheduled scan failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="app-shell">
      <aside className={`app-sidebar ${sidebarCollapsed ? "collapsed" : ""}`}>
        <div className="app-sidebar-top">
          <div className="app-brand-row">
            <div className="app-brand-mark">
              <BrandLogoIcon size={16} />
            </div>
            <div>
              <div className="app-sidebar-brand">Trade One</div>
              <div className="app-sidebar-sub">Automate Setup</div>
            </div>
          </div>
          <button
            type="button"
            className="sidebar-toggle-btn"
            title="Collapse sidebar"
            aria-label="Collapse sidebar"
            onClick={onCollapseSidebar}
          >
            <PanelLeftCloseIcon size={16} />
          </button>
        </div>

        <button
          type="button"
          className="btn btn-full"
          style={{ marginBottom: 12 }}
          onClick={onBackToDashboard}
        >
          <ArrowLeftIcon size={15} />
          <span>Back to Dashboard</span>
        </button>

        {/* --- MY SAVED STRATEGIES --- */}
        <div className="sidebar-section">
          <h2 className="sidebar-section-header">
            <BookOpenIcon size={14} />
            <span>My Saved Strategies</span>
          </h2>
          {strategies.length === 0 ? (
            <div className="st-alert st-alert-info" style={{ fontSize: "0.8rem", marginBottom: 0 }}>
              <InfoIcon size={14} className="st-alert-icon" />
              <div className="st-alert-content">No saved strategies yet.</div>
            </div>
          ) : (
            <>
              <div className="field">
                <label htmlFor="sb-saved-strat">Select Saved Strategy</label>
                <select
                  id="sb-saved-strat"
                  value={selectedStratId}
                  onChange={(e) => void handleStrategySelectionChange(Number(e.target.value))}
                >
                  {strategies.map((s) => (
                    <option key={s.StrategyID} value={s.StrategyID}>
                      {s.StrategyName} (#{s.StrategyID})
                    </option>
                  ))}
                </select>
              </div>
              {selectedStrategy && (
                <div>
                  {selectedStrategy.BuyRule && (
                    <div className="st-caption">
                      <strong>BUY:</strong> {selectedStrategy.BuyRule}
                    </div>
                  )}
                  {selectedStrategy.SellRule && (
                    <div className="st-caption">
                      <strong>SELL:</strong> {selectedStrategy.SellRule}
                    </div>
                  )}
                  <div className="st-caption">
                    <strong>Scope:</strong> {selectedStrategy.Ticker}
                  </div>
                  <div className="field-row-2" style={{ marginTop: 8 }}>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={() => onLoadStrategy(selectedStrategy)}
                    >
                      <DownloadIcon size={13} />
                      <span>Load Rules</span>
                    </button>
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      disabled={loading}
                      onClick={handleDeleteStrategy}
                    >
                      <TrashIcon size={13} />
                      <span>Delete</span>
                    </button>
                  </div>
                </div>
              )}
            </>
          )}
        </div>

        {/* --- SCANNER --- */}
        <div className="sidebar-section">
          <h2 className="sidebar-section-header">
            <SearchIcon size={14} />
            <span>Scanner &amp; Watchlist</span>
          </h2>
          <div className="st-caption" style={{ marginBottom: 8 }}>
            Strategy: <strong>{selectedStrategy ? selectedStrategy.StrategyName : "SMA(9)"}</strong>
          </div>
          <div className="field">
            <label htmlFor="sb-scanner-market">Market</label>
            <select
              id="sb-scanner-market"
              value={scannerMarket}
              onChange={(e) => setScannerMarket(e.target.value as MarketCode)}
            >
              {MARKET_OPTIONS.map((m) => (
                <option key={m.code} value={m.code}>
                  {m.label}
                </option>
              ))}
            </select>
          </div>
          <TickerMultiSelect
            id="sb-scanner-stocks"
            label="Select Stocks"
            value={scannerStocks}
            onChange={setScannerStocks}
            placeholder={
              scannerMarket === "US"
                ? "Enter US stocks (e.g. AAPL, NVDA, MSFT)..."
                : "Search NSE stocks (e.g. TCS, RELIANCE, INFY)..."
            }
            market={scannerMarket}
            showCountCaption={true}
          />

          <button
            type="button"
            className="btn btn-full"
            style={{ marginBottom: 8 }}
            disabled={loading}
            onClick={() => void handleSaveWatchlist()}
          >
            <SaveIcon size={14} />
            <span>{loading ? "Saving..." : "Save Watchlist"}</span>
          </button>

          <button
            type="button"
            className="btn btn-full"
            style={{ marginBottom: 8 }}
            disabled={loading}
            onClick={handleRunScanner}
          >
            <SearchIcon size={14} />
            <span>{loading ? "Scanning..." : "Run Scanner"}</span>
          </button>

          <div className="field">
            <label className="st-checkbox-item">
              <input
                type="checkbox"
                checked={scanAutoExec}
                onChange={(e) => setScanAutoExec(e.target.checked)}
              />
              Auto-place Limit AMO ({autoMode} mode)
            </label>
          </div>

          <button
            type="button"
            className="btn btn-primary btn-full"
            disabled={loading}
            onClick={handleAutomateTrades}
          >
            <ZapIcon size={14} />
            <span>{loading ? "Automating..." : "Automate My Trades"}</span>
          </button>

          {currentUser.Role.toLowerCase() === "admin" && (
            <button
              type="button"
              className="btn btn-full"
              style={{ marginTop: 8 }}
              disabled={loading}
              onClick={handleAdminScheduledScan}
            >
              <ZapIcon size={14} />
              <span>Admin: Trigger Scheduled Scan</span>
            </button>
          )}
        </div>

        {/* --- BROKER INTEGRATION --- */}
        <div className="sidebar-section">
          <h2 className="sidebar-section-header">
            <PlugIcon size={14} />
            <span>Broker Integration</span>
          </h2>
          <div className="st-caption" style={{ marginBottom: 8 }}>
            Authenticate with Zerodha Kite to place orders.
          </div>

          {connected ? (
            <div className="st-alert st-alert-ok" style={{ fontSize: "0.81rem", marginBottom: 8 }}>
              <CheckCircleIcon size={15} className="st-alert-icon" />
              <div className="st-alert-content">Kite is connected and ready for trading!</div>
            </div>
          ) : (
            <>
              {loginUrl ? (
                <div style={{ marginBottom: 10 }}>
                  <a
                    href={loginUrl}
                    target="_blank"
                    rel="noreferrer"
                    className="btn btn-primary btn-full"
                    style={{ textDecoration: "none" }}
                  >
                    <span>Login to Kite</span>
                    <ExternalLinkIcon size={14} />
                  </a>
                </div>
              ) : (
                loginUrlWarn && (
                  <div className="st-alert st-alert-warn" style={{ fontSize: "0.78rem" }}>
                    <AlertTriangleIcon size={14} className="st-alert-icon" />
                    <div className="st-alert-content">{loginUrlWarn}</div>
                  </div>
                )
              )}

              <form onSubmit={handleConnectAccount} className="field">
                <label htmlFor="sb-req-token">Paste request_token</label>
                <input
                  id="sb-req-token"
                  value={requestToken}
                  onChange={(e) => setRequestToken(e.target.value)}
                  placeholder="request_token or callback URL..."
                  style={{ marginBottom: 6 }}
                />
                <button type="submit" className="btn btn-full" disabled={loading}>
                  Connect Account
                </button>
              </form>
            </>
          )}

          <div className="st-expander" style={{ marginTop: 10, marginBottom: 0 }}>
            <button
              type="button"
              className="st-expander-header"
              style={{ fontSize: "0.8rem", padding: "8px 10px" }}
              onClick={() => setCredsOpen((prev) => !prev)}
            >
              <span className="st-expander-title">
                <SettingsIcon size={14} />
                <span>8:40 AM Auto-Trade &amp; API Keys</span>
              </span>
              {credsOpen ? <ChevronDownIcon size={15} /> : <ChevronRightIcon size={15} />}
            </button>
            {credsOpen && (
              <div className="st-expander-body" style={{ padding: 10 }}>
                <form onSubmit={handleSaveConfig}>
                  <div className="field">
                    <label htmlFor="sb-kite-key">Kite API Key (write-only)</label>
                    <input
                      id="sb-kite-key"
                      type="password"
                      value={apiKeyInput}
                      onChange={(e) => setApiKeyInput(e.target.value)}
                      placeholder={
                        config?.key_configured ? "Configured (leave blank to keep)" : "API Key"
                      }
                      autoComplete="off"
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="sb-kite-secret">Kite API Secret (write-only)</label>
                    <input
                      id="sb-kite-secret"
                      type="password"
                      value={apiSecretInput}
                      onChange={(e) => setApiSecretInput(e.target.value)}
                      placeholder={
                        config?.secret_configured
                          ? "Configured (leave blank to keep)"
                          : "API Secret"
                      }
                      autoComplete="off"
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="sb-auto-enabled">Scheduled 8:40 AM IST Scan</label>
                    <select
                      id="sb-auto-enabled"
                      value={autoEnabled ? "true" : "false"}
                      onChange={(e) => setAutoEnabled(e.target.value === "true")}
                    >
                      <option value="false">Disabled</option>
                      <option value="true">Enabled (Mon–Fri 08:40 IST)</option>
                    </select>
                  </div>
                  <div className="field">
                    <label htmlFor="sb-auto-mode">Execution Mode</label>
                    <select
                      id="sb-auto-mode"
                      value={autoMode}
                      onChange={(e) => setAutoMode(e.target.value as "PAPER" | "LIVE")}
                    >
                      <option value="PAPER">PAPER (Simulated, Zero Real Orders)</option>
                      <option value="LIVE">LIVE (Real Zerodha Limit AMO)</option>
                    </select>
                  </div>
                  <div className="field-row-2">
                    <button type="submit" className="btn btn-primary btn-sm" disabled={loading}>
                      Save Config
                    </button>
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      disabled={loading}
                      onClick={handleClearCredentials}
                    >
                      Clear Keys
                    </button>
                  </div>
                </form>
              </div>
            )}
          </div>
        </div>
      </aside>

      <main className="app-main">
        {topHeader}

        <div className="page-header-row">
          <div>
            <h2 className="page-title">
              <SettingsIcon size={20} />
              <span>Automate Trade Setup</span>
            </h2>
            <p className="page-subtitle">
              Save your personal watchlist, inspect daily pre-market entry/exit triggers, and automate {autoMode} AMO orders.
            </p>
          </div>
          <div className="row">
            <span className={`badge ${connected ? "badge-ok" : "badge-warn"}`}>
              Kite Session: {connected ? "Connected" : "Not Connected"}
            </span>
            <span className={`badge ${autoEnabled ? "badge-ok" : "badge-warn"}`}>
              8:40 AM Auto-Trade: {autoEnabled ? `ON (${autoMode})` : "OFF"}
            </span>
            <span className="badge">
              Saved Watchlist: {savedWatchlist.length} stock(s)
            </span>
            {config && (
              <span className="badge">
                Keys: {config.key_configured ? "Personal" : config.using_global_fallback ? "Server" : "Unset"}
              </span>
            )}
            <button
              type="button"
              className="btn btn-primary btn-sm"
              disabled={loading}
              onClick={handleAutomateTrades}
            >
              <ZapIcon size={13} />
              <span>{autoEnabled ? "Automate My Trades (Run Now)" : "Automate My Trades"}</span>
            </button>
            {autoEnabled && (
              <button
                type="button"
                className="btn btn-sm"
                disabled={loading}
                onClick={handlePauseAutomation}
              >
                Pause Auto-Trade
              </button>
            )}
          </div>
        </div>

        <div className="st-alert st-alert-warn">
          <AlertTriangleIcon className="st-alert-icon" />
          <div className="st-alert-content">
            <strong>Pre-Market Schedule &amp; Mode:</strong> Watchlists are scanned daily (18:30 &amp; 08:15 IST) and Limit AMO orders run at <strong>08:40 AM IST</strong> in <strong>{autoMode}</strong> mode.{" "}
            {selectedStrategy
              ? `Active strategy: "${selectedStrategy.StrategyName}".`
              : "No saved strategy found — falls back to SMA(9)."}
          </div>
        </div>

        {externalError && (
          <div className="st-alert st-alert-err">
            <AlertCircleIcon className="st-alert-icon" />
            <div className="st-alert-content">{externalError}</div>
          </div>
        )}
        {externalNotice && (
          <div className="st-alert st-alert-ok">
            <CheckCircleIcon className="st-alert-icon" />
            <div className="st-alert-content">{externalNotice}</div>
          </div>
        )}
        {warning && (
          <div className="st-alert st-alert-warn">
            <AlertTriangleIcon className="st-alert-icon" />
            <div className="st-alert-content">{warning}</div>
          </div>
        )}
        {error && (
          <div className="st-alert st-alert-err">
            <AlertCircleIcon className="st-alert-icon" />
            <div className="st-alert-content">{error}</div>
          </div>
        )}
        {notice && (
          <div className="st-alert st-alert-ok">
            <CheckCircleIcon className="st-alert-icon" />
            <div className="st-alert-content">{notice}</div>
          </div>
        )}

        {/* --- 1. Unified Saved Watchlist Table (Always Visible) --- */}
        <section className="st-section">
          <div className="st-panel">
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
              <div>
                <h3 className="page-title" style={{ margin: 0, fontSize: "1.05rem" }}>
                  <ActivityIcon size={17} />
                  <span>My Saved Watchlist</span>
                  <span className="badge">{savedWatchlist.length} Stocks</span>
                </h3>
                <div className="st-caption" style={{ marginTop: 2 }}>
                  {scanOutput?.ran_at
                    ? `Last scanned: ${new Date(scanOutput.ran_at).toLocaleString()} · Strategy: ${
                        selectedStrategy ? selectedStrategy.StrategyName : "SMA(9)"
                      } · Market: ${scanOutput.market || scannerMarket}`
                    : config?.last_watchlist_scan_at
                    ? `Last daily scan: ${new Date(config.last_watchlist_scan_at).toLocaleString()}`
                    : "Your saved watchlist is monitored daily for pre-market AMO entry & exit triggers."}
                </div>
              </div>
              <div className="row">
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={loading || savedWatchlist.length === 0}
                  onClick={() =>
                    void runScannerFlow(false)
                  }
                >
                  <RefreshIcon size={13} />
                  <span>Scan Watchlist Now</span>
                </button>
              </div>
            </div>

            {savedWatchlist.length === 0 && (!scanOutput || scanOutput.evaluated.length === 0) ? (
              <div className="st-alert st-alert-info" style={{ marginBottom: 0 }}>
                <InfoIcon className="st-alert-icon" />
                <div className="st-alert-content">
                  Your watchlist is empty. Select stocks in the <strong>Scanner &amp; Watchlist</strong>{" "}
                  sidebar and click <strong>Save Watchlist</strong> or <strong>Run Scanner</strong>.
                </div>
              </div>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>Ticker</th>
                      <th>Signal Date</th>
                      <th>Close</th>
                      <th>Entry</th>
                      <th>Exit</th>
                      <th>Pre-Market AMO Preview</th>
                      <th>Remove</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(savedWatchlist.length > 0
                      ? savedWatchlist
                      : (scanOutput?.evaluated || []).map((e) => e.ticker)
                    ).map((sym) => {
                      const item = scanOutput?.evaluated.find((e) => e.ticker === sym) || null;
                      const isBuy = Boolean(item?.buy_signal);
                      const isSell = Boolean(item?.sell_signal);
                      const isHeld = Boolean(item?.has_open_position);
                      let amoBadgeClass = "";
                      let amoLabel = "Watching";
                      if (item && !item.data_found) {
                        amoBadgeClass = "badge-warn";
                        amoLabel = "No Market Data";
                      } else if (isBuy && !isHeld) {
                        amoBadgeClass = "badge-ok";
                        amoLabel = `BUY AMO @ ${item?.limit_price?.toFixed(2) ?? "-"}`;
                      } else if (isSell && isHeld) {
                        amoBadgeClass = "badge-err";
                        amoLabel = `SELL AMO @ ${item?.close?.toFixed(2) ?? "-"}`;
                      } else if (isBuy && isHeld) {
                        amoBadgeClass = "badge-info";
                        amoLabel = "Already Holding";
                      } else if (isSell && !isHeld) {
                        amoBadgeClass = "badge-warn";
                        amoLabel = "Exit Met (Not Holding)";
                      } else if (isHeld) {
                        amoBadgeClass = "badge-info";
                        amoLabel = "Holding";
                      }

                      return (
                        <tr key={`wl-${sym}`}>
                          <td>
                            <strong className="mono">{sym}</strong>
                          </td>
                          <td>{item?.signal_date || "-"}</td>
                          <td>{item?.close !== null && item?.close !== undefined ? item.close.toFixed(2) : "-"}</td>
                          <td>
                            <span className={`badge ${isBuy ? "badge-ok" : ""}`}>
                              {isBuy ? "Met" : item ? "No" : "Pending"}
                            </span>
                          </td>
                          <td>
                            <span className={`badge ${isSell ? "badge-warn" : ""}`}>
                              {isSell ? "Met" : item ? "No" : "Pending"}
                            </span>
                          </td>
                          <td>
                            <span className={`badge ${amoBadgeClass}`}>{amoLabel}</span>
                          </td>
                          <td>
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm"
                              title={`Remove ${sym} from watchlist`}
                              aria-label={`Remove ${sym} from watchlist`}
                              disabled={loading}
                              onClick={() =>
                                void handleSaveWatchlist(
                                  savedWatchlist.filter((t) => t !== sym)
                                )
                              }
                            >
                              <XIcon size={13} />
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </section>

        {/* --- 2. Triggered Conditions: Met Entry & Met Exit Tables --- */}
        <section className="st-section">
          <div style={{ display: "grid", gap: "1rem" }}>
            {/* Met Entry Conditions Table */}
            <div className="st-panel" style={{ marginBottom: 0 }}>
              <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
                <div className="row" style={{ gap: 7 }}>
                  <span className="rule-dot rule-dot--buy" />
                  <strong style={{ fontSize: "0.95rem" }}>Met Entry Conditions (Pre-Market BUY AMO)</strong>
                </div>
                <span className={`badge ${scanOutput && scanOutput.buy_candidates.length > 0 ? "badge-ok" : ""}`}>
                  {scanOutput ? scanOutput.buy_candidates.length : 0} Ready
                </span>
              </div>

              {!scanOutput ? (
                <div className="st-alert st-alert-info" style={{ marginBottom: 0 }}>
                  <InfoIcon className="st-alert-icon" />
                  <div className="st-alert-content">
                    Save your watchlist or click <strong>Run Scanner</strong> to see stocks ready for pre-market BUY AMO orders.
                  </div>
                </div>
              ) : scanOutput.buy_candidates.length === 0 ? (
                <div className="st-alert st-alert-info" style={{ marginBottom: 0 }}>
                  <InfoIcon className="st-alert-icon" />
                  <div className="st-alert-content">
                    No watched stocks currently meet BUY entry conditions.
                  </div>
                </div>
              ) : (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Ticker</th>
                        <th>Signal Date</th>
                        <th>Close</th>
                        <th>AMO Limit Price</th>
                        <th>Matched Entry Rule</th>
                        <th>Pre-Market Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {scanOutput.buy_candidates.map((cand) => {
                        const alreadyHolding = Boolean(cand.has_open_position);
                        return (
                          <tr key={`entry-${cand.ticker}-${cand.strategy}`}>
                            <td>
                              <strong className="mono">{cand.ticker}</strong>
                            </td>
                            <td>{cand.signal_date || "-"}</td>
                            <td>{cand.close !== null ? cand.close.toFixed(2) : "-"}</td>
                            <td>
                              <strong>
                                {cand.limit_price !== null ? cand.limit_price.toFixed(2) : "-"}
                              </strong>
                            </td>
                            <td className="muted" style={{ whiteSpace: "normal", minWidth: 160 }}>
                              {cand.buy_reason || cand.reason || cand.strategy}
                            </td>
                            <td>
                              <span className={`badge ${alreadyHolding ? "badge-info" : "badge-ok"}`}>
                                {alreadyHolding ? "Already Holding" : "Ready for BUY AMO"}
                              </span>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>

            {/* Met Exit Conditions Table */}
            <div className="st-panel" style={{ marginBottom: 0 }}>
              <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
                <div className="row" style={{ gap: 7 }}>
                  <span className="rule-dot rule-dot--sell" />
                  <strong style={{ fontSize: "0.95rem" }}>Met Exit Conditions (Pre-Market SELL AMO)</strong>
                </div>
                <span className={`badge ${scanOutput && scanOutput.sell_candidates.length > 0 ? "badge-warn" : ""}`}>
                  {scanOutput ? scanOutput.sell_candidates.length : 0} Triggered
                </span>
              </div>

              {!scanOutput ? (
                <div className="st-alert st-alert-info" style={{ marginBottom: 0 }}>
                  <InfoIcon className="st-alert-icon" />
                  <div className="st-alert-content">
                    Save your watchlist or click <strong>Run Scanner</strong> to see stocks ready for pre-market SELL AMO orders.
                  </div>
                </div>
              ) : scanOutput.sell_candidates.length === 0 ? (
                <div className="st-alert st-alert-info" style={{ marginBottom: 0 }}>
                  <InfoIcon className="st-alert-icon" />
                  <div className="st-alert-content">
                    No watched stocks currently meet SELL exit conditions.
                  </div>
                </div>
              ) : (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Ticker</th>
                        <th>Signal Date</th>
                        <th>Close</th>
                        <th>Entry Price</th>
                        <th>Matched Exit Rule</th>
                        <th>Pre-Market Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {scanOutput.sell_candidates.map((cand) => {
                        const isHeld = Boolean(cand.has_open_position);
                        return (
                          <tr key={`exit-${cand.ticker}-${cand.strategy}`}>
                            <td>
                              <strong className="mono">{cand.ticker}</strong>
                            </td>
                            <td>{cand.signal_date || "-"}</td>
                            <td>{cand.close !== null ? cand.close.toFixed(2) : "-"}</td>
                            <td>
                              {cand.entry_price !== null && cand.entry_price !== undefined
                                ? cand.entry_price.toFixed(2)
                                : "-"}
                            </td>
                            <td className="muted" style={{ whiteSpace: "normal", minWidth: 160 }}>
                              {cand.sell_reason || cand.reason || cand.strategy}
                            </td>
                            <td>
                              <span className={`badge ${isHeld ? "badge-err" : ""}`}>
                                {isHeld ? "Ready for SELL AMO" : "Not Holding"}
                              </span>
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          </div>

          {/* Execution Receipts (when Automate My Trades placed/attempted orders) */}
          {scanOutput &&
            scanOutput.executions.some(
              (ex) => ex.executed || (ex.reason && ex.reason !== "Dry-run scan only")
            ) && (
              <div style={{ marginTop: 12 }}>
                <h4 style={{ margin: "0 0 8px", fontSize: "0.95rem" }}>
                  Automated Order Executions ({scanOutput.mode} Mode)
                </h4>
                {scanOutput.executions
                  .filter((ex) => ex.executed || (ex.reason && ex.reason !== "Dry-run scan only"))
                  .map((exec, idx) => (
                    <div
                      key={`exec-${exec.ticker}-${exec.side}-${idx}`}
                      className={`st-alert ${exec.executed ? "st-alert-ok" : "st-alert-warn"}`}
                      style={{ marginBottom: 6 }}
                    >
                      <ZapIcon className="st-alert-icon" />
                      <div className="st-alert-content">
                        <strong className="mono">{exec.ticker}</strong> ({exec.side}):{" "}
                        {exec.executed
                          ? `Order placed (${exec.mode})! Order ID: ${exec.order_id}`
                          : `Skipped: ${exec.reason || "Not eligible"}`}
                      </div>
                    </div>
                  ))}
              </div>
            )}
        </section>

        {adminExecutions && (
          <section className="st-section">
            <h3 style={{ margin: "0 0 8px", fontSize: "1.02rem" }}>
              Scheduled Scan Executions ({adminExecutions.users_scanned} user(s))
            </h3>
            {adminExecutions.executions.length === 0 ? (
              <div className="st-alert st-alert-info">
                <InfoIcon className="st-alert-icon" />
                <div className="st-alert-content">
                  No signals triggered across enabled auto-trade users.
                </div>
              </div>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>User ID</th>
                      <th>Strategy</th>
                      <th>Ticker</th>
                      <th>Side</th>
                      <th>Mode</th>
                      <th>Price</th>
                      <th>Executed</th>
                      <th>Order ID</th>
                      <th>Reason</th>
                    </tr>
                  </thead>
                  <tbody>
                    {adminExecutions.executions.map((ex, i) => (
                      <tr key={i}>
                        <td>{ex.user_id ?? "-"}</td>
                        <td>{ex.strategy ?? "-"}</td>
                        <td>
                          <strong className="mono">{ex.ticker ?? "-"}</strong>
                        </td>
                        <td>{ex.side ?? "-"}</td>
                        <td>{ex.mode ?? "-"}</td>
                        <td>{ex.price ?? "-"}</td>
                        <td>
                          <span className={`badge ${ex.executed ? "badge-ok" : "badge-warn"}`}>
                            {ex.executed ? "Yes" : "No"}
                          </span>
                        </td>
                        <td className="mono">{ex.order_id ?? "-"}</td>
                        <td>{ex.reason ?? "-"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}

        {/* --- Strategy Trigger Ledger --- */}
        <section className="st-section">
          <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
            <h3 className="page-title" style={{ margin: 0, fontSize: "1.05rem" }}>
              <CheckCircleIcon size={17} />
              <span>Strategy Trigger Ledger (Confirmed Orders)</span>
            </h3>
            <button
              type="button"
              className="btn btn-sm"
              disabled={loading}
              onClick={() => void refreshAll()}
            >
              <RefreshIcon size={13} />
              <span>Refresh</span>
            </button>
          </div>

          {trades.length === 0 ? (
            <div className="st-alert st-alert-info">
              <InfoIcon className="st-alert-icon" />
              <div className="st-alert-content">No confirmed strategy trades logged yet.</div>
            </div>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>TradeID</th>
                    <th>Broker Order ID</th>
                    <th>Ticker</th>
                    <th>Entry Date</th>
                    <th>Entry Price</th>
                    <th>Exit Date</th>
                    <th>Exit Price</th>
                    <th>P&amp;L (%)</th>
                    <th>Order Status</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {trades.map((tr) => (
                    <tr key={tr.TradeID}>
                      <td className="mono">#{tr.TradeID}</td>
                      <td className="mono">{tr["Broker Order ID"] || "-"}</td>
                      <td>
                        <strong className="mono">{tr.Ticker}</strong>
                      </td>
                      <td>{tr["Entry Date"] || "-"}</td>
                      <td>{tr["Entry Price"] !== null ? tr["Entry Price"].toFixed(2) : "-"}</td>
                      <td>{tr["Exit Date"] || "-"}</td>
                      <td>{tr["Exit Price"] !== null ? tr["Exit Price"].toFixed(2) : "-"}</td>
                      <td
                        style={{
                          color:
                            tr["P&L (%)"] === null
                              ? "inherit"
                              : tr["P&L (%)"] >= 0
                              ? "var(--positive)"
                              : "var(--negative)",
                          fontWeight: 600,
                        }}
                      >
                        {tr["P&L (%)"] !== null ? `${tr["P&L (%)"].toFixed(2)}%` : "-"}
                      </td>
                      <td>{tr["Order Status"] || "-"}</td>
                      <td>
                        <span className="badge">{tr.Status || "-"}</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>

        {/* --- Live Broker Orders (Today) --- */}
        {connected && (
          <section className="st-section">
            <h3 className="page-title" style={{ margin: "0 0 10px", fontSize: "1.05rem" }}>
              <BookOpenIcon size={17} />
              <span>Live Broker Orders (Today)</span>
            </h3>
            {orders.length === 0 ? (
              <div className="st-alert st-alert-info">
                <InfoIcon className="st-alert-icon" />
                <div className="st-alert-content">No orders placed today.</div>
              </div>
            ) : (
              <div className="table-wrap">
                <table>
                  <thead>
                    <tr>
                      <th>order_id</th>
                      <th>tradingsymbol</th>
                      <th>transaction_type</th>
                      <th>quantity</th>
                      <th>price</th>
                      <th>status</th>
                      <th>order_type</th>
                      <th>variety</th>
                      <th>order_timestamp</th>
                    </tr>
                  </thead>
                  <tbody>
                    {orders.map((ord, idx) => (
                      <tr key={String(ord.order_id || idx)}>
                        <td className="mono">{ord.order_id ?? "-"}</td>
                        <td>
                          <strong className="mono">{ord.tradingsymbol ?? "-"}</strong>
                        </td>
                        <td>{ord.transaction_type ?? "-"}</td>
                        <td>{ord.quantity ?? "-"}</td>
                        <td>{ord.price ?? "-"}</td>
                        <td>
                          <span className="badge">{ord.status ?? "-"}</span>
                        </td>
                        <td>{ord.order_type ?? "-"}</td>
                        <td>{ord.variety ?? "-"}</td>
                        <td>{ord.order_timestamp ?? "-"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        )}
      </main>
    </div>
  );
};
