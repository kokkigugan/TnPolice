import React, { useEffect, useRef, useState } from "react";
import { ShieldCheck, Folder, MessageSquare, BarChart3, FileText, Plus, Lock, LogOut, WifiOff, Bot, Network, Clock, Users } from "lucide-react";
import { apiFetch, getToken, setOnLockedHandler, setToken } from "./api";
import { Lang, tr } from "./i18n";
import { CaseItem, UserInfo } from "./types";
import LockScreen from "./components/LockScreen";
import InventoryTab from "./components/InventoryTab";
import ChatTab from "./components/ChatTab";
import AnalysisTab from "./components/AnalysisTab";
import DocumentsTab from "./components/DocumentsTab";
import AdminConsole from "./components/AdminConsole";
import AgenticTab from "./components/AgenticTab";
import GraphTab from "./components/GraphTab";
import TimelineTab from "./components/TimelineTab";
import TeamSecurityTab from "./components/TeamSecurityTab";

export default function App() {
  const [lang, setLang] = useState<Lang>("en");
  const [user, setUser] = useState<UserInfo | null>(null);
  const [locked, setLocked] = useState(false);
  const [timeoutMin, setTimeoutMin] = useState(30);
  const [authReady, setAuthReady] = useState(false);

  // Login state
  const [loginUser, setLoginUser] = useState("");
  const [loginPass, setLoginPass] = useState("");
  const [loginTotp, setLoginTotp] = useState("");
  const [needTotp, setNeedTotp] = useState(false);
  const [loginErr, setLoginErr] = useState("");

  // IO workspace state
  const [cases, setCases] = useState<CaseItem[]>([]);
  const [activeCaseId, setActiveCaseId] = useState<number | null>(null);
  const [tab, setTab] = useState<"inventory" | "agentic" | "graph" | "timeline" | "chat" | "analysis" | "documents" | "team">("inventory");
  const [preselectDocType, setPreselectDocType] = useState<string | undefined>(undefined);
  const [showNewCase, setShowNewCase] = useState(false);
  const [nc, setNc] = useState({ crime_number: "", incident_date: "", station: "", district: "", description: "" });
  const [caseErr, setCaseErr] = useState("");

  const idleTimerRef = useRef<number | null>(null);

  function resetIdleTimer() {
    if (!user || locked) return;
    if (idleTimerRef.current) window.clearTimeout(idleTimerRef.current);
    idleTimerRef.current = window.setTimeout(() => {
      apiFetch("/api/auth/lock", { method: "POST" }).catch(() => {});
      setLocked(true);
    }, timeoutMin * 60 * 1000);
  }

  useEffect(() => {
    setOnLockedHandler(() => setLocked(true));
    if (getToken()) {
      apiFetch("/api/auth/me")
        .then((res) => {
          setUser(res.user);
          setLocked(!!res.is_locked);
          setTimeoutMin(res.inactivity_timeout_minutes || 30);
          if (res.user.preferred_language === "ta") setLang("ta");
        })
        .catch(() => setToken(""))
        .finally(() => setAuthReady(true));
    } else {
      setAuthReady(true);
    }
  }, []);

  useEffect(() => {
    if (!user || locked) return;
    const events = ["mousedown", "keydown", "scroll", "mousemove"];
    const handler = () => resetIdleTimer();
    events.forEach((ev) => window.addEventListener(ev, handler, { passive: true }));
    resetIdleTimer();
    return () => {
      events.forEach((ev) => window.removeEventListener(ev, handler));
      if (idleTimerRef.current) window.clearTimeout(idleTimerRef.current);
    };
  }, [user, locked, timeoutMin]);

  async function loadCases() {
    const res = await apiFetch("/api/cases");
    const list: CaseItem[] = res.cases || [];
    setCases(list);
    if (!activeCaseId && list.length > 0) setActiveCaseId(list[0].id);
  }

  useEffect(() => {
    if (user && user.role === "IO" && !locked) {
      loadCases().catch(() => {});
    }
  }, [user, locked]);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setLoginErr("");
    try {
      const payload: any = { username: loginUser, password: loginPass };
      if (needTotp || loginTotp.trim()) payload.totp_code = loginTotp.trim();
      const res = await apiFetch("/api/auth/login", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      setToken(res.token);
      setUser(res.user);
      setLocked(false);
      setNeedTotp(false);
      setLoginTotp("");
      setTimeoutMin(res.inactivity_timeout_minutes || 30);
      setLoginPass("");
    } catch (ex: any) {
      if (ex.message === "2FA_REQUIRED") {
        setNeedTotp(true);
        setLoginErr("Enter the 6-digit code from your offline authenticator app.");
      } else {
        setLoginErr(ex.message || "Login failed");
      }
    }
  }

  async function handleLogout() {
    await apiFetch("/api/auth/logout", { method: "POST" }).catch(() => {});
    setToken("");
    setUser(null);
    setLocked(false);
    setCases([]);
    setActiveCaseId(null);
  }

  async function handleLock() {
    await apiFetch("/api/auth/lock", { method: "POST" }).catch(() => {});
    setLocked(true);
  }

  async function handleCreateCase(e: React.FormEvent) {
    e.preventDefault();
    setCaseErr("");
    try {
      const res = await apiFetch("/api/cases", { method: "POST", body: JSON.stringify(nc) });
      setShowNewCase(false);
      setNc({ crime_number: "", incident_date: "", station: "", district: "", description: "" });
      await loadCases();
      setActiveCaseId(res.case.id);
      setTab("inventory");
    } catch (ex: any) {
      setCaseErr(ex.message);
    }
  }

  if (!authReady) return null;

  if (!user) {
    return (
      <div className="modal-backdrop" style={{ background: "radial-gradient(circle at top, #13284a, #070d18)" }}>
        <div className="modal-card" style={{ maxWidth: 420 }}>
          <div className="space-between" style={{ marginBottom: 16 }}>
            <div className="row-flex">
              <div style={{ background: "rgba(56,189,248,0.16)", padding: 10, borderRadius: 10 }}>
                <ShieldCheck size={24} color="#38bdf8" />
              </div>
              <div>
                <h1 style={{ margin: 0, fontSize: 18 }}>{tr(lang, "appTitle")}</h1>
                <div className="muted" style={{ fontSize: 11.5 }}>{tr(lang, "appSubtitle")}</div>
              </div>
            </div>
            <button className="btn-secondary btn-sm" onClick={() => setLang(lang === "en" ? "ta" : "en")}>
              {lang === "en" ? "தமிழ்" : "EN"}
            </button>
          </div>
          {loginErr && <div className="alert alert-err">{loginErr}</div>}
          <form onSubmit={handleLogin}>
            <div style={{ marginBottom: 10 }}>
              <label className="muted" style={{ fontSize: 12 }}>{tr(lang, "username")}</label>
              <input value={loginUser} onChange={(e) => setLoginUser(e.target.value)} autoFocus required style={{ marginTop: 4 }} />
            </div>
            <div style={{ marginBottom: needTotp ? 10 : 16 }}>
              <label className="muted" style={{ fontSize: 12 }}>{tr(lang, "password")}</label>
              <input type="password" value={loginPass} onChange={(e) => setLoginPass(e.target.value)} required style={{ marginTop: 4 }} />
            </div>
            {needTotp && (
              <div style={{ marginBottom: 16 }}>
                <label className="muted" style={{ fontSize: 12 }}>6-Digit Offline 2FA Code (TOTP)</label>
                <input value={loginTotp} onChange={(e) => setLoginTotp(e.target.value)} placeholder="123456" autoFocus required style={{ marginTop: 4 }} />
              </div>
            )}
            <button type="submit" className="btn-primary" style={{ width: "100%", justifyContent: "center", padding: 10 }}>
              {tr(lang, "signIn")}
            </button>
          </form>
          <div className="muted" style={{ fontSize: 11, marginTop: 14, textAlign: "center" }}>
            <WifiOff size={11} style={{ verticalAlign: "middle", marginRight: 4 }} />
            {tr(lang, "offlineBadge")} • Default accounts: <code>io_officer</code> / <code>admin</code>
          </div>
        </div>
      </div>
    );
  }

  if (user.role === "ADMIN") {
    return (
      <>
        <AdminConsole
          lang={lang}
          user={user}
          onToggleLang={() => setLang(lang === "en" ? "ta" : "en")}
          onLock={handleLock}
          onLogout={handleLogout}
        />
        {locked && <LockScreen lang={lang} username={user.username} onUnlocked={() => setLocked(false)} onLogout={handleLogout} />}
      </>
    );
  }

  const activeCase = cases.find((c) => c.id === activeCaseId) || null;

  return (
    <div className="app-shell">
      <div className="sidebar">
        <div className="row-flex">
          <ShieldCheck size={20} color="#38bdf8" />
          <div style={{ fontWeight: 700, fontSize: 14.5 }}>{tr(lang, "appTitle")}</div>
        </div>
        <div className="badge badge-ok" style={{ alignSelf: "flex-start" }}>
          <WifiOff size={11} /> {tr(lang, "offlineBadge")}
        </div>

        <button className="btn-primary" onClick={() => setShowNewCase(true)} style={{ justifyContent: "center" }}>
          <Plus size={14} /> {tr(lang, "newCase")}
        </button>

        <div className="muted" style={{ fontSize: 11.5, textTransform: "uppercase", letterSpacing: "0.05em" }}>
          {tr(lang, "cases")} ({cases.length})
        </div>
        <div style={{ flex: 1, overflowY: "auto" }}>
          {cases.length === 0 && <div className="muted" style={{ fontSize: 12 }}>{tr(lang, "noCases")}</div>}
          {cases.map((c) => (
            <div
              key={c.id}
              className={`case-item ${c.id === activeCaseId ? "active" : ""}`}
              onClick={() => setActiveCaseId(c.id)}
            >
              <div style={{ fontWeight: 600, fontSize: 13 }}>{c.crime_number}</div>
              <div className="muted" style={{ fontSize: 11 }}>{c.station} • {c.district}</div>
              <div className="row-flex" style={{ marginTop: 4, gap: 4 }}>
                <span className="badge badge-muted">{c.status}</span>
                <span className="muted" style={{ fontSize: 10.5 }}>{c.counts.files} files</span>
              </div>
            </div>
          ))}
        </div>

        <div style={{ borderTop: "1px solid var(--border)", paddingTop: 10, fontSize: 12 }}>
          <div style={{ fontWeight: 600 }}>{user.full_name}</div>
          <div className="muted" style={{ fontSize: 11 }}>{user.badge_number} • IO</div>
        </div>
      </div>

      <div className="main-area">
        <div className="topbar">
          <div>
            {activeCase ? (
              <>
                <strong style={{ fontSize: 15 }}>{activeCase.crime_number}</strong>
                <span className="muted" style={{ marginLeft: 10, fontSize: 12 }}>{activeCase.station}, {activeCase.district}</span>
              </>
            ) : (
              <span className="muted">{tr(lang, "selectCasePrompt")}</span>
            )}
          </div>
          <div className="row-flex">
            <button className="btn-secondary btn-sm" onClick={() => setLang(lang === "en" ? "ta" : "en")}>
              {lang === "en" ? "தமிழ்" : "English"}
            </button>
            <button className="btn-secondary btn-sm" onClick={handleLock}>
              <Lock size={13} /> {tr(lang, "lockApp")}
            </button>
            <button className="btn-danger btn-sm" onClick={handleLogout}>
              <LogOut size={13} /> {tr(lang, "signOut")}
            </button>
          </div>
        </div>

        {activeCase && (
          <>
            <div className="tabs" style={{ overflowX: "auto" }}>
              <button className={`tab-btn ${tab === "inventory" ? "active" : ""}`} onClick={() => setTab("inventory")}>
                <Folder size={14} /> {tr(lang, "tabInventory")}
              </button>
              <button className={`tab-btn ${tab === "agentic" ? "active" : ""}`} onClick={() => setTab("agentic")}>
                <Bot size={14} /> Agentic Plan
              </button>
              <button className={`tab-btn ${tab === "graph" ? "active" : ""}`} onClick={() => setTab("graph")}>
                <Network size={14} /> Intel Graph
              </button>
              <button className={`tab-btn ${tab === "timeline" ? "active" : ""}`} onClick={() => setTab("timeline")}>
                <Clock size={14} /> Timeline
              </button>
              <button className={`tab-btn ${tab === "chat" ? "active" : ""}`} onClick={() => setTab("chat")}>
                <MessageSquare size={14} /> {tr(lang, "tabChat")}
              </button>
              <button className={`tab-btn ${tab === "analysis" ? "active" : ""}`} onClick={() => setTab("analysis")}>
                <BarChart3 size={14} /> {tr(lang, "tabAnalysis")}
              </button>
              <button className={`tab-btn ${tab === "documents" ? "active" : ""}`} onClick={() => setTab("documents")}>
                <FileText size={14} /> {tr(lang, "tabDocuments")}
              </button>
              <button className={`tab-btn ${tab === "team" ? "active" : ""}`} onClick={() => setTab("team")}>
                <Users size={14} /> Team &amp; 2FA
              </button>
            </div>
            {tab === "inventory" && <InventoryTab lang={lang} activeCase={activeCase} onCaseUpdated={loadCases} />}
            {tab === "agentic" && <AgenticTab lang={lang} activeCase={activeCase} />}
            {tab === "graph" && <GraphTab activeCase={activeCase} />}
            {tab === "timeline" && <TimelineTab activeCase={activeCase} />}
            {tab === "chat" && (
              <ChatTab
                lang={lang}
                activeCase={activeCase}
                onOpenDocuments={(dt) => {
                  setPreselectDocType(dt);
                  setTab("documents");
                }}
              />
            )}
            {tab === "analysis" && <AnalysisTab lang={lang} activeCase={activeCase} />}
            {tab === "documents" && <DocumentsTab lang={lang} activeCase={activeCase} preselectType={preselectDocType} />}
            {tab === "team" && (
              <TeamSecurityTab
                activeCase={activeCase}
                user={user}
                onTotpChanged={(en) => setUser({ ...user, totp_enabled: en } as any)}
              />
            )}
          </>
        )}

        {!activeCase && (
          <div className="content-scroll" style={{ display: "flex", alignItems: "center", justifyContent: "center" }}>
            <div className="card" style={{ textAlign: "center", maxWidth: 440, padding: 30 }}>
              <ShieldCheck size={36} color="#38bdf8" style={{ marginBottom: 10 }} />
              <h2 style={{ margin: "0 0 8px" }}>{tr(lang, "appTitle")}</h2>
              <p className="muted">{tr(lang, "selectCasePrompt")}</p>
              <button className="btn-primary" onClick={() => setShowNewCase(true)}><Plus size={14} /> {tr(lang, "newCase")}</button>
            </div>
          </div>
        )}
      </div>

      {/* New Case Modal (FR-2.1) */}
      {showNewCase && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <h2 style={{ marginTop: 0 }}>{tr(lang, "newCase")}</h2>
            {caseErr && <div className="alert alert-err">{caseErr}</div>}
            <form onSubmit={handleCreateCase} style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              <input placeholder={tr(lang, "crimeNumber")} value={nc.crime_number} onChange={(e) => setNc({ ...nc, crime_number: e.target.value })} required />
              <input type="date" value={nc.incident_date} onChange={(e) => setNc({ ...nc, incident_date: e.target.value })} />
              <input placeholder={tr(lang, "station")} value={nc.station} onChange={(e) => setNc({ ...nc, station: e.target.value })} required />
              <input placeholder={tr(lang, "district")} value={nc.district} onChange={(e) => setNc({ ...nc, district: e.target.value })} required />
              <textarea rows={3} placeholder={tr(lang, "description")} value={nc.description} onChange={(e) => setNc({ ...nc, description: e.target.value })} required />
              <div className="space-between" style={{ marginTop: 6 }}>
                <button type="button" className="btn-secondary" onClick={() => setShowNewCase(false)}>{tr(lang, "cancel")}</button>
                <button type="submit" className="btn-primary">{tr(lang, "createCase")}</button>
              </div>
            </form>
          </div>
        </div>
      )}

      {locked && <LockScreen lang={lang} username={user.username} onUnlocked={() => setLocked(false)} onLogout={handleLogout} />}
    </div>
  );
}
