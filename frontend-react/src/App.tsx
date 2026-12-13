import React, { useCallback, useEffect, useState } from "react";
import {
  ApiError,
  SavedStrategy,
  UserProfile,
  api,
  clearStoredToken,
  getStoredToken,
  isBrokerTokenExpiredMessage,
  setUnauthorizedHandler,
} from "./api";
import { AdminAIOpsView } from "./components/AdminAIOpsView";
import { AiAnalystDock } from "./components/AiAnalystDock";
import { AuthView } from "./components/AuthView";
import {
  BacktestSnapshot,
  BacktesterView,
  BacktesterWorkspaceState,
  getTodayIso,
} from "./components/BacktesterView";
import { BrokerAutoTradeView } from "./components/BrokerAutoTradeView";
import { InfoIcon } from "./components/Icons";
import { LedgerView } from "./components/LedgerView";
import { TabId, WorkspaceTopBar } from "./components/WorkspaceTopBar";

const PENDING_REQ_TOKEN_KEY = "tradeone_pending_request_token";

function createInitialBacktesterState(): BacktesterWorkspaceState {
  return {
    market: "NSE",
    tickers: [],
    interval: "1d",
    dataMode: "custom",
    startDate: "2005-01-01",
    endDate: getTodayIso(),
    allocationStrategy: "Skip Capital Allocation",
    totalCapital: 100000,
    fixedLimit: 25000,
    buyRule: "",
    sellRule: "",
  };
}

