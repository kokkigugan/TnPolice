"""Automated Unified Investigation Timeline Engine (INVESTIGATE-AI).

Chronologically merges CDR calls, IPDR internet sessions, Bank transactions,
and CAF activations from PostgreSQL, highlighting:
- Cross-domain rapid bursts (e.g. Call -> IP -> Bank Credit -> Bank Debit within 60 min)
- Unexplained time gaps (> 24 hours between recorded activities)
- Potential conflicts (e.g. call forwarding or rapid tower jumps)
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from backend.models import (
    BankTransaction,
    CafRecord,
    Case,
    CdrRecord,
    EvidenceFile,
    IpdrRecord,
)


def build_unified_timeline(db: Session, case: Case, limit: int = 300) -> dict[str, Any]:
    fmap = {f.id: f.file_name for f in db.query(EvidenceFile.id, EvidenceFile.file_name).filter(EvidenceFile.case_id == case.id).all()}
    events: list[dict[str, Any]] = []

    # CDR events
    for r in db.query(CdrRecord).filter(CdrRecord.case_id == case.id, CdrRecord.call_datetime.isnot(None)).order_by(CdrRecord.call_datetime.asc()).limit(400).all():
        dt = r.call_datetime
        flag = "FORWARDING" if any(k in (r.call_type or "").upper() for k in ("FWD", "FORWARD", "DIVERT")) else ("NIGHT" if 0 <= dt.hour < 5 else "")
        events.append({
            "id": f"cdr-{r.id}",
            "timestamp": dt.isoformat(),
            "_ts": dt,
            "domain": "TELECOM_CDR",
            "title": f"{r.call_type or 'CALL'}: {r.calling_number} → {r.called_number}",
            "detail": f"Duration: {r.duration_seconds}s | Tower: {r.tower_location or 'N/A'} | IMEI: {r.imei or 'N/A'}",
            "location": r.tower_location or "",
            "citation": f"[{case.crime_number} | {fmap.get(r.evidence_file_id, 'cdr')} | Row {r.source_row}]",
            "flags": [flag] if flag else [],
        })

    # IPDR events
    for ip in db.query(IpdrRecord).filter(IpdrRecord.case_id == case.id, IpdrRecord.session_start.isnot(None)).order_by(IpdrRecord.session_start.asc()).limit(200).all():
        dt = ip.session_start
        events.append({
            "id": f"ipdr-{ip.id}",
            "timestamp": dt.isoformat(),
            "_ts": dt,
            "domain": "INTERNET_IPDR",
            "title": f"IP Session: {ip.source_ip}:{ip.source_port} → {ip.destination_ip}:{ip.destination_port}",
            "detail": f"Phone: {ip.phone_number or 'N/A'} | Public NAT: {ip.public_ip or 'N/A'} | Volume: {(ip.data_volume_bytes or 0)/1024:.1f} KB",
            "location": ip.public_ip or "",
            "citation": f"[{case.crime_number} | {fmap.get(ip.evidence_file_id, 'ipdr')} | Row {ip.source_row}]",
            "flags": [],
        })

    # Bank transactions
    for tx in db.query(BankTransaction).filter(BankTransaction.case_id == case.id, BankTransaction.txn_datetime.isnot(None)).order_by(BankTransaction.txn_datetime.asc()).limit(300).all():
        dt = tx.txn_datetime
        amt = tx.credit if (tx.credit or 0) > 0 else (tx.debit or 0)
        direction = "CREDIT" if (tx.credit or 0) > 0 else "DEBIT"
        flags = []
        if amt >= 5000 and amt % 5000 == 0:
            flags.append("ROUND_AMOUNT")
        events.append({
            "id": f"bank-{tx.id}",
            "timestamp": dt.isoformat(),
            "_ts": dt,
            "domain": "FINANCIAL_BANK",
            "title": f"{direction} ₹{amt:,.2f} ({tx.mode or 'TXN'})",
            "detail": f"{tx.narration or ''} | Ref: {tx.upi_reference or 'N/A'}",
            "location": tx.bank_name or "",
            "citation": f"[{case.crime_number} | {fmap.get(tx.evidence_file_id, 'bank')} | {tx.source_row_or_page}]",
            "flags": flags,
        })

    # CAF activations (if parseable date)
    for caf in db.query(CafRecord).filter(CafRecord.case_id == case.id).limit(100).all():
        if not caf.activation_date:
            continue
        parsed_dt = None
        for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
            try:
                parsed_dt = datetime.strptime(caf.activation_date.strip()[:10], fmt)
                break
            except Exception:
                continue
        if parsed_dt:
            from datetime import timezone
            parsed_dt = parsed_dt.replace(tzinfo=timezone.utc)
            events.append({
                "id": f"caf-{caf.id}",
                "timestamp": parsed_dt.isoformat(),
                "_ts": parsed_dt,
                "domain": "SUBSCRIBER_CAF",
                "title": f"SIM Activated: {caf.phone_number} ({caf.operator or ''})",
                "detail": f"Subscriber: {caf.subscriber_name} | Address: {caf.address or 'N/A'}",
                "location": caf.circle or "",
                "citation": f"[{case.crime_number} | {fmap.get(caf.evidence_file_id, 'caf')} | {caf.source_row_or_page}]",
                "flags": ["OCR_EXTRACT"] if caf.is_ocr_extract else [],
            })

    events.sort(key=lambda e: e["_ts"])

    # Detect gaps (> 24h), tower jumps (< 30m different tower), and cross-domain bursts (within 60m)
    gaps: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    bursts: list[dict[str, Any]] = []

    for i in range(1, len(events)):
        prev_e = events[i - 1]
        curr_e = events[i]
        diff_min = (curr_e["_ts"] - prev_e["_ts"]).total_seconds() / 60.0

        if diff_min >= 24 * 60:
            hours = round(diff_min / 60.0, 1)
            gaps.append({
                "from_timestamp": prev_e["timestamp"],
                "to_timestamp": curr_e["timestamp"],
                "hours": hours,
                "note": f"Unexplained {hours}h gap between {prev_e['domain']} and {curr_e['domain']}.",
            })
            curr_e["flags"].append(f"GAP_{int(hours)}H")

        if (
            prev_e["domain"] == "TELECOM_CDR"
            and curr_e["domain"] == "TELECOM_CDR"
            and prev_e["location"]
            and curr_e["location"]
            and prev_e["location"] != curr_e["location"]
            and 0 <= diff_min <= 30
        ):
            conflicts.append({
                "timestamp": curr_e["timestamp"],
                "type": "RAPID_TOWER_CHANGE",
                "note": f"Different towers within {diff_min:.0f} min: '{prev_e['location']}' → '{curr_e['location']}' (verify device/call forwarding).",
                "citations": [prev_e["citation"], curr_e["citation"]],
            })
            curr_e["flags"].append("TOWER_JUMP")

        if prev_e["domain"] != curr_e["domain"] and 0 <= diff_min <= 60:
            if {prev_e["domain"], curr_e["domain"]} & {"FINANCIAL_BANK"}:
                bursts.append({
                    "timestamp": curr_e["timestamp"],
                    "minutes_apart": round(diff_min, 1),
                    "domains": [prev_e["domain"], curr_e["domain"]],
                    "note": f"Cross-domain activity within {diff_min:.1f} min: {prev_e['title']} → {curr_e['title']}",
                    "citations": [prev_e["citation"], curr_e["citation"]],
                })

    # Strip internal _ts before JSON serialization
    out_events = [{k: v for k, v in e.items() if k != "_ts"} for e in events[:limit]]
    return {
        "total_events": len(events),
        "events": out_events,
        "gaps": gaps[:20],
        "conflicts": conflicts[:20],
        "cross_domain_bursts": bursts[:25],
        "notice": "Timeline highlights indicators & gaps for IO verification — NOT conclusions of guilt.",
    }
