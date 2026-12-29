import React, { useCallback, useEffect, useState } from "react";
import { AdminUserRow, ApiError, UserProfile, api } from "../api";
import {
  AlertCircleIcon,
  CheckCircleIcon,
  RefreshIcon,
  TrashIcon,
  UserIcon,
} from "./Icons";

interface AdminUsersViewProps {
  currentUser: UserProfile;
}

export const AdminUsersView: React.FC<AdminUsersViewProps> = ({ currentUser }) => {
  const [users, setUsers] = useState<AdminUserRow[]>([]);
  const [loadingUsers, setLoadingUsers] = useState(false);
  const [deletingUserId, setDeletingUserId] = useState<number | null>(null);
  const [userError, setUserError] = useState<string | null>(null);
  const [userNotice, setUserNotice] = useState<string | null>(null);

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
    if (user.UserID === currentUser.UserID) return;
    if (
      !window.confirm(
        `Delete user #${user.UserID} (${user.Username}) and all their saved strategies and trade logs? This cannot be undone.`
      )
    ) {
      return;
    }
    setDeletingUserId(user.UserID);
    setUserError(null);
    setUserNotice(null);
    try {
      await api.deleteUser(user.UserID);
      setUsers((prev) => prev.filter((u) => u.UserID !== user.UserID));
      setUserNotice(`User ${user.UserID} (${user.Username}) deleted.`);
    } catch (err) {
      setUserError(err instanceof ApiError ? err.message : "Error deleting user.");
    } finally {
      setDeletingUserId(null);
    }
  }

  return (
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
            {users.map((u) => {
              const isSelf = u.UserID === currentUser.UserID;
              const isDeleting = deletingUserId === u.UserID;
              return (
                <tr key={u.UserID}>
                  <td className="mono">#{u.UserID}</td>
                  <td>
                    <strong>{u.Username}</strong>
                  </td>
                  <td>{u.Email || "-"}</td>
                  <td>
                    <span
                      className={`badge ${u.Role.toLowerCase() === "admin" ? "badge-info" : ""}`}
                    >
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
                      disabled={isSelf || isDeleting}
                      title={isSelf ? "Cannot delete your own admin account" : undefined}
                      onClick={() => void handleDeleteUser(u)}
                    >
                      <TrashIcon size={13} />
                      <span>{isDeleting ? "Deleting..." : "Delete User"}</span>
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
};
