"""Case management, read-only folder scanning, parsing, resumable jobs & OCR (IO only).

Enforces FR-1.3 (IO only), FR-2.1..2.4, FR-3.1..3.5, FR-4.1..4.2, FR-5.1..5.6, FR-6.1..6.5.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.audit import log_audit_event
from backend.db import get_db
from backend.entities import find_cross_case_links
from backend.models import (
    BankTransaction,
    CafRecord,
    Case,
    CaseMember,
    CdrRecord,
    EvidenceFile,
    IngestionJob,
    IpdrRecord,
    OcrExtract,
    User,
)
from backend.ocr_engine import get_ocr_status_info, run_ocr_for_file
from backend.parsers import run_parse_job
from backend.scanner import is_excluded_path, scan_folder
from backend.security import check_case_access, get_accessible_case_ids, require_io

router = APIRouter(prefix="/api/cases", tags=["cases"])


class CaseCreateRequest(BaseModel):
    crime_number: str
    incident_date: Optional[str] = None
    station: str
    district: str
    description: str


class CaseUpdateRequest(BaseModel):
    status: Optional[str] = None
    description: Optional[str] = None


class FolderAssignRequest(BaseModel):
    folder_path: str


class RecordTypeOverrideRequest(BaseModel):
    record_type: str  # CDR | IPDR | CAF | BANK_STATEMENT | OTHER


class ParseSelectionRequest(BaseModel):
    file_ids: list[int]


class OcrTriggerRequest(BaseModel):
    file_id: int
    start_page: int = 1


def _get_owned_case(db: Session, case_id: int, user: User, *, require_write: bool = False, require_lead: bool = False) -> Case:
    case, _ = check_case_access(db, case_id, user, require_write=require_write, require_lead=require_lead)
    return case


def _serialize_case(db: Session, c: Case) -> dict:
    file_cnt = db.query(func.count(EvidenceFile.id)).filter(EvidenceFile.case_id == c.id).scalar() or 0
    cdr_cnt = db.query(func.count(CdrRecord.id)).filter(CdrRecord.case_id == c.id).scalar() or 0
    ipdr_cnt = db.query(func.count(IpdrRecord.id)).filter(IpdrRecord.case_id == c.id).scalar() or 0
    caf_cnt = db.query(func.count(CafRecord.id)).filter(CafRecord.case_id == c.id).scalar() or 0
    bank_cnt = db.query(func.count(BankTransaction.id)).filter(BankTransaction.case_id == c.id).scalar() or 0
    return {
        "id": c.id,
        "crime_number": c.crime_number,
        "incident_date": str(c.incident_date) if c.incident_date else None,
        "station": c.station,
        "district": c.district,
        "description": c.description,
        "status": c.status,
        "folder_path": c.folder_path,
        "folder_assigned_at": c.folder_assigned_at.isoformat() if c.folder_assigned_at else None,
        "last_activity_at": c.last_activity_at.isoformat() if c.last_activity_at else None,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "counts": {
            "files": file_cnt,
            "cdr": cdr_cnt,
            "ipdr": ipdr_cnt,
            "caf": caf_cnt,
            "bank": bank_cnt,
        },
    }


def _serialize_file(f: EvidenceFile) -> dict:
    return {
        "id": f.id,
        "case_id": f.case_id,
        "file_name": f.file_name,
        "relative_path": f.relative_path,
        "file_size": f.file_size,
        "sha256_hash": f.sha256_hash,
        "file_type": f.file_type,
        "detected_record_type": f.detected_record_type,
        "override_record_type": f.override_record_type,
        "effective_record_type": f.override_record_type or f.detected_record_type,
        "status": f.status,
        "status_reason": f.status_reason,
        "rows_read": f.rows_read,
        "rows_imported": f.rows_imported,
        "rows_rejected": f.rows_rejected,
        "import_summary": f.import_summary_json or {},
        "first_read_at": f.first_read_at.isoformat() if f.first_read_at else None,
        "parsed_at": f.parsed_at.isoformat() if f.parsed_at else None,
    }


@router.get("")
def list_cases(user: User = Depends(require_io), db: Session = Depends(get_db)):
    accessible = get_accessible_case_ids(db, user)
    if not accessible:
        return {"cases": []}
    cases = (
        db.query(Case)
        .filter(Case.id.in_(accessible))
        .order_by(Case.last_activity_at.desc())
        .all()
    )
    role_map = {
        m.case_id: m.team_role
        for m in db.query(CaseMember).filter(CaseMember.user_id == user.id, CaseMember.case_id.in_(accessible)).all()
    }
    out = []
    for c in cases:
        d = _serialize_case(db, c)
        d["my_team_role"] = role_map.get(c.id, "LEAD_IO" if c.owner_user_id == user.id else "CO_IO")
        out.append(d)
    return {"cases": out}


@router.post("")
def create_case(body: CaseCreateRequest, user: User = Depends(require_io), db: Session = Depends(get_db)):
    if db.query(Case).filter(Case.crime_number == body.crime_number.strip()).first():
        raise HTTPException(status_code=400, detail="Crime number already exists.")
    inc_date = None
    if body.incident_date:
        try:
            inc_date = date.fromisoformat(body.incident_date)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid incident_date format (expected YYYY-MM-DD).")

    c = Case(
        owner_user_id=user.id,
        crime_number=body.crime_number.strip(),
        incident_date=inc_date,
        station=body.station.strip(),
        district=body.district.strip(),
        description=body.description.strip(),
        status="OPEN",
        # FR-2.2: Never assign folders automatically
        folder_path=None,
    )
    db.add(c)
    db.commit()
    db.refresh(c)
    db.add(CaseMember(
        case_id=c.id,
        user_id=user.id,
        team_role="LEAD_IO",
        added_by_user_id=user.id,
    ))
    db.commit()
    log_audit_event(
        db,
        action="CASE_CREATED",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
        case_id=c.id,
        case_number=c.crime_number,
    )
    return {"case": _serialize_case(db, c)}


@router.get("/{case_id}")
def get_case(case_id: int, user: User = Depends(require_io), db: Session = Depends(get_db)):
    c = _get_owned_case(db, case_id, user)
    log_audit_event(
        db,
        action="CASE_ACCESS",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
        case_id=c.id,
        case_number=c.crime_number,
    )
    return {"case": _serialize_case(db, c)}


@router.patch("/{case_id}")
def update_case(case_id: int, body: CaseUpdateRequest, user: User = Depends(require_io), db: Session = Depends(get_db)):
    c = _get_owned_case(db, case_id, user, require_write=True)
    if body.status in ("OPEN", "UNDER_REVIEW", "CLOSED"):
        c.status = body.status
    if body.description is not None:
        c.description = body.description.strip()
    c.last_activity_at = datetime.now(timezone.utc)
    db.commit()
    return {"case": _serialize_case(db, c)}


@router.post("/browse-folder")
def native_browse_folder(user: User = Depends(require_io)):
    """Open local OS folder dialog on desktop machine for manual folder picking (FR-2.2)."""
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        selected = filedialog.askdirectory(title="Select Evidence Folder (Read-Only)")
        root.destroy()
        return {"folder_path": selected or ""}
    except Exception:
        return {"folder_path": ""}


@router.post("/{case_id}/assign-folder")
def assign_folder(
    case_id: int,
    body: FolderAssignRequest,
    user: User = Depends(require_io),
    db: Session = Depends(get_db),
):
    """Link exactly ONE manually selected folder to the case (FR-2.2)."""
    c = _get_owned_case(db, case_id, user, require_write=True)
    raw_path = body.folder_path.strip()
    if not raw_path:
        raise HTTPException(status_code=400, detail="Folder path is required.")
    p = Path(raw_path).resolve()
    if not p.exists() or not p.is_dir():
        raise HTTPException(status_code=400, detail=f"Folder does not exist or is not readable: {raw_path}")
    if is_excluded_path(p):
        raise HTTPException(status_code=400, detail="System-managed output folder cannot be assigned as an evidence folder (FR-12.6).")

    # Enforce 1 folder -> 1 case uniqueness (FR-2.2)
    other = db.query(Case).filter(Case.folder_path == str(p), Case.id != c.id).first()
    if other:
        raise HTTPException(
            status_code=400,
            detail=f"This folder is already linked to case {other.crime_number}. Each folder links to one case.",
        )

    c.folder_path = str(p)
    c.folder_assigned_at = datetime.now(timezone.utc)
    c.last_activity_at = datetime.now(timezone.utc)
    db.commit()
    log_audit_event(
        db,
        action="FOLDER_ASSIGNED",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
        case_id=c.id,
        case_number=c.crime_number,
        source_file_ref=str(p),
    )
    return {"case": _serialize_case(db, c)}


@router.post("/{case_id}/scan")
def scan_case_folder(case_id: int, user: User = Depends(require_io), db: Session = Depends(get_db)):
    """Read-only scan & SHA-256 hash on first read — DOES NOT parse files (FR-3.1..3.5, FR-4.1..4.2)."""
    c = _get_owned_case(db, case_id, user, require_write=True)
    if not c.folder_path:
        raise HTTPException(status_code=400, detail="Assign an evidence folder before scanning.")

    try:
        items = scan_folder(c.folder_path)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    existing_map = {
        ef.relative_path: ef
        for ef in db.query(EvidenceFile).filter(EvidenceFile.case_id == c.id).all()
    }
    tampered_warnings: list[str] = []

    for it in items:
        ex = existing_map.get(it["relative_path"])
        if ex:
            # Verify raw evidence hash has NOT changed since first read!
            if ex.sha256_hash and it["sha256_hash"] and ex.sha256_hash != it["sha256_hash"]:
                tampered_warnings.append(
                    f"INTEGRITY ALERT: '{it['file_name']}' SHA-256 changed since first read!"
                )
            continue
        db.add(EvidenceFile(
            case_id=c.id,
            file_name=it["file_name"],
            relative_path=it["relative_path"],
            full_path=it["full_path"],
            file_size=it["file_size"],
            sha256_hash=it["sha256_hash"],
            file_type=it["file_type"],
            detected_record_type=it["detected_record_type"],
            status=it["status"],
            status_reason=it["status_reason"],
        ))
    c.last_activity_at = datetime.now(timezone.utc)
    db.commit()

    files = db.query(EvidenceFile).filter(EvidenceFile.case_id == c.id).order_by(EvidenceFile.id.asc()).all()
    log_audit_event(
        db,
        action="FOLDER_SCANNED",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
        case_id=c.id,
        case_number=c.crime_number,
        source_file_ref=c.folder_path,
        details={"files_found": len(files), "integrity_warnings": len(tampered_warnings)},
    )
    return {
        "files": [_serialize_file(f) for f in files],
        "integrity_warnings": tampered_warnings,
        "message": "Scan complete. Review detected record types and confirm which files to parse. (FR-3.2, FR-3.3)",
    }


@router.get("/{case_id}/files")
def list_case_files(case_id: int, user: User = Depends(require_io), db: Session = Depends(get_db)):
    c = _get_owned_case(db, case_id, user)
    files = db.query(EvidenceFile).filter(EvidenceFile.case_id == c.id).order_by(EvidenceFile.id.asc()).all()
    jobs = (
        db.query(IngestionJob)
        .filter(IngestionJob.case_id == c.id)
        .order_by(IngestionJob.id.desc())
        .limit(10)
        .all()
    )
    return {
        "files": [_serialize_file(f) for f in files],
        "ocr_status": get_ocr_status_info(),
        "jobs": [
            {
                "id": j.id,
                "job_type": j.job_type,
                "status": j.status,
                "selected_count": len(j.selected_file_ids or []),
                "completed_count": len(j.completed_file_ids or []),
                "failed_errors": j.failed_file_errors or [],
                "summary": j.summary_json or {},
                "created_at": j.created_at.isoformat(),
            }
            for j in jobs
        ],
    }


@router.patch("/{case_id}/files/{file_id}/record-type")
def override_record_type(
    case_id: int,
    file_id: int,
    body: RecordTypeOverrideRequest,
    user: User = Depends(require_io),
    db: Session = Depends(get_db),
):
    """FR-3.4: Allow IO to correct any record type misclassification."""
    c = _get_owned_case(db, case_id, user, require_write=True)
    rt = body.record_type.upper()
    if rt not in ("CDR", "IPDR", "CAF", "BANK_STATEMENT", "OTHER"):
        raise HTTPException(status_code=400, detail="Invalid record type.")
    ef = db.query(EvidenceFile).filter(EvidenceFile.id == file_id, EvidenceFile.case_id == c.id).first()
    if not ef:
        raise HTTPException(status_code=404, detail="File not found.")
    ef.override_record_type = rt
    db.commit()
    log_audit_event(
        db,
        action="RECORD_TYPE_OVERRIDE",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
        case_id=c.id,
        case_number=c.crime_number,
        source_file_ref=ef.file_name,
        details={"detected": ef.detected_record_type, "override": rt},
    )
    return {"file": _serialize_file(ef)}


@router.post("/{case_id}/parse")
def parse_selected_files(
    case_id: int,
    body: ParseSelectionRequest,
    user: User = Depends(require_io),
    db: Session = Depends(get_db),
):
    """FR-3.3: Parse ONLY the IO-confirmed subset of files, with full import summary (FR-5.6)."""
    c = _get_owned_case(db, case_id, user, require_write=True)
    if not body.file_ids:
        raise HTTPException(status_code=400, detail="Select at least one file to parse.")

    job = IngestionJob(
        case_id=c.id,
        user_id=user.id,
        job_type="PARSE",
        status="PENDING",
        selected_file_ids=body.file_ids,
        completed_file_ids=[],
        failed_file_errors=[],
    )
    db.add(job)
    db.commit()
    db.refresh(job)

    summary = run_parse_job(db, c, job)
    c.last_activity_at = datetime.now(timezone.utc)
    db.commit()

    log_audit_event(
        db,
        action="FILES_PARSED",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
        case_id=c.id,
        case_number=c.crime_number,
        source_file_ref=f"{len(body.file_ids)} file(s)",
        details={
            "job_id": job.id,
            "rows_read": summary.get("total_rows_read", 0),
            "rows_imported": summary.get("total_rows_imported", 0),
            "rows_rejected": summary.get("total_rows_rejected", 0),
        },
    )
    files = db.query(EvidenceFile).filter(EvidenceFile.case_id == c.id).order_by(EvidenceFile.id.asc()).all()
    return {
        "job_id": job.id,
        "status": job.status,
        "summary": summary,
        "files": [_serialize_file(f) for f in files],
    }


@router.post("/{case_id}/jobs/{job_id}/resume")
def resume_job(case_id: int, job_id: int, user: User = Depends(require_io), db: Session = Depends(get_db)):
    """Resume an interrupted batch parsing job (Section 16 Reliability)."""
    c = _get_owned_case(db, case_id, user)
    job = db.query(IngestionJob).filter(IngestionJob.id == job_id, IngestionJob.case_id == c.id).first()
    if not job:
        raise HTTPException(status_code=404, detail="Job not found.")
    summary = run_parse_job(db, c, job)
    log_audit_event(
        db,
        action="JOB_RESUMED",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
        case_id=c.id,
        case_number=c.crime_number,
        details={"job_id": job.id, "status": job.status},
    )
    return {"job_id": job.id, "status": job.status, "summary": summary}


@router.post("/{case_id}/ocr")
def trigger_ocr(
    case_id: int,
    body: OcrTriggerRequest,
    user: User = Depends(require_io),
    db: Session = Depends(get_db),
):
    """Optional Section 6: Run local page-by-page OCR ONLY when triggered by the IO."""
    c = _get_owned_case(db, case_id, user, require_write=True)
    ef = db.query(EvidenceFile).filter(EvidenceFile.id == body.file_id, EvidenceFile.case_id == c.id).first()
    if not ef:
        raise HTTPException(status_code=404, detail="File not found.")
    res = run_ocr_for_file(db, c, ef, start_page=body.start_page)
    log_audit_event(
        db,
        action="OCR_RUN",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
        case_id=c.id,
        case_number=c.crime_number,
        source_file_ref=ef.file_name,
        details={"ok": res.get("ok"), "pages": res.get("pages_processed", 0), "flagged": len(res.get("flagged_pages", []))},
    )
    return {"result": res, "file": _serialize_file(ef)}


@router.get("/{case_id}/ocr-extracts")
def list_ocr_extracts(case_id: int, user: User = Depends(require_io), db: Session = Depends(get_db)):
    c = _get_owned_case(db, case_id, user)
    rows = db.query(OcrExtract).filter(OcrExtract.case_id == c.id).order_by(OcrExtract.evidence_file_id, OcrExtract.page_number).all()
    return {
        "extracts": [
            {
                "id": r.id,
                "evidence_file_id": r.evidence_file_id,
                "page_number": r.page_number,
                "label": r.label,
                "extracted_text": r.extracted_text,
                "confidence_score": r.confidence_score,
                "needs_review": r.needs_review,
                "reviewed": r.reviewed_at is not None,
            }
            for r in rows
        ]
    }


@router.post("/{case_id}/ocr-extracts/{extract_id}/mark-reviewed")
def mark_ocr_reviewed(case_id: int, extract_id: int, user: User = Depends(require_io), db: Session = Depends(get_db)):
    c = _get_owned_case(db, case_id, user)
    r = db.query(OcrExtract).filter(OcrExtract.id == extract_id, OcrExtract.case_id == c.id).first()
    if not r:
        raise HTTPException(status_code=404, detail="OCR extract not found.")
    r.needs_review = False
    r.reviewed_by_user_id = user.id
    r.reviewed_at = datetime.now(timezone.utc)
    db.commit()
    return {"ok": True}


@router.get("/{case_id}/cross-case-links")
def get_cross_case_links(case_id: int, user: User = Depends(require_io), db: Session = Depends(get_db)):
    """FR-2.4: Show entities shared across the same IO's cases with citations."""
    c = _get_owned_case(db, case_id, user)
    links = find_cross_case_links(db, c, c.owner_user_id, limit=150)
    return {"links": links}