export const App: React.FC = () => {
  const [user, setUser] = useState<UserProfile | null>(null);
  const [bootstrapping, setBootstrapping] = useState(true);
  const [sessionNotice, setSessionNotice] = useState<string | null>(null);

  const [activeTab, setActiveTab] = useState<TabId>("backtester");
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [aiDockOpen, setAiDockOpen] = useState(false);

  const [btState, setBtState] = useState<BacktesterWorkspaceState>(createInitialBacktesterState);
  const [lastSnapshot, setLastSnapshot] = useState<BacktestSnapshot | null>(null);
  const [ledgerRefreshSignal, setLedgerRefreshSignal] = useState(0);

  const [brokerBanner, setBrokerBanner] = useState<{
    connected: boolean;
    funds: { cash: number; net_margin: number } | null;
    expiredWarning: string | null;
  }>({ connected: false, funds: null, expiredWarning: null });
  const [oauthNotice, setOauthNotice] = useState<string | null>(null);
  const [oauthError, setOauthError] = useState<string | null>(null);

  const refreshBrokerBanner = useCallback(async () => {
    try {
      const status = await api.getBrokerStatus();
      if (!status.connected) {
        setBrokerBanner({ connected: false, funds: null, expiredWarning: null });
        return;
      }
      try {
        const funds = await api.getBrokerFunds();
        setBrokerBanner({ connected: true, funds, expiredWarning: null });
      } catch (err) {
        const detail = err instanceof ApiError ? err.message : "";
        if (isBrokerTokenExpiredMessage(detail)) {
          setBrokerBanner({
            connected: false,
            funds: null,
            expiredWarning: "Your Kite session has expired or is invalid. Please reconnect.",
          });
        } else {
          setBrokerBanner({ connected: true, funds: null, expiredWarning: null });
        }
      }
    } catch {
      setBrokerBanner({ connected: false, funds: null, expiredWarning: null });
    }
  }, []);

  const processPendingRequestToken = useCallback(async () => {
    const pending = sessionStorage.getItem(PENDING_REQ_TOKEN_KEY);
    if (!pending) return;
    sessionStorage.removeItem(PENDING_REQ_TOKEN_KEY);
    setActiveTab("broker");
    setOauthNotice(null);
    setOauthError(null);
    try {
      await api.setBrokerToken(pending);
      setOauthNotice("✅ Connected to Kite!");
    } catch (err) {
      setOauthError(
        `Failed to connect: ${err instanceof ApiError ? err.message : "Unknown error"}`
      );
    }
  }, []);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const reqToken = params.get("request_token");
    if (reqToken) {
      sessionStorage.setItem(PENDING_REQ_TOKEN_KEY, reqToken);
      window.history.replaceState({}, document.title, window.location.pathname);
    }

    setUnauthorizedHandler((reason) => {
      setUser(null);
      setActiveTab("backtester");
      setAiDockOpen(false);
      setBrokerBanner({ connected: false, funds: null, expiredWarning: null });
      setSessionNotice(reason ? `Session ended: ${reason}` : "Session expired. Please sign in.");
    });

    const token = getStoredToken();
    if (!token) {
      setBootstrapping(false);
      return;
    }

    (async () => {
      try {
        const profile = await api.getMe();
        setUser(profile);
        if (profile.Role.toLowerCase() === "admin") {
          setActiveTab("admin");
        } else {
          await processPendingRequestToken();
          await refreshBrokerBanner();
        }
      } catch {
        clearStoredToken();
      } finally {
        setBootstrapping(false);
      }
    })();

    return () => setUnauthorizedHandler(null);
  }, [processPendingRequestToken, refreshBrokerBanner]);

  async function handleAuthenticated(profile: UserProfile) {
    setSessionNotice(null);
    setUser(profile);
    setBtState(createInitialBacktesterState());
    setLastSnapshot(null);
    if (profile.Role.toLowerCase() === "admin") {
      setActiveTab("admin");
    } else {
      setActiveTab("backtester");
      await processPendingRequestToken();
      await refreshBrokerBanner();
    }
  }

  function handleLogout() {
    clearStoredToken();
    sessionStorage.removeItem(PENDING_REQ_TOKEN_KEY);
    setUser(null);
    setActiveTab("backtester");
    setAiDockOpen(false);
    setSessionNotice(null);
    setOauthNotice(null);
    setOauthError(null);
    setBtState(createInitialBacktesterState());
    setLastSnapshot(null);
    setBrokerBanner({ connected: false, funds: null, expiredWarning: null });
  }

  function handleLoadStrategy(strategy: SavedStrategy) {
    let nextBuy = strategy.BuyRule && strategy.BuyRule !== "Default" ? strategy.BuyRule : "";
    let nextSell = strategy.SellRule && strategy.SellRule !== "Default" ? strategy.SellRule : "";

    if (!nextBuy && !nextSell) {
      if (strategy.StrategyName === "SMA_9") {
        nextBuy = "Close Is Greater Than (>) SMA(9)";
        nextSell = "Close Is Less Than (<) SMA(9)";
      } else if (strategy.StrategyName === "Listing_Month") {
        nextBuy =
          "Close Is Greater Than (>) Listing Month High AND Arm Limit Order (5% Zone) Tomorrow";
        nextSell =
          "Lock Ticker on 50% Profit OR Close Is Less Than (<) Listing Month High";
      }
    }

    setBtState((prev) => {
      const nextTickers =
        strategy.Ticker && strategy.Ticker.toUpperCase() !== "PORTFOLIO"
          ? strategy.Ticker.split(",")
              .map((s) => s.trim().toUpperCase())
              .filter(Boolean)
          : prev.tickers;
      return {
        ...prev,
        tickers: nextTickers,
        buyRule: nextBuy,
        sellRule: nextSell,
      };
    });
    setActiveTab("backtester");
  }

  if (bootstrapping) {
    return (
      <div className="auth-shell">
        <div className="auth-page">
          <div className="st-alert st-alert-info">
            <InfoIcon className="st-alert-icon" />
            <div className="st-alert-content">Loading Trade One workspace...</div>
          </div>
        </div>
      </div>
    );
  }

  if (!user) {
    return (
      <AuthView
        sessionNotice={sessionNotice}
        onAuthenticated={(profile) => {
          void handleAuthenticated(profile);
        }}
      />
    );
  }

  const isAdmin = user.Role.toLowerCase() === "admin";
  const hasSidebar = activeTab === "backtester" || activeTab === "broker";

  const topHeaderNode = (
    <WorkspaceTopBar
      user={user}
      activeTab={activeTab}
      onSelectTab={(tab) => {
        setActiveTab(tab);
        if (tab === "broker") {
          void refreshBrokerBanner();
        }
      }}
      onLogout={handleLogout}
      hasSidebar={hasSidebar}
      sidebarCollapsed={sidebarCollapsed}
      onExpandSidebar={() => setSidebarCollapsed(false)}
      brokerBanner={brokerBanner}
    />
  );

  return (
    <>
      {activeTab === "backtester" && (
        <BacktesterView
          state={btState}
          onChangeState={setBtState}
          lastSnapshot={lastSnapshot}
          onSnapshotChange={setLastSnapshot}
          sidebarCollapsed={sidebarCollapsed}
          onCollapseSidebar={() => setSidebarCollapsed(true)}
          onOpenAutomate={() => setActiveTab("broker")}
          onToggleAiDock={() => setAiDockOpen((prev) => !prev)}
          onStrategySaved={() => setLedgerRefreshSignal((n) => n + 1)}
          topHeader={topHeaderNode}
        />
      )}

      {activeTab === "broker" && (
        <BrokerAutoTradeView
          currentUser={user}
          sidebarCollapsed={sidebarCollapsed}
          onCollapseSidebar={() => setSidebarCollapsed(true)}
          onBackToDashboard={() => setActiveTab("backtester")}
          onLoadStrategy={handleLoadStrategy}
          onBrokerBannerSync={() => void refreshBrokerBanner()}
          externalNotice={oauthNotice}
          externalError={oauthError}
          topHeader={topHeaderNode}
        />
      )}

      {(activeTab === "ledger" || activeTab === "admin") && (
        <div className="app-shell">
          <main className="app-main">
            {topHeaderNode}
            {activeTab === "ledger" && (
              <LedgerView
                onLoadStrategy={handleLoadStrategy}
                refreshSignal={ledgerRefreshSignal}
              />
            )}
            {activeTab === "admin" && isAdmin && <AdminAIOpsView currentUser={user} />}
          </main>
        </div>
      )}

      {activeTab !== "admin" && <AiAnalystDock isOpen={aiDockOpen} onToggle={setAiDockOpen} />}
    </>
  );
};

export default App;
