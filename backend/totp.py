"""Offline RFC 6238 TOTP Two-Factor Authentication (no internet / no SMS required).

Uses Python standard library only (`hmac`, `hashlib`, `base64`, `struct`, `secrets`).
Secrets are stored encrypted via Fernet+DPAPI in PostgreSQL.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote


def generate_totp_secret() -> str:
    """Return a 160-bit Base32 secret compatible with Google/Microsoft Authenticator."""
    raw = secrets.token_bytes(20)
    return base64.b32encode(raw).decode("ascii").rstrip("=")


def _normalize_b32(secret: str) -> bytes:
    s = secret.strip().replace(" ", "").upper()
    pad = (-len(s)) % 8
    return base64.b32decode(s + ("=" * pad))


def totp_code_at(secret: str, timestamp: float | None = None, period: int = 30, digits: int = 6) -> str:
    key = _normalize_b32(secret)
    ts = int(timestamp if timestamp is not None else time.time())
    counter = ts // period
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = (struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code_int).zfill(digits)


def verify_totp_code(secret: str, code: str, window: int = 1, period: int = 30) -> bool:
    """Verify a 6-digit TOTP code allowing ±window clock skew."""
    clean = (code or "").strip().replace(" ", "")
    if not (clean.isdigit() and len(clean) == 6):
        return False
    now = time.time()
    for step in range(-window, window + 1):
        expected = totp_code_at(secret, timestamp=now + step * period, period=period)
        if hmac.compare_digest(expected, clean):
            return True
    return False


def build_otpauth_uri(secret: str, username: str, issuer: str = "INVESTIGATE-AI TNPolice") -> str:
    return (
        f"otpauth://totp/{quote(issuer)}:{quote(username)}"
        f"?secret={secret}&issuer={quote(issuer)}&algorithm=SHA1&digits=6&period=30"
    )
