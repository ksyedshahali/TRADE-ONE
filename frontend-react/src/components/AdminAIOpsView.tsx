import React, { useCallback, useEffect, useState } from "react";
import { AdminUserRow, AiOpsDiagnosis, ApiError, UserProfile, api } from "../api";
import {
  ActivityIcon,
  AlertCircleIcon,
  AlertTriangleIcon,
  CheckCircleIcon,
  InfoIcon,
  RefreshIcon,
  ShieldIcon,
  SparklesIcon,
  TrashIcon,
  UserIcon,
} from "./Icons";

interface AdminAIOpsViewProps {
  currentUser: UserProfile;
}

const QUICK_PROMPTS: Array<{ label: string; question: string }> = [
  {
    label: "Check Cluster Health",
    question:
      "Check health across all Trade One microservices right now and identify any unreachable or degraded service.",
  },
  {
    label: "Check 5xx/429 Spikes",
    question:
      "Query Prometheus metrics for recent HTTP 5xx error ratio spikes, 429 rate-limit bursts, and backtest request latency.",
  },
  {
    label: "Inspect Error Logs",
    question:
      "Inspect recent CloudWatch logs for ERROR, Traceback, or unhealthy exceptions in /tradeone/prod and summarize causes.",
  },
];

export const AdminAIOpsView: React.FC<AdminAIOpsViewProps> = ({ currentUser }) => {
  const [users, setUsers] = useState<AdminUserRow[]>([]);
  const [loadingUsers, setLoadingUsers] = useState(false);
  const [userError, setUserError] = useState<string | null>(null);
  const [userNotice, setUserNotice] = useState<string | null>(null);

  const [question, setQuestion] = useState(QUICK_PROMPTS[0].question);
  const [diagnosis, setDiagnosis] = useState<AiOpsDiagnosis | null>(null);
  const [diagnosing, setDiagnosing] = useState(false);
  const [aiopsError, setAiopsError] = useState<string | null>(null);

  const loadUsers = useCallback(async () => {
    setLoadingUsers(true);
    setUserError(null);
    try {
      const list = await api.getUsers();
      setUsers(list);
    } catch (err) {
      setUserError(err instanceof ApiError ? err.message : "Failed to load users.");
    } finally {
      setLoadingUsers(false);
    }
  }, []);

  useEffect(() => {
    if (currentUser.Role.toLowerCase() === "admin") {
      void loadUsers();
    }
  }, [currentUser.Role, loadUsers]);

  if (currentUser.Role.toLowerCase() !== "admin") {
    return (
      <div className="st-alert st-alert-err">
        <AlertCircleIcon className="st-alert-icon" />
        <div className="st-alert-content">Administrator role required.</div>
      </div>
    );
  }

  async function handleDeleteUser(user: AdminUserRow) {
    setUserError(null);
    setUserNotice(null);
    try {
      await api.deleteUser(user.UserID);
      setUsers((prev) => prev.filter((u) => u.UserID !== user.UserID));
      setUserNotice(`User ${user.UserID} (${user.Username}) deleted.`);
    } catch (err) {
      setUserError(err instanceof ApiError ? err.message : "Error deleting user.");
    }
  }

  async function runDiagnosis(promptText: string) {
    const q = promptText.trim();
    if (!q) return;
    setQuestion(q);
    setDiagnosing(true);
    setAiopsError(null);
    try {
      const res = await api.diagnoseAiOps(q);
      setDiagnosis(res);
    } catch (err) {
      setAiopsError(err instanceof ApiError ? err.message : "AIOps diagnosis failed.");
    } finally {
      setDiagnosing(false);
    }
  }

  return (
    <div className="st-grid-2">
      <div className="st-panel">
        <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
          <h3 className="page-title" style={{ margin: 0, fontSize: "1.02rem" }}>
            <UserIcon size={16} />
            <span>Admin Console: Registered Users</span>
            <span className="badge">{users.length}</span>
          </h3>
          <button
            type="button"
            className="btn btn-sm"
            disabled={loadingUsers}
            onClick={() => void loadUsers()}
          >
            <RefreshIcon size={13} />
            <span>{loadingUsers ? "Loading..." : "Refresh"}</span>
          </button>
        </div>

        <div className="st-caption" style={{ marginBottom: 12 }}>
          Deleting a user cascades their saved strategies and trade logs.
        </div>

        {userError && (
          <div className="st-alert st-alert-err">
            <AlertCircleIcon className="st-alert-icon" />
            <div className="st-alert-content">{userError}</div>
          </div>
        )}
        {userNotice && (
          <div className="st-alert st-alert-ok">
            <CheckCircleIcon className="st-alert-icon" />
            <div className="st-alert-content">{userNotice}</div>
          </div>
        )}

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>ID</th>
                <th>Username</th>
                <th>Email</th>
                <th>Role</th>
                <th>Kite</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.UserID}>
                  <td className="mono">#{u.UserID}</td>
                  <td>
                    <strong>{u.Username}</strong>
                  </td>
                  <td>{u.Email}</td>
                  <td>
                    <span className={`badge ${u.Role.toLowerCase() === "admin" ? "badge-info" : ""}`}>
                      {u.Role}
                    </span>
                  </td>
                  <td>
                    <span className={`badge ${u.KiteConnected ? "badge-ok" : ""}`}>
                      {u.KiteConnected ? "Yes" : "No"}
                    </span>
                  </td>
                  <td>
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      disabled={u.UserID === currentUser.UserID}
                      onClick={() => void handleDeleteUser(u)}
                    >
                      <TrashIcon size={13} />
                      <span>Delete User</span>
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="st-panel">
        <h3 className="page-title" style={{ marginTop: 0, marginBottom: 12, fontSize: "1.02rem" }}>
          <SparklesIcon size={17} />
          <span>Gemini AIOps Incident Copilot</span>
        </h3>
        <div className="row" style={{ marginBottom: 12 }}>
          {QUICK_PROMPTS.map((item) => (
            <button
              key={item.label}
              type="button"
              className="btn btn-sm"
              disabled={diagnosing}
              onClick={() => void runDiagnosis(item.question)}
            >
              <ActivityIcon size={13} />
              <span>{item.label}</span>
            </button>
          ))}
        </div>

        {aiopsError && (
          <div className="st-alert st-alert-err">
            <AlertCircleIcon className="st-alert-icon" />
            <div className="st-alert-content">{aiopsError}</div>
          </div>
        )}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            void runDiagnosis(question);
          }}
        >
          <div className="field">
            <label htmlFor="aiops-question">Incident Question</label>
            <textarea
              id="aiops-question"
              rows={3}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
            />
          </div>
          <button type="submit" className="btn btn-primary" disabled={diagnosing}>
            <ShieldIcon size={15} />
            <span>{diagnosing ? "Diagnosing via Gemini Tools..." : "Diagnose Incident"}</span>
          </button>
        </form>

        {diagnosis && (
          <div style={{ marginTop: 14 }}>
            <div className="row" style={{ marginBottom: 10 }}>
              <span className="muted">Tools called:</span>
              {diagnosis.tools_called.length === 0 ? (
                <span className="badge">None</span>
              ) : (
                diagnosis.tools_called.map((tool, i) => (
                  <span key={`${tool}-${i}`} className="badge badge-ok">
                    {tool}
                  </span>
                ))
              )}
            </div>

            <div className="st-alert st-alert-info">
              <InfoIcon className="st-alert-icon" />
              <div className="st-alert-content">
                <strong>Summary:</strong> {diagnosis.summary}
              </div>
            </div>
            <div className="st-alert st-alert-warn">
              <AlertTriangleIcon className="st-alert-icon" />
              <div className="st-alert-content">
                <strong>Root Cause:</strong> {diagnosis.root_cause}
              </div>
            </div>
            <div className="st-alert">
              <ActivityIcon className="st-alert-icon" />
              <div className="st-alert-content">
                <strong>Evidence:</strong>
                <ul style={{ margin: "6px 0 0 18px", padding: 0 }}>
                  {diagnosis.evidence.map((ev, idx) => (
                    <li key={idx}>{ev}</li>
                  ))}
                </ul>
              </div>
            </div>
            <div className="st-alert st-alert-ok">
              <CheckCircleIcon className="st-alert-icon" />
              <div className="st-alert-content">
                <strong>Recommended Fix:</strong> {diagnosis.recommended_fix}
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
