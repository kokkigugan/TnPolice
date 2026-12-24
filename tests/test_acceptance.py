"""Comprehensive acceptance test suite covering FR-1 through FR-16 against real PostgreSQL.

Run after portable PostgreSQL 16 is initialized:
    pytest tests/test_acceptance.py -v
"""
from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.ai_guardrails import validate_local_model_name  # noqa: E402
from backend.config import OUTPUT_DOCS_DIR, REPORT_DISCLAIMER  # noqa: E402
from backend.db import SessionLocal, engine, init_db  # noqa: E402
from backend.main import app  # noqa: E402
from backend.models import AuditLog, Case, ChatMessage, GeneratedDocument, User  # noqa: E402
from backend.scanner import is_excluded_path  # noqa: E402
from scripts.generate_sample_data import generate_all  # noqa: E402


@pytest.fixture(scope="module")
def ctx():
    from scripts.setup_postgres import ensure_postgres_running
    ensure_postgres_running()
    init_db()
    samples = generate_all(include_100k=True)
    client = TestClient(app)
    return {"client": client, "samples": samples}


def _login(client: TestClient, username: str, password: str) -> str:
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return r.json()["token"]


def _auth(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


def test_fr1_auth_rbac_and_lock(ctx):
    c = ctx["client"]
    # FR-1.1: Unauthenticated access blocked
    assert c.get("/api/cases").status_code == 401

    # FR-1.2 & FR-1.4: Login with bcrypt-verified passwords
    io_tok = _login(c, "io_officer", "Officer@123")
    admin_tok = _login(c, "admin", "Admin@123")

    # Confirm password stored hashed (bcrypt prefix $2)
    db = SessionLocal()
    u = db.query(User).filter(User.username == "io_officer").first()
    assert u.password_hash.startswith("$2")
    db.close()

    # FR-1.3: Backend-enforced RBAC — Admin CANNOT use chat, parse, or generate docs
    assert c.get("/api/cases", headers=_auth(admin_tok)).status_code == 403
    assert c.post("/api/cases/1/parse", json={"file_ids": [1]}, headers=_auth(admin_tok)).status_code == 403
    assert c.post("/api/cases/1/chat", json={"message": "hi"}, headers=_auth(admin_tok)).status_code == 403
    assert c.post("/api/cases/1/documents/generate", json={"template_id": 1, "title": "x"}, headers=_auth(admin_tok)).status_code == 403

    # IO CANNOT access Admin endpoints
    assert c.get("/api/admin/users", headers=_auth(io_tok)).status_code == 403
    assert c.get("/api/admin/audit-log", headers=_auth(io_tok)).status_code == 403

    # FR-1.4: App-only lock & unlock with password
    assert c.post("/api/auth/lock", headers=_auth(io_tok)).status_code == 200
    assert c.get("/api/cases", headers=_auth(io_tok)).status_code == 423
    assert c.post("/api/auth/unlock", json={"password": "wrong"}, headers=_auth(io_tok)).status_code == 401
    assert c.post("/api/auth/unlock", json={"password": "Officer@123"}, headers=_auth(io_tok)).status_code == 200
    assert c.get("/api/cases", headers=_auth(io_tok)).status_code == 200


def test_fr2_fr3_fr4_fr5_cases_scan_hash_parse_and_cross_links(ctx):
    c = ctx["client"]
    samples = ctx["samples"]
    io_tok = _login(c, "io_officer", "Officer@123")
    hdr = _auth(io_tok)

    # Create or reuse two linked cases with unique crime numbers for repeatable tests
    ts_tag = str(int(time.time()))[-5:]
    r1 = c.post("/api/cases", json={
        "crime_number": f"TN-T1-{ts_tag}",
        "incident_date": "2026-03-10",
        "station": "T Nagar PS",
        "district": "Chennai",
        "description": "Online UPI fraud scam investigation with suspicious telecom calls and bank layering.",
    }, headers=hdr)
    assert r1.status_code == 200, r1.text
    case1_id = r1.json()["case"]["id"]

    r2 = c.post("/api/cases", json={
        "crime_number": f"TN-T2-{ts_tag}",
        "incident_date": "2026-03-14",
        "station": "Race Course PS",
        "district": "Coimbatore",
        "description": "Related mule account fraud report.",
    }, headers=hdr)
    assert r2.status_code == 200, r2.text
    case2_id = r2.json()["case"]["id"]

    # Copy sample folders to temp isolated paths per test run so folder uniqueness holds cleanly
    import shutil, tempfile
    tmp_root = Path(tempfile.mkdtemp(prefix="tnp_test_"))
    f1 = tmp_root / "c1"
    f2 = tmp_root / "c2"
    shutil.copytree(samples["case_1_folder"], f1)
    shutil.copytree(samples["case_2_folder"], f2)

    # Snapshot raw SHA-256 of original CDR before app touches it (FR-4.2)
    orig_cdr = f1 / "cdr_airtel_meta.csv"
    sha_before = hashlib.sha256(orig_cdr.read_bytes()).hexdigest()

    # FR-2.2: Assign folder; reject assigning same folder to another case
    assert c.post(f"/api/cases/{case1_id}/assign-folder", json={"folder_path": str(f1)}, headers=hdr).status_code == 200
    assert c.post(f"/api/cases/{case2_id}/assign-folder", json={"folder_path": str(f1)}, headers=hdr).status_code == 400
    assert c.post(f"/api/cases/{case2_id}/assign-folder", json={"folder_path": str(f2)}, headers=hdr).status_code == 200

    # FR-3.1, FR-3.2, FR-3.5, FR-4.1: Read-only scan (NO parsing yet!)
    scan1 = c.post(f"/api/cases/{case1_id}/scan", headers=hdr)
    assert scan1.status_code == 200, scan1.text
    files1 = scan1.json()["files"]
    by_name = {f["file_name"]: f for f in files1}

    assert by_name["cdr_airtel_meta.csv"]["detected_record_type"] == "CDR"
    assert by_name["cdr_airtel_meta.csv"]["sha256_hash"] == sha_before
    assert by_name["ipdr_jio_nat.csv"]["detected_record_type"] == "IPDR"
    assert by_name["caf_subscribers.csv"]["detected_record_type"] == "CAF"
    assert by_name["caf_doc.pdf"]["detected_record_type"] == "CAF"
    assert by_name["sbi_statement.csv"]["detected_record_type"] == "BANK_STATEMENT"
    assert by_name["scanned_receipt.png"]["status"] == "needs_ocr"
    assert by_name["corrupt_notes.bin"]["status"] == "unsupported"
    assert by_name["cdr_airtel_meta.csv"]["rows_imported"] == 0  # NOT parsed before confirmation!

    # FR-3.4: Manual record-type override
    ovr = c.patch(
        f"/api/cases/{case1_id}/files/{by_name['caf_doc.pdf']['id']}/record-type",
        json={"record_type": "CAF"},
        headers=hdr,
    )
    assert ovr.status_code == 200

    # FR-3.3 & FR-5.1..5.6: Parse confirmed subset
    ready_ids = [f["id"] for f in files1 if f["status"] == "ready"]
    p1 = c.post(f"/api/cases/{case1_id}/parse", json={"file_ids": ready_ids}, headers=hdr)
    assert p1.status_code == 200, p1.text
    summ1 = p1.json()["summary"]
    assert summ1["total_rows_imported"] >= 18
    # Bad CDR row must be reported as rejected — never silently discarded (FR-5.6)!
    assert summ1["total_rows_rejected"] >= 1

    # FR-4.2: Verify original evidence file bytes are 100% UNALTERED
    sha_after = hashlib.sha256(orig_cdr.read_bytes()).hexdigest()
    assert sha_after == sha_before

    # Scan & parse Case 2
    scan2 = c.post(f"/api/cases/{case2_id}/scan", headers=hdr)
    ready_ids2 = [f["id"] for f in scan2.json()["files"] if f["status"] == "ready"]
    p2 = c.post(f"/api/cases/{case2_id}/parse", json={"file_ids": ready_ids2}, headers=hdr)
    assert p2.status_code == 200

    # FR-2.4: Verify cross-case links detected (phone, IMEI, IP, bank account)
    links = c.get(f"/api/cases/{case1_id}/cross-case-links", headers=hdr).json()["links"]
    linked_types = {l["entity_type"] for l in links}
    assert "PHONE" in linked_types
    assert "IMEI" in linked_types
    assert "IP" in linked_types
    assert "BANK_ACCOUNT" in linked_types

    # FR-8.1..8.6: Analysis & Indicators
    prof = c.get(f"/api/cases/{case1_id}/analysis/profile?number=9876543210", headers=hdr).json()
    assert prof["found"] is True
    assert prof["cdr_summary"]["total_calls"] >= 10
    assert prof["caf_details"][0]["subscriber_name"] == "Suresh Kumar"

    freq = c.get(f"/api/cases/{case1_id}/analysis/frequency?start_hour=2&end_hour=4", headers=hdr).json()
    assert freq["window_call_count"] >= 3

    corr = c.get(f"/api/cases/{case1_id}/analysis/correlation?window_minutes=60", headers=hdr).json()
    assert len(corr["call_bank_matches"]) >= 1
    assert len(corr["ipdr_cross_case_ip_matches"]) >= 1

    pats = c.get(f"/api/cases/{case1_id}/analysis/patterns", headers=hdr).json()
    assert len(pats["call_forwarding"]) >= 1
    assert pats["night_time_activity"]["total_night_calls"] >= 3
    assert len(pats["activity_spikes"]) >= 1
    assert len(pats["rapid_credit_then_debit"]) >= 1
    assert len(pats["round_amount_transfers"]) >= 1
    assert "NOT conclusions of guilt" in pats["disclaimer"]

    # FR-9.1..9.3: Next steps & case summary
    steps = c.get(f"/api/cases/{case1_id}/analysis/next-steps", headers=hdr).json()["steps"]
    assert len(steps) >= 2
    assert all(s["citations"] for s in steps)

    # FR-10.1 & FR-10.2: Legal gate enforced by backend
    from backend.ai_engine import run_chat_turn
    db = SessionLocal()
    c1_obj = db.query(Case).filter(Case.id == case1_id).first()
    io_obj = db.query(User).filter(User.username == "io_officer").first()
    non_legal = run_chat_turn(db, c1_obj, io_obj, "What next?", use_llm=False)
    assert non_legal["message"]["is_legal_advisory"] is False
    legal_req = run_chat_turn(db, c1_obj, io_obj, "What BNS and IT Act legal sections apply?", use_llm=False)
    assert legal_req["message"]["is_legal_advisory"] is True
    assert "Legal Cell" in legal_req["message"]["content"]
    # Absent data refusal (FR-7.4)
    absent = run_chat_turn(db, c1_obj, io_obj, "Profile of 9999999999", use_llm=False)
    assert "do not contain" in absent["message"]["content"].lower()
    db.close()

    # FR-11.3: Case 2 chat memory is strictly empty (zero bleed from Case 1!)
    h2 = c.get(f"/api/cases/{case2_id}/chat/history", headers=hdr).json()["messages"]
    assert len(h2) == 0

    # FR-4.3, FR-4.4, FR-12.2..12.6: Document generation rules
    # 1. REPORT template (must include hashes + exact disclaimer)
    tpl_rep = c.post("/api/templates", json={
        "name": f"Test Report {ts_tag}",
        "doc_type": "REPORT",
        "language": "en",
        "body_text": "Case: {{crime_number}}\nStation: {{station}}\nOfficer: {{officer_name}}\nCustom: {{custom_note}}",
    }, headers=hdr).json()["template"]

    # Missing mandatory field MUST block generation (FR-12.3)!
    miss = c.post(f"/api/cases/{case1_id}/documents/generate", json={
        "template_id": tpl_rep["id"],
        "title": "Investigation Report",
        "fields": {},
    }, headers=hdr).json()
    assert miss["status"] == "missing_fields"
    assert "custom_note" in miss["missing_fields"]

    # Supply missing field -> generates v1 PDF + DOCX with hashes + disclaimer
    g1 = c.post(f"/api/cases/{case1_id}/documents/generate", json={
        "template_id": tpl_rep["id"],
        "title": "Investigation Report",
        "fields": {"custom_note": "Verified summary."},
    }, headers=hdr).json()
    assert g1["status"] == "generated"
    assert g1["document"]["version"] == 1
    assert g1["document"]["has_pdf"] and g1["document"]["has_docx"]
    assert g1["document"]["source_files_included"] is True
    assert g1["document"]["disclaimer_included"] is True

    # Regenerate -> v2 without overwriting v1 (FR-4.4)
    g2 = c.post(f"/api/cases/{case1_id}/documents/generate", json={
        "template_id": tpl_rep["id"],
        "title": "Investigation Report",
        "fields": {"custom_note": "Updated note."},
        "doc_group_key": g1["document"]["doc_group_key"],
    }, headers=hdr).json()
    assert g2["document"]["version"] == 2

    # 2. EMAIL_DRAFT template (plain text only, NO hashes, NO disclaimer!)
    tpl_em = c.post("/api/templates", json={
        "name": f"Test Email {ts_tag}",
        "doc_type": "EMAIL_DRAFT",
        "language": "en",
        "body_text": "Subject: Notice {{crime_number}}\nPlease provide records for {{numbers}}.",
    }, headers=hdr).json()["template"]
    ge = c.post(f"/api/cases/{case1_id}/documents/generate", json={
        "template_id": tpl_em["id"],
        "title": "Airtel Email Draft",
        "fields": {},
    }, headers=hdr).json()
    assert ge["status"] == "generated"
    assert ge["document"]["has_txt"] is True and ge["document"]["has_pdf"] is False
    assert ge["document"]["source_files_included"] is False
    assert ge["document"]["disclaimer_included"] is False
    txt_bytes = c.get(f"/api/cases/{case1_id}/documents/{ge['document']['id']}/download/txt", headers=hdr).content.decode("utf-8")
    assert REPORT_DISCLAIMER not in txt_bytes
    assert sha_before not in txt_bytes

    # FR-12.6: System output folder excluded from scans
    assert is_excluded_path(OUTPUT_DOCS_DIR / f"case_{case1_id}") is True

    # FR-15.6: Admin anonymisation redacts all PII
    admin_tok = _login(c, "admin", "Admin@123")
    anon_r = c.post(f"/api/admin/anonymise/{case1_id}/export", headers=_auth(admin_tok))
    assert anon_r.status_code == 200
    exp_id = anon_r.json()["export_id"]
    anon_text = c.get(f"/api/admin/anonymise/exports/{exp_id}/download", headers=_auth(admin_tok)).content.decode("utf-8")
    assert "Suresh Kumar" not in anon_text
    assert "9876543210" not in anon_text
    assert "356938035643809" not in anon_text
    assert "3098765432101" not in anon_text
    assert "[PHONE_" in anon_text
    assert "[NAME_" in anon_text

    # FR-13.2: Append-only audit log enforced by PostgreSQL trigger!
    with pytest.raises(Exception):
        with engine.begin() as conn:
            conn.execute(text("UPDATE audit_log SET action = 'TAMPERED' WHERE id = (SELECT min(id) FROM audit_log)"))
    with pytest.raises(Exception):
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM audit_log WHERE id = (SELECT min(id) FROM audit_log)"))

    # FR-13.3: Admin audit export works
    csv_exp = c.get("/api/admin/audit-log/export?fmt=csv", headers=_auth(admin_tok))
    assert csv_exp.status_code == 200 and "LOGIN" in csv_exp.text

    # FR-14.2 / FR-15.1: Cloud model explicitly rejected
    with pytest.raises(ValueError):
        validate_local_model_name("glm-5.3-flash:cloud")

    # Cleanup temp folder
    shutil.rmtree(tmp_root, ignore_errors=True)


def test_section16_100k_cdr_performance(ctx):
    """Section 16 Performance: Parse a 100,000-row CDR CSV well within minutes."""
    from backend.models import EvidenceFile
    from backend.parsers import parse_single_evidence_file
    from backend.scanner import compute_file_sha256

    perf_csv = Path(ctx["samples"]["perf_100k_cdr"])
    assert perf_csv.exists()

    db = SessionLocal()
    try:
        user = db.query(User).filter(User.username == "io_officer").first()
        case = Case(
            owner_user_id=user.id,
            crime_number=f"TN-PERF-{int(time.time())}",
            station="Cyber Crime Wing",
            district="Chennai",
            description="100k-row CDR benchmark test case.",
        )
        db.add(case)
        db.commit()
        db.refresh(case)

        ev = EvidenceFile(
            case_id=case.id,
            file_name=perf_csv.name,
            relative_path=perf_csv.name,
            full_path=str(perf_csv),
            file_size=perf_csv.stat().st_size,
            sha256_hash=compute_file_sha256(perf_csv),
            file_type="csv",
            detected_record_type="CDR",
            status="ready",
        )
        db.add(ev)
        db.commit()
        db.refresh(ev)

        t0 = time.time()
        summ = parse_single_evidence_file(db, case, ev)
        elapsed = time.time() - t0
        assert summ["rows_imported"] == 100_000, f"Expected 100k, got {summ}"
        assert elapsed < 120.0, f"100k CDR took too long: {elapsed:.1f}s"
        print(f"\n[PERF] Parsed 100,000 CDR rows into PostgreSQL in {elapsed:.2f}s")

        # Cleanup benchmark case so UI stays clean
        db.delete(case)
        db.commit()
    finally:
        db.close()
