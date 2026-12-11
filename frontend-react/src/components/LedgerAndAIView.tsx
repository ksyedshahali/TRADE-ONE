import React, { useCallback, useEffect, useState } from "react";
import { ApiError, SavedStrategy, TradeRow, api } from "../api";

interface LedgerAndAIViewProps {
  onLoadStrategy?: (strategy: SavedStrategy) => void;
  refreshSignal?: number;
}

interface ChatMessage {
  role: string;
  content: string;
  sources?: Array<{ title: string; url: string }>;
}

export const LedgerAndAIView: React.FC<LedgerAndAIViewProps> = ({
  onLoadStrategy,
  refreshSignal = 0,
}) => {
  const [trades, setTrades] = useState<TradeRow[]>([]);
  const [strategies, setStrategies] = useState<SavedStrategy[]>([]);
  const [loadingLedger, setLoadingLedger] = useState(false);
  const [ledgerError, setLedgerError] = useState<string | null>(null);

  const [aiTicker, setAiTicker] = useState("NVDA");
  const [aiReport, setAiReport] = useState<string | null>(null);
  const [aiCompany, setAiCompany] = useState<string | null>(null);
  const [aiSources, setAiSources] = useState<Array<{ title: string; url: string }>>([]);
  const [chatInput, setChatInput] = useState("");
  const [chatHistory, setChatHistory] = useState<ChatMessage[]>([]);
  const [loadingAi, setLoadingAi] = useState(false);
  const [aiError, setAiError] = useState<string | null>(null);

  const loadLedger = useCallback(async () => {
    setLoadingLedger(true);
    setLedgerError(null);
    try {
      const [t, s] = await Promise.all([api.getTrades(), api.getStrategies()]);
      setTrades(t);
      setStrategies(s);
    } catch (err) {
      setLedgerError(err instanceof ApiError ? err.message : "Failed to load ledger data.");
    } finally {
      setLoadingLedger(false);
    }
  }, []);

  useEffect(() => {
    void loadLedger();
  }, [loadLedger, refreshSignal]);

  async function handleDeleteStrategy(id: number) {
    setLedgerError(null);
    try {
      await api.deleteStrategy(id);
      setStrategies((prev) => prev.filter((item) => item.StrategyID !== id));
    } catch (err) {
      setLedgerError(err instanceof ApiError ? err.message : "Failed to delete strategy.");
    }
  }

  async function handleAnalyze(forceRefresh = false) {
    if (!aiTicker.trim()) return;
    setLoadingAi(true);
    setAiError(null);
    try {
      const res = await api.analyzeStock(aiTicker.trim().toUpperCase(), forceRefresh);
      setAiCompany(`${res.company_name} (${res.symbol})`);
      setAiReport(res.ai_report);
      setAiSources(res.sources || []);
      setChatHistory([]);
    } catch (err) {
      setAiError(err instanceof ApiError ? err.message : "Stock AI analysis failed.");
    } finally {
      setLoadingAi(false);
    }
  }

  async function handleAskChat(e: React.FormEvent) {
    e.preventDefault();
    const q = chatInput.trim();
    if (!q || !aiTicker.trim()) return;
    setLoadingAi(true);
    setAiError(null);
    try {
      const historyPayload = chatHistory.map((m) => ({ role: m.role, content: m.content }));
      const res = await api.chatStock(aiTicker.trim().toUpperCase(), q, historyPayload);
      setChatHistory((prev) => [
        ...prev,
        { role: "user", content: q },
        { role: "assistant", content: res.answer, sources: res.sources },
      ]);
      setChatInput("");
    } catch (err) {
      setAiError(err instanceof ApiError ? err.message : "AI chat request failed.");
    } finally {
      setLoadingAi(false);
    }
  }

  return (
    <div>
      {ledgerError && <div className="alert alert-error">{ledgerError}</div>}

      <div className="card">
        <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
          <h3 style={{ margin: 0 }}>Trade History Ledger</h3>
          <button type="button" className="btn btn-sm" onClick={() => void loadLedger()} disabled={loadingLedger}>
            {loadingLedger ? "Refreshing..." : "Refresh"}
          </button>
        </div>

        {trades.length === 0 ? (
          <div className="muted">No executed trades recorded yet.</div>
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Ticker</th>
                  <th>Broker Order ID</th>
                  <th>Entry</th>
                  <th>Exit</th>
                  <th>P&amp;L (%)</th>
                  <th>Order Status</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {trades.map((tr) => (
                  <tr key={tr.TradeID}>
                    <td>{tr.TradeID}</td>
                    <td>{tr.Ticker}</td>
                    <td>{tr["Broker Order ID"] || "-"}</td>
                    <td>
                      {tr["Entry Date"] || "-"} ({tr["Entry Price"] ?? "-"})
                    </td>
                    <td>
                      {tr["Exit Date"] || "-"} ({tr["Exit Price"] ?? "-"})
                    </td>
                    <td
                      style={{
                        color:
                          (tr["P&L (%)"] ?? 0) >= 0 ? "var(--green)" : "var(--red)",
                      }}
                    >
                      {tr["P&L (%)"] !== null ? `${tr["P&L (%)"].toFixed(2)}%` : "-"}
                    </td>
                    <td>{tr["Order Status"] || "-"}</td>
                    <td>{tr.Status || "-"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="grid-2">
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Saved Strategies ({strategies.length})</h3>
          {strategies.length === 0 ? (
            <div className="muted">Save strategies from the Backtester tab to scan them daily.</div>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th>Ticker</th>
                    <th>Name</th>
                    <th>Buy / Sell Rules</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {strategies.map((st) => (
                    <tr key={st.StrategyID}>
                      <td>{st.Ticker}</td>
                      <td>{st.StrategyName}</td>
                      <td className="muted">
                        Buy: {st.BuyRule} | Sell: {st.SellRule}
                      </td>
                      <td>
                        <div className="row">
                          {onLoadStrategy && (
                            <button
                              type="button"
                              className="btn btn-sm"
                              onClick={() => onLoadStrategy(st)}
                            >
                              Load
                            </button>
                          )}
                          <button
                            type="button"
                            className="btn btn-danger btn-sm"
                            onClick={() => void handleDeleteStrategy(st.StrategyID)}
                          >
                            Delete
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

        <div className="card">
          <h3 style={{ marginTop: 0 }}>Stock AI Financial Analyst</h3>
          {aiError && <div className="alert alert-error">{aiError}</div>}

          <div className="row field">
            <input
              value={aiTicker}
              onChange={(e) => setAiTicker(e.target.value)}
              placeholder="Ticker e.g. NVDA, AAPL, RELIANCE.NS"
              style={{ flex: 1 }}
              aria-label="AI analyst ticker"
            />
            <button
              type="button"
              className="btn btn-primary"
              disabled={loadingAi}
              onClick={() => void handleAnalyze(false)}
            >
              {loadingAi ? "Analyzing..." : "Analyze"}
            </button>
            <button
              type="button"
              className="btn"
              disabled={loadingAi}
              onClick={() => void handleAnalyze(true)}
            >
              Refresh
            </button>
          </div>

          {aiCompany && <div style={{ fontWeight: 600, marginBottom: 8 }}>{aiCompany}</div>}
          {aiReport && <pre className="pre-box">{aiReport}</pre>}

          {aiSources.length > 0 && (
            <div style={{ marginTop: 8, marginBottom: 12 }}>
              <span className="muted">Sources: </span>
              {aiSources.map((src, i) => (
                <a
                  key={`${src.url}-${i}`}
                  href={src.url}
                  target="_blank"
                  rel="noreferrer"
                  style={{ color: "var(--accent)", marginRight: 10, fontSize: "0.85rem" }}
                >
                  {src.title}
                </a>
              ))}
            </div>
          )}

          <form onSubmit={handleAskChat} className="row" style={{ marginTop: 10 }}>
            <input
              value={chatInput}
              onChange={(e) => setChatInput(e.target.value)}
              placeholder={`Ask follow-up about ${aiTicker || "ticker"}...`}
              style={{ flex: 1 }}
              aria-label="Follow-up AI question"
            />
            <button type="submit" className="btn btn-primary" disabled={loadingAi}>
              Ask
            </button>
          </form>

          {chatHistory.length > 0 && (
            <div style={{ marginTop: 12 }}>
              {chatHistory.map((msg, idx) => (
                <div key={idx} className="alert" style={{ marginBottom: 8 }}>
                  <strong>{msg.role === "user" ? "You" : "AI Analyst"}:</strong>{" "}
                  <span style={{ whiteSpace: "pre-wrap" }}>{msg.content}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
