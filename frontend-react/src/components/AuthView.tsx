import React, { useState } from "react";
import { ApiError, UserProfile, api, setStoredToken } from "../api";
import { ThemeToggle } from "../theme";
import { AppFooter } from "./AppFooter";
import {
  AlertCircleIcon,
  AlertTriangleIcon,
  BrandLogoIcon,
  CheckCircleIcon,
  LockIcon,
} from "./Icons";

interface AuthViewProps {
  onAuthenticated: (user: UserProfile) => void;
  sessionNotice?: string | null;
}

export const AuthView: React.FC<AuthViewProps> = ({ onAuthenticated, sessionNotice }) => {
  const [mode, setMode] = useState<"login" | "register">("login");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [dob, setDob] = useState("1995-01-01");
  const [email, setEmail] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    setInfo(null);

    if (mode === "register") {
      if (password !== confirmPassword) {
        setError("Passwords do not match!");
        return;
      }
      if (!firstName.trim() || !lastName.trim() || !email.trim() || !username.trim() || !password) {
        setError("Please fill in all fields.");
        return;
      }
    }

    setLoading(true);
    try {
      if (mode === "register") {
        await api.register({
          first_name: firstName.trim(),
          last_name: lastName.trim(),
          dob,
          email: email.trim(),
          username: username.trim(),
          password,
        });
        setInfo("Registered successfully! Signing you in...");
      }
      const tokenResp = await api.login(username.trim(), password);
      setStoredToken(tokenResp.access_token);
      const profile = await api.getMe();
      onAuthenticated(profile);
    } catch (err) {
      const msg = err instanceof ApiError ? err.message : "Authentication failed.";
      setError(msg);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="auth-page-wrap">
      <div className="auth-shell">
        <div className="auth-theme-corner">
          <ThemeToggle />
        </div>

      <div className="auth-page">
        <div className="auth-brand-header">
          <div className="auth-logo-badge">
            <BrandLogoIcon size={24} />
          </div>
          <h1 className="auth-title">Trade One</h1>
          <p className="auth-subtitle">
            Algorithmic backtesting, automated Zerodha Kite execution, and AI equity research.
          </p>
        </div>

        <div className="auth-box">
          <div className="auth-tabs" role="tablist" aria-label="Authentication mode">
            <button
              type="button"
              role="tab"
              aria-selected={mode === "login"}
              className={`auth-tab-btn ${mode === "login" ? "active" : ""}`}
              onClick={() => {
                setMode("login");
                setError(null);
              }}
            >
              Login
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={mode === "register"}
              className={`auth-tab-btn ${mode === "register" ? "active" : ""}`}
              onClick={() => {
                setMode("register");
                setError(null);
                setInfo(null);
              }}
            >
              Register
            </button>
          </div>

          {sessionNotice && (
            <div className="st-alert st-alert-warn">
              <AlertTriangleIcon className="st-alert-icon" />
              <div className="st-alert-content">{sessionNotice}</div>
            </div>
          )}
          {error && (
            <div className="st-alert st-alert-err">
              <AlertCircleIcon className="st-alert-icon" />
              <div className="st-alert-content">{error}</div>
            </div>
          )}
          {info && (
            <div className="st-alert st-alert-ok">
              <CheckCircleIcon className="st-alert-icon" />
              <div className="st-alert-content">{info}</div>
            </div>
          )}

          <form onSubmit={handleSubmit}>
            {mode === "register" && (
              <>
                <div className="field-row-2">
                  <div className="field">
                    <label htmlFor="auth-first-name">First Name</label>
                    <input
                      id="auth-first-name"
                      value={firstName}
                      onChange={(e) => setFirstName(e.target.value)}
                      required
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="auth-last-name">Last Name</label>
                    <input
                      id="auth-last-name"
                      value={lastName}
                      onChange={(e) => setLastName(e.target.value)}
                      required
                    />
                  </div>
                </div>
                <div className="field-row-2">
                  <div className="field">
                    <label htmlFor="auth-dob">Date of Birth</label>
                    <input
                      id="auth-dob"
                      type="date"
                      value={dob}
                      onChange={(e) => setDob(e.target.value)}
                      required
                    />
                  </div>
                  <div className="field">
                    <label htmlFor="auth-email">Email</label>
                    <input
                      id="auth-email"
                      type="email"
                      value={email}
                      onChange={(e) => setEmail(e.target.value)}
                      required
                    />
                  </div>
                </div>
              </>
            )}

            <div className="field">
              <label htmlFor="auth-username">Username</label>
              <input
                id="auth-username"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                minLength={3}
                autoComplete="username"
                placeholder="Enter your username"
                required
              />
            </div>

            <div className="field">
              <label htmlFor="auth-password">Password</label>
              <input
                id="auth-password"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                minLength={6}
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                placeholder="Enter your password"
                required
              />
            </div>

            {mode === "register" && (
              <div className="field">
                <label htmlFor="auth-confirm-password">Confirm Password</label>
                <input
                  id="auth-confirm-password"
                  type="password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  minLength={6}
                  autoComplete="new-password"
                  placeholder="Re-enter your password"
                  required
                />
              </div>
            )}

            <button type="submit" className="btn btn-primary btn-full" disabled={loading}>
              <LockIcon size={15} />
              <span>{loading ? "Please wait..." : mode === "login" ? "Login" : "Register"}</span>
            </button>
          </form>
        </div>

        <div className="auth-arch-pill">
          <span>React SPA → API Gateway → Auth / Market / Engine / Broker / Ledger</span>
        </div>
      </div>
      </div>

      <AppFooter variant="auth" />
    </div>
  );
};