# ---- Case-Team Members & Handover (Strict team-only confidentiality) ----

class AddTeamMemberRequest(BaseModel):
    username: str
    team_role: str = "CO_IO"  # CO_IO | SUPERVISOR_READ_ONLY | LEAD_IO


@router.get("/{case_id}/team")
def list_case_team(case_id: int, user: User = Depends(require_io), db: Session = Depends(get_db)):
    c, my_role = check_case_access(db, case_id, user)
    members = db.query(CaseMember).filter(CaseMember.case_id == c.id).all()
    user_map = {u.id: u for u in db.query(User).filter(User.id.in_([m.user_id for m in members])).all()} if members else {}
    return {
        "my_team_role": my_role,
        "members": [
            {
                "id": m.id,
                "user_id": m.user_id,
                "username": user_map[m.user_id].username if m.user_id in user_map else "",
                "full_name": user_map[m.user_id].full_name if m.user_id in user_map else "",
                "badge_number": user_map[m.user_id].badge_number if m.user_id in user_map else "",
                "team_role": m.team_role,
                "added_at": m.added_at.isoformat(),
            }
            for m in members
        ],
        "available_officers": [
            {"username": u.username, "full_name": u.full_name, "badge_number": u.badge_number}
            for u in db.query(User).filter(User.role == "IO", User.is_active == True).order_by(User.username).all()
        ],
    }


