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
  LockIcon,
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

type ScheduleTier = "OFF" | "PAPER" | "LIVE";

function normalizeDisplayTicker(ticker: string, market?: string): string {
  const clean = ticker.trim().toUpperCase();
  const mkt = (market || "NSE").trim().toUpperCase();
  if (mkt === "NSE" && clean.endsWith(".NS")) return clean.slice(0, -3);
  if (mkt === "BSE" && clean.endsWith(".BO")) return clean.slice(0, -3);
  return clean;
}

function formatMarketPrice(price: number | null | undefined, market?: string): string {
  if (price === null || price === undefined || Number.isNaN(price)) return "-";
  const mkt = (market || "NSE").trim().toUpperCase();
  const isUs = mkt === "US";
  const prefix = isUs ? "$" : "₹";
  const formatted = price.toLocaleString(isUs ? "en-US" : "en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  return `${prefix}${formatted}`;
}

function summarizeScanOutcome(
  res: UserScanResponse,
  expectedTickers: string[],
  contextLabel: string
): { errorMsg: string | null; warningMsg: string | null; noticeMsg: string | null } {
  const activeMarket = res.market || "NSE";
  const evaluated = res.evaluated || [];
  const failedItems = evaluated.filter((it) => !it.data_found || Boolean(it.error));
  const missingTickers = expectedTickers.filter(
    (sym) =>
      !evaluated.some(
        (it) => normalizeDisplayTicker(it.ticker, activeMarket) === normalizeDisplayTicker(sym, activeMarket)
      )
  );

  const issues: string[] = [];
  for (const item of failedItems) {
    const cleanSym = normalizeDisplayTicker(item.ticker, activeMarket);
    issues.push(`${cleanSym}: ${item.error || item.reason || "No market data found"}`);
  }
  for (const sym of missingTickers) {
    issues.push(`${normalizeDisplayTicker(sym, activeMarket)}: No scan result returned`);
  }
  for (const err of res.errors || []) {
    if (!issues.includes(err)) {
      issues.push(err);
    }
  }

  const buyCount = res.buy_candidates.length;
  const sellCount = res.sell_candidates.length;

  if (issues.length > 0) {
    const summaryText = issues.slice(0, 3).join(" | ");
    if (failedItems.length + missingTickers.length >= Math.max(expectedTickers.length, evaluated.length, 1)) {
      return {
        errorMsg: `${contextLabel} failed: ${summaryText}`,
        warningMsg: null,
        noticeMsg: null,
      };
    }
    return {
      errorMsg: null,
      warningMsg: `${contextLabel} completed with lookup issue(s): ${summaryText}`,
      noticeMsg: `${contextLabel}: ${buyCount} met entry, ${sellCount} met exit.`,
    };
  }

  return {
    errorMsg: null,
    warningMsg: null,
    noticeMsg: `${contextLabel}: ${buyCount} met entry, ${sellCount} met exit across ${evaluated.length} stock(s).`,
  };
}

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
  const [scanning, setScanning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);

  const refreshAll = useCallback(async (skipSignals = false, preserveMessages = false) => {
    if (!preserveMessages) {
      setError(null);
      setWarning(null);
    }

    const [cfgRes, statusRes, stratRes, tradeRes] = await Promise.allSettled([
      api.getBrokerConfig(),
      api.getBrokerStatus(),
      api.getStrategies(),
      api.getTrades(),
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

    let loadedWatchlist: string[] = [];
    let loadedMarket: MarketCode = "NSE";

    if (cfgRes.status === "fulfilled") {
      const cfg = cfgRes.value;
      loadedMarket = cfg.auto_trade_market || "NSE";
      loadedWatchlist = (cfg.watchlist || []).map((t) => normalizeDisplayTicker(t, loadedMarket));
      setConfig(cfg);
      setAutoEnabled(Boolean(cfg.auto_trade_enabled));
      setAutoMode(cfg.auto_trade_mode || "PAPER");
      setSavedWatchlist(loadedWatchlist);
      if (!watchlistHydratedRef.current) {
        setScannerStocks(loadedWatchlist);
        setScannerMarket(loadedMarket);
        if (
          cfg.auto_trade_strategy_id &&
          loadedStrategies.some((s) => s.StrategyID === cfg.auto_trade_strategy_id)
        ) {
          setSelectedStratId(cfg.auto_trade_strategy_id);
        }
        watchlistHydratedRef.current = true;
      }
      if (!skipSignals && cfg.last_watchlist_scan && (cfg.last_watchlist_scan.evaluated?.length || 0) > 0) {
        setScanOutput(cfg.last_watchlist_scan);
      }
    } else {
      setConfig(null);
      const reason = cfgRes.reason;
      if (reason instanceof ApiError && reason.status === 404) {
        setWarning(
          "Broker auto-trade config (/api/broker/config) is unavailable on the running backend container; rebuild backend services to enable configuration."
        );
      } else {
        errors.push(reason instanceof ApiError ? reason.message : "Failed to load broker config.");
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

    if (!skipSignals && loadedWatchlist.length > 0) {
      try {
        const sig = await api.getWatchlistSignals();
        if (sig.watchlist) {
          setSavedWatchlist(sig.watchlist.map((t) => normalizeDisplayTicker(t, sig.market || loadedMarket)));
        }
        if (sig.evaluated && sig.evaluated.length > 0) {
          setScanOutput(sig);
          const outcome = summarizeScanOutcome(sig, loadedWatchlist, "Watchlist refresh");
          if (outcome.errorMsg) {
            setError((prev) => prev || outcome.errorMsg);
          } else if (outcome.warningMsg) {
            setWarning((prev) => prev || outcome.warningMsg);
          }
        }
      } catch (sigErr) {
        const msg = sigErr instanceof ApiError ? sigErr.message : "Failed to refresh watchlist signals.";
        setWarning((prev) => prev || msg);
      }
    }
  }, []);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  const selectedStrategy =
    strategies.find((s) => s.StrategyID === selectedStratId) || null;

  const hasPersonalCredentials = Boolean(config?.key_configured && config?.secret_configured);
  const hasActiveSession = Boolean(config?.token_configured && connected);
  const liveEligible = Boolean(
    (config?.live_eligible ?? (hasPersonalCredentials && config?.token_configured)) && connected
  );
  const scheduleTier: ScheduleTier = !autoEnabled
    ? "OFF"
    : autoMode === "LIVE"
    ? "LIVE"
    : "PAPER";

  async function handleConnectAccount(e: React.FormEvent) {
    e.preventDefault();
    if (!requestToken.trim()) return;
    setError(null);
    setNotice(null);
    setLoading(true);
    try {
      await api.setBrokerToken(requestToken.trim());
      setRequestToken("");
      setNotice("Connected to Kite! Daily session is active.");
      await refreshAll(true, true);
      onBrokerBannerSync();
    } catch (err) {
      setError(
        `Failed to connect: ${err instanceof ApiError ? err.message : "Unknown error"}`
      );
    } finally {
      setLoading(false);
    }
  }

  async function handleSaveCredentials(e: React.FormEvent) {
    e.preventDefault();
    if (!apiKeyInput.trim() && !apiSecretInput.trim()) {
      setWarning("Enter a Kite API Key and/or API Secret before saving.");
      return;
    }
    setError(null);
    setWarning(null);
    setNotice(null);
    setLoading(true);
    try {
      const updated = await api.updateBrokerConfig({
        kite_api_key: apiKeyInput.trim() || undefined,
        kite_api_secret: apiSecretInput.trim() || undefined,
      });
      setConfig(updated);
      setApiKeyInput("");
      setApiSecretInput("");
      setNotice("Personal Kite API credentials saved securely.");
      await refreshAll(true, true);
      onBrokerBannerSync();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save Kite credentials.");
    } finally {
      setLoading(false);
    }
  }

  async function handleClearCredentials() {
    setError(null);
    setWarning(null);
    setNotice(null);
    setLoading(true);
    try {
      const updated = await api.updateBrokerConfig({ clear_credentials: true });
      setConfig(updated);
      setAutoEnabled(updated.auto_trade_enabled);
      setAutoMode(updated.auto_trade_mode);
      setNotice("Saved Kite credentials cleared and Auto-Trade Schedule reset to OFF.");
      await refreshAll(true, true);
      onBrokerBannerSync();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to clear credentials.");
    } finally {
      setLoading(false);
    }
  }

  async function handleScheduleChange(nextTier: ScheduleTier) {
    if (nextTier === scheduleTier) return;
    if (nextTier === "LIVE" && !liveEligible) {
      setError(
        "LIVE auto-trading is locked until you save personal Kite API credentials and connect an active daily Kite session."
      );
      return;
    }
    setError(null);
    setWarning(null);
    setNotice(null);
    setLoading(true);
    try {
      const updated = await api.updateBrokerConfig({
        auto_trade_enabled: nextTier !== "OFF",
        auto_trade_mode: nextTier === "LIVE" ? "LIVE" : "PAPER",
      });
      setConfig(updated);
      setAutoEnabled(updated.auto_trade_enabled);
      setAutoMode(updated.auto_trade_mode);
      if (!updated.auto_trade_enabled) {
        setNotice("Scheduled Auto-Trade turned OFF.");
      } else if (updated.auto_trade_mode === "LIVE") {
        setNotice("Scheduled Auto-Trade set to ON (LIVE) — real Limit AMO orders at 08:40 AM IST.");
      } else {
        setNotice("Scheduled Auto-Trade set to ON (PAPER) — simulated 08:40 AM IST Limit AMO + Ledger.");
      }
      onBrokerBannerSync();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update Auto-Trade Schedule.");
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
      await refreshAll(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete strategy.");
    } finally {
      setLoading(false);
    }
  }

  async function handleRunManualScan() {
    const rawList = scannerStocks.length > 0 ? scannerStocks : savedWatchlist;
    const targetStocks = rawList.map((t) => normalizeDisplayTicker(t, scannerMarket)).filter(Boolean);
    if (targetStocks.length === 0) {
      setWarning("Select at least one stock in Scanner & Watchlist before running a manual scan.");
      return;
    }

    setError(null);
    setWarning(null);
    setNotice(null);
    setAdminExecutions(null);
    setScanning(true);
    try {
      const res = await api.runUserScan({
        tickers: targetStocks,
        strategy_id: selectedStrategy ? selectedStrategy.StrategyID : null,
        auto_execute: false,
        quantity: 1,
        variety: "AMO",
        market: scannerMarket,
        save_watchlist: scannerStocks.length > 0,
      });
      setScanOutput(res);
      if (res.watchlist && res.watchlist.length > 0) {
        const cleanWl = res.watchlist.map((t) => normalizeDisplayTicker(t, res.market || scannerMarket));
        setSavedWatchlist(cleanWl);
        setScannerStocks(cleanWl);
      } else if (scannerStocks.length > 0) {
        setSavedWatchlist(targetStocks);
      }
      const outcome = summarizeScanOutcome(res, targetStocks, "Manual scan (read-only preview)");
      await refreshAll(true, true);
      if (outcome.errorMsg) setError(outcome.errorMsg);
      if (outcome.warningMsg) setWarning(outcome.warningMsg);
      if (outcome.noticeMsg) setNotice(outcome.noticeMsg);
    } catch (err) {
      setError(`Manual scan failed: ${err instanceof ApiError ? err.message : "Unknown error"}`);
    } finally {
      setScanning(false);
    }
  }

  async function handleSaveWatchlist(overrideList?: string[]) {
    const rawList = overrideList ?? scannerStocks;
    const cleanList = rawList.map((t) => normalizeDisplayTicker(t, scannerMarket)).filter(Boolean);
    setError(null);
    setWarning(null);
    setNotice(null);
    setScanning(true);
    try {
      const updated = await api.updateBrokerConfig({
        watchlist: cleanList,
        auto_trade_strategy_id: selectedStrategy ? selectedStrategy.StrategyID : null,
        auto_trade_market: scannerMarket,
      });
      setConfig(updated);
      const saved = (updated.watchlist || cleanList).map((t) =>
        normalizeDisplayTicker(t, updated.auto_trade_market || scannerMarket)
      );
      setSavedWatchlist(saved);
      setScannerStocks(saved);
      if (saved.length === 0) {
        setScanOutput(null);
        setNotice("Watchlist cleared.");
      } else {
        const sig = await api.runUserScan({
          tickers: saved,
          strategy_id: selectedStrategy ? selectedStrategy.StrategyID : null,
          auto_execute: false,
          quantity: 1,
          variety: "AMO",
          market: scannerMarket,
          save_watchlist: false,
        });
        setScanOutput(sig);
        const outcome = summarizeScanOutcome(sig, saved, `Saved watchlist (${saved.length} stock(s)) & scanned`);
        if (outcome.errorMsg) setError(outcome.errorMsg);
        if (outcome.warningMsg) setWarning(outcome.warningMsg);
        if (outcome.noticeMsg) setNotice(outcome.noticeMsg);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save watchlist.");
    } finally {
      setScanning(false);
    }
  }

  async function handleStrategySelectionChange(nextId: number) {
    setSelectedStratId(nextId);
    if (savedWatchlist.length === 0) return;
    setError(null);
    setWarning(null);
    try {
      await api.updateBrokerConfig({ auto_trade_strategy_id: nextId });
      const sig = await api.getWatchlistSignals(nextId);
      setScanOutput(sig);
      const outcome = summarizeScanOutcome(sig, savedWatchlist, "Strategy preview refreshed");
      if (outcome.errorMsg) setError(outcome.errorMsg);
      if (outcome.warningMsg) setWarning(outcome.warningMsg);
    } catch (err) {
      setWarning(err instanceof ApiError ? err.message : "Failed to refresh preview for selected strategy.");
    }
  }

  async function handleAdminScheduledScan() {
    setError(null);
    setWarning(null);
    setNotice(null);
    setLoading(true);
    try {
      const res = await api.runScheduledScan();
      setAdminExecutions(res);
      setNotice(`Scheduled 8:40 AM scan completed (${res.users_scanned} user(s) scanned).`);
      await refreshAll(true);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Scheduled scan failed.");
    } finally {
      setLoading(false);
    }
  }

  const busy = loading || scanning;
  const activeMarket = scanOutput?.market || scannerMarket;
  const displayTickers =
    savedWatchlist.length > 0
      ? savedWatchlist
      : Array.from(
          new Set((scanOutput?.evaluated || []).map((e) => normalizeDisplayTicker(e.ticker, activeMarket)))
        );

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
                      disabled={busy}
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

        {/* --- SCANNER & WATCHLIST --- */}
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
                : "Search NSE stocks (e.g. TCS, RELIANCE, DMART)..."
            }
            market={scannerMarket}
            showCountCaption={true}
          />

          <button
            type="button"
            className="btn btn-full"
            style={{ marginBottom: 8 }}
            disabled={busy}
            onClick={() => void handleSaveWatchlist()}
          >
            <SaveIcon size={14} />
            <span>{scanning ? "Saving..." : "Save Watchlist"}</span>
          </button>

          <button
            type="button"
            className="btn btn-primary btn-full"
            disabled={busy}
            onClick={() => void handleRunManualScan()}
          >
            <SearchIcon size={14} />
            <span>{scanning ? "Scanning..." : "Run Manual Scan"}</span>
          </button>
          <div className="st-caption" style={{ marginTop: 6, marginBottom: 0 }}>
            Read-only rule preview available 24/7 — never places orders.
          </div>

          {currentUser.Role.toLowerCase() === "admin" && (
            <button
              type="button"
              className="btn btn-full"
              style={{ marginTop: 10 }}
              disabled={busy}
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
            Optional: Connect Zerodha Kite to unlock LIVE 08:40 AM auto-trading.
          </div>

          {connected ? (
            <div className="st-alert st-alert-ok" style={{ fontSize: "0.81rem", marginBottom: 8 }}>
              <CheckCircleIcon size={15} className="st-alert-icon" />
              <div className="st-alert-content">Kite daily session is connected.</div>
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
                  <div className="st-alert" style={{ fontSize: "0.78rem" }}>
                    <InfoIcon size={14} className="st-alert-icon" />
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
                <button type="submit" className="btn btn-full" disabled={busy}>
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
                <span>Kite API Credentials</span>
              </span>
              {credsOpen ? <ChevronDownIcon size={15} /> : <ChevronRightIcon size={15} />}
            </button>
            {credsOpen && (
              <div className="st-expander-body" style={{ padding: 10 }}>
                <form onSubmit={handleSaveCredentials}>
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
                  <div className="field-row-2">
                    <button type="submit" className="btn btn-primary btn-sm" disabled={busy}>
                      Save Keys
                    </button>
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      disabled={busy}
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
              <span>Broker &amp; Auto-Trade</span>
            </h2>
            <p className="page-subtitle">
              Run read-only manual scans anytime, preview entry/exit triggers, and configure optional scheduled PAPER or LIVE Limit AMO execution.
            </p>
          </div>
          <div className="row">
            <span className={`badge ${connected ? "badge-ok" : ""}`}>
              Kite Session: {connected ? "Connected" : "Not Connected"}
            </span>
            <span
              className={`badge ${
                scheduleTier === "LIVE"
                  ? "badge-ok"
                  : scheduleTier === "PAPER"
                  ? "badge-info"
                  : ""
              }`}
            >
              Scheduled Auto-Trade: {autoEnabled ? `ON (${autoMode})` : "OFF"}
            </span>
            <span className="badge">
              Saved Watchlist: {savedWatchlist.length} stock(s)
            </span>
            {config && (
              <span className="badge">
                Keys: {config.key_configured ? "Personal" : config.using_global_fallback ? "Server" : "Unset"}
              </span>
            )}
          </div>
        </div>

        {/* Calm, Neutral Status Bar */}
        <div className="st-alert">
          <InfoIcon className="st-alert-icon" />
          <div className="st-alert-content">
            <strong>Manual Scan:</strong> Available anytime (read-only preview) ·{" "}
            <strong>Scheduled Auto-Trade:</strong>{" "}
            {autoEnabled ? `ON (${autoMode})` : "OFF"}{" "}
            <span className="muted">
              (Scans 18:30 &amp; 08:15 IST · Limit AMO 08:40 AM IST · Strategy:{" "}
              {selectedStrategy ? selectedStrategy.StrategyName : "SMA(9)"})
            </span>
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

        {/* --- Automation Control Section (OFF / PAPER / LIVE) --- */}
        <section className="st-section">
          <div className="st-panel" style={{ marginBottom: 0 }}>
            <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-start", gap: 12 }}>
              <div style={{ flex: "1 1 280px" }}>
                <div className="row" style={{ gap: 8, marginBottom: 4 }}>
                  <ZapIcon size={16} />
                  <strong style={{ fontSize: "0.98rem" }}>Auto-Trade Schedule</strong>
                  <span
                    className={`badge ${
                      scheduleTier === "LIVE"
                        ? "badge-ok"
                        : scheduleTier === "PAPER"
                        ? "badge-info"
                        : ""
                    }`}
                  >
                    {scheduleTier === "OFF" ? "OFF (Default)" : `ON (${scheduleTier})`}
                  </span>
                </div>
                <div className="st-caption" style={{ margin: 0 }}>
                  {scheduleTier === "OFF" &&
                    "Scheduled 08:40 AM IST order placement is OFF. Manual Scan remains available 24/7."}
                  {scheduleTier === "PAPER" &&
                    "Tier 2A active: Automated pre-market scans (18:30 & 08:15 IST) and simulated 08:40 AM IST Limit AMO + Ledger tracking."}
                  {scheduleTier === "LIVE" &&
                    "Tier 2B active: Automated 08:40 AM IST real Zerodha Limit AMO orders using your personal Kite session."}
                </div>
              </div>

              <div style={{ flex: "0 1 420px", minWidth: 260 }}>
                <div className="segmented-control" role="group" aria-label="Auto-Trade Schedule">
                  <button
                    type="button"
                    className={`segmented-btn ${scheduleTier === "OFF" ? "active" : ""}`}
                    disabled={busy}
                    onClick={() => void handleScheduleChange("OFF")}
                  >
                    <span>OFF</span>
                  </button>
                  <button
                    type="button"
                    className={`segmented-btn ${scheduleTier === "PAPER" ? "active" : ""}`}
                    disabled={busy}
                    onClick={() => void handleScheduleChange("PAPER")}
                  >
                    <span>PAPER</span>
                  </button>
                  <button
                    type="button"
                    className={`segmented-btn ${scheduleTier === "LIVE" ? "active" : ""}`}
                    disabled={busy || !liveEligible}
                    title={
                      liveEligible
                        ? "Enable LIVE real-money Limit AMO automation"
                        : "Locked: save personal Kite API keys and exchange daily request_token first"
                    }
                    onClick={() => void handleScheduleChange("LIVE")}
                  >
                    {!liveEligible && <LockIcon size={12} />}
                    <span>LIVE</span>
                  </button>
                </div>

                {!liveEligible && (
                  <div className="st-caption" style={{ marginTop: 6, marginBottom: 0 }}>
                    <LockIcon size={11} />{" "}
                    {!hasPersonalCredentials
                      ? "LIVE locked: Save your personal Kite API Key & Secret in Broker Integration and connect a daily session."
                      : !hasActiveSession
                      ? "LIVE locked: Login to Kite and exchange today's request_token in Broker Integration to unlock."
                      : "LIVE locked: Reconnect your Kite session to unlock."}
                  </div>
                )}
              </div>
            </div>
          </div>
        </section>

        {/* --- 1. Unified Saved Watchlist Table (Always Visible) --- */}
        <section className="st-section">
          <div className="st-panel">
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
              <div>
                <h3 className="page-title" style={{ margin: 0, fontSize: "1.05rem" }}>
                  <ActivityIcon size={17} />
                  <span>My Saved Watchlist</span>
                  <span className="badge">{displayTickers.length} Stocks</span>
                </h3>
                <div className="st-caption" style={{ marginTop: 2 }}>
                  {scanOutput?.ran_at
                    ? `Last scanned: ${new Date(scanOutput.ran_at).toLocaleString()} · Strategy: ${
                        selectedStrategy ? selectedStrategy.StrategyName : "SMA(9)"
                      } · Market: ${activeMarket}`
                    : config?.last_watchlist_scan_at
                    ? `Last daily scan: ${new Date(config.last_watchlist_scan_at).toLocaleString()}`
                    : "Save your watchlist or click Run Manual Scan to preview entry/exit signals."}
                </div>
              </div>
            </div>

            {displayTickers.length === 0 ? (
              <div className="st-alert st-alert-info" style={{ marginBottom: 0 }}>
                <InfoIcon className="st-alert-icon" />
                <div className="st-alert-content">
                  Your watchlist is empty. Select stocks in the <strong>Scanner &amp; Watchlist</strong>{" "}
                  sidebar and click <strong>Save Watchlist</strong> or <strong>Run Manual Scan</strong>.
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
                    {displayTickers.map((sym) => {
                      const cleanSym = normalizeDisplayTicker(sym, activeMarket);
                      const item =
                        scanOutput?.evaluated.find(
                          (e) => normalizeDisplayTicker(e.ticker, activeMarket) === cleanSym
                        ) || null;
                      const hasError = Boolean(item && (!item.data_found || item.error));
                      const entryMet = Boolean(item && !hasError && (item.entry_met ?? item.buy_signal));
                      const exitMet = Boolean(item && !hasError && (item.exit_met ?? item.sell_signal));
                      const isHeld = Boolean(item?.has_open_position);

                      let amoBadgeClass = "";
                      let amoLabel = "Watching";
                      if (hasError) {
                        amoBadgeClass = "badge-err";
                        amoLabel = "Error";
                      } else if (entryMet && !isHeld) {
                        amoBadgeClass = "badge-ok";
                        amoLabel = "BUY AMO Ready";
                      } else if (exitMet && isHeld) {
                        amoBadgeClass = "badge-err";
                        amoLabel = "SELL AMO Ready";
                      } else if (entryMet && isHeld) {
                        amoBadgeClass = "badge-info";
                        amoLabel = "Already Holding";
                      } else if (exitMet && !isHeld) {
                        amoBadgeClass = "badge-warn";
                        amoLabel = "SELL Ready";
                      } else if (isHeld) {
                        amoBadgeClass = "badge-info";
                        amoLabel = "Holding";
                      }

                      const entryBadgeText = hasError
                        ? "Error"
                        : entryMet
                        ? "BUY Ready"
                        : item
                        ? "Not Met"
                        : "Pending";

                      const exitBadgeText = hasError
                        ? "Error"
                        : exitMet
                        ? "SELL Ready"
                        : item
                        ? "Not Met"
                        : "Pending";

                      return (
                        <tr key={`wl-${cleanSym}`}>
                          <td>
                            <strong className="mono">{cleanSym}</strong>
                          </td>
                          <td>{item?.signal_date || "-"}</td>
                          <td>{formatMarketPrice(item?.close, activeMarket)}</td>
                          <td>
                            <span
                              className={`badge ${
                                hasError ? "badge-warn" : entryMet ? "badge-ok" : ""
                              }`}
                            >
                              {entryBadgeText}
                            </span>
                          </td>
                          <td>
                            <span
                              className={`badge ${
                                hasError ? "badge-warn" : exitMet ? "badge-warn" : ""
                              }`}
                            >
                              {exitBadgeText}
                            </span>
                          </td>
                          <td>
                            <span className={`badge ${amoBadgeClass}`}>{amoLabel}</span>
                            {hasError && (item?.error || item?.reason) && (
                              <div
                                className="st-caption"
                                style={{
                                  color: "var(--negative)",
                                  whiteSpace: "normal",
                                  maxWidth: 260,
                                  marginTop: 4,
                                  marginBottom: 0,
                                }}
                              >
                                {item?.error || item?.reason}
                              </div>
                            )}
                          </td>
                          <td>
                            <button
                              type="button"
                              className="btn btn-ghost btn-sm"
                              title={`Remove ${cleanSym} from watchlist`}
                              aria-label={`Remove ${cleanSym} from watchlist`}
                              disabled={busy}
                              onClick={() =>
                                void handleSaveWatchlist(
                                  savedWatchlist.filter(
                                    (t) => normalizeDisplayTicker(t, activeMarket) !== cleanSym
                                  )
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
                    Save your watchlist or click <strong>Run Manual Scan</strong> to see stocks ready for pre-market BUY AMO orders.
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
                        <th>AMO Limit Price</th>
                        <th>Pre-Market Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {scanOutput.buy_candidates.map((cand) => {
                        const cleanCand = normalizeDisplayTicker(cand.ticker, activeMarket);
                        return (
                          <tr key={`entry-${cleanCand}-${cand.strategy}`}>
                            <td>
                              <strong className="mono">{cleanCand}</strong>
                            </td>
                            <td>{cand.signal_date || "-"}</td>
                            <td>
                              <strong>
                                {formatMarketPrice(cand.limit_price ?? cand.close, activeMarket)}
                              </strong>
                            </td>
                            <td>
                              <span className="badge badge-ok">BUY Ready</span>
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
                    Save your watchlist or click <strong>Run Manual Scan</strong> to see stocks ready for pre-market SELL AMO orders.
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
                        <th>AMO Limit Price</th>
                        <th>Pre-Market Status</th>
                      </tr>
                    </thead>
                    <tbody>
                      {scanOutput.sell_candidates.map((cand) => {
                        const isHeld = Boolean(cand.has_open_position);
                        const cleanCand = normalizeDisplayTicker(cand.ticker, activeMarket);
                        return (
                          <tr key={`exit-${cleanCand}-${cand.strategy}`}>
                            <td>
                              <strong className="mono">{cleanCand}</strong>
                            </td>
                            <td>{cand.signal_date || "-"}</td>
                            <td>
                              <strong>
                                {formatMarketPrice(cand.limit_price ?? cand.close, activeMarket)}
                              </strong>
                            </td>
                            <td>
                              <span className={`badge ${isHeld ? "badge-err" : "badge-warn"}`}>
                                SELL Ready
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

          {scanOutput &&
            scanOutput.auto_executed &&
            scanOutput.executions.some(
              (ex) => Boolean(ex.ticker) && (ex.executed || (ex.reason && ex.reason !== "Dry-run scan only"))
            ) && (
              <div style={{ marginTop: 12 }}>
                <h4 style={{ margin: "0 0 8px", fontSize: "0.95rem" }}>
                  Automated Order Executions ({scanOutput.mode} Mode)
                </h4>
                {scanOutput.executions
                  .filter(
                    (ex) =>
                      Boolean(ex.ticker) && (ex.executed || (ex.reason && ex.reason !== "Dry-run scan only"))
                  )
                  .map((exec, idx) => (
                    <div
                      key={`exec-${exec.ticker}-${exec.side}-${idx}`}
                      className={`st-alert ${exec.executed ? "st-alert-ok" : "st-alert-warn"}`}
                      style={{ marginBottom: 6 }}
                    >
                      <ZapIcon className="st-alert-icon" />
                      <div className="st-alert-content">
                        <strong className="mono">{exec.ticker}</strong>
                        {exec.side ? ` (${exec.side})` : ""}:{" "}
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
              disabled={busy}
              onClick={() => void refreshAll(true)}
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
