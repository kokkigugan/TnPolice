"""Read-only folder scanner, SHA-256 raw byte hasher, file & record type detector.

Implements FR-3.1, FR-3.2, FR-3.4, FR-3.5, FR-4.1, FR-4.2, and FR-12.6 (excludes output folder).
Never modifies, renames, re-encodes, or deletes any file in the assigned evidence folder.
"""
from __future__ import annotations

import csv
import hashlib
import io
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from backend.config import APP_DATA_DIR, OUTPUT_DOCS_DIR, SUPPORTED_EXTENSIONS

# Header keywords used to classify structured record types (FR-3.4)
CDR_KEYWORDS = {
    "calling", "called", "a_party", "b_party", "aparty", "bparty",
    "caller", "receiver", "call_type", "calltype", "duration", "imei",
    "imsi", "cell_id", "cellid", "cgi", "tower", "first_cgi", "last_cgi",
    "call_date", "toc", "azimuth", "lrn", "msisdn",
}
IPDR_KEYWORDS = {
    "source_ip", "src_ip", "dest_ip", "dst_ip", "destination_ip",
    "src_port", "source_port", "dst_port", "dest_port", "destination_port",
    "public_ip", "nat_ip", "nat_port", "session_start", "session_end",
    "uplink", "downlink", "bytes", "data_volume", "protocol", "private_ip",
    "translated_ip", "ipdr",
}
CAF_KEYWORDS = {
    "subscriber", "father", "spouse", "dob", "date_of_birth", "address",
    "id_type", "id_number", "aadhaar", "pan", "voter", "iccid", "sim",
    "activation_date", "activation", "operator", "circle", "caf",
    "customer_name", "poi", "poa", "alternate_number",
}
BANK_KEYWORDS = {
    "narration", "particulars", "description", "debit", "credit",
    "withdrawal", "deposit", "balance", "closing_balance", "txn_date",
    "transaction_date", "value_date", "upi", "utr", "chq", "cheque",
    "ref_no", "reference", "neft", "imps", "rtgs", "ifsc", "account_no",
    "dr/cr", "cr/dr", "counterparty",
}


def compute_file_sha256(file_path: Path) -> str:
    """Compute SHA-256 of raw file bytes in strict read-only binary mode (FR-4.1)."""
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def is_excluded_path(path: Path) -> bool:
    """Exclude system-managed output / app data folders from all scans (FR-12.6)."""
    try:
        resolved = path.resolve()
        for excluded in (OUTPUT_DOCS_DIR.resolve(), APP_DATA_DIR.resolve()):
            if resolved == excluded or excluded in resolved.parents:
                return True
    except Exception:
        pass
    parts_lower = {p.lower() for p in path.parts}
    if "_tnpolice_output" in parts_lower or "generated_documents" in parts_lower:
        return True
    return False


def _score_text_for_record_type(sample_text: str, filename_lower: str) -> str:
    """Classify record type from header/content tokens plus filename hints (FR-3.4)."""
    low = sample_text.lower()
    norm = low.replace("-", "_").replace("/", "_")

    def score(kws: set[str], fname_hints: tuple[str, ...]) -> int:
        s = sum(2 for kw in kws if kw in norm or kw.replace("_", " ") in low)
        if any(h in filename_lower for h in fname_hints):
            s += 3
        return s

    scores = {
        "CDR": score(CDR_KEYWORDS, ("cdr", "call_detail", "call_log", "tower")),
        "IPDR": score(IPDR_KEYWORDS, ("ipdr", "nat", "session_log", "ip_log")),
        "CAF": score(CAF_KEYWORDS, ("caf", "subscriber", "kyc", "sdr")),
        "BANK_STATEMENT": score(BANK_KEYWORDS, ("bank", "statement", "passbook", "txn", "upi", "sbi", "hdfc", "icici", "axis", "iob", "indian_bank")),
    }
    best_type, best_score = max(scores.items(), key=lambda x: x[1])
    if best_score >= 3:
        return best_type
    return "OTHER"


def _peek_csv_sample(file_path: Path) -> str:
    """Read first ~35 lines of CSV strictly read-only for header & type detection."""
    try:
        with open(file_path, "rb") as f:
            raw = f.read(16384)
        text = raw.decode("utf-8-sig", errors="replace")
        lines = text.splitlines()[:35]
        return "\n".join(lines)
    except Exception:
        return ""


def _peek_excel_sample(file_path: Path) -> str:
    try:
        import pandas as pd
        ext = file_path.suffix.lower()
        engine = "xlrd" if ext == ".xls" else "openpyxl"
        df = pd.read_excel(file_path, header=None, nrows=25, engine=engine)
        rows_txt = [" ".join(str(v) for v in row if str(v) != "nan") for row in df.values.tolist()]
        return "\n".join(rows_txt)
    except Exception:
        return ""


