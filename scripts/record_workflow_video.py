"""Record a live HD end-to-end workflow demo video of the real running app.

Uses Playwright (Microsoft Edge channel) to walk through every core IO & Admin
scenario with clear on-screen step captions, then converts to universal H.264 MP4
via ffmpeg at: docs/AI_Investigation_Workflow_Demo.mp4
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
OUT_MP4 = DOCS_DIR / "AI_Investigation_Workflow_Demo.mp4"
PORT = 8765
URL = f"http://127.0.0.1:{PORT}"


def _start_server():
    import uvicorn
    from backend.main import app
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="error", access_log=False)


def _show_banner(page, step: str, title: str, subtitle: str) -> None:
    page.evaluate(
        """([step, title, subtitle]) => {
            let el = document.getElementById('demo-step-banner');
            if (!el) {
                el = document.createElement('div');
                el.id = 'demo-step-banner';
                el.style.cssText = 'position:fixed;bottom:16px;left:50%;transform:translateX(-50%);z-index:99999;background:rgba(11,25,47,0.95);border:1.5px solid #38bdf8;color:#f8fafc;padding:10px 22px;border-radius:12px;box-shadow:0 12px 32px rgba(0,0,0,0.55);font-family:Segoe UI,Nirmala UI,sans-serif;text-align:center;min-width:460px;max-width:85vw;pointer-events:none;';
                document.body.appendChild(el);
            }
            el.innerHTML = `<div style="font-size:11px;font-weight:700;color:#38bdf8;letter-spacing:0.08em;text-transform:uppercase;">${step}</div><div style="font-size:15px;font-weight:700;margin-top:2px;">${title}</div><div style="font-size:12px;color:#cbd5e1;margin-top:1px;">${subtitle}</div>`;
        }""",
        [step, title, subtitle],
    )


def _prepare_demo_folder() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="tnp_demo_video_"))
    dst = tmp / "Crime_Demo_101"
    shutil.copytree(BASE_DIR / "data" / "sample_cases" / "Crime_101_2026", dst)
    return dst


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

    demo_folder = _prepare_demo_folder()
    crime_no = f"TN-DEMO-{int(time.time()) % 10000}"
    video_tmp = Path(tempfile.mkdtemp(prefix="tnp_vid_raw_"))
    raw_webm: Path | None = None

    try:
        frame_paths: list[tuple[Path, float]] = []
        frame_idx = 0

        def snap(page, duration_sec: float = 3.0) -> None:
            nonlocal frame_idx
            frame_idx += 1
            fp = video_tmp / f"frame_{frame_idx:03d}.png"
            page.screenshot(path=str(fp), full_page=False)
            frame_paths.append((fp, duration_sec))

        with sync_playwright() as p:
            browser = p.chromium.launch(channel="msedge", headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 720})
            page = context.new_page()

            # 1. Login screen + Tamil toggle
            page.goto(URL, wait_until="networkidle")
            _show_banner(page, "Step 1 of 9 • Authentication (FR-1.1 / Bilingual UI)", "Offline Login — English & Tamil", "Zero cloud APIs • Local PostgreSQL 16 + Local Ollama (qwen3:4b)")
            time.sleep(0.5)
            snap(page, 3.0)
            page.locator("button:has-text('தமிழ்')").first.click()
            time.sleep(0.3)
            _show_banner(page, "Step 1 of 9 • இருமொழி இடைமுகம் (Tamil / English)", "AI விசாரணை உதவியாளர் — ஆஃப்லைன் உள்நுழைவு", "அனைத்துத் தரவும் உள்ளூர் கணினியிலேயே பாதுகாப்பாக இருக்கும்")
            snap(page, 2.8)
            page.locator("button:has-text('EN')").first.click()
            time.sleep(0.3)

            # Login as Investigating Officer
            page.locator("input").nth(0).fill("io_officer")
            page.locator("input[type='password']").fill("Officer@123")
            page.locator("button[type='submit']").click()
            page.wait_for_selector("text=New Case", timeout=10000)
            time.sleep(0.5)

            # 2. Create Case (FR-2.1)
            page.locator("button:has-text('New Case')").click()
            time.sleep(0.4)
            modal = page.locator(".modal-card")
            modal.locator("input").nth(0).fill(crime_no)
            modal.locator("input[type='date']").fill("2026-03-10")
            modal.locator("input").nth(2).fill("T Nagar PS")
            modal.locator("input").nth(3).fill("Chennai")
            modal.locator("textarea").fill("Synthetic UPI fraud scam with suspicious telecom calls and rapid bank transfers.")
            _show_banner(page, "Step 2 of 9 • Case Management (FR-2.1 / FR-2.2)", f"Creating Case {crime_no}", "Each case links to exactly one manually chosen evidence folder")
            snap(page, 3.2)
            modal.locator("button[type='submit']").click()
            page.wait_for_selector(f"text={crime_no}", timeout=10000)
            time.sleep(0.6)

            # 3. Link Read-Only Folder & Scan (FR-3.1..3.5, FR-4.1..4.2)
            page.locator("input[placeholder*='Crime_101']").fill(str(demo_folder))
            page.locator("button:has-text('Link Folder')").click()
            time.sleep(0.8)
            page.locator("button:has-text('Scan Folder')").click()
            page.wait_for_selector("text=cdr_airtel_meta.csv", timeout=10000)
            time.sleep(0.5)
            _show_banner(page, "Step 3 of 9 • Read-Only Scan & SHA-256 (FR-3.1 / FR-4.1)", "Inventory Table — No Parsing Before Confirmation", "Raw-byte SHA-256 hashes captured • CDR/IPDR/CAF/Bank + OCR/Unsupported detected")
            snap(page, 4.2)

            # 4. Select & Parse Subset -> Import Summary (FR-3.3, FR-5.6)
            page.locator("button:has-text('Select All Ready')").click()
            time.sleep(0.3)
            page.locator("button:has-text('Parse Selected Files')").click()
            page.wait_for_selector("text=Import Summary", timeout=20000)
            time.sleep(0.5)
            page.locator(".content-scroll").evaluate("el => el.scrollTo({top: 520, behavior: 'instant'})")
            time.sleep(0.4)
            _show_banner(page, "Step 4 of 9 • Confirmed Parsing (FR-3.3 / FR-5.6)", "Import Summary — Read, Imported & Rejected Rows", "CDR metadata skipped automatically • Rejected rows never silently dropped")
            snap(page, 4.2)

            # 5. Analysis & Cross-Case Links (FR-8.1..8.6, FR-2.4)
            page.locator(".tab-btn:has-text('Analysis & Links')").click()
            page.wait_for_selector("text=Suspect / Number Profile", timeout=10000)
            time.sleep(0.6)
            page.locator("input[placeholder*='9876543210']").fill("9876543210")
            page.locator("button:has-text('Profile')").click()
            time.sleep(0.8)
            _show_banner(page, "Step 5a of 9 • Suspect Profile & Cross-Case Links (FR-8.1 / FR-2.4)", "Profile for 9876543210 + Record Counts", "Phone, IMEI, IP & bank links surfaced across the IO's cases")
            snap(page, 3.8)
            page.locator(".content-scroll").evaluate("el => el.scrollTo({top: 540, behavior: 'instant'})")
            time.sleep(0.4)
            _show_banner(page, "Step 5b of 9 • Pattern Detection Indicators (FR-8.4 / FR-8.5 / FR-8.6)", "Forwarding, Night Calls, Spikes & Rapid Credit→Debit", "Explicitly marked as indicators to verify — NOT conclusions of guilt")
            snap(page, 4.0)

            # 6. AI Chat (Absent Refusal + On-Request Legal Gate)
            page.locator(".tab-btn:has-text('AI Chat')").click()
            page.wait_for_selector("text=Case-Isolated AI Chat", timeout=10000)
            chat_input = page.locator("input[placeholder*='Tamil, English']")
            chat_input.fill("Tell me the call history and bank balance of 9999999999.")
            page.locator("button:has-text('Send')").click()
            page.wait_for_selector("text=do not contain", timeout=15000)
            time.sleep(0.5)
            _show_banner(page, "Step 6 of 9 • Grounded AI Chat (FR-7.4 / FR-11.3)", "Honest Refusal When Case Data Is Absent", "Case-isolated memory in PostgreSQL • Zero fabricated numbers or dates")
            snap(page, 4.2)

            # 7. Documents Tab (Template + FR-4.3 Report with hashes & disclaimer)
            page.locator(".tab-btn:has-text('Documents')").click()
            page.wait_for_selector("text=Reusable Templates", timeout=10000)
            page.locator("button:has-text('Add / Upload Template')").click()
            time.sleep(0.4)
            page.locator("input[placeholder*='Airtel Notice']").fill(f"Demo Report {crime_no[-4:]}")
            page.locator("select").first.select_option("REPORT")
            page.locator("button:has-text('Save Template')").click()
            time.sleep(0.9)
            page.locator("button:has-text('Generate Document')").click()
            time.sleep(2.2)
            _show_banner(page, "Step 7 of 9 • Document Generation (FR-4.3 / FR-4.4 / FR-12)", "Versioned PDF + DOCX Reports (SHA-256 + Disclaimer)", "Letters & email drafts omit hashes/disclaimer • Output folder excluded from scans")
            snap(page, 4.2)

            # 8. App-Only Lock Screen (FR-1.4)
            page.locator("button:has-text('Lock Screen')").click()
            page.wait_for_selector("text=Application Locked", timeout=10000)
            time.sleep(0.4)
            _show_banner(page, "Step 8 of 9 • App-Only Inactivity Lock (FR-1.4)", "Session Locked — Password Required to Unlock", "Locks only this application (default 30 min), never the OS screen")
            snap(page, 3.4)
            page.locator(".modal-card input[type='password']").fill("Officer@123")
            page.locator("button:has-text('Unlock Application')").click()
            time.sleep(0.8)

            # 9. Admin Console (RBAC, Append-Only Audit, Anonymiser, Models)
            page.locator("button:has-text('Logout')").click()
            page.wait_for_selector("input[type='password']", timeout=10000)
            page.locator("input").nth(0).fill("admin")
            page.locator("input[type='password']").fill("Admin@123")
            page.locator("button[type='submit']").click()
            page.wait_for_selector("text=Administrator Console", timeout=10000)
            time.sleep(0.6)
            _show_banner(page, "Step 9a of 9 • Administrator Console (FR-1.3)", "User Account Management — RBAC Enforced at Backend", "Administrators cannot use chat, parse files, or generate documents")
            snap(page, 3.2)

            page.locator(".tab-btn:has-text('Audit Log')").click()
            time.sleep(0.8)
            _show_banner(page, "Step 9b of 9 • Append-Only Audit Trail (FR-13.1–13.3)", "PostgreSQL Triggers Block All UPDATE & DELETE Operations", "Logs user, computer name, timestamp, source file ref & model version")
            snap(page, 4.0)

            page.locator(".tab-btn:has-text('Anonymise')").click()
            time.sleep(0.7)
            _show_banner(page, "Step 9c of 9 • Anonymisation & Export (FR-15.6)", "PII Redacted Before Any Data Leaves the Computer", "Names, phones, IMEIs, bank accounts, Aadhaar/PAN & IPs tokenized")
            snap(page, 3.4)

            page.locator(".tab-btn:has-text('Local AI Models')").click()
            time.sleep(0.7)
            _show_banner(page, "Complete • 100% Offline Local System (FR-1 – FR-16)", "Local Model Registry, SHA-256 & Hardware Spec", "Ready for offline deployment • Companion docs: AI_Investigation_System_Documentation.pdf")
            snap(page, 4.0)

            context.close()
            browser.close()

        # Encode smooth H.264 MP4 from captured high-resolution frames via ffmpeg
        DOCS_DIR.mkdir(parents=True, exist_ok=True)
        concat_file = video_tmp / "frames.txt"
        lines = []
        for fp, dur in frame_paths:
            lines.append(f"file '{fp.as_posix()}'")
            lines.append(f"duration {dur}")
        # Repeat last frame per ffmpeg concat demuxer spec
        lines.append(f"file '{frame_paths[-1][0].as_posix()}'")
        concat_file.write_text("\n".join(lines), encoding="utf-8")

        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise RuntimeError("ffmpeg not found on PATH.")
        subprocess.run(
            [
                ffmpeg, "-y",
                "-f", "concat", "-safe", "0", "-i", str(concat_file),
                "-vf", "fps=30,format=yuv420p",
                "-c:v", "libx264", "-preset", "medium", "-crf", "22",
                "-movflags", "+faststart",
                str(OUT_MP4),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        print(f"VIDEO_CREATED: {OUT_MP4} ({OUT_MP4.stat().st_size} bytes, {len(frame_paths)} scenes, ~{sum(d for _, d in frame_paths):.0f}s)")
    finally:
        shutil.rmtree(demo_folder.parent, ignore_errors=True)
        shutil.rmtree(video_tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
