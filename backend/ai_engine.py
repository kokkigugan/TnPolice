"""Local offline AI chat orchestrator powered by Ollama (qwen3:4b).

Implements FR-7.1..7.5, FR-9.1..9.3, FR-10.1..10.2, FR-11.1..11.3, FR-14.2, FR-15.1..15.5, FR-15.9.
- Case-isolated chat history & rolling summary memory (FR-11.2, FR-11.3).
- Deterministic database/Python tools supply exact numbers & citations (FR-15.4).
- Strictly local 127.0.0.1 Ollama calls only; cloud models forbidden.
- Explicit Tamil/English/mixed handling and legal-request gating.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Optional

import requests
from sqlalchemy import or_
from sqlalchemy.orm import Session

from backend.ai_guardrails import (
    build_legal_advisory_context,
    detect_language,
    enforce_post_generation_guardrails,
    get_system_prompt,
    is_doc_generation_request,
    is_explicit_legal_request,
    is_summary_request,
    is_what_next_request,
    validate_local_model_name,
)
from backend.analysis import (
    build_case_evidence_summary,
    cross_record_correlation,
    detect_patterns,
    frequency_and_ranking,
    suggest_next_steps,
    suspect_number_profile,
)
from backend.config import DEFAULT_MODEL_NAME, MODEL_DISPLAY_VERSION, OLLAMA_BASE_URL
from backend.entities import find_cross_case_links, normalize_phone
from backend.models import (
    BankTransaction,
    CafRecord,
    Case,
    CdrRecord,
    ChatMessage,
    ChatSummary,
    EvidenceFile,
    GenericTextChunk,
    IpdrRecord,
    ModelRegistry,
    OcrExtract,
    User,
)

PHONE_EXTRACT_RE = re.compile(r"(?<!\d)(?:\+?91[-\s]?)?([6-9]\d{9})(?!\d)")
TIME_WIN_RE = re.compile(r"(\d{1,2})\s*(?:am|pm|:00)?\s*(?:to|[-–])\s*(\d{1,2})\s*(am|pm)?", re.IGNORECASE)
IP_EXTRACT_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


def get_active_model_info(db: Session) -> dict[str, str]:
    rec = db.query(ModelRegistry).filter(ModelRegistry.is_active == True).order_by(ModelRegistry.id.desc()).first()
    if rec:
        validate_local_model_name(rec.model_name)
        return {
            "model_name": rec.model_name,
            "version": rec.version,
            "sha256_hash": rec.sha256_hash,
            "licence": rec.licence,
        }
    validate_local_model_name(DEFAULT_MODEL_NAME)
    return {
        "model_name": DEFAULT_MODEL_NAME,
        "version": MODEL_DISPLAY_VERSION,
        "sha256_hash": "",
        "licence": "Apache-2.0",
    }


def _parse_hour_window(text: str) -> tuple[int, int] | None:
    low = text.lower()
    m = re.search(r"(\d{1,2})\s*(am|pm)?\s*(?:to|[-–]|and)\s*(\d{1,2})\s*(am|pm)?", low)
    if not m:
        return None
    h1, ap1, h2, ap2 = int(m.group(1)), m.group(2), int(m.group(3)), m.group(4)
    if not (0 <= h1 <= 24 and 0 <= h2 <= 24):
        return None
    if ap1 == "pm" and h1 < 12:
        h1 += 12
    elif ap1 == "am" and h1 == 12:
        h1 = 0
    if ap2 == "pm" and h2 < 12:
        h2 += 12
    elif ap2 == "am" and h2 == 12:
        h2 = 0
    return h1, h2


def _get_latest_case_memory(db: Session, case_id: int) -> tuple[str, dict[str, Any]]:
    """Fetch rolling summary strictly for this case only (FR-11.2, FR-11.3)."""
    summ = (
        db.query(ChatSummary)
        .filter(ChatSummary.case_id == case_id)
        .order_by(ChatSummary.id.desc())
        .first()
    )
    if not summ:
        return "", {}
    return summ.summary_text or "", dict(summ.active_entities_json or {})


def _update_rolling_summary_if_needed(db: Session, case_id: int, last_phone: str | None) -> None:
    """Keep a compact rolling summary within the same case when chat grows long (FR-11.2)."""
    msgs = (
        db.query(ChatMessage)
        .filter(ChatMessage.case_id == case_id)
        .order_by(ChatMessage.id.asc())
        .all()
    )
    if not msgs:
        return
    latest_summ = (
        db.query(ChatSummary)
        .filter(ChatSummary.case_id == case_id)
        .order_by(ChatSummary.id.desc())
        .first()
    )
    entities = dict(latest_summ.active_entities_json or {}) if latest_summ else {}
    if last_phone:
        entities["last_phone"] = last_phone

    # Compress older turns when > 12 messages exist
    if len(msgs) > 12:
        older = msgs[:-6]
        lines = []
        for m in older[-16:]:
            role_lbl = "IO" if m.role == "user" else "AI"
            snippet = m.content.replace("\n", " ")[:180]
            lines.append(f"{role_lbl}: {snippet}")
        summary_text = "\n".join(lines)
        up_to = older[-1].id
        if latest_summ:
            latest_summ.summary_text = summary_text
            latest_summ.up_to_message_id = up_to
            latest_summ.active_entities_json = entities
        else:
            db.add(ChatSummary(
                case_id=case_id,
                up_to_message_id=up_to,
                summary_text=summary_text,
                active_entities_json=entities,
            ))
    elif last_phone:
        if latest_summ:
            latest_summ.active_entities_json = entities
        else:
            db.add(ChatSummary(
                case_id=case_id,
                up_to_message_id=msgs[-1].id,
                summary_text="",
                active_entities_json=entities,
            ))
    db.commit()


def _search_generic_and_ocr_chunks(
    db: Session, case: Case, question: str
) -> tuple[list[dict[str, Any]], bool, Optional[float]]:
    fmap = {f.id: f.file_name for f in db.query(EvidenceFile).filter(EvidenceFile.case_id == case.id).all()}
    words = [w for w in re.findall(r"[A-Za-z0-9\u0B80-\u0BFF]{3,}", question.lower()) if w not in {"the", "and", "for", "from", "with", "what", "who", "show", "give", "this", "that", "about", "case", "tell", "me", "find"}]
    chunks = db.query(GenericTextChunk).filter(GenericTextChunk.case_id == case.id).limit(200).all()
    hits = []
    used_ocr = False
    min_conf: Optional[float] = None
    for ch in chunks:
        low = (ch.content or "").lower()
        score = sum(1 for w in words if w in low) if words else 0
        if score > 0 or (len(chunks) <= 5 and ch.content):
            fname = fmap.get(ch.evidence_file_id, "document")
            if ch.is_ocr_extract:
                used_ocr = True
                cval = ch.ocr_confidence if ch.ocr_confidence is not None else 0.0
                min_conf = cval if min_conf is None else min(min_conf, cval)
                cit = f"[{case.crime_number} | {fname} | {ch.source_row_or_page} (OCR extract, conf: {cval:.1f}%)]"
            else:
                cit = f"[{case.crime_number} | {fname} | {ch.source_row_or_page}]"
            hits.append({
                "score": score,
                "text": ch.content[:700],
                "citation": cit,
                "is_ocr": bool(ch.is_ocr_extract),
                "ocr_confidence": ch.ocr_confidence,
            })
    hits.sort(key=lambda x: x["score"], reverse=True)
    return hits[:6], used_ocr, min_conf


def _gather_case_context(
    db: Session,
    case: Case,
    question: str,
    active_entities: dict[str, Any],
    allow_legal: bool,
) -> dict[str, Any]:
    """Run deterministic PostgreSQL queries to assemble cited context for the active case."""
    low = question.lower()
    citations: list[str] = []
    context_sections: list[str] = []
    used_ocr = False
    ocr_min_conf: Optional[float] = None
    has_relevant_data = False
    target_phone_missing = False

    # Check explicit phone number or follow-up reference (FR-7.5)
    phone_matches = PHONE_EXTRACT_RE.findall(question)
    target_phone: Optional[str] = normalize_phone(phone_matches[0]) if phone_matches else None
    is_followup_pronoun = any(
        p in low
        for p in ("same number", "that number", "this number", "him", "her", "last month", "earlier", "above", "அதே எண்", "அந்த எண்")
    )
    if not target_phone and is_followup_pronoun and active_entities.get("last_phone"):
        target_phone = active_entities["last_phone"]

    # Case metadata
    context_sections.append(
        f"ACTIVE CASE: Crime No. {case.crime_number} | Station: {case.station} | "
        f"District: {case.district} | Incident Date: {case.incident_date} | Description: {case.description}"
    )

    # Record inventory counts
    ev_files = db.query(EvidenceFile).filter(EvidenceFile.case_id == case.id).all()
    if ev_files:
        fsum = ", ".join(
            f"{f.file_name} ({f.override_record_type or f.detected_record_type}, status={f.status}, imported={f.rows_imported})"
            for f in ev_files[:15]
        )
        context_sections.append(f"CASE FILES ({len(ev_files)}): {fsum}")

    # 1. What next? (FR-9.1, FR-9.2)
    if is_what_next_request(question):
        steps = suggest_next_steps(db, case)
        if steps:
            has_relevant_data = True
            lines = ["SUGGESTED NEXT INVESTIGATIVE STEPS (based on case records & gaps):"]
            for idx, st in enumerate(steps, 1):
                cits = " ".join(st["citations"])
                citations.extend(st["citations"])
                lines.append(f"{idx}. {st['step']}\n   Finding: {st['finding']} {cits}")
            context_sections.append("\n".join(lines))

    # 2. Structured Case Summary (FR-9.3)
    if is_summary_request(question):
        summ = build_case_evidence_summary(db, case)
        has_relevant_data = True
        context_sections.append("STRUCTURED EVIDENCE SUMMARY:\n" + json.dumps(summ, indent=2, default=str)[:3500])

    # 3. Suspect / number profile (FR-8.1)
    if target_phone:
        prof = suspect_number_profile(db, case, target_phone)
        if prof["found"]:
            has_relevant_data = True
            citations.extend(prof["cdr_summary"]["citations"][:5])
            citations.extend(prof["ipdr_summary"]["citations"][:3])
            for c in prof["caf_details"]:
                citations.append(c["citation"])
                if c.get("is_ocr_extract"):
                    used_ocr = True
                    cv = c.get("ocr_confidence") or 0.0
                    ocr_min_conf = cv if ocr_min_conf is None else min(ocr_min_conf, cv)
            for b in prof["bank_links"]["transactions"][:5]:
                citations.append(b["citation"])
            context_sections.append(
                f"SUSPECT/NUMBER PROFILE FOR {target_phone}:\n" + json.dumps(prof, indent=2, default=str)[:3500]
            )
        else:
            target_phone_missing = True
            context_sections.append(
                f"LOOKUP RESULT FOR {target_phone}: NO matching CDR, IPDR, CAF, bank, or cross-case records found in the stored database for this case."
            )

    # 4. Frequency / rankings / time window (FR-8.2)
    win = _parse_hour_window(question)
    wants_freq = any(k in low for k in ("top contact", "frequent", "busiest", "first call", "last call", "unique", "repeat", "ranking", "calls between", "window", "night", "அதிக", "முதல் அழைப்பு", "கடைசி அழைப்பு", "இரவு")) or win is not None
    if wants_freq:
        sh, eh = win if win else (2, 4)
        freq = frequency_and_ranking(db, case, start_hour=sh, end_hour=eh, phone_filter=target_phone)
        if freq.get("found"):
            has_relevant_data = True
            context_sections.append(
                f"FREQUENCY & RANKING (window {sh:02d}:00-{eh:02d}:00):\n" + json.dumps(freq, indent=2, default=str)[:2800]
            )
            for tc in freq.get("top_contacts", [])[:5]:
                citations.extend(tc.get("citations", [])[:2])
            for wc in freq.get("window_calls", [])[:5]:
                citations.append(wc["citation"])

    # 5. Cross-record correlation (FR-8.3)
    if any(k in low for k in ("correlat", "bank", "transaction", "match", "upi", "transfer", "credit", "debit", "round", "rapid", "layering", "வங்கி", "பணம்", "பரிமாற்றம்")):
        corr = cross_record_correlation(db, case)
        pats = detect_patterns(db, case)
        if corr["call_bank_matches"] or corr["ipdr_cross_case_ip_matches"] or pats["rapid_credit_then_debit"] or pats["round_amount_transfers"]:
            has_relevant_data = True
            context_sections.append(
                "CROSS-RECORD CORRELATION & FINANCIAL INDICATORS (verify; NOT conclusions of guilt):\n"
                + json.dumps({
                    "call_bank_matches": corr["call_bank_matches"][:10],
                    "ipdr_cross_case_ip_matches": corr["ipdr_cross_case_ip_matches"][:10],
                    "rapid_credit_then_debit": pats["rapid_credit_then_debit"][:10],
                    "round_amount_transfers": pats["round_amount_transfers"][:10],
                }, indent=2, default=str)[:2800]
            )
            for m in corr["call_bank_matches"][:5]:
                citations.append(m["call"]["citation"])
                citations.append(m["transaction"]["citation"])

    # 6. Pattern detection (FR-8.4)
    if any(k in low for k in ("pattern", "forward", "spike", "anomal", "suspicious", "night", "activity", "முறை", "அசாதாரண")):
        pats = detect_patterns(db, case)
        if pats["call_forwarding"] or pats["night_time_activity"]["total_night_calls"] or pats["activity_spikes"] or pats["rapid_credit_then_debit"]:
            has_relevant_data = True
            context_sections.append(
                "PATTERN INDICATORS (indicators for IO verification ONLY, NOT conclusions of guilt):\n"
                + json.dumps(pats, indent=2, default=str)[:2500]
            )

    # 7. Cross-case links (FR-2.4)
    if any(k in low for k in ("other case", "another case", "linked case", "common", "cross", "match", "same imei", "same ip", "same account", "வேறு வழக்கு", "இணைக்கப்பட்ட")):
        links = find_cross_case_links(db, case, case.owner_user_id, limit=20)
        if links:
            has_relevant_data = True
            context_sections.append("CROSS-CASE COMMON DATA MATCHES (same IO only):\n" + json.dumps(links, indent=2, default=str)[:2200])
            for lnk in links[:5]:
                citations.append(f"[{lnk['linked_case_number']} | {lnk['linked_source']}]")

    # 8. IP lookup
    ip_hits = IP_EXTRACT_RE.findall(question)
    if ip_hits:
        ip_val = ip_hits[0]
        fmap = {f.id: f.file_name for f in ev_files}
        ip_rows = db.query(IpdrRecord).filter(
            IpdrRecord.case_id == case.id,
            or_(IpdrRecord.source_ip == ip_val, IpdrRecord.destination_ip == ip_val, IpdrRecord.public_ip == ip_val),
        ).limit(15).all()
        if ip_rows:
            has_relevant_data = True
            lines = [f"IPDR RECORDS FOR IP {ip_val}:"]
            for r in ip_rows:
                cit = f"[{case.crime_number} | {fmap.get(r.evidence_file_id, 'ipdr')} | Row {r.source_row}]"
                citations.append(cit)
                lines.append(f"- {r.phone_number} | {r.source_ip}:{r.source_port} -> {r.destination_ip}:{r.destination_port} (public: {r.public_ip}) | {r.session_start} {cit}")
            context_sections.append("\n".join(lines))

    # 9. CAF / bank / text fallback search if still sparse
    if not has_relevant_data:
        # Check CAF name match or bank narration match
        q_tokens = [w for w in re.findall(r"[A-Za-z0-9\u0B80-\u0BFF]{4,}", question) if w.lower() not in {"what", "when", "where", "which", "about", "case", "show", "tell", "give", "list", "from", "have", "does", "there", "this", "that", "with", "details", "information", "records", "stored", "bank", "call"}]
        fmap = {f.id: f.file_name for f in ev_files}
        matched_lines: list[str] = []
        for tok in q_tokens[:4]:
            cafs = db.query(CafRecord).filter(
                CafRecord.case_id == case.id,
                or_(CafRecord.subscriber_name.ilike(f"%{tok}%"), CafRecord.address.ilike(f"%{tok}%"), CafRecord.operator.ilike(f"%{tok}%")),
            ).limit(5).all()
            for c in cafs:
                has_relevant_data = True
                cit = f"[{case.crime_number} | {fmap.get(c.evidence_file_id, 'caf')} | {c.source_row_or_page}]"
                citations.append(cit)
                matched_lines.append(f"CAF: {c.subscriber_name} | {c.phone_number} | {c.operator} | {c.address} {cit}")
            txns = db.query(BankTransaction).filter(
                BankTransaction.case_id == case.id,
                or_(BankTransaction.narration.ilike(f"%{tok}%"), BankTransaction.counterparty.ilike(f"%{tok}%"), BankTransaction.account_number.ilike(f"%{tok}%")),
            ).limit(5).all()
            for b in txns:
                has_relevant_data = True
                cit = f"[{case.crime_number} | {fmap.get(b.evidence_file_id, 'bank')} | {b.source_row_or_page}]"
                citations.append(cit)
                matched_lines.append(f"BANK: {b.txn_datetime} | Dr:{b.debit} Cr:{b.credit} | {b.narration} {cit}")

        if matched_lines:
            context_sections.append("MATCHED RECORDS:\n" + "\n".join(matched_lines[:15]))

        # Also check generic text & OCR chunks
        chunk_hits, c_ocr, c_conf = _search_generic_and_ocr_chunks(db, case, question)
        if chunk_hits:
            has_relevant_data = True
            if c_ocr:
                used_ocr = True
                ocr_min_conf = c_conf if ocr_min_conf is None else min(ocr_min_conf, c_conf or 0.0)
            lines = ["DOCUMENT / OCR EXCERPTS:"]
            for h in chunk_hits:
                citations.append(h["citation"])
                lines.append(f"- {h['text']} {h['citation']}")
            context_sections.append("\n".join(lines))

    # 10. Legal advisory context (STRICTLY ONLY when IO explicitly requested legal info — FR-10.1!)
    if allow_legal:
        combined_text = case.description + "\n" + "\n".join(context_sections)
        legal_hits = build_legal_advisory_context(combined_text)
        if legal_hits:
            has_relevant_data = True
            lines = ["APPLICABLE LEGAL PROVISIONS REFERENCE (ADVISORY ONLY — SUBJECT TO LEGAL CELL VERIFICATION):"]
            for lh in legal_hits:
                lines.append(f"- {lh['act']}: {lh['topic']} (matched case indicators: {lh['matched_indicators']})")
            context_sections.append("\n".join(lines))

    # Check if there are OCR files explicitly flagged as low-confidence awaiting review
    ocr_unreviewed = db.query(OcrExtract).filter(
        OcrExtract.case_id == case.id,
        OcrExtract.needs_review == True,
        OcrExtract.reviewed_at.is_(None),
    ).count()
    if ocr_unreviewed > 0:
        context_sections.append(
            f"NOTE: {ocr_unreviewed} OCR page(s) have confidence below threshold and are flagged for IO review."
        )

    # Deduplicate citations preserving order
    dedup_cits = list(dict.fromkeys(citations))[:25]
    return {
        "context_text": "\n\n".join(context_sections),
        "citations": dedup_cits,
        "used_ocr": used_ocr,
        "ocr_min_conf": ocr_min_conf,
        "has_data": has_relevant_data,
        "target_phone": target_phone,
        "target_phone_missing": target_phone_missing,
    }


def _call_ollama(model_name: str, system_prompt: str, messages: list[dict[str, str]], timeout: int = 90) -> str:
    """Call local Ollama server (127.0.0.1 only) with zero external network access."""
    validate_local_model_name(model_name)
    patched_system = system_prompt + ("\n/no_think" if "qwen3" in model_name.lower() else "")
    payload = {
        "model": model_name,
        "stream": False,
        "think": False,
        "keep_alive": "15m",
        "options": {
            "temperature": 0.1,  # Low temperature for strict factual grounding
            "num_ctx": 2048,
            "num_predict": 320,
        },
        "messages": [{"role": "system", "content": patched_system}, *messages],
    }
    resp = requests.post(
        f"{OLLAMA_BASE_URL.rstrip('/')}/api/chat",
        json=payload,
        timeout=timeout,
    )
    resp.raise_for_status()
    data = resp.json()
    content = (data.get("message", {}).get("content") or "").strip()
    # Strip any <think>...</think> reasoning block emitted by Qwen3 models
    content = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()
    return content


def _deterministic_fallback_answer(
    language: str,
    context_bundle: dict[str, Any],
    allow_legal: bool,
    question: str,
    db: Session,
    case: Case,
) -> str:
    """Strict, hallucination-free fallback answer if local Ollama is stopped or times out."""
    if not context_bundle["has_data"]:
        if language == "ta":
            return (
                f"வழக்கு **{case.crime_number}** இல் சேமிக்கப்பட்ட பதிவுகளில் இந்தக் கேள்விக்கான தகவல் காணப்படவில்லை. "
                "ஆதாரக் கோப்புகளைப் பகுப்பாய்வு (Parse) செய்த பிறகு மீண்டும் முயற்சிக்கவும்."
            )
        return (
            f"The stored records for case **{case.crime_number}** do not contain data answering this question. "
            "No records, numbers, names, or dates have been fabricated. Please verify that the relevant evidence files have been parsed."
        )

    if is_what_next_request(question):
        steps = suggest_next_steps(db, case)
        lines = ["**பரிந்துரைக்கப்பட்ட அடுத்த விசாரணை நடவடிக்கைகள்:**" if language == "ta" else "**Suggested Next Investigative Steps:**"]
        for i, st in enumerate(steps, 1):
            label = st["step_ta"] if language == "ta" else st["step"]
            lines.append(f"{i}. {label}\n   - Finding: {st['finding']} {' '.join(st['citations'])}")
        return "\n".join(lines)

    if context_bundle.get("target_phone_missing") and not allow_legal:
        num = context_bundle["target_phone"]
        if language == "ta":
            return f"வழக்கு **{case.crime_number}** இல் எண் **{num}** தொடர்பான CDR, IPDR, CAF, வங்கி அல்லது இணைக்கப்பட்ட வழக்குப் பதிவுகள் எதுவும் இல்லை. எந்தத் தகவலும் உருவாக்கப்படவில்லை."
        return (
            f"The stored records for case **{case.crime_number}** do not contain any CDR, IPDR, CAF, bank, or linked-case records for **{num}**. "
            "No records, numbers, names, or dates have been fabricated."
        )

    if allow_legal:
        legal_part = ""
        marker = "APPLICABLE LEGAL PROVISIONS REFERENCE"
        if marker in context_bundle["context_text"]:
            legal_part = context_bundle["context_text"].split(marker, 1)[1].strip()
            legal_part = f"**{marker}**\n{legal_part}"
        else:
            legal_part = context_bundle["context_text"][:2000]
        header = (
            f"**வழக்கு {case.crime_number} — சட்டப் பரிந்துரைகள் (ஆலோசனை மட்டும்):**\n\n"
            if language == "ta"
            else f"**Case {case.crime_number} — Applicable Legal Provisions (Advisory Only):**\n\n"
        )
        return (
            header
            + legal_part
            + "\n\n> **Advisory Notice:** All legal suggestions above are advisory only and subject to verification by the Legal Cell."
        )

    header = (
        f"**வழக்கு {case.crime_number} — சேமிக்கப்பட்ட பதிவுகளிலிருந்து நேரடி முடிவு:**\n\n"
        if language == "ta"
        else f"**Case {case.crime_number} — Grounded Findings from Stored Records:**\n\n"
    )
    body = context_bundle["context_text"][:2600]
    cits = ""
    if context_bundle["citations"]:
        cits = "\n\n**Sources:** " + ", ".join(context_bundle["citations"][:8])
    return header + body + cits


def run_chat_turn(
    db: Session,
    case: Case,
    user: User,
    question: str,
    *,
    use_llm: bool = True,
) -> dict[str, Any]:
    """Execute one case-isolated, grounded, bilingual chat turn."""
    lang = detect_language(question)
    allow_legal = is_explicit_legal_request(question)
    is_doc_req = is_doc_generation_request(question)
    model_info = get_active_model_info(db)

    # Save user message immediately in PostgreSQL (FR-11.1)
    user_msg = ChatMessage(
        case_id=case.id,
        user_id=user.id,
        role="user",
        language=lang,
        content=question,
        model_version=model_info["version"],
    )
    db.add(user_msg)
    case.last_activity_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user_msg)

    # Load case-isolated memory ONLY (FR-11.2, FR-11.3)
    rolling_summary, active_entities = _get_latest_case_memory(db, case.id)
    recent_msgs = (
        db.query(ChatMessage)
        .filter(ChatMessage.case_id == case.id, ChatMessage.id < user_msg.id)
        .order_by(ChatMessage.id.desc())
        .limit(6)
        .all()
    )
    recent_msgs.reverse()

    # Gather deterministic cited data from PostgreSQL
    ctx = _gather_case_context(db, case, question, active_entities, allow_legal)

    # Special case: document generation request detected in chat (FR-12.1)
    suggested_doc_action = None
    if is_doc_req:
        low = question.lower()
        doc_type = "EMAIL_DRAFT" if ("email" in low or "mail" in low or "மின்னஞ்சல்" in low) else ("REPORT" if ("report" in low or "அறிக்கை" in low) else "LETTER")
        suggested_doc_action = {
            "doc_type": doc_type,
            "language": "ta" if lang == "ta" else "en",
            "prompt": question,
        }

    # Build prompt strictly containing active case data + rolling summary
    sys_prompt = get_system_prompt(lang, allow_legal)
    chat_messages: list[dict[str, str]] = []
    if rolling_summary:
        chat_messages.append({
            "role": "system",
            "content": f"EARLIER CONVERSATION SUMMARY (THIS CASE {case.crime_number} ONLY):\n{rolling_summary}",
        })
    for rm in recent_msgs:
        chat_messages.append({"role": rm.role, "content": rm.content[:1000]})

    data_block = (
        f"DATA CONTEXT FOR CASE {case.crime_number}:\n{ctx['context_text']}\n\n"
        f"INVESTIGATOR QUESTION:\n{question}"
    )
    chat_messages.append({"role": "user", "content": data_block})

    raw_answer = ""
    used_fallback = False
    # Fast deterministic refusal when a specific record/number is absent (FR-7.4, zero hallucination!)
    if (not ctx["has_data"] or ctx.get("target_phone_missing")) and not allow_legal:
        used_fallback = True
        raw_answer = _deterministic_fallback_answer(lang, ctx, allow_legal, question, db, case)
    elif use_llm:
        try:
            raw_answer = _call_ollama(model_info["model_name"], sys_prompt, chat_messages)
        except Exception:
            used_fallback = True
            raw_answer = _deterministic_fallback_answer(lang, ctx, allow_legal, question, db, case)
    else:
        used_fallback = True
        raw_answer = _deterministic_fallback_answer(lang, ctx, allow_legal, question, db, case)

    # Enforce backend post-generation guardrails (FR-15.5)
    final_answer, is_legal_out = enforce_post_generation_guardrails(
        raw_answer,
        allow_legal=allow_legal,
        language=lang,
        used_ocr=ctx["used_ocr"],
        ocr_min_conf=ctx["ocr_min_conf"],
        has_data=ctx["has_data"],
    )

    if is_doc_req:
        hint = (
            "\n\n> **ஆவண உருவாக்கம்:** நீங்கள் கேட்ட ஆவணத்தை உருவாக்க **Documents / ஆவணங்கள்** தாவலில் டெம்ப்ளேட்டைத் தேர்ந்தெடுத்து (அல்லது பதிவேற்றி) விவரங்களை உறுதிப்படுத்தவும்."
            if lang == "ta"
            else "\n\n> **Document Generation Ready:** Open the **Documents** tab (or use the button below) to select/upload your template and confirm any missing mandatory fields before generating."
        )
        final_answer += hint

    # Persist assistant response in PostgreSQL (FR-11.1, FR-15.9)
    ai_msg = ChatMessage(
        case_id=case.id,
        user_id=user.id,
        role="assistant",
        language=lang,
        content=final_answer,
        citations_json=ctx["citations"],
        used_ocr=ctx["used_ocr"],
        ocr_confidence_min=ctx["ocr_min_conf"],
        is_legal_advisory=is_legal_out,
        model_version=model_info["version"],
        metadata_json={
            "used_fallback": used_fallback,
            "has_data": ctx["has_data"],
            "suggested_doc_action": suggested_doc_action,
            "target_phone": ctx["target_phone"],
        },
    )
    db.add(ai_msg)
    case.last_activity_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(ai_msg)

    _update_rolling_summary_if_needed(db, case.id, ctx["target_phone"])

    return {
        "user_message_id": user_msg.id,
        "message": {
            "id": ai_msg.id,
            "role": "assistant",
            "language": lang,
            "content": final_answer,
            "citations": ctx["citations"],
            "used_ocr": ctx["used_ocr"],
            "ocr_confidence_min": ctx["ocr_min_conf"],
            "is_legal_advisory": is_legal_out,
            "model_version": model_info["version"],
            "used_fallback": used_fallback,
            "suggested_doc_action": suggested_doc_action,
            "created_at": ai_msg.created_at.isoformat(),
        },
    }