@router.post("/{case_id}/team")
def add_case_team_member(
    case_id: int,
    body: AddTeamMemberRequest,
    user: User = Depends(require_io),
    db: Session = Depends(get_db),
):
    c = _get_owned_case(db, case_id, user, require_lead=True)
    role = body.team_role.upper()
    if role not in ("LEAD_IO", "CO_IO", "SUPERVISOR_READ_ONLY"):
        raise HTTPException(status_code=400, detail="team_role must be LEAD_IO, CO_IO, or SUPERVISOR_READ_ONLY.")
    target = db.query(User).filter(User.username == body.username.strip(), User.is_active == True).first()
    if not target:
        raise HTTPException(status_code=404, detail="Officer username not found.")
    if target.role != "IO":
        raise HTTPException(status_code=400, detail="Administrators cannot be added to investigation case teams (FR-1.3).")

    existing = db.query(CaseMember).filter(CaseMember.case_id == c.id, CaseMember.user_id == target.id).first()
    if existing:
        existing.team_role = role
    else:
        db.add(CaseMember(case_id=c.id, user_id=target.id, team_role=role, added_by_user_id=user.id))
    db.commit()
    log_audit_event(
        db,
        action="CASE_TEAM_UPDATED",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
        case_id=c.id,
        case_number=c.crime_number,
        details={"member_username": target.username, "team_role": role},
    )
    return {"ok": True, "username": target.username, "team_role": role}


@router.delete("/{case_id}/team/{member_user_id}")
def remove_case_team_member(
    case_id: int,
    member_user_id: int,
    user: User = Depends(require_io),
    db: Session = Depends(get_db),
):
    c = _get_owned_case(db, case_id, user, require_lead=True)
    if member_user_id == user.id:
        raise HTTPException(status_code=400, detail="Lead IO cannot remove themselves without transferring lead first.")
    m = db.query(CaseMember).filter(CaseMember.case_id == c.id, CaseMember.user_id == member_user_id).first()
    if not m:
        raise HTTPException(status_code=404, detail="Team member not found.")
    db.delete(m)
    db.commit()
    log_audit_event(
        db,
        action="CASE_TEAM_MEMBER_REMOVED",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
        case_id=c.id,
        case_number=c.crime_number,
        details={"removed_user_id": member_user_id},
    )
    return {"ok": True}
