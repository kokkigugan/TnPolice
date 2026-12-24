# Model Card — AI Investigation Chat & CoWork System (FR-15.2, FR-15.10, FR-15.12)

## 1. Base Model & Release Information
- **Model Name:** `qwen3:4b` (served locally via Ollama on `127.0.0.1:11434`)
- **Embedding Model:** `nomic-embed-text:latest` (optional local semantic retrieval)
- **Release Version:** `qwen3:4b-local-v1.0.0`
- **Licence:** Apache-2.0 (open-weights model used locally without cloud API calls)
- **Adaptation Method:** Zero fine-tuning on case data. Prompt + deterministic tool-calling + backend guardrail architecture (FR-15.6).
- **Cloud Models Policy:** Cloud/externally hosted models (e.g., `:cloud`, OpenAI, Anthropic, Gemini) are explicitly blocked in `backend/ai_guardrails.py`.

## 2. Added System Components (Prompts, Rules & Tool-Use)
- **Hardened System Prompt (`backend/ai_guardrails.py`):** Enforces grounding-only answers, citation preservation, refusal when data is absent, indicators-not-guilt framing, OCR confidence notice, and strict legal-request gating.
- **Post-Generation Verifier (`enforce_post_generation_guardrails`):** Backend code pass stripping unprompted legal references (BNS/IPC/IT Act/PMLA/BSA/BNSS), appending Legal Cell advisory disclaimers when legal guidance is requested, and appending OCR notices/confidence scores when OCR extracts are used.
- **Deterministic Analysis Tools (`backend/analysis.py`):** PostgreSQL + Python functions compute exact counts, rankings, time windows, call-bank correlations, call forwarding, night-time spikes, rapid credit-then-debit chains, round-amount transfers, and cross-case links with source citations so the model never guesses arithmetic.
- **Case-Isolated Rolling Memory (`backend/ai_engine.py`):** Keeps chat history & rolling summaries strictly separated per `case_id` in local PostgreSQL.

## 3. Supported Languages (FR-15.3)
- English (`en`)
- Tamil (`ta`, Unicode block `U+0B80–U+0BFF`)
- Mixed Tamil-English / Tanglish (`mixed`)
- Covers telecom (CDR, IPDR, CAF, IMEI, IMSI, Cell ID, NAT), banking (UPI, IMPS, NEFT, RTGS, DR/CR, narration), and on-request legal terminology.

## 4. Intended Use & Known Limitations
- **Intended Use:** Offline investigative assistance for authorised Investigating Officers (IO) to query, correlate, summarize, and draft documents from case-linked records.
- **Known Limitations:**
  - On CPU-only laptops (16 GB RAM), response latency for free-form LLM synthesis is typically 5–25 seconds; deterministic analysis endpoints respond in under 1 second.
  - Tamil phrasing nuances in a 4B quantized model may occasionally be less fluent than English; all numbers, dates, phone numbers, and citations remain grounded from PostgreSQL.
  - Optional scanned-document OCR quality depends on image resolution and local OCR language pack installation (`eng+tam`). Low-confidence pages are flagged for mandatory IO review.
  - All pattern findings are **indicators to verify**, not conclusions of guilt. All legal suggestions are **advisory only**, subject to Legal Cell verification.

## 5. Minimum Hardware Specification (FR-15.12)
- **CPU:** 4-core x64 processor (Intel Core i5 10th Gen / Ryzen 5 or equivalent)
- **RAM:** 16 GB minimum
- **Storage:** 20 GB free disk space (for PostgreSQL data, model weights, OCR extracts, and generated outputs)
- **GPU:** Optional (runs fully on CPU)
- **OS:** Windows 10/11 64-bit
