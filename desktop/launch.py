"""Desktop application launcher (PyWebView + embedded local FastAPI + auto local PostgreSQL).

Runs strictly on 127.0.0.1 — no separate server, no LAN exposure (FR-14.1, Section 16).
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from scripts.setup_postgres import ensure_postgres_running  # noqa: E402
from backend.config import BIND_HOST, BIND_PORT  # noqa: E402


def _start_backend():
    import uvicorn
    from backend.main import app

    uvicorn.run(app, host=BIND_HOST, port=BIND_PORT, log_level="warning", access_log=False)


def main():
    ensure_postgres_running()
    server_thread = threading.Thread(target=_start_backend, daemon=True)
    server_thread.start()

    # Wait briefly for local FastAPI startup
    import requests
    url = f"http://{BIND_HOST}:{BIND_PORT}"
    for _ in range(40):
        try:
            r = requests.get(f"{url}/api/health", timeout=0.5)
            if r.status_code == 200:
                break
        except Exception:
            time.sleep(0.25)

    try:
        import webview
        window = webview.create_window(
            title="AI Investigation Chat & CoWork System (Offline Local)",
            url=url,
            width=1360,
            height=860,
            min_size=(1024, 680),
        )
        webview.start()
    except Exception as exc:
        print(f"PyWebView unavailable ({exc}). Local app running at {url}")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
