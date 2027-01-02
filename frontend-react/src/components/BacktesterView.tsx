import React, { useMemo, useState } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  AllocationStrategy,
  ApiError,
  BacktestItem,
  BacktestResponse,
  MarketCode,
  TimeframeCode,
  api,
} from "../api";
import { getChartTheme, useTheme } from "../theme";
import { downloadCsv, formatStockDate } from "../utils/format";
import {
  ActivityIcon,
  AlertCircleIcon,
  AlertTriangleIcon,
  BrandLogoIcon,
  ChartLineIcon,
  CheckCircleIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  DatabaseIcon,
  DownloadIcon,
  InfoIcon,
  PanelLeftCloseIcon,
  PlayIcon,
  SaveIcon,
  SettingsIcon,
} from "./Icons";
import { RuleBuilderField, validateRuleSyntax } from "./RuleBuilderField";
import { SaveStrategyModal } from "./SaveStrategyModal";
import { TickerMultiSelect } from "./TickerMultiSelect";

const MARKET_OPTIONS: Array<{ label: string; code: MarketCode }> = [
  { label: "India (NSE)", code: "NSE" },
  { label: "India (BSE)", code: "BSE" },
  { label: "US (NASDAQ/NYSE)", code: "US" },
];

export const TIMEFRAME_OPTIONS: Array<{ label: string; code: TimeframeCode }> = [
  { label: "5 Minutes (Max 60d)", code: "5m" },
  { label: "15 Minutes (Max 60d)", code: "15m" },
  { label: "30 Minutes (Max 60d)", code: "30m" },
  { label: "1 Hour (Max 730d)", code: "1h" },
  { label: "1 Day (Daily)", code: "1d" },
  { label: "1 Week (Weekly)", code: "1wk" },
  { label: "1 Month (Monthly)", code: "1mo" },
];

const INTRADAY_CODES = new Set<TimeframeCode>(["5m", "15m", "30m", "1h"]);

type OhlcvSortCol = "Date" | "Open" | "High" | "Low" | "Close" | "Volume";
type SortDir = "asc" | "desc";
const OHLCV_COLUMNS: readonly OhlcvSortCol[] = ["Date", "Open", "High", "Low", "Close", "Volume"];

function isoDaysAgo(days: number): string {
  const dt = new Date();
  dt.setDate(dt.getDate() - days);
  return dt.toISOString().slice(0, 10);
}

export function getTodayIso(): string {
  return new Date().toISOString().slice(0, 10);
}

export interface BacktesterWorkspaceState {
  market: MarketCode;
  tickers: string[];
  interval: TimeframeCode;
  dataMode: "custom" | "ipo";
  startDate: string;
  endDate: string;
  allocationStrategy: AllocationStrategy;
  totalCapital: number;
  fixedLimit: number;
  buyRule: string;
  sellRule: string;
}

export interface BacktestSnapshot {
  response: BacktestResponse;
  viewMode: "data" | "backtest";
  tfLabel: string;
  market: MarketCode;
}

