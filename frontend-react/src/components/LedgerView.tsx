import React, { useCallback, useEffect, useState } from "react";
import { ApiError, SavedStrategy, TradeRow, api } from "../api";
import {
  AlertCircleIcon,
  BookOpenIcon,
  CheckCircleIcon,
  DownloadIcon,
  InfoIcon,
  RefreshIcon,
  TrashIcon,
} from "./Icons";
import { downloadCsv, formatStockDate } from "../utils/format";

interface LedgerViewProps {
  onLoadStrategy: (strategy: SavedStrategy) => void;
  refreshSignal: number;
}

export const LedgerView: React.FC<LedgerViewProps> = ({ onLoadStrategy, refreshSignal }) => {
  const [trades, setTrades] = useState<TradeRow[]>([]);
  const [strategies, setStrategies] = useState<SavedStrategy[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [t, s] = await Promise.all([api.getTrades(), api.getStrategies()]);
      setTrades(t);
      setStrategies(s);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load ledger data.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadData();
  }, [loadData, refreshSignal]);

  async function handleDeleteStrategy(strat: SavedStrategy) {
    setError(null);
    setNotice(null);
    try {
      await api.deleteStrategy(strat.StrategyID);
      setStrategies((prev) => prev.filter((item) => item.StrategyID !== strat.StrategyID));
      setNotice(`Deleted strategy "${strat.StrategyName}".`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to delete strategy.");
    }
  }

  return (
    <div>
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

      <div className="st-section">
        <div className="page-header-row" style={{ marginBottom: 12 }}>
          <h2 className="page-title" style={{ fontSize: "1.12rem" }}>
            <BookOpenIcon size={18} />
            <span>Saved Strategies</span>
            <span className="badge">{strategies.length}</span>
          </h2>
          <button type="button" className="btn btn-sm" onClick={() => void loadData()} disabled={loading}>
            <RefreshIcon size={13} />
            <span>{loading ? "Refreshing..." : "Refresh"}</span>
          </button>
        </div>

        {strategies.length === 0 ? (
          <div className="st-alert st-alert-info">
            <InfoIcon className="st-alert-icon" />
            <div className="st-alert-content">
              No saved strategies yet. Build BUY/SELL rules in the Backtester and click{" "}
              <strong>Save Strategy</strong>.
            </div>
          </div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Name</th>
                  <th>Scope / Ticker</th>
                  <th>BUY Rule</th>
                  <th>SELL Rule</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {strategies.map((st) => (
                  <tr key={st.StrategyID}>
                    <td className="mono">#{st.StrategyID}</td>
                    <td>
                      <strong>{st.StrategyName}</strong>
                    </td>
                    <td>
                      <span className="badge mono">{st.Ticker}</span>
                    </td>
                    <td className="muted" style={{ whiteSpace: "normal", minWidth: 180 }}>
                      {st.BuyRule || "—"}
                    </td>
                    <td className="muted" style={{ whiteSpace: "normal", minWidth: 180 }}>
                      {st.SellRule || "—"}
                    </td>
                    <td>
                      <div className="row" style={{ flexWrap: "nowrap" }}>
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() => onLoadStrategy(st)}
                        >
                          <DownloadIcon size={13} />
                          <span>Load Rules</span>
                        </button>
                        <button
                          type="button"
                          className="btn btn-danger btn-sm"
                          onClick={() => void handleDeleteStrategy(st)}
                        >
                          <TrashIcon size={13} />
                          <span>Delete</span>
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <hr className="st-divider" />

      <div className="st-section">
        <div className="page-header-row" style={{ marginBottom: 12 }}>
          <h2 className="page-title" style={{ margin: 0, fontSize: "1.12rem" }}>
            <CheckCircleIcon size={18} />
            <span>Strategy Trigger Ledger (Confirmed Orders)</span>
          </h2>
          {trades.length > 0 && (
            <button
              type="button"
              className="btn btn-sm"
              onClick={() =>
                downloadCsv(
                  "tradeone_confirmed_trades.csv",
                  [
                    "TradeID",
                    "Broker Order ID",
                    "Ticker",
                    "Entry Date",
                    "Entry Price",
                    "Exit Date",
                    "Exit Price",
                    "P&L (%)",
                    "Bars Held",
                    "Order Status",
                    "Status",
                  ],
                  trades.map((tr) => [
                    tr.TradeID,
                    tr["Broker Order ID"] || "-",
                    tr.Ticker,
                    tr["Entry Date"] || "-",
                    tr["Entry Price"] ?? "",
                    tr["Exit Date"] || "-",
                    tr["Exit Price"] ?? "",
                    tr["P&L (%)"] ?? "",
                    tr["Bars Held"],
                    tr["Order Status"] || "-",
                    tr.Status || "-",
                  ])
                )
              }
            >
              <DownloadIcon size={13} />
              <span>Download CSV</span>
            </button>
          )}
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
                  <th>Bars Held</th>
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
                    <td>{formatStockDate(tr["Entry Date"])}</td>
                    <td>{tr["Entry Price"] !== null ? tr["Entry Price"].toFixed(2) : "-"}</td>
                    <td>{formatStockDate(tr["Exit Date"])}</td>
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
                    <td>{tr["Bars Held"]}</td>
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
      </div>
    </div>
  );
};
