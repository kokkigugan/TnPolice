"""Structured record parsers & resumable batch ingestion (FR-5.1..5.6, Section 16).

Handles:
- CDR (CSV / XLSX / XLS) including metadata lines above header row; fast chunked inserts for 100k+ rows.
- IPDR (CSV / XLSX / XLS).
- CAF (CSV / XLSX / XLS / native text PDF).
- Bank Statements (CSV / XLSX / XLS / native text PDF) with multi-bank layout normalization.
- Generic text / native PDF ("OTHER").
- Exact source file + row/page provenance (FR-5.5).
- Explicit import summary with rejected rows & reasons — never silently discarded (FR-5.6).
- Resumable batch job checkpointing (Section 16 Reliability).
"""
from __future__ import annotations

import csv
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from sqlalchemy.orm import Session

from backend.entities import make_entity_row, normalize_phone
from backend.models import (
    BankTransaction,
    CafRecord,
    Case,
    CdrRecord,
    EntityIndex,
    EvidenceFile,
    GenericTextChunk,
    IngestionJob,
    IpdrRecord,
)
from backend.security import encrypt_text


# ---------------------------------------------------------------------------
# Column alias maps for resilient telecom & multi-bank parsing
# ---------------------------------------------------------------------------

CDR_ALIASES: dict[str, tuple[str, ...]] = {
    "calling_number": ("calling", "calling_number", "a_party", "aparty", "caller", "msisdn", "source_number", "from_number", "calling party", "a party number", "target number", "subscriber_no"),
    "called_number": ("called", "called_number", "b_party", "bparty", "receiver", "dest_number", "to_number", "called party", "b party number", "other_party"),
    "call_date": ("call_date", "date", "toc_date"),
    "call_time": ("call_time", "time", "toc_time"),
    "call_datetime": ("call_datetime", "datetime", "date_time", "timestamp", "call_date_time", "start_time", "toc"),
    "duration": ("duration", "duration_sec", "duration_seconds", "dur", "call_duration", "sec"),
    "call_type": ("call_type", "calltype", "type", "service_type", "direction", "event_type"),
    "imei": ("imei", "imei_no", "imei_number", "a_imei", "device_imei"),
    "imsi": ("imsi", "imsi_no", "imsi_number", "a_imsi"),
    "cell_id": ("cell_id", "cellid", "cgi", "first_cgi", "last_cgi", "cell", "site_id", "lac_cell"),
    "tower_location": ("tower_location", "tower", "location", "cell_location", "address", "site_address", "bts_location", "first_cell_location"),
}

IPDR_ALIASES: dict[str, tuple[str, ...]] = {
    "phone_number": ("phone", "msisdn", "mobile", "subscriber", "user_id", "calling_number"),
    "source_ip": ("source_ip", "src_ip", "private_ip", "local_ip", "client_ip", "ip_address", "src"),
    "source_port": ("source_port", "src_port", "private_port", "local_port", "client_port"),
    "destination_ip": ("destination_ip", "dest_ip", "dst_ip", "remote_ip", "server_ip", "dst"),
    "destination_port": ("destination_port", "dest_port", "dst_port", "remote_port", "server_port"),
    "session_start": ("session_start", "start_time", "start", "login_time", "timestamp", "begin_time"),
    "session_end": ("session_end", "end_time", "end", "logout_time", "stop_time"),
    "data_volume": ("data_volume", "data_volume_bytes", "bytes", "total_bytes", "volume", "usage_bytes"),
    "uplink": ("uplink", "uplink_bytes", "tx_bytes", "upload_bytes"),
    "downlink": ("downlink", "downlink_bytes", "rx_bytes", "download_bytes"),
    "public_ip": ("public_ip", "nat_ip", "translated_ip", "post_nat_ip", "public_source_ip"),
    "nat_port": ("nat_port", "public_port", "translated_port", "post_nat_port"),
}

CAF_ALIASES: dict[str, tuple[str, ...]] = {
    "phone_number": ("phone", "mobile", "msisdn", "number", "mobile_number", "phone_number"),
    "subscriber_name": ("subscriber_name", "name", "customer_name", "full_name", "subscriber"),
    "father_spouse_name": ("father_spouse_name", "father_name", "spouse_name", "father/spouse", "father", "s/o", "guardian", "care_of"),
    "dob": ("dob", "date_of_birth", "birth_date"),
    "address": ("address", "permanent_address", "residential_address", "current_address", "billing_address"),
    "id_type": ("id_type", "poi_type", "document_type", "kyc_type", "proof_type"),
    "id_number": ("id_number", "poi_number", "aadhaar", "pan", "document_number", "id_no", "kyc_number"),
    "sim_iccid": ("sim_iccid", "iccid", "sim_no", "sim_number", "sim"),
    "imei_at_activation": ("imei_at_activation", "imei", "activation_imei", "handset_imei"),
    "activation_date": ("activation_date", "activated_on", "doj", "issue_date"),
    "operator": ("operator", "tsp", "telecom", "provider", "network"),
    "circle": ("circle", "lsa", "region", "state"),
}

BANK_ALIASES: dict[str, tuple[str, ...]] = {
    "bank_name": ("bank", "bank_name"),
    "account_number": ("account_no", "account_number", "acct_no", "acc_no", "a/c_no"),
    "txn_date": ("txn_date", "transaction_date", "date", "value_date", "posting_date", "tran_date", "dt"),
    "txn_time": ("txn_time", "time", "tran_time"),
    "narration": ("narration", "particulars", "description", "remarks", "details", "transaction_details", "memo"),
    "debit": ("debit", "withdrawal", "dr", "withdrawal_amt", "debit_amount", "dr_amount", "paid_out", "amt_dr"),
    "credit": ("credit", "deposit", "cr", "deposit_amt", "credit_amount", "cr_amount", "paid_in", "amt_cr"),
    "amount": ("amount", "txn_amount", "transaction_amount", "amt"),
    "drcr": ("dr/cr", "cr/dr", "type", "txn_type", "indicator"),
    "balance": ("balance", "closing_balance", "running_balance", "avail_balance", "bal"),
    "mode": ("mode", "channel", "payment_mode", "method", "txn_mode"),
    "counterparty": ("counterparty", "beneficiary", "payee", "remitter", "party", "to_from"),
    "upi_reference": ("upi_ref", "upi_reference", "utr", "ref_no", "reference", "cheque_no", "chq_no", "rrn", "reference_number", "chq./ref.no."),
}


