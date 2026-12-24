import React, { useState } from "react";
import { Lock } from "lucide-react";
import { apiFetch } from "../api";
import { Lang, tr } from "../i18n";

interface Props {
  lang: Lang;
  username: string;
  onUnlocked: () => void;
  onLogout: () => void;
}

export default function LockScreen({ lang, username, onUnlocked, onLogout }: Props) {
  const [password, setPassword] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  async function handleUnlock(e: React.FormEvent) {
    e.preventDefault();
    setErr("");
    setBusy(true);
    try {
      await apiFetch("/api/auth/unlock", {
        method: "POST",
        body: JSON.stringify({ password }),
      });
      setPassword("");
      onUnlocked();
    } catch (ex: any) {
      setErr(ex.message || "Incorrect password");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="modal-backdrop">
      <div className="modal-card">
        <div className="row-flex" style={{ marginBottom: 12 }}>
          <div style={{ background: "rgba(245,158,11,0.18)", padding: 10, borderRadius: 10 }}>
            <Lock size={22} color="#fcd34d" />
          </div>
          <div>
            <h2 style={{ margin: 0, fontSize: 18 }}>{tr(lang, "unlockTitle")}</h2>
            <div className="muted" style={{ fontSize: 12 }}>{username}</div>
          </div>
        </div>
        <p className="muted" style={{ marginTop: 0, fontSize: 13 }}>{tr(lang, "unlockSubtitle")}</p>
        {err && <div className="alert alert-err">{err}</div>}
        <form onSubmit={handleUnlock}>
          <label className="muted" style={{ fontSize: 12 }}>{tr(lang, "password")}</label>
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoFocus
            required
            style={{ marginTop: 5, marginBottom: 14 }}
          />
          <div className="space-between">
            <button type="button" className="btn-secondary" onClick={onLogout}>
              {tr(lang, "signOut")}
            </button>
            <button type="submit" className="btn-primary" disabled={busy}>
              <Lock size={14} /> {tr(lang, "unlockBtn")}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
