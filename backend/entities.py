"""Cross-case entity normalization & lookup (FR-2.4).

Chat memory stays strictly separated per case (FR-11.3), while this module
identifies shared identifiers (phone, IMEI, bank account, name, IP) across
the same investigator's cases and cites exact case + source record.
"""
from __future__ import annotations

import re
from typing import Any

from sqlalchemy.orm import Session

from backend.models import Case, EntityIndex, EvidenceFile


def normalize_phone(value: str | None) -> str:
    if not value:
        return ""
    digits = re.sub(r"\D", "", str(value))
    if len(digits) > 10 and digits.startswith("91"):
        digits = digits[-10:]
    elif len(digits) > 10 and digits.startswith("0"):
        digits = digits.lstrip("0")
    return digits if len(digits) >= 7 else ""


def normalize_imei(value: str | None) -> str:
    if not value:
        return ""
    digits = re.sub(r"\D", "", str(value))
    return digits if 14 <= len(digits) <= 17 else ""


def normalize_account(value: str | None) -> str:
    if not value:
        return ""
    cleaned = re.sub(r"[^A-Za-z0-9]", "", str(value)).upper()
    return cleaned if len(cleaned) >= 8 else ""


def normalize_name(value: str | None) -> str:
    if not value:
        return ""
    cleaned = re.sub(r"\s+", " ", str(value)).strip().lower()
    # Ignore very short or generic placeholder strings
    if len(cleaned) < 4 or cleaned in ("unknown", "n/a", "none", "null", "self"):
        return ""
    return cleaned


def normalize_ip(value: str | None) -> str:
    if not value:
        return ""
    s = str(value).strip()
    if re.match(r"^\d{1,3}(\.\d{1,3}){3}$", s):
        return s
    if ":" in s and len(s) >= 6:
        return s.lower()
    return ""


def make_entity_row(
    *,
    owner_user_id: int,
    case_id: int,
    case_number: str,
    evidence_file_id: int,
    source_file_name: str,
    source_ref: str,
    entity_type: str,
    raw_value: str | None,
) -> EntityIndex | None:
    if not raw_value:
        return None
    normalizers = {
        "PHONE": normalize_phone,
        "IMEI": normalize_imei,
        "BANK_ACCOUNT": normalize_account,
        "NAME": normalize_name,
        "IP": normalize_ip,
    }
    norm = normalizers[entity_type](raw_value)
    if not norm:
        return None
    return EntityIndex(
        owner_user_id=owner_user_id,
        case_id=case_id,
        case_number=case_number,
        evidence_file_id=evidence_file_id,
        source_file_name=source_file_name,
        source_ref=str(source_ref),
        entity_type=entity_type,
        normalized_value=norm,
        display_value=str(raw_value).strip()[:250],
    )


def find_cross_case_links(db: Session, case: Case, owner_user_id: int, limit: int = 100) -> list[dict[str, Any]]:
    """Find entities shared between `case` and any other case owned by the same IO (FR-2.4)."""
    # Collect distinct (entity_type, normalized_value) in the active case
    my_entities = (
        db.query(EntityIndex.entity_type, EntityIndex.normalized_value)
        .filter(EntityIndex.case_id == case.id, EntityIndex.owner_user_id == owner_user_id)
        .distinct()
        .all()
    )
    if not my_entities:
        return []

    by_type: dict[str, set[str]] = {}
    for etype, nval in my_entities:
        by_type.setdefault(etype, set()).add(nval)

    matches: list[dict[str, Any]] = []
    for etype, nvals in by_type.items():
        if not nvals:
            continue
        # Query in chunks to avoid giant IN clauses
        nval_list = list(nvals)
        for i in range(0, len(nval_list), 500):
            chunk = nval_list[i : i + 500]
            other_rows = (
                db.query(EntityIndex)
                .filter(
                    EntityIndex.owner_user_id == owner_user_id,
                    EntityIndex.case_id != case.id,
                    EntityIndex.entity_type == etype,
                    EntityIndex.normalized_value.in_(chunk),
                )
                .limit(200)
                .all()
            )
            if not other_rows:
                continue
            matched_vals = {r.normalized_value for r in other_rows}
            # Get sample source refs from active case
            my_refs = (
                db.query(EntityIndex)
                .filter(
                    EntityIndex.case_id == case.id,
                    EntityIndex.entity_type == etype,
                    EntityIndex.normalized_value.in_(list(matched_vals)),
                )
                .limit(300)
                .all()
            )
            my_ref_map: dict[str, EntityIndex] = {}
            for mr in my_refs:
                my_ref_map.setdefault(mr.normalized_value, mr)

            # Group by (entity_type, normalized_value, other_case_id)
            seen_keys: set[tuple[str, str, int]] = set()
            for r in other_rows:
                key = (etype, r.normalized_value, r.case_id)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                my_src = my_ref_map.get(r.normalized_value)
                matches.append({
                    "entity_type": etype,
                    "value": r.display_value,
                    "normalized_value": r.normalized_value,
                    "active_case_number": case.crime_number,
                    "active_source": (
                        f"{my_src.source_file_name} ({my_src.source_ref})" if my_src else ""
                    ),
                    "linked_case_id": r.case_id,
                    "linked_case_number": r.case_number,
                    "linked_source": f"{r.source_file_name} ({r.source_ref})",
                })
                if len(matches) >= limit:
                    return matches

    return matches
