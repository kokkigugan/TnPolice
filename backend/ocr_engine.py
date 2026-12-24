"""Optional local OCR module (FR-6.1 through FR-6.5).

Runs strictly on the local computer, page by page, ONLY when initiated by the IO.
Stores output separately labelled "processed extract (OCR)" with confidence scores
and flags pages below the configurable threshold for IO review.
"""
from __future__ import annotations

import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from backend.config import DEFAULT_OCR_CONFIDENCE_THRESHOLD, OCR_EXTRACTS_DIR
from backend.models import AppSetting, Case, EvidenceFile, GenericTextChunk, OcrExtract


def get_ocr_threshold(db: Session) -> float:
    s = db.query(AppSetting).filter(AppSetting.key == "ocr_confidence_threshold").first()
    if s:
        try:
            return float(s.value)
        except ValueError:
            pass
    return DEFAULT_OCR_CONFIDENCE_THRESHOLD


def _detect_local_ocr_engine() -> str:
    """Detect which offline OCR backend is installed locally."""
    if shutil.which("tesseract"):
        return "tesseract"
    try:
        import rapidocr_onnxruntime  # noqa: F401
        return "rapidocr"
    except Exception:
        pass
    return "unavailable"


def get_ocr_status_info() -> dict[str, Any]:
    eng = _detect_local_ocr_engine()
    return {
        "engine": eng,
        "available": eng != "unavailable",
        "supports_tamil": eng == "tesseract",
        "message": (
            f"Local OCR ready ({eng})"
            if eng != "unavailable"
            else "No local OCR binary installed (install Tesseract with eng+tam packs or rapidocr-onnxruntime for live OCR). Original files remain untouched."
        ),
    }


def _ocr_pil_image(img, engine: str) -> tuple[str, float]:
    """Run offline OCR on a single PIL image and return (text, confidence 0-100)."""
    if engine == "tesseract":
        import pytesseract
        langs = "eng+tam"
        try:
            avail = pytesseract.get_languages(config="")
            if "tam" not in avail:
                langs = "eng"
        except Exception:
            langs = "eng"
        data = pytesseract.image_to_data(img, lang=langs, output_type=pytesseract.Output.DICT)
        words = []
        confs = []
        for txt, conf in zip(data.get("text", []), data.get("conf", [])):
            t = str(txt).strip()
            if t:
                words.append(t)
                try:
                    c = float(conf)
                    if c >= 0:
                        confs.append(c)
                except Exception:
                    pass
        avg_conf = round(sum(confs) / len(confs), 2) if confs else 0.0
        return " ".join(words), avg_conf

    if engine == "rapidocr":
        import numpy as np
        from rapidocr_onnxruntime import RapidOCR
        ocr = RapidOCR()
        result, _ = ocr(np.array(img))
        if not result:
            return "", 0.0
        lines = []
        confs = []
        for item in result:
            if len(item) >= 3:
                lines.append(str(item[1]))
                confs.append(float(item[2]) * 100.0)
        avg_conf = round(sum(confs) / len(confs), 2) if confs else 0.0
        return "\n".join(lines), avg_conf

    return "", 0.0