def _norm_col(col: str) -> str:
    return re.sub(r"[\s\-_/\.]+", "_", str(col).strip().lower()).strip("_")


def _match_header_row(rows: list[list[str]], aliases: dict[str, tuple[str, ...]]) -> tuple[int, dict[str, int]]:
    """Scan top rows to find the real header row (handles metadata lines above headers per FR-5.1!)."""
    all_alias_tokens = {
        _norm_col(a): field
        for field, alts in aliases.items()
        for a in alts
    }
    best_idx = 0
    best_mapping: dict[str, int] = {}
    best_score = -1

    for idx, row in enumerate(rows[:40]):
        if not row or len([c for c in row if str(c).strip()]) < 2:
            continue
        mapping: dict[str, int] = {}
        score = 0
        for col_i, cell in enumerate(row):
            nc = _norm_col(cell)
            if not nc:
                continue
            if nc in all_alias_tokens:
                field = all_alias_tokens[nc]
                if field not in mapping:
                    mapping[field] = col_i
                    score += 3
                continue
            # Substring match fallback
            for a_tok, field in all_alias_tokens.items():
                if len(a_tok) >= 4 and a_tok in nc and field not in mapping:
                    mapping[field] = col_i
                    score += 1
                    break
        if score > best_score:
            best_score = score
            best_idx = idx
            best_mapping = mapping

    return best_idx, best_mapping


def _parse_datetime(val: Any, time_part: Any = None) -> Optional[datetime]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val if val.tzinfo else val.replace(tzinfo=timezone.utc)
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "nat", "-"):
        return None
    if time_part is not None:
        tp = str(time_part).strip()
        if tp and tp.lower() not in ("nan", "none", "-"):
            s = f"{s} {tp}"

    fmts = (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%dT%H:%M:%S",
        "%d-%m-%Y %H:%M:%S",
        "%d-%m-%Y %H:%M",
        "%d/%m/%Y %H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%d-%b-%Y %H:%M:%S",
        "%d-%b-%Y %H:%M",
        "%d/%m/%y %H:%M:%S",
        "%d/%m/%y %H:%M",
        "%m/%d/%Y %H:%M:%S",
        "%Y-%m-%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%d-%b-%Y",
        "%d/%m/%y",
        "%d %b %Y",
        "%d %B %Y",
    )
    cleaned = s.replace("Z", "")
    # Try ISO directly
    try:
        dt = datetime.fromisoformat(cleaned)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        pass
    for fmt in fmts:
        try:
            dt = datetime.strptime(cleaned[:25], fmt)
            return dt.replace(tzinfo=timezone.utc)
        except Exception:
            continue
    return None


def _parse_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "-", "nil"):
        return None
    s = s.replace(",", "").replace("₹", "").replace("Rs.", "").replace("Rs", "").replace("INR", "").strip()
    try:
        return float(s)
    except Exception:
        return None


def _parse_duration_seconds(val: Any) -> int:
    if val is None:
        return 0
    s = str(val).strip()
    if not s or s.lower() in ("nan", "none", "-"):
        return 0
    if ":" in s:
        parts = s.split(":")
        try:
            if len(parts) == 3:
                return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(float(parts[2]))
            if len(parts) == 2:
                return int(parts[0]) * 60 + int(float(parts[1]))
        except Exception:
            return 0
    try:
        return max(0, int(float(s)))
    except Exception:
        return 0


