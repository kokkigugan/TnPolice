"""Append-only audit trail helper (FR-13.1, FR-13.2, FR-15.9).

Never writes case data to text log files outside the database (Section 16).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from backend.config import COMPUTER_NAME
from backend.models import AuditLog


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
    """Append an immutable entry to the PostgreSQL audit_log table."""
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
        details_json=details or {},
        created_at=datetime.now(timezone.utc),
    )
    db.add(entry)
    if commit:
        db.commit()
        db.refresh(entry)
    return entry
