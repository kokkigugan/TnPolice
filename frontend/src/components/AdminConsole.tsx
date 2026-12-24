import React, { useEffect, useState } from "react";
import { Shield, Users, ScrollText, EyeOff, Cpu, Settings, Download, Lock, LogOut } from "lucide-react";
import { apiFetch, downloadWithAuth } from "../api";
import { Lang, tr } from "../i18n";
import { UserInfo } from "../types";

interface Props {
  lang: Lang;
  user: UserInfo;
  onToggleLang: () => void;
  onLock: () => void;
  onLogout: () => void;
}

export default function AdminConsole({ lang, user, onToggleLang, onLock, onLogout }: Props) {
  const [tab, setTab] = useState<"users" | "audit" | "anon" | "models" | "settings" | "db">("users");
  const [users, setUsers] = useState<any[]>([]);
  const [audit, setAudit] = useState<any[]>([]);
  const [chainRes, setChainRes] = useState<any>(null);
  const [dbHealth, setDbHealth] = useState<any>(null);
  const [casesSummary, setCasesSummary] = useState<any>({ cases: [], exports: [] });
  const [modelsData, setModelsData] = useState<any>({ models: [], min_hardware_spec: {} });
  const [settings, setSettings] = useState<any>({});
  const [anonPreview, setAnonPreview] = useState<any>(null);
  const [msg, setMsg] = useState<string>("");

  // Create user form
  const [nu, setNu] = useState({ username: "", full_name: "", badge_number: "", role: "IO", password: "" });
  // Install model form
  const [nm, setNm] = useState({ model_name: "qwen3:4b", version: "", licence: "Apache-2.0", notes: "" });

  async function refresh() {
    if (tab === "users") {
      const r = await apiFetch("/api/admin/users");
      setUsers(r.users || []);
    } else if (tab === "audit") {
      const r = await apiFetch("/api/admin/audit-log?limit=250");
      setAudit(r.entries || []);
    } else if (tab === "anon") {
      const r = await apiFetch("/api/admin/cases-summary");
      setCasesSummary(r);
    } else if (tab === "models") {
      const r = await apiFetch("/api/admin/models");
      setModelsData(r);
    } else if (tab === "settings") {
      const r = await apiFetch("/api/admin/settings");
      setSettings(r.settings || {});
    } else if (tab === "db") {
      const r = await apiFetch("/api/admin/db-health");
      setDbHealth(r);
    }
  }

  useEffect(() => {
    setMsg("");
    refresh().catch((e) => setMsg(e.message));
  }, [tab]);

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100vh" }}>
      <div className="topbar">
        <div className="row-flex">
          <Shield size={20} color="#fcd34d" />
          <div>
            <div style={{ fontWeight: 700 }}>{tr(lang, "adminTitle")}</div>
            <div className="muted" style={{ fontSize: 11 }}>{user.full_name} • Admin cannot chat, parse files, or generate docs (FR-1.3)</div>
          </div>
        </div>
        <div className="row-flex">
          <button className="btn-secondary btn-sm" onClick={onToggleLang}>{lang === "en" ? "தமிழ்" : "English"}</button>
          <button className="btn-secondary btn-sm" onClick={onLock}><Lock size={13} /> {tr(lang, "lockApp")}</button>
          <button className="btn-danger btn-sm" onClick={onLogout}><LogOut size={13} /> {tr(lang, "signOut")}</button>
        </div>
      </div>

      <div className="tabs">
        <button className={`tab-btn ${tab === "users" ? "active" : ""}`} onClick={() => setTab("users")}><Users size={14} /> {tr(lang, "adminUsers")}</button>
        <button className={`tab-btn ${tab === "audit" ? "active" : ""}`} onClick={() => setTab("audit")}><ScrollText size={14} /> {tr(lang, "adminAudit")}</button>
        <button className={`tab-btn ${tab === "anon" ? "active" : ""}`} onClick={() => setTab("anon")}><EyeOff size={14} /> {tr(lang, "adminAnonymise")}</button>
        <button className={`tab-btn ${tab === "models" ? "active" : ""}`} onClick={() => setTab("models")}><Cpu size={14} /> {tr(lang, "adminModels")}</button>
        <button className={`tab-btn ${tab === "settings" ? "active" : ""}`} onClick={() => setTab("settings")}><Settings size={14} /> {tr(lang, "adminSettings")}</button>
        <button className={`tab-btn ${tab === "db" ? "active" : ""}`} onClick={() => setTab("db")}><Shield size={14} /> DB Security &amp; Backups</button>
      </div>

      <div className="content-scroll">
        {msg && <div className="alert alert-info">{msg}</div>}

        {tab === "users" && (
          <>
            <div className="card">
              <div style={{ fontWeight: 600, marginBottom: 8 }}>Create User Account</div>
              <div className="grid-3" style={{ marginBottom: 8 }}>
                <input placeholder="Username" value={nu.username} onChange={(e) => setNu({ ...nu, username: e.target.value })} />
                <input placeholder="Full Name" value={nu.full_name} onChange={(e) => setNu({ ...nu, full_name: e.target.value })} />
                <input placeholder="Badge No." value={nu.badge_number} onChange={(e) => setNu({ ...nu, badge_number: e.target.value })} />
                <select value={nu.role} onChange={(e) => setNu({ ...nu, role: e.target.value })}>
                  <option value="IO">Investigating Officer (IO)</option>
                  <option value="ADMIN">Administrator</option>
                </select>
                <input type="password" placeholder="Password (min 6 chars)" value={nu.password} onChange={(e) => setNu({ ...nu, password: e.target.value })} />
                <button className="btn-primary" onClick={async () => {
                  try {
                    await apiFetch("/api/admin/users", { method: "POST", body: JSON.stringify(nu) });
                    setNu({ username: "", full_name: "", badge_number: "", role: "IO", password: "" });
                    setMsg("User created.");
                    refresh();
                  } catch (e: any) { setMsg(e.message); }
                }}>Create Account</button>
              </div>
            </div>
            <div className="card">
              <table>
                <thead><tr><th>Username</th><th>Full Name</th><th>Badge</th><th>Role</th><th>Active</th><th>Toggle</th></tr></thead>
                <tbody>
                  {users.map((u) => (
                    <tr key={u.id}>
                      <td className="mono">{u.username}</td>
                      <td>{u.full_name}</td>
                      <td>{u.badge_number}</td>
                      <td><span className={`badge ${u.role === "ADMIN" ? "badge-warn" : "badge-info"}`}>{u.role}</span></td>
                      <td>{u.is_active ? "Yes" : "Disabled"}</td>
                      <td>
                        <button className="btn-secondary btn-sm" onClick={async () => {
                          await apiFetch(`/api/admin/users/${u.id}`, { method: "PATCH", body: JSON.stringify({ is_active: !u.is_active }) });
                          refresh();
                        }}>{u.is_active ? "Disable" : "Enable"}</button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}

        {tab === "audit" && (
          <div className="card">
            <div className="space-between" style={{ marginBottom: 10 }}>
              <div>
                <strong>Append-Only Audit Trail ({audit.length})</strong>
                <div className="muted" style={{ fontSize: 11.5 }}>Protected by PostgreSQL triggers — editing or deleting log entries is forbidden (FR-13.2).</div>
              </div>
              <div className="row-flex">
                <button className="btn-gold btn-sm" onClick={async () => {
                  const r = await apiFetch("/api/admin/audit-log/verify-chain");
                  setChainRes(r);
                  setMsg(r.valid ? `Audit hash chain VERIFIED (${r.chained_rows_verified} chained rows intact).` : `WARNING: Hash chain broken!`);
                }}>Verify Hash Chain</button>
                <button className="btn-secondary btn-sm" onClick={() => downloadWithAuth("/api/admin/audit-log/export?fmt=csv", "audit_log.csv")}><Download size={12} /> {tr(lang, "exportCsv")}</button>
                <button className="btn-secondary btn-sm" onClick={() => downloadWithAuth("/api/admin/audit-log/export?fmt=json", "audit_log.json")}><Download size={12} /> {tr(lang, "exportJson")}</button>
              </div>
            </div>
            {chainRes && (
              <div className={`alert ${chainRes.valid ? "alert-ok" : "alert-err"}`}>
                <strong>Chain Integrity: {chainRes.valid ? "VALID" : "BROKEN"}</strong> — Verified {chainRes.chained_rows_verified} chained rows (legacy pre-chain: {chainRes.legacy_pre_chain_rows}). Latest SHA-256: <span className="mono">{chainRes.latest_hash.slice(0, 18)}…</span>
              </div>
            )}
            <div style={{ overflowX: "auto" }}>
              <table>
                <thead><tr><th>Time</th><th>User</th><th>Computer</th><th>Action</th><th>Case</th><th>Source Ref</th><th>Model Ver</th></tr></thead>
                <tbody>
                  {audit.map((a) => (
                    <tr key={a.id}>
                      <td className="mono">{new Date(a.created_at).toLocaleString()}</td>
                      <td>{a.username} ({a.user_role})</td>
                      <td className="mono">{a.computer_name}</td>
                      <td><span className="badge badge-info">{a.action}</span></td>
                      <td>{a.case_number || "—"}</td>
                      <td className="mono">{a.source_file_ref || "—"}</td>
                      <td className="mono">{a.model_version || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {tab === "anon" && (
          <>
            <div className="card">
              <div style={{ fontWeight: 600, marginBottom: 6 }}>Anonymise Case Data for Development Team (FR-15.6)</div>
              <div className="muted" style={{ marginBottom: 10, fontSize: 12.5 }}>
                All personal identifiers (names, phones, IMEIs, IMSIs, bank accounts, Aadhaar/PAN, addresses, IPs, emails) are redacted into tokens before export.
              </div>
              <table>
                <thead><tr><th>Crime No.</th><th>Status</th><th>Actions</th></tr></thead>
                <tbody>
                  {(casesSummary.cases || []).map((c: any) => (
                    <tr key={c.id}>
                      <td><strong>{c.crime_number}</strong></td>
                      <td>{c.status}</td>
                      <td>
                        <div className="row-flex">
                          <button className="btn-secondary btn-sm" onClick={async () => {
                            const r = await apiFetch(`/api/admin/anonymise/${c.id}/preview`);
                            setAnonPreview(r);
                          }}>Preview Redaction</button>
                          <button className="btn-gold btn-sm" onClick={async () => {
                            const r = await apiFetch(`/api/admin/anonymise/${c.id}/export`, { method: "POST" });
                            setMsg(`Anonymised export created (SHA-256: ${r.sha256.slice(0, 16)}…)`);
                            refresh();
                          }}>Export Anonymised JSON</button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {anonPreview && (
              <div className="card">
                <strong>Redaction Preview</strong>
                <pre className="mono" style={{ whiteSpace: "pre-wrap", background: "#0d1626", padding: 10, borderRadius: 8, marginTop: 8 }}>
                  {JSON.stringify(anonPreview, null, 2)}
                </pre>
              </div>
            )}
            {(casesSummary.exports || []).length > 0 && (
              <div className="card">
                <strong>Previous Anonymised Exports</strong>
                <table>
                  <thead><tr><th>ID</th><th>Case ID</th><th>Exported By</th><th>SHA-256</th><th>Download</th></tr></thead>
                  <tbody>
                    {casesSummary.exports.map((e: any) => (
                      <tr key={e.id}>
                        <td>#{e.id}</td><td>{e.case_id}</td><td>{e.exported_by}</td><td className="mono">{e.export_sha256.slice(0, 16)}…</td>
                        <td><button className="btn-secondary btn-sm" onClick={() => downloadWithAuth(`/api/admin/anonymise/exports/${e.id}/download`, `anonymised_${e.id}.json`)}><Download size={11} /> JSON</button></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </>
        )}

        {tab === "models" && (
          <>
            <div className="card">
              <strong>Register Offline Model Update (FR-15.1, FR-15.9)</strong>
              <div className="grid-2" style={{ marginTop: 8, marginBottom: 8 }}>
                <input placeholder="Local Ollama model name (no cloud models)" value={nm.model_name} onChange={(e) => setNm({ ...nm, model_name: e.target.value })} />
                <input placeholder="Release version (e.g. qwen3:4b-local-v1.1.0)" value={nm.version} onChange={(e) => setNm({ ...nm, version: e.target.value })} />
                <input placeholder="Licence (e.g. Apache-2.0)" value={nm.licence} onChange={(e) => setNm({ ...nm, licence: e.target.value })} />
                <input placeholder="Notes" value={nm.notes} onChange={(e) => setNm({ ...nm, notes: e.target.value })} />
              </div>
              <button className="btn-primary btn-sm" onClick={async () => {
                try {
                  await apiFetch("/api/admin/models/install", { method: "POST", body: JSON.stringify(nm) });
                  setMsg("Local model release registered and activated.");
                  setNm({ ...nm, version: "", notes: "" });
                  refresh();
                } catch (e: any) { setMsg(e.message); }
              }}>Install &amp; Activate Update</button>
            </div>
            <div className="card">
              <strong>Installed Local Models</strong>
              <table>
                <thead><tr><th>Model</th><th>Version</th><th>Licence</th><th>SHA-256</th><th>Active</th></tr></thead>
                <tbody>
                  {(modelsData.models || []).map((m: any) => (
                    <tr key={m.id}>
                      <td className="mono">{m.model_name}</td>
                      <td className="mono">{m.version}</td>
                      <td>{m.licence}</td>
                      <td className="mono">{m.sha256_hash.slice(0, 16)}…</td>
                      <td>{m.is_active ? <span className="badge badge-ok">ACTIVE</span> : <span className="badge badge-muted">Archived</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <div className="muted" style={{ fontSize: 12, marginTop: 10 }}>
                Minimum Hardware Spec (FR-15.12): {JSON.stringify(modelsData.min_hardware_spec)}
              </div>
            </div>
          </>
        )}

        {tab === "settings" && (
          <div className="card" style={{ maxWidth: 520 }}>
            <strong>Security &amp; Threshold Settings</strong>
            <div style={{ marginTop: 10, display: "flex", flexDirection: "column", gap: 10 }}>
              <div>
                <label className="muted" style={{ fontSize: 12 }}>Inactivity Lock Timeout (minutes, default 30 — FR-1.4)</label>
                <input type="number" min={1} max={480} value={settings.inactivity_timeout_minutes || 30} onChange={(e) => setSettings({ ...settings, inactivity_timeout_minutes: e.target.value })} />
              </div>
              <div>
                <label className="muted" style={{ fontSize: 12 }}>OCR Confidence Review Threshold (%, FR-6.4)</label>
                <input type="number" min={0} max={100} value={settings.ocr_confidence_threshold || 70} onChange={(e) => setSettings({ ...settings, ocr_confidence_threshold: e.target.value })} />
              </div>
              <div>
                <label className="muted" style={{ fontSize: 12 }}>Call-to-Bank Correlation Window (minutes, FR-8.3)</label>
                <input type="number" min={1} max={1440} value={settings.call_bank_window_minutes || 60} onChange={(e) => setSettings({ ...settings, call_bank_window_minutes: e.target.value })} />
              </div>
              <button className="btn-primary" onClick={async () => {
                await apiFetch("/api/admin/settings", {
                  method: "PATCH",
                  body: JSON.stringify({
                    inactivity_timeout_minutes: Number(settings.inactivity_timeout_minutes),
                    ocr_confidence_threshold: Number(settings.ocr_confidence_threshold),
                    call_bank_window_minutes: Number(settings.call_bank_window_minutes),
                  }),
                });
                setMsg("Settings saved.");
              }}>{tr(lang, "save")}</button>
            </div>
          </div>
        )}

        {tab === "db" && dbHealth && (
          <>
            <div className="card">
              <div className="space-between" style={{ marginBottom: 10 }}>
                <strong>PostgreSQL Security &amp; Health</strong>
                <button className="btn-gold btn-sm" onClick={async () => {
                  try {
                    const r = await apiFetch("/api/admin/db-backup", { method: "POST" });
                    setMsg(`Encrypted backup saved: ${r.file_name} (SHA-256: ${r.sha256.slice(0, 16)}…)`);
                    refresh();
                  } catch (e: any) { setMsg(e.message); }
                }}>Create Encrypted Backup</button>
              </div>
              <div className="grid-3" style={{ marginBottom: 12 }}>
                <div className="stat-card"><div className="stat-label">Engine</div><div style={{ fontWeight: 600 }}>{dbHealth.postgres_version}</div></div>
                <div className="stat-card"><div className="stat-label">Database Size</div><div className="stat-val">{dbHealth.database_size}</div></div>
                <div className="stat-card"><div className="stat-label">Audit Triggers Active</div><div className="stat-val" style={{ color: "#86efac" }}>{dbHealth.audit_triggers_active}</div></div>
              </div>
              <div className="muted" style={{ fontSize: 12, marginBottom: 10 }}>Encryption: {dbHealth.encryption_at_rest}</div>
              <table>
                <thead><tr><th>Table</th><th>Row Count</th></tr></thead>
                <tbody>
                  {Object.entries(dbHealth.table_counts || {}).map(([k, v]: any) => (
                    <tr key={k}><td className="mono">{k}</td><td>{v}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="card">
              <strong>Encrypted Local Backups (.sql.enc)</strong>
              <table>
                <thead><tr><th>Backup File</th><th>Size (KB)</th></tr></thead>
                <tbody>
                  {(dbHealth.encrypted_backups || []).length === 0 && (
                    <tr><td colSpan={2} className="muted">No encrypted backups created yet. Click "Create Encrypted Backup" above.</td></tr>
                  )}
                  {(dbHealth.encrypted_backups || []).map((b: any) => (
                    <tr key={b.name}><td className="mono">{b.name}</td><td>{b.size_kb} KB</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