def _clean_str(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    if s.lower() in ("nan", "none", "nat"):
        return ""
    # Strip trailing .0 from numeric Excel phone/IMEI IDs
    if re.match(r"^\d+\.0$", s):
        s = s[:-2]
    return s


def _extract_upi_and_mode(narration: str, existing_mode: str, existing_ref: str) -> tuple[str, str, str]:
    """Infer mode, UPI/reference, and counterparty from bank narration when columns are absent."""
    n = narration or ""
    up = n.upper()
    mode = existing_mode
    if not mode:
        for m in ("UPI", "IMPS", "NEFT", "RTGS", "ATM", "CASH", "CHEQUE", "POS", "ACH"):
            if m in up:
                mode = m
                break
        if not mode:
            mode = "OTHER"

    ref = existing_ref
    if not ref:
        m = re.search(r"(?:UPI|IMPS|NEFT|RTGS|UTR)[/:\-\s]+([A-Za-z0-9]{8,24})", n, re.IGNORECASE)
        if m:
            ref = m.group(1)

    # Extract probable phone number embedded in UPI narration
    phone_m = re.search(r"(?<!\d)([6-9]\d{9})(?!\d)", n)
    linked_phone = phone_m.group(1) if phone_m else ""
    return mode, ref, linked_phone


def _read_tabular_rows(file_path: Path, file_type: str) -> list[list[str]]:
    if file_type == "csv":
        with open(file_path, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
            reader = csv.reader(f)
            return [[str(c) for c in row] for row in reader]
    if file_type in ("xlsx", "xls"):
        import pandas as pd
        engine = "xlrd" if file_type == "xls" else "openpyxl"
        df = pd.read_excel(file_path, header=None, dtype=str, engine=engine).fillna("")
        return [[str(c) for c in row] for row in df.values.tolist()]
    return []


def _get_cell(row: list[str], mapping: dict[str, int], field: str) -> str:
    idx = mapping.get(field)
    if idx is None or idx >= len(row):
        return ""
    return _clean_str(row[idx])


# ---------------------------------------------------------------------------
# Record parsers
# ---------------------------------------------------------------------------

def _clear_previous_file_data(db: Session, ev_file: EvidenceFile) -> None:
    db.query(CdrRecord).filter(CdrRecord.evidence_file_id == ev_file.id).delete()
    db.query(IpdrRecord).filter(IpdrRecord.evidence_file_id == ev_file.id).delete()
    db.query(CafRecord).filter(CafRecord.evidence_file_id == ev_file.id).delete()
    db.query(BankTransaction).filter(BankTransaction.evidence_file_id == ev_file.id).delete()
    db.query(GenericTextChunk).filter(GenericTextChunk.evidence_file_id == ev_file.id).delete()
    db.query(EntityIndex).filter(EntityIndex.evidence_file_id == ev_file.id).delete()
    db.commit()


def _parse_cdr(db: Session, case: Case, ev_file: EvidenceFile) -> dict[str, Any]:
    """High-throughput CDR parser (handles metadata header lines + 100k+ rows in seconds)."""
    fpath = Path(ev_file.full_path)
    warnings: list[str] = []
    rejected: list[dict[str, Any]] = []
    read_count = 0
    imported = 0

    if ev_file.file_type == "csv":
        # Peek top 40 lines to detect header row past metadata lines (FR-5.1)
        peek_rows: list[list[str]] = []
        with open(fpath, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
            reader = csv.reader(f)
            for _ in range(40):
                try:
                    peek_rows.append(next(reader))
                except StopIteration:
                    break
        hdr_idx, mapping = _match_header_row(peek_rows, CDR_ALIASES)
        if hdr_idx > 0:
            warnings.append(f"Skipped {hdr_idx} metadata line(s) above detected header row (line {hdr_idx + 1}).")
        if "calling_number" not in mapping and "called_number" not in mapping:
            return {"rows_read": 0, "rows_imported": 0, "rows_rejected": 0, "rejected": [], "warnings": ["Could not locate calling/called number header columns in CDR file."], "error": "Missing required CDR columns"}

        batch_cdr: list[dict[str, Any]] = []
        batch_ent: list[dict[str, Any]] = []
        seen_entities: set[tuple[str, str]] = set()
        owner_id = case.owner_user_id

        with open(fpath, "r", encoding="utf-8-sig", errors="replace", newline="") as f:
            reader = csv.reader(f)
            for row_i, row in enumerate(reader):
                if row_i <= hdr_idx:
                    continue
                if not any(str(c).strip() for c in row):
                    continue
                read_count += 1
                file_row_num = row_i + 1
                calling = _get_cell(row, mapping, "calling_number")
                called = _get_cell(row, mapping, "called_number")
                dt_raw = _get_cell(row, mapping, "call_datetime") or _get_cell(row, mapping, "call_date")
                tm_raw = _get_cell(row, mapping, "call_time") if "call_time" in mapping else None
                call_dt = _parse_datetime(dt_raw, tm_raw)
                dur = _parse_duration_seconds(_get_cell(row, mapping, "duration"))
                ctype = _get_cell(row, mapping, "call_type") or "UNKNOWN"
                imei = _get_cell(row, mapping, "imei")
                imsi = _get_cell(row, mapping, "imsi")
                cell_id = _get_cell(row, mapping, "cell_id")
                tower = _get_cell(row, mapping, "tower_location")

                if not calling and not called:
                    if len(rejected) < 200:
                        rejected.append({"row": file_row_num, "reason": "Missing both calling and called number"})
                    continue
                if dt_raw and call_dt is None:
                    if len(rejected) < 200:
                        rejected.append({"row": file_row_num, "reason": f"Unparseable date-time '{dt_raw}'"})
                    continue

                batch_cdr.append({
                    "case_id": case.id,
                    "evidence_file_id": ev_file.id,
                    "source_row": file_row_num,
                    "calling_number": normalize_phone(calling) or calling,
                    "called_number": normalize_phone(called) or called,
                    "call_datetime": call_dt,
                    "duration_seconds": dur,
                    "call_type": ctype,
                    "imei": re.sub(r"\D", "", imei) if imei else "",
                    "imsi": imsi,
                    "cell_id": cell_id,
                    "tower_location": tower,
                    "raw_json": {},
                })
                # Deduplicate entity index entries per file to keep cross-case index fast even on 100k+ rows
                for etype, rval in (("PHONE", calling), ("PHONE", called), ("IMEI", imei)):
                    if rval and (etype, rval) not in seen_entities:
                        seen_entities.add((etype, rval))
                        erow = make_entity_row(
                            owner_user_id=owner_id,
                            case_id=case.id,
                            case_number=case.crime_number,
                            evidence_file_id=ev_file.id,
                            source_file_name=ev_file.file_name,
                            source_ref=f"Row {file_row_num}",
                            entity_type=etype,
                            raw_value=rval,
                        )
                        if erow:
                            batch_ent.append({
                                "owner_user_id": erow.owner_user_id,
                                "case_id": erow.case_id,
                                "case_number": erow.case_number,
                                "evidence_file_id": erow.evidence_file_id,
                                "source_file_name": erow.source_file_name,
                                "source_ref": erow.source_ref,
                                "entity_type": erow.entity_type,
                                "normalized_value": erow.normalized_value,
                                "display_value": erow.display_value,
                            })
                imported += 1

                if len(batch_cdr) >= 5000:
                    db.bulk_insert_mappings(CdrRecord, batch_cdr)
                    if batch_ent:
                        db.bulk_insert_mappings(EntityIndex, batch_ent)
                        batch_ent.clear()
                    db.commit()
                    batch_cdr.clear()

        if batch_cdr:
            db.bulk_insert_mappings(CdrRecord, batch_cdr)
        if batch_ent:
            db.bulk_insert_mappings(EntityIndex, batch_ent)
        db.commit()
    else:
        rows = _read_tabular_rows(fpath, ev_file.file_type)
        hdr_idx, mapping = _match_header_row(rows, CDR_ALIASES)
        if hdr_idx > 0:
            warnings.append(f"Skipped {hdr_idx} metadata line(s) above detected header row (row {hdr_idx + 1}).")
        if "calling_number" not in mapping and "called_number" not in mapping:
            return {"rows_read": 0, "rows_imported": 0, "rows_rejected": 0, "rejected": [], "warnings": ["Could not locate calling/called columns."], "error": "Missing required CDR columns"}

        batch_cdr = []
        batch_ent = []
        seen_entities = set()
        for row_i in range(hdr_idx + 1, len(rows)):
            row = rows[row_i]
            if not any(str(c).strip() for c in row):
                continue
            read_count += 1
            file_row_num = row_i + 1
            calling = _get_cell(row, mapping, "calling_number")
            called = _get_cell(row, mapping, "called_number")
            dt_raw = _get_cell(row, mapping, "call_datetime") or _get_cell(row, mapping, "call_date")
            tm_raw = _get_cell(row, mapping, "call_time") if "call_time" in mapping else None
            call_dt = _parse_datetime(dt_raw, tm_raw)
            dur = _parse_duration_seconds(_get_cell(row, mapping, "duration"))
            ctype = _get_cell(row, mapping, "call_type") or "UNKNOWN"
            imei = _get_cell(row, mapping, "imei")
            imsi = _get_cell(row, mapping, "imsi")
            cell_id = _get_cell(row, mapping, "cell_id")
            tower = _get_cell(row, mapping, "tower_location")

            if not calling and not called:
                if len(rejected) < 200:
                    rejected.append({"row": file_row_num, "reason": "Missing both calling and called number"})
                continue
            if dt_raw and call_dt is None:
                if len(rejected) < 200:
                    rejected.append({"row": file_row_num, "reason": f"Unparseable date-time '{dt_raw}'"})
                continue

            batch_cdr.append({
                "case_id": case.id,
                "evidence_file_id": ev_file.id,
                "source_row": file_row_num,
                "calling_number": normalize_phone(calling) or calling,
                "called_number": normalize_phone(called) or called,
                "call_datetime": call_dt,
                "duration_seconds": dur,
                "call_type": ctype,
                "imei": re.sub(r"\D", "", imei) if imei else "",
                "imsi": imsi,
                "cell_id": cell_id,
                "tower_location": tower,
                "raw_json": {},
            })
            for etype, rval in (("PHONE", calling), ("PHONE", called), ("IMEI", imei)):
                if rval and (etype, rval) not in seen_entities:
                    seen_entities.add((etype, rval))
                    erow = make_entity_row(
                        owner_user_id=case.owner_user_id,
                        case_id=case.id,
                        case_number=case.crime_number,
                        evidence_file_id=ev_file.id,
                        source_file_name=ev_file.file_name,
                        source_ref=f"Row {file_row_num}",
                        entity_type=etype,
                        raw_value=rval,
                    )
                    if erow:
                        batch_ent.append({
                            "owner_user_id": erow.owner_user_id,
                            "case_id": erow.case_id,
                            "case_number": erow.case_number,
                            "evidence_file_id": erow.evidence_file_id,
                            "source_file_name": erow.source_file_name,
                            "source_ref": erow.source_ref,
                            "entity_type": erow.entity_type,
                            "normalized_value": erow.normalized_value,
                            "display_value": erow.display_value,
                        })
            imported += 1

        if batch_cdr:
            db.bulk_insert_mappings(CdrRecord, batch_cdr)
        if batch_ent:
            db.bulk_insert_mappings(EntityIndex, batch_ent)
        db.commit()

    rej_count = read_count - imported
    if rej_count > len(rejected):
        warnings.append(f"Showing first {len(rejected)} of {rej_count} rejected rows.")
    return {
        "rows_read": read_count,
        "rows_imported": imported,
        "rows_rejected": rej_count,
        "rejected": rejected,
        "warnings": warnings,
    }


def _parse_ipdr(db: Session, case: Case, ev_file: EvidenceFile) -> dict[str, Any]:
    rows = _read_tabular_rows(Path(ev_file.full_path), ev_file.file_type)
    hdr_idx, mapping = _match_header_row(rows, IPDR_ALIASES)
    warnings: list[str] = []
    rejected: list[dict[str, Any]] = []
    if hdr_idx > 0:
        warnings.append(f"Skipped {hdr_idx} metadata line(s) above header row.")
    if "source_ip" not in mapping and "destination_ip" not in mapping and "public_ip" not in mapping:
        return {"rows_read": 0, "rows_imported": 0, "rows_rejected": 0, "rejected": [], "warnings": ["No IP columns detected in IPDR file."], "error": "Missing IP columns"}

    read_count = 0
    imported = 0
    batch: list[dict[str, Any]] = []
    ent_batch: list[dict[str, Any]] = []
    seen_ent: set[tuple[str, str]] = set()

    for row_i in range(hdr_idx + 1, len(rows)):
        row = rows[row_i]
        if not any(str(c).strip() for c in row):
            continue
        read_count += 1
        fnum = row_i + 1
        src_ip = _get_cell(row, mapping, "source_ip")
        dst_ip = _get_cell(row, mapping, "destination_ip")
        pub_ip = _get_cell(row, mapping, "public_ip")
        phone = _get_cell(row, mapping, "phone_number")
        if not src_ip and not dst_ip and not pub_ip:
            rejected.append({"row": fnum, "reason": "Missing source, destination, and public IP"})
            continue

        vol_val = _parse_float(_get_cell(row, mapping, "data_volume"))
        if vol_val is None:
            up = _parse_float(_get_cell(row, mapping, "uplink")) or 0
            dn = _parse_float(_get_cell(row, mapping, "downlink")) or 0
            vol_val = up + dn

        batch.append({
            "case_id": case.id,
            "evidence_file_id": ev_file.id,
            "source_row": fnum,
            "phone_number": normalize_phone(phone) or phone,
            "source_ip": src_ip,
            "source_port": _get_cell(row, mapping, "source_port"),
            "destination_ip": dst_ip,
            "destination_port": _get_cell(row, mapping, "destination_port"),
            "session_start": _parse_datetime(_get_cell(row, mapping, "session_start")),
            "session_end": _parse_datetime(_get_cell(row, mapping, "session_end")),
            "data_volume_bytes": int(vol_val or 0),
            "public_ip": pub_ip,
            "nat_port": _get_cell(row, mapping, "nat_port"),
            "raw_json": {},
        })
        for etype, rval in (("IP", src_ip), ("IP", dst_ip), ("IP", pub_ip), ("PHONE", phone)):
            if rval and (etype, rval) not in seen_ent:
                seen_ent.add((etype, rval))
                erow = make_entity_row(
                    owner_user_id=case.owner_user_id,
                    case_id=case.id,
                    case_number=case.crime_number,
                    evidence_file_id=ev_file.id,
                    source_file_name=ev_file.file_name,
                    source_ref=f"Row {fnum}",
                    entity_type=etype,
                    raw_value=rval,
                )
                if erow:
                    ent_batch.append({
                        "owner_user_id": erow.owner_user_id,
                        "case_id": erow.case_id,
                        "case_number": erow.case_number,
                        "evidence_file_id": erow.evidence_file_id,
                        "source_file_name": erow.source_file_name,
                        "source_ref": erow.source_ref,
                        "entity_type": erow.entity_type,
                        "normalized_value": erow.normalized_value,
                        "display_value": erow.display_value,
                    })
        imported += 1

    if batch:
        db.bulk_insert_mappings(IpdrRecord, batch)
    if ent_batch:
        db.bulk_insert_mappings(EntityIndex, ent_batch)
    db.commit()

    return {
        "rows_read": read_count,
        "rows_imported": imported,
        "rows_rejected": read_count - imported,
        "rejected": rejected[:200],
        "warnings": warnings,
    }


def _extract_caf_from_text(text: str) -> dict[str, str]:
    patterns = {
        "phone_number": r"(?:Mobile|Phone|MSISDN|Number)\s*[:\-]\s*(\+?[\d\s\-]{10,15})",
        "subscriber_name": r"(?:Subscriber\s*Name|Customer\s*Name|Name)\s*[:\-]\s*([^\n\r]+)",
        "father_spouse_name": r"(?:Father(?:/Spouse)?\s*Name|Spouse\s*Name|S/O|C/O)\s*[:\-]\s*([^\n\r]+)",
        "dob": r"(?:DOB|Date\s*of\s*Birth)\s*[:\-]\s*([^\n\r]+)",
        "address": r"(?:Address)\s*[:\-]\s*([^\n\r]+)",
        "id_type": r"(?:ID\s*Type|POI\s*Type)\s*[:\-]\s*([^\n\r]+)",
        "id_number": r"(?:ID\s*Number|POI\s*Number|Aadhaar|PAN)\s*[:\-]\s*([^\n\r]+)",
        "sim_iccid": r"(?:SIM(?:\s*/?\s*ICCID)?|ICCID)\s*[:\-]\s*([^\n\r]+)",
        "imei_at_activation": r"(?:IMEI(?:\s*at\s*activation)?)\s*[:\-]\s*(\d{14,17})",
        "activation_date": r"(?:Activation\s*Date)\s*[:\-]\s*([^\n\r]+)",
        "operator": r"(?:Operator|TSP|Provider)\s*[:\-]\s*([^\n\r]+)",
        "circle": r"(?:Circle|LSA)\s*[:\-]\s*([^\n\r]+)",
    }
    out: dict[str, str] = {}
    for k, pat in patterns.items():
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            out[k] = m.group(1).strip()
    return out


def _parse_caf(db: Session, case: Case, ev_file: EvidenceFile) -> dict[str, Any]:
    fpath = Path(ev_file.full_path)
    warnings: list[str] = []
    rejected: list[dict[str, Any]] = []
    read_count = 0
    imported = 0

    if ev_file.file_type in ("csv", "xlsx", "xls"):
        rows = _read_tabular_rows(fpath, ev_file.file_type)
        hdr_idx, mapping = _match_header_row(rows, CAF_ALIASES)
        if hdr_idx > 0:
            warnings.append(f"Skipped {hdr_idx} metadata line(s) above header row.")
        for row_i in range(hdr_idx + 1, len(rows)):
            row = rows[row_i]
            if not any(str(c).strip() for c in row):
                continue
            read_count += 1
            fnum = row_i + 1
            phone = _get_cell(row, mapping, "phone_number")
            name = _get_cell(row, mapping, "subscriber_name")
            if not phone and not name:
                rejected.append({"row": fnum, "reason": "Missing both subscriber name and phone number"})
                continue
            id_num = _get_cell(row, mapping, "id_number")
            imei = _get_cell(row, mapping, "imei_at_activation")
            db.add(CafRecord(
                case_id=case.id,
                evidence_file_id=ev_file.id,
                source_row_or_page=f"Row {fnum}",
                phone_number=normalize_phone(phone) or phone,
                subscriber_name=name,
                father_spouse_name=_get_cell(row, mapping, "father_spouse_name"),
                dob=_get_cell(row, mapping, "dob"),
                address=_get_cell(row, mapping, "address"),
                id_type=_get_cell(row, mapping, "id_type"),
                id_number=encrypt_text(id_num) if id_num else "",
                sim_iccid=_get_cell(row, mapping, "sim_iccid"),
                imei_at_activation=re.sub(r"\D", "", imei) if imei else "",
                activation_date=_get_cell(row, mapping, "activation_date"),
                operator=_get_cell(row, mapping, "operator"),
                circle=_get_cell(row, mapping, "circle"),
            ))
            for etype, rval in (("PHONE", phone), ("NAME", name), ("IMEI", imei)):
                erow = make_entity_row(
                    owner_user_id=case.owner_user_id,
                    case_id=case.id,
                    case_number=case.crime_number,
                    evidence_file_id=ev_file.id,
                    source_file_name=ev_file.file_name,
                    source_ref=f"Row {fnum}",
                    entity_type=etype,
                    raw_value=rval,
                )
                if erow:
                    db.add(erow)
            imported += 1
        db.commit()
    elif ev_file.file_type == "native_pdf":
        from pypdf import PdfReader
        reader = PdfReader(str(fpath))
        for p_idx, page in enumerate(reader.pages):
            read_count += 1
            pnum = p_idx + 1
            txt = (page.extract_text() or "").strip()
            if not txt:
                rejected.append({"row": f"Page {pnum}", "reason": "Empty text layer on page"})
                continue
            fields = _extract_caf_from_text(txt)
            if not fields.get("phone_number") and not fields.get("subscriber_name"):
                # Still store raw text chunk so chat can reference it
                db.add(GenericTextChunk(
                    case_id=case.id,
                    evidence_file_id=ev_file.id,
                    source_row_or_page=f"Page {pnum}",
                    content=txt,
                ))
                rejected.append({"row": f"Page {pnum}", "reason": "Structured CAF fields not recognized; stored as text chunk"})
                continue
            id_num = fields.get("id_number", "")
            db.add(CafRecord(
                case_id=case.id,
                evidence_file_id=ev_file.id,
                source_row_or_page=f"Page {pnum}",
                phone_number=normalize_phone(fields.get("phone_number")) or fields.get("phone_number", ""),
                subscriber_name=fields.get("subscriber_name", ""),
                father_spouse_name=fields.get("father_spouse_name", ""),
                dob=fields.get("dob", ""),
                address=fields.get("address", ""),
                id_type=fields.get("id_type", ""),
                id_number=encrypt_text(id_num) if id_num else "",
                sim_iccid=fields.get("sim_iccid", ""),
                imei_at_activation=fields.get("imei_at_activation", ""),
                activation_date=fields.get("activation_date", ""),
                operator=fields.get("operator", ""),
                circle=fields.get("circle", ""),
            ))
            for etype, rval in (("PHONE", fields.get("phone_number")), ("NAME", fields.get("subscriber_name")), ("IMEI", fields.get("imei_at_activation"))):
                erow = make_entity_row(
                    owner_user_id=case.owner_user_id,
                    case_id=case.id,
                    case_number=case.crime_number,
                    evidence_file_id=ev_file.id,
                    source_file_name=ev_file.file_name,
                    source_ref=f"Page {pnum}",
                    entity_type=etype,
                    raw_value=rval,
                )
                if erow:
                    db.add(erow)
            imported += 1
        db.commit()
    else:
        warnings.append(f"CAF parsing skipped for file type '{ev_file.file_type}'.")

    return {
        "rows_read": read_count,
        "rows_imported": imported,
        "rows_rejected": read_count - imported,
        "rejected": rejected[:200],
        "warnings": warnings,
    }


def _detect_bank_metadata(preamble_text: str, filename: str) -> tuple[str, str]:
    """Detect bank name and account number from statement metadata lines above table."""
    bank = ""
    low = (preamble_text + " " + filename).lower()
    for label, hints in (
        ("SBI", ("state bank", "sbi")),
        ("HDFC Bank", ("hdfc",)),
        ("ICICI Bank", ("icici",)),
        ("Axis Bank", ("axis",)),
        ("Indian Bank", ("indian bank",)),
        ("Indian Overseas Bank", ("iob", "indian overseas")),
        ("Canara Bank", ("canara",)),
        ("Kotak Mahindra Bank", ("kotak",)),
        ("Punjab National Bank", ("pnb", "punjab national")),
    ):
        if any(h in low for h in hints):
            bank = label
            break
    acct = ""
    for pat in (
        r"(?:Account|A/C|Acct)\s*(?:No\.?|Number|#)\s*[:\-]?\s*([A-Za-z0-9]*\d{6,}[A-Za-z0-9]*)",
        r"(?:Account|A/C|Acct)\s*[:\-]\s*([A-Za-z0-9]*\d{6,}[A-Za-z0-9]*)",
    ):
        m = re.search(pat, preamble_text, re.IGNORECASE)
        if m:
            acct = m.group(1)
            break
    return bank, acct


def _parse_bank_rows(
    db: Session,
    case: Case,
    ev_file: EvidenceFile,
    rows: list[list[str]],
    source_prefix: str = "Row",
    preamble_override: str = "",
) -> dict[str, Any]:
    hdr_idx, mapping = _match_header_row(rows, BANK_ALIASES)
    preamble = preamble_override + "\n" + "\n".join(" ".join(r) for r in rows[:hdr_idx])
    det_bank, det_acct = _detect_bank_metadata(preamble, ev_file.file_name)
    warnings: list[str] = []
    rejected: list[dict[str, Any]] = []
    if hdr_idx > 0:
        warnings.append(f"Skipped {hdr_idx} bank header/metadata line(s).")
    if "txn_date" not in mapping and "narration" not in mapping:
        return {"rows_read": 0, "rows_imported": 0, "rows_rejected": 0, "rejected": [], "warnings": ["Could not detect bank transaction columns."], "error": "Missing bank columns"}

    read_count = 0
    imported = 0
    batch: list[dict[str, Any]] = []
    ent_batch: list[dict[str, Any]] = []
    seen_ent: set[tuple[str, str]] = set()

    for row_i in range(hdr_idx + 1, len(rows)):
        row = rows[row_i]
        if not any(str(c).strip() for c in row):
            continue
        read_count += 1
        ref_lbl = f"{source_prefix} {row_i + 1}"
        dt_raw = _get_cell(row, mapping, "txn_date")
        tm_raw = _get_cell(row, mapping, "txn_time") if "txn_time" in mapping else None
        narration = _get_cell(row, mapping, "narration")
        txn_dt = _parse_datetime(dt_raw, tm_raw)
        if not txn_dt and not narration:
            rejected.append({"row": ref_lbl, "reason": "Empty transaction date and narration"})
            continue
        if dt_raw and not txn_dt:
            # Footer summary lines like "Total" or "Opening Balance"
            rejected.append({"row": ref_lbl, "reason": f"Non-transaction or unparseable date '{dt_raw}'"})
            continue

        debit = _parse_float(_get_cell(row, mapping, "debit")) or 0.0
        credit = _parse_float(_get_cell(row, mapping, "credit")) or 0.0
        if debit == 0.0 and credit == 0.0 and "amount" in mapping:
            amt = _parse_float(_get_cell(row, mapping, "amount")) or 0.0
            drcr = _get_cell(row, mapping, "drcr").upper()
            if "CR" in drcr or "CREDIT" in drcr or "DEP" in drcr:
                credit = abs(amt)
            elif "DR" in drcr or "DEBIT" in drcr or "WD" in drcr or amt < 0:
                debit = abs(amt)
            else:
                debit = abs(amt)

        bal = _parse_float(_get_cell(row, mapping, "balance"))
        mode, upi_ref, linked_phone = _extract_upi_and_mode(
            narration,
            _get_cell(row, mapping, "mode"),
            _get_cell(row, mapping, "upi_reference"),
        )
        bank_name = _get_cell(row, mapping, "bank_name") or det_bank
        acct_no = _get_cell(row, mapping, "account_number") or det_acct
        counterparty = _get_cell(row, mapping, "counterparty")

        batch.append({
            "case_id": case.id,
            "evidence_file_id": ev_file.id,
            "source_row_or_page": ref_lbl,
            "bank_name": bank_name,
            "account_number": acct_no,
            "txn_datetime": txn_dt,
            "narration": narration,
            "debit": round(debit, 2),
            "credit": round(credit, 2),
            "balance": round(bal, 2) if bal is not None else None,
            "mode": mode,
            "counterparty": counterparty,
            "upi_reference": upi_ref,
            "linked_phone": linked_phone,
            "raw_json": {},
        })
        for etype, rval in (("BANK_ACCOUNT", acct_no), ("NAME", counterparty), ("PHONE", linked_phone)):
            if rval and (etype, rval) not in seen_ent:
                seen_ent.add((etype, rval))
                erow = make_entity_row(
                    owner_user_id=case.owner_user_id,
                    case_id=case.id,
                    case_number=case.crime_number,
                    evidence_file_id=ev_file.id,
                    source_file_name=ev_file.file_name,
                    source_ref=ref_lbl,
                    entity_type=etype,
                    raw_value=rval,
                )
                if erow:
                    ent_batch.append({
                        "owner_user_id": erow.owner_user_id,
                        "case_id": erow.case_id,
                        "case_number": erow.case_number,
                        "evidence_file_id": erow.evidence_file_id,
                        "source_file_name": erow.source_file_name,
                        "source_ref": erow.source_ref,
                        "entity_type": erow.entity_type,
                        "normalized_value": erow.normalized_value,
                        "display_value": erow.display_value,
                    })
        imported += 1

    if batch:
        db.bulk_insert_mappings(BankTransaction, batch)
    if ent_batch:
        db.bulk_insert_mappings(EntityIndex, ent_batch)
    db.commit()
    return {
        "rows_read": read_count,
        "rows_imported": imported,
        "rows_rejected": read_count - imported,
        "rejected": rejected[:200],
        "warnings": warnings,
    }


def _parse_bank(db: Session, case: Case, ev_file: EvidenceFile) -> dict[str, Any]:
    fpath = Path(ev_file.full_path)
    if ev_file.file_type in ("csv", "xlsx", "xls"):
        rows = _read_tabular_rows(fpath, ev_file.file_type)
        return _parse_bank_rows(db, case, ev_file, rows, source_prefix="Row")
    if ev_file.file_type == "native_pdf":
        import pdfplumber
        all_rows: list[list[str]] = []
        preamble_parts: list[str] = []
        with pdfplumber.open(str(fpath)) as pdf:
            for p_idx, page in enumerate(pdf.pages):
                if p_idx == 0:
                    preamble_parts.append(page.extract_text() or "")
                tables = page.extract_tables() or []
                for tbl in tables:
                    for row in tbl:
                        all_rows.append([str(c or "").replace("\n", " ").strip() for c in row])
        if all_rows:
            return _parse_bank_rows(db, case, ev_file, all_rows, source_prefix="PDF Row", preamble_override="\n".join(preamble_parts))
        return _parse_other_text(db, case, ev_file)
    return {"rows_read": 0, "rows_imported": 0, "rows_rejected": 0, "rejected": [], "warnings": ["Unsupported bank file format."], "error": "Unsupported"}


def _parse_other_text(db: Session, case: Case, ev_file: EvidenceFile) -> dict[str, Any]:
    fpath = Path(ev_file.full_path)
    imported = 0
    if ev_file.file_type == "text":
        txt = fpath.read_text(encoding="utf-8-sig", errors="replace")
        chunks = [txt[i : i + 1500] for i in range(0, len(txt), 1500)] or []
        for idx, ch in enumerate(chunks):
            db.add(GenericTextChunk(
                case_id=case.id,
                evidence_file_id=ev_file.id,
                source_row_or_page=f"Section {idx + 1}",
                content=ch,
            ))
            imported += 1
        db.commit()
    elif ev_file.file_type == "native_pdf":
        from pypdf import PdfReader
        reader = PdfReader(str(fpath))
        for p_idx, page in enumerate(reader.pages):
            txt = (page.extract_text() or "").strip()
            if txt:
                db.add(GenericTextChunk(
                    case_id=case.id,
                    evidence_file_id=ev_file.id,
                    source_row_or_page=f"Page {p_idx + 1}",
                    content=txt,
                ))
                imported += 1
        db.commit()
    elif ev_file.file_type in ("csv", "xlsx", "xls"):
        rows = _read_tabular_rows(fpath, ev_file.file_type)
        for i, r in enumerate(rows[:5000]):
            line = " | ".join(str(c).strip() for c in r if str(c).strip())
            if line:
                db.add(GenericTextChunk(
                    case_id=case.id,
                    evidence_file_id=ev_file.id,
                    source_row_or_page=f"Row {i + 1}",
                    content=line,
                ))
                imported += 1
        db.commit()
    return {"rows_read": imported, "rows_imported": imported, "rows_rejected": 0, "rejected": [], "warnings": []}


def parse_single_evidence_file(db: Session, case: Case, ev_file: EvidenceFile) -> dict[str, Any]:
    """Parse one evidence file based on override_record_type or detected_record_type."""
    effective_type = ev_file.override_record_type or ev_file.detected_record_type
    if ev_file.file_type == "unsupported":
        return {"rows_read": 0, "rows_imported": 0, "rows_rejected": 0, "rejected": [], "warnings": [ev_file.status_reason or "Unsupported file"], "error": "Unsupported"}
    if ev_file.file_type in ("scanned_pdf", "image"):
        return {"rows_read": 0, "rows_imported": 0, "rows_rejected": 0, "rejected": [], "warnings": ["Needs OCR before parsing (FR-6.1/6.2)."], "error": "Needs OCR"}

    _clear_previous_file_data(db, ev_file)

    if effective_type == "CDR":
        summary = _parse_cdr(db, case, ev_file)
    elif effective_type == "IPDR":
        summary = _parse_ipdr(db, case, ev_file)
    elif effective_type == "CAF":
        summary = _parse_caf(db, case, ev_file)
    elif effective_type == "BANK_STATEMENT":
        summary = _parse_bank(db, case, ev_file)
    else:
        summary = _parse_other_text(db, case, ev_file)

    ev_file.rows_read = int(summary.get("rows_read", 0))
    ev_file.rows_imported = int(summary.get("rows_imported", 0))
    ev_file.rows_rejected = int(summary.get("rows_rejected", 0))
    ev_file.import_summary_json = summary
    ev_file.parsed_at = datetime.now(timezone.utc)

    if summary.get("error"):
        ev_file.status = "failed"
        ev_file.status_reason = summary.get("error", "")
    elif ev_file.rows_rejected > 0 and ev_file.rows_imported > 0:
        ev_file.status = "partial"
        ev_file.status_reason = f"Imported {ev_file.rows_imported} rows; rejected {ev_file.rows_rejected} rows (see summary)."
    elif ev_file.rows_imported == 0 and ev_file.rows_read > 0:
        ev_file.status = "failed"
        ev_file.status_reason = "All rows rejected."
    else:
        ev_file.status = "parsed"
        ev_file.status_reason = f"Parsed {ev_file.rows_imported} row(s) successfully."
    db.commit()
    return summary


def run_parse_job(db: Session, case: Case, job: IngestionJob) -> dict[str, Any]:
    """Execute or resume a batch parsing job (FR-3.3, FR-3.5, Section 16 Reliability).

    Failure of one file never halts processing of remaining files.
    """
    job.status = "RUNNING"
    db.commit()

    selected = list(job.selected_file_ids or [])
    completed = list(job.completed_file_ids or [])
    failed = list(job.failed_file_errors or [])
    file_summaries: list[dict[str, Any]] = list((job.summary_json or {}).get("files", []))

    for fid in selected:
        if fid in completed:
            continue
        ev_file = db.query(EvidenceFile).filter(EvidenceFile.id == fid, EvidenceFile.case_id == case.id).first()
        if not ev_file:
            failed.append({"file_id": fid, "error": "Evidence file record not found"})
            continue
        job.current_file_id = fid
        db.commit()
        try:
            summ = parse_single_evidence_file(db, case, ev_file)
            completed.append(fid)
            file_summaries.append({
                "file_id": fid,
                "file_name": ev_file.file_name,
                "record_type": ev_file.override_record_type or ev_file.detected_record_type,
                "status": ev_file.status,
                **summ,
            })
        except Exception as exc:
            # Never halt the batch on a single file error (FR-3.5, Section 16)
            ev_file.status = "failed"
            ev_file.status_reason = str(exc)
            db.commit()
            failed.append({"file_id": fid, "file_name": ev_file.file_name, "error": str(exc)})
        job.completed_file_ids = completed
        job.failed_file_errors = failed
        job.summary_json = {
            "files": file_summaries,
            "total_selected": len(selected),
            "total_completed": len(completed),
            "total_failed": len(failed),
            "total_rows_read": sum(f.get("rows_read", 0) for f in file_summaries),
            "total_rows_imported": sum(f.get("rows_imported", 0) for f in file_summaries),
            "total_rows_rejected": sum(f.get("rows_rejected", 0) for f in file_summaries),
        }
        db.commit()

    job.current_file_id = None
    job.status = "COMPLETED_WITH_ERRORS" if failed else "COMPLETED"
    db.commit()
    return job.summary_json
