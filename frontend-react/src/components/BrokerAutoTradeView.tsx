import React, { useCallback, useEffect, useState } from "react";
import { ApiError, BrokerConfig, UserProfile, api } from "../api";

interface BrokerAutoTradeViewProps {
  currentUser: UserProfile;
}

export const BrokerAutoTradeView: React.FC<BrokerAutoTradeViewProps> = ({ currentUser }) => {
  const [config, setConfig] = useState<BrokerConfig | null>(null);
  const [connected, setConnected] = useState<boolean>(false);
  const [funds, setFunds] = useState<{ cash: number; net_margin: number } | null>(null);

  const [apiKeyInput, setApiKeyInput] = useState("");
  const [apiSecretInput, setApiSecretInput] = useState("");
  const [autoEnabled, setAutoEnabled] = useState(false);
  const [autoMode, setAutoMode] = useState<"PAPER" | "LIVE">("PAPER");
  const [requestToken, setRequestToken] = useState("");
  const [loginUrl, setLoginUrl] = useState<string | null>(null);

  const [scanTickers, setScanTickers] = useState("RELIANCE, TCS");
  const [scanAutoExecute, setScanAutoExecute] = useState(false);
  const [scanOutput, setScanOutput] = useState<Record<string, unknown> | null>(null);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const refreshBrokerState = useCallback(async () => {
    setError(null);
    try {
      const [cfg, status] = await Promise.all([api.getBrokerConfig(), api.getBrokerStatus()]);
      setConfig(cfg);
      setAutoEnabled(cfg.auto_trade_enabled);
      setAutoMode(cfg.auto_trade_mode);
      setConnected(status.connected);
      if (status.connected) {
        try {
          const f = await api.getBrokerFunds();
          setFunds(f);
        } catch {
          setFunds(null);
        }
      } else {
        setFunds(null);
      }
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load broker configuration.");
    }
  }, []);

  useEffect(() => {
    void refreshBrokerState();
  }, [refreshBrokerState]);

  async function handleSaveCredentials(e: React.FormEvent) {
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
      setNotice("Broker configuration saved cleanly (secrets stored encrypted at rest).");
      await refreshBrokerState();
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
      await refreshBrokerState();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to clear credentials.");
    } finally {
      setLoading(false);
    }
  }

  async function handleFetchLoginUrl() {
    setError(null);
    try {
      const res = await api.getBrokerLoginUrl();
      setLoginUrl(res.login_url);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not generate Kite login URL.");
    }
  }

  async function handleSubmitRequestToken(e: React.FormEvent) {
    e.preventDefault();
    if (!requestToken.trim()) return;
    setError(null);
    setNotice(null);
    setLoading(true);
    try {
      const res = await api.setBrokerToken(requestToken.trim());
      setRequestToken("");
      setNotice(res.message || "Daily Kite access token established.");
      await refreshBrokerState();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to exchange request_token.");
    } finally {
      setLoading(false);
    }
  }

  async function handleRunUserScan() {
    const tickers = scanTickers
      .split(",")
      .map((s) => s.trim().toUpperCase())
      .filter(Boolean);
    if (tickers.length === 0) return;
    setError(null);
    setNotice(null);
    setLoading(true);
    try {
      const res = await api.runScanAndExecute({
        tickers,
        auto_execute: scanAutoExecute,
        quantity: 1,
      });
      setScanOutput(res);
      setNotice("Manual scan completed.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Scan failed.");
    } finally {
      setLoading(false);
    }
  }

  async function handleRunAdminScheduledScan() {
    setError(null);
    setNotice(null);
    setLoading(true);
    try {
      const res = await api.runScheduledScan();
      setScanOutput(res);
      setNotice(`Scheduled auto-trade scan completed (${res.users_scanned} user(s) scanned).`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Scheduled scan failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div>
      <div className="alert alert-warn">
        <strong>SEBI Static-IP &amp; Family-Only Notice:</strong> Live Zerodha Kite Connect order
        execution uses your personal/family Zerodha credentials from this dedicated static-IP
        deployment only. Keep <strong>PAPER</strong> mode enabled for zero-risk simulation until you
        explicitly intend live Limit AMO orders at 8:40 AM IST Mon–Fri.
      </div>

      {error && <div className="alert alert-error">{error}</div>}
      {notice && <div className="alert alert-ok">{notice}</div>}

      <div className="card">
        <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
          <h3 style={{ margin: 0 }}>Connection &amp; Auto-Trade Status</h3>
          <div className="row">
            <span className={`badge ${connected ? "badge-ok" : "badge-warn"}`}>
              Kite Session: {connected ? "Connected" : "Not Connected"}
            </span>
            <span className={`badge ${autoEnabled ? "badge-ok" : "badge-warn"}`}>
              8:40 AM Auto-Trade: {autoEnabled ? `ON (${autoMode})` : "OFF"}
            </span>
          </div>
        </div>

        {config && (
          <div className="row muted">
            <span>API Key: {config.key_configured ? "Configured (write-only)" : "Unset"}</span>
            <span>• API Secret: {config.secret_configured ? "Configured (write-only)" : "Unset"}</span>
            <span>• Daily Token: {config.token_configured ? "Stored" : "Unset"}</span>
            {config.using_global_fallback && <span>• Using server fallback key</span>}
            {funds && (
              <span>
                • Cash: ₹{funds.cash.toFixed(2)} | Net Margin: ₹{funds.net_margin.toFixed(2)}
              </span>
            )}
          </div>
        )}
      </div>

      <div className="grid-2">
        <div className="card">
          <h3 style={{ marginTop: 0 }}>Per-User Zerodha Credentials &amp; Mode</h3>
          <form onSubmit={handleSaveCredentials}>
            <div className="field">
              <label htmlFor="kite-key">Kite API Key (write-only)</label>
              <input
                id="kite-key"
                type="password"
                value={apiKeyInput}
                onChange={(e) => setApiKeyInput(e.target.value)}
                placeholder={
                  config?.key_configured
                    ? "Leave blank to keep existing encrypted key"
                    : "Enter personal Kite API Key"
                }
                autoComplete="off"
              />
            </div>

            <div className="field">
              <label htmlFor="kite-secret">Kite API Secret (write-only)</label>
              <input
                id="kite-secret"
                type="password"
                value={apiSecretInput}
                onChange={(e) => setApiSecretInput(e.target.value)}
                placeholder={
                  config?.secret_configured
                    ? "Leave blank to keep existing encrypted secret"
                    : "Enter personal Kite API Secret"
                }
                autoComplete="off"
              />
            </div>

            <div className="grid-2">
              <div className="field">
                <label htmlFor="auto-enabled">Scheduled 8:40 AM IST Scan</label>
                <select
                  id="auto-enabled"
                  value={autoEnabled ? "true" : "false"}
                  onChange={(e) => setAutoEnabled(e.target.value === "true")}
                >
                  <option value="false">Disabled</option>
                  <option value="true">Enabled (Mon–Fri 08:40 IST)</option>
                </select>
              </div>
              <div className="field">
                <label htmlFor="auto-mode">Execution Mode</label>
                <select
                  id="auto-mode"
                  value={autoMode}
                  onChange={(e) => setAutoMode(e.target.value as "PAPER" | "LIVE")}
                >
                  <option value="PAPER">PAPER (Simulated, Zero Real Orders)</option>
                  <option value="LIVE">LIVE (Real Zerodha Limit AMO Orders)</option>
                </select>
              </div>
            </div>

            <div className="row">
              <button type="submit" className="btn btn-primary" disabled={loading}>
                Save Broker Config
              </button>
              <button
                type="button"
                className="btn btn-danger"
                disabled={loading}
                onClick={handleClearCredentials}
              >
                Clear Keys
              </button>
            </div>
          </form>
        </div>

        <div className="card">
          <h3 style={{ marginTop: 0 }}>Daily Zerodha Session &amp; Manual Scan</h3>
          <div className="field">
            <button type="button" className="btn" onClick={handleFetchLoginUrl}>
              Generate Kite Login URL
            </button>
            {loginUrl && (
              <div style={{ marginTop: 8 }}>
                <a href={loginUrl} target="_blank" rel="noreferrer" style={{ color: "var(--accent)" }}>
                  Open Zerodha Kite Login
                </a>
              </div>
            )}
          </div>

          <form onSubmit={handleSubmitRequestToken} className="field">
            <label htmlFor="kite-req-token">Daily request_token from Kite redirect</label>
            <div className="row">
              <input
                id="kite-req-token"
                value={requestToken}
                onChange={(e) => setRequestToken(e.target.value)}
                placeholder="Paste request_token..."
                style={{ flex: 1 }}
              />
              <button type="submit" className="btn btn-primary" disabled={loading}>
                Exchange Token
              </button>
            </div>
          </form>

          <hr style={{ borderColor: "var(--border)", margin: "16px 0" }} />

          <div className="field">
            <label htmlFor="scan-tickers">Manual Scan Tickers</label>
            <input
              id="scan-tickers"
              value={scanTickers}
              onChange={(e) => setScanTickers(e.target.value)}
            />
          </div>
          <div className="row" style={{ marginBottom: 10 }}>
            <label style={{ display: "flex", alignItems: "center", gap: 8, margin: 0 }}>
              <input
                type="checkbox"
                checked={scanAutoExecute}
                onChange={(e) => setScanAutoExecute(e.target.checked)}
                style={{ width: "auto" }}
              />
              Auto-submit Limit AMO if signal triggers
            </label>
          </div>
          <div className="row">
            <button type="button" className="btn" disabled={loading} onClick={handleRunUserScan}>
              Run Scan Now
            </button>
            {currentUser.Role.toLowerCase() === "admin" && (
              <button
                type="button"
                className="btn btn-primary"
                disabled={loading}
                onClick={handleRunAdminScheduledScan}
              >
                Admin: Trigger Scheduled Scan
              </button>
            )}
          </div>
        </div>
      </div>

      {scanOutput && (
        <div className="card">
          <h4 style={{ marginTop: 0 }}>Scan Output</h4>
          <pre className="pre-box">{JSON.stringify(scanOutput, null, 2)}</pre>
        </div>
      )}
    </div>
  );
};
