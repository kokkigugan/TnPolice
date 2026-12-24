"""End-to-end acceptance tests for INVESTIGATE-AI v2 (Agentic + Security Pack).

Tests:
1. Case-team RBAC (`LEAD_IO`, `CO_IO`, `SUPERVISOR_READ_ONLY`, outsider 403).
2. Offline RFC 6238 TOTP 2FA (setup, enable, login 2FA_REQUIRED, valid code, disable).
3. Brute-force login lockout (5 failed attempts -> HTTP 429).
4. Tamper-evident hash-chained audit log verification (`valid == True`).
5. 5-Agent Investigation Coordinator run + trace + human verification/approval.
6. Multi-hop BFS Investigation Graph discovering cross-case paths & bridges.
7. Unified Investigation Timeline merging CDR, IPDR, Bank & CAF + burst detection.
8. Admin DB health, encrypted backup (.sql.enc) & restricted DB role setup.
"""
from __future__ import annotations

import shutil
import sys
import tempfile
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.db import SessionLocal, init_db  # noqa: E402
from backend.main import app  # noqa: E402
from backend.models import User  # noqa: E402
from backend.totp import totp_code_at  # noqa: E402
from scripts.db_maintenance import create_restricted_role  # noqa: E402
from scripts.setup_postgres import ensure_postgres_running  # noqa: E402


@pytest.fixture(scope="module")
def v2ctx():
    ensure_postgres_running()
    init_db()
    client = TestClient(app)
    return {"client": client}


def _login(c: TestClient, u: str, p: str, code: str | None = None) -> tuple[int, dict]:
    body = {"username": u, "password": p}
    if code:
        body["totp_code"] = code
    r = c.post("/api/auth/login", json=body)
    return r.status_code, r.json()


