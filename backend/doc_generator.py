"""Document generation, template reuse, placeholder validation, versioning & hashing.

Implements:
- FR-4.3:
  * REPORT: includes case number, source file names & SHA-256 hashes, user, timestamp,
            and exact disclaimer: "This document is a processed extract. Original files are preserved unaltered."
  * LETTER & EMAIL_DRAFT: include case number, user, and timestamp — DO NOT include
            source file names, SHA-256 hashes, or the disclaimer!
- FR-4.4: All generated documents are hashed (SHA-256), logged, and versioned (never overwritten).
- FR-12.2: Stores IO-supplied templates for reuse.
- FR-12.3: Auto-populates from case data; asks IO for ANY missing mandatory fields — zero unfilled placeholders.
- FR-12.4: PDF + DOCX for reports & letters; plain text (.txt) for email drafts.
- FR-12.5: Never sends emails — drafts only.
- FR-12.6: Saved in separate system-managed output folder excluded from folder scans.
"""
from __future__ import annotations

import hashlib
import html
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from docx import Document as DocxDocument
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.config import OUTPUT_DOCS_DIR, REPORT_DISCLAIMER, TEMPLATES_DIR
from backend.models import (
    BankTransaction,
    CafRecord,
    Case,
    CdrRecord,
    DocumentTemplate,
    EvidenceFile,
    GeneratedDocument,
    User,
)

PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")


def extract_placeholders(template_text: str) -> list[str]:
    """Return ordered unique {{placeholder}} field names in a template."""
    seen: dict[str, None] = {}
    for m in PLACEHOLDER_RE.finditer(template_text or ""):
        seen[m.group(1).strip()] = None
    return list(seen.keys())


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def build_case_autofill_values(db: Session, case: Case, user: User) -> dict[str, str]:
    """Auto-fill known template fields from structured case records (FR-12.3)."""
    now = datetime.now(timezone.utc)
    cafs = db.query(CafRecord).filter(CafRecord.case_id == case.id).all()
    cdrs = db.query(CdrRecord).filter(CdrRecord.case_id == case.id).all()
    txns = db.query(BankTransaction).filter(BankTransaction.case_id == case.id).all()

    phone_set = sorted({c.phone_number for c in cafs if c.phone_number} | {r.calling_number for r in cdrs if r.calling_number})[:5]
    cdr_dates = sorted([r.call_datetime for r in cdrs if r.call_datetime])
    date_range = ""
    if cdr_dates:
        date_range = f"{cdr_dates[0].strftime('%Y-%m-%d')} to {cdr_dates[-1].strftime('%Y-%m-%d')}"

    vals = {
        "crime_number": case.crime_number or "",
        "case_number": case.crime_number or "",
        "incident_date": str(case.incident_date) if case.incident_date else "",
        "station": case.station or "",
        "district": case.district or "",
        "description": case.description or "",
        "officer_name": user.full_name or user.username,
        "officer_badge": user.badge_number or "",
        "generated_date": now.strftime("%Y-%m-%d"),
        "generated_timestamp": now.strftime("%Y-%m-%d %H:%M UTC"),
    }
    if cafs:
        c0 = cafs[0]
        vals.setdefault("subscriber_name", c0.subscriber_name or "")
        vals.setdefault("subscriber_address", c0.address or "")
        vals.setdefault("operator", c0.operator or "")
        vals.setdefault("phone_number", c0.phone_number or "")
    elif phone_set:
        vals["phone_number"] = phone_set[0]
    if phone_set:
        vals["numbers"] = ", ".join(phone_set[:10])
    if date_range:
        vals["date_range"] = date_range
    if txns:
        accts = sorted({t.account_number for t in txns if t.account_number})
        banks = sorted({t.bank_name for t in txns if t.bank_name})
        if accts:
            vals["account_number"] = accts[0]
        if banks:
            vals["bank_name"] = banks[0]

    # Remove empty values so missing mandatory fields are explicitly detected (FR-12.3)
    return {k: v for k, v in vals.items() if str(v).strip()}


def check_missing_fields(
    template_text: str,
    autofill: dict[str, str],
    supplied_fields: dict[str, str],
) -> tuple[list[str], dict[str, str]]:
    """Return (missing_field_names, merged_values). Zero placeholders allowed unfilled."""
    placeholders = extract_placeholders(template_text)
    merged = dict(autofill)
    for k, v in (supplied_fields or {}).items():
        if v is not None and str(v).strip():
            merged[k.strip()] = str(v).strip()
    missing = [p for p in placeholders if not merged.get(p, "").strip()]
    return missing, merged


