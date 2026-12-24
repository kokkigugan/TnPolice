import React, { useEffect, useState } from "react";
import { Network, GitBranch } from "lucide-react";
import { apiFetch } from "../api";
import { CaseItem } from "../types";

interface Props {
  activeCase: CaseItem;
}

const NODE_COLORS: Record<string, string> = {
  CASE: "#0284c7",
  SUBSCRIBER: "#7c3aed",
  PHONE: "#0d9488",
  IMEI: "#d97706",
  IP: "#e11d48",
  BANK_ACCOUNT: "#16a34a",
};

export default function GraphTab({ activeCase }: Props) {
  const [graph, setGraph] = useState<any>(null);
  const [selected, setSelected] = useState<any>(null);

  useEffect(() => {
    setSelected(null);
    apiFetch(`/api/cases/${activeCase.id}/investigate/graph`).then(setGraph).catch(() => {});
  }, [activeCase.id]);

  if (!graph) return <div className="content-scroll muted">Loading multi-hop intelligence graph…</div>;

  const nodeMap: Record<string, any> = {};
  (graph.nodes || []).forEach((n: any) => (nodeMap[n.id] = n));

  return (
    <div className="content-scroll">
      <div className="grid-4" style={{ marginBottom: 14 }}>
        <div className="stat-card"><div className="stat-label">Entities (Nodes)</div><div className="stat-val">{graph.stats.node_count}</div></div>
        <div className="stat-card"><div className="stat-label">Relationships (Edges)</div><div className="stat-val">{graph.stats.edge_count}</div></div>
        <div className="stat-card"><div className="stat-label">Cross-Case Bridges</div><div className="stat-val" style={{ color: "#fde68a" }}>{graph.stats.cross_case_bridges}</div></div>
        <div className="stat-card"><div className="stat-label">Indirect Paths</div><div className="stat-val" style={{ color: "#7dd3fc" }}>{graph.stats.indirect_path_count}</div></div>
      </div>

      {/* Multi-Hop Indirect Cross-Case Paths */}
      {(graph.indirect_paths || []).length > 0 && (
        <div className="card">
          <div className="row-flex" style={{ marginBottom: 8 }}>
            <GitBranch size={16} color="#38bdf8" />
            <strong>Discovered Multi-Hop Cross-Case Paths (BFS)</strong>
          </div>
          {graph.indirect_paths.map((p: any, i: number) => (
            <div key={i} style={{ background: "#0e192b", padding: "8px 12px", borderRadius: 8, marginBottom: 6, fontSize: 12.5 }}>
              <span className="badge badge-info" style={{ marginRight: 8 }}>{p.hops} hops</span>
              <strong>{p.from_case} ↔ {p.to_case}</strong>
              <div className="muted mono" style={{ marginTop: 3 }}>{p.summary}</div>
            </div>
          ))}
        </div>
      )}

      {/* Interactive SVG Graph */}
      <div className="card">
        <div className="space-between" style={{ marginBottom: 8 }}>
          <div className="row-flex">
            <Network size={16} color="#38bdf8" />
            <strong>Interactive Investigation Graph (Click any node to inspect)</strong>
          </div>
          <div className="row-flex" style={{ gap: 6 }}>
            {Object.entries(NODE_COLORS).map(([t, col]) => (
              <span key={t} className="badge" style={{ background: `${col}28`, color: "#f8fafc", border: `1px solid ${col}` }}>{t}</span>
            ))}
          </div>
        </div>
        <div style={{ overflowX: "auto", background: "#0a1220", borderRadius: 9, border: "1px solid var(--border)" }}>
          <svg width="1020" height="560" viewBox="0 0 1020 560">
            {(graph.edges || []).map((e: any, i: number) => {
              const s = nodeMap[e.source];
              const t = nodeMap[e.target];
              if (!s || !t) return null;
              const isBridgeEdge = s.is_bridge || t.is_bridge;
              return (
                <line
                  key={i}
                  x1={s.x} y1={s.y} x2={t.x} y2={t.y}
                  stroke={isBridgeEdge ? "#f59e0b" : "#334a73"}
                  strokeWidth={isBridgeEdge ? 2.2 : 1.2}
                  strokeOpacity={isBridgeEdge ? 0.9 : 0.65}
                />
              );
            })}
            {(graph.nodes || []).map((n: any) => {
              const col = NODE_COLORS[n.type] || "#475569";
              const isSel = selected?.id === n.id;
              return (
                <g key={n.id} style={{ cursor: "pointer" }} onClick={() => setSelected(n)}>
                  <circle
                    cx={n.x} cy={n.y}
                    r={n.type === "CASE" ? 22 : (n.is_bridge ? 16 : 12)}
                    fill={col}
                    stroke={n.is_bridge ? "#fde047" : (isSel ? "#fff" : "#0b1220")}
                    strokeWidth={n.is_bridge || isSel ? 3 : 1.5}
                  />
                  <text
                    x={n.x} y={n.y + (n.type === "CASE" ? 34 : 26)}
                    textAnchor="middle"
                    fontSize="10.5"
                    fill="#e2e8f0"
                    fontWeight={n.is_bridge || n.type === "CASE" ? "700" : "400"}
                  >
                    {String(n.label).slice(0, 18)}
                  </text>
                </g>
              );
            })}
          </svg>
        </div>
        {selected && (
          <div style={{ marginTop: 10, background: "#0e192b", padding: 11, borderRadius: 8, border: "1px solid var(--border-strong)" }}>
            <strong>{selected.type}: {selected.value}</strong>
            {selected.is_bridge && <span className="badge badge-warn" style={{ marginLeft: 8 }}>CROSS-CASE BRIDGE</span>}
            <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>
              Appears in case(s): {(selected.case_numbers || []).join(", ")}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