def run_ocr_for_file(
    db: Session,
    case: Case,
    ev_file: EvidenceFile,
    *,
    start_page: int = 1,
) -> dict[str, Any]:
    """Run local page-by-page OCR on a scanned PDF or image (FR-6.2..6.4)."""
    threshold = get_ocr_threshold(db)
    engine = _detect_local_ocr_engine()
    if engine == "unavailable":
        return {
            "ok": False,
            "error": (
                "Local OCR engine not installed on this computer. Install Tesseract (with eng+tam) "
                "or rapidocr-onnxruntime to run offline OCR. (Section 6 Optional)"
            ),
            "pages_processed": 0,
            "flagged_pages": [],
        }

    fpath = Path(ev_file.full_path)
    if not fpath.exists():
        return {"ok": False, "error": f"File not found: {fpath}", "pages_processed": 0, "flagged_pages": []}

    case_ocr_dir = OCR_EXTRACTS_DIR / f"case_{case.id}"
    case_ocr_dir.mkdir(parents=True, exist_ok=True)

    pages_done = 0
    flagged: list[dict[str, Any]] = []
    errors: list[str] = []

    if ev_file.file_type == "image":
        try:
            from PIL import Image
            img = Image.open(fpath)
            text, conf = _ocr_pil_image(img, engine)
            needs_review = conf < threshold or not text.strip()
            out_path = case_ocr_dir / f"file_{ev_file.id}_page_1_ocr.txt"
            out_path.write_text(
                f"LABEL: processed extract (OCR)\nSOURCE: {ev_file.file_name}\nSHA256: {ev_file.sha256_hash}\nPAGE: 1\nCONFIDENCE: {conf:.2f}%\n---\n{text}\n",
                encoding="utf-8",
            )
            db.query(OcrExtract).filter(
                OcrExtract.evidence_file_id == ev_file.id, OcrExtract.page_number == 1
            ).delete()
            db.add(OcrExtract(
                case_id=case.id,
                evidence_file_id=ev_file.id,
                page_number=1,
                label="processed extract (OCR)",
                extracted_text=text,
                confidence_score=conf,
                needs_review=needs_review,
                output_file_path=str(out_path),
            ))
            db.query(GenericTextChunk).filter(
                GenericTextChunk.evidence_file_id == ev_file.id,
                GenericTextChunk.source_row_or_page == "OCR p.1",
            ).delete()
            if text.strip():
                db.add(GenericTextChunk(
                    case_id=case.id,
                    evidence_file_id=ev_file.id,
                    source_row_or_page="OCR p.1",
                    content=text,
                    is_ocr_extract=True,
                    ocr_confidence=conf,
                ))
            pages_done = 1
            if needs_review:
                flagged.append({"page": 1, "confidence": conf})
        except Exception as exc:
            errors.append(f"Page 1 failed: {exc}")

    elif ev_file.file_type == "scanned_pdf":
        try:
            import pypdf
            reader = pypdf.PdfReader(str(fpath))
            total_pages = len(reader.pages)
            from PIL import Image
            import io

            for p_idx in range(max(0, start_page - 1), total_pages):
                page_num = p_idx + 1
                try:
                    page = reader.pages[p_idx]
                    page_texts = []
                    page_confs = []
                    imgs = list(page.images)
                    if imgs:
                        for img_file in imgs:
                            pil_img = Image.open(io.BytesIO(img_file.data))
                            t, c = _ocr_pil_image(pil_img, engine)
                            if t.strip():
                                page_texts.append(t)
                                page_confs.append(c)
                    text = "\n".join(page_texts)
                    conf = round(sum(page_confs) / len(page_confs), 2) if page_confs else 0.0
                    needs_review = conf < threshold or not text.strip()
                    out_path = case_ocr_dir / f"file_{ev_file.id}_page_{page_num}_ocr.txt"
                    out_path.write_text(
                        f"LABEL: processed extract (OCR)\nSOURCE: {ev_file.file_name}\nSHA256: {ev_file.sha256_hash}\nPAGE: {page_num}\nCONFIDENCE: {conf:.2f}%\n---\n{text}\n",
                        encoding="utf-8",
                    )
                    db.query(OcrExtract).filter(
                        OcrExtract.evidence_file_id == ev_file.id,
                        OcrExtract.page_number == page_num,
                    ).delete()
                    db.add(OcrExtract(
                        case_id=case.id,
                        evidence_file_id=ev_file.id,
                        page_number=page_num,
                        label="processed extract (OCR)",
                        extracted_text=text,
                        confidence_score=conf,
                        needs_review=needs_review,
                        output_file_path=str(out_path),
                    ))
                    if text.strip():
                        db.add(GenericTextChunk(
                            case_id=case.id,
                            evidence_file_id=ev_file.id,
                            source_row_or_page=f"OCR p.{page_num}",
                            content=text,
                            is_ocr_extract=True,
                            ocr_confidence=conf,
                        ))
                    pages_done += 1
                    if needs_review:
                        flagged.append({"page": page_num, "confidence": conf})
                except Exception as exc:
                    # Single page failure must never halt the batch (Section 16 Reliability)
                    errors.append(f"Page {page_num} failed: {exc}")
        except Exception as exc:
            errors.append(f"PDF OCR failed: {exc}")
    else:
        return {"ok": False, "error": f"File type '{ev_file.file_type}' does not require OCR.", "pages_processed": 0, "flagged_pages": []}

    ev_file.status = "needs_review" if flagged else ("ocr_done" if pages_done > 0 else "failed")
    ev_file.status_reason = (
        f"OCR completed ({pages_done} page(s)); {len(flagged)} page(s) below {threshold}% confidence need IO review."
        if flagged
        else (f"OCR completed ({pages_done} page(s)) — processed extract (OCR)" if pages_done > 0 else "; ".join(errors))
    )
    ev_file.parsed_at = datetime.now(timezone.utc)
    db.commit()

    return {
        "ok": pages_done > 0 and not errors,
        "engine": engine,
        "threshold": threshold,
        "pages_processed": pages_done,
        "flagged_pages": flagged,
        "errors": errors,
    }
