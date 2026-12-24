"""PostgreSQL connection, schema creation, and append-only audit trigger setup."""
from __future__ import annotations

import hashlib
from typing import Generator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from backend.config import (
    DATABASE_URL,
    DEFAULT_CALL_BANK_WINDOW_MINUTES,
    DEFAULT_INACTIVITY_TIMEOUT_MINUTES,
    DEFAULT_MODEL_NAME,
    DEFAULT_OCR_CONFIDENCE_THRESHOLD,
    MIN_HARDWARE_SPEC,
    MODEL_DISPLAY_VERSION,
    MODEL_LICENCE,
)
from backend.models import Base

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
    connect_args={"options": "-c timezone=UTC"},
    future=True,
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _install_audit_append_only_trigger() -> None:
    """Enforce FR-13.2 at the database level: NO UPDATE or DELETE on audit_log."""
    with engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("""
                CREATE OR REPLACE FUNCTION prevent_audit_log_mutation()
                RETURNS TRIGGER AS $$
                BEGIN
                    RAISE EXCEPTION 'Audit log is append-only (FR-13.2): UPDATE and DELETE are forbidden.';
                END;
                $$ LANGUAGE plpgsql;
            """))
            conn.execute(text("DROP TRIGGER IF EXISTS trg_audit_log_no_update ON audit_log;"))
            conn.execute(text("DROP TRIGGER IF EXISTS trg_audit_log_no_delete ON audit_log;"))
            conn.execute(text("""
                CREATE TRIGGER trg_audit_log_no_update
                BEFORE UPDATE ON audit_log
                FOR EACH ROW EXECUTE FUNCTION prevent_audit_log_mutation();
            """))
            conn.execute(text("""
                CREATE TRIGGER trg_audit_log_no_delete
                BEFORE DELETE ON audit_log
                FOR EACH ROW EXECUTE FUNCTION prevent_audit_log_mutation();
            """))


def _seed_defaults() -> None:
    from backend.models import AppSetting, ModelRegistry, User
    from backend.security import hash_password

    db = SessionLocal()
    try:
        # Default settings
        defaults = {
            "inactivity_timeout_minutes": str(DEFAULT_INACTIVITY_TIMEOUT_MINUTES),
            "ocr_confidence_threshold": str(DEFAULT_OCR_CONFIDENCE_THRESHOLD),
            "call_bank_window_minutes": str(DEFAULT_CALL_BANK_WINDOW_MINUTES),
        }
        for k, v in defaults.items():
            if not db.query(AppSetting).filter(AppSetting.key == k).first():
                db.add(AppSetting(key=k, value=v))

        # Seed default Admin & IO accounts ONLY if no users exist
        if db.query(User).count() == 0:
            db.add(
                User(
                    username="admin",
                    full_name="System Administrator",
                    badge_number="ADM-001",
                    role="ADMIN",
                    password_hash=hash_password("Admin@123"),
                    preferred_language="en",
                    is_active=True,
                )
            )
            db.add(
                User(
                    username="io_officer",
                    full_name="Inspector Karthik Rajan",
                    badge_number="TN-IO-1042",
                    role="IO",
                    password_hash=hash_password("Officer@123"),
                    preferred_language="en",
                    is_active=True,
                )
            )

        # Seed initial local AI model registry entry (FR-15.2, FR-15.9)
        if db.query(ModelRegistry).count() == 0:
            # Compute deterministic manifest hash of the local model config + Ollama manifest if present
            model_sha = compute_local_model_sha256(DEFAULT_MODEL_NAME)
            db.add(
                ModelRegistry(
                    model_name=DEFAULT_MODEL_NAME,
                    version=MODEL_DISPLAY_VERSION,
                    licence=MODEL_LICENCE,
                    sha256_hash=model_sha,
                    is_active=True,
                    notes="Default local offline model configured for Tamil, English & mixed-language investigation tasks.",
                    metadata_json={
                        "embedding_model": "nomic-embed-text:latest",
                        "runtime": "Ollama local (127.0.0.1:11434)",
                        "min_hardware": MIN_HARDWARE_SPEC,
                    },
                    installed_by="system",
                )
            )
        db.commit()
    finally:
        db.close()


def compute_local_model_sha256(model_name: str) -> str:
    """Compute SHA-256 of the local Ollama model manifest / files (FR-15.9)."""
    from pathlib import Path
    import os

    home = Path(os.environ.get("USERPROFILE", str(Path.home())))
    base_name = model_name.split(":")[0]
    tag = model_name.split(":")[1] if ":" in model_name else "latest"
    manifest_path = home / ".ollama" / "models" / "manifests" / "registry.ollama.ai" / "library" / base_name / tag
    h = hashlib.sha256()
    if manifest_path.exists():
        h.update(manifest_path.read_bytes())
        return h.hexdigest()
    # Deterministic fallback identifier when manifest is located elsewhere
    h.update(f"local-model::{model_name}::configured".encode("utf-8"))
    return h.hexdigest()


def _apply_safe_migrations() -> None:
    """Idempotent column migrations for existing local PostgreSQL databases."""
    stmts = [
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS totp_enabled BOOLEAN NOT NULL DEFAULT FALSE",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS totp_secret_enc TEXT",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS failed_login_attempts INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS locked_until TIMESTAMPTZ",
        "ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS prev_hash VARCHAR(64) NOT NULL DEFAULT '0000000000000000000000000000000000000000000000000000000000000000'",
        "ALTER TABLE audit_log ADD COLUMN IF NOT EXISTS row_hash VARCHAR(64) NOT NULL DEFAULT ''",
    ]
    with engine.begin() as conn:
        for sql in stmts:
            conn.execute(text(sql))


def _backfill_case_members() -> None:
    from backend.models import Case, CaseMember
    db = SessionLocal()
    try:
        cases = db.query(Case).all()
        for c in cases:
            exists = db.query(CaseMember).filter(
                CaseMember.case_id == c.id,
                CaseMember.user_id == c.owner_user_id,
            ).first()
            if not exists:
                db.add(CaseMember(
                    case_id=c.id,
                    user_id=c.owner_user_id,
                    team_role="LEAD_IO",
                    added_by_user_id=c.owner_user_id,
                ))
        db.commit()
    finally:
        db.close()


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    _apply_safe_migrations()
    _install_audit_append_only_trigger()
    _seed_defaults()
    _backfill_case_members()