function formatAmount(value: number, market: MarketCode, includeCurrency = true): string {
  const isUs = market === "US";
  const formatted = Number(value).toLocaleString(isUs ? "en-US" : "en-IN", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  return includeCurrency ? `${isUs ? "$" : "₹"}${formatted}` : formatted;
}

interface BacktesterViewProps {
  state: BacktesterWorkspaceState;
  onChangeState: React.Dispatch<React.SetStateAction<BacktesterWorkspaceState>>;
  lastSnapshot: BacktestSnapshot | null;
  onSnapshotChange: (snap: BacktestSnapshot | null) => void;
  sidebarCollapsed: boolean;
  onCollapseSidebar: () => void;
  onOpenAutomate: () => void;
  onStrategySaved: () => void;
  topHeader: React.ReactNode;
}

export const BacktesterView: React.FC<BacktesterViewProps> = ({
  state,
  onChangeState,
  lastSnapshot,
  onSnapshotChange,
  sidebarCollapsed,
  onCollapseSidebar,
  onOpenAutomate,
  onStrategySaved,
  topHeader,
}) => {
  const [loadingMode, setLoadingMode] = useState<"data" | "backtest" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saveModalOpen, setSaveModalOpen] = useState(false);
  const [selectedTickerIdx, setSelectedTickerIdx] = useState(0);
  const [openHoldingsExpanded, setOpenHoldingsExpanded] = useState(false);
  const [expandedDataTickers, setExpandedDataTickers] = useState<Record<string, boolean>>({});
  const [ohlcvSortByTicker, setOhlcvSortByTicker] = useState<
    Record<string, { col: OhlcvSortCol; dir: SortDir }>
  >({});
  const { theme } = useTheme();
  const chartColors = useMemo(() => getChartTheme(theme), [theme]);

  function toggleOhlcvSort(ticker: string, col: OhlcvSortCol) {
    setOhlcvSortByTicker((prev) => {
      const cur = prev[ticker] || { col: "Date" as OhlcvSortCol, dir: "asc" as SortDir };
      if (cur.col === col) {
        return { ...prev, [ticker]: { col, dir: cur.dir === "asc" ? "desc" : "asc" } };
      }
      return { ...prev, [ticker]: { col, dir: "desc" } };
    });
  }

  const today = getTodayIso();
  const minDate = "1995-01-01";
  const isIntraday = INTRADAY_CODES.has(state.interval);
  const fromListing = !isIntraday && state.dataMode === "ipo";
  const invalidDateRange =
    !fromListing && (!state.startDate || !state.endDate || state.startDate >= state.endDate);

  const tfLabel =
    TIMEFRAME_OPTIONS.find((opt) => opt.code === state.interval)?.label || "1 Day (Daily)";

  function handleIntervalChange(nextInterval: TimeframeCode) {
    const nextIsIntraday = INTRADAY_CODES.has(nextInterval);
    let nextStart = state.startDate;
    if (nextInterval === "5m" || nextInterval === "15m" || nextInterval === "30m") {
      nextStart = isoDaysAgo(59);
    } else if (nextInterval === "1h") {
      nextStart = isoDaysAgo(729);
    } else if (INTRADAY_CODES.has(state.interval)) {
      nextStart = "2005-01-01";
    }
    onChangeState((prev) => ({
      ...prev,
      interval: nextInterval,
      dataMode: nextIsIntraday ? "custom" : prev.dataMode,
      startDate: nextStart,
    }));
  }

  async function runEngine(dataOnly: boolean) {
    setError(null);
    setWarning(null);
    setNotice(null);

    if (state.tickers.length === 0) {
      setWarning("Please enter at least one ticker.");
      return;
    }
    if (invalidDateRange) {
      setError("From Date must be earlier than To Date.");
      return;
    }
    if (!dataOnly) {
      const buyErr = validateRuleSyntax(state.buyRule, "buy", true);
      if (buyErr) {
        setError(buyErr);
        return;
      }
      const sellErr = validateRuleSyntax(state.sellRule, "sell", true);
      if (sellErr) {
        setError(sellErr);
        return;
      }
    }

    setLoadingMode(dataOnly ? "data" : "backtest");
    try {
      const resp = await api.runBacktest({
        tickers: state.tickers,
        start_date: fromListing ? null : state.startDate,
        end_date: state.endDate,
        strategy_name: "Custom",
        include_ohlcv: true,
        data_only: dataOnly,
        market: state.market,
        interval: state.interval,
        from_listing: fromListing,
        buy_rule: state.buyRule,
        sell_rule: state.sellRule,
        allocation_strategy: state.allocationStrategy,
        total_capital:
          state.allocationStrategy === "Skip Capital Allocation" ? 0 : state.totalCapital,
        fixed_limit:
          state.allocationStrategy === "Fixed Limit Per Stock" ? state.fixedLimit : null,
      });

      onSnapshotChange({
        response: resp,
        viewMode: dataOnly ? "data" : "backtest",
        tfLabel,
        market: state.market,
      });
      setSelectedTickerIdx(0);

      if (dataOnly) {
        const loaded = resp.items.filter((it) => it.data_found);
        const initExpanded: Record<string, boolean> = {};
        loaded.forEach((it) => {
          initExpanded[it.ticker] = loaded.length <= 2;
        });
        setExpandedDataTickers(initExpanded);
      }
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Engine request failed.";
      setError(`Engine error: ${msg}`);
    } finally {
      setLoadingMode(null);
    }
  }

  const snapshot = lastSnapshot;
  const snapshotMarket: MarketCode = snapshot?.market || state.market;
  const isUsMarket = state.market === "US";
  const currencySymbol = isUsMarket ? "$" : "₹";
  const snapLocale = snapshotMarket === "US" ? "en-US" : "en-IN";
  const payload = snapshot?.response || null;
  const items = payload?.items || [];
  const loadedItems = items.filter((it) => it.data_found);
  const allTrades = payload?.all_trades || [];
  const summary = payload?.portfolio_summary;
  const skipAlloc = summary ? summary["Skip Allocation"] !== false : true;

  const openTrades = useMemo(
    () => allTrades.filter((t) => t.Status === "Still Holding"),
    [allTrades]
  );
  const validTrades = useMemo(
    () => allTrades.filter((t) => !String(t.Status || "").includes("Skipped")),
    [allTrades]
  );
  const winningTrades = useMemo(
    () => validTrades.filter((t) => Number(t["P&L (%)"] || 0) > 0).length,
    [validTrades]
  );
  const winRate = validTrades.length > 0 ? (winningTrades / validTrades.length) * 100 : 0;
  const cumulativeSumPct = useMemo(
    () => validTrades.reduce((acc, t) => acc + Number(t["P&L (%)"] || 0), 0),
    [validTrades]
  );
  const bestTrade = useMemo(() => {
    if (validTrades.length === 0) return null;
    return validTrades.reduce((best, cur) =>
      Number(cur["P&L (%)"] || 0) > Number(best["P&L (%)"] || 0) ? cur : best
    );
  }, [validTrades]);
  const uniqueTickers = useMemo(
    () => new Set(validTrades.map((t) => t.Ticker)).size,
    [validTrades]
  );

  const activeItem: BacktestItem | null =
    items.length > 0 ? items[Math.min(selectedTickerIdx, items.length - 1)] : null;

  const equitySeries = useMemo(() => {
    if (!activeItem?.results?.trades) return [];
    let equity = 100;
    return activeItem.results.trades.map((trade, idx) => {
      equity = equity * (1 + (trade["P&L (%)"] || 0) / 100);
      return {
        label: formatStockDate(trade["Exit Date"]) || `Trade ${idx + 1}`,
        equity: Number(equity.toFixed(2)),
      };
    });
  }, [activeItem]);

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
              <div className="app-sidebar-sub">Quant Studio</div>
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

        {/* --- 1. ASSET & TIMEFRAME --- */}
        <div className="sidebar-section">
          <h2 className="sidebar-section-header">
            <span className="sidebar-section-num">1</span>
            <span>Asset &amp; Timeframe</span>
          </h2>

          <div className="field">
            <label htmlFor="sb-market">Select Market</label>
            <select
              id="sb-market"
              value={state.market}
              onChange={(e) =>
                onChangeState((prev) => ({ ...prev, market: e.target.value as MarketCode }))
              }
            >
              {MARKET_OPTIONS.map((m) => (
                <option key={m.code} value={m.code}>
                  {m.label}
                </option>
              ))}
            </select>
          </div>

          <TickerMultiSelect
            id="sb-tickers"
            label="Enter / Search Stock Ticker(s)"
            value={state.tickers}
            onChange={(next) => onChangeState((prev) => ({ ...prev, tickers: next }))}
            placeholder={
              state.market === "US"
                ? "Search US stocks (e.g. AAPL, Apple, NVDA, MSFT)..."
                : state.market === "BSE"
                ? "Search BSE stocks (e.g. TCS, RELIANCE, INFY)..."
                : "Search NSE stocks (e.g. TCS, RELIANCE, RUBICON)..."
            }
            market={state.market}
          />

          <div className="field">
            <label htmlFor="sb-timeframe">Timeframe</label>
            <select
              id="sb-timeframe"
              value={state.interval}
              onChange={(e) => handleIntervalChange(e.target.value as TimeframeCode)}
            >
              {TIMEFRAME_OPTIONS.map((opt) => (
                <option key={opt.code} value={opt.code}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <div className="st-label">History to Load</div>
            <div className="segmented-control" role="group" aria-label="History mode">
              <button
                type="button"
                className={`segmented-btn ${!fromListing ? "active" : ""}`}
                aria-pressed={!fromListing}
                onClick={() => onChangeState((prev) => ({ ...prev, dataMode: "custom" }))}
              >
                Custom Dates
              </button>
              {!isIntraday && (
                <button
                  type="button"
                  className={`segmented-btn ${fromListing ? "active" : ""}`}
                  aria-pressed={fromListing}
                  onClick={() => onChangeState((prev) => ({ ...prev, dataMode: "ipo" }))}
                >
                  Since IPO
                </button>
              )}
            </div>
            {isIntraday && (
              <div className="st-caption">Intraday timeframes cannot fetch data since IPO.</div>
            )}
          </div>

          {fromListing ? (
            <div className="field">
              <label htmlFor="sb-end-date">To Date</label>
              <input
                id="sb-end-date"
                type="date"
                min={minDate}
                max={today}
                value={state.endDate}
                onChange={(e) => onChangeState((prev) => ({ ...prev, endDate: e.target.value }))}
              />
            </div>
          ) : (
            <div className="field-row-2 field">
              <div>
                <label htmlFor="sb-start-date">From Date</label>
                <input
                  id="sb-start-date"
                  type="date"
                  min={minDate}
                  max={today}
                  value={state.startDate}
                  onChange={(e) =>
                    onChangeState((prev) => ({ ...prev, startDate: e.target.value }))
                  }
                />
              </div>
              <div>
                <label htmlFor="sb-end-date">To Date</label>
                <input
                  id="sb-end-date"
                  type="date"
                  min={minDate}
                  max={today}
                  value={state.endDate}
                  onChange={(e) => onChangeState((prev) => ({ ...prev, endDate: e.target.value }))}
                />
              </div>
            </div>
          )}

          {invalidDateRange && (
            <div className="st-alert st-alert-err" style={{ padding: "7px 10px", fontSize: "0.78rem" }}>
              <AlertCircleIcon size={14} className="st-alert-icon" />
              <div className="st-alert-content">From Date must be earlier than To Date.</div>
            </div>
          )}

          <button
            type="button"
            className="btn btn-full"
            disabled={invalidDateRange || loadingMode !== null}
            onClick={() => void runEngine(true)}
          >
            <DatabaseIcon size={15} />
            <span>{loadingMode === "data" ? "Fetching Data..." : "Get Data"}</span>
          </button>
        </div>

        {/* --- 2. CAPITAL ALLOCATION --- */}
        <div className="sidebar-section">
          <h2 className="sidebar-section-header">
            <span className="sidebar-section-num">2</span>
            <span>Capital Allocation</span>
          </h2>
          <div className="field">
            <label htmlFor="sb-alloc">Allocation Strategy</label>
            <select
              id="sb-alloc"
              value={state.allocationStrategy}
              onChange={(e) =>
                onChangeState((prev) => ({
                  ...prev,
                  allocationStrategy: e.target.value as AllocationStrategy,
                }))
              }
            >
              <option value="Skip Capital Allocation">Skip Capital Allocation</option>
              <option value="Fixed Limit Per Stock">Fixed Limit Per Stock</option>
              <option value="Equal Split Across All Tickers">Equal Split Across All Tickers</option>
            </select>
          </div>

          {state.allocationStrategy !== "Skip Capital Allocation" && (
            <>
              <div className="field">
                <label htmlFor="sb-total-cap">Total Starting Capital ({currencySymbol})</label>
                <input
                  id="sb-total-cap"
                  type="number"
                  min={0}
                  step={1000}
                  value={state.totalCapital}
                  onChange={(e) =>
                    onChangeState((prev) => ({
                      ...prev,
                      totalCapital: Math.max(0, Number(e.target.value) || 0),
                    }))
                  }
                />
              </div>

              {state.allocationStrategy === "Fixed Limit Per Stock" && (
                <div className="field">
                  <label htmlFor="sb-fixed-limit">Fixed Limit Per Stock ({currencySymbol})</label>
                  <input
                    id="sb-fixed-limit"
                    type="number"
                    min={0}
                    step={500}
                    value={state.fixedLimit}
                    onChange={(e) =>
                      onChangeState((prev) => ({
                        ...prev,
                        fixedLimit: Math.max(0, Number(e.target.value) || 0),
                      }))
                    }
                  />
                </div>
              )}
            </>
          )}
        </div>

        {/* --- 3. DEFINE RULES --- */}
        <div className="sidebar-section">
          <h2 className="sidebar-section-header">
            <span className="sidebar-section-num">3</span>
            <span>Define Rules</span>
          </h2>

          <RuleBuilderField
            idPrefix="buy"
            side="buy"
            heading="BUY Strategy"
            value={state.buyRule}
            onChange={(next) => onChangeState((prev) => ({ ...prev, buyRule: next }))}
            placeholder="Select above or type whitelisted metric/logic (e.g. Close Is Greater Than (>) SMA(20))"
            heightPx={100}
          />

          <RuleBuilderField
            idPrefix="sell"
            side="sell"
            heading="SELL / Exit Strategy"
            value={state.sellRule}
            onChange={(next) => onChangeState((prev) => ({ ...prev, sellRule: next }))}
            placeholder="Select above or type whitelisted metric/logic (e.g. Close Is Less Than (<) SMA(20))"
            heightPx={120}
          />

          <button
            type="button"
            className="btn btn-primary btn-full"
            disabled={invalidDateRange || loadingMode !== null}
            onClick={() => void runEngine(false)}
          >
            <PlayIcon size={15} />
            <span>{loadingMode === "backtest" ? "Running Backtest..." : "Execute Backtest"}</span>
          </button>
        </div>

        {/* --- 4. AUTOMATE TRADE SETUP --- */}
        <div className="sidebar-section">
          <h2 className="sidebar-section-header">
            <span className="sidebar-section-num">4</span>
            <span>Automate</span>
          </h2>
          <button
            type="button"
            className="btn btn-full"
            onClick={onOpenAutomate}
          >
            <SettingsIcon size={15} />
            <span>Automate Trade Setup</span>
          </button>
        </div>
      </aside>

      <main className="app-main">
        {topHeader}

        <div className="st-action-bar">
          <div>
            <h2 className="page-title">
              <ChartLineIcon size={20} />
              <span>Portfolio Strategy Backtester</span>
            </h2>
            <p className="page-subtitle">
              Test rule-based equity strategies across NSE, BSE, or US tickers with full OHLCV replay.
            </p>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => setSaveModalOpen(true)}
          >
            <SaveIcon size={15} />
            <span>Save Strategy</span>
          </button>
        </div>

        {loadingMode && (
          <div className="st-alert st-alert-info">
            <ActivityIcon className="st-alert-icon" />
            <div className="st-alert-content">
              {loadingMode === "data"
                ? `Fetching historical data for ${state.tickers.length} ticker(s)`
                : `Running portfolio backtest for ${state.tickers.length} ticker(s)`}{" "}
              (you can use the AI Analyst in parallel)
            </div>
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

        {!snapshot && !loadingMode && (
          <div className="st-alert st-alert-info">
            <InfoIcon className="st-alert-icon" />
            <div className="st-alert-content">
              Configure your assets, timeframe, capital allocation, and Buy/Sell rules in the left
              sidebar, then click <strong>Get Data</strong> or{" "}
              <strong>Execute Backtest</strong>.
            </div>
          </div>
        )}

        {/* ==================== DATA-ONLY VIEW ==================== */}
        {snapshot && snapshot.viewMode === "data" && (
          <section className="st-section">
            <div className="page-header-row" style={{ marginBottom: 8 }}>
              <div>
                <h2 className="page-title" style={{ fontSize: "1.12rem" }}>
                  <DatabaseIcon size={18} />
                  <span>Historical OHLCV Data ({loadedItems.length} Assets Loaded)</span>
                </h2>
                <div className="st-caption" style={{ marginTop: 3 }}>
                  Click any stock below to inspect its clean historical table (Date, Open, High, Low,
                  Close, Volume).
                </div>
              </div>
              <div className="row" style={{ gap: 8 }}>
                {loadedItems.length > 0 && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => {
                      const rows: Array<Array<string | number>> = [];
                      for (const it of loadedItems) {
                        for (const r of it.ohlcv) {
                          rows.push([
                            it.ticker,
                            r.Date,
                            r.Open,
                            r.High,
                            r.Low,
                            r.Close,
                            r.Volume,
                          ]);
                        }
                      }
                      downloadCsv(
                        `tradeone_ohlcv_${loadedItems.map((i) => i.ticker).join("_")}.csv`,
                        ["Ticker", "Date", "Open", "High", "Low", "Close", "Volume"],
                        rows
                      );
                    }}
                  >
                    <DownloadIcon size={13} />
                    <span>Download All CSV</span>
                  </button>
                )}
                <span className="badge badge-info">{snapshot.tfLabel}</span>
              </div>
            </div>

            {loadedItems.length === 0 ? (
              <div className="st-alert st-alert-warn">
                <AlertTriangleIcon className="st-alert-icon" />
                <div className="st-alert-content">
                  No historical data found for the entered ticker(s) and timeframe.
                </div>
              </div>
            ) : (
              loadedItems.map((item) => {
                const isExpanded = !!expandedDataTickers[item.ticker];
                const sortCfg = ohlcvSortByTicker[item.ticker] || {
                  col: "Date" as OhlcvSortCol,
                  dir: "asc" as SortDir,
                };
                const sortedOhlcv = [...item.ohlcv].sort((a, b) => {
                  const mult = sortCfg.dir === "asc" ? 1 : -1;
                  if (sortCfg.col === "Date") {
                    return String(a.Date).localeCompare(String(b.Date)) * mult;
                  }
                  return (Number(a[sortCfg.col]) - Number(b[sortCfg.col])) * mult;
                });
                return (
                  <div key={item.ticker} className="st-expander">
                    <button
                      type="button"
                      className="st-expander-header"
                      onClick={() =>
                        setExpandedDataTickers((prev) => ({
                          ...prev,
                          [item.ticker]: !prev[item.ticker],
                        }))
                      }
                    >
                      <span className="st-expander-title">
                        <span className="mono">{item.ticker}</span>
                        <span className="badge">{item.ohlcv.length} Records</span>
                      </span>
                      {isExpanded ? <ChevronDownIcon size={16} /> : <ChevronRightIcon size={16} />}
                    </button>

                    {isExpanded && (
                      <div className="st-expander-body">
                        <div className="row" style={{ justifyContent: "flex-end", marginBottom: 10 }}>
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() =>
                              downloadCsv(
                                `${item.ticker}_ohlcv.csv`,
                                ["Date", "Open", "High", "Low", "Close", "Volume"],
                                sortedOhlcv.map((r) => [r.Date, r.Open, r.High, r.Low, r.Close, r.Volume])
                              )
                            }
                          >
                            <DownloadIcon size={13} />
                            <span>Download {item.ticker} CSV</span>
                          </button>
                        </div>

                        {item.ohlcv.length > 1 && (
                          <div style={{ width: "100%", height: 225, marginBottom: 14 }}>
                            <ResponsiveContainer>
                              <AreaChart data={item.ohlcv}>
                                <defs>
                                  <linearGradient id={`ohlcvGrad-${item.ticker}`} x1="0" y1="0" x2="0" y2="1">
                                    <stop offset="5%" stopColor={chartColors.priceStroke} stopOpacity={0.32} />
                                    <stop offset="95%" stopColor={chartColors.priceStroke} stopOpacity={0.02} />
                                  </linearGradient>
                                </defs>
                                <CartesianGrid stroke={chartColors.grid} strokeDasharray="3 3" />
                                <XAxis
                                  dataKey="Date"
                                  stroke={chartColors.axis}
                                  tick={{ fill: chartColors.axis, fontSize: 11 }}
                                  tickFormatter={(val) => formatStockDate(String(val))}
                                  minTickGap={30}
                                />
                                <YAxis
                                  stroke={chartColors.axis}
                                  tick={{ fill: chartColors.axis, fontSize: 11 }}
                                  domain={["auto", "auto"]}
                                />
                                <Tooltip
                                  labelFormatter={(label) => formatStockDate(String(label))}
                                  contentStyle={{
                                    background: chartColors.tooltipBg,
                                    border: `1px solid ${chartColors.tooltipBorder}`,
                                    borderRadius: 10,
                                    color: chartColors.tooltipText,
                                    fontSize: 12,
                                    boxShadow: "var(--shadow-md)",
                                  }}
                                />
                                <Area
                                  type="monotone"
                                  dataKey="Close"
                                  stroke={chartColors.priceStroke}
                                  strokeWidth={2}
                                  fill={`url(#ohlcvGrad-${item.ticker})`}
                                />
                              </AreaChart>
                            </ResponsiveContainer>
                          </div>
                        )}

                        <div className="table-wrap">
                          <table>
                            <thead>
                              <tr>
                                {OHLCV_COLUMNS.map((col) => {
                                  const isActive = sortCfg.col === col;
                                  const arrow = isActive
                                    ? sortCfg.dir === "asc"
                                      ? "▲"
                                      : "▼"
                                    : "↕";
                                  return (
                                    <th
                                      key={col}
                                      aria-sort={
                                        isActive
                                          ? sortCfg.dir === "asc"
                                            ? "ascending"
                                            : "descending"
                                          : "none"
                                      }
                                    >
                                      <button
                                        type="button"
                                        className={`th-sort-btn ${isActive ? "active" : ""}`}
                                        onClick={() => toggleOhlcvSort(item.ticker, col)}
                                        title={`Sort by ${col}`}
                                      >
                                        <span>{col}</span>
                                        <span className="th-sort-arrow" aria-hidden="true">
                                          {arrow}
                                        </span>
                                      </button>
                                    </th>
                                  );
                                })}
                              </tr>
                            </thead>
                            <tbody>
                              {sortedOhlcv.map((row, idx) => (
                                <tr key={`${row.Date}-${idx}`}>
                                  <td>{formatStockDate(row.Date)}</td>
                                  <td>{row.Open.toFixed(2)}</td>
                                  <td>{row.High.toFixed(2)}</td>
                                  <td>{row.Low.toFixed(2)}</td>
                                  <td>{row.Close.toFixed(2)}</td>
                                  <td>{row.Volume.toLocaleString(snapLocale)}</td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </section>
        )}

        {/* ==================== BACKTEST RESULTS VIEW ==================== */}
        {snapshot && snapshot.viewMode === "backtest" && (
          <section className="st-section">
            <div className="page-header-row" style={{ marginBottom: 12 }}>
              <h2 className="page-title" style={{ fontSize: "1.12rem" }}>
                <ActivityIcon size={18} />
                <span>Portfolio Backtest Results</span>
              </h2>
              <span className="badge badge-info">{snapshot.tfLabel}</span>
            </div>

            {allTrades.length === 0 ? (
              <div className="st-alert st-alert-warn">
                <AlertTriangleIcon className="st-alert-icon" />
                <div className="st-alert-content">
                  <div>No trades were triggered for any of the selected stocks.</div>
                  {items.length > 0 && (
                    <div className="row" style={{ marginTop: 8, gap: 6 }}>
                      {items.map((it) => {
                        const firstDt = it.ohlcv?.[0]?.Date;
                        const lastDt = it.ohlcv?.[it.ohlcv.length - 1]?.Date;
                        return it.data_found ? (
                          <span key={it.ticker} className="badge">
                            {it.ticker}: {it.record_count} bars
                            {firstDt && lastDt
                              ? ` (${formatStockDate(firstDt)} → ${formatStockDate(lastDt)})`
                              : ""}
                          </span>
                        ) : (
                          <span key={it.ticker} className="badge badge-err">
                            {it.ticker}: No market data found
                          </span>
                        );
                      })}
                    </div>
                  )}
                </div>
              </div>
            ) : (
              <>
                {openTrades.length > 0 && (
                  <div className="st-expander">
                    <button
                      type="button"
                      className="st-expander-header"
                      onClick={() => setOpenHoldingsExpanded((prev) => !prev)}
                    >
                      <span className="st-expander-title">
                        <span className="rule-dot rule-dot--buy" />
                        <span>Active Holdings</span>
                        <span className="badge badge-ok">{openTrades.length} Open</span>
                      </span>
                      {openHoldingsExpanded ? <ChevronDownIcon size={16} /> : <ChevronRightIcon size={16} />}
                    </button>
                    {openHoldingsExpanded && (
                      <div className="st-expander-body">
                        <div className="row" style={{ justifyContent: "flex-end", marginBottom: 10 }}>
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() => {
                              const headers = skipAlloc
                                ? ["Ticker", "Entry Date", "Entry Price", "Current Date", "Last Price", "Status", "P&L (%)"]
                                : ["Ticker", "Entry Date", "Entry Price", "Current Date", "Last Price", "Status", "Allocated", "P&L", "P&L (%)"];
                              const rows = openTrades.map((tr) =>
                                skipAlloc
                                  ? [tr.Ticker, tr["Entry Date"], tr["Entry Price"], tr["Exit Date"], tr["Exit Price"], "Active", tr["P&L (%)"]]
                                  : [tr.Ticker, tr["Entry Date"], tr["Entry Price"], tr["Exit Date"], tr["Exit Price"], "Active", tr["Allocated ()"] ?? "", tr["P&L ()"] ?? "", tr["P&L (%)"]]
                              );
                              downloadCsv("tradeone_active_holdings.csv", headers, rows);
                            }}
                          >
                            <DownloadIcon size={13} />
                            <span>Download Holdings CSV</span>
                          </button>
                        </div>

                        <div className="table-wrap">
                          <table>
                            <thead>
                              <tr>
                                <th>Ticker</th>
                                <th>Entry Date</th>
                                <th>Entry Price</th>
                                <th>Current Date</th>
                                <th>Last Price</th>
                                <th>Status</th>
                                {!skipAlloc && <th>Allocated</th>}
                                {!skipAlloc && <th>P&amp;L</th>}
                                <th>P&amp;L (%)</th>
                              </tr>
                            </thead>
                            <tbody>
                              {openTrades.map((tr, i) => (
                                <tr key={`${tr.Ticker}-${tr["Entry Date"]}-${i}`}>
                                  <td>
                                    <strong className="mono">{tr.Ticker}</strong>
                                  </td>
                                  <td>{formatStockDate(tr["Entry Date"])}</td>
                                  <td>{Number(tr["Entry Price"]).toFixed(2)}</td>
                                  <td>{formatStockDate(tr["Exit Date"])}</td>
                                  <td>{Number(tr["Exit Price"]).toFixed(2)}</td>
                                  <td>
                                    <span className="badge badge-ok">Active</span>
                                  </td>
                                  {!skipAlloc && (
                                    <td>{formatAmount(Number(tr["Allocated ()"] ?? 0), snapshotMarket)}</td>
                                  )}
                                  {!skipAlloc && (
                                    <td
                                      style={{
                                        color:
                                          Number(tr["P&L ()"] ?? 0) >= 0
                                            ? "var(--positive)"
                                            : "var(--negative)",
                                        fontWeight: 600,
                                      }}
                                    >
                                      {formatAmount(Number(tr["P&L ()"] ?? 0), snapshotMarket)}
                                    </td>
                                  )}
                                  <td
                                    style={{
                                      color:
                                        tr["P&L (%)"] >= 0 ? "var(--positive)" : "var(--negative)",
                                      fontWeight: 600,
                                    }}
                                  >
                                    {Number(tr["P&L (%)"]).toFixed(2)}%
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )}
                  </div>
                )}

                {/* Streamlit KPI Metrics Rows */}
                {skipAlloc ? (
                  <div className="st-metrics-grid">
                    <div className="st-metric">
                      <div className="st-metric-label">Total Executed Trades</div>
                      <div className="st-metric-value">{validTrades.length}</div>
                    </div>
                    <div className="st-metric">
                      <div className="st-metric-label">Traded Assets</div>
                      <div className="st-metric-value">{uniqueTickers}</div>
                    </div>
                    <div className="st-metric">
                      <div className="st-metric-label">Win Rate</div>
                      <div className="st-metric-value">{winRate.toFixed(1)}%</div>
                    </div>
                    <div className="st-metric">
                      <div className="st-metric-label">Cumulative Net P&amp;L</div>
                      <div
                        className="st-metric-value"
                        style={{
                          color: cumulativeSumPct >= 0 ? "var(--st-green)" : "var(--st-red)",
                        }}
                      >
                        {cumulativeSumPct.toFixed(2)}%
                      </div>
                    </div>
                    {bestTrade && (
                      <div className="st-metric" title={`Ticker: ${bestTrade.Ticker}`}>
                        <div className="st-metric-label">Best Trade</div>
                        <div className="st-metric-value" style={{ color: "var(--st-green)" }}>
                          {Number(bestTrade["P&L (%)"]).toFixed(2)}%
                        </div>
                        <div className="st-metric-help">Ticker: {bestTrade.Ticker}</div>
                      </div>
                    )}
                  </div>
                ) : (
                  <>
                    <div className="st-metrics-grid">
                      <div className="st-metric">
                        <div className="st-metric-label">Starting Capital</div>
                        <div className="st-metric-value">
                          {formatAmount(Number(summary?.["Starting Capital"] ?? 0), snapshotMarket)}
                        </div>
                      </div>
                      <div className="st-metric">
                        <div className="st-metric-label">Ending Portfolio Value</div>
                        <div className="st-metric-value">
                          {formatAmount(
                            Number(summary?.["Ending Portfolio Value"] ?? 0),
                            snapshotMarket
                          )}
                        </div>
                      </div>
                      <div className="st-metric">
                        <div className="st-metric-label">Net Profit / Loss</div>
                        <div
                          className="st-metric-value"
                          style={{
                            color:
                              Number(summary?.["Net Profit ()"] ?? 0) >= 0
                                ? "var(--st-green)"
                                : "var(--st-red)",
                          }}
                        >
                          {formatAmount(Number(summary?.["Net Profit ()"] ?? 0), snapshotMarket)}
                        </div>
                      </div>
                      <div className="st-metric">
                        <div className="st-metric-label">Unrealized P&amp;L</div>
                        <div className="st-metric-value">
                          {formatAmount(
                            Number(summary?.["Unrealized P&L ()"] ?? 0),
                            snapshotMarket
                          )}
                        </div>
                      </div>
                      <div className="st-metric">
                        <div className="st-metric-label">Portfolio Net Return</div>
                        <div
                          className="st-metric-value"
                          style={{
                            color:
                              Number(summary?.["Portfolio Return (%)"] ?? 0) >= 0
                                ? "var(--st-green)"
                                : "var(--st-red)",
                          }}
                        >
                          {Number(summary?.["Portfolio Return (%)"] ?? 0).toFixed(2)}%
                        </div>
                      </div>
                    </div>

                    <div className="st-metrics-grid">
                      <div className="st-metric">
                        <div className="st-metric-label">Total Executed Trades</div>
                        <div className="st-metric-value">{validTrades.length}</div>
                      </div>
                      <div className="st-metric">
                        <div className="st-metric-label">Traded Assets</div>
                        <div className="st-metric-value">{uniqueTickers}</div>
                      </div>
                      <div className="st-metric">
                        <div className="st-metric-label">Win Rate</div>
                        <div className="st-metric-value">{winRate.toFixed(1)}%</div>
                      </div>
                      <div className="st-metric">
                        <div className="st-metric-label">Current Idle Cash</div>
                        <div className="st-metric-value">
                          {formatAmount(Number(summary?.["Idle Cash"] ?? 0), snapshotMarket)}
                        </div>
                      </div>
                      {bestTrade && (
                        <div className="st-metric" title={`Ticker: ${bestTrade.Ticker}`}>
                          <div className="st-metric-label">Best Trade</div>
                          <div className="st-metric-value" style={{ color: "var(--st-green)" }}>
                            {Number(bestTrade["P&L (%)"]).toFixed(2)}%
                          </div>
                          <div className="st-metric-help">Ticker: {bestTrade.Ticker}</div>
                        </div>
                      )}
                    </div>
                  </>
                )}

                {/* Recharts Price & Equity Charts */}
                {activeItem && (
                  <div className="st-panel">
                    <div
                      className="row"
                      style={{ justifyContent: "space-between", marginBottom: 12 }}
                    >
                      <h3 style={{ margin: 0, fontSize: "1rem", fontWeight: 700 }}>
                        <span className="mono">{activeItem.ticker}</span> Price &amp; Equity Curve
                      </h3>
                      <div className="row" style={{ gap: 8 }}>
                        {activeItem.data_found && activeItem.ohlcv.length > 0 && (
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() =>
                              downloadCsv(
                                `${activeItem.ticker}_ohlcv.csv`,
                                ["Date", "Open", "High", "Low", "Close", "Volume"],
                                activeItem.ohlcv.map((r) => [r.Date, r.Open, r.High, r.Low, r.Close, r.Volume])
                              )
                            }
                          >
                            <DownloadIcon size={13} />
                            <span>{activeItem.ticker} CSV</span>
                          </button>
                        )}
                        {items.length > 1 && (
                          <div className="segmented-control segmented-control--inline">
                            {items.map((it, idx) => (
                              <button
                                key={it.ticker}
                                type="button"
                                className={`segmented-btn ${
                                  idx === selectedTickerIdx ? "active" : ""
                                }`}
                                onClick={() => setSelectedTickerIdx(idx)}
                              >
                                {it.ticker}
                              </button>
                            ))}
                          </div>
                        )}
                      </div>
                    </div>

                    {!activeItem.data_found || !activeItem.results ? (
                      <div className="st-alert st-alert-warn">
                        <AlertTriangleIcon className="st-alert-icon" />
                        <div className="st-alert-content">
                          No historical data found for {activeItem.ticker}.
                        </div>
                      </div>
                    ) : (
                      <>
                        <div className="row" style={{ marginBottom: 14, gap: 8 }}>
                          <span className="badge">Trades: {activeItem.results.total_trades}</span>
                          <span className="badge">Win Rate: {activeItem.results.win_rate.toFixed(1)}%</span>
                          <span
                            className={`badge ${
                              activeItem.results.cumulative_pnl >= 0 ? "badge-ok" : "badge-err"
                            }`}
                          >
                            Cum. P&amp;L: {activeItem.results.cumulative_pnl.toFixed(2)}%
                          </span>
                          <span className="badge">Max DD: {activeItem.results.max_drawdown.toFixed(2)}%</span>
                          <span className="badge">Sharpe: {activeItem.results.sharpe_ratio.toFixed(2)}</span>
                        </div>

                        <div className="st-grid-2">
                          <div>
                            <div className="st-label">
                              Close Price ({activeItem.record_count} bars)
                            </div>
                            <div style={{ width: "100%", height: 235 }}>
                              <ResponsiveContainer>
                                <AreaChart data={activeItem.ohlcv}>
                                  <defs>
                                    <linearGradient id="priceAreaGrad" x1="0" y1="0" x2="0" y2="1">
                                      <stop offset="5%" stopColor={chartColors.priceStroke} stopOpacity={0.32} />
                                      <stop offset="95%" stopColor={chartColors.priceStroke} stopOpacity={0.02} />
                                    </linearGradient>
                                  </defs>
                                  <CartesianGrid stroke={chartColors.grid} strokeDasharray="3 3" />
                                  <XAxis
                                    dataKey="Date"
                                    stroke={chartColors.axis}
                                    tick={{ fill: chartColors.axis, fontSize: 11 }}
                                    tickFormatter={(val) => formatStockDate(String(val))}
                                    minTickGap={30}
                                  />
                                  <YAxis
                                    stroke={chartColors.axis}
                                    tick={{ fill: chartColors.axis, fontSize: 11 }}
                                    domain={["auto", "auto"]}
                                  />
                                  <Tooltip
                                    labelFormatter={(label) => formatStockDate(String(label))}
                                    contentStyle={{
                                      background: chartColors.tooltipBg,
                                      border: `1px solid ${chartColors.tooltipBorder}`,
                                      borderRadius: 10,
                                      color: chartColors.tooltipText,
                                      fontSize: 12,
                                      boxShadow: "var(--shadow-md)",
                                    }}
                                  />
                                  <Area
                                    type="monotone"
                                    dataKey="Close"
                                    stroke={chartColors.priceStroke}
                                    strokeWidth={2}
                                    fill="url(#priceAreaGrad)"
                                  />
                                </AreaChart>
                              </ResponsiveContainer>
                            </div>
                          </div>

                          <div>
                            <div className="st-label">Strategy Equity Index (Base 100)</div>
                            {equitySeries.length === 0 ? (
                              <div className="st-caption">
                                No trades executed for {activeItem.ticker}.
                              </div>
                            ) : (
                              <div style={{ width: "100%", height: 235 }}>
                                <ResponsiveContainer>
                                  <AreaChart data={equitySeries}>
                                    <defs>
                                      <linearGradient id="equityAreaGrad" x1="0" y1="0" x2="0" y2="1">
                                        <stop offset="5%" stopColor={chartColors.equityStroke} stopOpacity={0.32} />
                                        <stop offset="95%" stopColor={chartColors.equityStroke} stopOpacity={0.02} />
                                      </linearGradient>
                                    </defs>
                                    <CartesianGrid stroke={chartColors.grid} strokeDasharray="3 3" />
                                    <XAxis
                                      dataKey="label"
                                      stroke={chartColors.axis}
                                      tick={{ fill: chartColors.axis, fontSize: 11 }}
                                      minTickGap={20}
                                    />
                                    <YAxis
                                      stroke={chartColors.axis}
                                      tick={{ fill: chartColors.axis, fontSize: 11 }}
                                      domain={["auto", "auto"]}
                                    />
                                    <Tooltip
                                      contentStyle={{
                                        background: chartColors.tooltipBg,
                                        border: `1px solid ${chartColors.tooltipBorder}`,
                                        borderRadius: 10,
                                        color: chartColors.tooltipText,
                                        fontSize: 12,
                                        boxShadow: "var(--shadow-md)",
                                      }}
                                    />
                                    <Area
                                      type="monotone"
                                      dataKey="equity"
                                      stroke={chartColors.equityStroke}
                                      strokeWidth={2}
                                      fill="url(#equityAreaGrad)"
                                    />
                                  </AreaChart>
                                </ResponsiveContainer>
                              </div>
                            )}
                          </div>
                        </div>
                      </>
                    )}
                  </div>
                )}

                {/* Consolidated Trade Ledger */}
                <div className="page-header-row" style={{ margin: "1.25rem 0 0.6rem" }}>
                  <h3 style={{ margin: 0, fontSize: "1.05rem", fontWeight: 700 }}>
                    Consolidated Trade Ledger
                  </h3>
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => {
                      const headers = skipAlloc
                        ? ["Ticker", "Entry Date", "Entry Price", "Exit Date", "Exit Price", "Exit Reason", "Status", "P&L (%)"]
                        : ["Ticker", "Entry Date", "Entry Price", "Exit Date", "Exit Price", "Exit Reason", "Status", "Allocated", "P&L", "P&L (%)"];
                      const rows = allTrades.map((tr) =>
                        skipAlloc
                          ? [tr.Ticker, tr["Entry Date"], tr["Entry Price"], tr["Exit Date"], tr["Exit Price"], tr["Exit Reason"] || "-", tr.Status, tr["P&L (%)"]]
                          : [tr.Ticker, tr["Entry Date"], tr["Entry Price"], tr["Exit Date"], tr["Exit Price"], tr["Exit Reason"] || "-", tr.Status, tr["Allocated ()"] ?? "", tr["P&L ()"] ?? "", tr["P&L (%)"]]
                      );
                      downloadCsv("tradeone_backtest_trades.csv", headers, rows);
                    }}
                  >
                    <DownloadIcon size={13} />
                    <span>Download Trades CSV</span>
                  </button>
                </div>
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>Ticker</th>
                        <th>Entry Date</th>
                        <th>Entry Price</th>
                        <th>Exit Date</th>
                        <th>Exit Price</th>
                        <th>Exit Reason</th>
                        <th>Status</th>
                        {!skipAlloc && <th>Allocated</th>}
                        {!skipAlloc && <th>P&amp;L</th>}
                        <th>P&amp;L (%)</th>
                      </tr>
                    </thead>
                    <tbody>
                      {allTrades.map((tr, i) => {
                        const statusStr = String(tr.Status || "");
                        const statusBadgeClass = statusStr.includes("Skipped")
                          ? "badge-warn"
                          : statusStr === "Still Holding"
                          ? "badge-info"
                          : "badge-ok";
                        return (
                          <tr key={`${tr.Ticker}-${tr["Entry Date"]}-${i}`}>
                            <td>
                              <strong className="mono">{tr.Ticker}</strong>
                            </td>
                            <td>{formatStockDate(tr["Entry Date"])}</td>
                            <td>{Number(tr["Entry Price"]).toFixed(2)}</td>
                            <td>{formatStockDate(tr["Exit Date"])}</td>
                            <td>{Number(tr["Exit Price"]).toFixed(2)}</td>
                            <td>{tr["Exit Reason"] || "-"}</td>
                            <td>
                              <span className={`badge ${statusBadgeClass}`}>{tr.Status}</span>
                            </td>
                            {!skipAlloc && (
                              <td>
                                {formatAmount(Number(tr["Allocated ()"] ?? 0), snapshotMarket)}
                              </td>
                            )}
                            {!skipAlloc && (
                              <td
                                style={{
                                  color:
                                    Number(tr["P&L ()"] ?? 0) >= 0
                                      ? "var(--positive)"
                                      : "var(--negative)",
                                  fontWeight: 600,
                                }}
                              >
                                {formatAmount(Number(tr["P&L ()"] ?? 0), snapshotMarket)}
                              </td>
                            )}
                            <td
                              style={{
                                color:
                                  tr["P&L (%)"] >= 0 ? "var(--positive)" : "var(--negative)",
                                fontWeight: 600,
                              }}
                            >
                              {Number(tr["P&L (%)"]).toFixed(2)}%
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </>
            )}
          </section>
        )}
      </main>

      {saveModalOpen && (
        <SaveStrategyModal
          buyRule={state.buyRule}
          sellRule={state.sellRule}
          defaultTickers={state.tickers}
          onClose={() => setSaveModalOpen(false)}
          onSaved={(msg) => {
            setNotice(msg);
            onStrategySaved();
          }}
        />
      )}
    </div>
  );
};
