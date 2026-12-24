"""Authentication, RBAC, password hashing, and local encryption at rest.

Implements FR-1.1, FR-1.2, FR-1.3, FR-1.4, and Section 16 Security.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from typing import Optional

import bcrypt
from cryptography.fernet import Fernet
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from backend.config import KEY_FILE_PATH, SESSION_SECRET
from backend.db import get_db
from backend.models import User, UserSession


# ---------------------------------------------------------------------------
# Encryption at rest (Section 16: encrypted at rest where supported)
# Uses Fernet (AES-128-CBC + HMAC-SHA256) with local machine key.
# On Windows, protects the master key file via DPAPI when available.
# ---------------------------------------------------------------------------

def _dpapi_protect(data: bytes) -> bytes:
    if os.name != "nt":
        return data
    try:
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        blob_in = DATA_BLOB(len(data), ctypes.cast(ctypes.create_string_buffer(data), ctypes.POINTER(ctypes.c_char)))
        blob_out = DATA_BLOB()
        if crypt32.CryptProtectData(ctypes.byref(blob_in), "TnPoliceKey", None, None, None, 0, ctypes.byref(blob_out)):
            try:
                return ctypes.string_at(blob_out.pbData, blob_out.cbData)
            finally:
                kernel32.LocalFree(blob_out.pbData)
    except Exception:
        pass
    return data


def _dpapi_unprotect(data: bytes) -> bytes:
    if os.name != "nt":
        return data
    try:
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        blob_in = DATA_BLOB(len(data), ctypes.cast(ctypes.create_string_buffer(data), ctypes.POINTER(ctypes.c_char)))
        blob_out = DATA_BLOB()
        if crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)):
            try:
                return ctypes.string_at(blob_out.pbData, blob_out.cbData)
            finally:
                kernel32.LocalFree(blob_out.pbData)
    except Exception:
        pass
    return data


def _get_fernet() -> Fernet:
    env_key = os.getenv("TN_ENCRYPTION_KEY", "").strip()
    if env_key:
        return Fernet(env_key.encode("utf-8"))
    if KEY_FILE_PATH.exists():
        raw = KEY_FILE_PATH.read_bytes()
        unprotected = _dpapi_unprotect(raw)
        try:
            return Fernet(unprotected)
        except Exception:
            return Fernet(raw)
    key = Fernet.generate_key()
    KEY_FILE_PATH.write_bytes(_dpapi_protect(key))
    return Fernet(key)


_FERNET: Optional[Fernet] = None


def encrypt_text(plaintext: Optional[str]) -> Optional[str]:
    if plaintext is None:
        return None
    global _FERNET
    if _FERNET is None:
        _FERNET = _get_fernet()
    token = _FERNET.encrypt(plaintext.encode("utf-8"))
    return "enc::" + token.decode("ascii")


def decrypt_text(value: Optional[str]) -> Optional[str]:
    if value is None:
        return None
    if not value.startswith("enc::"):
        return value
    global _FERNET
    if _FERNET is None:
        _FERNET = _get_fernet()
    token = value[5:].encode("ascii")
    return _FERNET.decrypt(token).decode("utf-8")


# ---------------------------------------------------------------------------
# Password hashing (bcrypt, FR-1.4)
# ---------------------------------------------------------------------------

def hash_password(password: str) -> str:
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Session tokens (stored hashed in PostgreSQL for server-side revocation & lock)
# ---------------------------------------------------------------------------

def hash_token(token: str) -> str:
    return hmac.new(SESSION_SECRET.encode("utf-8"), token.encode("utf-8"), hashlib.sha256).hexdigest()


def extract_bearer_token(request: Request) -> Optional[str]:
    auth = request.headers.get("Authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    cookie_tok = request.cookies.get("tn_session")
    if cookie_tok:
        return cookie_tok.strip()
    return None


def get_inactivity_timeout_minutes(db: Session) -> int:
    from backend.models import AppSetting
    from backend.config import DEFAULT_INACTIVITY_TIMEOUT_MINUTES

    setting = db.query(AppSetting).filter(AppSetting.key == "inactivity_timeout_minutes").first()
    if setting:
        try:
            val = int(setting.value)
            return max(1, min(480, val))
        except ValueError:
            pass
    return DEFAULT_INACTIVITY_TIMEOUT_MINUTES


def get_active_session_and_user(
    request: Request,
    db: Session = Depends(get_db),
    allow_locked: bool = False,
) -> tuple[UserSession, User]:
    token = extract_bearer_token(request)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required / உள்நுழைவு அவசியம்",
        )
    tok_hash = hash_token(token)
    sess = (
        db.query(UserSession)
        .filter(UserSession.token_hash == tok_hash, UserSession.is_active == True)
        .first()
    )
    if not sess:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session / அமர்வு செல்லுபடியாகாது",
        )
    user = db.query(User).filter(User.id == sess.user_id, User.is_active == True).first()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User disabled or missing / பயனர் முடக்கப்பட்டுள்ளார்",
        )

    # Check server-enforced inactivity lock (FR-1.4)
    timeout_min = get_inactivity_timeout_minutes(db)
    now_ts = time.time()
    last_ts = sess.last_activity_at.timestamp() if sess.last_activity_at else now_ts
    if not sess.is_locked and (now_ts - last_ts) >= timeout_min * 60:
        sess.is_locked = True
        db.commit()

    if sess.is_locked and not allow_locked:
        raise HTTPException(
            status_code=423,
            detail="Application locked due to inactivity. Please re-enter password. / செயலி பூட்டப்பட்டுள்ளது.",
        )

    if not allow_locked:
        from datetime import datetime, timezone
        sess.last_activity_at = datetime.now(timezone.utc)
        db.commit()

    return sess, user


def get_current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> User:
    _, user = get_active_session_and_user(request, db, allow_locked=False)
    return user


# ---------------------------------------------------------------------------
# Backend-enforced RBAC dependencies (FR-1.2, FR-1.3)
# ---------------------------------------------------------------------------

def require_io(user: User = Depends(get_current_user)) -> User:
    """Only Investigating Officers (IO) may access chat, parsing, or document generation.

    Administrators are explicitly BLOCKED at the backend (FR-1.3).
    """
    if user.role != "IO":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Access denied: Only Investigating Officers (IO) may perform this action. "
                "Administrators are not permitted to use chat, parse files, or generate documents. (FR-1.3)"
            ),
        )
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    """Only Administrators may manage users, audit logs, anonymisation, and model updates."""
    if user.role != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: Administrator role required. (FR-1.3)",
        )
    return user


# ---------------------------------------------------------------------------
# Case-Team RBAC (strict team-level confidentiality + handover support)
# Roles: LEAD_IO | CO_IO | SUPERVISOR_READ_ONLY
# ---------------------------------------------------------------------------

def check_case_access(
    db: Session,
    case_id: int,
    user: User,
    *,
    require_write: bool = False,
    require_lead: bool = False,
):
    """Return (case, team_role) if user is an authorized member of the case team."""
    from backend.models import Case, CaseMember

    case = db.query(Case).filter(Case.id == case_id).first()
    if not case:
        raise HTTPException(status_code=404, detail="Case not found.")

    member = (
        db.query(CaseMember)
        .filter(CaseMember.case_id == case.id, CaseMember.user_id == user.id)
        .first()
    )
    if member:
        team_role = member.team_role
    elif case.owner_user_id == user.id:
        team_role = "LEAD_IO"
    else:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: You are not assigned to this case team.",
        )

    if require_lead and team_role != "LEAD_IO":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: Only the Lead IO may manage case team members or handovers.",
        )
    if require_write and team_role == "SUPERVISOR_READ_ONLY":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Access denied: Supervisor role is read-only on this case.",
        )
    return case, team_role


def get_accessible_case_ids(db: Session, user: User) -> list[int]:
    """Return all case IDs the user is authorized to access (owner or team member)."""
    from backend.models import Case, CaseMember

    owned = [r[0] for r in db.query(Case.id).filter(Case.owner_user_id == user.id).all()]
    member_ids = [r[0] for r in db.query(CaseMember.case_id).filter(CaseMember.user_id == user.id).all()]
    return sorted(set(owned) | set(member_ids))
