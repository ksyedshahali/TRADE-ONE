import React, { useCallback, useEffect, useState } from "react";
import { AdminUserRow, AiOpsDiagnosis, ApiError, UserProfile, api } from "../api";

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
      setUserError(err instanceof ApiError ? err.message : "Could not load registered users.");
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
    return <div className="alert alert-error">Administrator role required.</div>;
  }

  async function handleDeleteUser(user: AdminUserRow) {
    setUserError(null);
    try {
      await api.deleteUser(user.UserID);
      setUsers((prev) => prev.filter((u) => u.UserID !== user.UserID));
    } catch (err) {
      setUserError(err instanceof ApiError ? err.message : "Failed to delete user.");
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
    <div className="grid-2">
      <div className="card">
        <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
          <h3 style={{ margin: 0 }}>Registered Users ({users.length})</h3>
          <button
            type="button"
            className="btn btn-sm"
            disabled={loadingUsers}
            onClick={() => void loadUsers()}
          >
            {loadingUsers ? "Loading..." : "Refresh"}
          </button>
        </div>

        {userError && <div className="alert alert-error">{userError}</div>}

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
                  <td>{u.UserID}</td>
                  <td>{u.Username}</td>
                  <td>{u.Email}</td>
                  <td>
                    <span
                      className={`badge ${
                        u.Role.toLowerCase() === "admin" ? "badge-ok" : ""
                      }`}
                    >
                      {u.Role}
                    </span>
                  </td>
                  <td>{u.KiteConnected ? "Yes" : "No"}</td>
                  <td>
                    <button
                      type="button"
                      className="btn btn-danger btn-sm"
                      disabled={u.UserID === currentUser.UserID}
                      onClick={() => void handleDeleteUser(u)}
                    >
                      Delete User
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card">
        <h3 style={{ marginTop: 0 }}>Gemini AIOps Incident Copilot</h3>
        <div className="row" style={{ marginBottom: 12 }}>
          {QUICK_PROMPTS.map((item) => (
            <button
              key={item.label}
              type="button"
              className="btn btn-sm"
              disabled={diagnosing}
              onClick={() => void runDiagnosis(item.question)}
            >
              {item.label}
            </button>
          ))}
        </div>

        {aiopsError && <div className="alert alert-error">{aiopsError}</div>}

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
            {diagnosing ? "Diagnosing via Gemini Tools..." : "Diagnose Incident"}
          </button>
        </form>

        {diagnosis && (
          <div style={{ marginTop: 14 }}>
            <div className="row" style={{ marginBottom: 8 }}>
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

            <div className="alert">
              <strong>Summary:</strong> {diagnosis.summary}
            </div>
            <div className="alert alert-warn">
              <strong>Root Cause:</strong> {diagnosis.root_cause}
            </div>
            <div className="alert">
              <strong>Evidence:</strong>
              <ul style={{ margin: "6px 0 0 18px", padding: 0 }}>
                {diagnosis.evidence.map((ev, idx) => (
                  <li key={idx}>{ev}</li>
                ))}
              </ul>
            </div>
            <div className="alert alert-ok">
              <strong>Recommended Fix:</strong> {diagnosis.recommended_fix}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
