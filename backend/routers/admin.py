"""Administrator-only endpoints (FR-1.3, FR-13.2, FR-13.3, FR-15.6, FR-15.9).

Administrators manage user accounts, view/export the append-only audit log,
anonymise case data before dev-team sharing, configure lock/OCR settings, and
install local model updates. NO endpoint permits editing or deleting audit entries.
"""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.ai_guardrails import validate_local_model_name
from backend.anonymiser import build_anonymised_case_payload, export_anonymised_case
from backend.audit import log_audit_event, verify_audit_chain
from backend.config import APP_DATA_DIR, MIN_HARDWARE_SPEC
from backend.db import compute_local_model_sha256, engine, get_db
from backend.models import AnonymisedExport, AppSetting, AuditLog, Case, ModelRegistry, User
from backend.security import hash_password, require_admin

router = APIRouter(prefix="/api/admin", tags=["admin"])


class CreateUserRequest(BaseModel):
    username: str
    full_name: str
    badge_number: str = ""
    role: str  # IO | ADMIN
    password: str
    preferred_language: str = "en"


class UpdateUserRequest(BaseModel):
    full_name: Optional[str] = None
    badge_number: Optional[str] = None
    is_active: Optional[bool] = None
    new_password: Optional[str] = None


class SettingsUpdateRequest(BaseModel):
    inactivity_timeout_minutes: Optional[int] = None
    ocr_confidence_threshold: Optional[float] = None
    call_bank_window_minutes: Optional[int] = None


class InstallModelUpdateRequest(BaseModel):
    model_name: str
    version: str
    licence: str
    sha256_hash: Optional[str] = None
    notes: str = ""
    activate: bool = True


# ---- Users ----