def _hdr(tok: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {tok}"}


def test_security_pack_team_rbac_totp_lockout_and_hash_chain(v2ctx):
    c = v2ctx["client"]
    st, adm = _login(c, "admin", "Admin@123")
    assert st == 200
    adm_hdr = _hdr(adm["token"])

    tag = str(int(time.time()))[-5:]
    sup_user = f"sup_{tag}"
    out_user = f"out_{tag}"
    co_user = f"co_{tag}"

    # Create 3 distinct officers
    for uname, full in ((sup_user, "DSP Supervisor"), (out_user, "Outsider IO"), (co_user, "Co-IO Analyst")):
        r = c.post("/api/admin/users", json={
            "username": uname, "full_name": full, "badge_number": f"TN-{uname}", "role": "IO", "password": "SafePassword@1"
        }, headers=adm_hdr)
        assert r.status_code == 200, r.text

    # Login Lead IO
    st, lead = _login(c, "io_officer", "Officer@123")
    assert st == 200
    lead_hdr = _hdr(lead["token"])

    # Create isolated case
    rc = c.post("/api/cases", json={
        "crime_number": f"INV-SEC-{tag}",
        "incident_date": "2026-03-10",
        "station": "Cyber Cell",
        "district": "Chennai",
        "description": "Team RBAC & security verification case.",
    }, headers=lead_hdr)
    assert rc.status_code == 200
    cid = rc.json()["case"]["id"]

    # Add Supervisor (read-only) & Co-IO (read+write)
    assert c.post(f"/api/cases/{cid}/team", json={"username": sup_user, "team_role": "SUPERVISOR_READ_ONLY"}, headers=lead_hdr).status_code == 200
    assert c.post(f"/api/cases/{cid}/team", json={"username": co_user, "team_role": "CO_IO"}, headers=lead_hdr).status_code == 200

    # Admin CANNOT be added to case team (FR-1.3)
    assert c.post(f"/api/cases/{cid}/team", json={"username": "admin", "team_role": "CO_IO"}, headers=lead_hdr).status_code == 400

    # Outsider IO gets 403
    _, out_l = _login(c, out_user, "SafePassword@1")
    assert c.get(f"/api/cases/{cid}", headers=_hdr(out_l["token"])).status_code == 403

    # Supervisor can READ timeline/graph, CANNOT run write actions (parse / chat / agentic run)
    _, sup_l = _login(c, sup_user, "SafePassword@1")
    sup_hdr = _hdr(sup_l["token"])
    assert c.get(f"/api/cases/{cid}", headers=sup_hdr).status_code == 200
    assert c.get(f"/api/cases/{cid}/investigate/timeline", headers=sup_hdr).status_code == 200
    assert c.post(f"/api/cases/{cid}/investigate/run", json={"objective": "Attempt write"}, headers=sup_hdr).status_code == 403
    assert c.post(f"/api/cases/{cid}/chat", json={"message": "hello"}, headers=sup_hdr).status_code == 403

    # Co-IO CAN read AND write
    _, co_l = _login(c, co_user, "SafePassword@1")
    assert c.get(f"/api/cases/{cid}", headers=_hdr(co_l["token"])).status_code == 200
    assert c.post(f"/api/cases/{cid}/investigate/run", json={"objective": "Check evidence gaps"}, headers=_hdr(co_l["token"])).status_code == 200

    # Offline TOTP 2FA lifecycle on Co-IO
    co_hdr = _hdr(co_l["token"])
    setup = c.post("/api/auth/2fa/setup", headers=co_hdr).json()
    secret = setup["secret"]
    assert setup["otpauth_uri"].startswith("otpauth://totp/")
    live_code = totp_code_at(secret)
    assert c.post("/api/auth/2fa/enable", json={"code": live_code}, headers=co_hdr).status_code == 200

    # Login without code -> 401 2FA_REQUIRED; with code -> 200
    st_no, b_no = _login(c, co_user, "SafePassword@1")
    assert st_no == 401 and b_no["detail"] == "2FA_REQUIRED"
    st_ok, b_ok = _login(c, co_user, "SafePassword@1", code=totp_code_at(secret))
    assert st_ok == 200
    assert c.post("/api/auth/2fa/disable", json={"code": totp_code_at(secret)}, headers=_hdr(b_ok["token"])).status_code == 200

    # Brute-force lockout on outsider account (5 failed logins -> HTTP 429)
    for _ in range(5):
        s_f, _ = _login(c, out_user, "WrongPass!!")
        assert s_f == 401
    s_lock, b_lock = _login(c, out_user, "SafePassword@1")
    assert s_lock == 429, f"Expected 429 lockout, got {s_lock}: {b_lock}"

    # Verify hash-chained audit trail integrity
    ver = c.get("/api/admin/audit-log/verify-chain", headers=adm_hdr).json()
    assert ver["valid"] is True and ver["chained_rows_verified"] >= 10

    # Admin DB health + Encrypted Backup + Least-Privilege Role
    hlth = c.get("/api/admin/db-health", headers=adm_hdr).json()
    assert hlth["audit_triggers_active"] >= 2
    bkp = c.post("/api/admin/db-backup", headers=adm_hdr).json()
    assert bkp["ok"] is True and bkp["file_name"].endswith(".sql.enc") and len(bkp["sha256"]) == 64

    role_info = create_restricted_role()
    assert role_info["role"] == "tn_app_user"


def test_agentic_coordinator_graph_timeline_and_verification(v2ctx):
    c = v2ctx["client"]
    _, lead = _login(c, "io_officer", "Officer@123")
    hdr = _hdr(lead["token"])

    # Use our existing parsed linked Case 1 from acceptance tests
    cases = c.get("/api/cases", headers=hdr).json()["cases"]
    linked = next((x for x in cases if x["counts"]["cdr"] > 0 and x["counts"]["bank"] > 0), None)
    assert linked is not None, "Expected at least one parsed linked case with CDR + bank records"
    cid = linked["id"]

    # 1. Launch 5-Agent Investigation Run
    rr = c.post(f"/api/cases/{cid}/investigate/run", json={
        "objective": "Investigate suspected UPI fraud for 9876543210, detect anomalies, verify gaps & cross-case links."
    }, headers=hdr)
    assert rr.status_code == 200, rr.text
    data = rr.json()
    run = data["run"]
    findings = data["findings"]
    assert run["status"] == "COMPLETED"
    assert len(run["trace"]) == 5
    agent_names = [t["agent"] for t in run["trace"]]
    assert agent_names == ["TelecomAgent", "FinancialAgent", "EvidenceVerificationAgent", "CrossCaseLinkAgent", "PlannerAgent"]
    assert len(findings) >= 5

    # Human-in-the-loop verification & approval
    f_find = next(f for f in findings if f["category"] == "FINDING")
    vr = c.patch(f"/api/cases/{cid}/investigate/findings/{f_find['id']}/verify", json={
        "status": "VERIFIED", "reviewer_note": "Confirmed against raw CDR row."
    }, headers=hdr)
    assert vr.status_code == 200 and vr.json()["finding"]["verification_status"] == "VERIFIED"

    f_step = next(f for f in findings if f["category"] == "NEXT_STEP")
    ar = c.patch(f"/api/cases/{cid}/investigate/findings/{f_step['id']}/verify", json={
        "status": "APPROVED", "reviewer_note": "Proceed with Airtel notice."
    }, headers=hdr)
    assert ar.status_code == 200 and ar.json()["finding"]["verification_status"] == "APPROVED"

    # 2. Multi-Hop Investigation Graph
    g = c.get(f"/api/cases/{cid}/investigate/graph", headers=hdr).json()
    assert g["stats"]["node_count"] >= 5
    assert g["stats"]["edge_count"] >= 5
    assert g["stats"]["cross_case_bridges"] >= 1
    assert len(g["indirect_paths"]) >= 1

    # 3. Unified Timeline
    tl = c.get(f"/api/cases/{cid}/investigate/timeline", headers=hdr).json()
    assert tl["total_events"] >= 15
    domains = {e["domain"] for e in tl["events"]}
    assert "TELECOM_CDR" in domains and "FINANCIAL_BANK" in domains
    assert len(tl["cross_domain_bursts"]) >= 1
