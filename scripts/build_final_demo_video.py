"""Record Final v2 HD Workflow Demo Video for INVESTIGATE-AI.

Showcases all NEW v2 capabilities live from the running app:
  1. Login (with Offline 2FA support notice)
  2. 5-Agent Investigation Coordinator + Execution Trace + Human Verification
  3. Interactive Multi-Hop Intel Graph + BFS Cross-Case Paths
  4. Unified Investigation Timeline + Cross-Domain Bursts
  5. Case-Team RBAC & Offline TOTP 2FA Setup
  6. Admin Console: Audit Log Hash-Chain Verification + DB Security & Encrypted Backups
Output: docs/INVESTIGATE_AI_Final_Demo.mp4 (1280x720 H.264 MP4)
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import requests  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402
from scripts.setup_postgres import ensure_postgres_running  # noqa: E402

DOCS_DIR = BASE_DIR / "docs"
OUT_MP4 = DOCS_DIR / "INVESTIGATE_AI_Final_Demo.mp4"
PORT = 8765
URL = f"http://127.0.0.1:{PORT}"


def _start_server():
    import uvicorn
    from backend.main import app
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="error", access_log=False)


def _banner(page, step: str, title: str, sub: str) -> None:
    page.evaluate(
        """([step, title, sub]) => {
            let el = document.getElementById('demo-step-banner');
            if (!el) {
                el = document.createElement('div');
                el.id = 'demo-step-banner';
                el.style.cssText = 'position:fixed;bottom:14px;left:50%;transform:translateX(-50%);z-index:99999;background:rgba(11,25,47,0.95);border:1.5px solid #38bdf8;color:#f8fafc;padding:9px 22px;border-radius:11px;box-shadow:0 12px 32px rgba(0,0,0,0.55);font-family:Segoe UI,Nirmala UI,sans-serif;text-align:center;min-width:480px;max-width:86vw;pointer-events:none;';
                document.body.appendChild(el);
            }
            el.innerHTML = `<div style="font-size:10.5px;font-weight:700;color:#38bdf8;letter-spacing:0.08em;text-transform:uppercase;">${step}</div><div style="font-size:14.5px;font-weight:700;margin-top:2px;">${title}</div><div style="font-size:11.5px;color:#cbd5e1;">${sub}</div>`;
        }""",
        [step, title, sub],
    )


def main() -> None:
    ensure_postgres_running()
    srv = threading.Thread(target=_start_server, daemon=True)
    srv.start()
    for _ in range(40):
        try:
            if requests.get(f"{URL}/api/health", timeout=0.6).status_code == 200:
                break
        except Exception:
            time.sleep(0.25)

    tmp = Path(tempfile.mkdtemp(prefix="tnp_final_vid_"))
    frames: list[tuple[Path, float]] = []
    idx = 0

    def snap(page, dur: float = 3.6):
        nonlocal idx
        idx += 1
        fp = tmp / f"f_{idx:03d}.png"
        page.screenshot(path=str(fp), full_page=False)
        frames.append((fp, dur))

    try:
        with sync_playwright() as p:
            b = p.chromium.launch(channel="msedge", headless=True)
            ctx = b.new_context(viewport={"width": 1280, "height": 720})
            page = ctx.new_page()

            # 1. Login
            page.goto(URL, wait_until="networkidle")
            _banner(page, "INVESTIGATE-AI v2.0 • Step 1 of 7", "100% Offline Login (bcrypt + Brute-Force Lockout + Offline TOTP 2FA)", "Zero cloud APIs • Local PostgreSQL 16.11 + Local Ollama (qwen3:4b)")
            time.sleep(0.4)
            snap(page, 3.2)

            page.locator("input").nth(0).fill("io_officer")
            page.locator("input[type='password']").fill("Officer@123")
            page.locator("button[type='submit']").click()
            page.wait_for_selector("text=Agentic Plan", timeout=10000)
            time.sleep(0.7)

            # Pick first linked parsed case with CDR records
            case_items = page.locator(".case-item")
            for i in range(case_items.count()):
                txt = case_items.nth(i).inner_text()
                if "TN-T1-" in txt:
                    case_items.nth(i).click()
                    break
            time.sleep(0.7)

            # 2. Agentic Coordinator Tab
            page.locator(".tab-btn:has-text('Agentic Plan')").click()
            page.wait_for_selector("text=INVESTIGATE-AI Agentic Coordinator", timeout=10000)
            page.locator("button:has-text('Launch 5-Agent Run')").click()
            page.wait_for_selector("text=Execution Trace", timeout=15000)
            time.sleep(0.6)
            _banner(page, "Step 2 of 7 • Multi-Agent Coordinator", "5 Specialized Agents Coordinated from One Objective", "Telecom • Financial • Evidence Verification • Cross-Case Link • Planner")
            snap(page, 4.4)

            page.locator(".content-scroll").evaluate("el => el.scrollTo({top: 540, behavior: 'instant'})")
            time.sleep(0.4)
            _banner(page, "Step 3 of 7 • Evidence-First Verification", "Source Citations, Contradictions & Human Approval Queue", "Every finding & next step awaits explicit IO Verify / Approve decision")
            snap(page, 4.2)

            # 3. Multi-Hop Intel Graph
            page.locator(".tab-btn:has-text('Intel Graph')").click()
            page.wait_for_selector("text=Interactive Investigation Graph", timeout=10000)
            time.sleep(0.9)
            _banner(page, "Step 4 of 7 • Intelligent Investigation Graph", "Multi-Hop Cross-Case Relationships & BFS Bridge Discovery", "Connects CASE, SUBSCRIBER, PHONE, IMEI, IP & BANK_ACCOUNT across cases")
            snap(page, 4.6)

            # 4. Unified Timeline
            page.locator(".tab-btn:has-text('Timeline')").click()
            page.wait_for_selector("text=Unified Chronological Timeline", timeout=10000)
            time.sleep(0.8)
            _banner(page, "Step 5 of 7 • Automated Investigation Timeline", "Merged CDR, IPDR, Bank & CAF Events + Gap/Burst Alerts", "Flags >24h unexplained gaps, tower jumps & ≤60m cross-domain bursts")
            snap(page, 4.4)

            # 5. Team RBAC & Offline TOTP 2FA
            page.locator(".tab-btn:has-text('Team & 2FA')").click()
            page.wait_for_selector("text=Case-Team Access Control", timeout=10000)
            time.sleep(0.7)
            _banner(page, "Step 6 of 7 • Team RBAC & Offline 2FA", "Strict Case-Team Confidentiality + RFC 6238 TOTP (No SMS/Internet)", "LEAD_IO, CO_IO & SUPERVISOR_READ_ONLY • Secrets DPAPI/Fernet encrypted")
            snap(page, 4.2)

            # 6. Admin Console -> Hash-Chain Audit & DB Security
            page.locator("button:has-text('Logout')").click()
            page.wait_for_selector("input[type='password']", timeout=10000)
            page.locator("input").nth(0).fill("admin")
            page.locator("input[type='password']").fill("Admin@123")
            page.locator("button[type='submit']").click()
            page.wait_for_selector("text=Administrator Console", timeout=10000)
            time.sleep(0.5)

            page.locator(".tab-btn:has-text('Audit Log')").click()
            time.sleep(0.7)
            page.locator("button:has-text('Verify Hash Chain')").click()
            page.wait_for_selector("text=Chain Integrity", timeout=10000)
            time.sleep(0.5)
            _banner(page, "Step 7a of 7 • Tamper-Evident Audit Log", "SHA-256 Hash Chain + PostgreSQL Append-Only Triggers", "Detects even offline database tampering mathematically")
            snap(page, 4.4)

            page.locator(".tab-btn:has-text('DB Security')").click()
            page.wait_for_selector("text=PostgreSQL Security & Health", timeout=10000)
            time.sleep(0.7)
            _banner(page, "Step 7b of 7 • DB Security & Final Product Ready", "Encrypted Local Backups (.sql.enc) & Least-Privilege DB Role", "INVESTIGATE-AI v2.0 • Verified for TN Police Hackathon 2026")
            snap(page, 4.4)

            ctx.close()
            b.close()

        DOCS_DIR.mkdir(parents=True, exist_ok=True)
        concat = tmp / "frames.txt"
        lines = []
        for fp, dur in frames:
            lines.append(f"file '{fp.as_posix()}'")
            lines.append(f"duration {dur}")
        lines.append(f"file '{frames[-1][0].as_posix()}'")
        concat.write_text("\n".join(lines), encoding="utf-8")

        ffmpeg = shutil.which("ffmpeg")
        subprocess.run(
            [
                ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat),
                "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "medium", "-crf", "22",
                "-movflags", "+faststart", str(OUT_MP4),
            ],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        print(f"VIDEO_CREATED: {OUT_MP4} ({OUT_MP4.stat().st_size} bytes, {len(frames)} scenes, ~{sum(d for _, d in frames):.0f}s)")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
