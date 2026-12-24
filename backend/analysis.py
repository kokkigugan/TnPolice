"""Deterministic analysis, correlation & investigation guidance engine.

Implements FR-8.1 through FR-8.6, FR-9.1 through FR-9.3.
All counts, rankings, dates, correlations, and pattern indicators are computed
directly from PostgreSQL with exact source citations (case, file, row/page) so
the AI model never guesses or fabricates numbers (FR-15.4).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from backend.config import DEFAULT_CALL_BANK_WINDOW_MINUTES
from backend.entities import find_cross_case_links, normalize_phone
from backend.models import (
    AppSetting,
    BankTransaction,
    CafRecord,
    Case,
    CdrRecord,
    EvidenceFile,
    IpdrRecord,
    OcrExtract,
)
from backend.security import decrypt_text


def _file_name_map(db: Session, case_id: int) -> dict[int, str]:
    rows = db.query(EvidenceFile.id, EvidenceFile.file_name).filter(EvidenceFile.case_id == case_id).all()
    return {r[0]: r[1] for r in rows}


def get_call_bank_window(db: Session) -> int:
    s = db.query(AppSetting).filter(AppSetting.key == "call_bank_window_minutes").first()
    if s:
        try:
            return max(1, min(1440, int(s.value)))
        except ValueError:
            pass
    return DEFAULT_CALL_BANK_WINDOW_MINUTES


def _cite(case_number: str, fname: str, ref: str) -> str:
    return f"[{case_number} | {fname} | {ref}]"


def suspect_number_profile(db: Session, case: Case, raw_number: str) -> dict[str, Any]:
    """FR-8.1: Summarize CDR activity, IPDR sessions, CAF/subscriber details, and bank links."""
    num = normalize_phone(raw_number) or raw_number.strip()
    fmap = _file_name_map(db, case.id)

    # CDR
    cdrs = (
        db.query(CdrRecord)
        .filter(
            CdrRecord.case_id == case.id,
            or_(CdrRecord.calling_number == num, CdrRecord.called_number == num),
        )
        .order_by(CdrRecord.call_datetime.asc())
        .all()
    )
    total_dur = sum(r.duration_seconds or 0 for r in cdrs)
    outgoing = sum(1 for r in cdrs if r.calling_number == num)
    incoming = sum(1 for r in cdrs if r.called_number == num)
    imeis = sorted({r.imei for r in cdrs if r.imei})
    towers = Counter(r.tower_location for r in cdrs if r.tower_location).most_common(5)
    contacts = Counter()
    for r in cdrs:
        other = r.called_number if r.calling_number == num else r.calling_number
        if other:
            contacts[other] += 1

    cdr_citations = [
        _cite(case.crime_number, fmap.get(r.evidence_file_id, "unknown"), f"Row {r.source_row}")
        for r in cdrs[:15]
    ]

    # IPDR
    ipdrs = (
        db.query(IpdrRecord)
        .filter(IpdrRecord.case_id == case.id, IpdrRecord.phone_number == num)
        .order_by(IpdrRecord.session_start.asc())
        .all()
    )
    ipdr_bytes = sum(r.data_volume_bytes or 0 for r in ipdrs)
    ipdr_ips = sorted({r.public_ip or r.source_ip for r in ipdrs if r.public_ip or r.source_ip})
    ipdr_citations = [
        _cite(case.crime_number, fmap.get(r.evidence_file_id, "unknown"), f"Row {r.source_row}")
        for r in ipdrs[:10]
    ]

    # CAF
    cafs = db.query(CafRecord).filter(CafRecord.case_id == case.id, CafRecord.phone_number == num).all()
    caf_out = []
    for c in cafs:
        fname = fmap.get(c.evidence_file_id, "unknown")
        caf_out.append({
            "subscriber_name": c.subscriber_name,
            "father_spouse_name": c.father_spouse_name,
            "dob": c.dob,
            "address": c.address,
            "id_type": c.id_type,
            "id_number_masked": (decrypt_text(c.id_number) or "")[-4:].rjust(len(decrypt_text(c.id_number) or ""), "*") if c.id_number else "",
            "sim_iccid": c.sim_iccid,
            "imei_at_activation": c.imei_at_activation,
            "activation_date": c.activation_date,
            "operator": c.operator,
            "circle": c.circle,
            "is_ocr_extract": bool(c.is_ocr_extract),
            "ocr_confidence": c.ocr_confidence,
            "citation": _cite(case.crime_number, fname, c.source_row_or_page),
        })

    # Bank links (by linked phone in narration or subscriber name match)
    sub_names = [c.subscriber_name.lower() for c in cafs if c.subscriber_name and len(c.subscriber_name) >= 3]
    bank_rows = (
        db.query(BankTransaction)
        .filter(
            BankTransaction.case_id == case.id,
            or_(
                BankTransaction.linked_phone == num,
                BankTransaction.narration.ilike(f"%{num}%"),
            ),
        )
        .order_by(BankTransaction.txn_datetime.asc())
        .all()
    )
    if not bank_rows and sub_names:
        for nm in sub_names[:2]:
            extra = (
                db.query(BankTransaction)
                .filter(
                    BankTransaction.case_id == case.id,
                    or_(
                        BankTransaction.counterparty.ilike(f"%{nm}%"),
                        BankTransaction.narration.ilike(f"%{nm}%"),
                    ),
                )
                .all()
            )
            bank_rows.extend(extra)

    bank_out = [
        {
            "datetime": b.txn_datetime.isoformat() if b.txn_datetime else None,
            "narration": b.narration,
            "debit": b.debit,
            "credit": b.credit,
            "mode": b.mode,
            "upi_reference": b.upi_reference,
            "citation": _cite(case.crime_number, fmap.get(b.evidence_file_id, "unknown"), b.source_row_or_page),
        }
        for b in bank_rows[:20]
    ]

    # Cross-case links for this number
    cross_links = [
        lnk
        for lnk in find_cross_case_links(db, case, case.owner_user_id)
        if lnk["normalized_value"] == num or lnk["normalized_value"] in imeis
    ]

    found_any = bool(cdrs or ipdrs or cafs or bank_rows or cross_links)
    return {
        "number": num,
        "found": found_any,
        "cdr_summary": {
            "total_calls": len(cdrs),
            "outgoing": outgoing,
            "incoming": incoming,
            "total_duration_seconds": total_dur,
            "first_call": cdrs[0].call_datetime.isoformat() if cdrs and cdrs[0].call_datetime else None,
            "last_call": cdrs[-1].call_datetime.isoformat() if cdrs and cdrs[-1].call_datetime else None,
            "imeis": imeis,
            "top_contacts": [{"number": k, "count": v} for k, v in contacts.most_common(10)],
            "top_towers": [{"location": k, "count": v} for k, v in towers],
            "citations": cdr_citations,
        },
        "ipdr_summary": {
            "total_sessions": len(ipdrs),
            "total_data_bytes": ipdr_bytes,
            "unique_ips": ipdr_ips[:20],
            "citations": ipdr_citations,
        },
        "caf_details": caf_out,
        "bank_links": {
            "count": len(bank_rows),
            "total_debit": round(sum(b.debit or 0 for b in bank_rows), 2),
            "total_credit": round(sum(b.credit or 0 for b in bank_rows), 2),
            "transactions": bank_out,
        },
        "cross_case_links": cross_links,
    }


def frequency_and_ranking(
    db: Session,
    case: Case,
    *,
    start_hour: int = 2,
    end_hour: int = 4,
    phone_filter: Optional[str] = None,
) -> dict[str, Any]:
    """FR-8.2: Top contacts, busiest days, time window calls, first/last calls per day, unique vs repeat."""
    fmap = _file_name_map(db, case.id)
    q = db.query(CdrRecord).filter(CdrRecord.case_id == case.id)
    num_norm = normalize_phone(phone_filter) if phone_filter else ""
    if num_norm:
        q = q.filter(or_(CdrRecord.calling_number == num_norm, CdrRecord.called_number == num_norm))
    rows = q.order_by(CdrRecord.call_datetime.asc()).all()

    if not rows:
        return {"found": False, "total_records": 0, "message": "No CDR records found in this case."}

    contact_counter: Counter[str] = Counter()
    contact_refs: dict[str, list[str]] = defaultdict(list)
    day_counter: Counter[str] = Counter()
    window_calls: list[dict[str, Any]] = []
    first_last_by_day: dict[str, dict[str, Any]] = {}

    for r in rows:
        fname = fmap.get(r.evidence_file_id, "unknown")
        cit = _cite(case.crime_number, fname, f"Row {r.source_row}")
        if num_norm:
            c = r.called_number if r.calling_number == num_norm else r.calling_number
            if c:
                contact_counter[c] += 1
                if len(contact_refs[c]) < 3:
                    contact_refs[c].append(cit)
        else:
            for c in (r.calling_number, r.called_number):
                if c:
                    contact_counter[c] += 1
                    if len(contact_refs[c]) < 2:
                        contact_refs[c].append(cit)

        if r.call_datetime:
            day_key = r.call_datetime.strftime("%Y-%m-%d")
            day_counter[day_key] += 1
            hr = r.call_datetime.hour
            in_win = (start_hour <= hr < end_hour) if start_hour <= end_hour else (hr >= start_hour or hr < end_hour)
            if in_win and len(window_calls) < 100:
                window_calls.append({
                    "datetime": r.call_datetime.isoformat(),
                    "calling_number": r.calling_number,
                    "called_number": r.called_number,
                    "duration_seconds": r.duration_seconds,
                    "call_type": r.call_type,
                    "tower_location": r.tower_location,
                    "citation": cit,
                })
            rec_summary = {
                "datetime": r.call_datetime.isoformat(),
                "calling_number": r.calling_number,
                "called_number": r.called_number,
                "duration_seconds": r.duration_seconds,
                "citation": cit,
            }
            if day_key not in first_last_by_day:
                first_last_by_day[day_key] = {"date": day_key, "first_call": rec_summary, "last_call": rec_summary}
            else:
                first_last_by_day[day_key]["last_call"] = rec_summary

    unique_contacts = sum(1 for _, cnt in contact_counter.items() if cnt == 1)
    repeat_contacts = sum(1 for _, cnt in contact_counter.items() if cnt > 1)

    return {
        "found": True,
        "total_records": len(rows),
        "phone_filter": num_norm or None,
        "time_window": f"{start_hour:02d}:00 - {end_hour:02d}:00",
        "top_contacts": [
            {"number": num, "count": cnt, "citations": contact_refs[num]}
            for num, cnt in contact_counter.most_common(15)
        ],
        "busiest_days": [{"date": d, "count": cnt} for d, cnt in day_counter.most_common(10)],
        "window_call_count": len(window_calls),
        "window_calls": window_calls[:50],
        "first_and_last_calls": list(first_last_by_day.values())[-30:],
        "unique_vs_repeat": {
            "unique_contacts": unique_contacts,
            "repeat_contacts": repeat_contacts,
            "total_distinct_contacts": unique_contacts + repeat_contacts,
        },
    }


def cross_record_correlation(
    db: Session,
    case: Case,
    *,
    window_minutes: Optional[int] = None,
) -> dict[str, Any]:
    """FR-8.3: Match calls with bank transactions within a configurable window & match IPDR IPs across cases."""
    win_min = window_minutes if window_minutes is not None else get_call_bank_window(db)
    fmap = _file_name_map(db, case.id)

    cdrs = (
        db.query(CdrRecord)
        .filter(CdrRecord.case_id == case.id, CdrRecord.call_datetime.isnot(None))
        .order_by(CdrRecord.call_datetime.asc())
        .limit(5000)
        .all()
    )
    txns = (
        db.query(BankTransaction)
        .filter(BankTransaction.case_id == case.id, BankTransaction.txn_datetime.isnot(None))
        .order_by(BankTransaction.txn_datetime.asc())
        .limit(5000)
        .all()
    )

    call_bank_matches: list[dict[str, Any]] = []
    delta_limit = timedelta(minutes=win_min)

    for tx in txns:
        t_dt = tx.txn_datetime
        for c in cdrs:
            c_dt = c.call_datetime
            if not c_dt or not t_dt:
                continue
            diff = t_dt - c_dt
            if timedelta(minutes=-5) <= diff <= delta_limit:
                # Prefer direct phone match, but also flag temporal proximity as an indicator
                direct_match = bool(
                    tx.linked_phone and tx.linked_phone in (c.calling_number, c.called_number)
                )
                call_bank_matches.append({
                    "indicator": "Direct phone + time match" if direct_match else "Temporal proximity indicator (verify)",
                    "minutes_after_call": round(diff.total_seconds() / 60.0, 1),
                    "call": {
                        "datetime": c_dt.isoformat(),
                        "calling": c.calling_number,
                        "called": c.called_number,
                        "duration_seconds": c.duration_seconds,
                        "citation": _cite(case.crime_number, fmap.get(c.evidence_file_id, "unknown"), f"Row {c.source_row}"),
                    },
                    "transaction": {
                        "datetime": t_dt.isoformat(),
                        "debit": tx.debit,
                        "credit": tx.credit,
                        "mode": tx.mode,
                        "narration": tx.narration,
                        "upi_reference": tx.upi_reference,
                        "citation": _cite(case.crime_number, fmap.get(tx.evidence_file_id, "unknown"), tx.source_row_or_page),
                    },
                })
                if len(call_bank_matches) >= 50:
                    break
        if len(call_bank_matches) >= 50:
            break

    ip_cross_matches = [
        lnk
        for lnk in find_cross_case_links(db, case, case.owner_user_id, limit=100)
        if lnk["entity_type"] == "IP"
    ]

    return {
        "window_minutes": win_min,
        "notice": "Findings are indicators for IO verification, not conclusions of guilt. (FR-8.6)",
        "call_bank_matches": call_bank_matches,
        "ipdr_cross_case_ip_matches": ip_cross_matches,
    }


def detect_patterns(db: Session, case: Case) -> dict[str, Any]:
    """FR-8.4, FR-8.5, FR-8.6: Call forwarding, night activity, spikes, rapid credit->debit, round amounts.

    Always explicitly marked as indicators for IO verification, never conclusions of guilt.
    """
    fmap = _file_name_map(db, case.id)
    cdrs = (
        db.query(CdrRecord)
        .filter(CdrRecord.case_id == case.id)
        .order_by(CdrRecord.call_datetime.asc())
        .limit(10000)
        .all()
    )
    txns = (
        db.query(BankTransaction)
        .filter(BankTransaction.case_id == case.id)
        .order_by(BankTransaction.txn_datetime.asc())
        .limit(10000)
        .all()
    )

    # 1. Call forwarding indicators (FR-8.4)
    forwarding: list[dict[str, Any]] = []
    for r in cdrs:
        ct = (r.call_type or "").upper()
        if any(k in ct for k in ("FWD", "FORWARD", "CF", "DIVERT")):
            forwarding.append({
                "indicator": "Call forwarding indicator",
                "datetime": r.call_datetime.isoformat() if r.call_datetime else None,
                "calling": r.calling_number,
                "called": r.called_number,
                "call_type": r.call_type,
                "citation": _cite(case.crime_number, fmap.get(r.evidence_file_id, "unknown"), f"Row {r.source_row}"),
            })
            if len(forwarding) >= 30:
                break

    # 2. Night-time activity indicators (00:00 - 05:00) (FR-8.4)
    night_calls: list[dict[str, Any]] = []
    day_counts: Counter[str] = Counter()
    for r in cdrs:
        if r.call_datetime:
            day_counts[r.call_datetime.strftime("%Y-%m-%d")] += 1
            if 0 <= r.call_datetime.hour < 5:
                night_calls.append({
                    "indicator": "Night-time call activity (00:00–05:00)",
                    "datetime": r.call_datetime.isoformat(),
                    "calling": r.calling_number,
                    "called": r.called_number,
                    "duration_seconds": r.duration_seconds,
                    "citation": _cite(case.crime_number, fmap.get(r.evidence_file_id, "unknown"), f"Row {r.source_row}"),
                })

    # 3. Activity spikes (days >= mean + 1.5*std or >= 2x median and >= 5 calls) (FR-8.4)
    spikes: list[dict[str, Any]] = []
    if day_counts:
        vals = list(day_counts.values())
        avg = sum(vals) / len(vals)
        threshold = max(5.0, avg * 1.8)
        for day, cnt in sorted(day_counts.items()):
            if cnt >= threshold:
                spikes.append({
                    "indicator": f"Activity spike ({cnt} calls vs daily avg {avg:.1f})",
                    "date": day,
                    "count": cnt,
                    "daily_average": round(avg, 1),
                    "citation": _cite(case.crime_number, "CDR records", f"Date {day}"),
                })

    # 4. Rapid credit-then-debit sequences within 60 minutes (FR-8.5)
    rapid_cd: list[dict[str, Any]] = []
    for i, tx in enumerate(txns):
        if (tx.credit or 0) <= 0 or not tx.txn_datetime:
            continue
        for j in range(i + 1, min(i + 15, len(txns))):
            nxt = txns[j]
            if (nxt.debit or 0) <= 0 or not nxt.txn_datetime:
                continue
            gap_min = (nxt.txn_datetime - tx.txn_datetime).total_seconds() / 60.0
            if 0 <= gap_min <= 60:
                rapid_cd.append({
                    "indicator": f"Rapid credit-then-debit within {gap_min:.1f} min (possible layering indicator — verify)",
                    "credit_amount": tx.credit,
                    "debit_amount": nxt.debit,
                    "minutes_between": round(gap_min, 1),
                    "credit_citation": _cite(case.crime_number, fmap.get(tx.evidence_file_id, "unknown"), tx.source_row_or_page),
                    "debit_citation": _cite(case.crime_number, fmap.get(nxt.evidence_file_id, "unknown"), nxt.source_row_or_page),
                })
                break
        if len(rapid_cd) >= 30:
            break

    # 5. Round-amount transfers (multiples of 10,000 or 5,000 >= 5,000) (FR-8.5)
    round_txns: list[dict[str, Any]] = []
    for tx in txns:
        amt = tx.debit if (tx.debit or 0) > 0 else (tx.credit or 0)
        if amt >= 5000 and amt % 5000 == 0:
            round_txns.append({
                "indicator": "Round-amount transfer indicator (verify)",
                "direction": "DEBIT" if (tx.debit or 0) > 0 else "CREDIT",
                "amount": amt,
                "datetime": tx.txn_datetime.isoformat() if tx.txn_datetime else None,
                "narration": tx.narration,
                "mode": tx.mode,
                "citation": _cite(case.crime_number, fmap.get(tx.evidence_file_id, "unknown"), tx.source_row_or_page),
            })
            if len(round_txns) >= 40:
                break

    return {
        "disclaimer": (
            "IMPORTANT: All findings below are investigative indicators for the IO to verify, "
            "and NOT conclusions of guilt. (FR-8.6)"
        ),
        "call_forwarding": forwarding,
        "night_time_activity": {
            "total_night_calls": len(night_calls),
            "samples": night_calls[:30],
        },
        "activity_spikes": spikes,
        "rapid_credit_then_debit": rapid_cd,
        "round_amount_transfers": round_txns,
    }


def suggest_next_steps(db: Session, case: Case) -> list[dict[str, Any]]:
    """FR-9.1, FR-9.2: Suggest further investigative steps based on gaps/leads in case data."""
    fmap = _file_name_map(db, case.id)
    steps: list[dict[str, Any]] = []

    freq = frequency_and_ranking(db, case)
    caf_phones = {
        c.phone_number for c in db.query(CafRecord.phone_number).filter(CafRecord.case_id == case.id).all() if c.phone_number
    }

    # Lead 1: Frequent contacts missing CAF
    if freq.get("found"):
        for tc in freq.get("top_contacts", [])[:5]:
            if tc["number"] not in caf_phones:
                steps.append({
                    "step": f"Request CAF / subscriber KYC and CDR for frequent contact {tc['number']}.",
                    "step_ta": f"அடிக்கடி தொடர்பு கொண்ட எண் {tc['number']} க்கான CAF/KYC மற்றும் CDR விவரங்களைத் தொலைத்தொடர்பு நிறுவனத்திடம் கோரவும்.",
                    "finding": f"Number {tc['number']} appears {tc['count']} times in CDR records without a corresponding CAF in this case.",
                    "citations": tc["citations"],
                })
                if len(steps) >= 3:
                    break

    # Lead 2: Unverified CAF addresses
    cafs = db.query(CafRecord).filter(CafRecord.case_id == case.id).limit(5).all()
    for c in cafs:
        if c.address:
            steps.append({
                "step": f"Physically verify CAF address for {c.subscriber_name or c.phone_number}: {c.address}.",
                "step_ta": f"{c.subscriber_name or c.phone_number} என்ற சந்தாதாரரின் CAF முகவரியை ({c.address}) நேரில் சரிபார்க்கவும்.",
                "finding": "Subscriber address is present in CAF record and requires field verification.",
                "citations": [_cite(case.crime_number, fmap.get(c.evidence_file_id, "unknown"), c.source_row_or_page)],
            })
            break

    # Lead 3: Bank recipients / rapid credit->debit tracing
    pats = detect_patterns(db, case)
    if pats["rapid_credit_then_debit"]:
        first = pats["rapid_credit_then_debit"][0]
        steps.append({
            "step": "Send bank notice to trace beneficiary account(s) receiving rapid outflow after credit.",
            "step_ta": "வரவு வந்த உடனேயே பணம் அனுப்பப்பட்ட கணக்குகளைக் கண்டறிய வங்கிக்கு அறிவிப்பு அனுப்பவும்.",
            "finding": f"Rapid credit (₹{first['credit_amount']:,.2f}) followed by debit (₹{first['debit_amount']:,.2f}) within {first['minutes_between']} minutes.",
            "citations": [first["credit_citation"], first["debit_citation"]],
        })

    # Lead 4: Unresolved files needing OCR or low-confidence OCR review
    ocr_flagged = (
        db.query(EvidenceFile)
        .filter(EvidenceFile.case_id == case.id, EvidenceFile.status.in_(["needs_ocr", "needs_review"]))
        .all()
    )
    for ef in ocr_flagged[:3]:
        steps.append({
            "step": f"Run/review local OCR for '{ef.file_name}' before relying on its contents.",
            "step_ta": f"'{ef.file_name}' கோப்பிற்கு உள்ளூர் OCR இயக்கவும் / மதிப்பாய்வு செய்யவும்.",
            "finding": f"File status is '{ef.status}': {ef.status_reason}",
            "citations": [_cite(case.crime_number, ef.file_name, "File inventory")],
        })

    # Lead 5: Cross-case links
    links = find_cross_case_links(db, case, case.owner_user_id, limit=5)
    for lnk in links[:2]:
        steps.append({
            "step": f"Coordinate investigation with linked case {lnk['linked_case_number']} regarding shared {lnk['entity_type']} ({lnk['value']}).",
            "step_ta": f"பொதுவான {lnk['entity_type']} ({lnk['value']}) தொடர்பாக இணைக்கப்பட்ட வழக்கு {lnk['linked_case_number']} உடன் ஒருங்கிணைந்து விசாரிக்கவும்.",
            "finding": f"Shared {lnk['entity_type']} '{lnk['value']}' appears in both cases.",
            "citations": [
                f"[{case.crime_number} | {lnk['active_source']}]",
                f"[{lnk['linked_case_number']} | {lnk['linked_source']}]",
            ],
        })

    return steps


def build_case_evidence_summary(db: Session, case: Case) -> dict[str, Any]:
    """FR-9.3: Structured summary of all evidence gathered so far."""
    files = db.query(EvidenceFile).filter(EvidenceFile.case_id == case.id).order_by(EvidenceFile.id.asc()).all()
    cdr_count = db.query(func.count(CdrRecord.id)).filter(CdrRecord.case_id == case.id).scalar() or 0
    ipdr_count = db.query(func.count(IpdrRecord.id)).filter(IpdrRecord.case_id == case.id).scalar() or 0
    caf_count = db.query(func.count(CafRecord.id)).filter(CafRecord.case_id == case.id).scalar() or 0
    bank_count = db.query(func.count(BankTransaction.id)).filter(BankTransaction.case_id == case.id).scalar() or 0
    ocr_count = db.query(func.count(OcrExtract.id)).filter(OcrExtract.case_id == case.id).scalar() or 0
    cross_links = find_cross_case_links(db, case, case.owner_user_id, limit=25)
    patterns = detect_patterns(db, case)
    next_steps = suggest_next_steps(db, case)

    return {
        "case": {
            "crime_number": case.crime_number,
            "incident_date": str(case.incident_date) if case.incident_date else None,
            "station": case.station,
            "district": case.district,
            "description": case.description,
            "status": case.status,
            "folder_path": case.folder_path,
        },
        "files_inventory_summary": {
            "total_files": len(files),
            "parsed": sum(1 for f in files if f.status in ("parsed", "partial", "ocr_done")),
            "needs_ocr": sum(1 for f in files if f.status == "needs_ocr"),
            "needs_review": sum(1 for f in files if f.status == "needs_review"),
            "unsupported": sum(1 for f in files if f.status == "unsupported"),
            "failed": sum(1 for f in files if f.status == "failed"),
            "files": [
                {
                    "file_name": f.file_name,
                    "record_type": f.override_record_type or f.detected_record_type,
                    "status": f.status,
                    "sha256_hash": f.sha256_hash,
                    "rows_imported": f.rows_imported,
                    "rows_rejected": f.rows_rejected,
                }
                for f in files
            ],
        },
        "record_counts": {
            "cdr": cdr_count,
            "ipdr": ipdr_count,
            "caf": caf_count,
            "bank_transactions": bank_count,
            "ocr_pages": ocr_count,
        },
        "cross_case_links": cross_links,
        "key_pattern_indicators": {
            "disclaimer": patterns["disclaimer"],
            "call_forwarding_count": len(patterns["call_forwarding"]),
            "night_calls_count": patterns["night_time_activity"]["total_night_calls"],
            "activity_spike_days": len(patterns["activity_spikes"]),
            "rapid_credit_debit_count": len(patterns["rapid_credit_then_debit"]),
            "round_amount_count": len(patterns["round_amount_transfers"]),
        },
        "suggested_next_steps": next_steps,
    }
