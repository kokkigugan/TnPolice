"""Authentication & app-only inactivity lock endpoints (FR-1.1..1.4, FR-13.1)."""
from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.audit import log_audit_event
from backend.db import get_db
from backend.models import User, UserSession
from backend.security import (
    decrypt_text,
    encrypt_text,
    get_active_session_and_user,
    get_current_user,
    get_inactivity_timeout_minutes,
    hash_token,
    verify_password,
)
from backend.totp import build_otpauth_uri, generate_totp_secret, verify_totp_code

router = APIRouter(prefix="/api/auth", tags=["auth"])

MAX_FAILED_ATTEMPTS = 5
LOCKOUT_MINUTES = 15


class LoginRequest(BaseModel):
    username: str
    password: str
    totp_code: Optional[str] = None


class UnlockRequest(BaseModel):
    password: str


class TotpVerifyRequest(BaseModel):
    code: str


@router.post("/login")
def login(body: LoginRequest, response: Response, db: Session = Depends(get_db)):
    now = datetime.now(timezone.utc)
    user = db.query(User).filter(User.username == body.username.strip()).first()

    # Check brute-force lockout first
    if user and user.locked_until and user.locked_until > now:
        remaining = max(1, int((user.locked_until - now).total_seconds() // 60) + 1)
        log_audit_event(
            db,
            action="LOGIN_BLOCKED_LOCKOUT",
            username=user.username,
            user_id=user.id,
            user_role=user.role,
            details={"remaining_minutes": remaining},
        )
        raise HTTPException(
            status_code=429,
            detail=f"Account temporarily locked after repeated failed attempts. Try again in {remaining} min.",
        )

    if not user or not user.is_active or not verify_password(body.password, user.password_hash):
        if user:
            user.failed_login_attempts = int(user.failed_login_attempts or 0) + 1
            if user.failed_login_attempts >= MAX_FAILED_ATTEMPTS:
                user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
            db.commit()
        log_audit_event(
            db,
            action="LOGIN_FAILED",
            username=body.username.strip() or "unknown",
            details={
                "reason": "Invalid credentials or inactive account",
                "attempts": user.failed_login_attempts if user else 0,
            },
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password / தவறான பயனர்பெயர் அல்லது கடவுச்சொல்",
        )

    # Offline TOTP 2FA verification (RFC 6238 — works with zero internet/SMS)
    if user.totp_enabled and user.totp_secret_enc:
        if not body.totp_code:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="2FA_REQUIRED",
            )
        secret = decrypt_text(user.totp_secret_enc) or ""
        if not verify_totp_code(secret, body.totp_code):
            user.failed_login_attempts = int(user.failed_login_attempts or 0) + 1
            if user.failed_login_attempts >= MAX_FAILED_ATTEMPTS:
                user.locked_until = now + timedelta(minutes=LOCKOUT_MINUTES)
            db.commit()
            log_audit_event(
                db,
                action="LOGIN_2FA_FAILED",
                username=user.username,
                user_id=user.id,
                user_role=user.role,
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid 6-digit 2FA authenticator code.",
            )

    # Clear failed attempts on successful login
    user.failed_login_attempts = 0
    user.locked_until = None

    raw_token = secrets.token_urlsafe(32)
    sess = UserSession(
        user_id=user.id,
        token_hash=hash_token(raw_token),
        is_active=True,
        is_locked=False,
        last_activity_at=now,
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
        details={"totp_used": bool(user.totp_enabled)},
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
            "totp_enabled": bool(user.totp_enabled),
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
            "totp_enabled": bool(user.totp_enabled),
        },
        "is_locked": bool(sess.is_locked),
        "inactivity_timeout_minutes": get_inactivity_timeout_minutes(db),
    }


@router.post("/2fa/setup")
def setup_totp(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Generate a new offline TOTP secret (encrypted with Fernet+DPAPI)."""
    secret = generate_totp_secret()
    user.totp_secret_enc = encrypt_text(secret)
    user.totp_enabled = False
    db.commit()
    log_audit_event(
        db,
        action="TOTP_SETUP_INITIATED",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
    )
    return {
        "secret": secret,
        "otpauth_uri": build_otpauth_uri(secret, user.username),
        "note": "Offline RFC 6238 TOTP — add this secret to any authenticator app. Works with zero internet or SMS.",
    }


@router.post("/2fa/enable")
def enable_totp(body: TotpVerifyRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not user.totp_secret_enc:
        raise HTTPException(status_code=400, detail="Run 2FA setup first.")
    secret = decrypt_text(user.totp_secret_enc) or ""
    if not verify_totp_code(secret, body.code):
        raise HTTPException(status_code=400, detail="Invalid 6-digit code. Check clock & secret.")
    user.totp_enabled = True
    db.commit()
    log_audit_event(
        db,
        action="TOTP_ENABLED",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
    )
    return {"totp_enabled": True}


@router.post("/2fa/disable")
def disable_totp(body: TotpVerifyRequest, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if not user.totp_enabled or not user.totp_secret_enc:
        return {"totp_enabled": False}
    secret = decrypt_text(user.totp_secret_enc) or ""
    if not verify_totp_code(secret, body.code):
        raise HTTPException(status_code=400, detail="Invalid 6-digit authenticator code.")
    user.totp_enabled = False
    user.totp_secret_enc = None
    db.commit()
    log_audit_event(
        db,
        action="TOTP_DISABLED",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
    )
    return {"totp_enabled": False}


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
