import React, { useEffect, useMemo, useState } from "react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { ApiError, BacktestItem, BacktestResponse, SavedStrategy, api } from "../api";

interface BacktesterViewProps {
  loadedStrategy?: SavedStrategy | null;
  onStrategySaved?: () => void;
}

const TICKER_PRESETS: Array<{ ticker: string; market: "US" | "NSE" }> = [
  { ticker: "AAPL", market: "US" },
  { ticker: "NVDA", market: "US" },
  { ticker: "SPY", market: "US" },
  { ticker: "RELIANCE", market: "NSE" },
  { ticker: "TCS", market: "NSE" },
];

export const BacktesterView: React.FC<BacktesterViewProps> = ({
  loadedStrategy,
  onStrategySaved,
}) => {
  const [tickersInput, setTickersInput] = useState("AAPL");
  const [market, setMarket] = useState<"US" | "NSE" | "BSE">("US");
  const [startDate, setStartDate] = useState("2022-01-01");
  const [endDate, setEndDate] = useState(new Date().toISOString().slice(0, 10));
  const [strategyName, setStrategyName] = useState<"SMA_9" | "Listing_Month" | "Custom">("SMA_9");
  const [buyRule, setBuyRule] = useState("Close > SMA(9)");
  const [sellRule, setSellRule] = useState("PROFIT_PCT >= 5");
  const [saveLabel, setSaveLabel] = useState("");
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [result, setResult] = useState<BacktestResponse | null>(null);
  const [selectedTickerIndex, setSelectedTickerIndex] = useState(0);

  useEffect(() => {
    if (!loadedStrategy) return;
    setTickersInput(loadedStrategy.Ticker);
    if (loadedStrategy.StrategyName === "Listing_Month") {
      setStrategyName("Listing_Month");
    } else if (loadedStrategy.StrategyName === "SMA_9") {
      setStrategyName("SMA_9");
    } else {
      setStrategyName("Custom");
    }
    if (loadedStrategy.BuyRule && loadedStrategy.BuyRule !== "Default") {
      setBuyRule(loadedStrategy.BuyRule);
    }
    if (loadedStrategy.SellRule && loadedStrategy.SellRule !== "Default") {
      setSellRule(loadedStrategy.SellRule);
    }
    setNotice(`Loaded saved strategy "${loadedStrategy.StrategyName}" for ${loadedStrategy.Ticker}.`);
  }, [loadedStrategy]);

  function applyPreset(preset: { ticker: string; market: "US" | "NSE" }) {
    setTickersInput(preset.ticker);
    setMarket(preset.market);
    setError(null);
  }

  async function handleRunBacktest(e: React.FormEvent) {
    e.preventDefault();
    const tickers = tickersInput
      .split(",")
      .map((t) => t.trim().toUpperCase())
      .filter(Boolean);
    if (tickers.length === 0) {
      setError("Enter at least one ticker symbol.");
      return;
    }
    setError(null);
    setNotice(null);
    setLoading(true);
    try {
      const data = await api.runBacktest({
        tickers,
        start_date: startDate || undefined,
        end_date: endDate || undefined,
        strategy_name: strategyName,
        include_ohlcv: true,
        market,
        buy_rule: strategyName === "Custom" ? buyRule : undefined,
        sell_rule: strategyName === "Custom" ? sellRule : undefined,
      });
      setResult(data);
      setSelectedTickerIndex(0);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Backtest request failed.");
    } finally {
      setLoading(false);
    }
  }

  async function handleSaveStrategy() {
    const primaryTicker = tickersInput.split(",")[0]?.trim().toUpperCase();
    if (!primaryTicker) {
      setError("Enter a ticker before saving.");
      return;
    }
    setError(null);
    setNotice(null);
    setSaving(true);
    try {
      const resp = await api.saveStrategy({
        strategy_name: saveLabel.trim() || strategyName,
        ticker: primaryTicker,
        buy_rule: strategyName === "Custom" ? buyRule : undefined,
        sell_rule: strategyName === "Custom" ? sellRule : undefined,
      });
      setNotice(`Saved strategy #${resp.strategy_id} for ${primaryTicker}.`);
      onStrategySaved?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save strategy.");
    } finally {
      setSaving(false);
    }
  }

  const activeItem: BacktestItem | null =
    result && result.items.length > 0
      ? result.items[Math.min(selectedTickerIndex, result.items.length - 1)]
      : null;

  const equitySeries = useMemo(() => {
    if (!activeItem?.results?.trades) return [];
    let equity = 100;
    return activeItem.results.trades.map((trade, idx) => {
      equity = equity * (1 + (trade["P&L (%)"] || 0) / 100);
      return {
        label: trade["Exit Date"] || `Trade ${idx + 1}`,
        equity: Number(equity.toFixed(2)),
        pnlPct: trade["P&L (%)"],
      };
    });
  }, [activeItem]);

  return (
    <div>
      <div className="card">
        <div className="row" style={{ justifyContent: "space-between", marginBottom: 12 }}>
          <h3 style={{ margin: 0 }}>Strategy Backtester</h3>
          <div className="row">
            <span className="muted">Presets:</span>
            {TICKER_PRESETS.map((preset) => (
              <button
                key={preset.ticker}
                type="button"
                className="btn btn-sm"
                onClick={() => applyPreset(preset)}
              >
                {preset.ticker} ({preset.market})
              </button>
            ))}
          </div>
        </div>

        {error && <div className="alert alert-error">{error}</div>}
        {notice && <div className="alert alert-ok">{notice}</div>}

        <form onSubmit={handleRunBacktest}>
          <div className="grid-2">
            <div className="field">
              <label htmlFor="bt-tickers">Tickers (comma-separated)</label>
              <input
                id="bt-tickers"
                value={tickersInput}
                onChange={(e) => setTickersInput(e.target.value)}
                placeholder="AAPL, NVDA or RELIANCE"
              />
            </div>

            <div className="grid-2">
              <div className="field">
                <label htmlFor="bt-market">Market</label>
                <select
                  id="bt-market"
                  value={market}
                  onChange={(e) => setMarket(e.target.value as "US" | "NSE" | "BSE")}
                >
                  <option value="US">US (NASDAQ / NYSE)</option>
                  <option value="NSE">India (NSE)</option>
                  <option value="BSE">India (BSE)</option>
                </select>
              </div>
              <div className="field">
                <label htmlFor="bt-strategy">Strategy</label>
                <select
                  id="bt-strategy"
                  value={strategyName}
                  onChange={(e) =>
                    setStrategyName(e.target.value as "SMA_9" | "Listing_Month" | "Custom")
                  }
                >
                  <option value="SMA_9">SMA_9</option>
                  <option value="Listing_Month">Listing_Month</option>
                  <option value="Custom">Custom Buy / Sell Rule</option>
                </select>
              </div>
            </div>
          </div>

          <div className="grid-2">
            <div className="field">
              <label htmlFor="bt-start">Start Date</label>
              <input
                id="bt-start"
                type="date"
                value={startDate}
                onChange={(e) => setStartDate(e.target.value)}
              />
            </div>
            <div className="field">
              <label htmlFor="bt-end">End Date</label>
              <input
                id="bt-end"
                type="date"
                value={endDate}
                onChange={(e) => setEndDate(e.target.value)}
              />
            </div>
          </div>

          {strategyName === "Custom" && (
            <div className="grid-2">
              <div className="field">
                <label htmlFor="bt-buy">Buy Rule</label>
                <input
                  id="bt-buy"
                  value={buyRule}
                  onChange={(e) => setBuyRule(e.target.value)}
                  placeholder="Close > SMA(9)"
                />
              </div>
              <div className="field">
                <label htmlFor="bt-sell">Sell Rule</label>
                <input
                  id="bt-sell"
                  value={sellRule}
                  onChange={(e) => setSellRule(e.target.value)}
                  placeholder="PROFIT_PCT >= 5"
                />
              </div>
            </div>
          )}

          <div className="row" style={{ justifyContent: "space-between", marginTop: 8 }}>
            <div className="row">
              <button type="submit" className="btn btn-primary" disabled={loading}>
                {loading ? "Running Backtest..." : "Run Backtest"}
              </button>
              <button
                type="button"
                className="btn"
                disabled={saving}
                onClick={handleSaveStrategy}
              >
                {saving ? "Saving..." : "Save Strategy"}
              </button>
            </div>
            <div style={{ minWidth: 220 }}>
              <input
                value={saveLabel}
                onChange={(e) => setSaveLabel(e.target.value)}
                placeholder="Optional label when saving"
                aria-label="Strategy save label"
              />
            </div>
          </div>
        </form>
      </div>

      {result && activeItem && (
        <div className="card">
          <div className="row" style={{ justifyContent: "space-between", marginBottom: 12 }}>
            <h3 style={{ margin: 0 }}>
              Results: {activeItem.ticker} ({result.strategy_name})
            </h3>
            {result.items.length > 1 && (
              <div className="row">
                {result.items.map((item, idx) => (
                  <button
                    key={item.ticker}
                    type="button"
                    className={`tab-btn ${idx === selectedTickerIndex ? "active" : ""}`}
                    onClick={() => setSelectedTickerIndex(idx)}
                  >
                    {item.ticker}
                  </button>
                ))}
              </div>
            )}
          </div>

          {!activeItem.data_found || !activeItem.results ? (
            <div className="alert alert-warn">
              No historical data found for {activeItem.ticker} on {market}.
            </div>
          ) : (
            <>
              <div className="grid-kpi">
                <div className="kpi-card">
                  <div className="kpi-label">Total Trades</div>
                  <div className="kpi-value">{activeItem.results.total_trades}</div>
                </div>
                <div className="kpi-card">
                  <div className="kpi-label">Win Rate</div>
                  <div className="kpi-value">{activeItem.results.win_rate.toFixed(1)}%</div>
                </div>
                <div className="kpi-card">
                  <div className="kpi-label">Cumulative P&amp;L</div>
                  <div
                    className="kpi-value"
                    style={{
                      color:
                        activeItem.results.cumulative_pnl >= 0 ? "var(--green)" : "var(--red)",
                    }}
                  >
                    {activeItem.results.cumulative_pnl.toFixed(2)}%
                  </div>
                </div>
                <div className="kpi-card">
                  <div className="kpi-label">Max Drawdown</div>
                  <div className="kpi-value">{activeItem.results.max_drawdown.toFixed(2)}%</div>
                </div>
                <div className="kpi-card">
                  <div className="kpi-label">Sharpe Ratio</div>
                  <div className="kpi-value">{activeItem.results.sharpe_ratio.toFixed(2)}</div>
                </div>
              </div>

              <div className="grid-2">
                <div>
                  <h4 style={{ marginTop: 0 }}>Close Price ({activeItem.record_count} bars)</h4>
                  <div style={{ width: "100%", height: 260 }}>
                    <ResponsiveContainer>
                      <AreaChart data={activeItem.ohlcv}>
                        <CartesianGrid stroke="#263455" strokeDasharray="3 3" />
                        <XAxis dataKey="Date" stroke="#93a4c7" minTickGap={30} />
                        <YAxis stroke="#93a4c7" domain={["auto", "auto"]} />
                        <Tooltip />
                        <Area
                          type="monotone"
                          dataKey="Close"
                          stroke="#38bdf8"
                          fill="#0284c7"
                          fillOpacity={0.25}
                        />
                      </AreaChart>
                    </ResponsiveContainer>
                  </div>
                </div>

                <div>
                  <h4 style={{ marginTop: 0 }}>Strategy Equity Index (Base 100)</h4>
                  {equitySeries.length === 0 ? (
                    <div className="muted">No closed trades generated in this window.</div>
                  ) : (
                    <div style={{ width: "100%", height: 260 }}>
                      <ResponsiveContainer>
                        <AreaChart data={equitySeries}>
                          <CartesianGrid stroke="#263455" strokeDasharray="3 3" />
                          <XAxis dataKey="label" stroke="#93a4c7" minTickGap={20} />
                          <YAxis stroke="#93a4c7" domain={["auto", "auto"]} />
                          <Tooltip />
                          <Area
                            type="monotone"
                            dataKey="equity"
                            stroke="#22c55e"
                            fill="#16a34a"
                            fillOpacity={0.25}
                          />
                        </AreaChart>
                      </ResponsiveContainer>
                    </div>
                  )}
                </div>
              </div>

              {activeItem.results.trades.length > 0 && (
                <div className="table-wrap" style={{ marginTop: 14 }}>
                  <table>
                    <thead>
                      <tr>
                        <th>Entry Date</th>
                        <th>Entry Price</th>
                        <th>Exit Date</th>
                        <th>Exit Price</th>
                        <th>Status</th>
                        <th>P&amp;L (%)</th>
                      </tr>
                    </thead>
                    <tbody>
                      {activeItem.results.trades.map((tr, i) => (
                        <tr key={`${tr["Entry Date"]}-${i}`}>
                          <td>{tr["Entry Date"]}</td>
                          <td>{tr["Entry Price"]?.toFixed(2)}</td>
                          <td>{tr["Exit Date"]}</td>
                          <td>{tr["Exit Price"]?.toFixed(2)}</td>
                          <td>{tr.Status}</td>
                          <td
                            style={{
                              color: tr["P&L (%)"] >= 0 ? "var(--green)" : "var(--red)",
                            }}
                          >
                            {tr["P&L (%)"]?.toFixed(2)}%
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
};
