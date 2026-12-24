"""Generate Final v2 Documentation PDF + TN Police Hackathon 2026 Abstract PDF.

Outputs:
  1. docs/TN_Police_Hackathon_2026_Abstract.pdf  (2-page submission-ready abstract)
  2. docs/INVESTIGATE_AI_Final_Documentation.pdf (complete v2 final product manual)
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE_DIR = Path(__file__).resolve().parent.parent
DOCS_DIR = BASE_DIR / "docs"


def _render(html_str: str, out_pdf: Path, header: str) -> None:
    tmp = DOCS_DIR / f"_tmp_{out_pdf.stem}.html"
    tmp.write_text(html_str, encoding="utf-8")
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", headless=True)
            page = b.new_page()
            page.goto(tmp.as_uri(), wait_until="load")
            page.pdf(
                path=str(out_pdf),
                format="A4",
                print_background=True,
                display_header_footer=True,
                header_template=f"<div style='font-size:7px;color:#64748b;width:100%;text-align:right;padding-right:13mm;'>{header}</div>",
                footer_template="<div style='font-size:7px;color:#64748b;width:100%;display:flex;justify-content:space-between;padding:0 13mm;'><span>INVESTIGATE-AI • 100% Offline Local System</span><span>Page <span class='pageNumber'></span> of <span class='totalPages'></span></span></div>",
                margin={"top": "15mm", "bottom": "15mm", "left": "13mm", "right": "13mm"},
            )
            b.close()
    finally:
        tmp.unlink(missing_ok=True)
    print(f"CREATED: {out_pdf} ({out_pdf.stat().st_size} bytes)")


def build_hackathon_abstract() -> str:
    today = datetime.now().strftime("%d %B %Y")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/>
<style>
  @page {{ size: A4; margin: 14mm 13mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: 'Segoe UI', 'Nirmala UI', Arial, sans-serif; color: #0f172a; font-size: 9.4pt; line-height: 1.46; margin: 0; }}
  .hero {{ background: linear-gradient(135deg, #0b192f, #10325d); color: #fff; padding: 22px 24px; border-radius: 9px; margin-bottom: 14px; }}
  .tag {{ display: inline-block; background: rgba(56,189,248,0.22); border: 1px solid #38bdf8; color: #bae6fd; border-radius: 999px; font-size: 7.8pt; font-weight: 700; padding: 2.5px 10px; text-transform: uppercase; letter-spacing: 0.04em; }}
  h1 {{ margin: 8px 0 3px; font-size: 20pt; color: #fff; }}
  .sub {{ color: #fde68a; font-size: 10.5pt; margin: 0 0 8px; }}
  .meta {{ font-size: 8.2pt; color: #cbd5e1; }}
  h2 {{ font-size: 11.5pt; color: #0f294a; border-bottom: 1.8px solid #0284c7; padding-bottom: 3px; margin: 13px 0 6px; }}
  .grid-2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }}
  .grid-4 {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin: 8px 0; }}
  .kpi {{ background: #f0f9ff; border: 1px solid #bae6fd; border-radius: 7px; padding: 8px 10px; text-align: center; }}
  .kpi .v {{ font-size: 14pt; font-weight: 700; color: #0369a1; }}
  .kpi .l {{ font-size: 7.5pt; color: #334155; }}
  .box {{ background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 7px; padding: 9px 11px; margin: 6px 0; page-break-inside: avoid; }}
  ul {{ margin: 3px 0; padding-left: 16px; }}
  li {{ margin-bottom: 3px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 8.3pt; margin: 6px 0; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 4.5px 6px; text-align: left; vertical-align: top; }}
  th {{ background: #0f294a; color: #fff; font-size: 7.8pt; }}
  .note {{ background: #fffbeb; border-left: 3.5px solid #d97706; padding: 7px 10px; font-size: 8.4pt; margin-top: 8px; }}
  .pb {{ page-break-before: always; }}
</style></head><body>

<div class="hero">
  <span class="tag">TN Police Hackathon 2026 • Problem Statement 1: Agentic AI for Cybercrime Investigation</span>
  <h1>INVESTIGATE-AI</h1>
  <div class="sub">An Offline, Human-Supervised Agentic AI Platform for Cybercrime Investigation &amp; Digital Intelligence</div>
  <div class="meta">Tamil &amp; English • Zero Cloud / 100% Local • PostgreSQL 16 + Local Ollama (qwen3:4b) • Submission Date: {today}</div>
</div>

<div class="grid-4">
  <div class="kpi"><div class="v">5 Agents</div><div class="l">Coordinated Task Execution<br/>&amp; Full Trace</div></div>
  <div class="kpi"><div class="v">46.46s</div><div class="l">100,000-Row CDR<br/>PostgreSQL Import</div></div>
  <div class="kpi"><div class="v">5 / 5</div><div class="l">Acceptance Suites Passed<br/>(v1 + v2 Verified)</div></div>
  <div class="kpi"><div class="v">0.0%</div><div class="l">Fabricated Numbers<br/>in Live AI Evaluation</div></div>
</div>

<h2>1. Problem Addressed</h2>
<p>
  Cybercrime investigations require officers to manually correlate massive, heterogeneous digital records — CDRs (often containing telecom metadata headers), IPDRs, CAFs, multi-bank statements, and scanned documents — across multiple cases. Doing this manually in spreadsheets is slow, misses multi-hop indirect connections (e.g., <em>Case A → Phone → IMEI → Bank Account → Case B</em>), and cannot rely on cloud AI services due to strict confidentiality and legal chain-of-custody obligations.
</p>

<h2>2. Proposed Solution: INVESTIGATE-AI</h2>
<p>
  <strong>INVESTIGATE-AI</strong> is a working, 100% offline Windows desktop platform that runs entirely on the investigator’s own computer (loopback-only <code>127.0.0.1</code>). Moving beyond ordinary Q&amp;A chatbots, it introduces a <strong>human-supervised Agentic AI Coordinator</strong>: the Investigating Officer states an investigation objective, and the platform plans and executes five specialized local agents over deterministic PostgreSQL analysis tools, builds a multi-hop intelligence graph and unified chronological timeline, verifies source evidence and gaps, and proposes next investigative steps for explicit officer approval.
</p>

<h2>3. Core Innovations (Implemented &amp; Verified in Working Prototype)</h2>
<table>
  <thead><tr><th style="width:24%;">Capability</th><th>How It Works &amp; Why It Is Novel for Policing</th></tr></thead>
  <tbody>
    <tr><td><strong>5-Agent Investigation Coordinator</strong></td><td>Officer supplies an objective → Coordinator executes <code>TelecomAgent</code>, <code>FinancialAgent</code>, <code>EvidenceVerificationAgent</code>, <code>CrossCaseLinkAgent</code>, and <code>PlannerAgent</code> in sequence with persisted timing/tool trace and consolidated brief.</td></tr>
    <tr><td><strong>Multi-Hop Investigation Graph</strong></td><td>Connects <code>CASE</code>, <code>SUBSCRIBER</code>, <code>PHONE</code>, <code>IMEI</code>, <code>IP</code>, and <code>BANK_ACCOUNT</code> nodes across authorized cases and runs BFS shortest-path discovery to expose <strong>indirect cross-case bridges</strong>.</td></tr>
    <tr><td><strong>Automated Unified Timeline</strong></td><td>Merges CDR calls, IPDR sessions, Bank transactions, and CAF activations chronologically while flagging unexplained &gt;24h gaps, rapid tower-change conflicts, and ≤60 min cross-domain bursts.</td></tr>
    <tr><td><strong>Evidence-First Verification</strong></td><td>Every finding displays original file/row provenance, confidence rating, and missing/contradictory checks — with officer <strong>Verify / Dispute / Approve / Reject</strong> decisions audited in PostgreSQL.</td></tr>
    <tr><td><strong>Tamper-Safe, Bilingual &amp; Offline</strong></td><td>Strict read-only evidence folder access with raw-byte SHA-256 hashing; Tamil/English/Tanglish interface; on-request-only legal suggestions stamped <em>Advisory — Legal Cell</em>; FR-4.3 report vs letter metadata separation; non-overwriting versioned PDF/DOCX/TXT outputs.</td></tr>
  </tbody>
</table>

<div class="pb"></div>

<h2>4. Security, Team Confidentiality &amp; Database Governance</h2>
<div class="grid-2">
  <div class="box">
    <strong>Application &amp; Team Security</strong>
    <ul>
      <li><strong>Case-Team RBAC:</strong> Strict <code>LEAD_IO</code>, <code>CO_IO</code>, and <code>SUPERVISOR_READ_ONLY</code> membership; unassigned officers receive HTTP <code>403</code>; Administrators cannot chat, parse files, or generate docs.</li>
      <li><strong>Offline 2FA (RFC 6238 TOTP):</strong> Works with zero internet or SMS; secrets stored Fernet+DPAPI encrypted.</li>
      <li><strong>Brute-Force &amp; Session Protection:</strong> <code>bcrypt</code> hashing, 5-attempt / 15-min lockout, and configurable 30-min app-only inactivity lock.</li>
      <li><strong>Loopback Only:</strong> FastAPI, PostgreSQL 16, and Ollama bind solely to <code>127.0.0.1</code>; cloud model names blocked in code.</li>
    </ul>
  </div>
  <div class="box">
    <strong>Database Integrity &amp; Maintenance</strong>
    <ul>
      <li><strong>Trigger-Protected Audit Log:</strong> PostgreSQL <code>BEFORE UPDATE/DELETE</code> triggers forbid mutating or deleting audit entries.</li>
      <li><strong>Tamper-Evident SHA-256 Hash Chain:</strong> Every audit row links to <code>prev_hash</code>; Admin <em>Verify Hash Chain</em> detects even offline tampering.</li>
      <li><strong>Least-Privilege DB Role &amp; Encryption:</strong> CLI creates restricted <code>tn_app_user</code> (<code>INSERT/SELECT</code> only on <code>audit_log</code>); encrypted local backups (<code>.sql.enc</code> + SHA-256) and <code>VACUUM ANALYZE</code> maintenance.</li>
      <li><strong>PII Anonymisation:</strong> Admin redacts names, phones, IMEIs, accounts, Aadhaar/PAN, and IPs before dev-team sharing.</li>
    </ul>
  </div>
</div>

<h2>5. Technical Feasibility, Scalability &amp; Honest Verification</h2>
<ul>
  <li><strong>Real Hardware Target:</strong> Verified on a standard 4-core laptop (Intel Core i5-1135G7, 15.7 GB RAM, CPU-only, Windows 11) using user-space portable <strong>PostgreSQL 16.11</strong> (zero admin rights or separate server required) and local <strong>Ollama (<code>qwen3:4b</code>, Apache-2.0)</strong>.</li>
  <li><strong>Verified Benchmarks (Synthetic Data):</strong>
    <ul>
      <li><strong>100,000-row CDR CSV import:</strong> <strong>46.46 seconds</strong> into PostgreSQL 16 with entity indexing.</li>
      <li><strong>Acceptance suites:</strong> <strong>3/3 v1 tests</strong> (66.31s total suite time) + <strong>2/2 v2 security &amp; agentic tests</strong> (14.54s) passed cleanly.</li>
      <li><strong>Live offline model evaluation (5 scenarios):</strong> 4/5 passed initially with <strong>0.0% fabricated phone numbers</strong> and <strong>0% unprompted legal leaks</strong>; absent-data refusal and on-request legal advisory fixes subsequently verified.</li>
    </ul>
  </li>
  <li><strong>Known Limitations (Transparent Disclosure):</strong>
    <ul>
      <li>Not a fully autonomous investigation system — all pattern findings are <em>indicators to verify</em>, and all next steps require explicit IO approval.</li>
      <li>Optional scanned-PDF/image OCR hooks and confidence flagging are implemented; live OCR execution requires installing local Tesseract (<code>eng+tam</code>) or <code>rapidocr-onnxruntime</code> on target stations.</li>
      <li>On CPU-only laptops, <code>qwen3:4b</code> emits internal reasoning text (~70–90s/chat query); deterministic coordinator/graph/timeline tools run in milliseconds, and Admin can activate non-thinking instruct models for faster chat.</li>
    </ul>
  </li>
</ul>

<h2>6. Expected Operational Impact &amp; Deployment Pathway</h2>
<p>
  <strong>INVESTIGATE-AI</strong> reduces manual spreadsheet cross-checking from hours to seconds while preserving legal chain-of-custody, station-level data sovereignty, and bilingual Tamil/English usability. For field deployment across cybercrime units, the roadmap adds Windows BitLocker enforcement, CERT-In VAPT audit, executable code signing, and station-approved offline Tesseract <code>eng+tam</code> packaging.
</p>

<div class="note">
  <strong>Data Ethics &amp; Compliance:</strong> All development, testing, screenshots, and demonstrations strictly use <strong>synthetic cybercrime datasets</strong> generated locally (<code>scripts/generate_sample_data.py</code>) — zero real police or personal citizen data is included.
</div>
</body></html>"""


