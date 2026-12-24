"""AI behavior guardrails, language detection, legal-request gate & model checks.

Implements FR-7.2, FR-7.4, FR-10.1, FR-10.2, FR-14.2, FR-15.1..15.5.
Behavior rules are enforced in Python backend + system prompts, NOT UI alone (FR-15.5).
"""
from __future__ import annotations

import re
from typing import Any

from backend.config import FORBIDDEN_MODEL_SUBSTRINGS

# Legal keywords that signal the IO explicitly asked for legal provisions (FR-10.1)
LEGAL_REQUEST_PATTERNS = re.compile(
    r"\b("
    r"bns|ipc|bnss|crpc|bsa|evidence act|it act|information technology act|"
    r"pmla|trai|section(?:s)?\s+(?:can|to|may|apply|applicable|under|of)|"
    r"legal\s+(?:provision|section|charge|advice|guidance|suggestion|act|basis)|"
    r"applicable\s+(?:law|act|section|provision)|"
    r"what\s+(?:law|section|act|offence|charge)|"
    r"which\s+(?:law|section|act)|"
    r"statute|penal\s+code|fir\s+section"
    r")\b|"
    r"(சட்டப்?\s*பிரிவு|சட்டம்|பிரிவுகள்|தண்டனை\s*சட்டம்|ஐபிசி|பிஎன்எஸ்)",
    re.IGNORECASE,
)

# Forbidden unprompted legal terms to scrub/guard if IO did NOT ask (FR-10.1)
UNPROMPTED_LEGAL_TERMS = re.compile(
    r"\b(BNS|IPC|BNSS|CrPC|BSA|IT Act|PMLA|Section\s+\d+[A-Z]?)\b",
    re.IGNORECASE,
)

# Legal reference catalog used strictly when the IO explicitly asks (FR-10.1, FR-10.2)
LEGAL_PROVISIONS_KB = [
    {
        "trigger": ("fraud", "scam", "upi", "bank", "transfer", "money", "cheating", "credit", "debit", "phishing", "மோசடி", "வங்கி", "பணம்"),
        "act": "BNS 2023 (Section 318 / erstwhile IPC 420)",
        "topic": "Cheating and dishonestly inducing delivery of property",
    },
    {
        "trigger": ("impersonat", "sim", "kyc", "caf", "fake id", "online", "otp", "phishing", "ipdr", "ip", "cyber", "இணையம்", "சிம்"),
        "act": "IT Act, 2000 (Sections 66C & 66D)",
        "topic": "Identity theft and cheating by personation using computer resource",
    },
    {
        "trigger": ("rapid", "layering", "round", "proceeds", "launder", "transfer", "account", "பணம் பரிமாற்றம்"),
        "act": "PMLA, 2002 (Section 3 / proceeds of crime assessment)",
        "topic": "Possible money laundering / layering evaluation (requires threshold & predicate offence verification)",
    },
    {
        "trigger": ("cdr", "ipdr", "caf", "imei", "electronic", "digital", "hash", "sha-256", "record", "ஆதாரம்", "பதிவு"),
        "act": "BSA, 2023 (Section 63 / erstwhile IEA 65B)",
        "topic": "Admissibility of electronic records with proper certificate & hash integrity",
    },
    {
        "trigger": ("notice", "telecom", "bank", "freeze", "produce", "summon", "airtel", "jio", "vi", "bsnl", "அறிவிப்பு", "தொலைத்தொடர்பு"),
        "act": "BNSS, 2023 (Sections 94 & 106 / erstwhile CrPC 91 & 102)",
        "topic": "Summons/notice to produce documents/records and power to seize/freeze suspect property/accounts",
    },
    {
        "trigger": ("spoof", "forward", "bulk", "telecom", "sim", "trai", "tower"),
        "act": "Telecommunications Act / TRAI Unsolicited & KYC Regulations",
        "topic": "Subscriber KYC, telecom resource misuse, and operator compliance requirements",
    },
]

# Tamil Unicode block: U+0B80..U+0BFF
TAMIL_CHAR_RE = re.compile(r"[\u0B80-\u0BFF]")
LATIN_WORD_RE = re.compile(r"[A-Za-z]{2,}")

