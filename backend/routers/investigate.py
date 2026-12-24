"""INVESTIGATE-AI Agentic Coordinator, Multi-Hop Graph, Unified Timeline & Verification API.

Enforces FR-1.3 (IO only) + case-team RBAC (`check_case_access`).
Supervisors (`SUPERVISOR_READ_ONLY`) may inspect runs/graphs/timelines/findings,
while launching new runs or approving findings requires write access.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.agent_coordinator import run_agentic_investigation, serialize_finding, serialize_run
from backend.audit import log_audit_event
from backend.db import get_db
from backend.graph_engine import build_investigation_graph
from backend.models import InvestigationFinding, InvestigationRun, User
from backend.security import check_case_access, get_accessible_case_ids, require_io
from backend.timeline_engine import build_unified_timeline

router = APIRouter(prefix="/api/cases/{case_id}/investigate", tags=["investigate-ai"])


class RunObjectiveRequest(BaseModel):
    objective: str
    target_number: Optional[str] = None


class VerifyFindingRequest(BaseModel):
    status: str  # VERIFIED | DISPUTED | APPROVED | REJECTED
    reviewer_note: str = ""


@router.post("/run")
def launch_agentic_run(
    case_id: int,
    body: RunObjectiveRequest,
    user: User = Depends(require_io),
    db: Session = Depends(get_db),
):
    c, _ = check_case_access(db, case_id, user, require_write=True)
    obj = (body.objective or "").strip()
    if len(obj) < 5:
        raise HTTPException(status_code=400, detail="Please enter a clear investigation objective.")
    accessible = get_accessible_case_ids(db, user)
    res = run_agentic_investigation(db, c, user, obj, accessible, target_number=body.target_number)
    log_audit_event(
        db,
        action="AGENTIC_RUN_COMPLETED",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
        case_id=c.id,
        case_number=c.crime_number,
        model_version=res["run"].get("model_version"),
        details={
            "run_id": res["run"]["id"],
            "findings_count": len(res["findings"]),
            "duration_ms": res["run"]["duration_ms"],
        },
    )
    return res


@router.get("/runs")
def list_runs(case_id: int, user: User = Depends(require_io), db: Session = Depends(get_db)):
    c, _ = check_case_access(db, case_id, user)
    runs = (
        db.query(InvestigationRun)
        .filter(InvestigationRun.case_id == c.id)
        .order_by(InvestigationRun.id.desc())
        .limit(15)
        .all()
    )
    findings = (
        db.query(InvestigationFinding)
        .filter(InvestigationFinding.case_id == c.id)
        .order_by(InvestigationFinding.id.asc())
        .all()
    )
    return {
        "runs": [serialize_run(r) for r in runs],
        "findings": [serialize_finding(f) for f in findings],
    }


@router.patch("/findings/{finding_id}/verify")
def verify_finding(
    case_id: int,
    finding_id: int,
    body: VerifyFindingRequest,
    user: User = Depends(require_io),
    db: Session = Depends(get_db),
):
    c, _ = check_case_access(db, case_id, user, require_write=True)
    st = body.status.upper()
    if st not in ("VERIFIED", "DISPUTED", "APPROVED", "REJECTED"):
        raise HTTPException(status_code=400, detail="status must be VERIFIED, DISPUTED, APPROVED, or REJECTED.")
    f = db.query(InvestigationFinding).filter(
        InvestigationFinding.id == finding_id,
        InvestigationFinding.case_id == c.id,
    ).first()
    if not f:
        raise HTTPException(status_code=404, detail="Finding not found.")
    f.verification_status = st
    f.reviewer_note = body.reviewer_note.strip()
    f.reviewed_by_user_id = user.id
    f.reviewed_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(f)
    log_audit_event(
        db,
        action="FINDING_HUMAN_REVIEWED",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
        case_id=c.id,
        case_number=c.crime_number,
        details={"finding_id": f.id, "agent": f.agent_name, "category": f.category, "status": st},
    )
    return {"finding": serialize_finding(f)}


@router.get("/graph")
def get_case_graph(case_id: int, user: User = Depends(require_io), db: Session = Depends(get_db)):
    c, _ = check_case_access(db, case_id, user)
    accessible = get_accessible_case_ids(db, user)
    return build_investigation_graph(db, accessible, focus_case_id=c.id)


@router.get("/timeline")
def get_case_timeline(case_id: int, user: User = Depends(require_io), db: Session = Depends(get_db)):
    c, _ = check_case_access(db, case_id, user)
    return build_unified_timeline(db, c, limit=300)
