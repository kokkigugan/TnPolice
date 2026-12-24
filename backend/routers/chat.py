"""Case-isolated chat & structured analysis endpoints (IO only — FR-1.3)."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.ai_engine import get_active_model_info, run_chat_turn
from backend.analysis import (
    build_case_evidence_summary,
    cross_record_correlation,
    detect_patterns,
    frequency_and_ranking,
    suggest_next_steps,
    suspect_number_profile,
)
from backend.audit import log_audit_event
from backend.db import get_db
from backend.entities import find_cross_case_links
from backend.models import Case, ChatMessage, User
from backend.security import require_io

router = APIRouter(prefix="/api/cases/{case_id}", tags=["chat-analysis"])


class ChatRequest(BaseModel):
    message: str


def _owned_case(db: Session, case_id: int, user: User) -> Case:
    c = db.query(Case).filter(Case.id == case_id, Case.owner_user_id == user.id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Case not found.")
    return c


@router.get("/chat/history")
def chat_history(case_id: int, user: User = Depends(require_io), db: Session = Depends(get_db)):
    """FR-11.1, FR-11.3: Return chat history strictly for this case only."""
    c = _owned_case(db, case_id, user)
    msgs = (
        db.query(ChatMessage)
        .filter(ChatMessage.case_id == c.id)
        .order_by(ChatMessage.id.asc())
        .all()
    )
    return {
        "case_id": c.id,
        "crime_number": c.crime_number,
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "language": m.language,
                "content": m.content,
                "citations": m.citations_json or [],
                "used_ocr": bool(m.used_ocr),
                "ocr_confidence_min": m.ocr_confidence_min,
                "is_legal_advisory": bool(m.is_legal_advisory),
                "model_version": m.model_version,
                "suggested_doc_action": (m.metadata_json or {}).get("suggested_doc_action"),
                "created_at": m.created_at.isoformat(),
            }
            for m in msgs
        ],
    }


@router.post("/chat")
def send_chat(
    case_id: int,
    body: ChatRequest,
    user: User = Depends(require_io),
    db: Session = Depends(get_db),
):
    c = _owned_case(db, case_id, user)
    q = (body.message or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    res = run_chat_turn(db, c, user, q, use_llm=True)
    model_info = get_active_model_info(db)
    # Audit query WITHOUT writing case content to external logs (FR-13.1, FR-15.9, Section 16)
    log_audit_event(
        db,
        action="ANALYSIS_CHAT_QUERY",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
        case_id=c.id,
        case_number=c.crime_number,
        model_version=model_info["version"],
        details={
            "language": res["message"]["language"],
            "used_ocr": res["message"]["used_ocr"],
            "is_legal_advisory": res["message"]["is_legal_advisory"],
            "citation_count": len(res["message"]["citations"]),
        },
    )
    return res


@router.get("/analysis/profile")
def api_number_profile(
    case_id: int,
    number: str = Query(..., min_length=4),
    user: User = Depends(require_io),
    db: Session = Depends(get_db),
):
    c = _owned_case(db, case_id, user)
    res = suspect_number_profile(db, c, number)
    log_audit_event(
        db, action="ANALYSIS_NUMBER_PROFILE", username=user.username, user_id=user.id, user_role=user.role, case_id=c.id, case_number=c.crime_number
    )
    return res


@router.get("/analysis/frequency")
def api_frequency(
    case_id: int,
    start_hour: int = Query(2, ge=0, le=23),
    end_hour: int = Query(4, ge=0, le=23),
    phone: Optional[str] = None,
    user: User = Depends(require_io),
    db: Session = Depends(get_db),
):
    c = _owned_case(db, case_id, user)
    return frequency_and_ranking(db, c, start_hour=start_hour, end_hour=end_hour, phone_filter=phone)


@router.get("/analysis/correlation")
def api_correlation(
    case_id: int,
    window_minutes: Optional[int] = Query(None, ge=1, le=1440),
    user: User = Depends(require_io),
    db: Session = Depends(get_db),
):
    c = _owned_case(db, case_id, user)
    return cross_record_correlation(db, c, window_minutes=window_minutes)


@router.get("/analysis/patterns")
def api_patterns(case_id: int, user: User = Depends(require_io), db: Session = Depends(get_db)):
    c = _owned_case(db, case_id, user)
    return detect_patterns(db, c)


@router.get("/analysis/next-steps")
def api_next_steps(case_id: int, user: User = Depends(require_io), db: Session = Depends(get_db)):
    c = _owned_case(db, case_id, user)
    return {"steps": suggest_next_steps(db, c)}


@router.get("/analysis/summary")
def api_summary(case_id: int, user: User = Depends(require_io), db: Session = Depends(get_db)):
    c = _owned_case(db, case_id, user)
    return build_case_evidence_summary(db, c)


@router.get("/analysis/overview")
def api_overview(case_id: int, user: User = Depends(require_io), db: Session = Depends(get_db)):
    c = _owned_case(db, case_id, user)
    return {
        "summary": build_case_evidence_summary(db, c),
        "frequency": frequency_and_ranking(db, c, start_hour=2, end_hour=4),
        "correlation": cross_record_correlation(db, c),
        "patterns": detect_patterns(db, c),
        "next_steps": suggest_next_steps(db, c),
        "cross_case_links": find_cross_case_links(db, c, user.id, limit=50),
    }