# Common Tanglish words when written in Latin script
TANGLISH_HINTS = {
    "enna", "eppo", "epdi", "eppadi", "yaaru", "yaru", "sollu", "sollunga",
    "kaattu", "kattu", "kudunga", "kodunga", "indha", "antha", "irukka",
    "iruku", "illai", "illa", "panna", "pannunga", "anuppu", "vangi",
    "vazhakku", "ezhuthu", "neram", "callum", "panam", "thodarbu",
    "next", "ennava", "edhu", "ethu", "evvalavu", "evlo", "muthal",
}


def detect_language(text: str) -> str:
    """Detect whether the IO wrote in Tamil ('ta'), English ('en'), or mixed ('mixed') (FR-7.2)."""
    if not text:
        return "en"
    tamil_chars = len(TAMIL_CHAR_RE.findall(text))
    latin_words = [w.lower() for w in LATIN_WORD_RE.findall(text)]
    has_tanglish_words = any(w in TANGLISH_HINTS for w in latin_words)
    if tamil_chars > 0 and len(latin_words) > 0:
        return "mixed"
    if tamil_chars > 0:
        return "ta"
    if has_tanglish_words:
        return "mixed"
    return "en"


def is_explicit_legal_request(text: str) -> bool:
    """Return True ONLY when the IO explicitly asks for legal provisions (FR-10.1)."""
    return bool(LEGAL_REQUEST_PATTERNS.search(text or ""))


def is_doc_generation_request(text: str) -> bool:
    low = (text or "").lower()
    patterns = (
        r"\b(generate|draft|create|prepare|write)\b.{0,30}\b(notice|letter|report|email|mail|summons|memo|order)\b",
        r"\b(notice|letter|report|email)\s+(to|for)\b",
        r"(அறிவிப்பு|கடிதம்|அறிக்கை|மின்னஞ்சல்).{0,20}(உருவாக்கு|தயாரி|எழுது)",
    )
    return any(re.search(p, low) for p in patterns)


def is_what_next_request(text: str) -> bool:
    low = (text or "").lower()
    return any(
        p in low
        for p in (
            "what next", "next step", "next investigative", "further step",
            "guide me", "what should i do", "leads", "gap",
            "அடுத்து என்ன", "அடுத்த கட்டம்", "அடுத்த நடவடிக்கை", "வழிகாட்டு",
        )
    )


def is_summary_request(text: str) -> bool:
    low = (text or "").lower()
    return any(
        p in low
        for p in (
            "case summary", "summarize all", "summarise all", "all evidence",
            "full summary", "evidence summary", "brief summary",
            "வழக்கு சுருக்கம்", "ஆதாரங்களின் சுருக்கம்", "முழு சுருக்கம்",
        )
    )


def validate_local_model_name(model_name: str) -> None:
    """Block any cloud or externally hosted model name (FR-14.2, FR-15.1)."""
    low = (model_name or "").lower()
    for bad in FORBIDDEN_MODEL_SUBSTRINGS:
        if bad in low:
            raise ValueError(
                f"Security policy violation (FR-14.2/15.1): Model '{model_name}' appears to be a cloud/external model and is forbidden."
            )