def render_template_text(template_text: str, values: dict[str, str]) -> str:
    def repl(m: re.Match) -> str:
        key = m.group(1).strip()
        return values.get(key, "")
    return PLACEHOLDER_RE.sub(repl, template_text)


def _render_pdf_with_playwright(html_content: str, out_path: Path) -> bool:
    """Render HTML->PDF via local Playwright Chromium / Edge for flawless Tamil Unicode shaping."""
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = None
            for kw in ({}, {"channel": "msedge"}, {"channel": "chrome"}):
                try:
                    browser = p.chromium.launch(headless=True, **kw)
                    break
                except Exception:
                    continue
            if browser is None:
                return False
            page = browser.new_page()
            page.set_content(html_content, wait_until="load")
            page.pdf(
                path=str(out_path),
                format="A4",
                margin={"top": "18mm", "bottom": "18mm", "left": "16mm", "right": "16mm"},
                print_background=True,
            )
            browser.close()
        return out_path.exists() and out_path.stat().st_size > 0
    except Exception:
        return False


def _render_pdf_with_reportlab(title: str, body_text: str, out_path: Path) -> None:
    """Fallback pure-Python local PDF writer (registers Nirmala/Latha Tamil font if present)."""
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.pdfgen import canvas

    font_name = "Helvetica"
    for cand in (r"C:\Windows\Fonts\latha.ttf", r"C:\Windows\Fonts\Nirmala.ttc"):
        if Path(cand).exists():
            try:
                pdfmetrics.registerFont(TTFont("TamilFont", cand))
                font_name = "TamilFont"
                break
            except Exception:
                pass

    c = canvas.Canvas(str(out_path), pagesize=A4)
    width, height = A4
    y = height - 50
    c.setFont(font_name, 14)
    c.drawString(48, y, title[:90])
    y -= 28
    c.setFont(font_name, 10)
    for line in body_text.splitlines():
        wrapped = [line[i : i + 92] for i in range(0, len(line), 92)] or [""]
        for seg in wrapped:
            if y < 55:
                c.showPage()
                c.setFont(font_name, 10)
                y = height - 50
            c.drawString(48, y, seg)
            y -= 14
    c.save()


def _write_pdf(title: str, body_text: str, footer_meta: str, out_path: Path, is_report: bool, source_files: list[dict], disclaimer: str) -> None:
    escaped_body = html.escape(body_text).replace("\n", "<br/>")
    extra_html = ""
    if is_report:
        rows = "".join(
            f"<tr><td>{html.escape(sf['file_name'])}</td><td style='font-family:monospace;font-size:8.5pt;word-break:break-all;'>{html.escape(sf['sha256_hash'])}</td></tr>"
            for sf in source_files
        )
        extra_html = f"""
        <div class="box">
          <h3>Source Evidence Files &amp; SHA-256 Hashes</h3>
          <table><thead><tr><th>File Name</th><th>SHA-256 Hash</th></tr></thead><tbody>{rows or '<tr><td colspan="2">No parsed source files recorded.</td></tr>'}</tbody></table>
          <p class="disclaimer"><strong>Disclaimer:</strong> {html.escape(disclaimer)}</p>
        </div>
        """

    html_doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/>
