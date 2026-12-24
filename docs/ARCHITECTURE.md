# Architecture & Offline Security Guide

## Overview
The **AI Investigation Chat & CoWork System** runs 100% locally on the investigator's own computer with **zero internet requirement** and **zero external API calls**.

- **Desktop Shell:** `desktop/launch.py` (PyWebView native WebView2 window)
- **Backend API:** FastAPI bound strictly to `127.0.0.1:8765`
- **Database:** User-space portable **PostgreSQL 16** bound strictly to `127.0.0.1:5432` (stored under `%LOCALAPPDATA%\TnPoliceInvestigate\pgdata`, outside OneDrive sync)
- **Local AI Runtime:** Ollama bound strictly to `127.0.0.1:11434` running `qwen3:4b`
- **Frontend UI:** React + TypeScript compiled into `frontend/dist` with bilingual Tamil/English labels

## Security Controls
1. **No LAN Exposure:** FastAPI (`127.0.0.1:8765`), PostgreSQL (`127.0.0.1:5432`), and Ollama (`127.0.0.1:11434`) accept loopback connections only.
2. **No Case Data in External Logs:** `uvicorn.access` is suppressed; audit entries live exclusively inside the PostgreSQL `audit_log` table.
3. **Tamper-Proof Audit Trail:** PostgreSQL `BEFORE UPDATE` and `BEFORE DELETE` triggers (`prevent_audit_log_mutation`) block modifications even by privileged callers.
4. **Evidence Preservation:** Assigned folders are accessed strictly in read-only mode. Raw-byte SHA-256 hashes are computed on first read before parsing. Output documents are stored under `data/generated_documents/` and excluded from all scans.
5. **Encryption at Rest:** Sensitive identity fields (e.g., CAF `id_number`) are encrypted with Fernet AES-128-CBC + HMAC-SHA256 using a local key protected by Windows DPAPI (`data/.local_master.key`). Full-disk encryption (BitLocker) is recommended on deployed investigator laptops.
6. **Backend-Enforced RBAC:** `ADMIN` users receive HTTP `403 Forbidden` on all case, parsing, chat, analysis, and document endpoints. `IO` users receive HTTP `403 Forbidden` on all admin endpoints.
7. **Application-Only Lock Screen:** Server-side `user_sessions.is_locked` enforces the configurable inactivity timeout (default: 30 minutes) without locking the OS screen.

## Default Accounts (Change After Deployment)
- **Administrator:** `admin` / `Admin@123`
- **Investigating Officer:** `io_officer` / `Officer@123`