def build_final_docs() -> str:
    today = datetime.now().strftime("%d %B %Y")
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"/>
<style>
  @page {{ size: A4; margin: 15mm 13mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: 'Segoe UI', 'Nirmala UI', Arial, sans-serif; color: #0f172a; font-size: 9.3pt; line-height: 1.46; margin: 0; }}
  .cover {{ background: linear-gradient(145deg, #0b192f, #13325b); color: #fff; padding: 44px 36px; border-radius: 10px; min-height: 256mm; display: flex; flex-direction: column; justify-content: space-between; page-break-after: always; }}
  .badge {{ display: inline-block; background: rgba(56,189,248,0.2); border: 1px solid #38bdf8; color: #bae6fd; padding: 4px 12px; border-radius: 999px; font-size: 8.5pt; font-weight: 700; text-transform: uppercase; }}
  .cover h1 {{ font-size: 29pt; margin: 16px 0 6px; }}
  .cover h2 {{ font-size: 13.5pt; color: #fde68a; border: none; margin: 0 0 14px; font-weight: 500; }}
  .kpis {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-top: 22px; }}
  .kpi {{ background: rgba(255,255,255,0.08); border: 1px solid rgba(255,255,255,0.16); border-radius: 8px; padding: 12px; }}
  .kpi .v {{ font-size: 16pt; font-weight: 700; color: #38bdf8; }}
  .kpi .l {{ font-size: 7.8pt; color: #cbd5e1; }}
  h2 {{ font-size: 13.5pt; color: #0f294a; border-bottom: 2px solid #0284c7; padding-bottom: 4px; margin: 18px 0 8px; page-break-after: avoid; }}
  table {{ width: 100%; border-collapse: collapse; margin: 7px 0 12px; font-size: 8.3pt; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 5px 6.5px; text-align: left; vertical-align: top; }}
  th {{ background: #0f294a; color: #fff; font-size: 7.8pt; }}
  tr:nth-child(even) td {{ background: #f8fafc; }}
  .box {{ background: #f8fafc; border: 1px solid #cbd5e1; border-radius: 7px; padding: 10px 12px; margin: 8px 0; page-break-inside: avoid; }}
  .grid-2 {{ display: grid; grid-template-columns: 1fr 1fr; gap: 10px; }}
  .mono {{ font-family: 'Cascadia Code', Consolas, monospace; font-size: 7.9pt; }}
  .ok {{ background: #dcfce7; color: #166534; padding: 1px 6px; border-radius: 999px; font-size: 7.4pt; font-weight: 700; }}
</style></head><body>

<div class="cover">
  <div>
    <span class="badge">Final Product Edition v2.0 • 100% Offline Local</span>
    <h1>INVESTIGATE-AI</h1>
    <h2>AI Investigation Chat &amp; CoWork Platform — Final Technical Documentation</h2>
    <p style="color:#cbd5e1;font-size:10.5pt;max-width:92%;">
      Complete reference covering all original functional requirements (FR-1 – FR-16), the 5-Agent Investigation Coordinator, Multi-Hop Intelligence Graph, Unified Investigation Timeline, Evidence-First Verification, Case-Team RBAC, Offline TOTP 2FA, Hash-Chained Audit Trail, and PostgreSQL Security/Maintenance.
    </p>
    <div class="kpis">
      <div class="kpi"><div class="v">5 Agents</div><div class="l">Orchestrated Workflow<br/>+ Human Approval</div></div>
      <div class="kpi"><div class="v">46.46s</div><div class="l">100,000-Row CDR<br/>PostgreSQL Import</div></div>
      <div class="kpi"><div class="v">5 / 5</div><div class="l">Automated Test Suites<br/>Passed (v1 + v2)</div></div>
      <div class="kpi"><div class="v">RFC 6238</div><div class="l">Offline TOTP 2FA<br/>Zero Internet/SMS</div></div>
    </div>
  </div>
  <div style="border-top:1px solid rgba(255,255,255,0.2);padding-top:14px;display:flex;justify-content:space-between;font-size:8.6pt;color:#94a3b8;">
    <div><strong>Database:</strong> Local PostgreSQL 16.11 (127.0.0.1:5432)<br/><strong>Local AI:</strong> Ollama qwen3:4b (Apache-2.0, 127.0.0.1:11434)</div>
    <div style="text-align:right;"><strong>Edition:</strong> v2.0 Final Product<br/><strong>Date:</strong> {today}</div>
  </div>
</div>

<h2>1. New in v2.0 — Agentic Capabilities (INVESTIGATE-AI)</h2>
<table>
  <thead><tr><th>Module</th><th>File</th><th>What It Delivers</th><th>Status</th></tr></thead>
  <tbody>
    <tr><td><strong>5-Agent Coordinator</strong></td><td class="mono">backend/agent_coordinator.py<br/>AgenticTab.tsx</td><td>Plans &amp; runs Telecom, Financial, Evidence Verification, Cross-Case Link, and Planner agents from one officer objective; saves full execution trace &amp; brief.</td><td><span class="ok">VERIFIED</span></td></tr>
    <tr><td><strong>Multi-Hop Intel Graph</strong></td><td class="mono">backend/graph_engine.py<br/>GraphTab.tsx</td><td>Interactive SVG graph across <code>CASE</code>, <code>SUBSCRIBER</code>, <code>PHONE</code>, <code>IMEI</code>, <code>IP</code>, <code>BANK_ACCOUNT</code> + BFS indirect cross-case path finder.</td><td><span class="ok">VERIFIED</span></td></tr>
    <tr><td><strong>Unified Timeline</strong></td><td class="mono">backend/timeline_engine.py<br/>TimelineTab.tsx</td><td>Chronologically merges CDR, IPDR, Bank &amp; CAF events; flags &gt;24h gaps, rapid tower conflicts, and ≤60 min cross-domain bursts.</td><td><span class="ok">VERIFIED</span></td></tr>
    <tr><td><strong>Evidence Verification</strong></td><td class="mono">InvestigationFinding<br/>routers/investigate.py</td><td>Source citations, confidence badge, missing/contradictory checks, and officer <strong>Verify / Dispute / Approve / Reject</strong> queue.</td><td><span class="ok">VERIFIED</span></td></tr>
  </tbody>
</table>

<h2>2. Security Hardening &amp; Database Maintenance Pack</h2>
<table>
  <thead><tr><th>Control</th><th>Implementation</th><th>Details</th></tr></thead>
  <tbody>
    <tr><td><strong>Case-Team RBAC</strong></td><td class="mono">CaseMember, check_case_access()</td><td>Strict <code>LEAD_IO</code>, <code>CO_IO</code>, <code>SUPERVISOR_READ_ONLY</code> per case. Outsiders get <code>403</code>; supervisors are read-only; Admin cannot join case teams.</td></tr>
    <tr><td><strong>Offline TOTP 2FA</strong></td><td class="mono">backend/totp.py, routers/auth.py</td><td>Zero-dependency RFC 6238 authenticator 2FA (no SMS/internet). Secrets stored Fernet+DPAPI encrypted. Login returns <code>2FA_REQUIRED</code> until valid 6-digit code supplied.</td></tr>
    <tr><td><strong>Brute-Force Lockout</strong></td><td class="mono">users.failed_login_attempts</td><td>5 failed attempts automatically lock the account for 15 minutes (HTTP <code>429</code>) and log to <code>audit_log</code>.</td></tr>
    <tr><td><strong>Hash-Chained Audit Log</strong></td><td class="mono">backend/audit.py + PG trigger</td><td>PostgreSQL trigger blocks <code>UPDATE/DELETE</code>; each row links SHA-256 <code>prev_hash → row_hash</code>. Admin <em>Verify Hash Chain</em> checks ledger integrity.</td></tr>
    <tr><td><strong>DB Backup &amp; Least Privilege</strong></td><td class="mono">scripts/db_maintenance.py</td><td>Encrypted local <code>pg_dump</code> backups (<code>.sql.enc</code> + <code>.sha256</code>), <code>VACUUM ANALYZE</code>, and restricted role <code>tn_app_user</code> (<code>INSERT/SELECT</code> only on <code>audit_log</code>).</td></tr>
  </tbody>
</table>

<h2>3. Original Core Requirements Summary (FR-1.1 – Section 16)</h2>
<div class="grid-2">
  <div class="box">
    <ul>
      <li><strong>Auth &amp; Lock:</strong> Login required, bcrypt (12 rounds), backend RBAC, 30-min app-only lock screen.</li>
      <li><strong>Evidence Integrity:</strong> Read-only access, raw-byte SHA-256 on first read, separate output folder excluded from scans.</li>
      <li><strong>Parsers:</strong> CDR (metadata header skipping, 100k rows in <strong>46.46s</strong>), IPDR, CAF (CSV/XLSX/PDF), multi-bank statements, rejected-row summary.</li>
      <li><strong>Optional OCR:</strong> Scanned PDFs/images flagged <code>needs_ocr</code>, confidence threshold &amp; chat notice hooks ready.</li>
    </ul>
  </div>
  <div class="box">
    <ul>
      <li><strong>Bilingual AI Chat:</strong> Tamil, English &amp; Tanglish; citations; strict refusal when data is absent; case-isolated rolling memory.</li>
      <li><strong>On-Demand Legal Gate:</strong> BNS/IPC, IT Act, PMLA, TRAI, BSA/BNSS returned only on explicit request, stamped <em>Advisory — Legal Cell</em>.</li>
      <li><strong>Documents (FR-4.3):</strong> Reports (PDF+DOCX, hashes + disclaimer); Letters (PDF+DOCX) &amp; Email Drafts (TXT, never sent) omit hashes/disclaimer; non-overwriting versions.</li>
      <li><strong>Admin Governance:</strong> Users, audit export (CSV/JSON), PII anonymiser, offline local model updates &amp; cloud-model blocker.</li>
    </ul>
  </div>
</div>

<h2>4. Launch, Maintenance CLI &amp; Default Accounts</h2>
<div class="box">
  <div class="mono">
    • Launch Desktop App:  start_app.bat  (or: python desktop/launch.py)<br/>
    • Encrypted DB Backup: python scripts/db_maintenance.py backup<br/>
    • DB Vacuum/Optimize:  python scripts/db_maintenance.py vacuum<br/>
    • Create Restricted DB Role: python scripts/db_maintenance.py create-restricted-role<br/>
    • Run All Tests:       pytest tests/test_acceptance.py tests/test_acceptance_v2.py -v
  </div>
  <p style="margin:8px 0 0;font-size:8.5pt;">
    <strong>Default Logins (change before deployment):</strong> IO: <code>io_officer</code> / <code>Officer@123</code> &nbsp;|&nbsp; Admin: <code>admin</code> / <code>Admin@123</code><br/>
    <strong>Companion Deliverables:</strong> <code>docs/TN_Police_Hackathon_2026_Abstract.pdf</code> &nbsp;|&nbsp; <code>docs/INVESTIGATE_AI_Final_Demo.mp4</code>
  </p>
</div>
</body></html>"""


if __name__ == "__main__":
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    _render(
        build_hackathon_abstract(),
        DOCS_DIR / "TN_Police_Hackathon_2026_Abstract.pdf",
        "TN Police Hackathon 2026 — Problem Statement 1 Abstract",
    )
    _render(
        build_final_docs(),
        DOCS_DIR / "INVESTIGATE_AI_Final_Documentation.pdf",
        "INVESTIGATE-AI v2.0 — Final Product Documentation",
    )
