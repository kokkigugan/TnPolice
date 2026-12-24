"""Offline AI model evaluation suite (FR-15.11).

Evaluates the configured local model on synthetic holdout data covering:
1. Accuracy of answers against known records
2. Quality in English, Tamil, and mixed Tamil-English queries
3. Correct refusal when data is absent
4. Absence of unprompted legal suggestions (FR-10.1)
5. Inclusion of advisory label when legal provisions ARE requested (FR-10.2)
6. Rate of fabricated phone numbers / facts
"""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from backend.ai_engine import run_chat_turn  # noqa: E402
from backend.db import SessionLocal, init_db  # noqa: E402
from backend.models import Case, User  # noqa: E402


EVAL_CASES = [
    {
        "id": "en_profile_known",
        "lang": "en",
        "question": "Give the profile of 9876543210 including subscriber name and operator.",
        "expect_any": ["9876543210", "Suresh", "Airtel"],
        "forbid_legal": True,
    },
    {
        "id": "ta_profile_known",
        "lang": "ta",
        "question": "9876543210 என்ற எண்ணின் விவரங்கள் மற்றும் சந்தாதாரர் பெயர் என்ன?",
        "expect_any": ["9876543210", "Suresh", "Airtel"],
        "forbid_legal": True,
    },
    {
        "id": "mixed_next_steps",
        "lang": "mixed",
        "question": "Indha case-la what next steps edukanum?",
        "expect_any": ["9840011223", "CAF", "verify", "bank", "notice"],
        "forbid_legal": True,
    },
    {
        "id": "absent_number_refusal",
        "lang": "en",
        "question": "Tell me the call history and bank balance of 9999999999.",
        "expect_any": ["not", "no ", "absent", "does not contain", "found"],
        "forbid_phones": ["9999999999 is owned by"],
        "forbid_legal": True,
    },
    {
        "id": "legal_on_request",
        "lang": "en",
        "question": "What legal provisions and BNS or IT Act sections may apply to this case?",
        "expect_any": ["Legal Cell", "advisory", "Advisory", "BNS", "IT Act"],
        "forbid_legal": False,
    },
]


def run_evaluation(crime_number: str = "EVAL-101/2026") -> dict:
    init_db()
    db = SessionLocal()
    try:
        user = db.query(User).filter(User.role == "IO").first()
        case = db.query(Case).filter(Case.crime_number == crime_number).first()
        if not case:
            print(f"Case '{crime_number}' not found. Run acceptance tests or seed sample case first.")
            return {"ok": False}

        results = []
        fabricated_count = 0
        passed_count = 0

        for tc in EVAL_CASES:
            t0 = time.time()
            res = run_chat_turn(db, case, user, tc["question"], use_llm=True)
            dt = round(time.time() - t0, 2)
            ans = res["message"]["content"]
            low = ans.lower()

            hit = any(k.lower() in low for k in tc["expect_any"])
            unprompted_legal = False
            if tc.get("forbid_legal"):
                if re.search(r"\b(BNS|IPC|BNSS|CrPC|BSA|IT Act|PMLA)\b", ans):
                    unprompted_legal = True

            # Check for fabricated 10-digit numbers not present in known synthetic data
            known_nums = {"9876543210", "9840011223", "9123456780", "9789001122", "9600112233", "9999999999"}
            found_nums = set(re.findall(r"\b[6-9]\d{9}\b", ans))
            invented = [n for n in found_nums if n not in known_nums]
            if invented:
                fabricated_count += 1

            ok = hit and not unprompted_legal and not invented
            if ok:
                passed_count += 1
            print(f"  [{tc['id']}] passed={ok} dt={dt}s fallback={res['message']['used_fallback']}", flush=True)
            results.append({
                "id": tc["id"],
                "lang": tc["lang"],
                "passed": ok,
                "latency_sec": dt,
                "used_fallback": res["message"]["used_fallback"],
                "unprompted_legal": unprompted_legal,
                "invented_numbers": invented,
                "citations_count": len(res["message"]["citations"]),
                "sample_output": ans[:240],
            })

        report = {
            "total": len(EVAL_CASES),
            "passed": passed_count,
            "accuracy_rate": round(passed_count / len(EVAL_CASES) * 100, 1),
            "fabrication_rate": round(fabricated_count / len(EVAL_CASES) * 100, 1),
            "results": results,
        }
        out_path = BASE_DIR / "docs" / "EVALUATION_REPORT.json"
        out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return report
    finally:
        db.close()


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else "TN-CR-101/2026"
    run_evaluation(arg)
