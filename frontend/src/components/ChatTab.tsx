import React, { useEffect, useRef, useState } from "react";
import { Send, FileText, Scale, AlertCircle, ScanText, Sparkles } from "lucide-react";
import { apiFetch } from "../api";
import { Lang, tr } from "../i18n";
import { CaseItem, ChatMsg } from "../types";

interface Props {
  lang: Lang;
  activeCase: CaseItem;
  onOpenDocuments: (docType?: string) => void;
}

export default function ChatTab({ lang, activeCase, onOpenDocuments }: Props) {
  const [messages, setMessages] = useState<ChatMsg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const bottomRef = useRef<HTMLDivElement>(null);

  async function loadHistory() {
    const res = await apiFetch(`/api/cases/${activeCase.id}/chat/history`);
    setMessages(res.messages || []);
  }

  useEffect(() => {
    setErr("");
    loadHistory().catch(() => {});
  }, [activeCase.id]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, busy]);

  async function sendText(text: string) {
    const q = text.trim();
    if (!q || busy) return;
    setErr("");
    setInput("");
    setBusy(true);
    const optimistic: ChatMsg = {
      id: Date.now(),
      role: "user",
      language: lang,
      content: q,
      citations: [],
      used_ocr: false,
      ocr_confidence_min: null,
      is_legal_advisory: false,
      model_version: null,
      created_at: new Date().toISOString(),
    };
    setMessages((prev) => [...prev, optimistic]);
    try {
      const res = await apiFetch(`/api/cases/${activeCase.id}/chat`, {
        method: "POST",
        body: JSON.stringify({ message: q }),
      });
      setMessages((prev) => [...prev, res.message]);
    } catch (ex: any) {
      setErr(ex.message);
    } finally {
      setBusy(false);
    }
  }

  const quickPrompts = [
    { label: tr(lang, "quickNextSteps"), q: lang === "ta" ? "அடுத்து என்ன நடவடிக்கை எடுக்க வேண்டும்?" : "What next?" },
    { label: tr(lang, "quickSummary"), q: lang === "ta" ? "இந்த வழக்கின் அனைத்து ஆதாரங்களின் சுருக்கம் கொடு." : "Give me a structured case summary of all evidence." },
    { label: tr(lang, "quickPatterns"), q: "Show detected patterns, night-time calls, rapid credit-debit, and round-amount transfers." },
    { label: tr(lang, "quickCrossCase"), q: "Is there any common data linked to my other cases (phone, IMEI, bank account, name, or IP)?" },
    { label: tr(lang, "quickLegal"), q: "What legal provisions and applicable sections (BNS/IPC, IT Act, PMLA, BSA/BNSS) may apply to this case?" },
  ];

  return (
    <div className="chat-container">
      <div className="row-flex" style={{ marginBottom: 10 }}>
        {quickPrompts.map((qp) => (
          <button
            key={qp.label}
            className="btn-secondary btn-sm"
            disabled={busy}
            onClick={() => sendText(qp.q)}
          >
            <Sparkles size={11} /> {qp.label}
          </button>
        ))}
      </div>

      {err && <div className="alert alert-err"><AlertCircle size={15} /> {err}</div>}

      <div className="chat-messages">
        {messages.length === 0 && (
          <div className="card" style={{ textAlign: "center", padding: 32, marginTop: 20 }}>
            <div style={{ fontWeight: 600, fontSize: 15, marginBottom: 6 }}>
              {activeCase.crime_number} — {lang === "ta" ? "வழக்கு தனிப்பட்ட AI உரையாடல்" : "Case-Isolated AI Chat"}
            </div>
            <div className="muted">
              {lang === "ta"
                ? "தமிழ், ஆங்கிலம் அல்லது கலவையில் கேளுங்கள். அனைத்துப் பதில்களும் ஆதாரக் குறிப்புகளுடன் மட்டுமே வழங்கப்படும்."
                : "Ask in Tamil, English, or mixed. Chat memory stays strictly inside this case and every factual answer cites its source."}
            </div>
          </div>
        )}

        {messages.map((m) => (
          <div key={m.id} className={`msg-bubble ${m.role === "user" ? "msg-user" : "msg-ai"}`}>
            <div>{m.content}</div>
            {m.role === "assistant" && (
              <div style={{ marginTop: 8, paddingTop: 6, borderTop: "1px solid var(--border)", display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
                {m.is_legal_advisory && (
                  <span className="badge badge-warn"><Scale size={11} /> Advisory — Legal Cell Verification</span>
                )}
                {m.used_ocr && (
                  <span className="badge badge-warn">
                    <ScanText size={11} /> OCR Extract (min conf: {m.ocr_confidence_min?.toFixed(1) ?? "?"}%)
                  </span>
                )}
                {m.citations?.slice(0, 6).map((c, idx) => (
                  <span key={idx} className="badge badge-info mono" style={{ fontSize: 10 }}>{c}</span>
                ))}
                {m.model_version && (
                  <span className="muted mono" style={{ fontSize: 10, marginLeft: "auto" }}>{m.model_version}</span>
                )}
                {m.suggested_doc_action && (
                  <button
                    className="btn-gold btn-sm"
                    onClick={() => onOpenDocuments(m.suggested_doc_action?.doc_type)}
                  >
                    <FileText size={12} /> Open Document Generator ({m.suggested_doc_action.doc_type})
                  </button>
                )}
              </div>
            )}
          </div>
        ))}
        {busy && (
          <div className="msg-bubble msg-ai muted">
            {lang === "ta" ? "உள்ளூர் AI மாதிரி பகுப்பாய்வு செய்கிறது..." : "Analyzing locally from PostgreSQL records..."}
          </div>
        )}
        <div ref={bottomRef} />
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          sendText(input);
        }}
        className="row-flex"
        style={{ flexWrap: "nowrap" }}
      >
        <input
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder={tr(lang, "chatPlaceholder")}
          disabled={busy}
        />
        <button type="submit" className="btn-primary" disabled={busy || !input.trim()} style={{ whiteSpace: "nowrap" }}>
          <Send size={14} /> {tr(lang, "send")}
        </button>
      </form>
    </div>
  );
}
