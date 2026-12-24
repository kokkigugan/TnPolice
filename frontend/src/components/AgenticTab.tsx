import React, { useEffect, useState } from "react";
import { Bot, CheckCircle2, XCircle, AlertTriangle, Play, ShieldCheck, Clock } from "lucide-react";
import { apiFetch } from "../api";
import { Lang } from "../i18n";
import { CaseItem } from "../types";

interface Props {
  lang: Lang;
  activeCase: CaseItem;
}

export default function AgenticTab({ lang, activeCase }: Props) {
  const [objective, setObjective] = useState(
    "Investigate suspected UPI fraud, trace telecom/bank correlations, verify evidence gaps, and find cross-case links."
  );
  const [runs, setRuns] = useState<any[]>([]);
  const [findings, setFindings] = useState<any[]>([]);
  const [activeRunId, setActiveRunId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);

  async function loadRuns() {
    const res = await apiFetch(`/api/cases/${activeCase.id}/investigate/runs`);
    const rList = res.runs || [];
    setRuns(rList);
    setFindings(res.findings || []);
    if (!activeRunId && rList.length > 0) setActiveRunId(rList[0].id);
  }

  useEffect(() => {
    setActiveRunId(null);
    loadRuns().catch(() => {});
  }, [activeCase.id]);

  async function launchRun(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      const res = await apiFetch(`/api/cases/${activeCase.id}/investigate/run`, {
        method: "POST",
        body: JSON.stringify({ objective }),
      });
      setActiveRunId(res.run.id);
      setMsg({ kind: "ok", text: `5-Agent investigation run #${res.run.id} completed in ${res.run.duration_ms} ms with ${res.findings.length} verifiable findings.` });
      await loadRuns();
    } catch (ex: any) {
      setMsg({ kind: "err", text: ex.message });
    } finally {
      setBusy(false);
    }
  }

  async function reviewFinding(id: number, status: string) {
    try {
      await apiFetch(`/api/cases/${activeCase.id}/investigate/findings/${id}/verify`, {
        method: "PATCH",
        body: JSON.stringify({ status, reviewer_note: `Officer marked ${status}` }),
      });
      await loadRuns();
    } catch (ex: any) {
      setMsg({ kind: "err", text: ex.message });
    }
  }

  const activeRun = runs.find((r) => r.id === activeRunId) || runs[0] || null;
  const runFindings = activeRun ? findings.filter((f) => f.run_id === activeRun.id) : [];

  const catColor = (cat: string) => {
    if (cat === "LINK") return "badge-info";
    if (cat === "CONTRADICTION" || cat === "GAP") return "badge-err";
    if (cat === "NEXT_STEP") return "badge-warn";
    return "badge-ok";
  };

  const statusBadge = (s: string) => {
    if (s === "VERIFIED" || s === "APPROVED") return "badge-ok";
    if (s === "DISPUTED" || s === "REJECTED") return "badge-err";
    return "badge-muted";
  };

  return (
    <div className="content-scroll">
      <div className="alert alert-info">
        <Bot size={16} />
        <span>
          <strong>INVESTIGATE-AI Agentic Coordinator:</strong> Enter an objective and the system plans &amp; runs 5 specialized local agents
          (Telecom, Financial, Evidence Verification, Cross-Case Link, Planner). All findings require human IO verification &amp; approval.
        </span>
      </div>

      {msg && <div className={`alert alert-${msg.kind === "ok" ? "ok" : "err"}`}>{msg.text}</div>}

      <div className="card">
        <form onSubmit={launchRun}>
          <label className="muted" style={{ fontSize: 12, display: "block", marginBottom: 6 }}>
            {lang === "ta" ? "விசாரணை இலக்கு (Investigation Objective)" : "Investigation Objective (include a phone number to focus profiling)"}
          </label>
          <div className="row-flex" style={{ flexWrap: "nowrap" }}>
            <input value={objective} onChange={(e) => setObjective(e.target.value)} required />
            <button type="submit" className="btn-primary" disabled={busy} style={{ whiteSpace: "nowrap" }}>
              <Play size={14} /> {busy ? "Running Agents…" : "Launch 5-Agent Run"}
            </button>
          </div>
        </form>
      </div>

      {activeRun && (
        <>
          {/* Agent Execution Trace */}
          <div className="card">
            <div className="space-between" style={{ marginBottom: 8 }}>
              <div className="row-flex">
                <strong>Execution Trace — Run #{activeRun.id}</strong>
                <span className="badge badge-ok">{activeRun.status}</span>
                <span className="muted mono"><Clock size={11} style={{ verticalAlign: "middle" }} /> {activeRun.duration_ms} ms</span>
              </div>
              {runs.length > 1 && (
                <select style={{ width: 220 }} value={activeRun.id} onChange={(e) => setActiveRunId(Number(e.target.value))}>
                  {runs.map((r) => (
                    <option key={r.id} value={r.id}>Run #{r.id} ({r.duration_ms}ms)</option>
                  ))}
                </select>
              )}
            </div>
            <pre style={{ whiteSpace: "pre-wrap", fontSize: 12.2, background: "#0d1626", padding: 10, borderRadius: 8, margin: "0 0 12px" }}>
              {activeRun.consolidated_brief}
            </pre>
            <table>
              <thead><tr><th>#</th><th>Specialized Agent</th><th>Tool Invoked</th><th>Duration</th><th>Summary</th><th>Status</th></tr></thead>
              <tbody>
                {(activeRun.trace || []).map((t: any, idx: number) => (
                  <tr key={idx}>
                    <td>{idx + 1}</td>
                    <td><strong>{t.agent}</strong></td>
                    <td className="mono" style={{ fontSize: 11 }}>{t.tool}</td>
                    <td className="mono">{t.duration_ms} ms</td>
                    <td style={{ fontSize: 12 }}>{t.output_summary}</td>
                    <td><span className="badge badge-ok">{t.status}</span></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {/* Evidence-First Findings & Human Approval Queue */}
          <div className="card">
            <div className="row-flex" style={{ marginBottom: 10 }}>
              <ShieldCheck size={16} color="#38bdf8" />
              <strong>Evidence-First Findings &amp; Human-Approval Queue ({runFindings.length})</strong>
            </div>
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {runFindings.map((f) => (
                <div key={f.id} style={{ background: "#0e192b", border: "1px solid var(--border-strong)", borderRadius: 9, padding: 12 }}>
                  <div className="space-between" style={{ marginBottom: 6 }}>
                    <div className="row-flex">
                      <span className={`badge ${catColor(f.category)}`}>{f.category}</span>
                      <span className="badge badge-muted">{f.agent_name}</span>
                      <span className="badge badge-info">Confidence: {f.confidence}</span>
                      <span className={`badge ${statusBadge(f.verification_status)}`}>{f.verification_status}</span>
                    </div>
                    <div className="row-flex">
                      {f.category === "NEXT_STEP" ? (
                        <>
                          <button className="btn-secondary btn-sm" onClick={() => reviewFinding(f.id, "APPROVED")}><CheckCircle2 size={12} color="#86efac" /> Approve</button>
                          <button className="btn-secondary btn-sm" onClick={() => reviewFinding(f.id, "REJECTED")}><XCircle size={12} color="#fca5a5" /> Reject</button>
                        </>
                      ) : (
                        <>
                          <button className="btn-secondary btn-sm" onClick={() => reviewFinding(f.id, "VERIFIED")}><CheckCircle2 size={12} color="#86efac" /> Verify</button>
                          <button className="btn-secondary btn-sm" onClick={() => reviewFinding(f.id, "DISPUTED")}><AlertTriangle size={12} color="#fde68a" /> Dispute</button>
                        </>
                      )}
                    </div>
                  </div>
                  <div style={{ fontWeight: 600, marginBottom: 3 }}>{f.title}</div>
                  <div className="muted" style={{ fontSize: 12.5 }}>{f.detail}</div>
                  {f.contradictory_or_missing && (
                    <div style={{ color: "#fde68a", fontSize: 11.5, marginTop: 5 }}>
                      ⚠ Missing / Contradictory check: {f.contradictory_or_missing}
                    </div>
                  )}
                  {(f.citations || []).length > 0 && (
                    <div className="row-flex" style={{ marginTop: 6, gap: 4 }}>
                      {f.citations.slice(0, 6).map((c: string, ci: number) => (
                        <span key={ci} className="badge badge-info mono" style={{ fontSize: 10 }}>{c}</span>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
