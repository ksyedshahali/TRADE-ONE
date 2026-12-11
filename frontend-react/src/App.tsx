import React, { useEffect, useState } from "react";
import {
  SavedStrategy,
  UserProfile,
  api,
  clearStoredToken,
  getStoredToken,
  setUnauthorizedHandler,
} from "./api";
import { AdminAIOpsView } from "./components/AdminAIOpsView";
import { AuthView } from "./components/AuthView";
import { BacktesterView } from "./components/BacktesterView";
import { BrokerAutoTradeView } from "./components/BrokerAutoTradeView";
import { LedgerAndAIView } from "./components/LedgerAndAIView";

type TabId = "backtester" | "broker" | "ledger" | "admin";

export const App: React.FC = () => {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [bootstrapping, setBootstrapping] = useState(true);
  const [sessionNotice, setSessionNotice] = useState<string | null>(null);
  const [activeTab, setActiveTab] = useState<TabId>("backtester");
  const [loadedStrategy, setLoadedStrategy] = useState<SavedStrategy | null>(null);
  const [ledgerRefreshSignal, setLedgerRefreshSignal] = useState(0);

  useEffect(() => {
    setUnauthorizedHandler((reason) => {
      setUser(null);
      setActiveTab("backtester");
      setSessionNotice(reason ? `Session ended: ${reason}` : "Session expired. Please sign in.");
    });

    const token = getStoredToken();
    if (!token) {
      setBootstrapping(false);
      return;
    }

    api
      .getMe()
      .then((profile) => {
        setUser(profile);
        const params = new URLSearchParams(window.location.search);
        const reqToken = params.get("request_token");
        if (reqToken) {
          setActiveTab("broker");
          api
            .setBrokerToken(reqToken)
            .catch(() => undefined)
            .finally(() => {
              window.history.replaceState({}, document.title, window.location.pathname);
            });
        }
      })
      .catch(() => {
        clearStoredToken();
      })
      .finally(() => {
        setBootstrapping(false);
      });

    return () => setUnauthorizedHandler(null);
  }, []);

  function handleLogout() {
    clearStoredToken();
    setUser(null);
    setActiveTab("backtester");
    setSessionNotice(null);
  }

  function handleLoadStrategy(strategy: SavedStrategy) {
    setLoadedStrategy({ ...strategy });
    setActiveTab("backtester");
  }

  if (bootstrapping) {
    return (
      <div className="app-shell">
        <div className="card">Loading Trade One workspace...</div>
      </div>
    );
  }

  if (!user) {
    return (
      <div className="app-shell">
        <AuthView
          sessionNotice={sessionNotice}
          onAuthenticated={(profile) => {
            setSessionNotice(null);
            setUser(profile);
          }}
        />
      </div>
    );
  }

  const isAdmin = user.Role.toLowerCase() === "admin";

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <span>Trade One v5</span>
          <span className="badge">{user.Username}</span>
          {isAdmin && <span className="badge badge-ok">ADMIN</span>}
        </div>

        <nav className="nav-tabs" aria-label="Workspace navigation">
          <button
            type="button"
            className={`tab-btn ${activeTab === "backtester" ? "active" : ""}`}
            onClick={() => setActiveTab("backtester")}
          >
            Backtester
          </button>
          <button
            type="button"
            className={`tab-btn ${activeTab === "broker" ? "active" : ""}`}
            onClick={() => setActiveTab("broker")}
          >
            Broker &amp; Auto-Trade
          </button>
          <button
            type="button"
            className={`tab-btn ${activeTab === "ledger" ? "active" : ""}`}
            onClick={() => setActiveTab("ledger")}
          >
            Ledger &amp; AI Analyst
          </button>
          {isAdmin && (
            <button
              type="button"
              className={`tab-btn ${activeTab === "admin" ? "active" : ""}`}
              onClick={() => setActiveTab("admin")}
            >
              Admin &amp; AIOps
            </button>
          )}
        </nav>

        <button type="button" className="btn btn-sm" onClick={handleLogout}>
          Sign Out
        </button>
      </header>

      <main>
        {activeTab === "backtester" && (
          <BacktesterView
            loadedStrategy={loadedStrategy}
            onStrategySaved={() => setLedgerRefreshSignal((n) => n + 1)}
          />
        )}
        {activeTab === "broker" && <BrokerAutoTradeView currentUser={user} />}
        {activeTab === "ledger" && (
          <LedgerAndAIView
            onLoadStrategy={handleLoadStrategy}
            refreshSignal={ledgerRefreshSignal}
          />
        )}
        {activeTab === "admin" && isAdmin && <AdminAIOpsView currentUser={user} />}
      </main>
    </div>
  );
};

export default App;
