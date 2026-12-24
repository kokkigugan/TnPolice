"""SQLAlchemy ORM schema for local PostgreSQL (FR-11.1, FR-14.1)."""
from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import (
    Boolean,
    Column,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    BigInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    username = Column(String(100), unique=True, nullable=False, index=True)
    full_name = Column(String(200), nullable=False)
    badge_number = Column(String(80), default="")
    role = Column(String(20), nullable=False)  # "IO" or "ADMIN" (FR-1.2)
    password_hash = Column(String(255), nullable=False)  # bcrypt (FR-1.4)
    preferred_language = Column(String(10), default="en")  # "en" | "ta"
    is_active = Column(Boolean, default=True, nullable=False)
    # Offline TOTP 2FA (RFC 6238 — works with zero internet/SMS)
    totp_enabled = Column(Boolean, default=False, nullable=False)
    totp_secret_enc = Column(Text, nullable=True)  # Fernet+DPAPI encrypted
    # Brute-force login lockout
    failed_login_attempts = Column(Integer, default=0, nullable=False)
    locked_until = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class CaseMember(Base):
    """Case-team confidentiality & handover access control (LEAD_IO, CO_IO, SUPERVISOR_READ_ONLY)."""
    __tablename__ = "case_members"
    __table_args__ = (UniqueConstraint("case_id", "user_id", name="uq_case_member_user"),)

    id = Column(Integer, primary_key=True)
    case_id = Column(Integer, ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    team_role = Column(String(32), nullable=False, default="CO_IO")  # LEAD_IO | CO_IO | SUPERVISOR_READ_ONLY
    added_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    added_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class UserSession(Base):
    __tablename__ = "user_sessions"

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(128), unique=True, nullable=False, index=True)
    is_active = Column(Boolean, default=True, nullable=False)
    is_locked = Column(Boolean, default=False, nullable=False)  # FR-1.4 app-only lock
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    last_activity_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key = Column(String(100), primary_key=True)
    value = Column(Text, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class ModelRegistry(Base):
    """Tracks local AI model releases, versions, licences, and SHA-256 hashes (FR-15.2, FR-15.9)."""
    __tablename__ = "model_registry"

    id = Column(Integer, primary_key=True)
    model_name = Column(String(150), nullable=False)
    version = Column(String(100), unique=True, nullable=False)
    licence = Column(String(255), nullable=False)
    sha256_hash = Column(String(128), nullable=False)
    is_active = Column(Boolean, default=False, nullable=False)
    notes = Column(Text, default="")
    metadata_json = Column(JSON, default=dict)
    installed_by = Column(String(100), default="system")
    installed_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class Case(Base):
    """FR-2.1, FR-2.2, FR-2.3."""
    __tablename__ = "cases"

    id = Column(Integer, primary_key=True, index=True)
    owner_user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    crime_number = Column(String(120), unique=True, nullable=False, index=True)
    incident_date = Column(Date, nullable=True)
    station = Column(String(200), nullable=False)
    district = Column(String(150), nullable=False)
    description = Column(Text, nullable=False)
    status = Column(String(40), default="OPEN", nullable=False)  # OPEN, UNDER_REVIEW, CLOSED
    folder_path = Column(Text, unique=True, nullable=True)  # FR-2.2: exactly one manually selected folder
    folder_assigned_at = Column(DateTime(timezone=True), nullable=True)
    last_activity_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)

    evidence_files = relationship("EvidenceFile", back_populates="case", cascade="all, delete-orphan")


class EvidenceFile(Base):
    """FR-3.1..3.5, FR-4.1..4.2."""
    __tablename__ = "evidence_files"
    __table_args__ = (UniqueConstraint("case_id", "relative_path", name="uq_case_file_relpath"),)

    id = Column(Integer, primary_key=True, index=True)
    case_id = Column(Integer, ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    file_name = Column(String(500), nullable=False)
    relative_path = Column(Text, nullable=False)
    full_path = Column(Text, nullable=False)
    file_size = Column(BigInteger, nullable=False)
    sha256_hash = Column(String(64), nullable=False, index=True)  # FR-4.1 raw bytes hash on first read
    file_type = Column(String(40), nullable=False)  # csv, xlsx, xls, native_pdf, scanned_pdf, image, text, unsupported
    detected_record_type = Column(String(40), nullable=False)  # CDR, IPDR, CAF, BANK_STATEMENT, OTHER
    override_record_type = Column(String(40), nullable=True)  # FR-3.4 manual correction by IO
    status = Column(String(40), nullable=False)  # ready, needs_ocr, parsed, partial, failed, unsupported, ocr_done, needs_review
    status_reason = Column(Text, default="")
    rows_read = Column(Integer, default=0)
    rows_imported = Column(Integer, default=0)
    rows_rejected = Column(Integer, default=0)
    import_summary_json = Column(JSON, default=dict)  # FR-5.6 full rejected rows + reasons + warnings
    first_read_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    parsed_at = Column(DateTime(timezone=True), nullable=True)

    case = relationship("Case", back_populates="evidence_files")


class IngestionJob(Base):
    """Resumable batch job tracking (Section 16 Reliability)."""
    __tablename__ = "ingestion_jobs"

    id = Column(Integer, primary_key=True, index=True)
    case_id = Column(Integer, ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    job_type = Column(String(30), nullable=False)  # PARSE | OCR
    status = Column(String(30), nullable=False, default="PENDING")  # PENDING, RUNNING, PAUSED, COMPLETED, COMPLETED_WITH_ERRORS, FAILED
    selected_file_ids = Column(JSON, default=list)
    completed_file_ids = Column(JSON, default=list)
    failed_file_errors = Column(JSON, default=list)
    current_file_id = Column(Integer, nullable=True)
    current_offset = Column(Integer, default=0)  # Row or page checkpoint for resuming
    summary_json = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at = Column(DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False)


class CdrRecord(Base):
    """FR-5.1, FR-5.5."""
    __tablename__ = "cdr_records"

    id = Column(Integer, primary_key=True)
    case_id = Column(Integer, ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    evidence_file_id = Column(Integer, ForeignKey("evidence_files.id", ondelete="CASCADE"), nullable=False, index=True)
    source_row = Column(Integer, nullable=False)  # FR-5.5 provenance
    calling_number = Column(String(64), index=True)
    called_number = Column(String(64), index=True)
    call_datetime = Column(DateTime(timezone=True), index=True)
    duration_seconds = Column(Integer, default=0)
    call_type = Column(String(64))  # IN, OUT, SMS_IN, SMS_OUT, FORWARDED, MISSED, etc.
    imei = Column(String(64), index=True)
    imsi = Column(String(64))
    cell_id = Column(String(120))
    tower_location = Column(Text)
    raw_json = Column(JSON, default=dict)

    __table_args__ = (
        Index("ix_cdr_case_calling", "case_id", "calling_number"),
        Index("ix_cdr_case_called", "case_id", "called_number"),
        Index("ix_cdr_case_dt", "case_id", "call_datetime"),
    )


class IpdrRecord(Base):
    """FR-5.2, FR-5.5."""
    __tablename__ = "ipdr_records"

    id = Column(Integer, primary_key=True)
    case_id = Column(Integer, ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    evidence_file_id = Column(Integer, ForeignKey("evidence_files.id", ondelete="CASCADE"), nullable=False, index=True)
    source_row = Column(Integer, nullable=False)
    phone_number = Column(String(64), index=True)
    source_ip = Column(String(80), index=True)
    source_port = Column(String(20))
    destination_ip = Column(String(80), index=True)
    destination_port = Column(String(20))
    session_start = Column(DateTime(timezone=True), index=True)
    session_end = Column(DateTime(timezone=True))
    data_volume_bytes = Column(BigInteger, default=0)
    public_ip = Column(String(80), index=True)
    nat_port = Column(String(40))
    raw_json = Column(JSON, default=dict)


class CafRecord(Base):
    """FR-5.3, FR-5.5."""
    __tablename__ = "caf_records"

    id = Column(Integer, primary_key=True)
    case_id = Column(Integer, ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    evidence_file_id = Column(Integer, ForeignKey("evidence_files.id", ondelete="CASCADE"), nullable=False, index=True)
    source_row_or_page = Column(String(40), nullable=False)
    phone_number = Column(String(64), index=True)
    subscriber_name = Column(String(255), index=True)
    father_spouse_name = Column(String(255))
    dob = Column(String(64))
    address = Column(Text)
    id_type = Column(String(80))
    id_number = Column(Text)  # encrypted at rest when configured
    sim_iccid = Column(String(100))
    imei_at_activation = Column(String(64), index=True)
    activation_date = Column(String(64))
    operator = Column(String(120))
    circle = Column(String(120))
    is_ocr_extract = Column(Boolean, default=False)
    ocr_confidence = Column(Float, nullable=True)
    raw_json = Column(JSON, default=dict)


class BankTransaction(Base):
    """FR-5.4, FR-5.5."""
    __tablename__ = "bank_transactions"

    id = Column(Integer, primary_key=True)
    case_id = Column(Integer, ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    evidence_file_id = Column(Integer, ForeignKey("evidence_files.id", ondelete="CASCADE"), nullable=False, index=True)
    source_row_or_page = Column(String(40), nullable=False)
    bank_name = Column(String(150))
    account_number = Column(String(100), index=True)
    txn_datetime = Column(DateTime(timezone=True), index=True)
    narration = Column(Text)
    debit = Column(Float, default=0.0)
    credit = Column(Float, default=0.0)
    balance = Column(Float, nullable=True)
    mode = Column(String(64))  # UPI, IMPS, NEFT, RTGS, ATM, CASH, etc.
    counterparty = Column(String(255), index=True)
    upi_reference = Column(String(150), index=True)
    linked_phone = Column(String(64), index=True)
    raw_json = Column(JSON, default=dict)


class OcrExtract(Base):
    """Separate OCR storage labelled 'processed extract (OCR)' (FR-6.2..6.5)."""
    __tablename__ = "ocr_extracts"

    id = Column(Integer, primary_key=True)
    case_id = Column(Integer, ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    evidence_file_id = Column(Integer, ForeignKey("evidence_files.id", ondelete="CASCADE"), nullable=False, index=True)
    page_number = Column(Integer, nullable=False)
    label = Column(String(80), default="processed extract (OCR)", nullable=False)
    extracted_text = Column(Text, nullable=False)
    confidence_score = Column(Float, nullable=False)
    needs_review = Column(Boolean, default=False, nullable=False)
    reviewed_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    output_file_path = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class GenericTextChunk(Base):
    """Stores parsed chunks for 'OTHER' text/PDF files with page/line provenance."""
    __tablename__ = "generic_text_chunks"

    id = Column(Integer, primary_key=True)
    case_id = Column(Integer, ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    evidence_file_id = Column(Integer, ForeignKey("evidence_files.id", ondelete="CASCADE"), nullable=False, index=True)
    source_row_or_page = Column(String(40), nullable=False)
    content = Column(Text, nullable=False)
    is_ocr_extract = Column(Boolean, default=False)
    ocr_confidence = Column(Float, nullable=True)


class EntityIndex(Base):
    """Cross-case entity lookup index (FR-2.4): phone, IMEI, bank account, name, IP."""
    __tablename__ = "entity_index"

    id = Column(Integer, primary_key=True)
    owner_user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    case_id = Column(Integer, ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    case_number = Column(String(120), nullable=False)
    evidence_file_id = Column(Integer, ForeignKey("evidence_files.id", ondelete="CASCADE"), nullable=False)
    source_file_name = Column(String(500), nullable=False)
    source_ref = Column(String(80), nullable=False)  # row/page ref
    entity_type = Column(String(30), nullable=False, index=True)  # PHONE, IMEI, BANK_ACCOUNT, NAME, IP
    normalized_value = Column(String(255), nullable=False, index=True)
    display_value = Column(String(255), nullable=False)

    __table_args__ = (
        Index("ix_entity_owner_type_val", "owner_user_id", "entity_type", "normalized_value"),
    )


class ChatMessage(Base):
    """Strict per-case chat history stored in local PostgreSQL (FR-11.1, FR-11.3)."""
    __tablename__ = "chat_messages"

    id = Column(Integer, primary_key=True)
    case_id = Column(Integer, ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    role = Column(String(20), nullable=False)  # user | assistant
    language = Column(String(16), default="en")  # en | ta | mixed
    content = Column(Text, nullable=False)
    citations_json = Column(JSON, default=list)
    used_ocr = Column(Boolean, default=False)
    ocr_confidence_min = Column(Float, nullable=True)
    is_legal_advisory = Column(Boolean, default=False)
    model_version = Column(String(100), nullable=True)
    metadata_json = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class ChatSummary(Base):
    """Rolling conversation memory summaries within a single case (FR-11.2, FR-11.3)."""
    __tablename__ = "chat_summaries"

    id = Column(Integer, primary_key=True)
    case_id = Column(Integer, ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    up_to_message_id = Column(Integer, nullable=False)
    summary_text = Column(Text, nullable=False)
    active_entities_json = Column(JSON, default=dict)  # last referenced phone/number/date range for follow-ups (FR-7.5)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class DocumentTemplate(Base):
    """Reusable IO-supplied document templates (FR-12.2)."""
    __tablename__ = "document_templates"

    id = Column(Integer, primary_key=True)
    name = Column(String(255), nullable=False)
    doc_type = Column(String(40), nullable=False)  # REPORT | LETTER | EMAIL_DRAFT
    language = Column(String(16), default="en")
    body_text = Column(Text, nullable=False)
    placeholders_json = Column(JSON, default=list)
    original_filename = Column(String(300), nullable=True)
    uploaded_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class GeneratedDocument(Base):
    """Versioned, hashed output documents stored outside evidence folder (FR-4.3, FR-4.4, FR-12.4..12.6)."""
    __tablename__ = "generated_documents"

    id = Column(Integer, primary_key=True)
    case_id = Column(Integer, ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    doc_group_key = Column(String(150), nullable=False, index=True)  # groups versions together
    version = Column(Integer, nullable=False, default=1)
    doc_type = Column(String(40), nullable=False)  # REPORT | LETTER | EMAIL_DRAFT
    title = Column(String(300), nullable=False)
    language = Column(String(16), default="en")
    template_id = Column(Integer, ForeignKey("document_templates.id"), nullable=True)
    pdf_path = Column(Text, nullable=True)
    pdf_sha256 = Column(String(64), nullable=True)
    docx_path = Column(Text, nullable=True)
    docx_sha256 = Column(String(64), nullable=True)
    txt_path = Column(Text, nullable=True)
    txt_sha256 = Column(String(64), nullable=True)
    source_files_json = Column(JSON, default=list)  # populated for REPORT only (FR-4.3)
    disclaimer_included = Column(Boolean, default=False)
    model_version = Column(String(100), nullable=True)
    generated_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    generated_by_username = Column(String(100), nullable=False)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class AuditLog(Base):
    """Append-only audit trail enforced by PostgreSQL trigger (FR-13.1..13.3, FR-15.9)."""
    __tablename__ = "audit_log"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, nullable=True)
    username = Column(String(100), nullable=False, index=True)
    user_role = Column(String(30), default="")
    computer_name = Column(String(150), nullable=False)
    action = Column(String(80), nullable=False, index=True)
    case_id = Column(Integer, nullable=True, index=True)
    case_number = Column(String(120), nullable=True)
    source_file_ref = Column(Text, nullable=True)
    model_version = Column(String(120), nullable=True)
    details_json = Column(JSON, default=dict)
    # Tamper-evident hash chain (detects even offline DB tampering)
    prev_hash = Column(String(64), default="0" * 64, nullable=False)
    row_hash = Column(String(64), default="", nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False, index=True)


class InvestigationRun(Base):
    """Stores an Agentic AI Coordinator run triggered by an officer objective."""
    __tablename__ = "investigation_runs"

    id = Column(Integer, primary_key=True, index=True)
    case_id = Column(Integer, ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    objective = Column(Text, nullable=False)
    target_number = Column(String(64), nullable=True)
    status = Column(String(32), default="COMPLETED", nullable=False)  # RUNNING | COMPLETED | FAILED
    plan_json = Column(JSON, default=list)
    trace_json = Column(JSON, default=list)  # Ordered execution trace for each specialized agent
    consolidated_brief = Column(Text, default="")
    model_version = Column(String(100), nullable=True)
    duration_ms = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class InvestigationFinding(Base):
    """Evidence-first finding & next-step verification record with human approval."""
    __tablename__ = "investigation_findings"

    id = Column(Integer, primary_key=True, index=True)
    case_id = Column(Integer, ForeignKey("cases.id", ondelete="CASCADE"), nullable=False, index=True)
    run_id = Column(Integer, ForeignKey("investigation_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    agent_name = Column(String(80), nullable=False)  # TelecomAgent | FinancialAgent | EvidenceVerificationAgent | CrossCaseLinkAgent | PlannerAgent
    category = Column(String(40), nullable=False)  # FINDING | GAP | NEXT_STEP | LINK | CONTRADICTION
    title = Column(String(300), nullable=False)
    detail = Column(Text, nullable=False)
    confidence = Column(String(16), default="MEDIUM", nullable=False)  # HIGH | MEDIUM | LOW
    citations_json = Column(JSON, default=list)
    supporting_records_json = Column(JSON, default=list)
    contradictory_or_missing = Column(Text, default="")
    verification_status = Column(String(24), default="UNVERIFIED", nullable=False)  # UNVERIFIED | VERIFIED | DISPUTED | APPROVED | REJECTED
    reviewer_note = Column(Text, default="")
    reviewed_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)


class AnonymisedExport(Base):
    """Tracks Admin-anonymised exports sent to the development team (FR-15.6)."""
    __tablename__ = "anonymised_exports"

    id = Column(Integer, primary_key=True)
    case_id = Column(Integer, nullable=True)
    exported_by_user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    exported_by_username = Column(String(100), nullable=False)
    export_file_path = Column(Text, nullable=False)
    export_sha256 = Column(String(64), nullable=False)
    redaction_counts_json = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), default=utcnow, nullable=False)
