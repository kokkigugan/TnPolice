import React, { useEffect, useState } from "react";
import { FileText, Download, Plus, Upload } from "lucide-react";
import { apiFetch, downloadWithAuth } from "../api";
import { Lang, tr } from "../i18n";
import { CaseItem, GeneratedDocItem, TemplateItem } from "../types";

interface Props {
  lang: Lang;
  activeCase: CaseItem;
  preselectType?: string;
}

export default function DocumentsTab({ lang, activeCase, preselectType }: Props) {
  const [templates, setTemplates] = useState<TemplateItem[]>([]);
  const [docs, setDocs] = useState<GeneratedDocItem[]>([]);
  const [autofill, setAutofill] = useState<Record<string, string>>({});
  const [selectedTplId, setSelectedTplId] = useState<number | "">("");
  const [title, setTitle] = useState("");
  const [fields, setFields] = useState<Record<string, string>>({});
  const [missingFields, setMissingFields] = useState<string[]>([]);
  const [preview, setPreview] = useState("");
  const [msg, setMsg] = useState<{ kind: "ok" | "err" | "warn"; text: string } | null>(null);

  // New template creator
  const [showNewTpl, setShowNewTpl] = useState(false);
  const [tplName, setTplName] = useState("");
  const [tplType, setTplType] = useState<"REPORT" | "LETTER" | "EMAIL_DRAFT">("LETTER");
  const [tplLang, setTplLang] = useState<"en" | "ta">("en");
  const [tplBody, setTplBody] = useState(
    "To,\nThe Nodal Officer, {{operator}}\n\nSubject: Notice to produce CDR/CAF records for Crime No. {{crime_number}}\n\nIn connection with Crime No. {{crime_number}} registered at {{station}}, {{district}} on {{incident_date}}, please furnish certified CDR/CAF records for mobile number(s) {{numbers}} for the period {{date_range}}.\n\nOfficer: {{officer_name}}"
  );
  const [uploadFile, setUploadFile] = useState<File | null>(null);

  async function loadAll() {
    const [tRes, dRes, aRes] = await Promise.all([
      apiFetch("/api/templates"),
      apiFetch(`/api/cases/${activeCase.id}/documents`),
      apiFetch(`/api/cases/${activeCase.id}/documents/autofill`),
    ]);
    const tList: TemplateItem[] = tRes.templates || [];
    setTemplates(tList);
    setDocs(dRes.documents || []);
    setAutofill(aRes.values || {});
    if (preselectType) {
      const match = tList.find((t) => t.doc_type === preselectType);
      if (match) setSelectedTplId(match.id);
    } else if (!selectedTplId && tList.length > 0) {
      setSelectedTplId(tList[0].id);
    }
  }

  useEffect(() => {
    setMissingFields([]);
    setPreview("");
    loadAll().catch(() => {});
  }, [activeCase.id, preselectType]);

  const activeTpl = templates.find((t) => t.id === selectedTplId);

  useEffect(() => {
    if (!activeTpl) return;
    setTitle(`${activeTpl.name} - ${activeCase.crime_number}`);
    const next: Record<string, string> = {};
    (activeTpl.placeholders || []).forEach((p) => {
      next[p] = autofill[p] || "";
    });
    setFields(next);
    setMissingFields([]);
  }, [selectedTplId, activeCase.id]);

  async function handleSaveTemplate() {
    setMsg(null);
    try {
      if (uploadFile) {
        const fd = new FormData();
        fd.append("name", tplName);
        fd.append("doc_type", tplType);
        fd.append("language", tplLang);
        fd.append("file", uploadFile);
        const res = await apiFetch("/api/templates/upload", { method: "POST", body: fd });
        setSelectedTplId(res.template.id);
      } else {
        const res = await apiFetch("/api/templates", {
          method: "POST",
          body: JSON.stringify({ name: tplName, doc_type: tplType, language: tplLang, body_text: tplBody }),
        });
        setSelectedTplId(res.template.id);
      }
      setShowNewTpl(false);
      setTplName("");
      setUploadFile(null);
      setMsg({ kind: "ok", text: "Template saved for reuse (FR-12.2)." });
      await loadAll();
    } catch (ex: any) {
      setMsg({ kind: "err", text: ex.message });
    }
  }

  async function handleGenerate(docGroupKey?: string) {
    if (!activeTpl) return;
    setMsg(null);
    try {
      const res = await apiFetch(`/api/cases/${activeCase.id}/documents/generate`, {
        method: "POST",
        body: JSON.stringify({
          template_id: activeTpl.id,
          title,
          fields,
          doc_group_key: docGroupKey,
        }),
      });
      if (res.status === "missing_fields") {
        setMissingFields(res.missing_fields || []);
        setMsg({ kind: "warn", text: `Please fill missing mandatory fields first: ${(res.missing_fields || []).join(", ")} (FR-12.3)` });
        return;
      }
      setMissingFields([]);
      setPreview(res.document.preview_text || "");
      setMsg({ kind: "ok", text: `Generated ${res.document.doc_type} v${res.document.version} safely in separate output folder.` });
      await loadAll();
    } catch (ex: any) {
      setMsg({ kind: "err", text: ex.message });
    }
  }

  return (
    <div className="content-scroll">
      {msg && <div className={`alert alert-${msg.kind === "ok" ? "ok" : msg.kind === "warn" ? "warn" : "err"}`}>{msg.text}</div>}

      <div className="card">
        <div className="space-between" style={{ marginBottom: 10 }}>
          <strong>{tr(lang, "templates")} &amp; {tr(lang, "generateDoc")}</strong>
          <button className="btn-secondary btn-sm" onClick={() => setShowNewTpl((v) => !v)}>
            <Plus size={13} /> Add / Upload Template
          </button>
        </div>

        {showNewTpl && (
          <div style={{ background: "#0d1626", padding: 12, borderRadius: 8, marginBottom: 14, border: "1px solid var(--border-strong)" }}>
            <div className="grid-3" style={{ marginBottom: 8 }}>
              <input placeholder="Template name (e.g. Airtel Notice)" value={tplName} onChange={(e) => setTplName(e.target.value)} />
              <select value={tplType} onChange={(e) => setTplType(e.target.value as any)}>
                <option value="LETTER">LETTER (PDF + DOCX, no hashes/disclaimer)</option>
                <option value="REPORT">REPORT (PDF + DOCX, with hashes &amp; disclaimer)</option>
                <option value="EMAIL_DRAFT">EMAIL_DRAFT (Plain text only — never sent)</option>
              </select>
              <select value={tplLang} onChange={(e) => setTplLang(e.target.value as any)}>
                <option value="en">English</option>
                <option value="ta">Tamil (தமிழ்)</option>
              </select>
            </div>
            <div className="muted" style={{ fontSize: 11.5, marginBottom: 6 }}>
              Upload a DOCX/TXT template file OR edit template text below using <code>{"{{placeholder}}"}</code> fields:
            </div>
            <input type="file" accept=".docx,.txt" onChange={(e) => setUploadFile(e.target.files?.[0] || null)} style={{ marginBottom: 8 }} />
            {!uploadFile && (
              <textarea rows={5} value={tplBody} onChange={(e) => setTplBody(e.target.value)} style={{ marginBottom: 8 }} />
            )}
            <div className="row-flex">
              <button className="btn-primary btn-sm" disabled={!tplName.trim()} onClick={handleSaveTemplate}>
                <Upload size={12} /> Save Template
              </button>
              <button className="btn-secondary btn-sm" onClick={() => setShowNewTpl(false)}>{tr(lang, "cancel")}</button>
            </div>
          </div>
        )}

        {templates.length === 0 ? (
          <div className="muted">No templates saved yet. Click "Add / Upload Template" to supply your first template (FR-12.2).</div>
        ) : (
          <>
            <div className="grid-2" style={{ marginBottom: 10 }}>
              <div>
                <label className="muted" style={{ fontSize: 11.5 }}>Select Template</label>
                <select value={selectedTplId} onChange={(e) => setSelectedTplId(Number(e.target.value))}>
                  {templates.map((t) => (
                    <option key={t.id} value={t.id}>[{t.doc_type}] {t.name} ({t.language.toUpperCase()})</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="muted" style={{ fontSize: 11.5 }}>Document Title</label>
                <input value={title} onChange={(e) => setTitle(e.target.value)} />
              </div>
            </div>

            {activeTpl && (
              <div style={{ background: "#0d1626", padding: 12, borderRadius: 8, marginBottom: 10 }}>
                <div className="muted" style={{ fontSize: 11.5, marginBottom: 8 }}>
                  {activeTpl.doc_type === "REPORT"
                    ? "Report metadata: includes case no., source file names + SHA-256 hashes, author, timestamp & integrity disclaimer (FR-4.3)."
                    : "Letter / Email Draft metadata: includes case no., author & timestamp only — omits source file names, hashes & disclaimer (FR-4.3). Email drafts are never sent (FR-12.5)."}
                </div>
                <div className="grid-2">
                  {(activeTpl.placeholders || []).map((p) => {
                    const isMissing = missingFields.includes(p);
                    return (
                      <div key={p}>
                        <label style={{ fontSize: 11.5, color: isMissing ? "#fca5a5" : "var(--text-muted)" }}>
                          {p} {isMissing ? " (REQUIRED)" : ""}
                        </label>
                        <input
                          value={fields[p] || ""}
                          style={{ borderColor: isMissing ? "#ef4444" : undefined }}
                          onChange={(e) => setFields((prev) => ({ ...prev, [p]: e.target.value }))}
                        />
                      </div>
                    );
                  })}
                </div>
              </div>
            )}
            <button className="btn-primary" onClick={() => handleGenerate()}>
              <FileText size={14} /> {tr(lang, "generateDoc")}
            </button>
          </>
        )}
      </div>

      {preview && (
        <div className="card">
          <div style={{ fontWeight: 600, marginBottom: 6 }}>Preview (Latest Generated)</div>
          <pre style={{ whiteSpace: "pre-wrap", fontSize: 12.5, background: "#0d1626", padding: 12, borderRadius: 8, margin: 0 }}>{preview}</pre>
        </div>
      )}

      {/* Versioned generated docs list (FR-4.4, FR-12.6) */}
      <div className="card">
        <div style={{ fontWeight: 600, marginBottom: 8 }}>{tr(lang, "generatedDocs")}</div>
        <table>
          <thead><tr><th>Title</th><th>Type</th><th>Ver</th><th>Author</th><th>SHA-256</th><th>FR-4.3 Mode</th><th>Created</th><th>Download</th></tr></thead>
          <tbody>
            {docs.length === 0 && (
              <tr><td colSpan={8} className="muted" style={{ textAlign: "center", padding: 16 }}>No documents generated yet.</td></tr>
            )}
            {docs.map((d) => (
              <tr key={d.id}>
                <td><strong>{d.title}</strong></td>
                <td><span className="badge badge-info">{d.doc_type}</span></td>
                <td>v{d.version}</td>
                <td>{d.generated_by}</td>
                <td className="mono">{(d.pdf_sha256 || d.txt_sha256 || d.docx_sha256 || "").slice(0, 12)}…</td>
                <td style={{ fontSize: 11.5 }}>{d.disclaimer_included ? "Hashes + Disclaimer" : "No Hashes/Disclaimer"}</td>
                <td className="mono">{new Date(d.created_at).toLocaleString()}</td>
                <td>
                  <div className="row-flex">
                    {d.has_pdf && (
                      <button className="btn-secondary btn-sm" onClick={() => downloadWithAuth(`/api/cases/${activeCase.id}/documents/${d.id}/download/pdf`, `${d.doc_group_key}_v${d.version}.pdf`)}>
                        <Download size={11} /> PDF
                      </button>
                    )}
                    {d.has_docx && (
                      <button className="btn-secondary btn-sm" onClick={() => downloadWithAuth(`/api/cases/${activeCase.id}/documents/${d.id}/download/docx`, `${d.doc_group_key}_v${d.version}.docx`)}>
                        <Download size={11} /> DOCX
                      </button>
                    )}
                    {d.has_txt && (
                      <button className="btn-secondary btn-sm" onClick={() => downloadWithAuth(`/api/cases/${activeCase.id}/documents/${d.id}/download/txt`, `${d.doc_group_key}_v${d.version}.txt`)}>
                        <Download size={11} /> TXT
                      </button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
