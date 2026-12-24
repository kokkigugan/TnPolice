"""Administrator PII anonymisation & export tool (FR-15.6).

Redacts personal and identifying details (names, phone numbers, IMEIs, IMSIs,
bank account numbers, Aadhaar/PAN/ID numbers, email addresses, IP addresses,
addresses) before any case data can ever be exported to the development team.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from backend.config import ANONYMISED_EXPORTS_DIR
from backend.models import (
    AnonymisedExport,
    BankTransaction,
    CafRecord,
    Case,
    CdrRecord,
    ChatMessage,
    IpdrRecord,
    User,
)

PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[-\s]?)?[6-9]\d{9}(?!\d)")
IMEI_RE = re.compile(r"(?<!\d)\d{15}(?!\d)")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
AADHAAR_RE = re.compile(r"(?<!\d)\d{4}[-\s]?\d{4}[-\s]?\d{4}(?!\d)")
PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
ACCT_RE = re.compile(r"(?<!\d)\d{9,18}(?!\d)")


class AnonymiserContext:
    def __init__(self) -> None:
        self.maps: dict[str, dict[str, str]] = {
            "PHONE": {},
            "IMEI": {},
            "BANK_ACCOUNT": {},
            "NAME": {},
            "ADDRESS": {},
            "ID_NUMBER": {},
            "EMAIL": {},
            "IP": {},
            "IMSI": {},
        }
        self.counts: dict[str, int] = {k: 0 for k in self.maps}

    def token(self, kind: str, raw: str | None) -> str:
        if not raw:
            return ""
        key = str(raw).strip()
        if not key:
            return ""
        existing = self.maps[kind].get(key)
        if existing:
            return existing
        self.counts[kind] += 1
        tok = f"[{kind}_{self.counts[kind]:04d}]"
        self.maps[kind][key] = tok
        return tok

    def redact_free_text(self, text: str | None) -> str:
        if not text:
            return ""
        out = str(text)
        # First replace known names/addresses
        for raw_name, tok in self.maps["NAME"].items():
            if len(raw_name) >= 3:
                out = re.sub(re.escape(raw_name), tok, out, flags=re.IGNORECASE)
        for raw_addr, tok in self.maps["ADDRESS"].items():
            if len(raw_addr) >= 6:
                out = re.sub(re.escape(raw_addr), tok, out, flags=re.IGNORECASE)
        out = EMAIL_RE.sub(lambda m: self.token("EMAIL", m.group(0)), out)
        out = PAN_RE.sub(lambda m: self.token("ID_NUMBER", m.group(0)), out)
        out = AADHAAR_RE.sub(lambda m: self.token("ID_NUMBER", m.group(0)), out)
        out = IP_RE.sub(lambda m: self.token("IP", m.group(0)), out)
        out = IMEI_RE.sub(lambda m: self.token("IMEI", m.group(0)), out)
        out = PHONE_RE.sub(lambda m: self.token("PHONE", m.group(0)), out)
        out = ACCT_RE.sub(lambda m: self.token("BANK_ACCOUNT", m.group(0)), out)
        return out


def build_anonymised_case_payload(db: Session, case: Case) -> tuple[dict[str, Any], dict[str, int]]:
    ctx = AnonymiserContext()

    # Pre-register names and addresses from CAF so free-text chat/narration redacts them too
    cafs = db.query(CafRecord).filter(CafRecord.case_id == case.id).all()
    for c in cafs:
        if c.subscriber_name:
            ctx.token("NAME", c.subscriber_name)
        if c.father_spouse_name:
            ctx.token("NAME", c.father_spouse_name)
        if c.address:
            ctx.token("ADDRESS", c.address)

    cdrs = db.query(CdrRecord).filter(CdrRecord.case_id == case.id).limit(5000).all()
    ipdrs = db.query(IpdrRecord).filter(IpdrRecord.case_id == case.id).limit(5000).all()
    txns = db.query(BankTransaction).filter(BankTransaction.case_id == case.id).limit(5000).all()
    msgs = db.query(ChatMessage).filter(ChatMessage.case_id == case.id).order_by(ChatMessage.id.asc()).all()

    payload = {
        "schema_version": "1.0",
        "anonymised": True,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "case_metadata": {
            "case_ref": f"[CASE_{case.id:04d}]",
            "district": "[DISTRICT_REDACTED]",
            "station": "[STATION_REDACTED]",
            "incident_date": str(case.incident_date) if case.incident_date else None,
            "description": ctx.redact_free_text(case.description),
        },
        "cdr_records": [
            {
                "calling_number": ctx.token("PHONE", r.calling_number),
                "called_number": ctx.token("PHONE", r.called_number),
                "call_datetime": r.call_datetime.isoformat() if r.call_datetime else None,
                "duration_seconds": r.duration_seconds,
                "call_type": r.call_type,
                "imei": ctx.token("IMEI", r.imei),
                "imsi": ctx.token("IMSI", r.imsi),
                "tower_location": "[LOCATION_REDACTED]" if r.tower_location else "",
            }
            for r in cdrs
        ],
        "ipdr_records": [
            {
                "phone_number": ctx.token("PHONE", r.phone_number),
                "source_ip": ctx.token("IP", r.source_ip),
                "source_port": r.source_port,
                "destination_ip": ctx.token("IP", r.destination_ip),
                "destination_port": r.destination_port,
                "public_ip": ctx.token("IP", r.public_ip),
                "session_start": r.session_start.isoformat() if r.session_start else None,
                "session_end": r.session_end.isoformat() if r.session_end else None,
                "data_volume_bytes": r.data_volume_bytes,
            }
            for r in ipdrs
        ],
        "caf_records": [
            {
                "phone_number": ctx.token("PHONE", c.phone_number),
                "subscriber_name": ctx.token("NAME", c.subscriber_name),
                "father_spouse_name": ctx.token("NAME", c.father_spouse_name),
                "dob": "[DOB_REDACTED]" if c.dob else "",
                "address": ctx.token("ADDRESS", c.address),
                "id_type": c.id_type,
                "id_number": ctx.token("ID_NUMBER", c.id_number),
                "imei_at_activation": ctx.token("IMEI", c.imei_at_activation),
                "operator": c.operator,
                "circle": c.circle,
            }
            for c in cafs
        ],
        "bank_transactions": [
            {
                "bank_name": t.bank_name,
                "account_number": ctx.token("BANK_ACCOUNT", t.account_number),
                "txn_datetime": t.txn_datetime.isoformat() if t.txn_datetime else None,
                "narration": ctx.redact_free_text(t.narration),
                "debit": t.debit,
                "credit": t.credit,
                "mode": t.mode,
                "counterparty": ctx.token("NAME", t.counterparty) if t.counterparty else "",
                "upi_reference": ctx.token("ID_NUMBER", t.upi_reference) if t.upi_reference else "",
            }
            for t in txns
        ],
        "chat_interactions": [
            {
                "role": m.role,
                "language": m.language,
                "content": ctx.redact_free_text(m.content),
            }
            for m in msgs
        ],
        "redaction_summary": ctx.counts,
    }
    return payload, ctx.counts


def export_anonymised_case(db: Session, case: Case, admin_user: User) -> AnonymisedExport:
    payload, counts = build_anonymised_case_payload(db, case)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    out_file = ANONYMISED_EXPORTS_DIR / f"anonymised_case_{case.id}_{ts}.json"
    raw = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
    out_file.write_bytes(raw)
    sha = hashlib.sha256(raw).hexdigest()

    rec = AnonymisedExport(
        case_id=case.id,
        exported_by_user_id=admin_user.id,
        exported_by_username=admin_user.username,
        export_file_path=str(out_file),
        export_sha256=sha,
        redaction_counts_json=counts,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    return rec
