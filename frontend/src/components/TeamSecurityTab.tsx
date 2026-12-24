import React, { useEffect, useState } from "react";
import { Users, ShieldCheck, KeyRound, Trash2 } from "lucide-react";
import { apiFetch } from "../api";
import { CaseItem, UserInfo } from "../types";

interface Props {
  activeCase: CaseItem;
  user: UserInfo;
  onTotpChanged: (enabled: boolean) => void;
}

export default function TeamSecurityTab({ activeCase, user, onTotpChanged }: Props) {
  const [team, setTeam] = useState<any>({ my_team_role: "", members: [], available_officers: [] });
  const [addUser, setAddUser] = useState("");
  const [addRole, setAddRole] = useState("CO_IO");
  const [totpEnabled, setTotpEnabled] = useState<boolean>(!!(user as any).totp_enabled);
  const [totpSetup, setTotpSetup] = useState<{ secret: string; otpauth_uri: string } | null>(null);
  const [totpCode, setTotpCode] = useState("");
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  async function loadTeam() {
    const r = await apiFetch(`/api/cases/${activeCase.id}/team`);
    setTeam(r);
  }

  useEffect(() => {
    loadTeam().catch(() => {});
  }, [activeCase.id]);

  return (
    <div className="content-scroll">
      {msg && <div className={`alert alert-${msg.kind === "ok" ? "ok" : "err"}`}>{msg.text}</div>}

      {/* Case-Team Access Control */}
      <div className="card">
        <div className="space-between" style={{ marginBottom: 10 }}>
          <div className="row-flex">
            <Users size={16} color="#38bdf8" />
            <strong>Case-Team Access Control — {activeCase.crime_number}</strong>
          </div>
          <span className="badge badge-info">My Role: {team.my_team_role || "LEAD_IO"}</span>
        </div>
        <div className="muted" style={{ fontSize: 12.5, marginBottom: 10 }}>
          Only officers assigned to this case team can access its evidence, chat, graph, and timeline. Supervisors have read-only access.
        </div>

        {team.my_team_role === "LEAD_IO" && (
          <div className="row-flex" style={{ marginBottom: 12, flexWrap: "nowrap" }}>
            <input
              list="available-officers"
              placeholder="Officer username to add"
              value={addUser}
              onChange={(e) => setAddUser(e.target.value)}
            />
            <datalist id="available-officers">
              {(team.available_officers || []).map((o: any) => (
                <option key={o.username} value={o.username}>{o.full_name} ({o.badge_number})</option>
              ))}
            </datalist>
            <select style={{ width: 220 }} value={addRole} onChange={(e) => setAddRole(e.target.value)}>
              <option value="CO_IO">CO_IO (Read + Write)</option>
              <option value="SUPERVISOR_READ_ONLY">SUPERVISOR (Read-Only)</option>
              <option value="LEAD_IO">LEAD_IO (Full + Team)</option>
            </select>
            <button
              className="btn-primary"
              style={{ whiteSpace: "nowrap" }}
              onClick={async () => {
                try {
                  await apiFetch(`/api/cases/${activeCase.id}/team`, {
                    method: "POST",
                    body: JSON.stringify({ username: addUser, team_role: addRole }),
                  });
                  setAddUser("");
                  setMsg({ kind: "ok", text: "Team member updated." });
                  loadTeam();
                } catch (e: any) {
                  setMsg({ kind: "err", text: e.message });
                }
              }}
            >
              Add / Update
            </button>
          </div>
        )}

        <table>
          <thead><tr><th>Username</th><th>Officer</th><th>Badge</th><th>Team Role</th><th>Action</th></tr></thead>
          <tbody>
            {(team.members || []).map((m: any) => (
              <tr key={m.id}>
                <td className="mono">{m.username}</td>
                <td>{m.full_name}</td>
                <td>{m.badge_number}</td>
                <td><span className="badge badge-info">{m.team_role}</span></td>
                <td>
                  {team.my_team_role === "LEAD_IO" && m.user_id !== user.id && (
                    <button
                      className="btn-danger btn-sm"
                      onClick={async () => {
                        await apiFetch(`/api/cases/${activeCase.id}/team/${m.user_id}`, { method: "DELETE" });
                        loadTeam();
                      }}
                    >
                      <Trash2 size={12} /> Remove
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Offline TOTP 2FA Setup */}
      <div className="card" style={{ maxWidth: 620 }}>
        <div className="space-between" style={{ marginBottom: 8 }}>
          <div className="row-flex">
            <KeyRound size={16} color="#fcd34d" />
            <strong>Offline Two-Factor Authentication (TOTP RFC 6238)</strong>
          </div>
          <span className={`badge ${totpEnabled ? "badge-ok" : "badge-muted"}`}>
            {totpEnabled ? "ENABLED" : "DISABLED"}
          </span>
        </div>
        <div className="muted" style={{ fontSize: 12.5, marginBottom: 12 }}>
          Works 100% offline with any authenticator app (zero SMS or internet required). Secrets are stored Fernet+DPAPI encrypted in PostgreSQL.
        </div>

        {!totpEnabled && !totpSetup && (
          <button
            className="btn-primary"
            onClick={async () => {
              const r = await apiFetch("/api/auth/2fa/setup", { method: "POST" });
              setTotpSetup({ secret: r.secret, otpauth_uri: r.otpauth_uri });
            }}
          >
            <ShieldCheck size={14} /> Setup Offline 2FA
          </button>
        )}

        {totpSetup && (
          <div style={{ background: "#0d1626", padding: 12, borderRadius: 8, marginTop: 8 }}>
            <div style={{ fontSize: 12, marginBottom: 4 }}>Add this Base32 secret to your authenticator app:</div>
            <div className="mono" style={{ fontSize: 14, color: "#7dd3fc", wordBreak: "break-all", marginBottom: 10 }}>
              {totpSetup.secret}
            </div>
            <div className="row-flex" style={{ flexWrap: "nowrap" }}>
              <input placeholder="Enter 6-digit code" value={totpCode} onChange={(e) => setTotpCode(e.target.value)} />
              <button
                className="btn-primary"
                style={{ whiteSpace: "nowrap" }}
                onClick={async () => {
                  try {
                    await apiFetch("/api/auth/2fa/enable", { method: "POST", body: JSON.stringify({ code: totpCode }) });
                    setTotpEnabled(true);
                    setTotpSetup(null);
                    setTotpCode("");
                    onTotpChanged(true);
                    setMsg({ kind: "ok", text: "Offline TOTP 2FA enabled for your account!" });
                  } catch (e: any) {
                    setMsg({ kind: "err", text: e.message });
                  }
                }}
              >
                Verify &amp; Enable
              </button>
            </div>
          </div>
        )}

        {totpEnabled && (
          <div className="row-flex" style={{ flexWrap: "nowrap" }}>
            <input placeholder="Current 6-digit code to disable" value={totpCode} onChange={(e) => setTotpCode(e.target.value)} />
            <button
              className="btn-danger"
              style={{ whiteSpace: "nowrap" }}
              onClick={async () => {
                try {
                  await apiFetch("/api/auth/2fa/disable", { method: "POST", body: JSON.stringify({ code: totpCode }) });
                  setTotpEnabled(false);
                  setTotpCode("");
                  onTotpChanged(false);
                  setMsg({ kind: "ok", text: "Offline TOTP 2FA disabled." });
                } catch (e: any) {
                  setMsg({ kind: "err", text: e.message });
                }
              }}
            >
              Disable 2FA
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
