import React, { useEffect, useState } from "react";
import { FolderOpen, RefreshCw, ShieldCheck, AlertTriangle, Play, ScanText, CheckSquare } from "lucide-react";
import { apiFetch } from "../api";
import { Lang, tr } from "../i18n";
import { CaseItem, EvidenceFileItem } from "../types";

interface Props {
  lang: Lang;
  activeCase: CaseItem;
  onCaseUpdated: () => void;
}

const RECORD_TYPES = ["CDR", "IPDR", "CAF", "BANK_STATEMENT", "OTHER"];

export default function InventoryTab({ lang, activeCase, onCaseUpdated }: Props) {
  const [folderInput, setFolderInput] = useState(activeCase.folder_path || "");
  const [files, setFiles] = useState<EvidenceFileItem[]>([]);
  const [selected, setSelected] = useState<Record<number, boolean>>({});
  const [ocrStatus, setOcrStatus] = useState<any>(null);
  const [jobs, setJobs] = useState<any[]>([]);
  const [lastSummary, setLastSummary] = useState<any>(null);
  const [integrityWarnings, setIntegrityWarnings] = useState<string[]>([]);
  const [msg, setMsg] = useState<{ kind: "ok" | "err" | "warn"; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  async function loadFiles() {
    const res = await apiFetch(`/api/cases/${activeCase.id}/files`);
    setFiles(res.files || []);
    setOcrStatus(res.ocr_status || null);
    setJobs(res.jobs || []);
  }

  useEffect(() => {
    setFolderInput(activeCase.folder_path || "");
    setLastSummary(null);
    setIntegrityWarnings([]);
    setSelected({});
    loadFiles().catch(() => {});
  }, [activeCase.id]);

  async function handleBrowse() {
    try {
      const res = await apiFetch("/api/cases/browse-folder", { method: "POST" });
      if (res.folder_path) setFolderInput(res.folder_path);
    } catch {}
  }

  async function handleAssign() {
    setBusy(true);
    setMsg(null);
    try {
      await apiFetch(`/api/cases/${activeCase.id}/assign-folder`, {
        method: "POST",
        body: JSON.stringify({ folder_path: folderInput }),
      });
      setMsg({ kind: "ok", text: "Evidence folder linked in read-only mode. Now click 'Scan Folder'." });
      onCaseUpdated();
    } catch (ex: any) {
      setMsg({ kind: "err", text: ex.message });
    } finally {
      setBusy(false);
    }
  }

  async function handleScan() {
    setBusy(true);
    setMsg(null);
    try {
      const res = await apiFetch(`/api/cases/${activeCase.id}/scan`, { method: "POST" });
      setFiles(res.files || []);
      setIntegrityWarnings(res.integrity_warnings || []);
      setMsg({ kind: "ok", text: res.message || "Scan finished. Confirm files below before parsing." });
      onCaseUpdated();
    } catch (ex: any) {
      setMsg({ kind: "err", text: ex.message });
    } finally {
      setBusy(false);
    }
  }

  async function handleOverrideType(fileId: number, recordType: string) {
    try {
      await apiFetch(`/api/cases/${activeCase.id}/files/${fileId}/record-type`, {
        method: "PATCH",
        body: JSON.stringify({ record_type: recordType }),
      });
      await loadFiles();
    } catch (ex: any) {
      setMsg({ kind: "err", text: ex.message });
    }
  }

  async function handleParseSelected() {
    const ids = Object.entries(selected).filter(([, v]) => v).map(([k]) => Number(k));
    if (!ids.length) {
      setMsg({ kind: "warn", text: "Select at least one file checkbox first." });
      return;
    }
    setBusy(true);
    setMsg(null);
    try {
      const res = await apiFetch(`/api/cases/${activeCase.id}/parse`, {
        method: "POST",
        body: JSON.stringify({ file_ids: ids }),
      });
      setFiles(res.files || []);
      setLastSummary(res.summary || null);
      setMsg({ kind: res.status === "COMPLETED" ? "ok" : "warn", text: `Parsing finished (${res.status}). Check import summary below.` });
      await loadFiles();
      onCaseUpdated();
    } catch (ex: any) {
      setMsg({ kind: "err", text: ex.message });
    } finally {
      setBusy(false);
    }
  }

  async function handleRunOcr(fileId: number) {
    setBusy(true);
    setMsg(null);
    try {
      const res = await apiFetch(`/api/cases/${activeCase.id}/ocr`, {
        method: "POST",
        body: JSON.stringify({ file_id: fileId }),
      });
      if (res.result?.ok) {
        setMsg({ kind: "ok", text: `OCR processed ${res.result.pages_processed} page(s). Flagged for review: ${res.result.flagged_pages?.length || 0}.` });
      } else {
        setMsg({ kind: "warn", text: res.result?.error || "OCR finished with warnings." });
      }
      await loadFiles();
    } catch (ex: any) {
      setMsg({ kind: "err", text: ex.message });
    } finally {
      setBusy(false);
    }
  }

  function statusBadge(s: string) {
    if (s === "parsed" || s === "ocr_done") return <span className="badge badge-ok">{s}</span>;
    if (s === "ready") return <span className="badge badge-info">{s}</span>;
    if (s === "needs_ocr" || s === "needs_review" || s === "partial") return <span className="badge badge-warn">{s}</span>;
    return <span className="badge badge-err">{s}</span>;
  }

  const selectableIds = files.filter((f) => f.status === "ready" || f.status === "parsed" || f.status === "partial" || f.status === "failed").map((f) => f.id);

  return (
    <div className="content-scroll">
      <div className="alert alert-info">
        <ShieldCheck size={16} />
        <span>{tr(lang, "readOnlyNote")}</span>
      </div>

      {integrityWarnings.map((w, i) => (
        <div key={i} className="alert alert-err">
          <AlertTriangle size={16} /> <strong>{w}</strong>
        </div>
      ))}

      {msg && (
        <div className={`alert alert-${msg.kind === "ok" ? "ok" : msg.kind === "warn" ? "warn" : "err"}`}>
          {msg.text}
        </div>
      )}

      {/* Folder link card (FR-2.2) */}
      <div className="card">
        <div style={{ fontWeight: 600, marginBottom: 8 }}>{tr(lang, "assignFolder")}</div>
        <div className="row-flex" style={{ flexWrap: "nowrap" }}>
          <input
            value={folderInput}
            onChange={(e) => setFolderInput(e.target.value)}
            placeholder="C:\Cases\Crime_101_2026"
          />
          <button className="btn-secondary" onClick={handleBrowse} style={{ whiteSpace: "nowrap" }}>
            <FolderOpen size={14} /> {tr(lang, "browse")}
          </button>
          <button className="btn-primary" onClick={handleAssign} disabled={busy || !folderInput.trim()} style={{ whiteSpace: "nowrap" }}>
            Link Folder
          </button>
          <button className="btn-gold" onClick={handleScan} disabled={busy || !activeCase.folder_path} style={{ whiteSpace: "nowrap" }}>
            <RefreshCw size={14} /> {tr(lang, "scanFolder")}
          </button>
        </div>
        {activeCase.folder_path && (
          <div className="muted mono" style={{ marginTop: 6 }}>
            Linked (read-only): {activeCase.folder_path}
          </div>
        )}
      </div>

      {/* Inventory table (FR-3.2, FR-3.3, FR-3.4, FR-4.1) */}
      <div className="card">
        <div className="space-between" style={{ marginBottom: 10 }}>
          <div className="row-flex">
            <strong>File Inventory ({files.length})</strong>
            <button
              className="btn-secondary btn-sm"
              onClick={() => {
                const allOn = selectableIds.length > 0 && selectableIds.every((id) => selected[id]);
                const next: Record<number, boolean> = {};
                if (!allOn) selectableIds.forEach((id) => (next[id] = true));
                setSelected(next);
              }}
            >
              <CheckSquare size={12} /> Select All Ready
            </button>
          </div>
          <button className="btn-primary btn-sm" onClick={handleParseSelected} disabled={busy}>
            <Play size={13} /> {tr(lang, "parseSelected")}
          </button>
        </div>

        <div style={{ overflowX: "auto" }}>
          <table>
            <thead>
              <tr>
                <th></th>
                <th>File Name</th>
                <th>Type</th>
                <th>Record Type (Override)</th>
                <th>Size</th>
                <th>SHA-256 (Raw Bytes)</th>
                <th>Status / Reason</th>
                <th>Rows (R/I/X)</th>
                <th>OCR</th>
              </tr>
            </thead>
            <tbody>
              {files.length === 0 && (
                <tr><td colSpan={9} className="muted" style={{ textAlign: "center", padding: 20 }}>No files scanned yet. Link a folder and click Scan Folder.</td></tr>
              )}
              {files.map((f) => {
                const canParse = ["ready", "parsed", "partial", "failed"].includes(f.status);
                return (
                  <tr key={f.id}>
                    <td>
                      <input
                        type="checkbox"
                        style={{ width: 16 }}
                        disabled={!canParse}
                        checked={!!selected[f.id]}
                        onChange={(e) => setSelected((prev) => ({ ...prev, [f.id]: e.target.checked }))}
                      />
                    </td>
                    <td>
                      <div style={{ fontWeight: 500 }}>{f.file_name}</div>
                      {f.relative_path !== f.file_name && <div className="muted" style={{ fontSize: 11 }}>{f.relative_path}</div>}
                    </td>
                    <td><span className="badge badge-muted">{f.file_type}</span></td>
                    <td>
                      <select
                        value={f.effective_record_type}
                        onChange={(e) => handleOverrideType(f.id, e.target.value)}
                        style={{ padding: "3px 6px", fontSize: 12, width: 145 }}
                      >
                        {RECORD_TYPES.map((rt) => <option key={rt} value={rt}>{rt}</option>)}
                      </select>
                      {f.override_record_type && (
                        <div className="muted" style={{ fontSize: 10.5 }}>auto: {f.detected_record_type}</div>
                      )}
                    </td>
                    <td>{(f.file_size / 1024).toFixed(1)} KB</td>
                    <td className="mono" title={f.sha256_hash}>{f.sha256_hash ? f.sha256_hash.slice(0, 14) + "…" : "-"}</td>
                    <td>
                      {statusBadge(f.status)}
                      {f.status_reason && <div className="muted" style={{ fontSize: 11, marginTop: 2 }}>{f.status_reason}</div>}
                    </td>
                    <td className="mono">{f.rows_read}/{f.rows_imported}/{f.rows_rejected}</td>
                    <td>
                      {(f.file_type === "scanned_pdf" || f.file_type === "image") && (
                        <button className="btn-secondary btn-sm" disabled={busy} onClick={() => handleRunOcr(f.id)}>
                          <ScanText size={12} /> {tr(lang, "runOcr")}
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        {ocrStatus && !ocrStatus.available && (
          <div className="muted" style={{ fontSize: 11.5, marginTop: 8 }}>
            Optional OCR: {ocrStatus.message}
          </div>
        )}
      </div>

      {/* Import summary card (FR-5.6) */}
      {lastSummary && (
        <div className="card">
          <div style={{ fontWeight: 600, marginBottom: 10 }}>{tr(lang, "importSummary")}</div>
          <div className="grid-3" style={{ marginBottom: 10 }}>
            <div className="stat-card"><div className="stat-label">{tr(lang, "rowsRead")}</div><div className="stat-val">{lastSummary.total_rows_read}</div></div>
            <div className="stat-card"><div className="stat-label">{tr(lang, "rowsImported")}</div><div className="stat-val" style={{ color: "#86efac" }}>{lastSummary.total_rows_imported}</div></div>
            <div className="stat-card"><div className="stat-label">{tr(lang, "rowsRejected")}</div><div className="stat-val" style={{ color: lastSummary.total_rows_rejected ? "#fde68a" : "#e8eef7" }}>{lastSummary.total_rows_rejected}</div></div>
          </div>
          {(lastSummary.files || []).map((fs: any, idx: number) => (
            <div key={idx} style={{ borderTop: "1px solid var(--border)", paddingTop: 8, marginTop: 8, fontSize: 12.5 }}>
              <strong>{fs.file_name}</strong> ({fs.record_type}) — Read: {fs.rows_read}, Imported: {fs.rows_imported}, Rejected: {fs.rows_rejected}
              {(fs.warnings || []).map((w: string, wi: number) => <div key={wi} style={{ color: "#fde68a", fontSize: 11.5 }}>⚠ {w}</div>)}
              {(fs.rejected || []).slice(0, 10).map((r: any, ri: number) => (
                <div key={ri} className="muted" style={{ fontSize: 11.5 }}>• Row {r.row}: {r.reason}</div>
              ))}
            </div>
          ))}
        </div>
      )}

      {/* Resumable Jobs (Section 16 Reliability) */}
      {jobs.length > 0 && (
        <div className="card">
          <div style={{ fontWeight: 600, marginBottom: 8 }}>Recent Ingestion Jobs</div>
          <table>
            <thead><tr><th>Job #</th><th>Type</th><th>Status</th><th>Files Done</th><th>Time</th><th>Action</th></tr></thead>
            <tbody>
              {jobs.map((j) => (
                <tr key={j.id}>
                  <td>#{j.id}</td>
                  <td>{j.job_type}</td>
                  <td>{statusBadge(j.status.toLowerCase())}</td>
                  <td>{j.completed_count} / {j.selected_count}</td>
                  <td className="mono">{new Date(j.created_at).toLocaleString()}</td>
                  <td>
                    {j.status !== "COMPLETED" && (
                      <button className="btn-secondary btn-sm" onClick={async () => {
                        await apiFetch(`/api/cases/${activeCase.id}/jobs/${j.id}/resume`, { method: "POST" });
                        await loadFiles();
                      }}>Resume</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
