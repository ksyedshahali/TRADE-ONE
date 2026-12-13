import React from "react";
import { UserProfile } from "../api";
import { ThemeToggle } from "../theme";
import {
  AlertTriangleIcon,
  BookOpenIcon,
  ChartLineIcon,
  LandmarkIcon,
  LogOutIcon,
  MailIcon,
  PanelLeftOpenIcon,
  ShieldIcon,
  UserIcon,
  WalletIcon,
  ZapIcon,
} from "./Icons";

export type TabId = "backtester" | "broker" | "ledger" | "admin";

interface WorkspaceTopBarProps {
  user: UserProfile;
  activeTab: TabId;
  onSelectTab: (tab: TabId) => void;
  onLogout: () => void;
  hasSidebar: boolean;
  sidebarCollapsed: boolean;
  onExpandSidebar: () => void;
  brokerBanner: {
    connected: boolean;
    funds: { cash: number; net_margin: number } | null;
    expiredWarning: string | null;
  };
}

function getInitials(user: UserProfile): string {
  const f = (user.FirstName || "").trim();
  const l = (user.LastName || "").trim();
  if (f && l) return `${f[0]}${l[0]}`.toUpperCase();
  const uname = (user.Username || "U").trim();
  return uname.slice(0, 2).toUpperCase();
}

export const WorkspaceTopBar: React.FC<WorkspaceTopBarProps> = ({
  user,
  activeTab,
  onSelectTab,
  onLogout,
  hasSidebar,
  sidebarCollapsed,
  onExpandSidebar,
  brokerBanner,
}) => {
  const isAdmin = user.Role.toLowerCase() === "admin";
  const fullName = `${user.FirstName || ""} ${user.LastName || ""}`.trim();
  const initials = getInitials(user);

  return (
    <>
      <div className="app-topbar-wrap">
        <header className="app-topbar">
          <div className="app-topbar-left">
            {hasSidebar && sidebarCollapsed && (
              <button
                type="button"
                className="sidebar-toggle-btn"
                title="Open sidebar"
                aria-label="Open sidebar"
                onClick={onExpandSidebar}
              >
                <PanelLeftOpenIcon size={16} />
              </button>
            )}

            <div className="user-avatar-chip" aria-hidden="true">
              {initials}
              <span className="user-live-dot" title="Active session" />
            </div>

            <div>
              <div className="app-dashboard-title-row">
                <h1 className="app-dashboard-title">
                  Dashboard: {(user.Username || "USER").toUpperCase()}
                </h1>
                <span className={`badge ${isAdmin ? "badge-info" : "badge-ok"}`}>
                  {isAdmin ? "Admin" : "Live Workspace"}
                </span>
              </div>
              {(fullName || user.Email) && (
                <div className="app-profile-line">
                  {fullName && (
                    <span className="app-profile-meta">
                      <UserIcon size={13} />
                      <span>{fullName}</span>
                    </span>
                  )}
                  {user.Email && (
                    <span className="app-profile-meta">
                      <MailIcon size={13} />
                      <span>{user.Email}</span>
                    </span>
                  )}
                </div>
              )}
            </div>
          </div>

          <div className="app-topbar-right">
            <nav className="app-nav-pills" aria-label="Workspace navigation">
              <button
                type="button"
                className={`app-nav-btn ${activeTab === "backtester" ? "active" : ""}`}
                onClick={() => onSelectTab("backtester")}
              >
                <ChartLineIcon size={15} />
                <span>Backtester</span>
              </button>
              <button
                type="button"
                className={`app-nav-btn ${activeTab === "broker" ? "active" : ""}`}
                onClick={() => onSelectTab("broker")}
              >
                <ZapIcon size={15} />
                <span>Broker &amp; Auto-Trade</span>
              </button>
              <button
                type="button"
                className={`app-nav-btn ${activeTab === "ledger" ? "active" : ""}`}
                onClick={() => onSelectTab("ledger")}
              >
                <BookOpenIcon size={15} />
                <span>Ledger &amp; Saved Strategies</span>
              </button>
              {isAdmin && (
                <button
                  type="button"
                  className={`app-nav-btn ${activeTab === "admin" ? "active" : ""}`}
                  onClick={() => onSelectTab("admin")}
                >
                  <ShieldIcon size={15} />
                  <span>Admin &amp; AIOps</span>
                </button>
              )}
            </nav>

            <ThemeToggle />

            <button type="button" className="btn btn-sm" onClick={onLogout}>
              <LogOutIcon size={14} />
              <span>Logout</span>
            </button>
          </div>
        </header>
      </div>

      {activeTab !== "admin" && brokerBanner.expiredWarning && (
        <div className="st-alert st-alert-warn">
          <AlertTriangleIcon className="st-alert-icon" />
          <div className="st-alert-content">{brokerBanner.expiredWarning}</div>
        </div>
      )}

      {activeTab !== "admin" && brokerBanner.connected && brokerBanner.funds && (
        <div className="broker-funds-ribbon">
          <div className="broker-funds-item">
            <WalletIcon size={15} />
            <span>Available Cash:</span>
            <strong>
              ₹
              {brokerBanner.funds.cash.toLocaleString("en-IN", {
                minimumFractionDigits: 2,
                maximumFractionDigits: 2,
              })}
            </strong>
          </div>
          <span className="broker-funds-sep" aria-hidden="true" />
          <div className="broker-funds-item">
            <LandmarkIcon size={15} />
            <span>Net Margin:</span>
            <strong>
              ₹
              {brokerBanner.funds.net_margin.toLocaleString("en-IN", {
                minimumFractionDigits: 2,
                maximumFractionDigits: 2,
              })}
            </strong>
          </div>
        </div>
      )}
    </>
  );
};
