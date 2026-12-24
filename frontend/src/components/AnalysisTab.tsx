import React, { useEffect, useState } from "react";
import { AlertTriangle, Link2, Search, Activity } from "lucide-react";
import { apiFetch } from "../api";
import { Lang, tr } from "../i18n";
import { CaseItem } from "../types";

interface Props {
  lang: Lang;
  activeCase: CaseItem;
}

export default function AnalysisTab({ lang, activeCase }: Props) {
  const [overview, setOverview] = useState<any>(null);
  const [profileNum, setProfileNum] = useState("");
  const [profileRes, setProfileRes] = useState<any>(null);
  const [startHour, setStartHour] = useState(2);
  const [endHour, setEndHour] = useState(4);
  const [freqRes, setFreqRes] = useState<any>(null);
  const [corrWindow, setCorrWindow] = useState(60);
  const [corrRes, setCorrRes] = useState<any>(null);

  async function loadOverview() {
    const res = await apiFetch(`/api/cases/${activeCase.id}/analysis/overview`);
    setOverview(res);
    setFreqRes(res.frequency);
    setCorrRes(res.correlation);
  }

  useEffect(() => {
    setProfileRes(null);
    loadOverview().catch(() => {});
  }, [activeCase.id]);

  async function lookupProfile(e: React.FormEvent) {
    e.preventDefault();
    if (!profileNum.trim()) return;
    const res = await apiFetch(`/api/cases/${activeCase.id}/analysis/profile?number=${encodeURIComponent(profileNum.trim())}`);
    setProfileRes(res);
  }

  async function runWindowFreq() {
    const res = await apiFetch(`/api/cases/${activeCase.id}/analysis/frequency?start_hour=${startHour}&end_hour=${endHour}`);
    setFreqRes(res);
  }

  async function runCorrelation() {
    const res = await apiFetch(`/api/cases/${activeCase.id}/analysis/correlation?window_minutes=${corrWindow}`);
    setCorrRes(res);
  }

  const pats = overview?.patterns;
  const counts = overview?.summary?.record_counts || {};
  const links = overview?.cross_case_links || [];

  return (
    <div className="content-scroll">
      <div className="alert alert-warn">
        <AlertTriangle size={16} />
        <span>{tr(lang, "indicatorNotice")}</span>
      </div>

      {/* Record Counts */}
      <div className="grid-4" style={{ marginBottom: 14 }}>
        <div className="stat-card"><div className="stat-label">CDR Rows</div><div className="stat-val">{counts.cdr || 0}</div></div>
        <div className="stat-card"><div className="stat-label">IPDR Sessions</div><div className="stat-val">{counts.ipdr || 0}</div></div>
        <div className="stat-card"><div className="stat-label">CAF Records</div><div className="stat-val">{counts.caf || 0}</div></div>
        <div className="stat-card"><div className="stat-label">Bank Transactions</div><div className="stat-val">{counts.bank_transactions || 0}</div></div>
      </div>

      {/* Suspect / Number Profile (FR-8.1) */}
      <div className="card">
        <div style={{ fontWeight: 600, marginBottom: 8 }}>Suspect / Number Profile (FR-8.1)</div>
        <form onSubmit={lookupProfile} className="row-flex" style={{ flexWrap: "nowrap", marginBottom: 10 }}>
          <input value={profileNum} onChange={(e) => setProfileNum(e.target.value)} placeholder="Enter phone number (e.g. 9876543210)" />
          <button className="btn-primary" type="submit" style={{ whiteSpace: "nowrap" }}><Search size={14} /> Profile</button>
        </form>
        {profileRes && (
          !profileRes.found ? (
            <div className="muted">No records found for {profileRes.number} in this case.</div>
          ) : (
            <div className="grid-2">
              <div className="stat-card">
                <div className="stat-label">CDR Activity</div>
                <div>Total: <strong>{profileRes.cdr_summary.total_calls}</strong> (In: {profileRes.cdr_summary.incoming}, Out: {profileRes.cdr_summary.outgoing})</div>
                <div className="muted" style={{ fontSize: 11.5 }}>IMEIs: {(profileRes.cdr_summary.imeis || []).join(", ") || "—"}</div>
                <div className="muted" style={{ fontSize: 11.5 }}>Top Towers: {(profileRes.cdr_summary.top_towers || []).map((t: any) => `${t.location} (${t.count})`).join(", ") || "—"}</div>
              </div>
              <div className="stat-card">
                <div className="stat-label">CAF / IPDR / Bank</div>
                {profileRes.caf_details?.[0] ? (
                  <div><strong>{profileRes.caf_details[0].subscriber_name}</strong> ({profileRes.caf_details[0].operator}) — {profileRes.caf_details[0].address}</div>
                ) : <div className="muted">No CAF record</div>}
                <div style={{ fontSize: 12, marginTop: 4 }}>IPDR Sessions: {profileRes.ipdr_summary.total_sessions} | Bank Links: {profileRes.bank_links.count} (Cr ₹{profileRes.bank_links.total_credit} / Dr ₹{profileRes.bank_links.total_debit})</div>
              </div>
            </div>
          )
        )}
      </div>

      {/* Cross-Case Common Data (FR-2.4) */}
      <div className="card">
        <div className="row-flex" style={{ marginBottom: 8 }}>
          <Link2 size={16} color="#38bdf8" />
          <strong>Cross-Case Links ({links.length}) — FR-2.4</strong>
        </div>
        {links.length === 0 ? (
          <div className="muted">No shared phone numbers, IMEIs, bank accounts, names, or IPs found across your other cases yet.</div>
        ) : (
          <table>
            <thead><tr><th>Type</th><th>Shared Value</th><th>Active Source</th><th>Linked Case</th><th>Linked Source</th></tr></thead>
            <tbody>
              {links.map((l: any, i: number) => (
                <tr key={i}>
                  <td><span className="badge badge-info">{l.entity_type}</span></td>
                  <td className="mono">{l.value}</td>
                  <td>{l.active_source}</td>
                  <td><strong>{l.linked_case_number}</strong></td>
                  <td>{l.linked_source}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {/* Pattern Indicators (FR-8.4, FR-8.5, FR-8.6) */}
      {pats && (
        <div className="card">
          <div className="row-flex" style={{ marginBottom: 8 }}>
            <Activity size={16} color="#f59e0b" />
            <strong>Pattern Detection Indicators (Verify — Not Conclusions of Guilt)</strong>
          </div>
          <div className="grid-3" style={{ marginBottom: 10 }}>
            <div className="stat-card"><div className="stat-label">Call Forwarding</div><div className="stat-val">{pats.call_forwarding.length}</div></div>
            <div className="stat-card"><div className="stat-label">Night Calls (00–05h)</div><div className="stat-val">{pats.night_time_activity.total_night_calls}</div></div>
            <div className="stat-card"><div className="stat-label">Activity Spike Days</div><div className="stat-val">{pats.activity_spikes.length}</div></div>
          </div>
          <div className="grid-2">
            <div>
              <div style={{ fontWeight: 600, fontSize: 12.5, marginBottom: 5 }}>Rapid Credit → Debit ({pats.rapid_credit_then_debit.length})</div>
              {pats.rapid_credit_then_debit.slice(0, 6).map((r: any, i: number) => (
                <div key={i} className="muted" style={{ fontSize: 12, marginBottom: 4 }}>
                  • Cr ₹{r.credit_amount} → Dr ₹{r.debit_amount} ({r.minutes_between}m) <span className="mono">{r.credit_citation} {r.debit_citation}</span>
                </div>
              ))}
              {!pats.rapid_credit_then_debit.length && <div className="muted" style={{ fontSize: 12 }}>None detected.</div>}
            </div>
            <div>
              <div style={{ fontWeight: 600, fontSize: 12.5, marginBottom: 5 }}>Round-Amount Transfers ({pats.round_amount_transfers.length})</div>
              {pats.round_amount_transfers.slice(0, 6).map((r: any, i: number) => (
                <div key={i} className="muted" style={{ fontSize: 12, marginBottom: 4 }}>
                  • {r.direction} ₹{r.amount} ({r.mode}) <span className="mono">{r.citation}</span>
                </div>
              ))}
              {!pats.round_amount_transfers.length && <div className="muted" style={{ fontSize: 12 }}>None detected.</div>}
            </div>
          </div>
        </div>
      )}

      {/* Frequency & Time Window (FR-8.2) */}
      <div className="card">
        <div className="space-between" style={{ marginBottom: 8 }}>
          <strong>Frequency &amp; Time Window (FR-8.2)</strong>
          <div className="row-flex">
            <input type="number" min={0} max={23} value={startHour} onChange={(e) => setStartHour(Number(e.target.value))} style={{ width: 65 }} />
            <span className="muted">to</span>
            <input type="number" min={0} max={23} value={endHour} onChange={(e) => setEndHour(Number(e.target.value))} style={{ width: 65 }} />
            <button className="btn-secondary btn-sm" onClick={runWindowFreq}>Filter Hours</button>
          </div>
        </div>
        {freqRes?.found ? (
          <div className="grid-2">
            <div>
              <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>Top Contacts (Unique: {freqRes.unique_vs_repeat.unique_contacts} / Repeat: {freqRes.unique_vs_repeat.repeat_contacts})</div>
              <table>
                <thead><tr><th>Number</th><th>Count</th></tr></thead>
                <tbody>
                  {(freqRes.top_contacts || []).slice(0, 8).map((c: any) => (
                    <tr key={c.number}><td className="mono">{c.number}</td><td>{c.count}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div>
              <div className="muted" style={{ fontSize: 12, marginBottom: 4 }}>Calls in {freqRes.time_window}: <strong>{freqRes.window_call_count}</strong></div>
              <table>
                <thead><tr><th>Time</th><th>Calling → Called</th></tr></thead>
                <tbody>
                  {(freqRes.window_calls || []).slice(0, 8).map((w: any, i: number) => (
                    <tr key={i}><td className="mono">{w.datetime?.slice(0, 16).replace("T", " ")}</td><td className="mono">{w.calling_number} → {w.called_number}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ) : <div className="muted">No CDR records parsed yet.</div>}
      </div>

      {/* Call-Bank Correlation (FR-8.3) */}
      <div className="card">
        <div className="space-between" style={{ marginBottom: 8 }}>
          <strong>Call ↔ Bank Correlation (FR-8.3)</strong>
          <div className="row-flex">
            <span className="muted">Window (min):</span>
            <input type="number" min={1} max={1440} value={corrWindow} onChange={(e) => setCorrWindow(Number(e.target.value))} style={{ width: 80 }} />
            <button className="btn-secondary btn-sm" onClick={runCorrelation}>Apply</button>
          </div>
        </div>
        {(corrRes?.call_bank_matches || []).length === 0 ? (
          <div className="muted">No call-to-bank matches within {corrWindow} minutes.</div>
        ) : (
          <table>
            <thead><tr><th>Indicator</th><th>Gap (min)</th><th>Call</th><th>Transaction</th></tr></thead>
            <tbody>
              {corrRes.call_bank_matches.slice(0, 12).map((m: any, i: number) => (
                <tr key={i}>
                  <td><span className="badge badge-warn">{m.indicator}</span></td>
                  <td>{m.minutes_after_call}</td>
                  <td className="mono">{m.call.calling} → {m.call.called}<div className="muted">{m.call.citation}</div></td>
                  <td>Dr ₹{m.transaction.debit} / Cr ₹{m.transaction.credit} — {m.transaction.narration}<div className="muted mono">{m.transaction.citation}</div></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