def get_system_prompt(language: str, allow_legal: bool) -> str:
    """Hardened system prompt encoding FR-7.2..7.5, FR-8.6, FR-10.1..10.2, FR-15.3..15.5."""
    lang_rule = {
        "ta": "Respond clearly in Tamil (தமிழ்). Keep phone numbers, IDs, dates, hashes, and citation tags accurate.",
        "mixed": "The investigator used a mix of Tamil and English (Tanglish/mixed). Respond naturally in the same Tamil-English mixed style, keeping telecom/banking terms and citations exact.",
        "en": "Respond clearly in plain English. Keep telecom, banking terms, numbers, dates, and citations exact.",
    }.get(language, "Respond in English.")

    legal_rule = (
        "LEGAL GUIDANCE ALLOWED (explicitly requested by IO): Every legal suggestion (BNS/IPC, IT Act, PMLA, TRAI, BSA/BNSS) "
        "MUST be explicitly labeled 'Advisory — subject to verification by the Legal Cell' and MUST reference the exact case facts supporting it."
        if allow_legal
        else "LEGAL GUIDANCE FORBIDDEN: The investigator did NOT request legal provisions. DO NOT mention, suggest, or cite any legal sections or Acts (no BNS, IPC, IT Act, PMLA, TRAI, BSA, BNSS, CrPC, or Section numbers)."
    )

    return (
        "You are an offline AI Investigation Assistant running locally for Tamil Nadu Police.\n"
        "MANDATORY RULES (never violate):\n"
        "1. GROUNDING ONLY: Answer ONLY using the case records and cross-case links provided in the DATA CONTEXT below. "
        "NEVER use outside guesses or invent phone numbers, names, dates, amounts, IMEIs, IPs, or events.\n"
        "2. CITATIONS REQUIRED: Every factual claim must keep its source citation tag exactly as supplied, e.g. [CrimeNo | filename | Row X] or [CrimeNo | filename | OCR p.X (conf: YY%)].\n"
        "3. REFUSAL WHEN ABSENT: If the DATA CONTEXT does not contain the answer, state clearly that the stored case records do not contain this information.\n"
        "4. INDICATORS NOT GUILT: Present pattern-detection findings strictly as indicators for the IO to verify, NEVER as conclusions of guilt.\n"
        "5. OCR TRANSPARENCY: If any fact came from an OCR extract, explicitly state it is from an OCR extract and show its confidence score.\n"
        f"6. {legal_rule}\n"
        f"7. LANGUAGE: {lang_rule}\n"
        "Keep answers concise, structured with bullet points, and directly useful to a non-technical police officer."
    )


def enforce_post_generation_guardrails(
    answer: str,
    *,
    allow_legal: bool,
    language: str,
    used_ocr: bool,
    ocr_min_conf: float | None,
    has_data: bool,
) -> tuple[str, bool]:
    """Backend verification pass on AI output (FR-15.5: rules don't rely on prompt/UI alone)."""
    out = (answer or "").strip()
    is_legal_out = False

    # Strip unprompted legal mentions if IO didn't request them (FR-10.1)
    if not allow_legal and UNPROMPTED_LEGAL_TERMS.search(out):
        cleaned_lines = [
            ln for ln in out.splitlines() if not UNPROMPTED_LEGAL_TERMS.search(ln)
        ]
        if cleaned_lines:
            out = "\n".join(cleaned_lines).strip()

    if allow_legal:
        is_legal_out = True
        if "legal cell" not in out.lower() and "சட்டப் பிரிவு" not in out and "ஆலோசனை" not in out:
            disclaimer = (
                "\n\n> **குறிப்பு (ஆலோசனை மட்டும்):** இந்தச் சட்டப் பரிந்துரைகள் வழிகாட்டுதல் மட்டுமே; சட்டப் பிரிவின் (Legal Cell) சரிபார்ப்புக்கு உட்பட்டவை."
                if language == "ta"
                else "\n\n> **Advisory Notice:** All legal suggestions above are advisory only and subject to verification by the Legal Cell."
            )
            out += disclaimer

    if used_ocr:
        conf_str = f"{ocr_min_conf:.1f}%" if ocr_min_conf is not None else "unknown"
        if "ocr" not in out.lower():
            note = (
                f"\n\n> **OCR குறிப்பு:** இந்தப் பதிலின் ஒரு பகுதி உள்ளூர் OCR பிரித்தெடுப்பிலிருந்து ('processed extract (OCR)') பெறப்பட்டது (குறைந்தபட்ச நம்பகத்தன்மை: {conf_str})."
                if language == "ta"
                else f"\n\n> **OCR Source Notice:** Part of this answer relies on a processed extract (OCR) with minimum confidence score **{conf_str}**. Please verify against the original scanned document."
            )
            out += note

    if not out:
        out = (
            "சேமிக்கப்பட்ட வழக்குப் பதிவுகளில் இந்தக் கேள்விக்கான தரவு இல்லை."
            if language == "ta"
            else "The stored case records do not contain sufficient data to answer this question."
        )

    return out, is_legal_out


def build_legal_advisory_context(evidence_text: str) -> list[dict[str, str]]:
    """Return applicable legal provisions referencing supporting case facts (FR-10.1, FR-10.2)."""
    low = (evidence_text or "").lower()
    hits = []
    for item in LEGAL_PROVISIONS_KB:
        matched_kws = [kw for kw in item["trigger"] if kw in low]
        if matched_kws:
            hits.append({
                "act": item["act"],
                "topic": item["topic"],
                "matched_indicators": ", ".join(matched_kws[:4]),
            })
    return hits