def _inspect_pdf(file_path: Path) -> tuple[str, str, str]:
    """Return (file_type, sample_text, reason). Distinguishes native_pdf vs scanned_pdf (FR-3.1, FR-6.1)."""
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(file_path))
        if reader.is_encrypted:
            return "unsupported", "", "PDF is password-protected / encrypted"
        num_pages = len(reader.pages)
        if num_pages == 0:
            return "unsupported", "", "PDF contains zero pages"
        extracted_parts = []
        total_chars = 0
        for p in reader.pages[:5]:
            txt = (p.extract_text() or "").strip()
            extracted_parts.append(txt)
            total_chars += len(txt)
        sample = "\n".join(extracted_parts)
        if total_chars >= 40:
            return "native_pdf", sample[:4000], ""
        return "scanned_pdf", "", "No text layer detected — needs OCR (FR-6.1)"
    except Exception as exc:
        return "unsupported", "", f"Unreadable PDF: {exc}"


def _peek_text_sample(file_path: Path) -> str:
    try:
        with open(file_path, "rb") as f:
            raw = f.read(16384)
        return raw.decode("utf-8-sig", errors="replace")[:4000]
    except Exception:
        return ""


def scan_folder(folder_path_str: str) -> list[dict]:
    """Recursively scan a manually assigned folder in strict read-only mode.

    Returns inventory entries with raw-byte SHA-256, file type, detected record type,
    size, status, and reason for skipped/unsupported files (FR-3.1..3.5, FR-4.1..4.2).
    """
    folder = Path(folder_path_str)
    if not folder.exists() or not folder.is_dir():
        raise FileNotFoundError(f"Assigned folder does not exist or is not accessible: {folder_path_str}")

    results: list[dict] = []
    for root, dirs, files in os.walk(folder):
        root_path = Path(root)
        # Skip any system output folder if somehow nested (FR-12.6)
        dirs[:] = [d for d in sorted(dirs) if not is_excluded_path(root_path / d)]
        for fname in sorted(files):
            fpath = root_path / fname
            if is_excluded_path(fpath):
                continue
            rel_path = str(fpath.relative_to(folder))
            ext = fpath.suffix.lower()
            now_iso = datetime.now(timezone.utc).isoformat()

            try:
                stat = fpath.stat()
                file_size = stat.st_size
            except Exception as exc:
                results.append({
                    "file_name": fname,
                    "relative_path": rel_path,
                    "full_path": str(fpath),
                    "file_size": 0,
                    "sha256_hash": "",
                    "file_type": "unsupported",
                    "detected_record_type": "OTHER",
                    "status": "unsupported",
                    "status_reason": f"File unreadable (stat failed): {exc}",
                    "first_read_at": now_iso,
                })
                continue

            if file_size == 0:
                sha = compute_file_sha256(fpath)
                results.append({
                    "file_name": fname,
                    "relative_path": rel_path,
                    "full_path": str(fpath),
                    "file_size": 0,
                    "sha256_hash": sha,
                    "file_type": "unsupported",
                    "detected_record_type": "OTHER",
                    "status": "unsupported",
                    "status_reason": "Empty file (0 bytes)",
                    "first_read_at": now_iso,
                })
                continue

            try:
                # FR-4.1: compute SHA-256 of raw bytes BEFORE any processing
                sha256_hash = compute_file_sha256(fpath)
            except Exception as exc:
                results.append({
                    "file_name": fname,
                    "relative_path": rel_path,
                    "full_path": str(fpath),
                    "file_size": file_size,
                    "sha256_hash": "",
                    "file_type": "unsupported",
                    "detected_record_type": "OTHER",
                    "status": "unsupported",
                    "status_reason": f"Cannot read raw bytes: {exc}",
                    "first_read_at": now_iso,
                })
                continue

            base_type = SUPPORTED_EXTENSIONS.get(ext)
            if base_type is None:
                results.append({
                    "file_name": fname,
                    "relative_path": rel_path,
                    "full_path": str(fpath),
                    "file_size": file_size,
                    "sha256_hash": sha256_hash,
                    "file_type": "unsupported",
                    "detected_record_type": "OTHER",
                    "status": "unsupported",
                    "status_reason": f"Unsupported file extension '{ext or '(none)'}'",
                    "first_read_at": now_iso,
                })
                continue

            sample = ""
            file_type = base_type
            status = "ready"
            reason = ""

            if base_type == "csv":
                sample = _peek_csv_sample(fpath)
            elif base_type in ("xlsx", "xls"):
                sample = _peek_excel_sample(fpath)
                if not sample:
                    file_type = "unsupported"
                    status = "unsupported"
                    reason = "Excel workbook could not be read or appears corrupted"
            elif base_type == "pdf":
                file_type, sample, reason = _inspect_pdf(fpath)
                if file_type == "scanned_pdf":
                    status = "needs_ocr"
                elif file_type == "unsupported":
                    status = "unsupported"
            elif base_type == "image":
                status = "needs_ocr"
                reason = "Image file lacks text layer — needs OCR (FR-6.1)"
            elif base_type == "text":
                sample = _peek_text_sample(fpath)

            detected_record_type = (
                _score_text_for_record_type(sample, fname.lower())
                if sample or file_type in ("csv", "xlsx", "xls", "native_pdf", "text")
                else _score_text_for_record_type("", fname.lower())
            )

            results.append({
                "file_name": fname,
                "relative_path": rel_path,
                "full_path": str(fpath),
                "file_size": file_size,
                "sha256_hash": sha256_hash,
                "file_type": file_type,
                "detected_record_type": detected_record_type,
                "status": status,
                "status_reason": reason,
                "first_read_at": now_iso,
            })

    return results
