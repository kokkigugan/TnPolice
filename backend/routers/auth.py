"""Authentication & app-only inactivity lock endpoints (FR-1.1..1.4, FR-13.1)."""
from __future__ import annotations

import secrets
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.audit import log_audit_event
from backend.db import get_db
from backend.models import User, UserSession
from backend.security import (
    get_active_session_and_user,
    get_inactivity_timeout_minutes,
    hash_token,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


class UnlockRequest(BaseModel):
    password: str


@router.post("/login")
def login(body: LoginRequest, response: Response, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.username == body.username.strip()).first()
    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        log_audit_event(
            db,
            action="LOGIN_FAILED",
            username=body.username.strip() or "unknown",
            details={"reason": "Invalid credentials or inactive account"},
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password / தவறான பயனர்பெயர் அல்லது கடவுச்சொல்",
        )

    raw_token = secrets.token_urlsafe(32)
    sess = UserSession(
        user_id=user.id,
        token_hash=hash_token(raw_token),
        is_active=True,
        is_locked=False,
        last_activity_at=datetime.now(timezone.utc),
    )
    db.add(sess)
    db.commit()

    response.set_cookie(
        key="tn_session",
        value=raw_token,
        httponly=True,
        samesite="strict",
        secure=False,  # localhost 127.0.0.1 desktop app
    )
    log_audit_event(
        db,
        action="LOGIN",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
    )
    timeout_min = get_inactivity_timeout_minutes(db)
    return {
        "token": raw_token,
        "user": {
            "id": user.id,
            "username": user.username,
            "full_name": user.full_name,
            "badge_number": user.badge_number,
            "role": user.role,
            "preferred_language": user.preferred_language,
        },
        "inactivity_timeout_minutes": timeout_min,
        "is_locked": False,
    }


@router.get("/me")
def me(request: Request, db: Session = Depends(get_db)):
    sess, user = get_active_session_and_user(request, db, allow_locked=True)
    return {
        "user": {
            "id": user.id,
            "username": user.username,
            "full_name": user.full_name,
            "badge_number": user.badge_number,
            "role": user.role,
            "preferred_language": user.preferred_language,
        },
        "is_locked": bool(sess.is_locked),
        "inactivity_timeout_minutes": get_inactivity_timeout_minutes(db),
    }


@router.post("/lock")
def lock_app(request: Request, db: Session = Depends(get_db)):
    """Lock the application screen only (FR-1.4)."""
    sess, user = get_active_session_and_user(request, db, allow_locked=True)
    sess.is_locked = True
    db.commit()
    log_audit_event(
        db,
        action="APP_LOCKED",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
    )
    return {"is_locked": True}


@router.post("/unlock")
def unlock_app(body: UnlockRequest, request: Request, db: Session = Depends(get_db)):
    """Unlock the locked application by verifying the user's password (FR-1.4)."""
    sess, user = get_active_session_and_user(request, db, allow_locked=True)
    if not verify_password(body.password, user.password_hash):
        log_audit_event(
            db,
            action="APP_UNLOCK_FAILED",
            username=user.username,
            user_id=user.id,
            user_role=user.role,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect password / தவறான கடவுச்சொல்",
        )
    sess.is_locked = False
    sess.last_activity_at = datetime.now(timezone.utc)
    db.commit()
    log_audit_event(
        db,
        action="APP_UNLOCKED",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
    )
    return {"is_locked": False}


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    try:
        sess, user = get_active_session_and_user(request, db, allow_locked=True)
        sess.is_active = False
        db.commit()
        log_audit_event(
            db,
            action="LOGOUT",
            username=user.username,
            user_id=user.id,
            user_role=user.role,
        )
    except HTTPException:
        pass
    response.delete_cookie("tn_session")
    return {"ok": True}
