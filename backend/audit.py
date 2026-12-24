"""Append-only, hash-chained audit trail (FR-13.1, FR-13.2, FR-15.9).

Each new row computes SHA-256 over `prev_hash` + canonical event fields, creating
a tamper-evident ledger that detects even offline DB superuser modifications.
Never writes case data to text log files outside the database (Section 16).
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from backend.config import COMPUTER_NAME
from backend.models import AuditLog

GENESIS_HASH = "0" * 64


def _compute_row_hash(
    prev_hash: str,
    created_at_iso: str,
    username: str,
    action: str,
    case_id: Optional[int],
    source_file_ref: Optional[str],
    model_version: Optional[str],
    details: dict[str, Any],
) -> str:
    canonical = json.dumps(
        {
            "prev_hash": prev_hash,
            "created_at": created_at_iso,
            "username": username,
            "action": action,
            "case_id": case_id,
            "source_file_ref": source_file_ref or "",
            "model_version": model_version or "",
            "details": details or {},
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def log_audit_event(
    db: Session,
    *,
    action: str,
    username: str,
    user_id: Optional[int] = None,
    user_role: Optional[str] = None,
    case_id: Optional[int] = None,
    case_number: Optional[str] = None,
    source_file_ref: Optional[str] = None,
    model_version: Optional[str] = None,
    details: Optional[dict[str, Any]] = None,
    commit: bool = True,
) -> AuditLog:
    """Append an immutable, hash-chained entry to the PostgreSQL audit_log table."""
    last = db.query(AuditLog).order_by(AuditLog.id.desc()).first()
    prev_hash = last.row_hash if (last and last.row_hash) else GENESIS_HASH
    now = datetime.now(timezone.utc)
    det = details or {}
    row_hash = _compute_row_hash(
        prev_hash,
        now.isoformat(),
        username,
        action,
        case_id,
        source_file_ref,
        model_version,
        det,
    )
    entry = AuditLog(
        user_id=user_id,
        username=username,
        user_role=user_role or "",
        computer_name=COMPUTER_NAME,
        action=action,
        case_id=case_id,
        case_number=case_number,
        source_file_ref=source_file_ref,
        model_version=model_version,
        details_json=det,
        prev_hash=prev_hash,
        row_hash=row_hash,
        created_at=now,
    )
    db.add(entry)
    if commit:
        db.commit()
        db.refresh(entry)
    return entry


def verify_audit_chain(db: Session) -> dict[str, Any]:
    """Verify hash-chain integrity across all hash-chained audit_log rows."""
    rows = db.query(AuditLog).order_by(AuditLog.id.asc()).all()
    chained_count = 0
    legacy_count = 0
    broken: list[dict[str, Any]] = []
    expected_prev: Optional[str] = None

    for r in rows:
        if not r.row_hash:
            # Pre-upgrade legacy row created before hash chaining was enabled
            legacy_count += 1
            expected_prev = None
            continue
        chained_count += 1
        if expected_prev is not None and r.prev_hash != expected_prev:
            broken.append({"id": r.id, "reason": "prev_hash link mismatch"})
        recomputed = _compute_row_hash(
            r.prev_hash,
            r.created_at.isoformat(),
            r.username,
            r.action,
            r.case_id,
            r.source_file_ref,
            r.model_version,
            r.details_json or {},
        )
        if recomputed != r.row_hash:
            broken.append({"id": r.id, "reason": "row_hash content mismatch"})
        expected_prev = r.row_hash

    return {
        "valid": len(broken) == 0,
        "total_rows": len(rows),
        "chained_rows_verified": chained_count,
        "legacy_pre_chain_rows": legacy_count,
        "latest_hash": expected_prev or GENESIS_HASH,
        "broken_links": broken,
    }