<style>
  body {{ font-family: 'Nirmala UI', 'Latha', 'Segoe UI', Arial, sans-serif; font-size: 10.5pt; color: #111827; line-height: 1.55; }}
  h1 {{ font-size: 15pt; color: #0f294a; border-bottom: 2px solid #0f294a; padding-bottom: 6px; margin-bottom: 10px; }}
  .meta {{ font-size: 9pt; color: #374151; background: #f3f4f6; padding: 8px 10px; border-left: 3px solid #0f294a; margin-bottom: 16px; }}
  .content {{ white-space: normal; }}
  .box {{ margin-top: 22px; padding-top: 12px; border-top: 1px solid #cbd5e1; }}
  h3 {{ font-size: 10.5pt; color: #0f294a; margin-bottom: 6px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 6px; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 5px 8px; text-align: left; font-size: 9pt; }}
  th {{ background: #e2e8f0; }}
  .disclaimer {{ margin-top: 10px; font-style: italic; font-size: 9.5pt; color: #7c2d12; background: #fff7ed; padding: 8px; border: 1px solid #fdba74; }}
</style></head>
<body>
  <h1>{html.escape(title)}</h1>
  <div class="meta">{html.escape(footer_meta)}</div>
  <div class="content">{escaped_body}</div>
  {extra_html}
</body></html>"""

    if not _render_pdf_with_playwright(html_doc, out_path):
        full_plain = f"{footer_meta}\n\n{body_text}"
        if is_report:
            sf_lines = "\n".join(f"- {s['file_name']} | SHA-256: {s['sha256_hash']}" for s in source_files)
            full_plain += f"\n\nSource Files:\n{sf_lines}\n\nDisclaimer: {disclaimer}"
        _render_pdf_with_reportlab(title, full_plain, out_path)


def _write_docx(title: str, body_text: str, footer_meta: str, out_path: Path, is_report: bool, source_files: list[dict], disclaimer: str) -> None:
    doc = DocxDocument()
    doc.add_heading(title, level=1)
    p_meta = doc.add_paragraph(footer_meta)
    p_meta.runs[0].italic = True

    for line in body_text.splitlines():
        doc.add_paragraph(line)

    if is_report:
        doc.add_heading("Source Evidence Files & SHA-256 Hashes", level=2)
        if source_files:
            tbl = doc.add_table(rows=1, cols=2)
            tbl.style = "Table Grid"
            hdr = tbl.rows[0].cells
            hdr[0].text = "File Name"
            hdr[1].text = "SHA-256 Hash"
            for sf in source_files:
                row = tbl.add_row().cells
                row[0].text = sf["file_name"]
                row[1].text = sf["sha256_hash"]
        else:
            doc.add_paragraph("No source files linked.")
        disc_p = doc.add_paragraph()
        r = disc_p.add_run(f"Disclaimer: {disclaimer}")
        r.bold = True

    doc.save(str(out_path))


def save_uploaded_template(
    db: Session,
    *,
    name: str,
    doc_type: str,
    language: str,
    body_text: str,
    user: User,
    original_filename: Optional[str] = None,
) -> DocumentTemplate:
    placeholders = extract_placeholders(body_text)
    tpl = DocumentTemplate(
        name=name.strip(),
        doc_type=doc_type.upper(),
        language=language or "en",
        body_text=body_text,
        placeholders_json=placeholders,
        original_filename=original_filename,
        uploaded_by_user_id=user.id,
    )
    db.add(tpl)
    db.commit()
    db.refresh(tpl)
    return tpl


def extract_text_from_template_file(filename: str, content_bytes: bytes) -> str:
    ext = Path(filename).suffix.lower()
    tmp_path = TEMPLATES_DIR / f"_tmp_{hashlib.sha256(content_bytes).hexdigest()[:10]}{ext}"
    tmp_path.write_bytes(content_bytes)
    try:
        if ext == ".docx":
            d = DocxDocument(str(tmp_path))
            return "\n".join(p.text for p in d.paragraphs)
        return content_bytes.decode("utf-8-sig", errors="replace")
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def generate_case_document(
    db: Session,
    *,
    case: Case,
    user: User,
    template: DocumentTemplate,
    title: str,
    supplied_fields: dict[str, str],
    model_version: str,
    doc_group_key: Optional[str] = None,
) -> dict[str, Any]:
    """Generate a versioned, hashed document strictly complying with FR-4.3, FR-4.4 & FR-12.1..12.6."""
    autofill = build_case_autofill_values(db, case, user)
    missing, merged = check_missing_fields(template.body_text, autofill, supplied_fields)

    # FR-12.3: NEVER leave placeholder text unfilled — ask IO first!
    if missing:
        return {
            "status": "missing_fields",
            "missing_fields": missing,
            "autofilled_values": {k: v for k, v in merged.items() if k in extract_placeholders(template.body_text)},
            "message": "Please provide the missing mandatory fields before generating the document. (FR-12.3)",
        }

    rendered_body = render_template_text(template.body_text, merged)
    now = datetime.now(timezone.utc)
    ts_str = now.strftime("%Y-%m-%d %H:%M:%S UTC")
    ts_file = now.strftime("%Y%m%d_%H%M%S")
    doc_type = template.doc_type.upper()

    # Determine group key & next version (FR-4.4: never overwrite earlier version!)
    slug = re.sub(r"[^a-zA-Z0-9]+", "_", title.strip().lower()).strip("_")[:60] or doc_type.lower()
    group_key = doc_group_key or f"{doc_type.lower()}_{slug}"
    max_ver = (
        db.query(func.max(GeneratedDocument.version))
        .filter(GeneratedDocument.case_id == case.id, GeneratedDocument.doc_group_key == group_key)
        .scalar()
        or 0
    )
    version = int(max_ver) + 1

    # Output folder strictly separate from assigned evidence folder (FR-12.6)
    case_out_dir = OUTPUT_DOCS_DIR / f"case_{case.id}"
    case_out_dir.mkdir(parents=True, exist_ok=True)
    base_stem = f"{group_key}_v{version}_{ts_file}"

    # FR-4.3 EXACT metadata distinction:
    # - REPORT: case number, source file names + SHA-256 hashes, user, timestamp, AND exact disclaimer.
    # - LETTER & EMAIL_DRAFT: case number, user, timestamp — NO source file names, NO hashes, NO disclaimer!
    is_report = doc_type == "REPORT"
    meta_line = f"Case No: {case.crime_number} | Generated by: {user.full_name} ({user.username}) | Timestamp: {ts_str} | Version: v{version}"

    source_files: list[dict[str, str]] = []
    if is_report:
        evs = db.query(EvidenceFile).filter(EvidenceFile.case_id == case.id).order_by(EvidenceFile.id.asc()).all()
        source_files = [{"file_name": e.file_name, "sha256_hash": e.sha256_hash} for e in evs if e.sha256_hash]

    pdf_path = docx_path = txt_path = None
    pdf_sha = docx_sha = txt_sha = None

    if doc_type in ("REPORT", "LETTER"):
        p_pdf = case_out_dir / f"{base_stem}.pdf"
        p_docx = case_out_dir / f"{base_stem}.docx"
        _write_pdf(title, rendered_body, meta_line, p_pdf, is_report, source_files, REPORT_DISCLAIMER if is_report else "")
        _write_docx(title, rendered_body, meta_line, p_docx, is_report, source_files, REPORT_DISCLAIMER if is_report else "")
        pdf_path, pdf_sha = str(p_pdf), _sha256_file(p_pdf)
        docx_path, docx_sha = str(p_docx), _sha256_file(p_docx)
    else:
        # EMAIL_DRAFT: plain text only (FR-12.4, FR-12.5 — never sends emails!)
        p_txt = case_out_dir / f"{base_stem}.txt"
        plain_email = f"{meta_line}\n\n{rendered_body}\n"
        p_txt.write_text(plain_email, encoding="utf-8")
        txt_path, txt_sha = str(p_txt), _sha256_file(p_txt)

    rec = GeneratedDocument(
        case_id=case.id,
        doc_group_key=group_key,
        version=version,
        doc_type=doc_type,
        title=title,
        language=template.language,
        template_id=template.id,
        pdf_path=pdf_path,
        pdf_sha256=pdf_sha,
        docx_path=docx_path,
        docx_sha256=docx_sha,
        txt_path=txt_path,
        txt_sha256=txt_sha,
        source_files_json=source_files if is_report else [],
        disclaimer_included=is_report,
        model_version=model_version,
        generated_by_user_id=user.id,
        generated_by_username=user.username,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)

    return {
        "status": "generated",
        "document": {
            "id": rec.id,
            "case_id": rec.case_id,
            "doc_group_key": rec.doc_group_key,
            "version": rec.version,
            "doc_type": rec.doc_type,
            "title": rec.title,
            "language": rec.language,
            "pdf_sha256": rec.pdf_sha256,
            "docx_sha256": rec.docx_sha256,
            "txt_sha256": rec.txt_sha256,
            "has_pdf": bool(rec.pdf_path),
            "has_docx": bool(rec.docx_path),
            "has_txt": bool(rec.txt_path),
            "source_files_included": bool(is_report),
            "disclaimer_included": bool(is_report),
            "generated_by": rec.generated_by_username,
            "model_version": rec.model_version,
            "created_at": rec.created_at.isoformat(),
            "preview_text": rendered_body,
        },
    }
