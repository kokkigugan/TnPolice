# Requirements Traceability Matrix (FR-1.1 to FR-16)

| ID | Summary | Priority | Implementation |
|---|---|---|---|
| FR-1.1 | Login required before case data access | Mandatory | `backend/routers/auth.py`, `backend/security.py` |
| FR-1.2 | Two roles: IO & Administrator | Mandatory | `User.role` (`IO` / `ADMIN`), `backend/models.py` |
| FR-1.3 | Backend-enforced RBAC (Admin blocked from chat/parse/docs) | Mandatory | `require_io` / `require_admin` in `backend/security.py` |
| FR-1.4 | bcrypt hashing + configurable app-only inactivity lock (default 30m) | Mandatory | `hash_password`, `user_sessions.is_locked`, `LockScreen.tsx` |
| FR-2.1 | Unlimited cases (crime no., date, station, district, description) | Mandatory | `Case` model + `POST /api/cases` |
| FR-2.2 | Exactly one manually selected folder per case (never auto) | Mandatory | `Case.folder_path` unique + `assign_folder` |
| FR-2.3 | List cases with status/recent activity; reopen with history | Mandatory | `GET /api/cases`, `Sidebar`, `chat/history` |
| FR-2.4 | Separate chat memory; cross-case entity links with citations | Mandatory | `ChatMessage` per `case_id` + `EntityIndex` (`entities.py`) |
| FR-3.1 | Identify CSV, XLSX/XLS, native PDF, scanned PDF, image, text, unsupported | Mandatory | `backend/scanner.py` |
| FR-3.2 | Inventory table & await IO instruction | Mandatory | `InventoryTab.tsx`, `POST /api/cases/{id}/scan` |
| FR-3.3 | Confirm & select subset before parsing | Mandatory | `POST /api/cases/{id}/parse` with `file_ids` |
| FR-3.4 | Auto-detect CDR/IPDR/CAF/Bank/Other + manual override | Mandatory | `_score_text_for_record_type` + `PATCH /record-type` |
| FR-3.5 | Skip & report unsupported/unreadable files without halting | Mandatory | `scanner.py` + `run_parse_job` per-file try/except |
| FR-4.1 | Raw-byte SHA-256 on first read + size + timestamp | Mandatory | `compute_file_sha256` in `scanner.py` |
| FR-4.2 | Never modify/rename/re-encode/delete original files (read-only) | Mandatory | Strictly `"rb"` / `"r"` file opens only |
| FR-4.3 | Reports: hashes+disclaimer; Letters/Emails: NO hashes/disclaimer | Mandatory | `generate_case_document` in `doc_generator.py` |
| FR-4.4 | Generated docs hashed, logged & versioned (never overwritten) | Mandatory | `GeneratedDocument.version` + SHA-256 + audit log |
| FR-5.1 | CDR parsing incl. metadata lines above header | Mandatory | `_match_header_row` + `_parse_cdr` |
| FR-5.2 | IPDR parsing | Mandatory | `_parse_ipdr` |
| FR-5.3 | CAF extraction (CSV/XLSX/text PDF) | Mandatory | `_parse_caf` + `_extract_caf_from_text` |
| FR-5.4 | Bank statements (CSV/XLSX/PDF, multi-bank layouts) | Mandatory | `_parse_bank` + Debit/Credit & Amount+DR/CR support |
| FR-5.5 | Source file + row/page provenance link | Mandatory | `evidence_file_id` + `source_row` / `source_row_or_page` |
| FR-5.6 | Import summary (read, rejected + reasons, warnings) | Mandatory | `import_summary_json` + UI summary card |
| FR-6.1–6.5 | Optional local OCR, confidence, separate label, review flag, chat notice | Optional | `backend/ocr_engine.py`, `OcrExtract`, `ai_guardrails.py` |
| FR-7.1–7.5 | Bilingual chat, citations, refusal when absent, follow-ups | Mandatory | `backend/ai_engine.py`, `ChatTab.tsx` |
| FR-8.1–8.6 | Profile, frequency/window, correlation, patterns, financial, indicators | Mandatory | `backend/analysis.py`, `AnalysisTab.tsx` |
| FR-9.1–9.3 | "What next?" with cited findings + structured case summary | Mandatory | `suggest_next_steps`, `build_case_evidence_summary` |
| FR-10.1–10.2 | Legal provisions ONLY on request, advisory + Legal Cell | Mandatory | `is_explicit_legal_request` + post-gen verifier |
| FR-11.1–11.3 | Per-case Postgres chat history, rolling summaries, no bleed | Mandatory | `ChatMessage`, `ChatSummary` scoped to `case_id` |
| FR-12.1–12.6 | Chat-triggered docs, reusable templates, no blanks, PDF/DOCX/TXT, no send, separate output folder | Mandatory | `backend/doc_generator.py`, `DocumentsTab.tsx` |
| FR-13.1–13.3 | Append-only audit log (trigger-protected) + Admin view/export | Mandatory | `audit_log` + PostgreSQL trigger + `admin.py` |
| FR-14.1–14.3 | Desktop app, local Postgres, local AI, 100% offline | Mandatory | `desktop/launch.py`, `setup_postgres.py`, `127.0.0.1` |
| FR-15.1–15.12 | Local model governance, guardrails, Admin anonymiser, docs, eval, HW spec | Mandatory | `MODEL_CARD.md`, `anonymiser.py`, `evaluate_model.py`, `ModelRegistry` |
| Sec 16 | 100k CDR perf, resumable jobs, bilingual Tamil+English UI, localhost-only, encryption at rest, no case logs | Mandatory | Chunked `bulk_insert_mappings`, `IngestionJob`, `i18n.ts`, DPAPI/Fernet |