@router.get("/users")
def list_users(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    users = db.query(User).order_by(User.id.asc()).all()
    return {
        "users": [
            {
                "id": u.id,
                "username": u.username,
                "full_name": u.full_name,
                "badge_number": u.badge_number,
                "role": u.role,
                "preferred_language": u.preferred_language,
                "is_active": u.is_active,
                "created_at": u.created_at.isoformat(),
            }
            for u in users
        ]
    }


@router.post("/users")
def create_user(body: CreateUserRequest, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    role = body.role.upper()
    if role not in ("IO", "ADMIN"):
        raise HTTPException(status_code=400, detail="Role must be IO or ADMIN.")
    if len(body.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")
    if db.query(User).filter(User.username == body.username.strip()).first():
        raise HTTPException(status_code=400, detail="Username already exists.")

    u = User(
        username=body.username.strip(),
        full_name=body.full_name.strip(),
        badge_number=body.badge_number.strip(),
        role=role,
        password_hash=hash_password(body.password),
        preferred_language=body.preferred_language or "en",
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    log_audit_event(
        db,
        action="USER_CREATED",
        username=admin.username,
        user_id=admin.id,
        user_role=admin.role,
        details={"created_username": u.username, "role": u.role},
    )
    return {"user": {"id": u.id, "username": u.username, "full_name": u.full_name, "role": u.role, "is_active": u.is_active}}


@router.patch("/users/{user_id}")
def update_user(user_id: int, body: UpdateUserRequest, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    u = db.query(User).filter(User.id == user_id).first()
    if not u:
        raise HTTPException(status_code=404, detail="User not found.")
    if body.full_name is not None:
        u.full_name = body.full_name.strip()
    if body.badge_number is not None:
        u.badge_number = body.badge_number.strip()
    if body.is_active is not None:
        u.is_active = body.is_active
    if body.new_password:
        if len(body.new_password) < 6:
            raise HTTPException(status_code=400, detail="Password must be at least 6 characters.")
        u.password_hash = hash_password(body.new_password)
    db.commit()
    log_audit_event(
        db,
        action="USER_UPDATED",
        username=admin.username,
        user_id=admin.id,
        user_role=admin.role,
        details={"target_username": u.username, "is_active": u.is_active, "password_reset": bool(body.new_password)},
    )
    return {"ok": True}


# ---- Append-Only Audit Log (FR-13.1..13.3) ----

@router.get("/audit-log")
def view_audit_log(
    action: Optional[str] = None,
    username: Optional[str] = None,
    limit: int = Query(200, ge=1, le=2000),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    q = db.query(AuditLog)
    if action:
        q = q.filter(AuditLog.action == action)
    if username:
        q = q.filter(AuditLog.username == username)
    rows = q.order_by(AuditLog.id.desc()).limit(limit).all()
    return {
        "entries": [
            {
                "id": r.id,
                "username": r.username,
                "user_role": r.user_role,
                "computer_name": r.computer_name,
                "action": r.action,
                "case_id": r.case_id,
                "case_number": r.case_number,
                "source_file_ref": r.source_file_ref,
                "model_version": r.model_version,
                "details": r.details_json or {},
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    }


@router.get("/audit-log/export")
def export_audit_log(
    fmt: str = Query("csv"),
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    rows = db.query(AuditLog).order_by(AuditLog.id.asc()).all()
    log_audit_event(
        db,
        action="AUDIT_LOG_EXPORTED",
        username=admin.username,
        user_id=admin.id,
        user_role=admin.role,
        details={"format": fmt, "row_count": len(rows)},
    )
    if fmt.lower() == "json":
        payload = [
            {
                "id": r.id,
                "username": r.username,
                "user_role": r.user_role,
                "computer_name": r.computer_name,
                "action": r.action,
                "case_number": r.case_number,
                "source_file_ref": r.source_file_ref,
                "model_version": r.model_version,
                "details": r.details_json or {},
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
        raw = json.dumps(payload, indent=2, ensure_ascii=False).encode("utf-8")
        return StreamingResponse(
            io.BytesIO(raw),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="audit_log_export.json"'},
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["id", "timestamp", "username", "role", "computer_name", "action", "case_number", "source_file_ref", "model_version", "details"])
    for r in rows:
        writer.writerow([
            r.id,
            r.created_at.isoformat(),
            r.username,
            r.user_role,
            r.computer_name,
            r.action,
            r.case_number or "",
            r.source_file_ref or "",
            r.model_version or "",
            json.dumps(r.details_json or {}, ensure_ascii=False),
        ])
    return StreamingResponse(
        io.BytesIO(buf.getvalue().encode("utf-8-sig")),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="audit_log_export.csv"'},
    )


# ---- Anonymised Case Data Export (FR-15.6) ----

@router.get("/cases-summary")
def list_cases_for_anonymisation(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Lists only metadata IDs/refs so Admin can select a case to anonymise (no raw case content)."""
    cases = db.query(Case).order_by(Case.id.desc()).all()
    exports = db.query(AnonymisedExport).order_by(AnonymisedExport.id.desc()).limit(25).all()
    return {
        "cases": [
            {
                "id": c.id,
                "crime_number": c.crime_number,
                "status": c.status,
                "created_at": c.created_at.isoformat(),
            }
            for c in cases
        ],
        "exports": [
            {
                "id": e.id,
                "case_id": e.case_id,
                "exported_by": e.exported_by_username,
                "export_sha256": e.export_sha256,
                "redaction_counts": e.redaction_counts_json or {},
                "created_at": e.created_at.isoformat(),
            }
            for e in exports
        ],
    }


@router.get("/anonymise/{case_id}/preview")
def preview_anonymisation(case_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    c = db.query(Case).filter(Case.id == case_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Case not found.")
    payload, counts = build_anonymised_case_payload(db, c)
    return {
        "redaction_counts": counts,
        "sample": {
            "case_metadata": payload["case_metadata"],
            "caf_records": payload["caf_records"][:3],
            "cdr_records": payload["cdr_records"][:3],
            "bank_transactions": payload["bank_transactions"][:3],
        },
    }


@router.post("/anonymise/{case_id}/export")
def run_anonymised_export(case_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    c = db.query(Case).filter(Case.id == case_id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Case not found.")
    rec = export_anonymised_case(db, c, admin)
    log_audit_event(
        db,
        action="ANONYMISED_DATA_EXPORTED",
        username=admin.username,
        user_id=admin.id,
        user_role=admin.role,
        case_id=c.id,
        case_number=c.crime_number,
        source_file_ref=Path(rec.export_file_path).name,
        details={"sha256": rec.export_sha256, "redactions": rec.redaction_counts_json},
    )
    return {
        "export_id": rec.id,
        "sha256": rec.export_sha256,
        "redaction_counts": rec.redaction_counts_json,
    }


@router.get("/anonymise/exports/{export_id}/download")
def download_anonymised_export(export_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rec = db.query(AnonymisedExport).filter(AnonymisedExport.id == export_id).first()
    if not rec or not Path(rec.export_file_path).exists():
        raise HTTPException(status_code=404, detail="Export file not found.")
    return FileResponse(path=rec.export_file_path, media_type="application/json", filename=Path(rec.export_file_path).name)


# ---- Model Registry & Offline Updates (FR-15.2, FR-15.9, FR-15.12) ----

@router.get("/models")
def list_models(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(ModelRegistry).order_by(ModelRegistry.id.desc()).all()
    return {
        "models": [
            {
                "id": m.id,
                "model_name": m.model_name,
                "version": m.version,
                "licence": m.licence,
                "sha256_hash": m.sha256_hash,
                "is_active": m.is_active,
                "notes": m.notes,
                "installed_by": m.installed_by,
                "installed_at": m.installed_at.isoformat(),
            }
            for m in rows
        ],
        "min_hardware_spec": MIN_HARDWARE_SPEC,
    }


@router.post("/models/install")
def install_model_update(body: InstallModelUpdateRequest, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    try:
        validate_local_model_name(body.model_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    if db.query(ModelRegistry).filter(ModelRegistry.version == body.version.strip()).first():
        raise HTTPException(status_code=400, detail="Model version already exists in registry.")

    sha = (body.sha256_hash or "").strip() or compute_local_model_sha256(body.model_name)
    if body.activate:
        db.query(ModelRegistry).update({ModelRegistry.is_active: False})

    rec = ModelRegistry(
        model_name=body.model_name.strip(),
        version=body.version.strip(),
        licence=body.licence.strip(),
        sha256_hash=sha,
        is_active=body.activate,
        notes=body.notes.strip(),
        installed_by=admin.username,
    )
    db.add(rec)
    db.commit()
    db.refresh(rec)
    log_audit_event(
        db,
        action="MODEL_UPDATE_INSTALLED",
        username=admin.username,
        user_id=admin.id,
        user_role=admin.role,
        model_version=rec.version,
        details={"model_name": rec.model_name, "sha256_hash": rec.sha256_hash, "activated": rec.is_active},
    )
    return {"model": {"id": rec.id, "model_name": rec.model_name, "version": rec.version, "sha256_hash": rec.sha256_hash, "is_active": rec.is_active}}


# ---- Settings (FR-1.4 lock timeout, FR-6.4 OCR threshold, FR-8.3 correlation window) ----

@router.get("/settings")
def get_settings(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(AppSetting).all()
    return {"settings": {r.key: r.value for r in rows}}


@router.patch("/settings")
def update_settings(body: SettingsUpdateRequest, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    updates = {}
    if body.inactivity_timeout_minutes is not None:
        updates["inactivity_timeout_minutes"] = str(max(1, min(480, body.inactivity_timeout_minutes)))
    if body.ocr_confidence_threshold is not None:
        updates["ocr_confidence_threshold"] = str(max(0.0, min(100.0, body.ocr_confidence_threshold)))
    if body.call_bank_window_minutes is not None:
        updates["call_bank_window_minutes"] = str(max(1, min(1440, body.call_bank_window_minutes)))

    for k, v in updates.items():
        row = db.query(AppSetting).filter(AppSetting.key == k).first()
        if row:
            row.value = v
        else:
            db.add(AppSetting(key=k, value=v))
    db.commit()
    log_audit_event(
        db,
        action="SETTINGS_UPDATED",
        username=admin.username,
        user_id=admin.id,
        user_role=admin.role,
        details=updates,
    )
    return {"settings": updates}


# ---- Tamper-Evident Audit Chain Verification & DB Maintenance ----

@router.get("/audit-log/verify-chain")
def check_audit_chain(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Mathematically verify SHA-256 hash chain across audit_log rows."""
    res = verify_audit_chain(db)
    log_audit_event(
        db,
        action="AUDIT_CHAIN_VERIFIED",
        username=admin.username,
        user_id=admin.id,
        user_role=admin.role,
        details={"valid": res["valid"], "chained_rows": res["chained_rows_verified"]},
    )
    return res


@router.get("/db-health")
def get_db_health(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Report PostgreSQL security & maintenance metrics (no case payloads)."""
    from sqlalchemy import text
    with engine.connect() as conn:
        pg_ver = conn.execute(text("SELECT version()")).scalar() or ""
        db_size = conn.execute(text("SELECT pg_size_pretty(pg_database_size(current_database()))")).scalar() or ""
        triggers = conn.execute(text("SELECT count(*) FROM information_schema.triggers WHERE event_object_table = 'audit_log'")).scalar() or 0
        counts = {}
        for tbl in ("users", "cases", "evidence_files", "cdr_records", "ipdr_records", "caf_records", "bank_transactions", "audit_log", "investigation_runs", "investigation_findings"):
            try:
                counts[tbl] = conn.execute(text(f"SELECT count(*) FROM {tbl}")).scalar() or 0
            except Exception:
                counts[tbl] = 0
    backup_dir = APP_DATA_DIR / "db_backups"
    backups = sorted(
        [{"name": p.name, "size_kb": round(p.stat().st_size / 1024, 1)} for p in backup_dir.glob("*.enc")],
        key=lambda x: x["name"],
        reverse=True,
    ) if backup_dir.exists() else []
    return {
        "postgres_version": pg_ver.split(",")[0],
        "database_size": db_size,
        "audit_triggers_active": int(triggers),
        "table_counts": counts,
        "encrypted_backups": backups[:10],
        "encryption_at_rest": "Fernet AES-128-CBC + HMAC-SHA256 (DPAPI-protected local key)",
    }


@router.post("/db-backup")
def create_encrypted_backup(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Create an encrypted local PostgreSQL backup (.enc) and SHA-256 manifest."""
    from scripts.db_maintenance import run_encrypted_backup
    res = run_encrypted_backup()
    log_audit_event(
        db,
        action="DB_ENCRYPTED_BACKUP_CREATED",
        username=admin.username,
        user_id=admin.id,
        user_role=admin.role,
        source_file_ref=res.get("file_name", ""),
        details={"sha256": res.get("sha256", ""), "size_bytes": res.get("size_bytes", 0)},
    )
    return res
