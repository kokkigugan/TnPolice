"""Document templates, generation, versioning, and downloads (IO only — FR-1.3)."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.ai_engine import get_active_model_info
from backend.audit import log_audit_event
from backend.db import get_db
from backend.doc_generator import (
    build_case_autofill_values,
    extract_placeholders,
    extract_text_from_template_file,
    generate_case_document,
    save_uploaded_template,
)
from backend.models import Case, DocumentTemplate, GeneratedDocument, User
from backend.security import require_io

router = APIRouter(prefix="/api", tags=["documents"])


class TemplateCreateRequest(BaseModel):
    name: str
    doc_type: str  # REPORT | LETTER | EMAIL_DRAFT
    language: str = "en"
    body_text: str


class GenerateDocRequest(BaseModel):
    template_id: int
    title: str
    fields: dict[str, str] = {}
    doc_group_key: Optional[str] = None


def _owned_case(db: Session, case_id: int, user: User) -> Case:
    c = db.query(Case).filter(Case.id == case_id, Case.owner_user_id == user.id).first()
    if not c:
        raise HTTPException(status_code=404, detail="Case not found.")
    return c


@router.get("/templates")
def list_templates(user: User = Depends(require_io), db: Session = Depends(get_db)):
    rows = db.query(DocumentTemplate).order_by(DocumentTemplate.id.desc()).all()
    return {
        "templates": [
            {
                "id": t.id,
                "name": t.name,
                "doc_type": t.doc_type,
                "language": t.language,
                "body_text": t.body_text,
                "placeholders": t.placeholders_json or extract_placeholders(t.body_text),
                "original_filename": t.original_filename,
                "created_at": t.created_at.isoformat(),
            }
            for t in rows
        ]
    }


@router.post("/templates")
def create_template(body: TemplateCreateRequest, user: User = Depends(require_io), db: Session = Depends(get_db)):
    if body.doc_type.upper() not in ("REPORT", "LETTER", "EMAIL_DRAFT"):
        raise HTTPException(status_code=400, detail="doc_type must be REPORT, LETTER, or EMAIL_DRAFT.")
    tpl = save_uploaded_template(
        db,
        name=body.name,
        doc_type=body.doc_type,
        language=body.language,
        body_text=body.body_text,
        user=user,
    )
    log_audit_event(
        db,
        action="TEMPLATE_SAVED",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
        details={"template_id": tpl.id, "doc_type": tpl.doc_type, "name": tpl.name},
    )
    return {
        "template": {
            "id": tpl.id,
            "name": tpl.name,
            "doc_type": tpl.doc_type,
            "language": tpl.language,
            "body_text": tpl.body_text,
            "placeholders": tpl.placeholders_json,
        }
    }


@router.post("/templates/upload")
async def upload_template_file(
    name: str = Form(...),
    doc_type: str = Form(...),
    language: str = Form("en"),
    file: UploadFile = File(...),
    user: User = Depends(require_io),
    db: Session = Depends(get_db),
):
    if doc_type.upper() not in ("REPORT", "LETTER", "EMAIL_DRAFT"):
        raise HTTPException(status_code=400, detail="doc_type must be REPORT, LETTER, or EMAIL_DRAFT.")
    raw = await file.read()
    text = extract_text_from_template_file(file.filename or "template.txt", raw)
    tpl = save_uploaded_template(
        db,
        name=name,
        doc_type=doc_type,
        language=language,
        body_text=text,
        user=user,
        original_filename=file.filename,
    )
    log_audit_event(
        db,
        action="TEMPLATE_UPLOADED",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
        source_file_ref=file.filename,
        details={"template_id": tpl.id, "doc_type": tpl.doc_type},
    )
    return {
        "template": {
            "id": tpl.id,
            "name": tpl.name,
            "doc_type": tpl.doc_type,
            "language": tpl.language,
            "body_text": tpl.body_text,
            "placeholders": tpl.placeholders_json,
            "original_filename": tpl.original_filename,
        }
    }


@router.get("/cases/{case_id}/documents/autofill")
def get_autofill(case_id: int, user: User = Depends(require_io), db: Session = Depends(get_db)):
    c = _owned_case(db, case_id, user)
    return {"values": build_case_autofill_values(db, c, user)}


@router.get("/cases/{case_id}/documents")
def list_generated_documents(case_id: int, user: User = Depends(require_io), db: Session = Depends(get_db)):
    c = _owned_case(db, case_id, user)
    docs = (
        db.query(GeneratedDocument)
        .filter(GeneratedDocument.case_id == c.id)
        .order_by(GeneratedDocument.created_at.desc())
        .all()
    )
    return {
        "documents": [
            {
                "id": d.id,
                "doc_group_key": d.doc_group_key,
                "version": d.version,
                "doc_type": d.doc_type,
                "title": d.title,
                "language": d.language,
                "pdf_sha256": d.pdf_sha256,
                "docx_sha256": d.docx_sha256,
                "txt_sha256": d.txt_sha256,
                "has_pdf": bool(d.pdf_path and Path(d.pdf_path).exists()),
                "has_docx": bool(d.docx_path and Path(d.docx_path).exists()),
                "has_txt": bool(d.txt_path and Path(d.txt_path).exists()),
                "source_files_included": bool(d.source_files_json),
                "disclaimer_included": bool(d.disclaimer_included),
                "generated_by": d.generated_by_username,
                "model_version": d.model_version,
                "created_at": d.created_at.isoformat(),
            }
            for d in docs
        ]
    }


@router.post("/cases/{case_id}/documents/generate")
def generate_doc(
    case_id: int,
    body: GenerateDocRequest,
    user: User = Depends(require_io),
    db: Session = Depends(get_db),
):
    c = _owned_case(db, case_id, user)
    tpl = db.query(DocumentTemplate).filter(DocumentTemplate.id == body.template_id).first()
    if not tpl:
        raise HTTPException(status_code=404, detail="Template not found.")
    model_info = get_active_model_info(db)

    res = generate_case_document(
        db,
        case=c,
        user=user,
        template=tpl,
        title=body.title.strip() or tpl.name,
        supplied_fields=body.fields,
        model_version=model_info["version"],
        doc_group_key=body.doc_group_key,
    )
    if res["status"] == "generated":
        doc_info = res["document"]
        log_audit_event(
            db,
            action="DOCUMENT_GENERATED",
            username=user.username,
            user_id=user.id,
            user_role=user.role,
            case_id=c.id,
            case_number=c.crime_number,
            model_version=model_info["version"],
            details={
                "doc_id": doc_info["id"],
                "doc_type": doc_info["doc_type"],
                "version": doc_info["version"],
                "pdf_sha256": doc_info["pdf_sha256"],
                "docx_sha256": doc_info["docx_sha256"],
                "txt_sha256": doc_info["txt_sha256"],
            },
        )
    return res


@router.get("/cases/{case_id}/documents/{doc_id}/download/{fmt}")
def download_generated_doc(
    case_id: int,
    doc_id: int,
    fmt: str,
    user: User = Depends(require_io),
    db: Session = Depends(get_db),
):
    c = _owned_case(db, case_id, user)
    d = db.query(GeneratedDocument).filter(GeneratedDocument.id == doc_id, GeneratedDocument.case_id == c.id).first()
    if not d:
        raise HTTPException(status_code=404, detail="Document not found.")
    fmt_low = fmt.lower()
    path_map = {"pdf": d.pdf_path, "docx": d.docx_path, "txt": d.txt_path}
    media_map = {
        "pdf": "application/pdf",
        "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "txt": "text/plain; charset=utf-8",
    }
    target = path_map.get(fmt_low)
    if not target or not Path(target).exists():
        raise HTTPException(status_code=404, detail=f"Format '{fmt}' not available for this document.")
    log_audit_event(
        db,
        action="DOCUMENT_EXPORTED",
        username=user.username,
        user_id=user.id,
        user_role=user.role,
        case_id=c.id,
        case_number=c.crime_number,
        source_file_ref=Path(target).name,
    )
    return FileResponse(path=target, media_type=media_map[fmt_low], filename=Path(target).name)
