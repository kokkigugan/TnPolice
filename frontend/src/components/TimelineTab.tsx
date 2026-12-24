import React, { useEffect, useState } from "react";
import { Clock, AlertTriangle, Zap } from "lucide-react";
import { apiFetch } from "../api";
import { CaseItem } from "../types";

interface Props {
  activeCase: CaseItem;
}

const DOMAIN_BADGE: Record<string, string> = {
  TELECOM_CDR: "badge-info",
  INTERNET_IPDR: "badge-muted",
  FINANCIAL_BANK: "badge-ok",
  SUBSCRIBER_CAF: "badge-warn",
};

export default function TimelineTab({ activeCase }: Props) {
  const [data, setData] = useState<any>(null);
  const [filter, setFilter] = useState<string>("ALL");

  useEffect(() => {
    apiFetch(`/api/cases/${activeCase.id}/investigate/timeline`).then(setData).catch(() => {});
  }, [activeCase.id]);

  if (!data) return <div className="content-scroll muted">Building unified timeline…</div>;

  const events = (data.events || []).filter((e: any) => filter === "ALL" || e.domain === filter);

  return (
    <div className="content-scroll">
      <div className="alert alert-warn">
        <AlertTriangle size={16} /> <span>{data.notice}</span>
      </div>

      <div className="grid-4" style={{ marginBottom: 14 }}>
        <div className="stat-card"><div className="stat-label">Merged Events</div><div className="stat-val">{data.total_events}</div></div>
        <div className="stat-card"><div className="stat-label">Unexplained Gaps (&gt;24h)</div><div className="stat-val" style={{ color: "#fde68a" }}>{(data.gaps || []).length}</div></div>
        <div className="stat-card"><div className="stat-label">Tower Conflicts</div><div className="stat-val" style={{ color: "#fca5a5" }}>{(data.conflicts || []).length}</div></div>
        <div className="stat-card"><div className="stat-label">Cross-Domain Bursts</div><div className="stat-val" style={{ color: "#7dd3fc" }}>{(data.cross_domain_bursts || []).length}</div></div>
      </div>

      {(data.cross_domain_bursts || []).length > 0 && (
        <div className="card">
          <div className="row-flex" style={{ marginBottom: 6 }}>
            <Zap size={15} color="#38bdf8" /> <strong>Cross-Domain Rapid Activity Bursts (≤60 min)</strong>
          </div>
          {data.cross_domain_bursts.slice(0, 6).map((b: any, i: number) => (
            <div key={i} className="muted" style={{ fontSize: 12, marginBottom: 4 }}>
              • <strong>{b.minutes_apart}m apart:</strong> {b.note}
            </div>
          ))}
        </div>
      )}

      <div className="card">
        <div className="space-between" style={{ marginBottom: 10 }}>
          <div className="row-flex">
            <Clock size={16} color="#38bdf8" />
            <strong>Unified Chronological Timeline ({events.length})</strong>
          </div>
          <div className="row-flex">
            {["ALL", "TELECOM_CDR", "INTERNET_IPDR", "FINANCIAL_BANK", "SUBSCRIBER_CAF"].map((d) => (
              <button key={d} className={`btn-sm ${filter === d ? "btn-primary" : "btn-secondary"}`} onClick={() => setFilter(d)}>
                {d === "ALL" ? "All" : d.replace("_", " ")}
              </button>
            ))}
          </div>
        </div>
        <table>
          <thead><tr><th>Timestamp</th><th>Domain</th><th>Event</th><th>Flags</th><th>Source Citation</th></tr></thead>
          <tbody>
            {events.length === 0 && (
              <tr><td colSpan={5} className="muted" style={{ textAlign: "center", padding: 18 }}>No timeline events found. Parse case records first.</td></tr>
            )}
            {events.map((e: any) => (
              <tr key={e.id}>
                <td className="mono" style={{ whiteSpace: "nowrap" }}>{e.timestamp?.slice(0, 19).replace("T", " ")}</td>
                <td><span className={`badge ${DOMAIN_BADGE[e.domain] || "badge-muted"}`}>{e.domain.replace("_", " ")}</span></td>
                <td>
                  <div style={{ fontWeight: 500 }}>{e.title}</div>
                  <div className="muted" style={{ fontSize: 11.5 }}>{e.detail}</div>
                </td>
                <td>
                  {(e.flags || []).map((fl: string) => (
                    <span key={fl} className="badge badge-warn" style={{ marginRight: 3, fontSize: 10 }}>{fl}</span>
                  ))}
                </td>
                <td className="mono" style={{ fontSize: 10.5 }}>{e.citation}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
