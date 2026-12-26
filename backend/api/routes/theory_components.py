"""Lecture Studio theory component APIs."""

from __future__ import annotations

import json
import logging
from collections import Counter
from pathlib import Path
import re
import threading
import time
import uuid
from urllib.parse import quote
from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy import text as sa_text

from dependencies import ROLE_SYSTEM_ADMIN, _require_teacher
from schemas import (
    ClaimExtractResponse,
    ClaimOut,
    ClaimUpsertRequest,
    ComponentAssembleRequest,
    ComponentAssembleResponse,
    ComponentGraphResponse,
    TheoryComponentExtractRequest,
    TheoryComponentExtractResponse,
    TheoryComponentOut,
    TheoryComponentUpsertRequest,
    TheoryConnectionValidateRequest,
)
from services import (
    _resolve_document,
    create_background_task,
    get_editable_course_data,
    get_viewable_course_data,
    reanalyze_course_structure_background,
    record_review_event,
    resolve_document_access,
    update_background_task,
    user_can_edit_document,
    user_can_view_document,
)
from core import account_display as _account_display  # IK-1007: 人に見せる名前の正本
from core.schema import (
    AUDIT_ENTITY_CITATION,
    AUDIT_ENTITY_CLAIM,
    AUDIT_ENTITY_COMPONENT,
    AUDIT_ENTITY_ENDORSEMENT,
    AUDIT_ENTITY_EXPLANATION,
    CITATION_INTENTS,
)
from core.label_vocab import (
    CITATION_INTENT_LABELS,
    EXPLANATION_SUPPORT_LEVEL_LABELS,
    explanation_support_label,
)
from core import explanation_governance as _xgov
from core.atlas_vectors import builder as atlas_vectors_builder
from core.concept_normalizer import normalize_concept, normalize_concepts, normalize_key
from core import decision_context
from core.course_data import course_source_material_ids, course_sources
from core.deliberation.graph_dialogue import APPROVED_REVIEW_STATUSES
from core.deliberation.refs import document_run_artifacts
from core.document_pipeline.persistence import document_run_cartridge_id
from core.document_sections import build_document_structure, detect_section_heading, enrich_chunks_with_sections
from core.knowledge_objects.references import claim_ref_variants, normalize_claim_ref
from core.postgres import get_session as _pg_session
from core.cartridges import load_cartridge
from core.llm import generate_text, generate_text_with_structured_output, get_llm_params
from core.llm_usage.context import usage_context
from core.status import cross_layer_notify
from core.theory_components import (
    enrich_theory_components_with_llm,
    extract_theory_components_from_dsl,
)
from core.component_candidates import CandidateGenerationError, generate_component_candidates

try:
    # Shared deterministic helper so stored-graph normalization and the
    # ComponentGraph normalizer agree on short main labels (issue #319).
    from episteme_graph.agents.component_graph.schema import split_main_label
except Exception:  # pragma: no cover - agents package optional in some contexts
    def split_main_label(label: str) -> tuple[str, str]:  # type: ignore[misc]
        return str(label or "").strip(), ""

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Theory Components"])


class _LLMClaimConcept(BaseModel):
    name: str = ""
    concept_type: str = ""


class _LLMClaimEquation(BaseModel):
    equation_id: str = ""
    label: str = ""
    latex: str = ""
    defined_symbols: list[str] = Field(default_factory=list)
    relation_type: str = ""


class _LLMClaimSourceScope(BaseModel):
    level: str = "chunk"
    document_id: str = ""
    section_id: str = ""
    chunk_id: str = ""


class _LLMClaimItem(BaseModel):
    claim_type: str = "relation"
    text: str = ""
    normalized_text: str = ""
    concepts: list[_LLMClaimConcept] = Field(default_factory=list)
    equation: _LLMClaimEquation | None = None
    support_status: str = "source_backed"
    evidence_text: str = ""
    review_status: str = "teacher_review_required"
    source_scope: _LLMClaimSourceScope | None = None


class _LLMClaimExtractionResult(BaseModel):
    claims: list[_LLMClaimItem] = Field(default_factory=list)


class _LLMComponentItemRef(BaseModel):
    name: str = ""
    concept_type: str = "Concept"
    support_status: str = "source_backed"
    evidence_claims: list[str] = Field(default_factory=list)
    description: str = ""


class _LLMComponentConditionRef(BaseModel):
    name: str = ""
    support_status: str = "source_backed"
    evidence_claims: list[str] = Field(default_factory=list)
    description: str = ""


class _LLMComponentConnectors(BaseModel):
    requires_before_use: list[str] = Field(default_factory=list)
    can_accept: list[str] = Field(default_factory=list)
    can_output_to: list[str] = Field(default_factory=list)
    may_conflict_with: list[str] = Field(default_factory=list)


class _LLMComponentItem(BaseModel):
    name: str = ""
    component_type: str = ""
    summary: str = ""
    maturity_level: str = ""
    maturity_source: str = "llm_proposed"
    review_status: str = "teacher_review_required"
    evidence_claims: list[str] = Field(default_factory=list)
    inputs: list[_LLMComponentItemRef] = Field(default_factory=list)
    outputs: list[_LLMComponentItemRef] = Field(default_factory=list)
    preconditions: list[_LLMComponentConditionRef] = Field(default_factory=list)
    cautions: list[_LLMComponentConditionRef] = Field(default_factory=list)
    dependencies: list[_LLMComponentItemRef] = Field(default_factory=list)
    internal_flow: list[str] = Field(default_factory=list)
    connectors: _LLMComponentConnectors | None = None
    io_summary: str = ""


class _LLMComponentAssembleResult(BaseModel):
    components: list[_LLMComponentItem] = Field(default_factory=list)


_JSON_FIELDS = (
    "source_scope",
    "evidence_claims",
    "source_chunks",
    "inputs",
    "outputs",
    "preconditions",
    "cautions",
    "constraints",
    "invalid_conditions",
    "dependencies",
    "connectors",
    "internal_flow",
    "duplicate_candidates",
    "blackbox_policy",
    "validation_warnings",
)

_CLAIM_TYPES = {
    "definition",
    "assumption",
    "approximation",
    "equation",
    "relation",
    "derivation_step",
    "observable_definition",
    "correction",
    "uncertainty",
    "limitation",
    "result",
    "diagnostic_claim",
    "equation_definition",
    "equation_relation",
    "equation_transformation",
    "equation_approximation",
    "equation_constraint",
}

_LEGACY_COMPONENT_TYPES = {"theory", "concept", "law", "mechanism", "operator", "observation"}
_CLAIM_EXTRACTABLE_ROLES = {"body", "abstract", "equation_block", "caption"}
_CLAIM_SKIP_ROLES = {"front_matter", "metadata", "references", "acknowledgement"}
_SUPPORT_STATUS_VALUES = {"source_backed", "source_inferred", "domain_inferred", "design_inferred", "unsupported"}
_PROHIBITED_COMPONENT_NAME_RE = re.compile(
    r"^(component for (page|section|chunk_group)|untitled component|generic component|summary component)\b",
    re.IGNORECASE,
)
_GRAPH_RELATIONS = {
    "ENABLES",
    "PRODUCES_FOR",
    "REQUIRES",
    "QUALIFIES",
    "LIMITS",
    "CHECKED_BY",
    "CONFLICTS_WITH",
    "RELATED_TO",
    # Domain-neutral operation-derived relations (issue #302).
    "defines",
    "constructs",
    "linearizes",
    "solves",
    "substitutes",
    "eliminates",
    "derives",
    "constrains",
    "diagnoses",
    "compares",
    "normalizes",
    "approximates",
    "transforms",
    "feeds",
    "requires_review",
    # Retained for backward compatibility with previously stored graphs.
    "feeds_equation_system",
    "eliminates_bias",
}
_MAX_COMPONENT_ASSEMBLY_CLAIMS = 40
_MAX_COMPONENTS_PER_SECTION = 3
_CLAIM_PRIORITY_TYPES = (
    "equation_relation",
    "equation_definition",
    "derivation_step",
    "assumption",
    "approximation",
    "correction",
    "limitation",
    "diagnostic_claim",
    "result",
)
_MEANINGFUL_REQUIREMENTS_BY_TYPE: dict[str, list[str]] = {
    "DomainConceptComponent": ["outputs", "preconditions", "cautions", "internal_flow"],
    "DomainAssumptionComponent": ["preconditions", "outputs", "cautions"],
    "DomainMethodComponent": ["inputs", "outputs", "preconditions", "internal_flow"],
    "DomainTheoryComponent": ["inputs", "outputs", "preconditions", "dependencies", "internal_flow"],
    "PaperRelationComponent": ["inputs", "outputs", "internal_flow"],
    "PaperCorrectionComponent": ["inputs", "outputs", "cautions"],
    "PaperDiagnosticComponent": ["inputs", "outputs", "cautions"],
}


def _dump_model(value: Any) -> dict:
    if hasattr(value, "model_dump"):
        return value.model_dump()
    return value.dict()


def _json_value(value: Any, default: Any) -> Any:
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return json.loads(value)
        except Exception:
            return default
    return default


def _normalize_io_items(value: Any) -> list[dict]:
    items = _json_value(value, [])
    if not isinstance(items, list):
        return []
    normalized = []
    for item in items:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or item.get("name") or item.get("text") or item.get("condition") or "").strip()
        if not label:
            continue
        copied = dict(item)
        copied["label"] = label
        copied["name"] = str(copied.get("name") or label)
        copied["type"] = str(copied.get("type") or copied.get("concept_type") or "Concept")
        copied["concept_type"] = str(copied.get("concept_type") or copied.get("type") or "Concept")
        copied["required"] = bool(copied.get("required", True))
        copied["description"] = str(copied.get("description") or copied.get("evidence_text") or "")
        copied["support_status"] = str(copied.get("support_status") or "source_backed")
        copied["evidence_claims"] = copied.get("evidence_claims") if isinstance(copied.get("evidence_claims"), list) else []
        copied["source_refs"] = copied.get("source_refs") if isinstance(copied.get("source_refs"), list) else []
        copied["needs_source"] = bool(copied.get("needs_source", False))
        normalized.append(copied)
    return normalized


def _normalize_condition_items(value: Any) -> list[dict]:
    items = _json_value(value, [])
    if not isinstance(items, list):
        return []
    normalized = []
    for item in items:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or item.get("condition") or item.get("text") or item.get("name") or "").strip()
        if not label:
            continue
        copied = dict(item)
        copied["label"] = label
        copied["condition"] = str(copied.get("condition") or copied.get("text") or label)
        copied["description"] = str(copied.get("description") or copied.get("evidence_text") or "")
        copied["support_status"] = str(copied.get("support_status") or "source_backed")
        copied["evidence_claims"] = copied.get("evidence_claims") if isinstance(copied.get("evidence_claims"), list) else []
        copied["source_refs"] = copied.get("source_refs") if isinstance(copied.get("source_refs"), list) else []
        copied["needs_source"] = bool(copied.get("needs_source", False))
        normalized.append(copied)
    return normalized


def _normalize_internal_flow_items(value: Any) -> list[dict]:
    items = _json_value(value, [])
    if not isinstance(items, list):
        return []
    normalized = []
    for item in items:
        if isinstance(item, dict):
            normalized.append(item)
        elif isinstance(item, str) and item.strip():
            normalized.append({"description": item.strip()})
    return normalized


def _row_to_out(row: Any) -> TheoryComponentOut:
    data = {
        "id": str(row[0]),
        "course_id": row[1] or "",
        "primary_chunk_id": str(row[2]) if row[2] else None,
        "name": row[3],
        "component_type": row[26] or row[4],
        "summary": row[5] or "",
        "status": row[6],
        "source_chunks": _json_value(row[7], []),
        "inputs": _normalize_io_items(row[8]),
        "outputs": _normalize_io_items(row[9]),
        "preconditions": _normalize_condition_items(row[10]),
        "constraints": _normalize_condition_items(row[11]),
        "invalid_conditions": _normalize_condition_items(row[12]),
        "dependencies": _normalize_condition_items(row[13]),
        "blackbox_policy": _json_value(row[14], {}),
        "validation_warnings": _json_value(row[15], []),
        "teacher_notes": row[16] or "",
        "source_scope": _json_value(row[17], {}),
        "evidence_claims": _json_value(row[18], []),
        "maturity_level": row[19] or "paper_claim",
        "maturity_source": row[20] or "llm_proposed",
        "review_status": row[21] or "teacher_review_required",
        "cautions": _normalize_condition_items(row[22]),
        "connectors": _json_value(row[23], {}),
        "internal_flow": _normalize_internal_flow_items(row[27]),
        "duplicate_candidates": _json_value(row[28], []),
        "created_at": row[24].isoformat() if row[24] else "",
        "updated_at": row[25].isoformat() if row[25] else "",
    }
    return TheoryComponentOut(**data)


def _select_components_sql(where: str) -> str:
    return f"""
        SELECT id, course_id, primary_chunk_id, name, component_type, summary, status,
               source_chunks, inputs, outputs, preconditions, constraints,
               invalid_conditions, dependencies, blackbox_policy, validation_warnings,
               teacher_notes, source_scope, evidence_claims, maturity_level, maturity_source,
               review_status, cautions, connectors, created_at, updated_at,
               component_type_text, internal_flow, duplicate_candidates
        FROM theory_components_live
        WHERE {where}
        ORDER BY updated_at DESC, created_at DESC
    """


def _is_db_uuid(value: str) -> bool:
    """theory_components.id（UUID）として照合可能な文字列か。

    理論グラフの main 層集約ノード等は agent 側 ID（``theory_op_0001`` 等）を
    component_id に持ち DB 行が無い。そのまま ``CAST(:id AS uuid)`` に流すと
    Postgres の DataError → 500 になるため、呼び出し側で 404 に落とせるよう
    事前判定する（2026-08-29 レビュー是正）。
    """
    try:
        uuid.UUID(str(value or ""))
        return True
    except (ValueError, AttributeError, TypeError):
        return False


def _get_component(component_id: str) -> TheoryComponentOut | None:
    if not _is_db_uuid(component_id):
        return None
    session = _pg_session()
    try:
        row = session.execute(
            sa_text(_select_components_sql("id = CAST(:id AS uuid)")),
            {"id": component_id},
        ).fetchone()
        return _row_to_out(row) if row else None
    finally:
        session.close()


def _course_exists(course_id: str) -> bool:
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("SELECT 1 FROM learning_courses WHERE id = :course_id LIMIT 1"),
            {"course_id": course_id},
        ).fetchone()
        return row is not None
    finally:
        session.close()


def _system_admin_course_data(course_id: str) -> dict | None:
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("SELECT data FROM learning_courses WHERE id = :course_id LIMIT 1"),
            {"course_id": course_id},
        ).fetchone()
        if not row or not row[0]:
            return None
        return row[0] if isinstance(row[0], dict) else json.loads(row[0])
    finally:
        session.close()


def _editable_course_data(course_id: str, current_user: dict) -> dict:
    course_data = get_editable_course_data(current_user["id"], course_id)
    if not course_data and current_user.get("role") == ROLE_SYSTEM_ADMIN:
        course_data = _system_admin_course_data(course_id)
    if not course_data:
        raise HTTPException(status_code=404, detail="Course not found")
    return course_data


def _ensure_viewable(course_id: str, current_user: dict) -> None:
    if current_user.get("role") == ROLE_SYSTEM_ADMIN:
        if not _course_exists(course_id):
            raise HTTPException(status_code=404, detail="Course not found")
        return
    if not get_viewable_course_data(current_user["id"], course_id):
        raise HTTPException(status_code=404, detail="Course not found")


def _ensure_editable(course_id: str, current_user: dict) -> None:
    if current_user.get("role") == ROLE_SYSTEM_ADMIN:
        if not _course_exists(course_id):
            raise HTTPException(status_code=404, detail="Course not found")
        return
    if not get_editable_course_data(current_user["id"], course_id):
        raise HTTPException(status_code=404, detail="Course not found")


def _chunk_row(chunk_id: str) -> dict | None:
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                SELECT id, chunk_index, text, display_text, material_id, document_id,
                       page_start, page_end, smiles_dsl, variables, ancestors
                FROM chunks
                WHERE id = CAST(:chunk_id AS uuid)
                LIMIT 1
            """),
            {"chunk_id": chunk_id},
        ).fetchone()
        if not row:
            return None
        return {
            "id": str(row[0]),
            "chunk_index": row[1],
            "raw_text": row[2] or "",
            "text": row[3] or row[2] or "",
            "display_text": row[3] or row[2] or "",
            "material_id": row[4] or "",
            "document_id": str(row[5]) if row[5] else "",
            "page_start": row[6],
            "page_end": row[7],
            "smiles_dsl": row[8] or "",
            "variables": _json_value(row[9], None),
            "ancestors": _json_value(row[10], []),
            "graph_elements": [],
        }
    finally:
        session.close()


def _find_course_for_chunk(chunk: dict, current_user: dict) -> str | None:
    material_id = chunk.get("material_id")
    if not material_id:
        return None
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT id
                FROM learning_courses
                WHERE data IS NOT NULL
                  AND EXISTS (
                    SELECT 1
                    FROM jsonb_array_elements(COALESCE(data->'sources', '[]'::jsonb)) AS src
                    WHERE src->>'material_id' = :material_id
                  )
            """),
            {"material_id": material_id},
        ).fetchall()
    finally:
        session.close()
    for row in rows:
        course_id = row[0]
        try:
            _ensure_editable(course_id, current_user)
            return course_id
        except HTTPException:
            continue
    return None


def _find_viewable_course_for_chunk(chunk: dict, current_user: dict) -> str | None:
    material_id = chunk.get("material_id")
    if not material_id:
        return None
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT id
                FROM learning_courses
                WHERE data IS NOT NULL
                  AND EXISTS (
                    SELECT 1
                    FROM jsonb_array_elements(COALESCE(data->'sources', '[]'::jsonb)) AS src
                    WHERE src->>'material_id' = :material_id
                  )
            """),
            {"material_id": material_id},
        ).fetchall()
    finally:
        session.close()
    for row in rows:
        course_id = row[0]
        try:
            _ensure_viewable(course_id, current_user)
            return course_id
        except HTTPException:
            continue
    return None


def _course_chunks(course_data: dict) -> list[dict]:
    material_ids = list(dict.fromkeys(
        mid.strip() for mid in course_source_material_ids(course_data)
    ))
    if not material_ids:
        return []
    session = _pg_session()
    try:
        placeholders = ", ".join(f":mid_{i}" for i in range(len(material_ids)))
        rows = session.execute(
            sa_text(f"""
                SELECT id, chunk_index, text, display_text, material_id, document_id,
                       page_start, page_end, smiles_dsl, variables, ancestors
                FROM chunks
                WHERE material_id IN ({placeholders})
                  AND text IS NOT NULL AND text != ''
                ORDER BY material_id, chunk_index
            """),
            {f"mid_{i}": mid for i, mid in enumerate(material_ids)},
        ).fetchall()
        chunks = [{
            "id": str(row[0]),
            "chunk_index": row[1],
            "raw_text": row[2] or "",
            "text": row[3] or row[2] or "",
            "display_text": row[3] or row[2] or "",
            "material_id": row[4] or "",
            "document_id": str(row[5]) if row[5] else "",
            "page_start": row[6],
            "page_end": row[7],
            "smiles_dsl": row[8] or "",
            "variables": _json_value(row[9], None),
            "ancestors": _json_value(row[10], []),
            "graph_elements": [],
        } for row in rows]
        return enrich_chunks_with_sections(chunks)
    finally:
        session.close()


def _chunks_for_document(document_id: str) -> list[dict]:
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT id, chunk_index, text, display_text, material_id, document_id,
                       page_start, page_end, smiles_dsl, variables, ancestors
                FROM chunks
                WHERE document_id::text = :document_id OR material_id = :document_id
                ORDER BY chunk_index ASC
            """),
            {"document_id": document_id},
        ).fetchall()
        chunks = [{
            "id": str(row[0]),
            "chunk_index": row[1],
            "raw_text": row[2] or "",
            "text": row[3] or row[2] or "",
            "display_text": row[3] or row[2] or "",
            "material_id": row[4] or "",
            "document_id": str(row[5]) if row[5] else "",
            "page_start": row[6],
            "page_end": row[7],
            "smiles_dsl": row[8] or "",
            "variables": _json_value(row[9], None),
            "ancestors": _json_value(row[10], []),
            "graph_elements": [],
        } for row in rows]
        return enrich_chunks_with_sections(chunks)
    finally:
        session.close()


def _distinct_material_id_chunks(chunks: list[dict]) -> list[dict]:
    """chunks から material_id ごとに代表 chunk を1つずつ返す（Tier2 提案10: N+1 回避）。

    1ドキュメントの chunk は通常すべて同一 material_id を持つため、chunk の数だけ
    `resolve_document_access` / `_find_*_course_for_chunk` を繰り返す必要はない。
    distinct な material_id の集合だけを走査すれば十分（大半のドキュメントは1件のみ）。
    """
    seen: dict[str, dict] = {}
    for chunk in chunks:
        mid = chunk.get("material_id")
        if mid and mid not in seen:
            seen[mid] = chunk
    return list(seen.values())


def _ensure_document_viewable(document_id: str, current_user: dict) -> list[dict]:
    chunks = _chunks_for_document(document_id)
    if not chunks:
        raise HTTPException(status_code=404, detail="Document not found")
    if current_user.get("role") == ROLE_SYSTEM_ADMIN:
        return chunks
    # ドキュメント直接共有（所有者 / public / group / object_group_permissions object_type='document'）。
    # document_id は UUID か material_id のどちらでも user_can_view_document が解決する。
    if user_can_view_document(current_user["id"], document_id):
        return chunks
    # chunk 側の material_id でも判定（document_id が UUID でない経路の保険）。
    # distinct material_id 単位でのみ判定し、chunk 数ぶんの再クエリ（N+1）を避ける
    # （Tier2 提案10）。resolve_document_access は services.py の正本判定
    # （user_can_view_document と同一条件）をまとめて返す集約版。
    for chunk in _distinct_material_id_chunks(chunks):
        mid = chunk.get("material_id")
        if mid and resolve_document_access(current_user["id"], mid).can_view:
            return chunks
        course_id = _find_viewable_course_for_chunk(chunk, current_user)
        if course_id:
            return chunks
    raise HTTPException(status_code=404, detail="Document not found")


def _ensure_document_editable(document_id: str, current_user: dict) -> list[dict]:
    chunks = _chunks_for_document(document_id)
    if not chunks:
        raise HTTPException(status_code=404, detail="Document not found")
    if current_user.get("role") == ROLE_SYSTEM_ADMIN:
        return chunks
    # migration 035: ドキュメント直接共有（所有者 / editor グループ）でも編集可
    if user_can_edit_document(current_user["id"], document_id):
        return chunks
    # distinct material_id 単位でのみ判定する（Tier2 提案10, N+1 回避。理由は
    # _ensure_document_viewable のコメント参照）。
    for chunk in _distinct_material_id_chunks(chunks):
        mid = chunk.get("material_id")
        if mid and resolve_document_access(current_user["id"], mid).can_edit:
            return chunks
        course_id = _find_course_for_chunk(chunk, current_user)
        if course_id:
            _ensure_editable(course_id, current_user)
            return chunks
    raise HTTPException(status_code=404, detail="Document not found")


def _source_ref_for_chunk(chunk: dict) -> dict:
    quote = (chunk.get("raw_text") or chunk.get("text") or "").strip()
    return {
        "chunk_id": chunk["id"],
        "page_start": chunk.get("page_start"),
        "page_end": chunk.get("page_end"),
        "quote": quote[:240],
    }


def _section_id_for_chunk(chunk: dict) -> str:
    if chunk.get("section_id"):
        return str(chunk["section_id"])
    document_id = chunk.get("document_id") or chunk.get("material_id") or "document"
    heading = _detect_section_heading(chunk.get("raw_text") or chunk.get("text") or "")
    if heading:
        sec_num = re.sub(r"[^0-9A-Za-z]+", "_", heading["number"]).strip("_").lower()
        return f"{document_id}:sec_{sec_num}"
    index = int(chunk.get("chunk_index") or 0)
    return f"{document_id}:chunk_group_{max(1, (index // 4) + 1)}"


def _section_title_for_chunk(chunk: dict) -> str:
    if chunk.get("section_title"):
        return str(chunk["section_title"])
    heading = _detect_section_heading(chunk.get("raw_text") or chunk.get("text") or "")
    if heading:
        return heading["title"]
    return ""


def _extract_equation_labels(text: str) -> list[str]:
    labels = []
    for pattern in (r"\((\d+(?:\.\d+)+)\)", r"Eq(?:uation)?\.?\s*\(?(\d+(?:\.\d+)+)\)?", r"\\label\{([^}]+)\}"):
        for match in re.finditer(pattern, text or "", re.IGNORECASE):
            label = match.group(1).strip()
            if label and label not in labels:
                labels.append(label)
    return labels[:8]


def _equation_payload_from_claim(raw: dict, chunk: dict) -> dict:
    equation = raw.get("equation") if isinstance(raw.get("equation"), dict) else {}
    labels = _extract_equation_labels((chunk.get("raw_text") or chunk.get("text") or "") + "\n" + str(raw.get("text") or ""))
    if not equation and not labels:
        return {}
    label = str(equation.get("label") or (labels[0] if labels else "")).strip()
    latex = str(equation.get("latex") or raw.get("latex") or "").strip()
    symbols = equation.get("defined_symbols") if isinstance(equation.get("defined_symbols"), list) else []
    return {
        "equation_id": equation.get("equation_id") or (f"eq_{label.replace('.', '_')}" if label else ""),
        "label": label,
        "latex": latex,
        "plain_text": equation.get("plain_text") or re.sub(r"\\[A-Za-z]+", "", latex),
        "defined_symbols": [str(s) for s in symbols if str(s).strip()],
        "relation_type": equation.get("relation_type") or "",
        "from_equation": raw.get("from_equation") or equation.get("from_equation") or "",
        "to_equation": raw.get("to_equation") or equation.get("to_equation") or "",
        "transformation_type": raw.get("transformation_type") or equation.get("transformation_type") or "",
        "assumptions": raw.get("assumptions") if isinstance(raw.get("assumptions"), list) else [],
    }


def _source_scope_for_chunk(chunk: dict, level: str = "chunk") -> dict:
    chunk_id = str(chunk.get("id") or chunk.get("chunk_id") or "")
    pages = []
    for key in ("page_start", "page_end"):
        if chunk.get(key) is not None and chunk[key] not in pages:
            pages.append(chunk[key])
    return {
        "level": level,
        "document_id": str(chunk.get("document_id") or chunk.get("material_id") or ""),
        "section_id": _section_id_for_chunk(chunk),
        "section_title": _section_title_for_chunk(chunk),
        "section_level": int(chunk.get("section_level") or 0),
        "section_order": int(chunk.get("section_order") or 0),
        "chunk_id": chunk_id if level == "chunk" else "",
        "chunks": [chunk_id] if chunk_id else [],
        "pages": pages,
        "equations": _extract_equation_labels(chunk.get("raw_text") or chunk.get("text") or ""),
        "claims": [],
    }


def _normalize_source_scope(value: Any, *, document_id: str = "", chunk_id: str = "") -> dict:
    scope = _json_value(value, {})
    if not isinstance(scope, dict):
        scope = {}
    normalized = {
        "level": str(scope.get("level") or "chunk"),
        "document_id": str(scope.get("document_id") or document_id or ""),
        "section_id": str(scope.get("section_id") or ""),
        "section_title": str(scope.get("section_title") or ""),
        "section_level": int(scope.get("section_level") or 0),
        "section_order": int(scope.get("section_order") or 0),
        "chunk_id": str(scope.get("chunk_id") or chunk_id or ""),
        "chunks": [str(c) for c in (scope.get("chunks") or ([chunk_id] if chunk_id else [])) if str(c).strip()],
        "pages": [int(p) for p in (scope.get("pages") or []) if p is not None],
        "equations": [str(e) for e in (scope.get("equations") or []) if str(e).strip()],
        "claims": [str(c) for c in (scope.get("claims") or []) if str(c).strip()],
    }
    return normalized


def _row_to_claim(row: Any) -> ClaimOut:
    return ClaimOut(**{
        "claim_id": str(row[0]),
        "document_id": row[1] or "",
        "source_scope": _normalize_source_scope(row[3], document_id=row[1] or "", chunk_id=str(row[2] or "")),
        "claim_type": row[4] or "diagnostic_claim",
        "text": row[5] or "",
        "normalized_text": row[6] or "",
        "concepts": _json_value(row[7], []),
        "equation": _json_value(row[8], {}),
        "support_status": row[9] or "source_backed",
        "evidence_text": row[10] or "",
        "review_status": row[11] or "teacher_review_required",
        "created_by": str(row[12]) if row[12] else None,
        "created_at": row[13].isoformat() if row[13] else "",
        "updated_at": row[14].isoformat() if row[14] else "",
    })


def _claim_rows_for_chunk(chunk_id: str) -> list[ClaimOut]:
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT id, document_id::text AS document_id, chunk_id, source_scope, claim_type, text,
                       normalized_text, concepts, equation, support_status, evidence_text,
                       review_status, created_by, created_at, updated_at
                FROM theory_claims_live
                WHERE chunk_id = CAST(:chunk_id AS uuid)
                ORDER BY created_at ASC
            """),
            {"chunk_id": chunk_id},
        ).fetchall()
        return [_row_to_claim(row) for row in rows]
    finally:
        session.close()


def _claim_rows_for_document(document_id: str) -> list[ClaimOut]:
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT id, document_id::text AS document_id, chunk_id, source_scope, claim_type, text,
                       normalized_text, concepts, equation, support_status, evidence_text,
                       review_status, created_by, created_at, updated_at
                FROM theory_claims_live
                WHERE document_id = :document_id
                ORDER BY created_at ASC
            """),
            {"document_id": document_id},
        ).fetchall()
        return [_row_to_claim(row) for row in rows]
    finally:
        session.close()


def _claim_rows_for_section(document_id: str, section_id: str) -> list[ClaimOut]:
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT id, document_id::text AS document_id, chunk_id, source_scope, claim_type, text,
                       normalized_text, concepts, equation, support_status, evidence_text,
                       review_status, created_by, created_at, updated_at
                FROM theory_claims_live
                WHERE document_id = :document_id
                  AND source_scope->>'section_id' = :section_id
                ORDER BY created_at ASC
            """),
            {"document_id": document_id, "section_id": section_id},
        ).fetchall()
        return [_row_to_claim(row) for row in rows]
    finally:
        session.close()


def _redact_for_log(value: str, limit: int = 700) -> str:
    text = re.sub(r"\s+", " ", value or "").strip()
    return text[:limit] + ("..." if len(text) > limit else "")


def _strip_nul(value: Any) -> Any:
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, list):
        return [_strip_nul(item) for item in value]
    if isinstance(value, dict):
        return {str(_strip_nul(key)): _strip_nul(val) for key, val in value.items()}
    return value


def _clean_pg_text(value: Any, default: str = "") -> str:
    return str(value if value is not None else default).replace("\x00", "")


def _json_dumps_pg_safe(value: Any, default: Any) -> str:
    cleaned = _strip_nul(value if value is not None else default)
    dumped = json.dumps(cleaned, ensure_ascii=False)
    return dumped.replace("\\u0000", "")


def _contains_nul(value: Any) -> bool:
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, list):
        return any(_contains_nul(item) for item in value)
    if isinstance(value, dict):
        return any(_contains_nul(k) or _contains_nul(v) for k, v in value.items())
    return False


def _nul_fields(payload: dict) -> list[str]:
    return [key for key, value in payload.items() if _contains_nul(value)]


def _llm_response_debug(raw: str, parsed: dict | None = None) -> dict[str, Any]:
    parsed = parsed if isinstance(parsed, dict) else {}
    return {
        "raw_chars": len(raw or ""),
        "raw_preview": _redact_for_log(raw or ""),
        "parsed_keys": sorted(parsed.keys())[:12],
        "claims_type": type(parsed.get("claims")).__name__ if "claims" in parsed else "missing",
        "components_type": type(parsed.get("components")).__name__ if "components" in parsed else "missing",
    }


def _detect_section_heading(text: str) -> dict[str, str] | None:
    heading = detect_section_heading(text)
    return dict(heading) if heading else None


def _classify_chunk_role(chunk: dict) -> str:
    text = (chunk.get("raw_text") or chunk.get("text") or "").strip()
    lower = text.lower()
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    first_lines = "\n".join(lines[:12]).lower()
    if not text:
        return "unknown"
    if re.search(r"^\s*(references|bibliography)\s*$", text, re.IGNORECASE | re.MULTILINE):
        return "references"
    if re.search(r"^\s*(acknowledg(e)?ments?)\s*$", text, re.IGNORECASE | re.MULTILINE):
        return "acknowledgement"
    if any(token in first_lines for token in (
        "published for sissa", "received:", "accepted:", "published:", "springer",
        "arxiv:", "doi:", "journal of high energy physics", "jhep",
    )):
        return "front_matter"
    if len(lines) <= 8 and any(token in lower for token in ("received:", "published", "doi", "copyright", "open access")):
        return "metadata"
    if "abstract" in first_lines[:160]:
        return "abstract"
    if any(token in text for token in ("\\begin{equation}", "\\[", "$$")):
        return "equation_block"
    return "body"


def _is_low_value_claim_text(text: str) -> bool:
    lower = (text or "").strip().lower()
    if not lower:
        return True
    if len(lower) < 24:
        return True
    bad_patterns = [
        r"^jhep\d+",
        r"^published for",
        r"^springer$",
        r"^received:",
        r"^accepted:",
        r"^published:",
        r"^doi:",
        r"^arxiv:",
        r"^references$",
        r"^bibliography$",
    ]
    return any(re.search(pattern, lower) for pattern in bad_patterns)


def _document_cartridge_id(document_id: str) -> str:
    """document の分野（採用 run の ``cartridge_id``）。未解析・分野中立・不明は ``""``。

    提案 C2: 概念正規化はこの分野に**係留**する。空文字を返した場合、
    ``normalize_concepts`` は分野語彙を読まず（既定カートリッジへ縮退させない）
    元の名前をそのまま残す。

    run の選び方は成果物参照と同一（adopted。知識構造の見直し 2026-09-12 C-8）。
    """
    doc_id = str(document_id or "").strip()
    if not doc_id:
        return ""
    try:
        return document_run_cartridge_id(doc_id)
    except Exception:  # noqa: BLE001 — fail-soft（正規化しないだけ）
        logger.warning("failed to resolve cartridge for document=%s", doc_id, exc_info=True)
        return ""


def _concept_normalization_context(document_id: str) -> tuple[str, dict[str, str]]:
    """``(cartridge_id, {教員が確定した別名: 正規形})`` を返す。

    第2の別名供給源は VA層 ``atlas_anchor_aliases``（教員が UI で確定した骨格別名。
    出所は ``normalization_source="teacher_alias"`` として区別される）。分野が
    分からないときは照会もしない（``("", {})``）。DB が読めない場合は別名なしに
    縮退する（正規化そのものは止めない）。
    """
    cartridge_id = _document_cartridge_id(document_id)
    if not cartridge_id:
        return "", {}
    session = _pg_session()
    try:
        aliases = atlas_vectors_builder.teacher_alias_canonical_map(session, cartridge_id)
    except Exception:  # noqa: BLE001 — fail-soft
        logger.warning(
            "failed to load teacher aliases for domain=%s", cartridge_id, exc_info=True,
        )
        aliases = {}
    finally:
        session.close()
    return cartridge_id, aliases


def _normalize_claim_payload(
    raw: dict,
    chunk: dict,
    strict: bool = True,
    *,
    cartridge_id: str | None = None,
    teacher_aliases: dict | None = None,
) -> dict | None:
    if not isinstance(raw, dict):
        raise ValueError("claim item must be an object")
    # evidence_text は不要フィールド化 (#257)。
    # source_evidence_ids / source_scope を source-backed 判定の正規参照とする。
    required = ("claim_type", "text", "support_status")
    missing = [field for field in required if raw.get(field) in (None, "")]
    if strict and missing:
        raise ValueError(f"claim missing required fields: {', '.join(missing)}")
    claim_type = str(raw.get("claim_type") or "").strip()
    if claim_type not in _CLAIM_TYPES:
        raise ValueError(f"invalid claim_type: {claim_type}")
    text = _clean_pg_text(raw.get("text") or raw.get("normalized_text") or "").strip()
    if _is_low_value_claim_text(text):
        return None
    # evidence_text はオプション。空文字は許容する (#257)。
    evidence = _clean_pg_text(raw.get("evidence_text") or "").strip()
    support_status = str(raw.get("support_status") or "").strip()
    if support_status not in _SUPPORT_STATUS_VALUES:
        raise ValueError(f"invalid support_status: {support_status}")
    # source_backed だが evidence_text も source_evidence_ids も両方空の場合は警告 (#257)
    source_evidence_ids = [str(i) for i in (raw.get("source_evidence_ids") or []) if i]
    if support_status == "source_backed" and not evidence and not source_evidence_ids:
        logger.warning(
            "source_backed claim has neither evidence_text nor source_evidence_ids: %.60s", text
        )
    review_status = str(raw.get("review_status") or "teacher_review_required").strip()
    if review_status not in ("teacher_review_required", "needs_revision", "rejected"):
        review_status = "teacher_review_required"
    concepts = raw.get("concepts") if isinstance(raw.get("concepts"), list) else []
    normalized_concepts = []
    for concept in concepts[:8]:
        if not isinstance(concept, dict):
            continue
        name = _clean_pg_text(concept.get("name") or "").strip()
        if not name:
            continue
        normalized_concepts.append({
            "name": name,
            "concept_type": str(concept.get("concept_type") or "Concept").strip() or "Concept",
        })
    if not normalized_concepts and not strict:
        normalized_concepts = _fallback_concepts(text)
    # 提案 C2: 分野に係留した正規化（cartridge_id が空なら raw のまま・置換しない）。
    normalized_concepts = normalize_concepts(
        normalized_concepts, cartridge_id, teacher_aliases=teacher_aliases,
    )
    equation = _equation_payload_from_claim(raw, chunk)
    if claim_type.startswith("equation_") and not equation:
        raise ValueError("equation claim missing equation payload")
    scope = _source_scope_for_chunk(chunk, "chunk")
    if isinstance(raw.get("source_scope"), dict):
        scope.update({k: v for k, v in raw["source_scope"].items() if v not in (None, "", [])})
    return _strip_nul({
        "claim_type": claim_type,
        "text": text[:1200],
        "normalized_text": _clean_pg_text(raw.get("normalized_text") or text).strip()[:1200],
        "concepts": normalized_concepts,
        "equation": equation,
        "support_status": support_status,
        "evidence_text": evidence[:500],
        "review_status": review_status or "teacher_review_required",
        "source_scope": scope,
    })


def _fallback_concepts(text: str) -> list[dict]:
    candidates = []
    patterns = [
        (r"heavy quark limit", "Approximation"),
        (r"zero[- ]recoil limit", "Approximation"),
        (r"sum rule", "Relation"),
        (r"form factor[s]?", "UncertaintySource"),
        (r"uncertaint(?:y|ies)", "Uncertainty"),
        (r"correction[s]?", "CorrectionSource"),
        (r"R[Λ\\A-Za-z0-9*_]+", "Observable"),
    ]
    for pattern, concept_type in patterns:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            name = match.group(0)
            if not any(c["name"].lower() == name.lower() for c in candidates):
                candidates.append({"name": name, "concept_type": concept_type})
    return candidates[:6]



def _insert_claim(document_id: str, chunk_id: str, payload: dict, user_id: str) -> ClaimOut:
    if payload.get("claim_type") not in _CLAIM_TYPES:
        raise HTTPException(status_code=422, detail="Invalid claim_type")
    nul_fields = _nul_fields(payload)
    if nul_fields:
        logger.warning(
            "NUL characters detected in claim payload before insert: fields=%s document_id=%s chunk_id=%s",
            nul_fields,
            _clean_pg_text(document_id),
            chunk_id,
        )
    session = _pg_session()
    try:
        params = {
            "document_id": _clean_pg_text(document_id),
            "chunk_id": chunk_id,
            "source_scope": _json_dumps_pg_safe(payload.get("source_scope"), {}),
            "claim_type": _clean_pg_text(payload.get("claim_type") or "diagnostic_claim"),
            "text": _clean_pg_text(payload.get("text")),
            "normalized_text": _clean_pg_text(payload.get("normalized_text") or payload.get("text")),
            "concepts": _json_dumps_pg_safe(payload.get("concepts"), []),
            "equation": _json_dumps_pg_safe(payload.get("equation"), {}),
            "support_status": _clean_pg_text(payload.get("support_status") or "source_backed"),
            "evidence_text": _clean_pg_text(payload.get("evidence_text")),
            "review_status": _clean_pg_text(payload.get("review_status") or "teacher_review_required"),
            "created_by": user_id or None,
        }
        row = session.execute(
            sa_text("""
                INSERT INTO theory_claims (
                    document_id, chunk_id, source_scope, claim_type, text, normalized_text,
                    concepts, equation, support_status, evidence_text, review_status, created_by
                )
                VALUES (
                    CAST(NULLIF(:document_id, '') AS uuid), CAST(:chunk_id AS uuid), CAST(:source_scope AS jsonb),
                    :claim_type, :text, :normalized_text, CAST(:concepts AS jsonb),
                    CAST(:equation AS jsonb), :support_status, :evidence_text, :review_status, CAST(:created_by AS uuid)
                )
                RETURNING id, document_id::text, chunk_id, source_scope, claim_type, text,
                          normalized_text, concepts, equation, support_status, evidence_text,
                          review_status, created_by, created_at, updated_at
            """),
            params,
        ).fetchone()
        session.commit()
        return _row_to_claim(row)
    except HTTPException:
        raise
    except Exception:
        session.rollback()
        logger.exception("Failed to insert claim")
        raise HTTPException(status_code=500, detail="Failed to create claim")
    finally:
        session.close()


def _record_review_event(entity_type: str, entity_id: str, old_status: str, new_status: str, user_id: str | None, metadata: dict | None = None) -> None:
    """theory_review_events への監査記録（実体は services.record_review_event, 提案7）。"""
    record_review_event(entity_type, entity_id, old_status, new_status, user_id, metadata)


def _propagate_rejected_claim(claim_id: str) -> None:
    session = _pg_session()
    try:
        session.execute(
            sa_text("""
                UPDATE theory_components
                SET review_status = CASE WHEN review_status = 'teacher_approved' THEN 'needs_revision' ELSE review_status END,
                    validation_warnings = validation_warnings || CAST(:warning AS jsonb),
                    updated_at = now()
                WHERE evidence_claims ? :claim_id
            """),
            {"claim_id": claim_id, "warning": json.dumps([{"severity": "warning", "code": "rejected_evidence_claim", "message": "A supporting Claim was rejected; this Component needs review.", "claim_id": claim_id}], ensure_ascii=False)},
        )
        rows = session.execute(sa_text("SELECT id, graph_json FROM theory_component_graphs")).fetchall()
        for row in rows:
            graph = _json_value(row[1], {})
            changed = False
            for edge in graph.get("edges", []) if isinstance(graph, dict) else []:
                evidence = edge.get("evidence") or {}
                evidence_claims = list(evidence.get("source_claims") or []) + list(evidence.get("target_claims") or [])
                if claim_id in evidence_claims:
                    edge["review_status"] = "needs_revision"
                    changed = True
            if changed:
                session.execute(
                    sa_text("UPDATE theory_component_graphs SET graph_json = CAST(:graph AS jsonb), validation_results = CAST(:validation AS jsonb), updated_at = now() WHERE id = CAST(:id AS uuid)"),
                    {"id": str(row[0]), "graph": json.dumps(graph, ensure_ascii=False), "validation": json.dumps(graph.get("validation_results") or [], ensure_ascii=False)},
                )
        session.commit()
    except Exception:
        session.rollback()
        logger.warning("Failed to propagate rejected claim %s", claim_id, exc_info=True)
    finally:
        session.close()


def _propagate_rejected_component(component_id: str) -> None:
    session = _pg_session()
    try:
        rows = session.execute(sa_text("SELECT id, graph_json FROM theory_component_graphs")).fetchall()
        for row in rows:
            graph = _json_value(row[1], {})
            changed = False
            for edge in graph.get("edges", []) if isinstance(graph, dict) else []:
                if component_id in (edge.get("source_component_id"), edge.get("target_component_id")):
                    edge["review_status"] = "needs_revision"
                    edge["disabled"] = True
                    changed = True
            if changed:
                session.execute(
                    sa_text("UPDATE theory_component_graphs SET graph_json = CAST(:graph AS jsonb), validation_results = CAST(:validation AS jsonb), updated_at = now() WHERE id = CAST(:id AS uuid)"),
                    {"id": str(row[0]), "graph": json.dumps(graph, ensure_ascii=False), "validation": json.dumps(graph.get("validation_results") or [], ensure_ascii=False)},
                )
        session.commit()
    except Exception:
        session.rollback()
        logger.warning("Failed to propagate rejected component %s", component_id, exc_info=True)
    finally:
        session.close()


def _refs_present(
    item: dict,
    *,
    reconstructed_equation_ids: frozenset[str] = frozenset(),
) -> bool:
    """項目（dict 形）に「論文まで辿れる参照」があるか。

    :func:`_item_source_present`（TheoryComponentOut 形）と**同じ読み**にする — PUT
    経路（``_validate_for_review``）と approve 経路（``_component_approval_problems``）で
    出典の綴りの扱いが違うと、どちらかからだけ承認できる非対称が復活する
    （2026-09-19 レビュー R-3）。``equation_ids`` は復元由来の式（``reconstructed_
    equation_ids``）しか指していなければ出典に数えない — 復元式は論文の引用ではない。
    """
    refs = item.get("source_refs")
    if isinstance(refs, list) and any(isinstance(ref, dict) and ref.get("chunk_id") for ref in refs):
        return True
    if item.get("evidence_claims") or item.get("claim_ids"):
        return True
    return _has_extracted_equation_source(item.get("equation_ids"), reconstructed_equation_ids)


def _has_extracted_equation_source(
    equation_ids: object,
    reconstructed_equation_ids: frozenset[str],
) -> bool:
    """``equation_ids`` のうち、復元由来ではない式が1つでもあるか。"""
    if not isinstance(equation_ids, (list, tuple)):
        return False
    for eq_id in equation_ids:
        text = str(eq_id or "").strip()
        if text and text not in reconstructed_equation_ids:
            return True
    return False


def _reconstructed_equation_ids_for_document(document_id: str | None) -> frozenset[str]:
    """採用 run の ``equation_semantics`` artifact から、復元由来の式 ID 集合を引く。

    復元由来 = ``confidence_policy.must_not_treat_as_source_extracted`` が真の式
    （PDF 由来で AI が文脈から復元した LaTeX）。承認可能性の判定で ``equation_ids``
    だけを出典に持つ項目を「論文まで辿れる」と数えないために使う。読み取りのみ・
    取れなければ空集合（＝従来どおり全ての式を出典に数える fail-soft ではなく、
    復元判定ができないだけ。列は書き換えない）。
    """
    doc_id = str(document_id or "").strip()
    if not doc_id:
        return frozenset()
    try:
        artifacts = document_run_artifacts(doc_id)
    except Exception:
        logger.debug("approval gate: equation_semantics artifact unavailable", exc_info=True)
        return frozenset()
    payload = artifacts.get("equation_semantics") if isinstance(artifacts, dict) else None
    records = payload.get("equations") if isinstance(payload, dict) else None
    out: set[str] = set()
    for record in records or []:
        if not isinstance(record, dict):
            continue
        policy = record.get("confidence_policy")
        if isinstance(policy, dict) and policy.get("must_not_treat_as_source_extracted"):
            eq_id = str(record.get("equation_id") or "").strip()
            if eq_id:
                out.add(eq_id)
    return frozenset(out)


def _payload_backing_claim_ids(payload: dict) -> list[str]:
    """dict 形 payload の根拠 claim id（:func:`_component_backing_claim_ids` の dict 版）。"""
    ids: list[str] = list(payload.get("evidence_claims") or [])
    for field_name in ("inputs", "outputs", "preconditions", "constraints", "invalid_conditions"):
        for item in payload.get(field_name) or []:
            if not isinstance(item, dict):
                continue
            ids.extend(item.get("evidence_claims") or [])
            ids.extend(item.get("claim_ids") or [])
    return sorted({str(i).strip() for i in ids if str(i or "").strip()})


def _payload_document_id(payload: dict) -> str:
    scope = payload.get("source_scope")
    if isinstance(scope, dict):
        return str(scope.get("document_id") or "").strip()
    return str(getattr(scope, "document_id", "") or "").strip()


def _validation_warnings(
    payload: dict,
    *,
    reconstructed_equation_ids: frozenset[str] = frozenset(),
    derived_source_chunk_ids: list[str] | None = None,
) -> list[dict]:
    """非 blocking も含む警告一覧（承認時の blocking 判定は ``_validate_for_review``）。

    ``derived_source_chunk_ids`` は ``source_chunks`` が空のときに根拠 claim から引いた
    出典チャンク（approve 経路の ``_component_derived_source_chunk_ids`` と同じ読み）。
    """
    warnings: list[dict] = []
    if not payload.get("source_chunks") and not derived_source_chunk_ids:
        warnings.append({"field": "source_chunks", "message": "コンポーネント全体の出典チャンクがありません。"})
    if not payload.get("inputs"):
        warnings.append({"field": "inputs", "message": "入力が未設定です。"})
    if not payload.get("outputs"):
        warnings.append({"field": "outputs", "message": "出力が未設定です。"})
    for field in ("inputs", "outputs", "preconditions", "constraints", "invalid_conditions"):
        for idx, item in enumerate(payload.get(field) or []):
            if not isinstance(item, dict):
                continue
            if item.get("needs_source") or not _refs_present(
                item, reconstructed_equation_ids=reconstructed_equation_ids
            ):
                warnings.append({
                    "field": f"{field}.{idx}",
                    "message": f"{item.get('label') or field} には出典がありません。",
                })
    return warnings


def _validate_for_review(payload: dict) -> None:
    """PUT 承認経路の blocking 判定。approve 経路 ``_component_approval_problems`` と同じ読み。

    出典の綴り（``claim_ids`` / ``equation_ids``）・根拠 claim からの出典チャンク導出・
    復元式の除外を**両経路で揃える**（R-3）。弁そのものは緩めない。
    """
    reconstructed = _reconstructed_equation_ids_for_document(_payload_document_id(payload))
    derived: list[str] | None = None
    if not payload.get("source_chunks"):
        derived = _derived_source_chunk_ids_for_claims(_payload_backing_claim_ids(payload))
    warnings = _validation_warnings(
        payload,
        reconstructed_equation_ids=reconstructed,
        derived_source_chunk_ids=derived,
    )
    blocking = [w for w in warnings if w["field"] in ("source_chunks", "inputs", "outputs") or "." in w["field"]]
    if not str(payload.get("name") or "").strip():
        blocking.append({"field": "name", "message": "名前が空です。"})
    if blocking:
        raise HTTPException(status_code=422, detail=blocking)


def _normalize_payload(body: TheoryComponentUpsertRequest, chunk: dict | None = None) -> dict:
    payload = _dump_model(body)
    component_type = str(payload.get("component_type") or "theory").strip()
    payload["component_type_text"] = component_type
    payload["component_type"] = component_type if component_type in _LEGACY_COMPONENT_TYPES else "theory"
    if chunk and not payload.get("source_chunks"):
        payload["source_chunks"] = [_source_ref_for_chunk(chunk)]
    if chunk and not payload.get("source_scope"):
        payload["source_scope"] = _source_scope_for_chunk(chunk, "chunk")
    for field in ("source_chunks", "inputs", "outputs", "preconditions", "constraints", "invalid_conditions", "dependencies"):
        payload[field] = payload.get(field) or []
    payload["cautions"] = payload.get("cautions") or []
    payload["evidence_claims"] = payload.get("evidence_claims") or []
    payload["connectors"] = payload.get("connectors") or {
        "requires_before_use": [],
        "can_accept": [],
        "can_output_to": [],
        "may_conflict_with": [],
    }
    payload["internal_flow"] = payload.get("internal_flow") or []
    payload["duplicate_candidates"] = payload.get("duplicate_candidates") or []
    payload["maturity_level"] = payload.get("maturity_level") or "paper_claim"
    payload["maturity_source"] = payload.get("maturity_source") or "llm_proposed"
    if payload.get("status") == "teacher_reviewed":
        payload["review_status"] = "teacher_approved"
        payload["maturity_source"] = "teacher_reviewed"
    elif payload.get("status") == "rejected":
        payload["review_status"] = "rejected"
    else:
        payload["review_status"] = payload.get("review_status") or "teacher_review_required"
    payload["blackbox_policy"] = payload.get("blackbox_policy") or {
        "default_level": "summary",
        "expand_if_unlearned": True,
        "requires_source_display": True,
    }
    # 是正 F6（2026-09-10、六つのレンズ §4 第1波 #5）: 承認時に警告を空配列で
    # 消していた（`payload["validation_warnings"] = []`）。承認可能性の判定
    # （`_validate_for_review`）は blocking な警告を 422 で止めるので、通過後に
    # 残るのは非 blocking な解析時メモだけであり、それを消すと「何を見て承認したか」
    # を後から再構成できない（vision §4 改訂原則1 / 原則3 = 情報を落とさない）。
    # 消去はやめ、承認後もそのまま**退避**する（ノードの
    # `review_reasons_at_analysis` と同じ流儀。表示は読み時に「解析時点のメモ」と
    # 宣言する。承認自体は止めない）。
    payload["validation_warnings"] = _validation_warnings(payload)
    if payload.get("status") == "teacher_reviewed":
        _validate_for_review(payload)
    elif payload.get("status") not in ("candidate", "draft", "rejected"):
        raise HTTPException(status_code=422, detail="Invalid status")
    return payload


def _component_terms_for_duplicate(payload: dict) -> set[str]:
    terms = {normalize_key(payload.get("name") or "")}
    for field in ("inputs", "outputs", "preconditions", "dependencies", "cautions", "invalid_conditions"):
        for item in payload.get(field) or []:
            if isinstance(item, dict):
                terms.add(normalize_key(item.get("name") or item.get("label") or item.get("condition") or ""))
    return {term for term in terms if len(term) >= 4}


def _duplicate_candidates_for_component(course_id: str, payload: dict, exclude_component_id: str | None = None) -> list[dict]:
    candidate_terms = _component_terms_for_duplicate(payload)
    if not candidate_terms:
        return []
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text(_select_components_sql("course_id = :course_id")),
            {"course_id": course_id},
        ).fetchall()
    finally:
        session.close()
    candidates = []
    for row in rows:
        existing = _row_to_out(row)
        if exclude_component_id and existing.id == exclude_component_id:
            continue
        existing_payload = _dump_model(existing)
        existing_terms = _component_terms_for_duplicate(existing_payload)
        overlap = candidate_terms & existing_terms
        if not overlap:
            continue
        reasons = [f"shared normalized term: {term}" for term in sorted(overlap)[:3]]
        if normalize_key(existing.component_type) == normalize_key(payload.get("component_type_text") or payload.get("component_type")):
            reasons.append(f"same component_type: {existing.component_type}")
        score = min(0.95, 0.45 + (len(overlap) / max(1, len(candidate_terms | existing_terms))) + (0.15 if len(reasons) > len(overlap) else 0))
        if score >= 0.5:
            candidates.append({
                "possible_duplicate_of": existing.id,
                "score": round(score, 2),
                "reasons": reasons,
                "review_status": "teacher_review_required",
            })
    return sorted(candidates, key=lambda item: item["score"], reverse=True)[:5]


def _raw_items_with_chunk_refs(items: Any, chunk: dict) -> list[dict]:
    if not isinstance(items, list):
        return []
    normalized: list[dict] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        copied = dict(item)
        refs = copied.get("source_refs") if isinstance(copied.get("source_refs"), list) else []
        fixed_refs = []
        for ref in refs:
            if not isinstance(ref, dict):
                continue
            fixed = dict(ref)
            fixed.setdefault("chunk_id", chunk["id"])
            fixed.setdefault("page_start", chunk.get("page_start"))
            fixed.setdefault("page_end", chunk.get("page_end"))
            fixed_refs.append(fixed)
        copied["source_refs"] = fixed_refs
        normalized.append(copied)
    return normalized


def _raw_component_to_request(raw: dict, chunk: dict) -> TheoryComponentUpsertRequest:
    component_type = str(raw.get("component_type") or "theory").strip()
    source_chunks = raw.get("source_chunks") if isinstance(raw.get("source_chunks"), list) else []
    fixed_source_chunks = []
    for ref in source_chunks:
        if not isinstance(ref, dict):
            continue
        fixed = dict(ref)
        fixed.setdefault("chunk_id", chunk["id"])
        fixed.setdefault("page_start", chunk.get("page_start"))
        fixed.setdefault("page_end", chunk.get("page_end"))
        fixed_source_chunks.append(fixed)
    return TheoryComponentUpsertRequest(**{
        "name": str(raw.get("name") or "").strip(),
        "component_type": component_type,
        "summary": raw.get("summary") or "",
        "status": "candidate",
        "source_scope": _source_scope_for_chunk(chunk, "chunk"),
        "evidence_claims": raw.get("evidence_claims") if isinstance(raw.get("evidence_claims"), list) else [],
        "maturity_level": raw.get("maturity_level") or "paper_claim",
        "maturity_source": raw.get("maturity_source") or "llm_proposed",
        "review_status": raw.get("review_status") or "teacher_review_required",
        "source_chunks": fixed_source_chunks or [_source_ref_for_chunk(chunk)],
        "inputs": _raw_items_with_chunk_refs(raw.get("inputs"), chunk),
        "outputs": _raw_items_with_chunk_refs(raw.get("outputs"), chunk),
        "preconditions": _raw_items_with_chunk_refs(raw.get("preconditions"), chunk),
        "cautions": _raw_items_with_chunk_refs(raw.get("cautions"), chunk),
        "constraints": _raw_items_with_chunk_refs(raw.get("constraints"), chunk),
        "invalid_conditions": _raw_items_with_chunk_refs(raw.get("invalid_conditions"), chunk),
        "dependencies": _raw_items_with_chunk_refs(raw.get("dependencies"), chunk),
        "connectors": raw.get("connectors") if isinstance(raw.get("connectors"), dict) else {},
        "internal_flow": _normalize_internal_flow(raw.get("internal_flow")),
        "blackbox_policy": raw.get("blackbox_policy") or {"default_level": "summary", "expand_if_unlearned": True},
    })


def _preserve_structural_io(
    components: list[dict],
    structural_components: list[dict],
) -> list[dict]:
    """Force LLM-enriched candidates to keep DSL-derived inputs and outputs."""
    structural_by_name = {
        str(component.get("name") or ""): component
        for component in structural_components
        if isinstance(component, dict)
    }
    preserved = []
    for component in components:
        if not isinstance(component, dict):
            continue
        structural = structural_by_name.get(str(component.get("name") or ""))
        if structural:
            component = dict(component)
            component["inputs"] = structural.get("inputs") or []
            component["outputs"] = structural.get("outputs") or []
        preserved.append(component)
    return preserved


def _insert_component(course_id: str, primary_chunk_id: str | None, payload: dict, user_id: str) -> TheoryComponentOut:
    payload["duplicate_candidates"] = payload.get("duplicate_candidates") or _duplicate_candidates_for_component(course_id, payload)
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                INSERT INTO theory_components (
                    course_id, primary_chunk_id, name, component_type, summary, status,
                    source_chunks, inputs, outputs, preconditions, constraints,
                    invalid_conditions, dependencies, blackbox_policy, validation_warnings,
                    teacher_notes, source_scope, evidence_claims, maturity_level, maturity_source,
                    review_status, cautions, connectors, component_type_text, internal_flow, duplicate_candidates, created_by
                )
                VALUES (
                    :course_id, CAST(:primary_chunk_id AS uuid), :name, :component_type, :summary, :status,
                    CAST(:source_chunks AS jsonb), CAST(:inputs AS jsonb), CAST(:outputs AS jsonb),
                    CAST(:preconditions AS jsonb), CAST(:constraints AS jsonb),
                    CAST(:invalid_conditions AS jsonb), CAST(:dependencies AS jsonb),
                    CAST(:blackbox_policy AS jsonb), CAST(:validation_warnings AS jsonb),
                    :teacher_notes, CAST(:source_scope AS jsonb), CAST(:evidence_claims AS jsonb),
                    :maturity_level, :maturity_source, :review_status, CAST(:cautions AS jsonb),
                    CAST(:connectors AS jsonb), :component_type_text, CAST(:internal_flow AS jsonb),
                    CAST(:duplicate_candidates AS jsonb),
                    CAST(:created_by AS uuid)
                )
                RETURNING id
            """),
            {
                "course_id": course_id,
                "primary_chunk_id": primary_chunk_id,
                "name": payload["name"],
                "component_type": payload.get("component_type") or "theory",
                "summary": payload.get("summary") or "",
                "status": payload.get("status") or "candidate",
                "source_chunks": json.dumps(payload.get("source_chunks") or [], ensure_ascii=False),
                "inputs": json.dumps(payload.get("inputs") or [], ensure_ascii=False),
                "outputs": json.dumps(payload.get("outputs") or [], ensure_ascii=False),
                "preconditions": json.dumps(payload.get("preconditions") or [], ensure_ascii=False),
                "constraints": json.dumps(payload.get("constraints") or [], ensure_ascii=False),
                "invalid_conditions": json.dumps(payload.get("invalid_conditions") or [], ensure_ascii=False),
                "dependencies": json.dumps(payload.get("dependencies") or [], ensure_ascii=False),
                "blackbox_policy": json.dumps(payload.get("blackbox_policy") or {}, ensure_ascii=False),
                "validation_warnings": json.dumps(payload.get("validation_warnings") or [], ensure_ascii=False),
                "teacher_notes": payload.get("teacher_notes") or "",
                "source_scope": json.dumps(payload.get("source_scope") or {}, ensure_ascii=False),
                "evidence_claims": json.dumps(payload.get("evidence_claims") or [], ensure_ascii=False),
                "maturity_level": payload.get("maturity_level") or "paper_claim",
                "maturity_source": payload.get("maturity_source") or "llm_proposed",
                "review_status": payload.get("review_status") or "teacher_review_required",
                "cautions": json.dumps(payload.get("cautions") or [], ensure_ascii=False),
                "connectors": json.dumps(payload.get("connectors") or {}, ensure_ascii=False),
                "component_type_text": payload.get("component_type_text") or payload.get("component_type") or "",
                "internal_flow": json.dumps(payload.get("internal_flow") or [], ensure_ascii=False),
                "duplicate_candidates": json.dumps(payload.get("duplicate_candidates") or [], ensure_ascii=False),
                "created_by": user_id,
            },
        ).fetchone()
        session.commit()
        return _get_component(str(row[0]))
    except HTTPException:
        raise
    except Exception:
        session.rollback()
        logger.exception("Failed to insert theory component")
        raise HTTPException(status_code=500, detail="Failed to create theory component")
    finally:
        session.close()


def _update_component(component_id: str, payload: dict) -> TheoryComponentOut:
    existing_component = _get_component(component_id)
    payload["duplicate_candidates"] = payload.get("duplicate_candidates") or _duplicate_candidates_for_component(
        payload.get("course_id") or (existing_component.course_id if existing_component else ""),
        payload,
        exclude_component_id=component_id,
    )
    session = _pg_session()
    try:
        session.execute(
            sa_text("""
                UPDATE theory_components
                SET name = :name,
                    component_type = :component_type,
                    summary = :summary,
                    status = :status,
                    source_chunks = CAST(:source_chunks AS jsonb),
                    inputs = CAST(:inputs AS jsonb),
                    outputs = CAST(:outputs AS jsonb),
                    preconditions = CAST(:preconditions AS jsonb),
                    constraints = CAST(:constraints AS jsonb),
                    invalid_conditions = CAST(:invalid_conditions AS jsonb),
                    dependencies = CAST(:dependencies AS jsonb),
                    blackbox_policy = CAST(:blackbox_policy AS jsonb),
                    validation_warnings = CAST(:validation_warnings AS jsonb),
                    teacher_notes = :teacher_notes,
                    source_scope = CAST(:source_scope AS jsonb),
                    evidence_claims = CAST(:evidence_claims AS jsonb),
                    maturity_level = :maturity_level,
                    maturity_source = :maturity_source,
                    review_status = :review_status,
                    cautions = CAST(:cautions AS jsonb),
                    connectors = CAST(:connectors AS jsonb),
                    component_type_text = :component_type_text,
                    internal_flow = CAST(:internal_flow AS jsonb),
                    duplicate_candidates = CAST(:duplicate_candidates AS jsonb),
                    updated_at = now()
                WHERE id = CAST(:id AS uuid)
            """),
            {
                "id": component_id,
                "name": payload["name"],
                "component_type": payload.get("component_type") or "theory",
                "summary": payload.get("summary") or "",
                "status": payload.get("status") or "candidate",
                "source_chunks": json.dumps(payload.get("source_chunks") or [], ensure_ascii=False),
                "inputs": json.dumps(payload.get("inputs") or [], ensure_ascii=False),
                "outputs": json.dumps(payload.get("outputs") or [], ensure_ascii=False),
                "preconditions": json.dumps(payload.get("preconditions") or [], ensure_ascii=False),
                "constraints": json.dumps(payload.get("constraints") or [], ensure_ascii=False),
                "invalid_conditions": json.dumps(payload.get("invalid_conditions") or [], ensure_ascii=False),
                "dependencies": json.dumps(payload.get("dependencies") or [], ensure_ascii=False),
                "blackbox_policy": json.dumps(payload.get("blackbox_policy") or {}, ensure_ascii=False),
                "validation_warnings": json.dumps(payload.get("validation_warnings") or [], ensure_ascii=False),
                "teacher_notes": payload.get("teacher_notes") or "",
                "source_scope": json.dumps(payload.get("source_scope") or {}, ensure_ascii=False),
                "evidence_claims": json.dumps(payload.get("evidence_claims") or [], ensure_ascii=False),
                "maturity_level": payload.get("maturity_level") or "paper_claim",
                "maturity_source": payload.get("maturity_source") or "llm_proposed",
                "review_status": payload.get("review_status") or "teacher_review_required",
                "cautions": json.dumps(payload.get("cautions") or [], ensure_ascii=False),
                "connectors": json.dumps(payload.get("connectors") or {}, ensure_ascii=False),
                "component_type_text": payload.get("component_type_text") or payload.get("component_type") or "",
                "internal_flow": json.dumps(payload.get("internal_flow") or [], ensure_ascii=False),
                "duplicate_candidates": json.dumps(payload.get("duplicate_candidates") or [], ensure_ascii=False),
            },
        )
        session.commit()
        updated = _get_component(component_id)
        if existing_component and updated and existing_component.review_status != updated.review_status:
            _record_review_event(AUDIT_ENTITY_COMPONENT, component_id, existing_component.review_status, updated.review_status, None)
            if updated.review_status == "rejected" or updated.status == "rejected":
                _propagate_rejected_component(component_id)
        return updated
    except Exception:
        session.rollback()
        logger.exception("Failed to update theory component %s", component_id)
        raise HTTPException(status_code=500, detail="Failed to update theory component")
    finally:
        session.close()


def _components_for_document(document_id: str) -> list[TheoryComponentOut]:
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text(_select_components_sql("source_scope->>'document_id' = :document_id")),
            {"document_id": document_id},
        ).fetchall()
        return [_row_to_out(row) for row in rows]
    finally:
        session.close()


def _document_id_for_chunk_id(chunk_id: str) -> str:
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("SELECT document_id FROM chunks WHERE id = CAST(:chunk_id AS uuid) LIMIT 1"),
            {"chunk_id": chunk_id},
        ).fetchone()
        return str(row[0]) if row and row[0] else ""
    finally:
        session.close()


def _domain_components_from_cartridge() -> list[TheoryComponentOut]:
    examples_dir = Path(__file__).resolve().parents[2] / "cartridges" / "particle_physics" / "examples"
    components: list[TheoryComponentOut] = []
    for path in examples_dir.glob("*domain_component.json"):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        def io_items(field: str) -> list[dict]:
            values = []
            for item in raw.get(field) or []:
                if not isinstance(item, dict):
                    continue
                label = item.get("label") or item.get("name") or item.get("condition") or ""
                values.append({
                    "label": label,
                    "name": label,
                    "type": item.get("type") or item.get("concept_type") or "Concept",
                    "concept_type": item.get("type") or item.get("concept_type") or "Concept",
                    "support_status": item.get("support_status") or "domain_inferred",
                    "evidence_claims": [],
                    "source_refs": [],
                    "needs_source": False,
                })
            return values
        def condition_items(field: str) -> list[dict]:
            values = []
            for item in raw.get(field) or []:
                if not isinstance(item, dict):
                    continue
                label = item.get("label") or item.get("condition") or item.get("component_id") or ""
                values.append({
                    "label": label,
                    "condition": label,
                    "description": item.get("description") or "",
                    "support_status": item.get("support_status") or "domain_inferred",
                    "evidence_claims": [],
                    "source_refs": [],
                    "needs_source": False,
                })
            return values
        components.append(TheoryComponentOut(**{
            "id": raw.get("component_id") or path.stem,
            "course_id": "domain",
            "name": raw.get("name") or path.stem,
            "component_type": raw.get("component_type") or "DomainConceptComponent",
            "domain": raw.get("domain") or "particle_physics",
            "origin": "domain",
            "summary": (raw.get("description") or {}).get("value") if isinstance(raw.get("description"), dict) else "",
            "status": "teacher_reviewed",
            "source_scope": {"level": "domain", "document_id": "domain_registry", "section_id": "domain"},
            "evidence_claims": [],
            "maturity_level": raw.get("maturity_level") or "canonical",
            "maturity_source": raw.get("maturity_source") or "curated_registry",
            "review_status": raw.get("review_status") or "teacher_approved",
            "inputs": io_items("inputs"),
            "outputs": io_items("outputs"),
            "preconditions": condition_items("preconditions"),
            "cautions": condition_items("cautions"),
            "constraints": condition_items("constraints"),
            "invalid_conditions": condition_items("cautions"),
            "dependencies": condition_items("dependencies"),
            "connectors": raw.get("connectors") if isinstance(raw.get("connectors"), dict) else {},
            "blackbox_policy": raw.get("blackbox_policy") if isinstance(raw.get("blackbox_policy"), dict) else {},
        }))
    return components


def _normalize_graph_term(value: Any) -> str:
    return normalize_key(value).replace("_", "")


def _graph_item_terms(items: list[Any]) -> dict[str, dict]:
    terms: dict[str, dict] = {}
    for item in items or []:
        raw = _dump_model(item) if hasattr(item, "model_dump") or hasattr(item, "dict") else item
        if not isinstance(raw, dict):
            continue
        label = raw.get("name") or raw.get("label") or raw.get("condition") or raw.get("description") or ""
        normalized = _normalize_graph_term(label)
        if len(normalized) < 4:
            continue
        terms[normalized] = {
            "label": label,
            "evidence_claims": raw.get("evidence_claims") or [],
            "support_status": raw.get("support_status") or "source_backed",
        }
    return terms


def _component_graph_vocab(component: TheoryComponentOut) -> dict[str, dict[str, dict]]:
    return {
        "name": {_normalize_graph_term(component.name): {"label": component.name, "evidence_claims": component.evidence_claims}},
        "inputs": _graph_item_terms(component.inputs),
        "outputs": _graph_item_terms(component.outputs),
        "preconditions": _graph_item_terms(component.preconditions),
        "dependencies": _graph_item_terms(component.dependencies),
        "cautions": _graph_item_terms(component.cautions + component.invalid_conditions),
    }


def _component_lookup_key(component: TheoryComponentOut) -> list[str]:
    terms = [_normalize_graph_term(component.id), _normalize_graph_term(component.name)]
    vocab = _component_graph_vocab(component)
    for group in ("outputs", "inputs", "preconditions", "dependencies", "cautions"):
        terms.extend(vocab[group].keys())
    return [term for term in terms if term]


def _add_graph_edge(edges: dict[tuple[str, str, str, str], dict], edge: dict) -> None:
    source = edge.get("source_component_id")
    target = edge.get("target_component_id")
    relation = edge.get("relation") or "RELATED_TO"
    edge_type = edge.get("edge_type") or "explicit_connector"
    if not source or not target or source == target or relation not in _GRAPH_RELATIONS:
        return
    key = (source, target, relation, edge_type)
    existing = edges.get(key)
    if existing:
        existing["confidence"] = max(float(existing.get("confidence") or 0), float(edge.get("confidence") or 0))
        existing.setdefault("evidence", {}).update(edge.get("evidence") or {})
        return
    edges[key] = {
        "source_component_id": source,
        "target_component_id": target,
        "relation": relation,
        "edge_type": edge_type,
        "confidence": float(edge.get("confidence") or 0.5),
        "support_status": edge.get("support_status") or "design_inferred",
        "source_backing_status": edge.get("source_backing_status") or "",
        "review_status": edge.get("review_status") or "teacher_review_required",
        "review_reasons": edge.get("review_reasons") or [],
        "evidence": edge.get("evidence") or {},
    }


def _iter_connector_values(connectors: dict, key: str) -> list[str]:
    values = connectors.get(key) if isinstance(connectors, dict) else []
    if isinstance(values, str):
        return [values]
    if isinstance(values, list):
        return [str(value) for value in values if str(value).strip()]
    return []


def _resolve_component_reference(reference: str, components: list[TheoryComponentOut]) -> TheoryComponentOut | None:
    term = _normalize_graph_term(reference)
    if not term:
        return None
    for component in components:
        if term in _component_lookup_key(component):
            return component
    return None


def _node_validation_warnings(component: TheoryComponentOut | None) -> list[dict]:
    """ノードに並置する解析時の警告（是正 F6）。

    数値は載せない（``field`` と事実文 ``message`` だけ）。component 行を持たない
    集約 main ノードは空のまま返す（無いものを「無い」と偽らない = キーは常に出す）。
    """
    warnings = getattr(component, "validation_warnings", None) or []
    out: list[dict] = []
    for item in warnings:
        if not isinstance(item, dict):
            continue
        message = str(item.get("message") or "").strip()
        if not message:
            continue
        out.append({"field": str(item.get("field") or ""), "message": message})
    return out


def _build_component_graph_payload(document_id: str, components: list[TheoryComponentOut]) -> dict:
    paper_components = list(components)
    components = paper_components + _domain_components_from_cartridge()
    nodes = [
        {
            "component_id": component.id,
            "label": component.name,
            "review_status": component.review_status,
            "display_order": idx,
            "origin": component.origin,
            "component_type": component.component_type,
            "component_type_text": component.component_type_text,
            "summary": component.summary,
            # 是正 F6: 解析時の警告は承認後も残す（承認画面が並置する）。
            "validation_warnings": _node_validation_warnings(component),
        }
        for idx, component in enumerate(components)
    ]
    edges_by_key: dict[tuple[str, str, str, str], dict] = {}
    vocab = {component.id: _component_graph_vocab(component) for component in components}

    for component in components:
        for target_ref in _iter_connector_values(component.connectors, "can_output_to"):
            target = _resolve_component_reference(target_ref, components)
            if target:
                _add_graph_edge(edges_by_key, {
                    "source_component_id": component.id,
                    "target_component_id": target.id,
                    "relation": "PRODUCES_FOR",
                    "edge_type": "explicit_connector",
                    "confidence": 0.95,
                    "evidence": {"connector": "can_output_to", "target": target_ref, "source_claims": component.evidence_claims, "target_claims": target.evidence_claims},
                })
        for required_ref in _iter_connector_values(component.connectors, "requires_before_use"):
            required = _resolve_component_reference(required_ref, components)
            if required:
                _add_graph_edge(edges_by_key, {
                    "source_component_id": required.id,
                    "target_component_id": component.id,
                    "relation": "ENABLES",
                    "edge_type": "explicit_connector",
                    "confidence": 0.95,
                    "evidence": {"connector": "requires_before_use", "required": required_ref, "source_claims": required.evidence_claims, "target_claims": component.evidence_claims},
                })
        for conflict_ref in _iter_connector_values(component.connectors, "may_conflict_with"):
            target = _resolve_component_reference(conflict_ref, components)
            if target:
                _add_graph_edge(edges_by_key, {
                    "source_component_id": component.id,
                    "target_component_id": target.id,
                    "relation": "CONFLICTS_WITH",
                    "edge_type": "conflict_detected",
                    "confidence": 0.8,
                    "evidence": {"connector": "may_conflict_with", "target": conflict_ref},
                })

    for source in components:
        source_outputs = vocab[source.id]["outputs"]
        source_cautions = vocab[source.id]["cautions"]
        for target in components:
            if source.id == target.id:
                continue
            target_inputs = {**vocab[target.id]["inputs"], **vocab[target.id]["preconditions"]}
            for term, source_info in source_outputs.items():
                if term in target_inputs:
                    target_info = target_inputs[term]
                    is_diagnostic_target = "diagnostic" in (target.component_type or "").lower()
                    _add_graph_edge(edges_by_key, {
                        "source_component_id": source.id,
                        "target_component_id": target.id,
                        "relation": "CHECKED_BY" if is_diagnostic_target else "ENABLES",
                        "edge_type": "diagnostic_uses_output" if is_diagnostic_target else "input_output_match",
                        "confidence": 0.82 if not is_diagnostic_target else 0.78,
                        "evidence": {
                            "matched_output": source_info["label"],
                            "matched_input": target_info["label"],
                            "source_claims": source_info.get("evidence_claims") or source.evidence_claims,
                            "target_claims": target_info.get("evidence_claims") or target.evidence_claims,
                        },
                    })
            target_dependency_terms = vocab[target.id]["dependencies"]
            for term, dependency_info in target_dependency_terms.items():
                if term in source_outputs or term in vocab[source.id]["name"]:
                    _add_graph_edge(edges_by_key, {
                        "source_component_id": source.id,
                        "target_component_id": target.id,
                        "relation": "ENABLES",
                    "edge_type": "dependency_match",
                        "confidence": 0.78,
                        "evidence": {
                            "matched_dependency": dependency_info["label"],
                            "source_claims": source.evidence_claims,
                            "target_claims": dependency_info.get("evidence_claims") or target.evidence_claims,
                        },
                    })
            if target.origin == "paper" and source.origin == "domain":
                paper_need_terms = {**vocab[target.id]["inputs"], **vocab[target.id]["preconditions"], **vocab[target.id]["dependencies"]}
                domain_terms = {**vocab[source.id]["name"], **vocab[source.id]["outputs"], **vocab[source.id]["inputs"]}
                for term, paper_info in paper_need_terms.items():
                    if term in domain_terms:
                        _add_graph_edge(edges_by_key, {
                            "source_component_id": source.id,
                            "target_component_id": target.id,
                            "relation": "ENABLES",
                            "edge_type": "domain_prerequisite_match",
                            "confidence": 0.74,
                            "support_status": "domain_inferred",
                            "evidence": {
                                "matched_domain_component": source.name,
                                "matched_paper_precondition": paper_info["label"],
                                "target_claims": target.evidence_claims,
                            },
                        })
            source_type = (source.component_type or "").lower()
            if "uncertainty" in source_type or "correction" in source_type:
                for term, caution_info in source_cautions.items():
                    if term in vocab[target.id]["outputs"] or term in vocab[target.id]["cautions"]:
                        _add_graph_edge(edges_by_key, {
                            "source_component_id": source.id,
                            "target_component_id": target.id,
                            "relation": "QUALIFIES" if "correction" in source_type else "LIMITS",
                            "edge_type": "correction_qualifies_relation" if "correction" in source_type else "uncertainty_affects_prediction",
                            "confidence": 0.7,
                            "evidence": {"matched_caution": caution_info["label"], "source_claims": source.evidence_claims, "target_claims": target.evidence_claims},
                        })
            target_type = (target.component_type or "").lower()
            if "diagnostic" in target_type:
                for term, source_info in source_outputs.items():
                    if term in vocab[target.id]["inputs"]:
                        _add_graph_edge(edges_by_key, {
                            "source_component_id": source.id,
                            "target_component_id": target.id,
                            "relation": "CHECKED_BY",
                            "edge_type": "diagnostic_uses_output",
                            "confidence": 0.76,
                            "evidence": {"matched_output": source_info["label"], "source_claims": source.evidence_claims, "target_claims": target.evidence_claims},
                        })

    edges = list(edges_by_key.values())
    validation_results = []
    connected_ids = {edge["source_component_id"] for edge in edges} | {edge["target_component_id"] for edge in edges}
    for component in components:
        if component.id not in connected_ids and component.origin != "domain":
            validation_results.append({
                "severity": "warning",
                "code": "isolated_component",
                "message": "This component has no meaningful graph connection.",
                "component_id": component.id,
            })
        if component.review_status != "teacher_approved":
            validation_results.append({
                "severity": "info",
                "code": "unreviewed_component",
                "message": "This component is not teacher-approved.",
                "component_id": component.id,
            })
        if not component.evidence_claims and component.origin != "domain":
            validation_results.append({
                "severity": "warning",
                "code": "component_missing_evidence",
                "message": "根拠Claimが未設定です。",
                "component_id": component.id,
            })
        for missing in _iter_connector_values(component.connectors, "requires_before_use"):
            if not _resolve_component_reference(missing, components):
                validation_results.append({
                    "severity": "warning",
                    "code": "unresolved_dependency",
                    "message": "Required component or concept was not found in the graph.",
                    "component_id": component.id,
                    "missing": missing,
                })
    return {
        "graph_id": f"graph_{document_id}",
        "document_id": document_id,
        "scope": {"level": "paper"},
        "nodes": nodes,
        "edges": edges,
        "validation_results": validation_results,
    }


def _stored_component_graph(document_id: str) -> dict:
    """最新の保存済みグラフ（辺は同じ工程の重複を畳んで読む — IK-1207）。

    読み出しの正本は ``core.component_graph_read.load_latest_component_graph``
    （辺を DB 側で展開して 1 本ずつ流しながら畳むので、全対全の辺を Python に載せない）。
    ``graph_updated_at``（このグラフが「いつの解析結果か」）も同関数が付ける。
    review_reasons は解析時点の焼き込み値なので、パイプライン修正後も再解析まで
    変わらない — 教員が古さを判断できるようにする最小の読み時導出。
    """
    from core.component_graph_read import load_latest_component_graph

    session = _pg_session()
    try:
        return load_latest_component_graph(document_id, session)
    finally:
        session.close()


def _normalize_stored_component_graph(document_id: str, graph: dict, components: list[TheoryComponentOut]) -> dict:
    if not graph:
        return {}
    component_by_id = {component.id: component for component in components}
    normalized_nodes = []
    seen_nodes: set[str] = set()
    for idx, node in enumerate(graph.get("nodes") if isinstance(graph.get("nodes"), list) else []):
        if not isinstance(node, dict):
            continue
        component_id = str(node.get("component_id") or node.get("id") or "").strip()
        if not component_id or component_id in seen_nodes:
            continue
        component = component_by_id.get(component_id)
        graph_label = str(node.get("label") or node.get("name") or "").strip()
        component_type = str(node.get("component_type") or (component.component_type if component else node.get("type") or ""))
        graph_layer = str(node.get("graph_layer") or "main")
        final_label = graph_label or (component.name if component else str(node.get("agent_component_id") or component_id))
        final_description = str(node.get("description") or "")
        # Issue #319: stored main TheoryOperationNode labels must be short theory-stage
        # names. Re-normalize here so legacy graphs (with "Theory basis: <long reason>"
        # labels) are corrected on read, and preserve the long text in description.
        if graph_layer == "main" and component_type == "TheoryOperationNode":
            short_label, label_description = split_main_label(final_label)
            if short_label:
                final_label = short_label
            # Existing description wins; the label-derived remainder is the fallback.
            if not final_description and label_description:
                final_description = label_description
        theory_object = str(node.get("theory_object") or "")
        display_label = str(node.get("display_label") or "")
        if not display_label:
            display_label = f"{final_label}: {theory_object}" if theory_object else final_label
        node_review_status = str(node.get("review_status") or (component.review_status if component else "teacher_review_required"))
        # グラフ対話レビュー（graph_dialogue_review_design.md §11 / 2026-08-29 レビュー是正）:
        # stored graph の review_status はパイプライン構築時の焼き込み値（常に非空）なので、
        # 教員が承認/却下しても再取得に反映されず、レビューループが閉じなかった。
        # **人間の判断**（承認/却下/要修正）は theory_components の live 値を常に優先する。
        # 導出値（source_backed 等）は従来どおり stored 側を保つ（表示互換）。
        if component and str(component.review_status or "") in _HUMAN_REVIEW_DECISION_STATUSES:
            node_review_status = str(component.review_status)
        node_backing = str(node.get("source_backing_status") or "")
        node_reasons = node.get("review_reasons") if isinstance(node.get("review_reasons"), list) else []
        # Issue #319 criterion 9: review_required / inferred nodes must explain why.
        if not node_reasons and (node_backing in ("review_required", "inferred") or node_review_status == "review_required"):
            node_reasons = ["fallback_or_inferred_node" if node_backing == "inferred" else "missing_evidence_link"]
        # review_reasons は「解析時点の焼き込み値」なので、レビューを待っていないノードで
        # そのまま「要確認の理由」として出すと、確定済みの構造まで欠陥に見える
        # （graph_dialogue_review_design.md §11 と同じ非対称の是正。読み時射影のみで
        # graph_json は書き換えない = 情報を落とさない）。
        #   - 教員が承認したノード: 理由は review_reasons から
        #     review_reasons_at_analysis へ移す（レビュー要求として出さないが破棄もしない）。
        #   - AI が出典で確定したノード（source_backed）: 理由は残すが advisory と宣言する
        #     （例: 式・evidence で裏付いているが最小命題の claim が無い #306 の warning）。
        node_reasons_at_analysis: list[str] = []
        node_reasons_advisory = (
            node_review_status in APPROVED_REVIEW_STATUSES
            or node_backing == "source_backed"
            or node_review_status == "source_backed"
        )
        if node_review_status in APPROVED_REVIEW_STATUSES and node_reasons:
            node_reasons_at_analysis = [str(r) for r in node_reasons]
            node_reasons = []
        normalized_node = {
            "component_id": component_id,
            "label": final_label,
            "review_status": node_review_status,
            "display_order": int(node.get("display_order") or idx),
            "origin": str(node.get("origin") or (component.origin if component else "paper")),
            "component_type": component_type,
            "component_type_text": str(node.get("component_type_text") or (component.component_type_text if component else "")),
            "summary": str(node.get("summary") or (component.summary if component else "")),
            "operation": str(node.get("operation") or ""),
            "theory_object": theory_object,
            "display_label": display_label,
            "representative_component_id": str(node.get("representative_component_id") or ""),
            "linked_component_ids": node.get("linked_component_ids") if isinstance(node.get("linked_component_ids"), list) else [],
            "detail_node_ids": node.get("detail_node_ids") if isinstance(node.get("detail_node_ids"), list) else [],
            "supporting_derivation_ids": node.get("supporting_derivation_ids") if isinstance(node.get("supporting_derivation_ids"), list) else [],
            "description": final_description,
            "graph_layer": graph_layer,
            "maturity_source": str(node.get("maturity_source") or ""),
            "publish_ready": bool(node.get("publish_ready", False)),
            "input_equation_ids": node.get("input_equation_ids") if isinstance(node.get("input_equation_ids"), list) else [],
            "intermediate_equation_ids": node.get("intermediate_equation_ids") if isinstance(node.get("intermediate_equation_ids"), list) else [],
            "output_equation_ids": node.get("output_equation_ids") if isinstance(node.get("output_equation_ids"), list) else [],
            "definition_equation_ids": node.get("definition_equation_ids") if isinstance(node.get("definition_equation_ids"), list) else [],
            "constraint_equation_ids": node.get("constraint_equation_ids") if isinstance(node.get("constraint_equation_ids"), list) else [],
            "review_required_equation_ids": node.get("review_required_equation_ids") if isinstance(node.get("review_required_equation_ids"), list) else [],
            "eliminated_symbols": node.get("eliminated_symbols") if isinstance(node.get("eliminated_symbols"), list) else [],
            "retained_symbols": node.get("retained_symbols") if isinstance(node.get("retained_symbols"), list) else [],
            "derivation_operations": node.get("derivation_operations") if isinstance(node.get("derivation_operations"), list) else [],
            "linked_equation_ids": node.get("linked_equation_ids") if isinstance(node.get("linked_equation_ids"), list) else [],
            "linked_derivation_ids": node.get("linked_derivation_ids") if isinstance(node.get("linked_derivation_ids"), list) else [],
            "linked_claim_ids": node.get("linked_claim_ids") if isinstance(node.get("linked_claim_ids"), list) else [],
            "linked_evidence_ids": node.get("linked_evidence_ids") if isinstance(node.get("linked_evidence_ids"), list) else [],
            "source_backing_status": node_backing,
            "review_reasons": node_reasons,
            # 上のコメント参照: 承認済みノードの解析時点メモ / 参考情報フラグ。
            "review_reasons_at_analysis": node_reasons_at_analysis,
            "review_reasons_advisory": node_reasons_advisory,
            # 是正 F6: 解析時の警告（出典の欠落など）を承認画面に並置できるように
            # live component から読み時に射影する（承認しても消えない = 退避）。
            "validation_warnings": _node_validation_warnings(component),
            "parent_component_id": str(node.get("parent_component_id") or ""),
            "member_component_ids": node.get("member_component_ids") if isinstance(node.get("member_component_ids"), list) else [],
            "visual_label": str(node.get("visual_label") or ""),
            "input_claim_ids": node.get("input_claim_ids") if isinstance(node.get("input_claim_ids"), list) else [],
            "output_claim_ids": node.get("output_claim_ids") if isinstance(node.get("output_claim_ids"), list) else [],
            "required_claim_ids": node.get("required_claim_ids") if isinstance(node.get("required_claim_ids"), list) else [],
            "review_reason": str(node.get("review_reason") or ""),
            # Issue #449: preserve the thesis-anchor flag so the UI can emphasise
            # the argument's goal nodes (flag-based, not ID string matching).
            "is_thesis_anchor": bool(node.get("is_thesis_anchor", False)),
        }
        # 論文層（graph_paper_layer）が component_assembly / element_explanations を
        # 引くための agent 側 ID（`NODE_COMPONENT_REF_KEYS` の先頭キー）。
        # `persist_component_graph` は保存しているが、ここで落とすとノードの
        # 「論文側の顔」（要約・contextual 説明）が空になる（設計 §5.2）。
        # additive: 保存グラフに無い旧行ではキー自体を足さない。
        agent_component_id = str(node.get("agent_component_id") or "").strip()
        if agent_component_id:
            normalized_node["agent_component_id"] = agent_component_id
        normalized_nodes.append(normalized_node)
        seen_nodes.add(component_id)
    normalized_edges = []
    relation_map = {
        "depends_on": "REQUIRES",
        "supports": "ENABLES",
        "corrects": "QUALIFIES",
        "requires": "REQUIRES",
        "produces": "PRODUCES_FOR",
        "related_to": "RELATED_TO",
        "conflicts_with": "CONFLICTS_WITH",
        "defines": "defines",
        "constructs": "constructs",
        "linearizes": "linearizes",
        "solves": "solves",
        "substitutes": "substitutes",
        "eliminates": "eliminates",
        "derives": "derives",
        "constrains": "constrains",
        "diagnoses": "diagnoses",
        "compares": "compares",
        "normalizes": "normalizes",
        "approximates": "approximates",
        "transforms": "transforms",
        "feeds": "feeds",
        "requires_review": "requires_review",
        "feeds_equation_system": "feeds_equation_system",
        "eliminates_bias": "eliminates_bias",
    }
    for edge in graph.get("edges") if isinstance(graph.get("edges"), list) else []:
        if not isinstance(edge, dict):
            continue
        source = str(edge.get("source_component_id") or edge.get("from") or "").strip()
        target = str(edge.get("target_component_id") or edge.get("to") or "").strip()
        if not source or not target:
            continue
        raw_relation = str(edge.get("relation") or edge.get("type") or "RELATED_TO").strip()
        relation = relation_map.get(raw_relation.lower(), raw_relation.upper())
        if relation not in _GRAPH_RELATIONS:
            relation = "RELATED_TO"
        edge_support = str(edge.get("support_status") or "source_inferred")
        raw_review = str(edge.get("review_status") or "")
        edge_review = raw_review or "review_required"
        # Issue #319 criterion 7/8: stored edges must carry source_backing_status.
        # Legacy graphs may lack it, so infer it back-compatibly from the raw
        # review_status, then support_status, before defaulting to review_required.
        edge_backing = str(edge.get("source_backing_status") or "").strip()
        if not edge_backing:
            if raw_review == "source_backed":
                edge_backing = "source_backed"
            elif raw_review == "review_required":
                edge_backing = "review_required"
            elif "inferred" in edge_support or "design" in edge_support:
                edge_backing = "inferred"
            else:
                edge_backing = "review_required"
        edge_reasons = edge.get("review_reasons") if isinstance(edge.get("review_reasons"), list) else []
        # Issue #319 criterion 9: review_required / inferred edges must explain why.
        if not edge_reasons and (edge_backing in ("review_required", "inferred") or edge_review == "review_required"):
            edge_reasons = ["edge_not_source_backed"]
        normalized_edges.append({
            "source_component_id": source,
            "target_component_id": target,
            "relation": relation,
            "edge_type": str(edge.get("edge_type") or raw_relation or "stored_pipeline_edge"),
            "confidence": float(edge.get("confidence") or 0.8),
            "support_status": edge_support,
            "source_backing_status": edge_backing,
            "review_status": edge_review,
            "review_reasons": edge_reasons,
            "evidence": edge.get("evidence") if isinstance(edge.get("evidence"), dict) else {"reason": edge.get("reason") or ""},
            # Issue #451: preserve relation polarity for UI visualisation.
            "polarity": str(edge.get("polarity") or ""),
            # 論文層（graph_paper_layer）が NarrativeAnnotator の edge_narratives と
            # 突合するための edge_id。persistence は保存しているが、ここで落とすと
            # 遷移文（transition_text）が辺に結び付かない。
            "edge_id": str(edge.get("edge_id") or ""),
        })
    if not normalized_nodes and not normalized_edges:
        return {}
    normalized = {
        "graph_id": str(graph.get("graph_id") or f"graph_{document_id}"),
        "document_id": str(graph.get("document_id") or document_id),
        "scope": graph.get("scope") if isinstance(graph.get("scope"), dict) else {"level": "paper"},
        "nodes": normalized_nodes,
        "edges": normalized_edges,
        "validation_results": graph.get("validation_results") if isinstance(graph.get("validation_results"), list) else [],
        # NarrativeAnnotator reading layer (issue #360); pass through as-is.
        "narrative": graph.get("narrative") if isinstance(graph.get("narrative"), dict) else {},
        # このグラフが構築された時点（`_stored_component_graph` が付ける事実。
        # 未保存グラフの読み時組み立て経路では空）。
        "graph_updated_at": str(graph.get("graph_updated_at") or ""),
    }
    # 重複 step からの辺を畳んだ事実（IK-1207。本数は持たない）。畳んだときだけ足す（additive）。
    if isinstance(graph.get("edge_folding"), dict) and graph["edge_folding"].get("folded"):
        normalized["edge_folding"] = {"folded": True}
    return normalized


# ---------------------------------------------------------------------------
# Reference index (evidence-link resolution for the theory graph UI)
# ---------------------------------------------------------------------------
#
# node/edge payloads carry pipeline-internal IDs that have no DB table of
# their own (atomic claim IDs from ClaimObjectBuilder, ``ev_NNNN`` evidence
# IDs from EvidenceRegistryBuilder, derivation/step IDs from
# DerivationChainAgent). The frontend cannot resolve these on its own, so we
# build a small index — keyed only by IDs actually referenced in the graph
# (never the whole stage_outputs, to keep the payload bounded) — mapping each
# ID to a short human-readable snippet.

_REFERENCE_TEXT_SNIPPET_MAX = 200

# linked_claim_ids は normalizer が input/output/required の和集合として書くが、
# 旧版・手書きグラフでは分離したままの可能性があるため、UI（グラフ対話レビューの
# claim 行）が読む4キーすべてを解決対象にする（2026-08-29 レビュー是正）。
_NODE_CLAIM_ID_KEYS = ("linked_claim_ids", "input_claim_ids", "output_claim_ids", "required_claim_ids")
_NODE_EVIDENCE_ID_KEYS = ("linked_evidence_ids",)
_NODE_DERIVATION_ID_KEYS = ("linked_derivation_ids",)
_EDGE_CLAIM_ID_KEYS = ("evidence_claim_ids",)
_EDGE_EVIDENCE_ID_KEYS = ("source_evidence_ids",)
_EDGE_DERIVATION_ID_KEYS = ("evidence_derivation_ids",)


def _collect_ids_into(container: Any, keys: tuple[str, ...], target: set[str]) -> None:
    if not isinstance(container, dict):
        return
    for key in keys:
        values = container.get(key)
        if isinstance(values, list):
            target.update(str(v) for v in values if v)


def _collect_graph_reference_ids(graph_payload: dict) -> tuple[set[str], set[str], set[str]]:
    """参照済みの claim / evidence / derivation ID を graph payload から集める。

    索引に載せるのはここで集めた ID のみ（stage_outputs 全体は載せない）。
    """
    claim_ids: set[str] = set()
    evidence_ids: set[str] = set()
    derivation_ids: set[str] = set()

    nodes = graph_payload.get("nodes") if isinstance(graph_payload, dict) else None
    for node in nodes if isinstance(nodes, list) else []:
        _collect_ids_into(node, _NODE_CLAIM_ID_KEYS, claim_ids)
        _collect_ids_into(node, _NODE_EVIDENCE_ID_KEYS, evidence_ids)
        _collect_ids_into(node, _NODE_DERIVATION_ID_KEYS, derivation_ids)

    edges = graph_payload.get("edges") if isinstance(graph_payload, dict) else None
    for edge in edges if isinstance(edges, list) else []:
        _collect_ids_into(edge, _EDGE_CLAIM_ID_KEYS, claim_ids)
        _collect_ids_into(edge, _EDGE_EVIDENCE_ID_KEYS, evidence_ids)
        _collect_ids_into(edge, _EDGE_DERIVATION_ID_KEYS, derivation_ids)
        nested_evidence = edge.get("evidence") if isinstance(edge, dict) else None
        if isinstance(nested_evidence, dict):
            _collect_ids_into(nested_evidence, _EDGE_CLAIM_ID_KEYS, claim_ids)
            _collect_ids_into(nested_evidence, _EDGE_EVIDENCE_ID_KEYS, evidence_ids)
            _collect_ids_into(nested_evidence, _EDGE_DERIVATION_ID_KEYS, derivation_ids)

    return claim_ids, evidence_ids, derivation_ids


# atomic rewrite の子 claim ID は ClaimObjectBuilder が親 ID に連番サフィックスを
# 付けて作る（``claim_span_001_13_sub04`` / 衝突時の ``claim_span_001_13_7``。
# builder.py の ``_dedup_id`` 参照）。parent_claim_id を持たない旧 artifact でも
# 「親 ID + 連番」なら atomic rewrite 由来と判定するために使う。
_ARTIFACT_CLAIM_SUBID_RE = re.compile(r"^(?P<base>.+?)_(?:sub)?\d+$")

# 式由来の合成 claim（orchestrator の ``_hook_equation_claim_synthesis`` が作る）。
_ARTIFACT_SYNTH_CLAIM_PREFIX = "synth_claim_"

_CLAIM_ORIGIN_EQUATION_SYNTHESIS = "equation_synthesis"
_CLAIM_ORIGIN_ATOMIC_REWRITE = "atomic_rewrite"
_CLAIM_ORIGIN_CLAIM_OBJECT = "claim_object"

# 記号らしさの判定に使う LaTeX 由来の文字（`\mathbf{k}` / `P_{\rm L}(k)` など）。
_SYNTH_MATH_SPECIAL_CHARS = frozenset("\\_^{}()")

# 式由来合成 claim のテンプレート語（equation_claim_synthesis.py の定型文）。
# 短い英単語の concept 名がテンプレート側の語に当たるのを防ぐための除外表。
_SYNTH_TEMPLATE_WORDS = frozenset({
    "a", "an", "and", "in", "on", "to", "the", "of", "system", "equation",
    "equations", "defines", "depends", "supports", "relating", "while",
    "retaining", "eliminate", "eliminates", "listed", "quantities",
})


def _is_token_bounded(text: str, start: int, length: int) -> bool:
    """``text[start:start+length]`` の前後が非英数字（＝独立トークン）か。"""
    before = text[start - 1] if start > 0 else ""
    after = text[start + length] if start + length < len(text) else ""
    return not (before.isalnum() or after.isalnum())


def _synth_math_match_mode(name: str) -> str | None:
    """concept 名の照合方式（``substring`` / ``token``）。対象外なら None。

    LaTeX 記号（``\\`` ``_`` ``^`` ``{}`` ``()`` を含む）は本文中に必ず記号として
    現れるので部分一致で拾う。それ以外は独立トークンでのみ拾い、さらに純 ASCII
    アルファベットの語はテンプレート語との衝突（``n`` が "In equation" に当たる等）を
    避けるため4文字以上とテンプレート語を除外する。
    """
    n = name.strip()
    if not n:
        return None
    if any(ch in _SYNTH_MATH_SPECIAL_CHARS for ch in n):
        return "substring"
    if n.isascii() and n.isalpha():
        if len(n) > 3 or n.lower() in _SYNTH_TEMPLATE_WORDS:
            return None
    return "token"


def _delimit_synth_claim_math(text: str, concept_names: list[str]) -> str:
    """旧 artifact の式由来合成 claim 本文に ``$...$`` を補う（読み時の投影のみ）。

    2026-09-03 以降に生成される artifact は ``equation_claim_synthesis._math()`` が
    生成時に ``$`` を付けるため、本関数の対象は**既存 run の旧 artifact だけ**である
    （DB もファイルも書き換えない。再解析（restart）で artifact が作り直されれば
    自然に不要になる）。concept 名を長い順に走査して本文中の出現を ``$名$`` に
    包む。既に包んだ区間は再走査しないので二重包みは起きない。
    """
    if not text or "$" in text or "\\(" in text:
        return text
    candidates: list[tuple[str, str]] = []
    seen: set[str] = set()
    for raw in concept_names:
        name = str(raw or "").strip()
        if not name or name in seen:
            continue
        mode = _synth_math_match_mode(name)
        if mode is None:
            continue
        seen.add(name)
        candidates.append((name, mode))
    if not candidates:
        return text
    candidates.sort(key=lambda item: len(item[0]), reverse=True)

    # (文字列, 数式か) の並びに切り分けていく。数式区間は以降の走査対象にしない。
    segments: list[tuple[str, bool]] = [(text, False)]
    for name, mode in candidates:
        rebuilt: list[tuple[str, bool]] = []
        for chunk, is_math in segments:
            if is_math:
                rebuilt.append((chunk, True))
            else:
                rebuilt.extend(_split_on_symbol(chunk, name, mode == "token"))
        segments = rebuilt
    return "".join(f"${chunk}$" if is_math else chunk for chunk, is_math in segments)


def _split_on_symbol(segment: str, name: str, token_only: bool) -> list[tuple[str, bool]]:
    """``segment`` を ``name`` の出現で (文字列, 数式か) に切り分ける（左から順に）。"""
    out: list[tuple[str, bool]] = []
    pos = 0
    search = 0
    length = len(name)
    while True:
        idx = segment.find(name, search)
        if idx < 0:
            break
        if token_only and not _is_token_bounded(segment, idx, length):
            search = idx + 1
            continue
        if idx > pos:
            out.append((segment[pos:idx], False))
        out.append((name, True))
        pos = idx + length
        search = pos
    if not out:
        return [(segment, False)]
    if pos < len(segment):
        out.append((segment[pos:], False))
    return out


def _truncate_reference_text(text: str, limit: int = _REFERENCE_TEXT_SNIPPET_MAX) -> str:
    """スニペット丸め。``$...$`` の途中で切らない（閉じない ``$`` を残さない）。

    規則の正本は論文層の ``truncate_snippet``（裸の TeX を ``$…$`` で囲んでから切る）。
    """
    from core.graph_paper_layer.schema import truncate_snippet

    return truncate_snippet(text, limit)


def _artifact_claim_concept_names(record: dict) -> list[str]:
    concepts = record.get("concepts")
    if not isinstance(concepts, list):
        return []
    return [
        str(c.get("name") or "")
        for c in concepts
        if isinstance(c, dict) and c.get("name")
    ]


def _resolve_claim_reference_index(
    document_id: str, ref_ids: set[str], artifacts: dict | None = None
) -> dict:
    """参照済み claim ID → 表示用エントリの索引を作る（DB → artifact の2段解決）。

    第1段（DB）: ``theory_claims`` を document_id で引き、各行の ``source_scope`` の
    ``span_id`` / ``legacy_ids``（agent 側の atomic claim ID を含む。persistence.py
    参照）と DB UUID 自身をキー候補にして ``ref_ids`` と交差するものを採用する。
    エントリは ``resolution="db"``。

    第2段（artifact, 2026-09-02 追加）: グラフのノードが参照する claim ID には
    ``theory_claims`` に**行が存在しない**ものがある — ClaimObjectBuilder の atomic
    rewrite 子 claim と、式由来の合成 claim（``synth_claim_*``）である。
    ``persist_qualified_claims`` は qualified_spans しか永続化しないため、これらは
    構造的に DB へ落ちない（永続化するか否かはオーナー判断の別件）。そこで DB で
    解決できなかった ID を ``claim_object_builder`` artifact から読み時に解決し、
    本文を出せるようにする（``resolution="artifact"`` / ``claim_id=""`` = DB 行が
    無いので承認操作の対象にならないことを、UI が区別できる形で明示する）。
    artifact が無い古い run では第1段の結果がそのまま返る（fail-soft）。

    GR3（数値非表示）: confidence など生数値と LLM の reason 文はエントリに載せない。
    """
    index: dict[str, dict] = {}
    if not ref_ids or not str(document_id or "").strip():
        return index
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("SELECT id, text, source_scope, review_status FROM theory_claims_live WHERE document_id = :document_id"),
            {"document_id": document_id},
        ).fetchall()
    finally:
        session.close()
    # 参照有無に関わらず全キーを控える（artifact 由来 claim の親 claim 解決に使う。
    # claim ごとの追加 SQL は発行しない）。
    db_by_key: dict[str, tuple[str, str]] = {}
    # thesis_reconstruction / dsl_linking の参照は ``claim:{block_id}:{span_id}`` と
    # 接頭辞付き、``theory_claims.source_scope.legacy_ids`` は接頭辞なしで持つ。素の
    # 文字列で突合すると「行はあるのに未解決」になるので、正規化した綴りで引き当てて
    # から**元の綴りのキー**で索引に載せる（呼び出し側は graph 上の綴りで引く）。
    # 正規化の正本は core/knowledge_objects/references.py。
    refs_by_normalized: dict[str, list[str]] = {}
    for ref in ref_ids:
        refs_by_normalized.setdefault(normalize_claim_ref(ref), []).append(str(ref))
    for row in rows:
        claim_uuid = str(row[0])
        text = str(row[1] or "")
        snippet = text[:_REFERENCE_TEXT_SNIPPET_MAX]
        source_scope = _json_value(row[2], {})
        # review_status はグラフ対話レビュー画面の claim 行（承認ボタンの活性判定）が
        # 使う（graph_dialogue_review_design.md §3。additive — 既存キーは不変）。
        review_status = str(row[3] or "teacher_review_required")
        candidate_keys = {claim_uuid}
        if isinstance(source_scope, dict):
            span_id = source_scope.get("span_id")
            if span_id:
                candidate_keys.add(str(span_id))
            legacy_ids = source_scope.get("legacy_ids")
            if isinstance(legacy_ids, list):
                candidate_keys.update(str(v) for v in legacy_ids if v)
        for key in candidate_keys:
            for variant in claim_ref_variants(key):
                db_by_key.setdefault(variant, (claim_uuid, review_status))
        for key in candidate_keys:
            for ref in refs_by_normalized.get(normalize_claim_ref(key), ()):
                index[ref] = {
                    "claim_id": claim_uuid,
                    "text": snippet,
                    "review_status": review_status,
                    "resolution": "db",
                }

    unresolved = {ref for ref in ref_ids if ref not in index}
    if unresolved and isinstance(artifacts, dict) and artifacts:
        try:
            index.update(
                _resolve_artifact_claim_reference_index(artifacts, unresolved, db_by_key)
            )
        except Exception:
            logger.debug(
                "reference_index: artifact claim fallback failed for document %s",
                document_id,
                exc_info=True,
            )
    return index


def _artifact_claim_origin(claim_id: str, record: dict, known_ids: set[str]) -> str:
    """artifact 由来 claim の出所（equation_synthesis / atomic_rewrite / claim_object）。"""
    if claim_id.startswith(_ARTIFACT_SYNTH_CLAIM_PREFIX):
        return _CLAIM_ORIGIN_EQUATION_SYNTHESIS
    if str(record.get("parent_claim_id") or "").strip():
        return _CLAIM_ORIGIN_ATOMIC_REWRITE
    matched = _ARTIFACT_CLAIM_SUBID_RE.match(claim_id)
    if matched and matched.group("base") in known_ids:
        # 親 claim が artifact 内に実在する連番サフィックス ID = atomic rewrite の子。
        return _CLAIM_ORIGIN_ATOMIC_REWRITE
    return _CLAIM_ORIGIN_CLAIM_OBJECT


def _resolve_artifact_claim_reference_index(
    artifacts: dict, ref_ids: set[str], db_by_key: dict[str, tuple[str, str]]
) -> dict:
    """``claim_object_builder`` artifact（ClaimObjectBuildResult.to_dict()）から
    DB 未解決の claim ID → 表示用エントリを作る。

    ``claim_id`` は空文字（DB 行が無い＝承認操作の対象外）。親 span claim が
    ``theory_claims`` に永続化されていれば、その DB UUID と review_status を
    ``parent_claim_id`` / ``parent_review_status`` として添える（``db_by_key`` の
    再利用のみ。claim ごとの追加 SQL は発行しない）。
    """
    index: dict[str, dict] = {}
    if not ref_ids:
        return index
    stage = artifacts.get("claim_object_builder") if isinstance(artifacts, dict) else None
    records = stage.get("claims") if isinstance(stage, dict) else None
    if not isinstance(records, list):
        return index
    known_ids = {
        str(r.get("claim_id") or "") for r in records if isinstance(r, dict)
    }
    # DB 側と同じ理由（``claim:`` 接頭辞の有無）で、正規化した綴りで引き当ててから
    # 元の綴りのキーで載せる。
    refs_by_normalized: dict[str, list[str]] = {}
    for ref in ref_ids:
        refs_by_normalized.setdefault(normalize_claim_ref(ref), []).append(str(ref))
    for record in records:
        if not isinstance(record, dict):
            continue
        claim_id = str(record.get("claim_id") or "")
        matched_refs = refs_by_normalized.get(normalize_claim_ref(claim_id), ()) if claim_id else ()
        if not matched_refs:
            continue
        text = str(record.get("text") or "").strip() or str(record.get("normalized_text") or "")
        parent_uuid = ""
        parent_review_status = ""
        parent_candidates = [str(record.get("parent_claim_id") or "")]
        source_span_ids = record.get("source_span_ids")
        if isinstance(source_span_ids, list):
            parent_candidates.extend(str(v) for v in source_span_ids if v)
        for candidate in parent_candidates:
            for variant in claim_ref_variants(candidate):
                if variant in db_by_key:
                    parent_uuid, parent_review_status = db_by_key[variant]
                    break
            if parent_uuid:
                break
        origin = _artifact_claim_origin(claim_id, record, known_ids)
        if origin == _CLAIM_ORIGIN_EQUATION_SYNTHESIS:
            # 旧 artifact（生成時に ``$`` を付けていなかった run）の救済。
            text = _delimit_synth_claim_math(text, _artifact_claim_concept_names(record))
        entry = {
            # DB 行が無いので承認 API の対象にならない（UI は claim_id 空で判別する）。
            "claim_id": "",
            "text": _truncate_reference_text(text),
            "review_status": "",
            "resolution": "artifact",
            "origin": origin,
            "support_status": str(record.get("support_status") or ""),
            "is_atomic": bool(record.get("is_atomic", False)),
            "parent_claim_id": parent_uuid,
            "parent_review_status": parent_review_status,
        }
        for ref in matched_refs:
            index[ref] = dict(entry)
    return index


def _resolve_evidence_reference_index(artifacts: dict, ref_ids: set[str]) -> dict:
    """``evidence_registry`` stage output（EvidenceRegistryResult.to_dict()）から
    参照済み ``ev_NNNN`` ID → {text, block_id} を作る。"""
    index: dict[str, dict] = {}
    if not ref_ids:
        return index
    stage = artifacts.get("evidence_registry") if isinstance(artifacts, dict) else None
    records = stage.get("records") if isinstance(stage, dict) else None
    for record in records if isinstance(records, list) else []:
        if not isinstance(record, dict):
            continue
        evidence_id = str(record.get("evidence_id") or "")
        if not evidence_id or evidence_id not in ref_ids:
            continue
        text = str(record.get("evidence_text") or "")
        source = record.get("source")
        block_id = str(source.get("block_id") or "") if isinstance(source, dict) else ""
        index[evidence_id] = {
            "text": text[:_REFERENCE_TEXT_SNIPPET_MAX],
            "block_id": block_id,
        }
    return index


def _derivation_chain_label(chain: dict) -> str:
    teaching_takeaway = str(chain.get("teaching_takeaway") or "").strip()
    if teaching_takeaway:
        return teaching_takeaway[:_REFERENCE_TEXT_SNIPPET_MAX]
    operation = str(chain.get("operation") or "").strip()
    if operation:
        return operation
    chain_type = str(chain.get("chain_type") or "").strip()
    if chain_type:
        return chain_type
    return str(chain.get("derivation_id") or "")


def _derivation_step_label(step: dict, step_id: str) -> str:
    reason = str(step.get("reason") or "").strip()
    if reason:
        return reason[:_REFERENCE_TEXT_SNIPPET_MAX]
    operation = str(step.get("operation") or "").strip()
    return operation or step_id


def _resolve_derivation_reference_index(artifacts: dict, ref_ids: set[str]) -> dict:
    """``derivation_chain`` stage output（DerivationChainResult.to_dict()）から
    参照済み derivation_id / step_id → {label, kind, operation} を作る。

    step は所属する derivation の ``steps`` 配列内にネストされている点に注意。
    """
    index: dict[str, dict] = {}
    if not ref_ids:
        return index
    stage = artifacts.get("derivation_chain") if isinstance(artifacts, dict) else None
    chains = stage.get("chains") if isinstance(stage, dict) else None
    for chain in chains if isinstance(chains, list) else []:
        if not isinstance(chain, dict):
            continue
        derivation_id = str(chain.get("derivation_id") or "")
        if derivation_id and derivation_id in ref_ids:
            index[derivation_id] = {
                "label": _derivation_chain_label(chain),
                "kind": "derivation",
                "operation": str(chain.get("operation") or ""),
            }
        steps = chain.get("steps")
        for step in steps if isinstance(steps, list) else []:
            if not isinstance(step, dict):
                continue
            step_id = str(step.get("step_id") or "")
            if not step_id:
                continue
            # ``step_001`` はチェーン内でしか一意でないため、保存済みの step 行
            # （``knowledge_derivation_steps.agent_step_id``）と graph は
            # ``{derivation_id}:{step_id}`` の合成 ID でも指す。どちらの綴りでも
            # 解決できるようにする（規則の正本は
            # core/knowledge_objects/stable_key.py::derivation_step_agent_id）。
            entry = {
                "label": _derivation_step_label(step, step_id),
                "kind": "step",
                "operation": str(step.get("operation") or ""),
            }
            for key in {step_id, f"{derivation_id}:{step_id}" if derivation_id else step_id}:
                if key in ref_ids:
                    index[key] = dict(entry)
    return index


def _build_graph_reference_index(
    document_id: str, graph_payload: dict, artifacts: dict | None = None
) -> dict:
    """理論グラフの根拠リンク（claim/evidence/derivation）解決用の索引を組み立てる。

    graph_payload（stored / build いずれの経路も可）に現れる参照済み ID のみを対象と
    する。DB / stage_outputs が無い・古い run しか無い場合は該当キーが空 dict になる
    だけで例外を出さない（fail-open）。confidence の生値はここでは扱わない。
    """
    reference_index: dict[str, dict] = {"claims": {}, "evidence": {}, "derivations": {}}
    if not isinstance(graph_payload, dict):
        return reference_index

    claim_ids, evidence_ids, derivation_ids = _collect_graph_reference_ids(graph_payload)

    # artifacts は claim（DB 未解決分の読み時フォールバック）/ evidence / derivation の
    # 3者で共有するので1回だけ読む。呼び出し側が既に読んでいれば渡してもらう
    # （論文層の二重読みをやめる — IK-1207）。
    artifacts = artifacts if isinstance(artifacts, dict) else {}
    if not artifacts and (claim_ids or evidence_ids or derivation_ids):
        try:
            artifacts = document_run_artifacts(document_id)
        except Exception:
            artifacts = {}

    if claim_ids:
        try:
            reference_index["claims"] = _resolve_claim_reference_index(
                document_id, claim_ids, artifacts
            )
        except Exception:
            logger.debug(
                "reference_index: claim resolution failed for document %s", document_id, exc_info=True
            )

    if evidence_ids or derivation_ids:
        if evidence_ids:
            try:
                reference_index["evidence"] = _resolve_evidence_reference_index(artifacts, evidence_ids)
            except Exception:
                logger.debug(
                    "reference_index: evidence resolution failed for document %s", document_id, exc_info=True
                )
        if derivation_ids:
            try:
                reference_index["derivations"] = _resolve_derivation_reference_index(artifacts, derivation_ids)
            except Exception:
                logger.debug(
                    "reference_index: derivation resolution failed for document %s", document_id, exc_info=True
                )

    return reference_index


def _save_component_graph(course_id: str, document_id: str, graph: dict, user_id: str | None) -> None:
    session = _pg_session()
    try:
        session.execute(
            sa_text("""
                INSERT INTO theory_component_graphs (
                    course_id, document_id, scope, graph_json, validation_results, updated_by
                )
                VALUES (
                    :course_id, :document_id, CAST(:scope AS jsonb), CAST(:graph_json AS jsonb),
                    CAST(:validation_results AS jsonb), CAST(:updated_by AS uuid)
                )
                ON CONFLICT (document_id)
                DO UPDATE SET
                    course_id = EXCLUDED.course_id,
                    scope = EXCLUDED.scope,
                    graph_json = EXCLUDED.graph_json,
                    validation_results = EXCLUDED.validation_results,
                    updated_by = EXCLUDED.updated_by,
                    updated_at = now()
            """),
            {
                "course_id": course_id,
                "document_id": document_id,
                "scope": json.dumps(graph.get("scope") or {"level": "paper"}, ensure_ascii=False),
                "graph_json": json.dumps(graph, ensure_ascii=False),
                "validation_results": json.dumps(graph.get("validation_results") or [], ensure_ascii=False),
                "updated_by": user_id,
            },
        )
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()





def _claim_item(name: str, support_status: str, evidence_claims: list[str], description: str = "", concept_type: str = "Concept") -> dict:
    return {
        "label": name,
        "name": name,
        "type": concept_type,
        "concept_type": concept_type,
        "description": description,
        "support_status": support_status or "source_backed",
        "evidence_claims": evidence_claims,
        "source_refs": [],
        "needs_source": support_status in {"domain_inferred", "design_inferred"},
    }


def _condition_item(name: str, support_status: str, evidence_claims: list[str], description: str = "") -> dict:
    return {
        "label": name,
        "condition": name,
        "description": description,
        "support_status": support_status or "source_backed",
        "evidence_claims": evidence_claims,
        "source_refs": [],
        "needs_source": support_status in {"domain_inferred", "design_inferred"},
    }


def _normalize_internal_flow(value: Any) -> list[dict]:
    if not isinstance(value, list):
        return []
    normalized: list[dict] = []
    for item in value:
        if isinstance(item, dict):
            step = {
                "from": str(item.get("from") or item.get("source") or ""),
                "to": str(item.get("to") or item.get("target") or ""),
            }
            description = str(item.get("description") or item.get("step") or "").strip()
            if description:
                step["description"] = description
            if step["from"] or step["to"] or step.get("description"):
                normalized.append(step)
        elif isinstance(item, str):
            text = item.strip()
            if text:
                normalized.append({"from": "", "to": "", "description": text})
    return normalized


def _normalize_component_candidate(
    raw: dict,
    document_id: str,
    section_id: str,
    section_chunks: list[dict],
    claims: list[ClaimOut],
    strict: bool = True,
) -> dict | None:
    if not isinstance(raw, dict):
        raise ValueError("component item must be an object")
    name = str(raw.get("name") or "").strip()
    if not name:
        raise ValueError("component missing required fields: name")
    if _PROHIBITED_COMPONENT_NAME_RE.search(name):
        raise ValueError(f"prohibited component name: {name}")
    evidence_claims_raw = [str(cid) for cid in raw.get("evidence_claims", []) if str(cid)]
    valid_claim_ids = {claim.claim_id for claim in claims}
    unknown_evidence = set(evidence_claims_raw) - valid_claim_ids
    if unknown_evidence:
        msg = f"component '{name}' references unknown evidence_claims: {sorted(unknown_evidence)[:10]}"
        if strict:
            raise ValueError(msg)
        logger.warning("Component validation: %s (filtering unknown claims)", msg)
    evidence_claims = [cid for cid in evidence_claims_raw if cid in valid_claim_ids]
    if not evidence_claims and not strict:
        evidence_claims = [claim.claim_id for claim in claims[:3]]
    if not evidence_claims:
        raise ValueError("component missing required fields: evidence_claims")
    source_scope = {
        "level": "section" if _section_title_for_chunk(section_chunks[0]) else "chunk_group",
        "document_id": document_id,
        "section_id": section_id,
        "section_title": _section_title_for_chunk(section_chunks[0]) if section_chunks else "",
        "chunks": [c["id"] for c in section_chunks],
        "pages": sorted({p for c in section_chunks for p in (c.get("page_start"), c.get("page_end")) if p is not None}),
        "equations": [str(eq) for eq in raw.get("equations", []) if str(eq)] if isinstance(raw.get("equations"), list) else [],
        "claims": evidence_claims,
    }

    def normalize_items(field: str) -> list[dict]:
        items = raw.get(field) if isinstance(raw.get(field), list) else []
        normalized = []
        for item in items[:8]:
            if not isinstance(item, dict):
                continue
            item_claims_raw = [str(cid) for cid in item.get("evidence_claims", []) if str(cid)]
            unknown_item = set(item_claims_raw) - valid_claim_ids
            if unknown_item:
                logger.warning(
                    "Component validation: item '%s' in field '%s' references unknown evidence_claims: %s",
                    str(item.get("name") or "")[:60],
                    field,
                    sorted(unknown_item)[:5],
                )
            item_claims = [cid for cid in item_claims_raw if cid in valid_claim_ids]
            name_value = str(item.get("name") or item.get("label") or item.get("condition") or "").strip()
            if not name_value:
                continue
            support = str(item.get("support_status") or "source_backed")
            if support not in _SUPPORT_STATUS_VALUES:
                raise ValueError(f"invalid support_status: {support}")
            # description is optional — empty string is accepted (#198)
            description = str(item.get("description") or "")
            if field in ("preconditions", "cautions"):
                normalized.append(_condition_item(name_value, support, item_claims or evidence_claims[:1], description))
            else:
                normalized.append(_claim_item(
                    name_value,
                    support,
                    item_claims or evidence_claims[:1],
                    description,
                    str(item.get("concept_type") or item.get("type") or "Concept"),
                ))
        return normalized

    inputs = normalize_items("inputs")
    outputs = normalize_items("outputs")
    preconditions = normalize_items("preconditions")
    cautions = normalize_items("cautions")
    dependencies = normalize_items("dependencies")
    internal_flow = _normalize_internal_flow(raw.get("internal_flow"))

    component_type = str(raw.get("component_type") or "").strip()
    if not component_type:
        raise ValueError("component missing required fields: component_type")

    # Type-specific meaningful field check (#197)
    required_any = _MEANINGFUL_REQUIREMENTS_BY_TYPE.get(
        component_type,
        ["inputs", "outputs", "preconditions", "cautions", "dependencies"],
    )
    field_values: dict[str, list] = {
        "inputs": inputs,
        "outputs": outputs,
        "preconditions": preconditions,
        "cautions": cautions,
        "dependencies": dependencies,
        "internal_flow": internal_flow,
    }
    if not any(field_values.get(f) for f in required_any):
        raise ValueError(
            f"component type {component_type!r} has none of the required fields: {required_any!r}"
        )

    maturity_level = str(raw.get("maturity_level") or "").strip()
    if not maturity_level:
        raise ValueError("component missing required fields: maturity_level")
    maturity_source = str(raw.get("maturity_source") or "llm_proposed").strip()
    review_status = str(raw.get("review_status") or "teacher_review_required").strip()
    if review_status == "teacher_approved":
        raise ValueError("LLM-created components cannot be teacher_approved")
    return {
        "name": name,
        "component_type": component_type,
        "summary": str(raw.get("summary") or ""),
        "status": "candidate",
        "source_scope": source_scope,
        "evidence_claims": evidence_claims,
        "maturity_level": maturity_level,
        "maturity_source": maturity_source,
        "review_status": review_status or "teacher_review_required",
        "source_chunks": [_source_ref_for_chunk(c) for c in section_chunks],
        "inputs": inputs,
        "outputs": outputs,
        "preconditions": preconditions,
        "cautions": cautions,
        "constraints": [],
        "invalid_conditions": cautions,
        "dependencies": dependencies,
        "internal_flow": internal_flow,
        "connectors": raw.get("connectors") if isinstance(raw.get("connectors"), dict) else {
            "requires_before_use": [], "can_accept": [], "can_output_to": [], "may_conflict_with": [],
        },
        "blackbox_policy": {
            "default_level": "summary",
            "expand_if_unlearned": True,
            "requires_source_display": True,
            "io_summary": str(raw.get("io_summary") or ""),
        },
    }




@router.get("/documents/{document_id}/chunks/{chunk_id}/claims", response_model=list[ClaimOut])
def list_chunk_claims(
    document_id: str,
    chunk_id: str,
    current_user: dict = Depends(_require_teacher),
) -> list[ClaimOut]:
    _ensure_document_viewable(document_id, current_user)
    claims = _claim_rows_for_chunk(chunk_id)
    if claims:
        return claims
    return _claim_rows_for_document(document_id)


@router.get("/documents/{document_id}/structure")
def get_document_structure(
    document_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    chunks = _ensure_document_viewable(document_id, current_user)
    return {"document_id": document_id, "document_structure": build_document_structure(chunks)}


@router.patch("/claims/{claim_id}", response_model=ClaimOut)
def update_claim(
    claim_id: str,
    body: ClaimUpsertRequest,
    current_user: dict = Depends(_require_teacher),
) -> ClaimOut:
    payload = _dump_model(body)
    if payload.get("claim_type") not in _CLAIM_TYPES:
        raise HTTPException(status_code=422, detail="Invalid claim_type")
    session = _pg_session()
    try:
        existing = session.execute(
            sa_text("SELECT document_id::text, review_status FROM theory_claims_live WHERE id = CAST(:claim_id AS uuid)"),
            {"claim_id": claim_id},
        ).fetchone()
    finally:
        session.close()
    if not existing:
        raise HTTPException(status_code=404, detail="Claim not found")
    _ensure_document_editable(existing[0] or "", current_user)
    # 提案 C2: concepts の正規化は document の分野へ係留する（分野が空なら正規化せず
    # 元の名前をそのまま保存する。既定カートリッジの別名表で書き換えない）。
    claim_cartridge_id, claim_teacher_aliases = _concept_normalization_context(existing[0] or "")
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                UPDATE theory_claims
                SET source_scope = CAST(:source_scope AS jsonb),
                    claim_type = :claim_type,
                    text = :text,
                    normalized_text = :normalized_text,
                    concepts = CAST(:concepts AS jsonb),
                    equation = CAST(:equation AS jsonb),
                    support_status = :support_status,
                    evidence_text = :evidence_text,
                    review_status = :review_status,
                    updated_at = now()
                WHERE id = CAST(:claim_id AS uuid)
                RETURNING id, document_id::text, chunk_id, source_scope, claim_type, text,
                          normalized_text, concepts, equation, support_status, evidence_text,
                          review_status, created_by, created_at, updated_at
            """),
            {
                "claim_id": claim_id,
                "source_scope": json.dumps(payload.get("source_scope") or {}, ensure_ascii=False),
                "claim_type": payload.get("claim_type") or "diagnostic_claim",
                "text": payload.get("text") or "",
                "normalized_text": payload.get("normalized_text") or payload.get("text") or "",
                "concepts": json.dumps(
                    normalize_concepts(
                        payload.get("concepts") or [],
                        claim_cartridge_id,
                        teacher_aliases=claim_teacher_aliases,
                    ),
                    ensure_ascii=False,
                ),
                "equation": json.dumps(payload.get("equation") or {}, ensure_ascii=False),
                "support_status": payload.get("support_status") or "source_backed",
                "evidence_text": payload.get("evidence_text") or "",
                "review_status": payload.get("review_status") or "teacher_review_required",
            },
        ).fetchone()
        session.commit()
        updated = _row_to_claim(row)
        _apply_claim_review_side_effects(
            claim_id, existing[1], updated, current_user.get("id"),
            fallback_document_id=existing[0] or "",
        )
        return updated
    except Exception:
        session.rollback()
        logger.exception("Failed to update claim %s", claim_id)
        raise HTTPException(status_code=500, detail="Failed to update claim")
    finally:
        session.close()


def _apply_claim_review_side_effects(
    claim_id: str,
    old_review_status: str | None,
    updated: ClaimOut,
    user_id: str | None,
    *,
    fallback_document_id: str = "",
    audit_metadata: dict | None = None,
) -> None:
    """claim の review_status 遷移に伴う共通副作用（監査・却下伝播・R層フック）。

    フル upsert（`update_claim`）と遷移専用 API（`review_claim`）の両方が使う
    （グラフ対話レビュー設計書 §4 — 二重実装しない）。遷移が無ければ何もしない。

    ``audit_metadata`` は監査 metadata へそのまま載せる追加ブロック（是正 F11 / A-04 の
    `decision_context` 用の加算的な口）。却下伝播・R層フックには影響しない。
    """
    if (old_review_status or "") == updated.review_status:
        return
    _record_review_event(
        AUDIT_ENTITY_CLAIM, claim_id, old_review_status or "", updated.review_status,
        user_id, audit_metadata or None,
    )
    if updated.review_status == "rejected":
        _propagate_rejected_claim(claim_id)
    # R層: claim が承認済みへ遷移したら再構成 item のオーサリングを非同期起動する
    # （best-effort。失敗はチャット/編集を止めない）。トリガー詳細は設計 §5 の未決事項。
    elif updated.review_status in ("teacher_approved", "teacher_reviewed", "endorsed"):
        try:
            from core.reconstruction.worker import maybe_schedule_item_authoring

            maybe_schedule_item_authoring(updated.document_id or fallback_document_id or "")
        except Exception:
            logger.debug("reconstruction authoring scheduling skipped", exc_info=True)


# claim レビュー遷移の許可語彙（グラフ対話レビュー設計書 §4。これ以外は 422）。
_CLAIM_REVIEW_STATUSES = ("teacher_approved", "rejected", "needs_revision", "teacher_review_required")

# 「人間の判断」とみなす component の review_status（stored graph の焼き込み値より
# live 値を優先する対象。導出語彙 source_backed / review_required は含めない）。
_HUMAN_REVIEW_DECISION_STATUSES = ("teacher_approved", "teacher_reviewed", "endorsed", "rejected", "needs_revision")


class ClaimReviewRequest(BaseModel):
    review_status: str


@router.post("/claims/{claim_id}/review", response_model=ClaimOut)
def review_claim(
    claim_id: str,
    body: ClaimReviewRequest,
    current_user: dict = Depends(_require_teacher),
) -> ClaimOut:
    """claim の review_status だけを遷移する（本文フィールドは一切変更しない）。

    グラフ対話レビュー画面の claim 承認の実体（設計書 §4）。フル upsert の
    `PATCH /claims/{id}` を画面から使うと、画面が読み込んだ時点の本文で同時編集を
    巻き戻す事故経路になるため、遷移専用に分離した。副作用（監査・却下伝播・
    承認時の R層 item オーサリング起動）は `_apply_claim_review_side_effects` で
    フル upsert と共通（GR4）。
    """
    review_status = (body.review_status or "").strip()
    if review_status not in _CLAIM_REVIEW_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid review_status")
    # 非 UUID の claim_id（agent 側 ID 等）は CAST で DataError → 500 になるため
    # 事前に 404 へ落とす（2026-08-29 レビュー是正）。
    if not _is_db_uuid(claim_id):
        raise HTTPException(status_code=404, detail="Claim not found")
    session = _pg_session()
    try:
        existing = session.execute(
            sa_text("SELECT document_id::text, review_status FROM theory_claims_live WHERE id = CAST(:claim_id AS uuid)"),
            {"claim_id": claim_id},
        ).fetchone()
    finally:
        session.close()
    if not existing:
        raise HTTPException(status_code=404, detail="Claim not found")
    _ensure_document_editable(existing[0] or "", current_user)
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                UPDATE theory_claims
                SET review_status = :review_status,
                    updated_at = now()
                WHERE id = CAST(:claim_id AS uuid)
                RETURNING id, document_id::text, chunk_id, source_scope, claim_type, text,
                          normalized_text, concepts, equation, support_status, evidence_text,
                          review_status, created_by, created_at, updated_at
            """),
            {"claim_id": claim_id, "review_status": review_status},
        ).fetchone()
        session.commit()
    except Exception:
        session.rollback()
        logger.exception("Failed to review claim %s", claim_id)
        raise HTTPException(status_code=500, detail="Failed to review claim")
    finally:
        session.close()
    if not row:
        # 存在チェックと UPDATE の間に行が消えた場合（TOCTOU）は 500 でなく 404。
        raise HTTPException(status_code=404, detail="Claim not found")
    updated = _row_to_claim(row)
    # 改訂原則1（DC1）: 単発の確定でも「何が選べて・誰がどこから覆せるか」を記帳する
    # （是正 A-04 / F-18）。却下（rejected）へ遷移する場合は代替が「再検討へ戻す」側に
    # なるので、画面に出ていない `reject` を代替として書かない。
    claim_alternatives: tuple[str, ...] = (
        (decision_context.ALT_RECONSIDER, decision_context.ALT_SKIP_STEP)
        if review_status == "rejected"
        else (
            decision_context.ALT_RECONSIDER,
            decision_context.ALT_REJECT,
            decision_context.ALT_SKIP_STEP,
        )
    )
    _apply_claim_review_side_effects(
        claim_id, existing[1], updated, current_user.get("id"),
        fallback_document_id=existing[0] or "",
        audit_metadata=_single_review_audit_metadata(
            decision_context.BASIS_CLAIM_REVIEW_SINGLE,
            entity_id=claim_id,
            reopen_path=_CLAIM_REOPEN_PATH,
            # 同じ遷移専用 API で他の語彙へ戻せる（行は消さない）。
            reopen_statuses=tuple(
                s for s in _CLAIM_REVIEW_STATUSES if s != review_status
            ),
            # claim の承認画面（グラフ対話レビューの根拠 claim 行）が示す面は、
            # その claim の出所（document）と支持状態。本文・confidence は載せない。
            grounds={
                "document_id": str(updated.document_id or existing[0] or ""),
                "support_status": str(updated.support_status or ""),
            },
            alternatives=claim_alternatives,
        ),
    )
    return updated


@router.get("/documents/{document_id}/sections/{section_id}/components", response_model=list[TheoryComponentOut])
def list_section_components(
    document_id: str,
    section_id: str,
    current_user: dict = Depends(_require_teacher),
) -> list[TheoryComponentOut]:
    _ensure_document_viewable(document_id, current_user)
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text(_select_components_sql(
                "source_scope->>'document_id' = :document_id AND source_scope->>'section_id' = :section_id"
            )),
            {"document_id": document_id, "section_id": section_id},
        ).fetchall()
        components = [_row_to_out(row) for row in rows]
        return components if components else _components_for_document(document_id)
    finally:
        session.close()



_NODE_LABEL_KEYS = ("label", "display_label", "visual_label")


def mask_equation_ids_in_label(text: str, equation_records: dict) -> str:
    """ノードの表示ラベル中の式 ID（``eq_…``）を印字番号「式 (12)」/「番号なしの式」に置き換える。

    PL7 / #308: 式の詳細層のラベルは A層が ``Define eq_blk_004_0084`` の形で焼き込むため、
    graph_json は書き換えず読み時に表示だけを直す（第 14 周 brain-te03 seq3/seq7）。
    """
    from core.theory_modules.schema import mask_internal_ids_readable

    # 番号なしの式は左辺の記号を添え、同名の「Define 番号なしの式」を区別できるようにする
    # （第 15 周 te-02 seq15）。途中切れの ID も末尾ごと置き換える。
    return mask_internal_ids_readable(text, equation_records)


def equation_semantics_artifacts(document_id: str) -> dict:
    """採用 run の ``equation_semantics`` の生成ログだけを読む（IK-1252・テストの差し替え口）。"""
    from core.document_pipeline.persistence import document_run_artifacts as _stage_artifacts

    return _stage_artifacts(document_id, stages=("equation_semantics",)) or {}


def _equation_records_for_document(document_id: str, artifacts: dict | None = None) -> dict:
    """``equation_semantics`` の記録を ``equation_id`` で引く索引（取れなければ空・fail-soft）。"""
    if artifacts is None:
        # 式の記録だけが要る — equation_semantics の 1 stage だけを読む（IK-1252: 全 stage を
        # 読むと式の多い論文で数十 MB を毎回組み立てていた）。
        try:
            artifacts = equation_semantics_artifacts(document_id) or {}
        except Exception:
            logger.debug("equation records unavailable for document %s", document_id, exc_info=True)
            artifacts = {}
    payload = artifacts.get("equation_semantics") if isinstance(artifacts.get("equation_semantics"), dict) else {}
    records: dict = {}
    for record in (payload.get("records") or payload.get("equations") or []):
        if isinstance(record, dict) and record.get("equation_id"):
            records.setdefault(str(record["equation_id"]), record)
    return records


def _teacher_token_replacer(equation_records: dict):
    """教員向け射影の ``token_replacer``: 式 ID は印字番号「式 (12)」/「番号なしの式」へ、
    それ以外は ``None``（射影の既定語「（本文を特定できない要素）」）を返す（PL7 / TM10）。"""
    from core.theory_modules.schema import UNNUMBERED_EQUATION_TEXT, equation_display_name

    records = equation_records or {}

    def _replace(token: str) -> str | None:
        key = str(token or "").rstrip("_.-")
        record = records.get(key) or records.get(f"eq_{key}")
        if record:
            return equation_display_name(record)
        if re.match(r"^(?:eq[_\-]|eqcand_|tex_)", key, re.IGNORECASE):
            return UNNUMBERED_EQUATION_TEXT
        return None

    return _replace


def project_teacher_dto(document_id: str, payload: Any, *, artifacts: dict | None = None) -> Any:
    """教員向けの名指しの面の DTO を表示投影に通す（DP7）。

    数値キー（TM6 ∪ PL4）を落とし、表示文に埋め込まれた内部 ID を式の印字番号か
    「（本文を特定できない要素）」へ置き換える。番地キー（``*_id`` / ``*_key`` 等）は
    画面遷移に要るので残す。射影が失敗しても応答は止めない（DP6）。
    """
    from core.display_projection import project_for_teacher

    records: dict = {}
    try:
        records = _equation_records_for_document(document_id, artifacts)
        replacer = _teacher_token_replacer(records)
    except Exception:
        logger.debug("teacher projection: equation records unavailable", exc_info=True)
        replacer = None
    try:
        projected = project_for_teacher(payload, token_replacer=replacer)
    except Exception:  # noqa: BLE001 — DP6
        logger.warning("teacher display projection failed for document %s", document_id, exc_info=True)
        return payload
    try:
        return _mask_named_equation_ids(projected, records)
    except Exception:  # noqa: BLE001 — DP6
        logger.debug("teacher projection: named equation id masking failed", exc_info=True)
        return projected


def _mask_named_equation_ids(payload: Any, records: dict) -> Any:
    """TeX ラベル由来の式 ID（``eq_delta_b_flamingo`` — 数字を含まないので統合語彙に当たらない）を、
    その文書の式の記録にある ID に限って表示文から印字番号へ置き換える（番地キーは残す）。"""
    from core.display_projection import is_address_key, is_address_value
    from core.theory_modules.schema import equation_display_name

    named = sorted(
        (eid for eid in (records or {}) if eid and not any(ch.isdigit() for ch in eid)),
        key=len,
        reverse=True,
    )
    if not named:
        return payload
    pattern = re.compile(r"(?<![A-Za-z0-9_])(?:" + "|".join(re.escape(e) for e in named) + r")(?![A-Za-z0-9_])")

    def _walk(value: Any, key: Any) -> Any:
        if isinstance(value, dict):
            return {k: _walk(v, k) for k, v in value.items()}
        if isinstance(value, list):
            return [_walk(v, key) for v in value]
        if isinstance(value, str) and not is_address_key(key) and not is_address_value(value):
            if value in records:
                # 値全体が式 ID 1 つ（番地の列）のときは表示文のキーでだけ置き換える。
                from core.display_projection import is_display_key

                return equation_display_name(records[value]) if is_display_key(key) else value
            return pattern.sub(lambda m: equation_display_name(records.get(m.group(0))), value)
        return value

    return _walk(payload, None)


#: A層の ``visual_label`` 2 行目（``入力 → 出力``）は 30 字で切られており、内部 ID の
#: 切れ端（``synth_claim_0013 → clai``）が残る。読めない 2 行目は落として動詞だけにする。
_VISUAL_FLOW_CUT_LENGTH = 30


def _readable_visual_label(value: str, equation_records: dict) -> str:
    from core.display_projection import UNIDENTIFIED_ELEMENT_TEXT, contains_internal_id
    from core.theory_modules.schema import contains_internal_id as tm_contains_internal_id
    from core.theory_modules.schema import mask_internal_ids_readable

    lines = str(value or "").split("\n")
    head = mask_internal_ids_readable(lines[0], equation_records)
    if len(lines) < 2:
        return head
    flow = "\n".join(lines[1:])
    if not (contains_internal_id(flow) or tm_contains_internal_id(flow)):
        return f"{head}\n{flow}" if head else flow
    masked = mask_internal_ids_readable(flow, equation_records)
    if not masked or UNIDENTIFIED_ELEMENT_TEXT in masked or len(flow) >= _VISUAL_FLOW_CUT_LENGTH:
        return head
    return f"{head}\n{masked}" if head else masked


#: 式の詳細ノードの表示名に挙げる式の上限（超えた分は「ほか」）。
_DETAIL_LABEL_OBJECTS_MAX = 2
_DETAIL_LABEL_OBJECT_LATEX_MAX = 28


def _detail_operation_label(operation: Any) -> str:
    """工程の日本語名（``element_vocab.OPERATION_LABELS`` の 1 表。無ければ先頭語で引き直す）。"""
    from core.element_vocab import operation_label

    op = str(operation or "").strip()
    if not op:
        return ""
    label = operation_label(op)
    if label:
        return label
    return operation_label(op.lower().replace("-", "_").split("_", 1)[0])


def _detail_equation_object(record: Any) -> str:
    """式 1 つの短い呼び名（``$…$`` 付き）。印字番号 → 定義する記号 → 式本文の先頭。内部 ID は出さない。"""
    from core.display_projection import contains_internal_id
    from core.graph_paper_layer.schema import (
        equation_defined_symbols,
        equation_display_label,
        equation_latex_snippet,
    )
    from core.theory_modules.schema import has_printed_label

    if not isinstance(record, dict):
        return ""
    if has_printed_label(record):
        label = equation_display_label(record)
        return "" if contains_internal_id(label) else label
    symbols = [sym for sym in equation_defined_symbols(record) if sym and not contains_internal_id(sym)]
    if symbols:
        return "、".join(f"${sym}$" for sym in symbols[:_DETAIL_LABEL_OBJECTS_MAX])
    snippet = equation_latex_snippet(record, _DETAIL_LABEL_OBJECT_LATEX_MAX)
    return "" if contains_internal_id(snippet) else snippet


def readable_detail_node_label(node: dict, equation_records: dict) -> tuple[str, str]:
    """式の詳細ノードの表示名 ``(display_label, visual_label)``（IK-1245）。

    A層は ``Define eq_tex_b40`` / ``Derive result eq_…`` の英語の工程名 + 式 ID を焼き込み、
    読み時の ID 置換だけでは「Define 番号なしの式」「導出: result 番号なしの式」が数百並んだ。
    工程は ``element_vocab.OPERATION_LABELS`` の日本語、式は論文層の正本
    （印字番号 → 定義する記号 → 式本文の先頭）で呼ぶ。工程の訳が無いノードは ``("", "")``
    （呼び出し側は従来の置換に任せる）。graph_json は書き換えない（読み時の射影）。
    """
    from core.theory_modules.schema import plain_math

    op_label = _detail_operation_label(node.get("operation"))
    if not op_label:
        return "", ""
    objects: list[str] = []
    for key in ("output_equation_ids", "definition_equation_ids", "input_equation_ids"):
        ids = node.get(key) if isinstance(node.get(key), list) else []
        for eq_id in ids:
            text = _detail_equation_object(equation_records.get(str(eq_id)))
            if text and text not in objects:
                objects.append(text)
        if objects:
            break
    shown = objects[:_DETAIL_LABEL_OBJECTS_MAX]
    more = " ほか" if len(objects) > len(shown) else ""
    display = f"{op_label}: {'、'.join(shown)}{more}" if shown else op_label
    visual = plain_math(display) if shown else op_label
    return display, visual


def _mask_node_equation_ids(document_id: str, graph: dict) -> None:
    nodes = graph.get("nodes") if isinstance(graph.get("nodes"), list) else []
    _attach_detail_node_display_labels(document_id, nodes)
    from core.display_projection import contains_internal_id
    from core.theory_modules.schema import EQUATION_ID_TOKEN_RE
    from core.theory_modules.schema import contains_internal_id as tm_contains_internal_id

    def _has_id(value: Any) -> bool:
        text = str(value or "")
        return bool(EQUATION_ID_TOKEN_RE.search(text)) or contains_internal_id(text) or tm_contains_internal_id(text)

    if not any(isinstance(n, dict) and any(_has_id(n.get(k)) for k in _NODE_LABEL_KEYS) for n in nodes):
        return
    records = _equation_records_for_document(document_id)
    for node in nodes:
        if not isinstance(node, dict):
            continue
        for key in _NODE_LABEL_KEYS:
            value = node.get(key)
            if not isinstance(value, str) or not _has_id(value):
                continue
            if key == "visual_label":
                node[key] = _readable_visual_label(value, records)
            else:
                node[key] = mask_equation_ids_in_label(value, records)


def _attach_detail_node_display_labels(document_id: str, nodes: list) -> None:
    """式の詳細層のノードに日本語の表示名を付ける（IK-1245・読み時の射影）。"""
    detail = [
        n for n in nodes
        if isinstance(n, dict) and str(n.get("graph_layer") or "") == "equation_detail" and n.get("operation")
    ]
    if not detail:
        return
    records = _equation_records_for_document(document_id)
    for node in detail:
        display, visual = readable_detail_node_label(node, records)
        if not display:
            continue
        node["label"] = display
        node["display_label"] = display
        node["visual_label"] = visual
        node["operation_label"] = _detail_operation_label(node.get("operation"))


def _attach_main_stage_display_labels(graph: dict, components: list) -> None:
    """主グラフのノードに日本語の段名の ``display_label`` と全文の ``description`` を付ける。

    #308 の規律で main の ``label`` は英語の stage 名のまま（不変）。表示用に
    ``element_vocab.THEORY_STAGE_LABELS`` の訳語を ``display_label`` に置き、A層が 80 字で
    切った説明の代わりに代表部品の要約の全文を ``description`` に載せる（切り詰めは UI 側。
    第 15 周 product seq146）。graph_json は書き換えない（読み時の射影）。
    """
    from core.element_vocab import THEORY_STAGE_DISPLAY_TO_KEY, THEORY_STAGE_LABELS
    from core.text_excerpt import looks_like_tex_math
    from core.theory_modules.schema import mask_internal_ids_readable

    summary_by_id: dict[str, str] = {}
    for component in components or []:
        cid = str(getattr(component, "id", "") or "")
        summary = str(getattr(component, "summary", "") or "").strip()
        if cid and summary:
            summary_by_id[cid] = summary
        scope = getattr(component, "source_scope", None)
        legacy_ids = scope.get("legacy_ids") if isinstance(scope, dict) else getattr(scope, "legacy_ids", None)
        for legacy in (legacy_ids if isinstance(legacy_ids, list) else []):
            if summary and legacy:
                summary_by_id.setdefault(str(legacy), summary)
    for node in graph.get("nodes") or []:
        if not isinstance(node, dict) or str(node.get("graph_layer") or "main") != "main":
            continue
        key = THEORY_STAGE_DISPLAY_TO_KEY.get(str(node.get("label") or "").strip().lower())
        stage_ja = THEORY_STAGE_LABELS.get(key or str(node.get("theory_stage") or ""))
        if stage_ja:
            theory_object = mask_internal_ids_readable(node.get("theory_object") or "")
            if "\\" in theory_object or "$" in theory_object or looks_like_tex_math(theory_object):
                # 主グラフの表示ラベルはプレーンテキストで描かれる（キャンバス・チップ）。生 TeX
                # （``M_{\mathrm{PISN}}``）は理論モジュールと同じ規則で読める形へ落とす。
                from core.theory_modules.builder import plain_math

                theory_object = plain_math(theory_object)
            node["display_label"] = f"{stage_ja}: {theory_object}" if theory_object else stage_ja
        rep = str(node.get("representative_component_id") or "")
        full = summary_by_id.get(rep, "")
        current = str(node.get("description") or "").strip()
        if full and (not current or (len(full) > len(current) and full.startswith(current.rstrip(".…")[:40]))):
            node["description"] = full


def _graph_analysis_degradation(document_id: str) -> dict:
    """採用 run の縮退の事実 ``{status, facts}``（IK-0715・グラフレビューのバナー用）。

    判定は ``core.analysis_degradation`` の 1 関数だけが持つ（教材行のチップ・G層と同じ）。
    採用 run の artifact まで読むので、完了時スナップショットの無い旧 run でも導ける。
    読めなければ ``unchecked``（バナーは出ない・グラフ表示は止めない）。
    """
    from core import analysis_degradation as degradation_core
    from core.document_pipeline.persistence import resolve_artifact_runs

    session = None
    try:
        session = _pg_session()
        doc_id = str(document_id or "").strip()
        # 完了時に書かれた縮退のスナップショットがあれば生成ログを読まない（IK-1207:
        # 理論操作グラフの生成ログは 1 本で数百 MB になり得る）。スナップショットの無い
        # 旧 run だけ、従来どおり生成ログを読んで導出する（情報を落とさない）。
        entry = resolve_artifact_runs(session, [doc_id], stages=()).get(doc_id) or {}
        stage_outputs = entry.get("stage_outputs") or {}
        if degradation_core.DEGRADATION_KEY not in stage_outputs:
            # 旧 run: 生成ログ以外の stage は丸ごと、理論操作グラフの生成ログは判定に使う部分
            # （validation_issues ほか）だけを読む — ノード・辺の配列は判定に使わないのに
            # 数百 MB になる（IK-1207 の残り / IK-1252）。
            from core.document_pipeline.persistence import GRAPH_LOG_STAGES

            entry = resolve_artifact_runs(session, [doc_id], exclude_stages=GRAPH_LOG_STAGES).get(doc_id) or {}
            stage_outputs = dict(entry.get("stage_outputs") or {})
            run_id = str(entry.get("run_id") or "")
            if run_id:
                artifacts = dict(stage_outputs.get("_artifacts") or {})
                rows = session.execute(
                    sa_text(
                        "SELECT stage, payload - 'nodes' - 'edges' FROM document_analysis_artifacts "
                        "WHERE run_id = CAST(:run_id AS uuid) AND stage = ANY(:stages)"
                    ),
                    {"run_id": run_id, "stages": list(GRAPH_LOG_STAGES)},
                ).fetchall()
                for stage, payload in rows:
                    if isinstance(payload, dict):
                        artifacts[str(stage)] = payload
                stage_outputs["_artifacts"] = artifacts
        summary = degradation_core.summarize_run_degradation(stage_outputs)
    except Exception:  # noqa: BLE001 — 事実が引けなくてもグラフは出す
        logger.debug("component-graph: degradation unavailable for %s", document_id, exc_info=True)
        summary = {}
    finally:
        if session is not None:
            try:
                session.close()
            except Exception:  # noqa: BLE001
                pass
    return degradation_core.public_view(summary)


@router.get("/documents/{document_id}/component-graph", response_model=ComponentGraphResponse)
def get_component_graph(
    document_id: str,
    current_user: dict = Depends(_require_teacher),
) -> ComponentGraphResponse:
    _ensure_document_viewable(document_id, current_user)
    components = _components_for_document(document_id)
    stored_graph = _normalize_stored_component_graph(document_id, _stored_component_graph(document_id), components)
    if stored_graph:
        _mask_node_equation_ids(document_id, stored_graph)
        _attach_main_stage_display_labels(stored_graph, components)
        stored_graph["reference_index"] = _build_graph_reference_index(document_id, stored_graph)
        response = ComponentGraphResponse(**project_teacher_dto(document_id, stored_graph))
    else:
        payload = _build_component_graph_payload(document_id, components)
        payload["reference_index"] = _build_graph_reference_index(document_id, payload)
        response = ComponentGraphResponse(**project_teacher_dto(document_id, payload))
    # IK-0715: 表示投影の外で付ける（事実文は投影の置き換え対象ではない）。
    response.analysis_degradation = _graph_analysis_degradation(document_id)
    # IK-1207: 同じ工程の重複から同じ受け手への線を畳んだときの事実文（数は書かない）。
    if stored_graph and (stored_graph.get("edge_folding") or {}).get("folded"):
        from core.component_graph_read import FACT_EDGES_FOLDED

        response.edge_folding_fact = FACT_EDGES_FOLDED
    return response


# ---------------------------------------------------------------------------
# 論文層（Paper Layer） — 正本: docs/features/graph_paper_layer_design.md
# ---------------------------------------------------------------------------

_PAPER_LAYER_FAILURE_FACT = "論文層の導出に失敗したため表示できません。"


def _build_paper_layer_payload(
    graph: dict,
    artifacts: dict,
    *,
    figure_rows: list[dict],
    explanation_rows: list[dict],
    extra_facts: list[str] | None = None,
) -> dict:
    """core の純関数 ``build_paper_layer`` への薄い間接層。

    ``core.graph_paper_layer`` は別モジュールとして着地するため import は遅延させる
    （route モジュールの import がその着地に依存しないようにする）。テストはこの関数を
    monkeypatch して builder を差し替える。
    """
    from core.graph_paper_layer import build_paper_layer

    return build_paper_layer(
        graph,
        artifacts,
        figure_rows=figure_rows,
        explanation_rows=explanation_rows,
        extra_facts=extra_facts,
    )


def _paper_layer_figure_rows(document_id: str) -> list[dict]:
    """document_figures の抽出済み行（図→ノード照合と db_id 付与に使う）。

    取得失敗は例外にせず空リストへ縮退する（PL8 fail-soft）。
    """
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT id::text AS id, figure_key, figure_label, page, caption_text
                FROM document_figures
                WHERE document_id = :document_id AND status = 'extracted'
            """),
            {"document_id": document_id},
        ).fetchall()
    finally:
        session.close()
    return [
        {
            "id": row.id,
            "figure_key": row.figure_key,
            "figure_label": row.figure_label,
            "page": row.page,
            "caption_text": row.caption_text,
        }
        for row in rows
    ]


def _paper_layer_explanation_rows(document_id: str) -> list[dict]:
    """contextual 説明（approved 優先・candidate も status 付きで返す）。

    component だけでなく **claim / 式の説明行も渡す**（設計 §5.2 の「ノードの論文側の
    顔」。実データでは説明行の多くが claim / 式に付いており、component の説明が
    1件も無い論文ではノード詳細の説明が常に空だった）。どの要素の説明かは
    ``element_type`` で渡し、束ね方は core 側（``_PaperIndex``）が決める。

    ``element_explanations.document_id`` は UUID 列なので、UUID でない参照
    （source_path 等）ではクエリ自体を投げない（DataError → 500 の回避）。
    """
    if not _is_db_uuid(document_id):
        return []
    from core.graph_paper_layer.schema import EXPLANATION_ELEMENT_TYPES

    element_types = list(EXPLANATION_ELEMENT_TYPES)
    placeholders = ", ".join(f":element_type_{i}" for i in range(len(element_types)))
    params: dict[str, Any] = {"document_id": document_id}
    params.update({f"element_type_{i}": t for i, t in enumerate(element_types)})
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text(f"""
                SELECT element_id, element_type, body, status
                FROM element_explanations
                WHERE document_id = CAST(:document_id AS uuid)
                  AND element_type IN ({placeholders})
                  AND kind = 'contextual'
                  AND status IN ('approved', 'candidate')
            """),
            params,
        ).fetchall()
    finally:
        session.close()
    return [
        {
            "element_id": row.element_id,
            "element_type": row.element_type,
            "body": row.body,
            "status": row.status,
        }
        for row in rows
    ]


# DTO の契約は設計書 §3（core 側の純関数が正本）。Pydantic モデルを重ねると
# core schema の二重管理になるため response_model は持たない。
@router.get("/documents/{document_id}/paper-layer", response_model=None)
def get_document_paper_layer(
    document_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """理論操作グラフの論文層（読み時射影・LLM 0回・保存なし）。

    正本は ``docs/features/graph_paper_layer_design.md`` §3（DTO 契約）。
    既存 ``GET .../component-graph`` のレスポンスには一切触れない（別経路・遅延取得）。
    """
    _ensure_document_viewable(document_id, current_user)  # PL6
    sink: dict = {}
    dto = build_paper_layer_for_document(document_id, artifacts_sink=sink)
    # 共通ライブラリとの結び付き（IK-1246）。読めなくても論文層は出す（fail-soft）。
    try:
        from routes.library import _document_access_checker

        canonical = str((_resolve_document(document_id) or {}).get("id") or document_id)
        dto["shared_parts"] = shared_parts_for_document(
            canonical, _document_access_checker(str(current_user.get("id") or ""))
        )
    except Exception:  # noqa: BLE001
        logger.debug("paper_layer: shared parts unavailable for %s", document_id, exc_info=True)
    return project_teacher_dto(document_id, dto, artifacts=sink.get("artifacts") or {})


_SHARED_PART_ELEMENT_TYPES = ("equation", "theory_component")


#: 共通ライブラリとの結び付きの見出し（IK-1246）。状態の訳は core/library/schema.py の
#: REVIEW_STATUS_LABELS（正本）を使い、ここでは見出しの枠だけを持つ（訳語表を増やさない）。
SHARED_PART_HEADING_FORMAT = "共通の部品（{state}）"


def _library_schema_shared_label(status: str) -> str:
    from core.library.schema import REVIEW_STATUS_LABELS

    state = REVIEW_STATUS_LABELS.get(status, "")
    return SHARED_PART_HEADING_FORMAT.format(state=state) if state else ""
_SHARED_PART_OTHERS_MAX = 6


def shared_parts_for_document(document_id: str, can_view) -> dict:
    """この論文の式・部品が結ばれている共通ライブラリのエントリ（IK-1246・読み取りのみ）。

    戻り値 ``{"equation": {equation_id: [part, …]}, "theory_component": {component_id: [part, …]}}``。
    ``part`` = ``{entry_id, name, status, status_label, other_documents: [題名], others_hidden}``。
    確定（``confirmed``）と候補（``candidate``）を分ける。見送り・却下・退役は出さない。相手の論文は
    閲覧できるものだけ題名で挙げ、閲覧できないものがあることは真偽値だけで言う（件数なし）。
    判定は既存の同一性リンクの状態を読むだけで、新しい照合はしない。
    """
    from core.deliberation import identity_links

    out: dict = {key: {} for key in _SHARED_PART_ELEMENT_TYPES}
    doc = str(document_id or "").strip()
    if not doc:
        return out
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text(
                """
                SELECT l.instance_element_type, l.instance_element_id, l.status,
                       e.id::text, e.name
                  FROM element_identity_links l
                  JOIN library_entries e ON e.id = l.shared_part_id
                 WHERE l.instance_document_id = CAST(:doc AS uuid)
                   AND l.status IN ('confirmed', 'candidate')
                   AND l.instance_element_type = ANY(:types)
                   AND COALESCE(e.status, 'active') <> 'retired'
                   AND COALESCE(e.review_status, 'confirmed') <> 'dismissed'
                 ORDER BY l.created_at
                """
            ),
            {"doc": doc, "types": list(_SHARED_PART_ELEMENT_TYPES)},
        ).fetchall()
    finally:
        session.close()
    if not rows:
        return out
    entry_ids = sorted({str(r[3]) for r in rows})
    peers = identity_links.list_for_shared_parts(entry_ids)
    peer_docs = sorted({
        str(link.get("instance_document_id") or "")
        for links in peers.values() for link in links
        if str(link.get("instance_document_id") or "") not in ("", doc)
    })
    visible = [d for d in peer_docs if can_view(d)]
    titles: dict[str, str] = {}
    if visible:
        session = _pg_session()
        try:
            for row in session.execute(
                sa_text("SELECT id::text, COALESCE(title, '') FROM documents WHERE id = ANY(CAST(:ids AS uuid[]))"),
                {"ids": visible},
            ).fetchall():
                titles[str(row[0])] = str(row[1] or "").strip()
        finally:
            session.close()
    for element_type, element_id, status, entry_id, name in rows:
        status = str(status)
        others: list[str] = []
        hidden = False
        for link in peers.get(str(entry_id), []):
            other = str(link.get("instance_document_id") or "")
            link_status = str(link.get("status") or "")
            if not other or other == doc or link_status not in ("confirmed", "candidate"):
                continue
            if status == "confirmed" and link_status != "confirmed":
                continue  # 確定の部品の「他の論文」は確定したリンクの相手だけ
            if not can_view(other):
                hidden = True
                continue
            title = titles.get(other) or "題名のない教材"
            if title not in others:
                others.append(title)
        bucket = out[str(element_type)].setdefault(str(element_id), [])
        if any(part["entry_id"] == str(entry_id) for part in bucket):
            continue
        bucket.append({
            "entry_id": str(entry_id),
            "name": str(name or "").strip(),
            "status": status,
            "status_label": _library_schema_shared_label(status),
            "other_documents": others[:_SHARED_PART_OTHERS_MAX],
            "others_hidden": hidden,
        })
    for bucket in out.values():
        for parts in bucket.values():
            parts.sort(key=lambda part: (part["status"] != "confirmed", part["name"]))
    return out


def build_paper_layer_for_document(document_id: str, *, artifacts_sink: dict | None = None) -> dict:
    """論文層 DTO を組み立てる（**権限ゲートは呼び出し側の責務**）。

    ``GET .../paper-layer`` の本体であり、画面文脈アダプター（``core.assistant_context``）
    の sources もこれを使う（``assistant_screen_adapter_design.md`` §4.4 — 取得経路を
    二重実装しない）。呼び出す前に必ず ``_ensure_document_viewable`` 等の閲覧ゲートを
    通すこと（PL6 / SA2）。
    """
    components = _components_for_document(document_id)
    graph = _normalize_stored_component_graph(document_id, _stored_component_graph(document_id), components)
    # 設計 §5.2: 保存済みグラフが無いフォールバックでは、ノードは並ぶが式・根拠・章の
    # リンクを持たないため論文層は全ノード空になる。「空」ではなく事実文で言う。
    extra_facts: list[str] = []
    if not graph:
        graph = _build_component_graph_payload(document_id, components)
        try:
            from core.graph_paper_layer.schema import FACT_NO_STORED_GRAPH

            extra_facts.append(FACT_NO_STORED_GRAPH)
        except Exception:  # pragma: no cover - 防御的（事実文が引けなくても表示は続ける）
            logger.debug("paper_layer: no-stored-graph fact unavailable", exc_info=True)
    elif (graph.get("edge_folding") or {}).get("folded"):
        # IK-1207: 重複 step からの線を畳んだ事実（数は書かない）。
        from core.component_graph_read import FACT_EDGES_FOLDED

        extra_facts.append(FACT_EDGES_FOLDED)
    # artifact は1回だけ読み、根拠索引にも渡す（以前は索引側でもう1回読んでいた。
    # 式の多い論文では1回の読みが数百メガバイトになり得たため — IK-1207）。
    # 読み手の入口（refs.document_run_artifacts）は理論操作グラフの生成ログを読まない。
    try:
        artifacts = document_run_artifacts(document_id)
    except Exception:
        logger.debug("paper_layer: artifacts unavailable for document %s", document_id, exc_info=True)
        artifacts = {}
    if artifacts:
        graph["reference_index"] = _build_graph_reference_index(document_id, graph, artifacts)
    else:
        graph["reference_index"] = _build_graph_reference_index(document_id, graph)
    if artifacts_sink is not None:
        # 表示投影（式の印字番号への置き換え）が同じ artifact を使う — 二度読まない。
        artifacts_sink["artifacts"] = artifacts or {}

    try:
        figure_rows = _paper_layer_figure_rows(document_id)
    except Exception:
        logger.debug("paper_layer: figure rows unavailable for document %s", document_id, exc_info=True)
        figure_rows = []

    try:
        explanation_rows = _paper_layer_explanation_rows(document_id)
    except Exception:
        logger.debug(
            "paper_layer: explanation rows unavailable for document %s", document_id, exc_info=True
        )
        explanation_rows = []

    try:
        # extra_facts は空のときキー自体を渡さない（既存の呼び出し契約を変えない）。
        optional_kwargs = {"extra_facts": extra_facts} if extra_facts else {}
        return _build_paper_layer_payload(
            graph,
            artifacts,
            figure_rows=figure_rows,
            explanation_rows=explanation_rows,
            **optional_kwargs,
        )
    except Exception:
        logger.debug("paper_layer: build failed for document %s", document_id, exc_info=True)
        return {
            "document_id": document_id,
            "available": False,
            "facts": [_PAPER_LAYER_FAILURE_FACT],
            "paper": None,
            "nodes": {},
            "edges": {},
            "coverage": {},
            "narrative": {},
        }


# ---------------------------------------------------------------------------
# 理論モジュール層（Theory Module Layer） — 正本: docs/features/theory_module_layer_design.md
# ---------------------------------------------------------------------------


def _equation_explanations_for_modules(document_id: str) -> dict:
    """{agent 側の式 ID: {"body", "status"}}。論文層と同じ読み出し（``_paper_layer_explanation_rows``）の
    式の行だけを、論文層と同じ優先（approved → candidate）で束ねる。superseded / dismissed は読み出しの
    時点で除かれている。失敗しても理論モジュールは従来どおり（空）。"""
    try:
        rows = _paper_layer_explanation_rows(document_id)
    except Exception:
        logger.debug("theory_modules: equation explanations unavailable for %s", document_id, exc_info=True)
        return {}
    rank = {"approved": 0, "candidate": 1}
    out: dict[str, dict] = {}
    for row in rows:
        if str(row.get("element_type") or "") != "equation":
            continue
        element_id = str(row.get("element_id") or "").strip()
        body = str(row.get("body") or "")
        status = str(row.get("status") or "")
        if not element_id or not body:
            continue
        current = out.get(element_id)
        if current is None or rank.get(status, 9) < rank.get(current["status"], 9):
            out[element_id] = {"body": body, "status": status}
    return out


def _build_theory_modules_payload(
    document_id: str,
    artifacts: dict,
    graph_json: dict,
    equation_stable_keys: dict | None = None,
    equation_explanations: dict | None = None,
    step_readings: dict | None = None,
    step_links: dict | None = None,
) -> dict:
    """core の純関数 ``build_theory_modules`` への薄い間接層（論文層と同じ作法）。

    import は遅延させる（route モジュールの import が core の着地に依存しないように）。
    テストはこの関数を monkeypatch して builder を差し替える。保存用出力
    （``build_theory_module_records``）は import しない — 呼ぶのはパイプラインステージだけ（§13.4）。
    """
    from core.theory_modules import build_theory_modules

    return build_theory_modules(
        document_id=document_id,
        artifacts=artifacts,
        graph_json=graph_json,
        equation_stable_keys=equation_stable_keys,
        equation_explanations=equation_explanations,
        step_readings=step_readings,
        step_links=step_links,
    )


def _step_links_for_modules(document_id: str) -> dict:
    """名前のある手法の結び付け（同一性リンク・migration 106・手法のカード §22.3）を読む。失敗・不在は空（fail-soft）。

    表示の DTO にだけ渡す（保存行・指紋・学習者の経路には渡さない）。教員向けの GET だけが読む。
    """
    try:
        from core.method_cards import named_links as mc_named_links
        from core.postgres import get_session

        session = get_session()
        try:
            return mc_named_links.load_step_links(session, document_id) or {}
        finally:
            session.close()
    except Exception:  # noqa: BLE001 — 結び付けが引けなくても構成図は止めない
        logger.debug("theory_modules: step links unavailable for %s", document_id, exc_info=True)
        return {}


def _step_readings_for_modules(document_id: str) -> dict:
    """手法の型の読み取り（migration 105・手法のカード §21.3）を読む。失敗・不在は空（fail-soft）。

    表示の DTO にだけ渡す（保存行・指紋には渡さない = TM11 / TM12）。教員向けの GET だけが読む
    （学習者の経路・パイプラインのステージは読み取りを渡さない）。
    """
    try:
        from core.method_cards import readings as mc_readings
        from core.postgres import get_session

        session = get_session()
        try:
            return mc_readings.load_step_readings(session, document_id) or {}
        finally:
            session.close()
    except Exception:  # noqa: BLE001 — 読み取りが引けなくても構成図は止めない
        logger.debug("theory_modules: step readings unavailable for %s", document_id, exc_info=True)
        return {}


def _theory_modules_unavailable(document_id: str) -> dict:
    """builder の失敗時の縮退 DTO（500 にしない = TM8）。"""
    try:
        from core.theory_modules.schema import FACT_BUILD_FAILED, RULE_VERSION
    except Exception:  # pragma: no cover - 防御的（事実文が引けなくても 200 で返す）
        FACT_BUILD_FAILED, RULE_VERSION = "理論モジュールの導出に失敗したため表示できません。", ""
    return {
        "document_id": document_id,
        "available": False,
        "facts": [FACT_BUILD_FAILED],
        "rule_version": RULE_VERSION,
        "modules": [],
        "edges": [],
        "sinks": [],
        "foundations": [],
        "claim_sequence_node_ids": [],
    }


# DTO の契約は設計書 §8.1（core の純関数が正本）。response_model は持たない（論文層と同じ）。
@router.get("/documents/{document_id}/theory-modules", response_model=None)
def get_document_theory_modules(
    document_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """理論モジュール（読み時導出・LLM 0回・保存なし）。

    正本は ``docs/features/theory_module_layer_design.md`` §5（導出規則）/ §8.1（DTO）。
    既存 ``GET .../component-graph`` のレスポンスには一切触れない（別経路・遅延取得）。
    """
    _ensure_document_viewable(document_id, current_user)  # TM9
    sink: dict = {}
    dto = build_theory_modules_for_document(document_id, artifacts_sink=sink, include_step_readings=True)
    dto = _merge_part_names(document_id, dto)
    return project_teacher_dto(document_id, dto, artifacts=sink.get("artifacts") or {})


def _merge_part_names(document_id: str, dto: dict) -> dict:
    """部品の短い名前（migration 103・設計書 §12.6）を DTO に合流させる。

    builder・境目・指紋・保存行は変えない（PN6）。live な行を**いまの部品のキー**と突き合わせ、付いた
    部品にだけ ``name = {id, text, status, origin}`` を足す（再解析で式が変わった古い名前はどの部品にも
    付かない）。無ければキーを付けない。トップに ``names_available``。読み出しの失敗は名前なしで続行する。
    """
    try:
        from core.postgres import get_session
        from core.theory_part_names import schema as pn_schema
        from core.theory_part_names import store as pn_store

        session = get_session()
        try:
            rows = pn_store.list_live(session, document_id)
        finally:
            session.close()
        by_key = {row["part_key"]: row for row in rows}

        def _name(row: dict) -> dict:
            return {"id": row["id"], "text": row["name"], "status": row["status"], "origin": row["origin"]}

        attached = 0
        for module in dto.get("modules") or []:
            row = by_key.get(pn_schema.part_key_for_module(module.get("module_key")))
            if row:
                module["name"] = _name(row)
                attached += 1
        for bus in dto.get("foundations") or []:
            row = by_key.get(pn_schema.part_key_for_bus(bus.get("equation_id")))
            if row:
                bus["name"] = _name(row)
                attached += 1
        for sink in dto.get("sinks") or []:
            ids = [str((o or {}).get("equation_id") or "") for o in sink.get("output_equations") or []]
            row = by_key.get(pn_schema.part_key_for_sink(ids))
            if row:
                sink["name"] = _name(row)
                attached += 1
        dto["names_available"] = attached > 0
    except Exception:  # noqa: BLE001 — 名前が引けなくても構成図は止めない
        logger.debug("theory_modules: part names unavailable for %s", document_id, exc_info=True)
    return dto


def build_theory_modules_for_document(
    document_id: str,
    *,
    artifacts_sink: dict | None = None,
    include_step_readings: bool = False,
    artifacts: dict | None = None,
) -> dict:
    """理論モジュール DTO を組み立てる（**権限ゲートは呼び出し側の責務**）。

    ``GET .../theory-modules`` の本体。画面文脈アダプター等から使うときも、呼び出す前に
    必ず ``_ensure_document_viewable`` 等の閲覧ゲートを通すこと（TM9 / SA2）。
    artifact と ``graph_json`` の取り方は論文層（``build_paper_layer_for_document``）と同じ
    経路で、保存済みグラフが無いときは component 一覧からの読み時組み立てに**落とさない**
    （組み立てたグラフは詳細ノードを持たないため、step との対応に使えない。builder が
    事実文で欠落を言う）。

    ``module_key`` の材料になる式の stable_key は ``persistence.equation_stable_key_map`` で
    計算する（パイプラインステージ ``theory_modules`` と同じ関数・同じ run の
    ``equation_semantics`` なので、画面の ``module_key`` と保存行の ``agent_module_key`` が
    一致する。設計書 §13.3）。保存行との版の食い違い・保存行の有無は ``related`` 側の責務で、
    この DTO は保存行を読まない（TM11）。
    """
    try:
        components = _components_for_document(document_id)
    except Exception:
        logger.debug("theory_modules: components unavailable for document %s", document_id, exc_info=True)
        components = []
    try:
        graph = _normalize_stored_component_graph(
            document_id, _stored_component_graph(document_id), components
        ) or {}
    except Exception:
        logger.debug("theory_modules: stored graph unavailable for document %s", document_id, exc_info=True)
        graph = {}
    # ``artifacts`` を渡されたら読み直さない（グラフ全体対話が論文層と同じ読みを使い回す —
    # 式の多い論文で artifact を二度読まない・IK-1207 / IK-1400）。
    if artifacts is None:
        try:
            artifacts = document_run_artifacts(document_id)
        except Exception:
            logger.debug("theory_modules: artifacts unavailable for document %s", document_id, exc_info=True)
            artifacts = {}
    if artifacts_sink is not None:
        artifacts_sink["artifacts"] = artifacts or {}
    try:
        from core.document_pipeline.persistence import equation_stable_key_map

        equation_keys = equation_stable_key_map(document_id, (artifacts or {}).get("equation_semantics"))
    except Exception:
        logger.debug("theory_modules: equation stable keys unavailable for document %s", document_id, exc_info=True)
        equation_keys = {}
    # 手法の型の読み取り（手法のカード §21.3）は教員向けの GET だけが渡す（include_step_readings）。
    step_readings = _step_readings_for_modules(document_id) if include_step_readings else {}
    # 名前のある手法の結び付け（手法のカード §22.3）も同じ経路でだけ渡す。
    step_links = _step_links_for_modules(document_id) if include_step_readings else {}
    try:
        if step_links:
            return _build_theory_modules_payload(
                document_id, artifacts or {}, graph, equation_keys, _equation_explanations_for_modules(document_id),
                step_readings=step_readings, step_links=step_links,
            )
        if step_readings:
            return _build_theory_modules_payload(
                document_id, artifacts or {}, graph, equation_keys, _equation_explanations_for_modules(document_id),
                step_readings=step_readings,
            )
        return _build_theory_modules_payload(
            document_id, artifacts or {}, graph, equation_keys, _equation_explanations_for_modules(document_id)
        )
    except Exception:
        logger.debug("theory_modules: build failed for document %s", document_id, exc_info=True)
        return _theory_modules_unavailable(document_id)


@router.get("/courses/{course_id}/theory-components", response_model=list[TheoryComponentOut])
def list_theory_components(
    course_id: str,
    chunk_id: str | None = None,
    current_user: dict = Depends(_require_teacher),
) -> list[TheoryComponentOut]:
    _ensure_viewable(course_id, current_user)
    session = _pg_session()
    try:
        params = {"course_id": course_id, "chunk_id": chunk_id}
        if chunk_id:
            where = """
                course_id = :course_id
                AND (
                    primary_chunk_id = CAST(:chunk_id AS uuid)
                    OR source_chunks @> CAST(:source_chunk_filter AS jsonb)
                )
            """
            params["source_chunk_filter"] = json.dumps([{"chunk_id": chunk_id}])
        else:
            where = "course_id = :course_id"
        rows = session.execute(sa_text(_select_components_sql(where)), params).fetchall()
        components = [_row_to_out(row) for row in rows]
        if components:
            return components
        if chunk_id:
            document_id = _document_id_for_chunk_id(chunk_id)
            if document_id:
                return _components_for_document(document_id)
        course_data = get_viewable_course_data(current_user["id"], course_id) or _system_admin_course_data(course_id) or {}
        document_ids = []
        material_ids = []
        for source in course_sources(course_data):
            if source.get("document_id"):
                document_ids.append(str(source["document_id"]))
            if source.get("material_id"):
                material_ids.append(str(source["material_id"]))
        if material_ids:
            mid_placeholders = ", ".join(f":mid_{i}" for i in range(len(material_ids)))
            mid_rows = session.execute(
                sa_text(f"""
                    SELECT DISTINCT document_id
                    FROM chunks
                    WHERE material_id IN ({mid_placeholders}) AND document_id IS NOT NULL
                """),
                {f"mid_{i}": material_id for i, material_id in enumerate(material_ids)},
            ).fetchall()
            document_ids.extend(str(row[0]) for row in mid_rows if row[0])
        document_ids = list(dict.fromkeys(document_ids))
        if document_ids:
            placeholders = ", ".join(f":doc_{i}" for i in range(len(document_ids)))
            doc_params = {f"doc_{i}": doc_id for i, doc_id in enumerate(document_ids)}
            doc_rows = session.execute(
                sa_text(_select_components_sql(f"source_scope->>'document_id' IN ({placeholders})")),
                doc_params,
            ).fetchall()
            return [_row_to_out(row) for row in doc_rows]
        return []
    finally:
        session.close()


@router.post("/chunks/{chunk_id}/theory-components/extract", response_model=TheoryComponentExtractResponse)
def extract_theory_components(
    chunk_id: str,
    body: TheoryComponentExtractRequest,
    current_user: dict = Depends(_require_teacher),
) -> TheoryComponentExtractResponse:
    chunk = _chunk_row(chunk_id)
    if not chunk:
        raise HTTPException(status_code=404, detail="Chunk not found")
    course_id = _find_course_for_chunk(chunk, current_user)
    if not course_id:
        raise HTTPException(status_code=404, detail="Course not found")

    structural_components = extract_theory_components_from_dsl(chunk)
    raw_components = structural_components
    if body.use_llm and raw_components:
        # U層（帰属）/ M層（モデル選択）: 補完は LLM を1コール使うので必ず feature を張る
        # （張らないと unattributed で記録され、モデル選択も scene に解決されない）。
        # core 側は `_submit_with_context` で contextvars をワーカースレッドへ伝搬する。
        with usage_context(
            "admin:component_extract",
            user_id=current_user["id"],
            course_id=course_id,
            document_id=str(chunk.get("document_id") or "") or None,
        ):
            raw_components = _preserve_structural_io(
                enrich_theory_components_with_llm(chunk, raw_components),
                structural_components,
            )
    saved: list[TheoryComponentOut] = []
    for raw in raw_components:
        payload = _normalize_payload(_raw_component_to_request(raw, chunk), chunk)
        status_filter = "status != 'rejected'" if body.force else "status IN ('candidate', 'draft')"
        session = _pg_session()
        try:
            existing = session.execute(
                sa_text(f"""
                    SELECT id FROM theory_components_live
                    WHERE course_id = :course_id
                      AND primary_chunk_id = CAST(:chunk_id AS uuid)
                      AND lower(name) = lower(:name)
                      AND {status_filter}
                    LIMIT 1
                """),
                {"course_id": course_id, "chunk_id": chunk_id, "name": payload["name"]},
            ).fetchone()
        finally:
            session.close()
        should_update_existing = bool(body.force or body.use_llm)
        if existing and not should_update_existing:
            component = _get_component(str(existing[0]))
            if component:
                saved.append(component)
            continue
        if existing:
            saved.append(_update_component(str(existing[0]), payload))
        else:
            saved.append(_insert_component(course_id, chunk_id, payload, current_user["id"]))
    return TheoryComponentExtractResponse(chunk_id=chunk_id, components=saved)


@router.post("/courses/{course_id}/theory-components", response_model=TheoryComponentOut)
def create_theory_component(
    course_id: str,
    body: TheoryComponentUpsertRequest,
    current_user: dict = Depends(_require_teacher),
) -> TheoryComponentOut:
    _ensure_editable(course_id, current_user)
    payload = _normalize_payload(body)
    return _insert_component(course_id, None, payload, current_user["id"])


@router.put("/theory-components/{component_id}", response_model=TheoryComponentOut)
def update_theory_component(
    component_id: str,
    body: TheoryComponentUpsertRequest,
    current_user: dict = Depends(_require_teacher),
) -> TheoryComponentOut:
    existing = _get_component(component_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Theory component not found")
    _ensure_editable(existing.course_id, current_user)
    payload = _normalize_payload(body)
    return _update_component(component_id, payload)


def _component_document_id(component: TheoryComponentOut) -> str:
    """component の帰属 document_id を解決する（source_scope 優先・DB 列フォールバック）。

    パイプライン生成の component は course_id を持たない（document-scoped）ため、
    権限判定は document 単位が主経路（グラフ対話レビュー設計書 §4 / GR6）。
    """
    scope = component.source_scope or {}
    if isinstance(scope, dict):
        doc_id = str(scope.get("document_id") or "").strip()
    else:
        doc_id = str(getattr(scope, "document_id", "") or "").strip()
    if doc_id:
        return doc_id
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("SELECT document_id::text FROM theory_components_live WHERE id = CAST(:id AS uuid)"),
            {"id": component.id},
        ).fetchone()
    finally:
        session.close()
    return str(row[0]) if row and row[0] else ""


def _ensure_component_editable(component: TheoryComponentOut, current_user: dict) -> None:
    """component の編集権限を document 単位で判定する（course 単位フォールバック付き）。

    従来の reject は `_ensure_editable(course_id)` のみで、course_id を持たない
    パイプライン生成 component（document-scoped）が常に 404 になっていた。
    document 共有（editor）でも編集できるのが本来の権限モデル（migration 035/044）。
    """
    document_id = _component_document_id(component)
    if document_id:
        try:
            _ensure_document_editable(document_id, current_user)
            return
        except HTTPException:
            if not component.course_id:
                raise
    if component.course_id:
        _ensure_editable(component.course_id, current_user)
        return
    raise HTTPException(status_code=404, detail="Theory component not found")


def _ensure_component_viewable(component: TheoryComponentOut, current_user: dict) -> None:
    """component の閲覧権限を document 単位で判定する（course 単位フォールバック付き）。

    ``_ensure_component_editable`` と同型（document → course の順）。C層の説明の
    一覧・追加・承認の経路が部品の course_id（パイプライン由来の部品では空）だけを
    読んでいたため、document 共有の教員・コース所有者でも 404 になっていた
    （IK-0861。2026-10-23 に document 単位へ揃えた）。``course_id`` は範囲ではなく
    出所として残す。
    """
    document_id = _component_document_id(component)
    if document_id:
        try:
            _ensure_document_viewable(document_id, current_user)
            return
        except HTTPException:
            if not component.course_id:
                raise
    if component.course_id:
        _ensure_viewable(component.course_id, current_user)
        return
    raise HTTPException(status_code=404, detail="Theory component not found")


def _ensure_explanation_viewable(component_id: str, course_id: str, current_user: dict) -> None:
    """説明の閲覧権限 — 説明が付く部品の document 単位で判定する（IK-0861）。

    部品が引けない（旧データ等）ときだけ、説明の出所 course_id で判定する。
    """
    component = _get_component(component_id)
    if component is not None:
        _ensure_component_viewable(component, current_user)
        return
    if course_id:
        _ensure_viewable(course_id, current_user)
        return
    raise HTTPException(status_code=404, detail="Explanation not found")


# 承認可能性チェックの対象フィールド（原稿スタジオのクライアント側ゲート
# lsTheoryCanApprove と同基準。グラフ対話レビュー設計書 §4 でサーバ側に強制した）。
_APPROVAL_EVIDENCE_FIELDS = ("inputs", "outputs", "preconditions", "constraints", "invalid_conditions")

_APPROVAL_FIELD_LABELS = {
    "inputs": "入力",
    "outputs": "出力",
    "preconditions": "成立条件",
    "constraints": "制約",
    "invalid_conditions": "注意条件",
}


def _item_source_present(
    item: Any,
    *,
    reconstructed_equation_ids: frozenset[str] = frozenset(),
) -> bool:
    """項目に「論文まで辿れる参照」が1つでもあるか。

    教員が手で編集した項目は ``source_refs`` / ``evidence_claims`` を持つが、
    パイプラインが作った項目は同じ根拠を ``claim_ids``（claim の DB UUID）/
    ``equation_ids``（式の agent ID）で持つ。綴りが違うだけで指している先は同じ
    「論文の中の場所」なので、どちらも出典として数える。**出典必須という弁自体は
    緩めない**（4キーとも空の項目は従来どおり承認できない）。ただし ``equation_ids``
    が復元由来の式（``reconstructed_equation_ids``）しか指していなければ出典に数えない —
    復元式は AI の読みであって論文の引用ではない（R-3）。
    """
    for key in ("source_refs", "evidence_claims", "claim_ids"):
        if getattr(item, key, None):
            return True
    return _has_extracted_equation_source(
        getattr(item, "equation_ids", None), reconstructed_equation_ids
    )


def _component_approval_problems(
    component: TheoryComponentOut,
    *,
    derived_source_chunk_ids: list[str] | None = None,
    reconstructed_equation_ids: frozenset[str] | None = None,
) -> list[str]:
    """承認できない理由の事実文一覧を返す（空なら承認可）。

    基準は PUT 承認経路の ``_validate_for_review`` の blocking 集合
    （name / source_chunks / inputs / outputs / 各項目の出典）と揃える —
    グラフレビューからだけ緩く承認できる非対称を作らない（2026-08-29 レビュー是正）。

    出典の**綴り**だけは読み時に広げる（2026-09-19）。パイプラインが作った component は
    ``source_chunks`` が空・``primary_chunk_id`` が NULL で、各項目の根拠は
    ``claim_ids`` / ``equation_ids`` に入る。文字どおりに読むと 1 件も承認できないが、
    根拠そのものは存在するので、

    - 項目の出典は :func:`_item_source_present` の4キーのいずれか、
    - コンポーネント全体の出典チャンクは ``source_chunks`` **または**根拠 claim から
      引いたチャンク（:func:`_component_derived_source_chunk_ids`。``None`` を渡すと
      ここで解決する。テストは解決済みの list を渡して DB を避けられる）、

    で判定する。列は書き換えない（読み時の判定だけ・migration なし）。
    """
    problems: list[str] = []
    if not str(component.name or "").strip():
        problems.append("名前が空です")
    if reconstructed_equation_ids is None:
        reconstructed_equation_ids = _reconstructed_equation_ids_for_document(
            _component_document_id(component)
        )
    if not component.source_chunks:
        if derived_source_chunk_ids is None:
            derived_source_chunk_ids = _component_derived_source_chunk_ids(component)
        if not derived_source_chunk_ids:
            problems.append("出典チャンク（source_chunks）が未設定です")
    if not component.inputs:
        problems.append("入力（inputs）が未設定です")
    if not component.outputs:
        problems.append("出力（outputs）が未設定です")
    for field_name in _APPROVAL_EVIDENCE_FIELDS:
        label = _APPROVAL_FIELD_LABELS.get(field_name, field_name)
        for item in getattr(component, field_name, None) or []:
            if getattr(item, "needs_source", None):
                problems.append(f"{label}に出典未確定（needs_source）の項目があります")
                break
            if not _item_source_present(
                item, reconstructed_equation_ids=reconstructed_equation_ids
            ):
                problems.append(f"{label}に出典（source_refs / evidence_claims）の無い項目があります")
                break
    return problems


def _component_derived_source_chunk_ids(component: TheoryComponentOut) -> list[str]:
    """根拠 claim（DB UUID）から引いた出典チャンク ID（読み取りのみ・fail-soft）。

    パイプラインの component は ``source_chunks`` が空だが、根拠 claim は
    ``theory_claims_live.chunk_id`` を持つ。承認可能性の判定で「コンポーネント全体の
    出典」として使う。**DB は書き換えない**（列の中身は解析結果のまま残す）。
    取得できないときは空リスト（＝従来どおり「未設定」と判定される）。
    """
    return _derived_source_chunk_ids_for_claims(_component_backing_claim_ids(component))


def _derived_source_chunk_ids_for_claims(backing_claim_ids: list[str]) -> list[str]:
    """根拠 claim id の列から出典チャンク ID を引く（PUT / approve の両経路で共有）。"""
    claim_ids = [cid for cid in backing_claim_ids if _is_db_uuid(cid)]
    if not claim_ids:
        return []
    placeholders = ", ".join(f"CAST(:claim_{i} AS uuid)" for i in range(len(claim_ids)))
    params = {f"claim_{i}": cid for i, cid in enumerate(claim_ids)}
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text(
                "SELECT DISTINCT chunk_id::text FROM theory_claims_live "
                f"WHERE id IN ({placeholders}) AND chunk_id IS NOT NULL"
            ),
            params,
        ).fetchall()
    except Exception:
        logger.debug("approval gate: derived source chunks unavailable", exc_info=True)
        return []
    finally:
        session.close()
    return sorted({str(row[0]) for row in rows if row[0]})


# 確定文脈（DC2）— 単発の承認を覆す実際の経路。どちらも status 遷移だけで行を消さない。
_COMPONENT_REOPEN_PATH = "POST /api/admin/theory-components/{component_id}/reject"
_CLAIM_REOPEN_PATH = "POST /api/admin/claims/{claim_id}/review"


def _single_review_audit_metadata(
    basis: str,
    *,
    entity_id: str,
    reopen_path: str,
    reopen_statuses: tuple[str, ...],
    grounds: dict,
    alternatives: tuple[str, ...],
) -> dict:
    """単発の承認・却下の監査 metadata（`decision_context` + 提示された根拠）。

    改訂原則1（DC1）を単発の確定へ広げた形（是正 A-04 / F-18）。**確定の対象は
    1オブジェクトなので、`presented` と `applied` はどちらもそのオブジェクト**にする。
    「画面に出ていた根拠（backing claim・退避した解析時の警告）」を `presented` へ
    入れてしまうと、`presented_matches_applied` が構造的に常に False になり、
    DC2 が用意した「提示と適用の差の検出」を意味の無い定数に変えてしまう
    （提示集合と適用集合が別の種類のものになるため）。根拠は同じ監査行の隣接キー
    （`grounds`）に、id / フィールド名だけで残す（本文・confidence は載せない）。
    """
    ctx = decision_context.build_decision_context(
        basis=basis,
        presented_ids=[entity_id],
        applied_ids=[entity_id],
        alternatives=alternatives,
        reopen_path=reopen_path,
        reopen_statuses=reopen_statuses,
        # 根拠が実際に画面に出ていたか（ノード詳細を開いたか）はサーバから検証できない。
        evidence_shown=None,
    )
    return decision_context.attach_decision_context(
        {"grounds": grounds, "bulk": False}, ctx
    )


def _component_backing_claim_ids(component: TheoryComponentOut) -> list[str]:
    """承認画面が根拠として並べる claim id（コンポーネント全体 + 各項目の evidence）。

    承認可能性の判定（`_component_approval_problems`）が読むのと同じ集合。順序は
    重複除去のうえ安定させる（監査行の差分が読めるように）。項目側は教員が編集した
    ``evidence_claims`` と、パイプラインが書く ``claim_ids`` の**両方**を読む
    （:func:`_item_source_present` と同じ綴りの扱い）。
    """
    ids: list[str] = list(getattr(component, "evidence_claims", None) or [])
    for field_name in _APPROVAL_EVIDENCE_FIELDS:
        for item in getattr(component, field_name, None) or []:
            ids.extend(getattr(item, "evidence_claims", None) or [])
            ids.extend(getattr(item, "claim_ids", None) or [])
    return sorted({str(i).strip() for i in ids if str(i or "").strip()})


def _transition_component_review(
    component_id: str,
    existing: TheoryComponentOut,
    *,
    status: str,
    review_status: str,
    user_id: str | None,
    approve: bool = False,
    audit_metadata: dict | None = None,
) -> TheoryComponentOut:
    """status / review_status **だけ**を遷移する（内容フィールドは一切変更しない）。

    approve / reject の実体（グラフ対話レビュー設計書 §4・§11）。かつては
    ``_dump_model(existing)`` → ``_update_component`` のフルオブジェクト往復で
    実装していたが、2026-08-29 レビューで2つの破壊経路が確定した:
    ① ``_row_to_out`` は ``component_type`` に自由語彙（component_type_text 由来の
      "RelationComponent" 等）を投影するため、そのまま UPDATE すると CHECK 制約
      違反で 500 になる。
    ② ``TheorySourceScope`` は extra を落とすため、往復で source_scope の
      ``legacy_ids`` / ``figure_id`` / ``figure_key`` 等（agent ID 解決・図対応の正本）
      を破壊する。
    このため列を限定した UPDATE に置き換えた。承認時は PUT 経路
    （``_normalize_payload``）との整合で maturity_source='teacher_reviewed' も併せて
    更新する（``validation_warnings`` は消さない — 下記 F6）。監査は実行者 user_id 付きで記帳する
    （``_update_component`` 内の記帳は changed_by=NULL だった — GR4 の帰属を保つ）。
    却下時の伝播（``_propagate_rejected_component``）も従来と同じ。

    是正 F6（2026-09-10、六つのレンズ §4 第1波 #5）: 承認時に
    ``validation_warnings`` 列を空配列で上書きして解析時の警告を消していたのをやめた。
    承認可能性は ``_component_approval_problems`` がサーバ側で強制するが、その基準
    （出典は ``source_refs`` **または** ``evidence_claims``）は ``_validation_warnings``
    の基準（``source_refs`` のみ）より緩いので、承認できる component にも解析時の
    警告が残ることがある。それを消すと「何を見て承認したか」を後から再構成できない
    （vision §4 改訂原則1 / 原則3）。警告はそのまま**退避**し、承認画面が
    「解析時点のメモ」として並置する（承認は止めない）。

    ``audit_metadata`` は監査 metadata へそのまま載せる追加ブロック（是正 F11 /
    A-04 の `decision_context` 用の**純粋に加算的な**口）。遷移する列・承認可能性の
    判定・却下伝播はこの引数によって一切変わらない。
    """
    session = _pg_session()
    try:
        if approve:
            session.execute(
                sa_text("""
                    UPDATE theory_components
                    SET status = :status,
                        review_status = :review_status,
                        maturity_source = 'teacher_reviewed',
                        updated_at = now()
                    WHERE id = CAST(:id AS uuid)
                """),
                {"id": component_id, "status": status, "review_status": review_status},
            )
        else:
            session.execute(
                sa_text("""
                    UPDATE theory_components
                    SET status = :status,
                        review_status = :review_status,
                        updated_at = now()
                    WHERE id = CAST(:id AS uuid)
                """),
                {"id": component_id, "status": status, "review_status": review_status},
            )
        session.commit()
    except Exception:
        session.rollback()
        logger.exception("Failed to transition theory component %s", component_id)
        raise HTTPException(status_code=500, detail="Failed to update theory component")
    finally:
        session.close()
    updated = _get_component(component_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Theory component not found")
    if existing.review_status != updated.review_status:
        _record_review_event(
            AUDIT_ENTITY_COMPONENT, component_id,
            existing.review_status, updated.review_status, user_id,
            audit_metadata or None,
        )
        if updated.review_status == "rejected" or updated.status == "rejected":
            _propagate_rejected_component(component_id)
    return updated


@router.post("/theory-components/{component_id}/approve", response_model=TheoryComponentOut)
def approve_theory_component(
    component_id: str,
    current_user: dict = Depends(_require_teacher),
) -> TheoryComponentOut:
    """component を承認へ遷移する（内容フィールドは一切変更しない）。

    グラフ対話レビュー画面の承認ボタンの実体（設計書 §4）。フルオブジェクト PUT と
    違い、画面が読み込んだ時点のオブジェクトで内容を上書きしない（同時編集の
    巻き戻し防止）。承認可能性（名前・source_chunks・inputs/outputs 非空 + 全項目に
    出典）はサーバ側で強制し、満たさなければ 422 の事実文
    （GR1: 確定は人間 / evidence-based）。監査は実行者付きで記帳する（GR4）。
    """
    existing = _get_component(component_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Theory component not found")
    _ensure_component_editable(existing, current_user)
    problems = _component_approval_problems(existing)
    if problems:
        raise HTTPException(status_code=422, detail="承認できません: " + "、".join(problems))
    return _transition_component_review(
        component_id, existing,
        status="teacher_reviewed", review_status="teacher_approved",
        user_id=current_user.get("id"), approve=True,
        audit_metadata=_single_review_audit_metadata(
            decision_context.BASIS_COMPONENT_REVIEW_SINGLE,
            entity_id=component_id,
            reopen_path=_COMPONENT_REOPEN_PATH,
            reopen_statuses=("rejected",),
            # 承認画面（グラフ対話レビューのノード詳細）は根拠 claim と、承認しても
            # 消さない解析時の警告（是正 F6）を並置する。何を見て承認したかを
            # 後から再構成できるよう、その「面」を id / フィールド名で残す。
            grounds={
                "backing_claim_ids": _component_backing_claim_ids(existing),
                "retained_validation_warning_fields": [
                    str(w.get("field") or "")
                    for w in (existing.validation_warnings or [])
                    if isinstance(w, dict) and w.get("field")
                ],
            },
            alternatives=(
                decision_context.ALT_REJECT,
                decision_context.ALT_SKIP_STEP,
            ),
        ),
    )


@router.post("/theory-components/{component_id}/reject", response_model=TheoryComponentOut)
def reject_theory_component(
    component_id: str,
    current_user: dict = Depends(_require_teacher),
) -> TheoryComponentOut:
    existing = _get_component(component_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Theory component not found")
    _ensure_component_editable(existing, current_user)
    return _transition_component_review(
        component_id, existing,
        status="rejected", review_status="rejected",
        user_id=current_user.get("id"),
    )


@router.post("/courses/{course_id}/theory-components/validate-connection")
def validate_connection(
    course_id: str,
    body: TheoryConnectionValidateRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    _ensure_viewable(course_id, current_user)
    source = _get_component(body.source_component_id)
    target = _get_component(body.target_component_id)
    if not source or not target or source.course_id != course_id or target.course_id != course_id:
        raise HTTPException(status_code=404, detail="Theory component not found")

    source_labels = [str(item.label).lower() for item in source.outputs]
    source_labels += [str(item.label).lower() for item in source.constraints]
    target_inputs = [str(item.label).lower() for item in target.inputs]
    matched = [
        {"source": s, "target": t}
        for s in source_labels
        for t in target_inputs
        if s and t and (s == t or s in t or t in s)
    ]
    warnings = []
    if not matched:
        warnings.append("source.outputs と target.inputs に明確な一致がありません。")
    for pre in target.preconditions:
        label = pre.label.lower()
        if label and not any(label == s or label in s or s in label for s in source_labels):
            warnings.append(f"target の成立条件 `{pre.label}` を source 側で満たせるか未確認です。")
    for invalid in source.invalid_conditions:
        ilabel = invalid.label.lower()
        for constraint in target.constraints:
            clabel = constraint.label.lower()
            if ilabel and clabel and (ilabel == clabel or ilabel in clabel or clabel in ilabel):
                warnings.append(f"`{invalid.label}` と `{constraint.label}` が衝突する可能性があります。")
    return {
        "status": "valid" if matched and not warnings else "warning",
        "matched": matched,
        "warnings": warnings,
    }


# ===========================================================================
# 承認・共有レイヤー(C層) — migration 021
# A層(生成パイプライン)には手を入れず、A層が出力した theory_components /
# theory_claims を「読む側」として承認・共有情報を新規テーブルに積む。
# 承認(endorsement)は「説明バージョン(explanation)」単位で付ける。
# ===========================================================================

_ENDORSEMENT_LEVELS = ("provisional", "endorsed", "strong")
_EXPLANATION_REVIEW_STATUSES = (
    "teacher_review_required",
    "teacher_approved",
    "needs_revision",
    "rejected",
)


class ExplanationCreateRequest(BaseModel):
    title: str = ""
    body: str = ""
    backing_claims: list[dict] = Field(default_factory=list)
    origin_query_id: str = ""
    shared: bool = False
    # 書いたコース（出所）。任意。共有 OFF の説明はこのコースの学生にだけ届く（IK-0861）。
    course_id: str = ""


class ExplanationPatchRequest(BaseModel):
    title: str | None = None
    body: str | None = None
    backing_claims: list[dict] | None = None
    shared: bool | None = None
    review_status: str | None = None


class EndorsementRequest(BaseModel):
    level: str = "endorsed"
    expertise_tag: str = ""
    note: str = ""


class CandidateFromQueryRequest(BaseModel):
    course_id: str
    question: str = ""
    answer_text: str = ""
    origin_query_id: str = ""
    max_claims: int = 100


class ExplanationOut(BaseModel):
    id: str
    component_id: str
    course_id: str
    kind: str
    author_id: str = ""
    author_name: str = ""
    title: str = ""
    body: str = ""
    backing_claims: list[dict] = Field(default_factory=list)
    origin_query_id: str = ""
    review_status: str = "teacher_review_required"
    shared: bool = False
    endorsement_summary: dict = Field(default_factory=dict)
    endorsement_label: str = ""
    citation_count: int = 0
    created_at: str = ""
    updated_at: str = ""
    # IK-0925: この利用者が公開・共有の設定を変えられるか（著者 or SYSTEM_ADMIN）。
    can_edit: bool = False
    edit_note: str = ""
    # IK-0926: 著者自身の支持は記録するが人数に数えない — その事実文。
    support_note: str = ""
    # IK-0926: 学生のどこに届くかの事実文（学習者向けの配信条件と同じ条件）。
    delivery_note: str = ""
    # IK-0923: 標準の説明の本文が要約に追随したとき、既存の査読・支持が前の本文に対するものである事実文。
    body_note: str = ""
    # IK-0924: 引用の列挙（引用先コースの題名・意図・引用者・日時。件数は出さない）。
    citations: list[dict] = Field(default_factory=list)
    # IK-0925: この利用者が有効な支持をしているか（［支持を取り消す］はこのときだけ出す）。
    my_support: bool = False
    # IK-0960: 標準の説明の根拠（部品の evidence_claims を読み時に解決した主張。本文の抜粋のみ）。
    evidence_claims: list[dict] = Field(default_factory=list)
    evidence_document_id: str = ""
    evidence_note: str = ""
    # IK-0984: 査読（学生への公開）の設定ができるか。標準の説明（著者なし）は、その論文を
    # 編集できる教員も査読できる（本文の書き換えは can_edit のまま）。
    can_review: bool = False
    # IK-0984: 承認済みの標準の説明に、この利用者がもう一人の査読者として査読できるか。
    second_review_available: bool = False
    # IK-0985: 操作の後の知らせ（方向・届く先を言う。PATCH の応答だけに入る）。
    outcome_fact: str = ""
    # IK-1023 の残り（第 7 波）: 誰がいつ査読したか（いまの承認の期間の査読者・名前と日付）。
    review_line: str = ""
    # IK-1077（第 9 波）: この利用者が別のコースで引用できるか（``cite_explanation`` の 403 と同じ条件）と、
    # できないときの事実文。
    can_cite: bool = True
    cite_note: str = ""


#: IK-0960: 標準の説明の根拠の主張を解決できなかったときの事実文。
STANDARD_EXPLANATION_NO_EVIDENCE_NOTE = (
    "この部品に根拠の主張の記録が無いため、根拠へは渡れません。"
    "部品の「深く検討」から、部品が拠る式・主張を確かめられます。"
)
#: 根拠の主張の抜粋の長さ。
_EVIDENCE_CLAIM_EXCERPT_CHARS = 160
#: 標準の説明に添える根拠の主張の上限（多い部品でもカードを縦に伸ばさない）。
_EVIDENCE_CLAIM_LIMIT = 6


def _standard_evidence_claims(component: Any) -> tuple[list[dict], str]:
    """部品の ``evidence_claims`` を live の主張に解決する（IK-0960・fail-soft・読み時）。

    戻り値は ``([{claim_id, text}], document_id)``。``claim_id`` は DB UUID（要素文脈で開ける）、
    ``text`` は本文の抜粋。解決できないものは落とす（推測で結ばない）。
    """
    refs = [str(r) for r in (getattr(component, "evidence_claims", None) or []) if str(r or "").strip()]
    scope = getattr(component, "source_scope", None)
    document_id = str(getattr(scope, "document_id", "") or "").strip()
    if not refs:
        return [], document_id
    session = _pg_session()
    try:
        params: dict[str, Any] = {"ids": refs}
        where_doc = ""
        if document_id and _is_db_uuid(document_id):
            where_doc = " AND document_id = CAST(:doc AS uuid)"
            params["doc"] = document_id
        rows = session.execute(
            sa_text(
                "SELECT id::text, text, document_id::text FROM theory_claims_live "
                "WHERE (id::text = ANY(:ids) OR (jsonb_typeof(source_scope->'legacy_ids') = 'array' "
                "AND (source_scope->'legacy_ids') ?| CAST(:ids AS text[])))" + where_doc
            ),
            params,
        ).fetchall()
    except Exception:  # noqa: BLE001 — 表示の補助（fail-soft）
        logger.debug("standard explanation evidence lookup failed", exc_info=True)
        return [], document_id
    finally:
        session.close()
    out: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        claim_id = str(row[0] or "")
        if not claim_id or claim_id in seen:
            continue
        seen.add(claim_id)
        text = " ".join(str(row[1] or "").split())
        if len(text) > _EVIDENCE_CLAIM_EXCERPT_CHARS:
            text = text[: _EVIDENCE_CLAIM_EXCERPT_CHARS] + "…"
        out.append({"claim_id": claim_id, "text": text})
        if not document_id and len(row) > 2 and row[2]:
            document_id = str(row[2])
        if len(out) >= _EVIDENCE_CLAIM_LIMIT:
            break
    return out, document_id


def _my_active_supports(explanation_ids: list[str], user_id: str) -> set[str]:
    """利用者が有効な支持（取り消していない）をしている説明の id（IK-0925・fail-soft）。"""
    if not explanation_ids or not user_id or not _is_db_uuid(user_id):
        return set()
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text(
                "SELECT explanation_id::text FROM component_endorsements "
                "WHERE explanation_id = ANY(CAST(:ids AS uuid[])) "
                "AND endorser_id = CAST(:uid AS uuid) AND NOT revoked"
            ),
            {"ids": explanation_ids, "uid": user_id},
        ).fetchall()
    except Exception:  # noqa: BLE001
        logger.debug("my support lookup failed", exc_info=True)
        return set()
    finally:
        session.close()
    return {str(r[0]) for r in rows}


class EndorsementOut(BaseModel):
    id: str
    explanation_id: str
    endorser_id: str
    endorser_name: str = ""
    level: str = "endorsed"
    expertise_tag: str = ""
    note: str = ""
    created_at: str = ""
    # IK-0926: 著者自身の支持か（記録は残すが人数に数えない）。
    is_author: bool = False
    role_label: str = ""


def _endorsement_label(summary: dict) -> str:
    """支持の厚みを段階ラベルにする(数値スコアは学習者に出さない)。

    正本は ``core.label_vocab.explanation_support_label``（IK-0924）。人数は著者を除き
    取り消しを除いた支持の数（``core.explanation_governance``・IK-0926）。
    """
    return explanation_support_label(summary)


def _iso(value: Any) -> str:
    if value is None:
        return ""
    try:
        return value.isoformat()
    except AttributeError:
        return str(value)


_EXPLANATION_SELECT = """
    SELECT e.id, e.component_id, e.course_id, e.kind, e.author_id,
           COALESCE(NULLIF(BTRIM(u.profile_name), ''), ''), e.title, e.body, e.backing_claims,
           e.origin_query_id, e.review_status, e.shared, e.created_at, e.updated_at,
           COALESCE(s.endorser_count, 0), COALESCE(s.strong_count, 0),
           COALESCE(s.provisional_count, 0), COALESCE(s.expertise_breadth, 0),
           COALESCE(c.cnt, 0),
           """ + _xgov.AUTHOR_ENDORSED_SQL + """ AS author_endorsed,
           """ + _xgov.NON_AUTHOR_REVIEWED_SQL + """ AS non_author_reviewed
    FROM component_explanations e
    LEFT JOIN users u ON u.id = e.author_id
    LEFT JOIN """ + _xgov.COUNTED_ENDORSEMENT_SUMMARY_SQL + """ s ON s.explanation_id = e.id
    LEFT JOIN (
        SELECT explanation_id, COUNT(*) AS cnt FROM component_citations GROUP BY explanation_id
    ) c ON c.explanation_id = e.id
"""


def _explanation_can_cite(author_id: str, shared: bool, viewer: dict | None) -> bool:
    """別のコースで引用できるか（IK-1077。``cite_explanation`` の 403 と同じ条件の正本）。"""
    if shared:
        return True
    if not viewer:
        return False
    if viewer.get("role") == ROLE_SYSTEM_ADMIN:
        return True
    return bool(author_id) and author_id == str(viewer.get("id") or "")


def _explanation_can_edit(author_id: str, viewer: dict | None) -> bool:
    """公開・共有・本文を変えられるか（``patch_explanation`` の 403 と同じ条件 — IK-0925）。"""
    if not viewer:
        return False
    if viewer.get("role") == ROLE_SYSTEM_ADMIN:
        return True
    return bool(author_id) and author_id == str(viewer.get("id") or "")


def _standard_reviewers(explanation_ids: list[str]) -> dict[str, list[str]]:
    """標準の説明ごとの、いまの承認の期間の査読者（IK-0984・正本の SQL は governance）。

    取れなければ空（fail-soft — 呼び出し側は「記帳なし」として扱う）。
    """
    ids = [i for i in explanation_ids if i]
    if not ids:
        return {}
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text(
                "SELECT e.id::text, ARRAY(SELECT DISTINCT x.changed_by::text FROM ("
                + _xgov.STANDARD_REVIEWERS_SQL
                + ") x) FROM component_explanations e WHERE e.id::text = ANY(:ids)"
            ),
            {"ids": ids},
        ).fetchall()
    except Exception:  # noqa: BLE001
        session.rollback()
        logger.warning("Failed to load standard explanation reviewers", exc_info=True)
        return {}
    finally:
        session.close()
    return {str(r[0]): [str(u) for u in (r[1] or []) if u] for r in rows}


def _explanation_review_lines(rows: list[Any]) -> dict[str, str]:
    """承認済みの説明ごとの「査読: 名前・日付（著者）／ 名前・日付」（IK-1023 の残り・fail-soft）。

    材料は governance の :data:`~core.explanation_governance.STANDARD_REVIEWERS_SQL` と同じ
    いまの承認の期間の記帳（遷移とも一人の査読）。人に見せる名前は profile_name だけ。
    """
    approved = {
        str(r[0]): str(r[4] or "")
        for r in rows
        if str(r[10] or "") == "teacher_approved"
    }
    if not approved:
        return {}
    session = _pg_session()
    try:
        recs = session.execute(
            sa_text(
                "SELECT e.id::text, rv.changed_by::text, rv.created_at,"
                " COALESCE(NULLIF(BTRIM(u.profile_name), ''), '')"
                " FROM component_explanations e"
                " JOIN theory_review_events rv ON rv.entity_type = :entity AND rv.entity_id = e.id::text"
                " LEFT JOIN users u ON u.id = rv.changed_by"
                " WHERE e.id::text = ANY(:ids)"
                " AND rv.id IN (SELECT x.id FROM ("
                + _xgov.STANDARD_REVIEWERS_SQL.replace("SELECT rv.changed_by", "SELECT rv.id", 1)
                + ") x)"
                " ORDER BY rv.created_at ASC"
            ),
            {"ids": list(approved), "entity": AUDIT_ENTITY_EXPLANATION},
        ).fetchall()
    except Exception:  # noqa: BLE001 — 名前が引けなくても説明カードは出す
        session.rollback()
        logger.warning("Failed to load explanation review records", exc_info=True)
        return {}
    finally:
        session.close()
    parts: dict[str, list[str]] = {}
    seen: dict[str, set[str]] = {}
    for exp_id, changed_by, created_at, profile_name in recs:
        exp_id = str(exp_id)
        who = str(changed_by or "")
        if who in seen.setdefault(exp_id, set()):
            continue
        seen[exp_id].add(who)
        name = _account_display.label_or_unregistered(profile_name)
        date = _iso(created_at)[:10]
        role = "（著者）" if who and who == approved.get(exp_id) else ""
        parts.setdefault(exp_id, []).append(f"{name}・{date}{role}" if date else f"{name}{role}")
    return {k: "査読: " + " ／ ".join(v) for k, v in parts.items() if v}


def _can_review_standard(component: Any, current_user: dict | None) -> bool:
    """標準の説明を査読できるか（IK-0984: 管理者か、部品の論文を編集できる教員）。"""
    if not current_user or component is None:
        return False
    if current_user.get("role") == ROLE_SYSTEM_ADMIN:
        return True
    try:
        _ensure_component_editable(component, current_user)
        return True
    except HTTPException:
        return False
    except Exception:  # noqa: BLE001 — 判定できなければ査読させない（fail-closed）
        logger.warning("standard explanation review permission check failed", exc_info=True)
        return False


def _row_to_explanation_out(
    row: Any,
    viewer: dict | None = None,
    *,
    standard_reviewable: bool = False,
    standard_reviewers: list[str] | None = None,
    personal_reviewers: list[str] | None = None,
) -> ExplanationOut:
    summary = {
        "endorser_count": int(row[14] or 0),
        "strong_count": int(row[15] or 0),
        "provisional_count": int(row[16] or 0),
        "expertise_breadth": int(row[17] or 0),
    }
    kind = str(row[3] or "personal")
    author_id = str(row[4]) if row[4] else ""
    course_id = str(row[2] or "")
    review_status = str(row[10] or "teacher_review_required")
    shared = bool(row[11])
    author_endorsed = bool(row[19]) if len(row) > 19 else False
    non_author_reviewed = bool(row[20]) if len(row) > 20 else False
    can_edit = _explanation_can_edit(author_id, viewer)
    is_standard = kind == "standard"
    reviewers = list(standard_reviewers or []) if is_standard else []
    viewer_id = str((viewer or {}).get("id") or "")
    # IK-1023（第 6 波・オーナー判断の推奨）: 教員の説明は、部品の論文を編集できる教員（著者以外）が、
    # 著者が査読して共有 ON にした説明に「もう一人の査読者として査読する」を記帳できる。判定の材料
    # （編集できるか）は標準の説明と同じ ``standard_reviewable``（呼び出し側が 1 回だけ判定する）。
    personal_second = bool(
        not is_standard
        and not can_edit
        and standard_reviewable
        and review_status == "teacher_approved"
        and shared
        and not non_author_reviewed
        and viewer_id
        and viewer_id != author_id
        and viewer_id not in (personal_reviewers or [])
    )
    can_review = can_edit or (is_standard and standard_reviewable) or personal_second
    if can_edit or (is_standard and standard_reviewable):
        edit_note = ""
    elif is_standard:
        edit_note = _xgov.EXPLANATION_STANDARD_REVIEWER_NOTE
    else:
        # 本文・題名・共有の設定は著者だけ（もう一人の査読者になれる教員にも同じ事実文を出す）。
        edit_note = _xgov.EXPLANATION_AUTHOR_ONLY_NOTE
    return ExplanationOut(
        id=str(row[0]),
        component_id=str(row[1]),
        course_id=course_id,
        kind=kind,
        author_id=author_id,
        # IK-1007: 人に見せる名前は profile_name だけ（ログイン ID を出さない）。
        author_name=_account_display.label_or_unregistered(row[5]) if author_id else "",
        title=str(row[6] or ""),
        body=str(row[7] or ""),
        backing_claims=_json_value(row[8], []),
        origin_query_id=str(row[9] or ""),
        review_status=review_status,
        shared=shared,
        endorsement_summary=summary,
        endorsement_label=_endorsement_label(summary),
        citation_count=int(row[18] or 0),
        created_at=_iso(row[12]),
        updated_at=_iso(row[13]),
        can_edit=can_edit,
        can_review=can_review,
        second_review_available=bool(
            (
                is_standard
                and can_review
                and review_status == "teacher_approved"
                and len(reviewers) == 1
                and viewer_id
                and viewer_id not in reviewers
            )
            or personal_second
        ),
        edit_note=edit_note,
        can_cite=_explanation_can_cite(author_id, shared, viewer),
        cite_note=(
            ""
            if _explanation_can_cite(author_id, shared, viewer)
            else _xgov.citation_blocked_note(is_standard=is_standard)
        ),
        support_note=_xgov.EXPLANATION_AUTHOR_SUPPORT_NOT_COUNTED_NOTE if author_endorsed else "",
        delivery_note=_xgov.explanation_delivery_note(
            kind=kind,
            review_status=review_status,
            shared=shared,
            has_source_course=bool(course_id),
            non_author_reviewed=non_author_reviewed,
            standard_reviewers=len(reviewers) if is_standard else None,
        ),
    )


def _citations_for_explanations(explanation_ids: list[str]) -> dict[str, list[dict]]:
    """説明ごとの引用の列挙（IK-0924。引用先コースの題名・意図ラベル・引用者・日時）。

    件数は出さない。失敗しても一覧は返す（引用欄が空になるだけ — fail-soft）。
    """
    if not explanation_ids:
        return {}
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT ci.explanation_id::text, COALESCE(lc.title, ''), ci.citation_intent,
                       COALESCE(NULLIF(BTRIM(u.profile_name), ''), ''), ci.created_at,
                       COALESCE(ci.citing_course_id::text, ''), COALESCE(ci.citing_user_id::text, '')
                  FROM component_citations ci
                  LEFT JOIN learning_courses lc ON lc.id = ci.citing_course_id
                  LEFT JOIN users u ON u.id = ci.citing_user_id
                 WHERE ci.explanation_id::text = ANY(:ids)
                 ORDER BY ci.created_at ASC
            """),
            {"ids": list(explanation_ids)},
        ).fetchall()
    except Exception:
        session.rollback()
        logger.warning("Failed to load citations for explanations", exc_info=True)
        return {}
    finally:
        session.close()
    out: dict[str, list[dict]] = {}
    seen: set[tuple] = set()
    for r in rows:
        intent = str(r[2] or "")
        # IK-1154: 同じ説明・同じ引用先・同じ意図・同じ引用者の重複行は 1 行に畳む（行は消さない・最初の引用を見せる）。
        key = (str(r[0]), str(r[5] or "") if len(r) > 5 else "", intent, str(r[6] or "") if len(r) > 6 else "")
        if len(r) > 6 and key[1] and key[3]:
            if key in seen:
                continue
            seen.add(key)
        out.setdefault(str(r[0]), []).append({
            "course_title": str(r[1] or ""),
            "citation_intent_label": CITATION_INTENT_LABELS.get(intent, "") if intent else "",
            "citer_name": _account_display.label_or_unregistered(r[3]),
            "cited_at": _iso(r[4]),
        })
    return out


def _explanation_context(explanation_id: str) -> tuple[str, str, str, bool, str] | None:
    """(component_id, course_id, author_id, shared, review_status) を返す。"""
    session = _pg_session()
    try:
        row = session.execute(
            sa_text(
                "SELECT component_id, course_id, author_id, shared, review_status "
                "FROM component_explanations WHERE id = CAST(:id AS uuid)"
            ),
            {"id": explanation_id},
        ).fetchone()
        if not row:
            return None
        return (
            str(row[0]),
            str(row[1] or ""),
            str(row[2]) if row[2] else "",
            bool(row[3]),
            str(row[4] or ""),
        )
    finally:
        session.close()


def _get_explanation_out(explanation_id: str, viewer: dict | None = None) -> ExplanationOut | None:
    session = _pg_session()
    try:
        row = session.execute(
            sa_text(_EXPLANATION_SELECT + " WHERE e.id = CAST(:id AS uuid)"),
            {"id": explanation_id},
        ).fetchone()
    finally:
        session.close()
    if not row:
        return None
    kwargs: dict[str, Any] = {}
    is_standard_row = str(row[3] or "") == "standard"
    viewer_is_author = bool(row[4]) and str(row[4]) == str((viewer or {}).get("id") or "")
    if is_standard_row or (viewer and not viewer_is_author):
        # IK-0984 / IK-1023: 査読者と、この利用者が（もう一人の）査読者になれるかを一覧と同じ規則で。
        reviewers = _standard_reviewers([str(row[0])]).get(str(row[0]), [])
        if is_standard_row:
            kwargs["standard_reviewers"] = reviewers
        else:
            kwargs["personal_reviewers"] = reviewers
        try:
            component = _get_component(str(row[1]))
        except Exception:  # noqa: BLE001 — 判定できなければ査読させない（fail-closed）
            component = None
        kwargs["standard_reviewable"] = _can_review_standard(component, viewer)
    out = _row_to_explanation_out(row, viewer, **kwargs)
    out.citations = _citations_for_explanations([out.id]).get(out.id, [])
    out.review_line = _explanation_review_lines([row]).get(out.id, "")
    return out


#: 標準の説明（A層由来 summary の遅延生成）を用意できなかったときの事実文（IK-0891）。
#: 一覧 API は応答ヘッダ ``X-Explanation-Fact``（UTF-8 の percent-encode）でこの文を返す
#: （一覧の形 = list[ExplanationOut] は変えない）。
STANDARD_EXPLANATION_UNAVAILABLE_FACT = "標準の説明を用意できませんでした。独自解釈は追加できます。"
#: 独自解釈の保存に失敗したときの事実文（IK-0891。英語の内部文を画面に出さない）。
EXPLANATION_CREATE_FAILED_FACT = "説明を保存できませんでした。時間をおいてもう一度お試しください。"


def _standard_body_was_edited_by_person(explanation_id: str) -> bool:
    """人が標準の説明の本文・題名を書き換えた記帳があるか（あれば自動では追随させない）。"""
    session = _pg_session()
    try:
        row = session.execute(
            sa_text(
                "SELECT 1 FROM theory_review_events "
                "WHERE entity_type = :etype AND entity_id = :eid "
                "AND metadata->>'action' = :action LIMIT 1"
            ),
            {"etype": AUDIT_ENTITY_EXPLANATION, "eid": explanation_id,
             "action": _xgov.EXPLANATION_BODY_EDIT_ACTION},
        ).fetchone()
        return bool(row)
    finally:
        session.close()


def _refresh_standard_explanation_body(component: TheoryComponentOut, existing: Any) -> bool:
    """標準の説明の本文を部品の現在の要約へ追随させる（IK-0923）。

    標準の説明は初回参照時の要約の写しだった。再解析で要約が直ったら本文も追随させる。
    旧本文・旧題名は監査行の metadata に退避する（P4 — 失わない）。既存の査読
    （review_status）と支持は消さず、一覧が「前の本文に対するもの」と事実文で示す
    （``_standard_body_note``）。人が本文を書き換えた記帳がある行は追随させない。

    Returns:
        本文を書き換えたら True。
    """
    explanation_id = str(existing[0])
    old_title = str(existing[1] or "")
    old_body = str(existing[2] or "")
    review_status = str(existing[3] or "")
    new_body = str(getattr(component, "summary", "") or "")
    new_title = str(getattr(component, "name", "") or "") or old_title
    if not new_body.strip() or (new_body == old_body and new_title == old_title):
        return False
    try:
        if _standard_body_was_edited_by_person(explanation_id):
            return False
    except Exception:
        logger.warning("Failed to check body edits for %s", explanation_id, exc_info=True)
        return False
    session = _pg_session()
    try:
        session.execute(
            sa_text(
                "UPDATE component_explanations SET body = :body, title = :title, updated_at = now() "
                "WHERE id = CAST(:id AS uuid) AND kind = 'standard'"
            ),
            {"id": explanation_id, "body": new_body, "title": new_title},
        )
        session.commit()
    except Exception:
        session.rollback()
        logger.warning("Failed to refresh standard explanation %s", explanation_id, exc_info=True)
        return False
    finally:
        session.close()
    _record_review_event(
        AUDIT_ENTITY_EXPLANATION, explanation_id, review_status, review_status, None,
        {
            "action": _xgov.STANDARD_BODY_REFRESHED_ACTION,
            "component_id": str(component.id),
            "previous_title": old_title,
            "previous_body": old_body,
        },
    )
    return True


def _standard_body_note(explanation_id: str, review_status: str) -> str:
    """本文が追随した後も、査読・支持が前の本文に対するものなら事実文を返す（IK-0923）。"""
    session = _pg_session()
    try:
        refreshed_at = session.execute(
            sa_text(
                "SELECT MAX(created_at) FROM theory_review_events "
                "WHERE entity_type = :etype AND entity_id = :eid AND metadata->>'action' = :action"
            ),
            {"etype": AUDIT_ENTITY_EXPLANATION, "eid": explanation_id,
             "action": _xgov.STANDARD_BODY_REFRESHED_ACTION},
        ).scalar()
        if refreshed_at is None:
            return ""
        prior_support = session.execute(
            sa_text(
                "SELECT 1 FROM component_endorsements WHERE explanation_id = CAST(:eid AS uuid) "
                "AND NOT revoked AND updated_at <= :at LIMIT 1"
            ),
            {"eid": explanation_id, "at": refreshed_at},
        ).fetchone()
        prior_review = False
        if review_status == "teacher_approved":
            later_review = session.execute(
                sa_text(
                    "SELECT 1 FROM theory_review_events WHERE entity_type = :etype AND entity_id = :eid "
                    "AND new_status = 'teacher_approved' AND old_status <> 'teacher_approved' "
                    "AND created_at > :at LIMIT 1"
                ),
                {"etype": AUDIT_ENTITY_EXPLANATION, "eid": explanation_id, "at": refreshed_at},
            ).fetchone()
            prior_review = not later_review
    except Exception:
        session.rollback()
        logger.warning("Failed to derive standard body note for %s", explanation_id, exc_info=True)
        return ""
    finally:
        session.close()
    return _xgov.STANDARD_BODY_PRIOR_APPROVAL_NOTE if (prior_support or prior_review) else ""


def _ensure_standard_explanation(component: TheoryComponentOut) -> bool:
    """コンポーネントの標準説明(kind='standard')が無ければ、A層由来の summary から遅延生成する。

    A層は component_explanations を作らないため、承認対象を成立させるために C層で補う。
    ``course_id`` は出所で、空なら NULL（IK-0891・migration 091）。

    Returns:
        標準の説明が在る（既存 or 作成できた）なら True。作れなかったら False
        （呼び出し側が事実文にする — 黙って握りつぶさない）。
    """
    review_status = getattr(component, "review_status", "") or "teacher_review_required"
    if review_status not in _EXPLANATION_REVIEW_STATUSES:
        review_status = "teacher_review_required"
    session = _pg_session()
    try:
        existing = session.execute(
            sa_text(
                "SELECT id, title, body, review_status FROM component_explanations "
                "WHERE component_id = CAST(:cid AS uuid) AND kind = 'standard' LIMIT 1"
            ),
            {"cid": component.id},
        ).fetchone()
        if existing:
            session.close()
            _refresh_standard_explanation_body(component, existing)
            return True
        session.execute(
            sa_text("""
                INSERT INTO component_explanations
                    (component_id, course_id, kind, author_id, title, body, review_status)
                VALUES
                    (CAST(:cid AS uuid), :course_id, 'standard', NULL, :title, :body, :review_status)
                ON CONFLICT DO NOTHING
            """),
            {
                "cid": component.id,
                "course_id": (str(component.course_id or "").strip() or None),
                "title": getattr(component, "name", "") or "標準の説明",
                "body": getattr(component, "summary", "") or "",
                "review_status": review_status,
            },
        )
        session.commit()
        return True
    except Exception:
        session.rollback()
        logger.warning("Failed to ensure standard explanation for %s", component.id, exc_info=True)
        return False
    finally:
        session.close()


def _endorsement_summary_for(explanation_id: str) -> dict:
    session = _pg_session()
    try:
        row = session.execute(
            sa_text(
                "SELECT s.endorser_count, s.strong_count, s.provisional_count, s.expertise_breadth "
                "FROM " + _xgov.COUNTED_ENDORSEMENT_SUMMARY_SQL + " s "
                "WHERE s.explanation_id = CAST(:id AS uuid)"
            ),
            {"id": explanation_id},
        ).fetchone()
        if not row:
            return {"endorser_count": 0, "strong_count": 0, "provisional_count": 0, "expertise_breadth": 0}
        return {
            "endorser_count": int(row[0] or 0),
            "strong_count": int(row[1] or 0),
            "provisional_count": int(row[2] or 0),
            "expertise_breadth": int(row[3] or 0),
        }
    finally:
        session.close()


# --- Phase 2: 独自解釈の並存 -------------------------------------------------


@router.get("/theory-components/{component_id}/explanations", response_model=list[ExplanationOut])
def list_component_explanations(
    component_id: str,
    response: Response,
    current_user: dict = Depends(_require_teacher),
) -> list[ExplanationOut]:
    component = _get_component(component_id)
    if not component:
        raise HTTPException(status_code=404, detail="Theory component not found")
    _ensure_component_viewable(component, current_user)
    header_facts: list[str] = []
    if not _ensure_standard_explanation(component):
        header_facts.append(STANDARD_EXPLANATION_UNAVAILABLE_FACT)
    # 第 6 波（IK-1012）: 再解析で置き換わり、新しい部品へ付け替えられなかった説明を消さずに言う。
    stranded = _stranded_explanations_fact(component)
    if stranded:
        header_facts.append(stranded)
    if header_facts:
        response.headers["X-Explanation-Fact"] = quote(" ".join(header_facts))
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text(
                _EXPLANATION_SELECT
                + " WHERE e.component_id = CAST(:cid AS uuid)"
                + " ORDER BY (e.kind = 'standard') DESC, e.created_at ASC"
            ),
            {"cid": component_id},
        ).fetchall()
    finally:
        session.close()
    standard_ids = [str(row[0]) for row in rows if str(row[3] or "") == "standard"]
    viewer_id = str(current_user.get("id") or "")
    # IK-1023: 他の教員の説明（著者が自分でない教員の説明）も、もう一人の査読者の材料を読む。
    others_ids = [
        str(row[0]) for row in rows
        if str(row[3] or "") != "standard" and str(row[4] or "") != viewer_id
    ]
    reviewers_by_id = _standard_reviewers(standard_ids + others_ids)
    # IK-0984 / IK-1023: 部品の論文を編集できる教員かの判定は 1 回（標準の説明の査読と、
    # 教員の説明のもう一人の査読の両方に使う）。
    standard_reviewable = bool(standard_ids or others_ids) and _can_review_standard(component, current_user)
    items = [
        _row_to_explanation_out(
            row,
            current_user,
            standard_reviewable=standard_reviewable,
            standard_reviewers=reviewers_by_id.get(str(row[0]), []),
            personal_reviewers=reviewers_by_id.get(str(row[0]), []),
        )
        for row in rows
    ]
    citations = _citations_for_explanations([it.id for it in items])
    review_lines = _explanation_review_lines(list(rows))
    for it in items:
        it.review_line = review_lines.get(it.id, "")
    my_supports = _my_active_supports([it.id for it in items], str(current_user.get("id") or ""))
    evidence: tuple[list[dict], str] | None = None
    for it in items:
        it.citations = citations.get(it.id, [])
        it.my_support = it.id in my_supports
        if it.kind == "standard":
            it.body_note = _standard_body_note(it.id, it.review_status)
            # IK-0960: 標準の説明は部品の要約なので、根拠は部品の evidence_claims。
            if evidence is None:
                evidence = _standard_evidence_claims(component)
            it.evidence_claims, it.evidence_document_id = evidence
            if not it.evidence_claims:
                it.evidence_note = STANDARD_EXPLANATION_NO_EVIDENCE_NOTE
    return items


@router.post("/theory-components/{component_id}/explanations", response_model=ExplanationOut)
def create_component_explanation(
    component_id: str,
    body: ExplanationCreateRequest,
    current_user: dict = Depends(_require_teacher),
) -> ExplanationOut:
    component = _get_component(component_id)
    if not component:
        raise HTTPException(status_code=404, detail="Theory component not found")
    # 独自解釈は自分が閲覧できるコンポーネントに追加できる(教員間共有が目的)。
    # 権限は部品の document 単位（IK-0861）。course_id は「どのコースで書いたか」の
    # 出所で、指定があれば本人が閲覧できるコースのときだけ記録する（共有 OFF の説明は
    # このコースの学生にだけ届く）。
    _ensure_component_viewable(component, current_user)
    authored_course_id = (body.course_id or "").strip()
    if authored_course_id:
        _ensure_viewable(authored_course_id, current_user)
    else:
        authored_course_id = component.course_id or ""
    # 出所が無いときは NULL（空文字は FK を満たさない — IK-0891・migration 091）。
    authored_course_id = authored_course_id.strip() or None
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                INSERT INTO component_explanations
                    (component_id, course_id, kind, author_id, title, body,
                     backing_claims, origin_query_id, shared)
                VALUES
                    (CAST(:cid AS uuid), :course_id, 'personal', CAST(:author AS uuid),
                     :title, :body, CAST(:backing AS jsonb), :origin, :shared)
                RETURNING id
            """),
            {
                "cid": component_id,
                "course_id": authored_course_id,
                "author": current_user["id"],
                "title": body.title or "",
                "body": body.body or "",
                "backing": json.dumps(body.backing_claims or [], ensure_ascii=False),
                "origin": body.origin_query_id or "",
                "shared": bool(body.shared),
            },
        ).fetchone()
        session.commit()
    except Exception:
        session.rollback()
        logger.exception("Failed to create explanation for %s", component_id)
        raise HTTPException(status_code=500, detail=EXPLANATION_CREATE_FAILED_FACT)
    finally:
        session.close()
    explanation_id = str(row[0])
    _record_review_event(
        AUDIT_ENTITY_EXPLANATION, explanation_id, "", "teacher_review_required", current_user.get("id"),
        {"action": "create", "component_id": component_id},
    )
    out = _get_explanation_out(explanation_id, current_user)
    if not out:
        raise HTTPException(status_code=500, detail="Failed to load explanation")
    return out


@router.patch("/explanations/{explanation_id}", response_model=ExplanationOut)
def patch_explanation(
    explanation_id: str,
    body: ExplanationPatchRequest,
    current_user: dict = Depends(_require_teacher),
) -> ExplanationOut:
    ctx = _explanation_context(explanation_id)
    if not ctx:
        raise HTTPException(status_code=404, detail="Explanation not found")
    _component_id, course_id, author_id, old_shared, old_review_status = ctx
    is_admin = current_user.get("role") == ROLE_SYSTEM_ADMIN
    is_author = bool(author_id) and author_id == current_user.get("id")
    is_standard = not author_id and _explanation_is_standard(explanation_id)
    personal_second_review = False
    if not is_admin and not is_author:
        if not is_standard and author_id:
            # IK-1023（第 6 波・オーナー判断の推奨）: 教員の説明に著者以外ができるのは、著者が査読して
            # 共有 ON にした説明への「もう一人の査読者として査読する」だけ（部品の論文を編集できる
            # 教員に限る）。本文・題名・根拠の主張・共有の設定は著者のまま。
            only_review = (
                body.review_status == "teacher_approved"
                and body.title is None and body.body is None
                and body.backing_claims is None and body.shared is None
            )
            if not (
                only_review
                and old_review_status == "teacher_approved"
                and old_shared
                and _can_review_standard(_get_component(_component_id), current_user)
            ):
                raise HTTPException(status_code=403, detail=_xgov.EXPLANATION_PERSONAL_SECOND_REVIEW_ONLY)
            personal_second_review = True
        # IK-0984（オーナー判断の推奨）: 著者のいない標準の説明は、部品の論文を編集できる
        # 教員が査読・共有を設定できる。本文・題名・根拠の主張は管理者だけ（AI の要約を
        # 査読者が黙って書き換えない）。
        elif not (is_standard and _can_review_standard(_get_component(_component_id), current_user)):
            raise HTTPException(status_code=403, detail="Only the author or an admin can edit this explanation")
        if body.title is not None or body.body is not None or body.backing_claims is not None:
            raise HTTPException(status_code=403, detail=_xgov.EXPLANATION_STANDARD_BODY_ADMIN_ONLY)
    if body.review_status is not None and body.review_status not in _EXPLANATION_REVIEW_STATUSES:
        raise HTTPException(status_code=422, detail="Invalid review_status")
    # IK-0984: 承認済みの標準の説明への査読は「もう一人の査読者」としての記帳（状態は変わらない）。
    additional_review = bool(
        (is_standard or personal_second_review)
        and body.review_status == "teacher_approved"
        and old_review_status == "teacher_approved"
    )
    if additional_review and str(current_user.get("id") or "") in _standard_reviewers(
        [explanation_id]
    ).get(explanation_id, []):
        raise HTTPException(status_code=409, detail=_xgov.EXPLANATION_ALREADY_REVIEWED_BY_YOU)

    sets = ["updated_at = now()"]
    params: dict[str, Any] = {"id": explanation_id}
    if body.title is not None:
        sets.append("title = :title")
        params["title"] = body.title
    if body.body is not None:
        sets.append("body = :body")
        params["body"] = body.body
    if body.backing_claims is not None:
        sets.append("backing_claims = CAST(:backing AS jsonb)")
        params["backing"] = json.dumps(body.backing_claims, ensure_ascii=False)
    if body.shared is not None:
        sets.append("shared = :shared")
        params["shared"] = bool(body.shared)
    if body.review_status is not None:
        sets.append("review_status = :review_status")
        params["review_status"] = body.review_status

    session = _pg_session()
    try:
        session.execute(
            sa_text(f"UPDATE component_explanations SET {', '.join(sets)} WHERE id = CAST(:id AS uuid)"),
            params,
        )
        session.commit()
    except Exception:
        session.rollback()
        logger.exception("Failed to patch explanation %s", explanation_id)
        raise HTTPException(status_code=500, detail="Failed to update explanation")
    finally:
        session.close()

    if body.review_status is not None and body.review_status != old_review_status:
        _record_review_event(
            AUDIT_ENTITY_EXPLANATION, explanation_id, old_review_status, body.review_status, current_user.get("id"),
        )
    elif additional_review:
        # IK-0984: もう一人の査読者（査読者は changed_by に残る — 新しい列を作らない）。
        _record_review_event(
            AUDIT_ENTITY_EXPLANATION, explanation_id, old_review_status, old_review_status, current_user.get("id"),
            {"action": _xgov.STANDARD_ADDITIONAL_REVIEW_ACTION},
        )
    if body.body is not None or body.title is not None:
        # IK-0923: 人が本文・題名を書き換えた記帳。以後、標準の説明を要約へ自動で追随させない。
        _record_review_event(
            AUDIT_ENTITY_EXPLANATION, explanation_id, old_review_status, old_review_status, current_user.get("id"),
            {"action": _xgov.EXPLANATION_BODY_EDIT_ACTION},
        )
    if body.backing_claims is not None:
        # claim 紐づけの確定/却下は「価値判断の関門」の状態変更（設計原則3: 状態変更は監査）。
        # 却下は行削除ではなく status='rejected' で保持する前提（P4）で、件数の内訳を残す。
        confirmed_count = sum(
            1 for b in body.backing_claims if isinstance(b, dict) and bool(b.get("confirmed"))
        )
        rejected_count = sum(
            1 for b in body.backing_claims if isinstance(b, dict) and b.get("status") == "rejected"
        )
        _record_review_event(
            AUDIT_ENTITY_EXPLANATION, explanation_id, "", "backing_claims_updated", current_user.get("id"),
            {
                "action": "backing_claims_update",
                "total": len(body.backing_claims),
                "confirmed": confirmed_count,
                "rejected": rejected_count,
            },
        )
    out = _get_explanation_out(explanation_id, current_user)
    if not out:
        raise HTTPException(status_code=404, detail="Explanation not found")
    # IK-0985: 何が変わったかを方向付きで言い、いまの届く先を続ける（文言の正本は governance）。
    head = ""
    if additional_review:
        head = _xgov.EXPLANATION_SECOND_REVIEW_FACT
    elif body.review_status == "teacher_approved" and old_review_status != "teacher_approved":
        head = _xgov.EXPLANATION_APPROVED_FACT
    elif body.shared is not None and bool(body.shared) != bool(old_shared):
        head = _xgov.EXPLANATION_SHARED_ON_FACT if body.shared else _xgov.EXPLANATION_SHARED_OFF_FACT
    if head:
        out.outcome_fact = " ".join(v for v in (head, out.delivery_note) if v)
    return out


def _explanation_is_standard(explanation_id: str) -> bool:
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("SELECT kind FROM component_explanations WHERE id = CAST(:id AS uuid)"),
            {"id": explanation_id},
        ).fetchone()
    except Exception:  # noqa: BLE001
        session.rollback()
        return False
    finally:
        session.close()
    return bool(row) and str(row[0] or "") == "standard"


# --- Phase 1: 承認の重み -----------------------------------------------------


@router.post("/explanations/{explanation_id}/endorse", response_model=ExplanationOut)
def endorse_explanation(
    explanation_id: str,
    body: EndorsementRequest,
    current_user: dict = Depends(_require_teacher),
) -> ExplanationOut:
    ctx = _explanation_context(explanation_id)
    if not ctx:
        raise HTTPException(status_code=404, detail="Explanation not found")
    _component_id, course_id, author_id, _shared, _review_status = ctx
    _ensure_explanation_viewable(_component_id, course_id, current_user)
    level = (body.level or "endorsed").strip().lower()
    if level not in _ENDORSEMENT_LEVELS:
        raise HTTPException(status_code=422, detail="Invalid endorsement level")
    session = _pg_session()
    prior_revoked: bool | None = None  # IK-1154: None = 支持の行が無かった
    try:
        # IK-1154: prior（同じ文のスナップショット = upsert 前の行）で、付け直しか・取り消しの復帰かを知る。
        # RETURNING (xmax = 0) は Postgres の定番イディオムで「本当に INSERT されたか
        # （ON CONFLICT で UPDATE に倒れたのではないか）」を区別する。新規承認時のみ
        # 通知するため（再承認・revoked 解除での重複通知を避けるため, N14）に使う。
        row = session.execute(
            sa_text("""
                WITH prior AS (
                    SELECT revoked FROM component_endorsements
                     WHERE explanation_id = CAST(:eid AS uuid) AND endorser_id = CAST(:uid AS uuid)
                )
                INSERT INTO component_endorsements
                    (explanation_id, endorser_id, level, expertise_tag, note, revoked, updated_at)
                VALUES
                    (CAST(:eid AS uuid), CAST(:uid AS uuid), :level, :tag, :note, FALSE, now())
                ON CONFLICT (explanation_id, endorser_id)
                DO UPDATE SET level = EXCLUDED.level,
                              expertise_tag = EXCLUDED.expertise_tag,
                              note = EXCLUDED.note,
                              revoked = FALSE,
                              updated_at = now()
                RETURNING (xmax = 0) AS inserted, (SELECT revoked FROM prior) AS prior_revoked
            """),
            {
                "eid": explanation_id,
                "uid": current_user["id"],
                "level": level,
                "tag": body.expertise_tag or "",
                "note": body.note or "",
            },
        ).fetchone()
        session.commit()
        is_new_endorsement = bool(row[0]) if row else False
        if row is not None and len(row) > 1 and row[1] is not None:
            prior_revoked = bool(row[1])
        elif row is not None and not is_new_endorsement:
            prior_revoked = False  # 付け直し（前の行の取り消しの有無が読めないときは有効だったとみなす）
    except Exception:
        session.rollback()
        logger.exception("Failed to endorse explanation %s", explanation_id)
        raise HTTPException(status_code=500, detail="Failed to endorse")
    finally:
        session.close()
    _record_review_event(
        AUDIT_ENTITY_ENDORSEMENT, explanation_id, "", level, current_user.get("id"),
        {"action": "endorse", "expertise_tag": body.expertise_tag or ""},
    )
    # 横断インボックス fan-out（N14, best-effort）: 説明の作者へ「承認を受けた」通知。
    # standard 説明（A層由来・author_id なし）はスキップ、自己承認もスキップする。
    endorser_id = str(current_user.get("id") or "")
    if is_new_endorsement and author_id and author_id != endorser_id:
        try:
            cross_layer_notify.notify_user(
                author_id,
                cross_layer_notify.NOTIF_EXPLANATION_ENDORSED,
                "explanation",
                explanation_id,
                {"component_id": _component_id, "course_id": course_id, "level": level},
            )
        except Exception:  # noqa: BLE001 — 通知失敗は承認そのものを止めない
            logger.debug("cross-layer notify (endorsement) skipped for %s", explanation_id, exc_info=True)
    out = _get_explanation_out(explanation_id, current_user)
    if not out:
        raise HTTPException(status_code=404, detail="Explanation not found")
    # IK-1154: 新しい支持か、既にある支持の付け直しかを言い分ける（行は 1 つのまま）。
    out.outcome_fact = endorsement_outcome_fact(is_new_endorsement, prior_revoked, level)
    return out


def endorsement_outcome_fact(is_new: bool, prior_revoked: bool | None, level: str) -> str:
    """IK-1154: 支持の後の知らせ。新しい支持は空文字（画面の既定の「支持しました」）。"""
    if is_new or prior_revoked is None:
        return ""
    level_label = EXPLANATION_SUPPORT_LEVEL_LABELS.get(level, level)
    if prior_revoked:
        return _xgov.ENDORSEMENT_RESTORED_FACT.format(level=level_label)
    return _xgov.ENDORSEMENT_REAPPLIED_FACT.format(level=level_label)


@router.delete("/explanations/{explanation_id}/endorse", response_model=ExplanationOut)
def revoke_endorsement(
    explanation_id: str,
    current_user: dict = Depends(_require_teacher),
) -> ExplanationOut:
    ctx = _explanation_context(explanation_id)
    if not ctx:
        raise HTTPException(status_code=404, detail="Explanation not found")
    session = _pg_session()
    try:
        # 承認取り消しは行削除ではなく revoked=TRUE(履歴を残す原則)。
        result = session.execute(
            sa_text("""
                UPDATE component_endorsements SET revoked = TRUE, updated_at = now()
                WHERE explanation_id = CAST(:eid AS uuid) AND endorser_id = CAST(:uid AS uuid) AND NOT revoked
                RETURNING id
            """),
            {"eid": explanation_id, "uid": current_user["id"]},
        ).fetchone()
        session.commit()
    except Exception:
        session.rollback()
        logger.exception("Failed to revoke endorsement on %s", explanation_id)
        raise HTTPException(status_code=500, detail="Failed to revoke endorsement")
    finally:
        session.close()
    if result:
        _record_review_event(
            AUDIT_ENTITY_ENDORSEMENT, explanation_id, "endorsed", "revoked", current_user.get("id"),
            {"action": "revoke"},
        )
    out = _get_explanation_out(explanation_id, current_user)
    if not out:
        raise HTTPException(status_code=404, detail="Explanation not found")
    return out


@router.get("/explanations/{explanation_id}/endorsements")
def list_endorsements(
    explanation_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    ctx = _explanation_context(explanation_id)
    if not ctx:
        raise HTTPException(status_code=404, detail="Explanation not found")
    _component_id, course_id, _author_id, _shared, _review_status = ctx
    _ensure_explanation_viewable(_component_id, course_id, current_user)
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text("""
                SELECT en.id, en.explanation_id, en.endorser_id, COALESCE(NULLIF(BTRIM(u.profile_name), ''), ''),
                       en.level, en.expertise_tag, en.note, en.created_at
                FROM component_endorsements en
                LEFT JOIN users u ON u.id = en.endorser_id
                WHERE en.explanation_id = CAST(:eid AS uuid) AND NOT en.revoked
                ORDER BY en.created_at ASC
            """),
            {"eid": explanation_id},
        ).fetchall()
    finally:
        session.close()
    endorsements = [
        EndorsementOut(
            id=str(r[0]),
            explanation_id=str(r[1]),
            endorser_id=str(r[2]),
            endorser_name=_account_display.label_or_unregistered(r[3]),
            level=str(r[4] or "endorsed"),
            expertise_tag=str(r[5] or ""),
            note=str(r[6] or ""),
            created_at=_iso(r[7]),
            is_author=bool(_author_id) and str(r[2]) == _author_id,
            role_label=(
                _xgov.EXPLANATION_AUTHOR_ENDORSER_ROLE_LABEL
                if bool(_author_id) and str(r[2]) == _author_id else ""
            ),
        )
        for r in rows
    ]
    summary = _endorsement_summary_for(explanation_id)
    return {
        "explanation_id": explanation_id,
        "endorsements": [e.model_dump() for e in endorsements],
        "summary": summary,
        "label": _endorsement_label(summary),
        # IK-0926: 著者自身の支持が一覧にあれば、人数に数えていない事実を添える。
        "support_note": (
            _xgov.EXPLANATION_AUTHOR_SUPPORT_NOT_COUNTED_NOTE
            if any(e.is_author for e in endorsements) else ""
        ),
    }


# --- Phase 4: 引用と共有の可視化 ---------------------------------------------


@router.post("/explanations/{explanation_id}/cite")
def cite_explanation(
    explanation_id: str,
    citing_course_id: str = Body(..., embed=True),
    # P4-5（knowledge_transfer_design.md §8 / X-7・CiTO の最小語彙）: 引用の意図。
    # 任意（未指定 = NULL = 記録なし）。既存の body（citing_course_id のみ）は不変で動く。
    citation_intent: str | None = Body(default=None, embed=True),
    current_user: dict = Depends(_require_teacher),
) -> dict:
    intent = (citation_intent or "").strip() or None
    if intent is not None and intent not in CITATION_INTENTS:
        raise HTTPException(status_code=422, detail=f"invalid citation_intent: {intent}")
    ctx = _explanation_context(explanation_id)
    if not ctx:
        raise HTTPException(status_code=404, detail="Explanation not found")
    _component_id, _course_id, author_id, shared, _review_status = ctx
    # 共有されている、または自分の説明のみ引用できる（判定の正本は _explanation_can_cite — カードと同じ）。
    if not _explanation_can_cite(str(author_id or ""), bool(shared), current_user):
        # IK-1077: 断りの文は日本語の事実文（引用できない理由と、共有を ON にできる人）。
        raise HTTPException(
            status_code=403,
            detail=_xgov.citation_blocked_note(is_standard=not str(author_id or "")),
        )
    _ensure_editable(citing_course_id, current_user)
    session = _pg_session()
    already = False
    try:
        # IK-1154: 同じ説明・同じ引用先・同じ意図・同じ引用者の行があれば新しい行を作らない。
        row = session.execute(
            sa_text("""
                SELECT id FROM component_citations
                 WHERE explanation_id = CAST(:eid AS uuid)
                   AND citing_course_id = :course_id
                   AND citing_user_id = CAST(:uid AS uuid)
                   AND citation_intent IS NOT DISTINCT FROM :intent
                 ORDER BY created_at ASC
                 LIMIT 1
            """),
            {
                "eid": explanation_id,
                "course_id": citing_course_id,
                "uid": current_user["id"],
                "intent": intent,
            },
        ).fetchone()
        already = row is not None
        if not already:
            row = _insert_citation(session, explanation_id, citing_course_id, current_user["id"], intent)
        session.commit()
    except Exception:
        session.rollback()
        logger.exception("Failed to cite explanation %s", explanation_id)
        raise HTTPException(status_code=500, detail="Failed to cite explanation")
    finally:
        session.close()
    if already:
        return _citation_response(
            str(row[0]), explanation_id, citing_course_id, intent, _component_id, _review_status,
            current_user, recorded_fact=_xgov.CITATION_ALREADY_RECORDED_FACT,
        )
    # V層（migration 037）: 引用の版固定 + 引用元 document への auto-pin（best-effort）。
    # 引用元が更新されても、取り込むまでは引用時点の版に留まる。
    try:
        _stamp_citation_source_version(str(row[0]), _component_id, current_user.get("id"))
    except Exception:  # noqa: BLE001 — 版固定の失敗は引用を止めない
        logger.debug("citation source-version stamping skipped for %s", explanation_id, exc_info=True)
    _record_review_event(
        AUDIT_ENTITY_CITATION, explanation_id, "", "cited", current_user.get("id"),
        {"action": "cite", "citing_course_id": citing_course_id,
         **({"citation_intent": intent} if intent else {})},
    )
    return _citation_response(
        str(row[0]), explanation_id, citing_course_id, intent, _component_id, _review_status,
        current_user, recorded_fact=_xgov.CITATION_RECORDED_FACT,
    )


def _insert_citation(session: Any, explanation_id: str, citing_course_id: str, uid: Any, intent: Any):
    return session.execute(
        sa_text("""
            INSERT INTO component_citations
                    (explanation_id, citing_course_id, citing_user_id, citation_intent)
            VALUES (CAST(:eid AS uuid), :course_id, CAST(:uid AS uuid), :intent)
            RETURNING id
        """),
        {"eid": explanation_id, "course_id": citing_course_id, "uid": uid, "intent": intent},
    ).fetchone()


def _citation_response(
    citation_id: str, explanation_id: str, citing_course_id: str, intent: Any,
    _component_id: str, _review_status: str, current_user: dict, *, recorded_fact: str,
) -> dict:
    # IK-1023: 引用は届く理由にしない。引用先のコースの学生に届くかを、学習者向けの配信条件
    # （``LEARNER_EXPLANATION_SCOPE_SQL``）を引用先のコースで評価して言う。
    # IK-1061: 学生は部品の ⚓（コースの教材の論文の部品）から説明を読む。引用先のコースの
    # sources がその部品の論文を含まなければ、公開条件を満たしていても届かない。
    # IK-1126: 論文の有無（sources）だけでなく、トピックに部品の ⚓ があるか（学生の画面の道）で言う。
    _course_reach = _citing_course_has_component_document(
        citing_course_id, _component_id, current_user,
    )
    delivery_fact = _xgov.citation_delivery_fact(
        review_status=_review_status,
        delivered=_explanation_delivered_to_course(explanation_id, citing_course_id),
        course_has_part=_course_reach["has_part"],
        part_anchored=_course_reach["anchored"],
    )
    scope_fact = _xgov.citation_course_scope_fact(_course_reach.get("visibility"))
    if scope_fact and delivery_fact:
        delivery_fact = delivery_fact + " " + scope_fact
    return {
        "citation_id": citation_id,
        "explanation_id": explanation_id,
        "citing_course_id": citing_course_id,
        "citation_intent": intent,
        "citation_intent_label": CITATION_INTENT_LABELS.get(intent, "") if intent else "",
        "delivery_fact": delivery_fact,
        "outcome_fact": " ".join(v for v in (recorded_fact, delivery_fact) if v),
        # IK-1154: 新しい引用の記録を作らなかった（既に同じ引用がある）。
        "already_cited": recorded_fact == _xgov.CITATION_ALREADY_RECORDED_FACT,
    }


#: IK-1012 の残り: 種類の表示（読み取り専用の一覧）。
_STRANDED_KIND_LABELS = {"standard": "標準の説明", "personal": "教員の説明"}


@router.get("/theory-components/{component_id}/stranded-explanations")
def list_stranded_explanations(
    component_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """部品の論文で、再解析前の部品に付いたまま後継の決まらない説明（読み取り専用・IK-1012 の残り）。

    行は付け替えず・書き換えず・消さない。返すのは表示の材料だけ（UUID を返さない）。
    作成者の行には新しい部品へ書き直す案内、それ以外には「作成者だけが書き直せる」の文を付ける。
    権限は部品の閲覧（説明一覧と同じ）。
    """
    component = _get_component(component_id)
    if not component:
        raise HTTPException(status_code=404, detail="Theory component not found")
    _ensure_component_viewable(component, current_user)
    from core.knowledge_objects import remap as _ko_remap

    scope = getattr(component, "source_scope", None)
    document_id = str(getattr(scope, "document_id", "") or "").strip()
    records: list[dict] = []
    if document_id:
        session = _pg_session()
        try:
            records = _ko_remap.stranded_component_explanation_records(session, document_id)
        except Exception:  # noqa: BLE001
            session.rollback()
            logger.debug("stranded explanation records lookup failed", exc_info=True)
            records = []
        finally:
            session.close()
    viewer_id = str(current_user.get("id") or "")
    items: list[dict] = []
    for rec in records:
        kind = rec.get("kind") or "personal"
        is_standard = kind == "standard"
        author = "" if is_standard else _account_display.label_or_unregistered(rec.get("author_profile_name"))
        origin = f"再解析前の部品「{rec.get('component_name') or '名前の無い部品'}」に付いた説明"
        if author:
            origin += f"（作成: {author}"
            origin += f"・{rec['created_on']}）" if rec.get("created_on") else "）"
        if is_standard:
            rewrite_note = _ko_remap.STRANDED_EXPLANATION_STANDARD
        elif rec.get("author_id") and rec.get("author_id") == viewer_id:
            rewrite_note = _ko_remap.STRANDED_EXPLANATION_REWRITE_OWN
        else:
            rewrite_note = _ko_remap.STRANDED_EXPLANATION_REWRITE_OTHERS
        items.append({
            "kind": kind,
            "kind_label": _STRANDED_KIND_LABELS.get(kind, "説明"),
            "title": rec.get("title") or "",
            "body": rec.get("body") or "",
            "origin_line": origin,
            "rewrite_note": rewrite_note,
            "read_only": True,
        })
    facts = [_ko_remap.STRANDED_EXPLANATIONS_READONLY_NOTE] if items else []
    return {"items": items, "facts": facts}


def _stranded_explanations_fact(component: Any) -> str:
    """部品の論文に、再解析前の部品に付いたままの説明があればその事実文（fail-soft）。"""
    scope = getattr(component, "source_scope", None)
    document_id = str(getattr(scope, "document_id", "") or "").strip()
    if not document_id:
        return ""
    from core.knowledge_objects import remap as _ko_remap

    session = _pg_session()
    try:
        items = _ko_remap.stranded_component_explanations(session, document_id)
    except Exception:  # noqa: BLE001
        session.rollback()
        logger.debug("stranded explanations lookup failed", exc_info=True)
        return ""
    finally:
        session.close()
    return _ko_remap.stranded_explanations_fact(items)


def _citing_course_has_component_document(
    course_id: str, component_id: str | None, current_user: dict,
) -> dict:
    """引用先のコースで、学生がこの部品の説明へ辿り着けるか（IK-1061 / IK-1126）。

    戻り値 ``{"has_part", "anchored", "visibility"}``:

    - ``has_part``（IK-1061）: コースの教材（sources）が部品の論文を含むか。学習者の説明 API
      （``get_component_explanations_for_learner``）は部品をコースの教材の document に限って
      解決するので、ここも同じ集合（``list_course_source_document_ids``）で見る。部品が live で
      なければ偽。
    - ``anchored``（IK-1126）: コースのどこかのトピックにこの部品の ⚓ があるか（学生が説明を
      開く画面の道。判定は ``course_content_builder.course_has_component_anchor`` — 学習画面の
      ⚓ と同じ材料）。論文が無ければ判定しない（``None``）。
    - ``visibility``: コースの公開範囲（引けなければ ``None``）。

    取れなければ ``None``（届くと言わない — fail-closed）。
    """
    out: dict = {"has_part": None, "anchored": None, "visibility": None}
    if not component_id:
        return out
    try:
        from core.course_content_builder import course_has_component_anchor
        from services import list_course_source_document_ids

        course_data = get_editable_course_data(current_user["id"], course_id)
        if not course_data and current_user.get("role") == ROLE_SYSTEM_ADMIN:
            course_data = _system_admin_course_data(course_id)
        if not course_data:
            return out
        doc_ids = {str(d) for d in list_course_source_document_ids(course_data)}
        session = _pg_session()
        try:
            row = session.execute(
                sa_text(
                    "SELECT document_id::text, source_scope FROM theory_components_live "
                    "WHERE id = CAST(:id AS uuid)"
                ),
                {"id": component_id},
            ).fetchone()
            try:
                vis_row = session.execute(
                    sa_text("SELECT COALESCE(visibility, 'private') FROM learning_courses WHERE id = :cid"),
                    {"cid": course_id},
                ).fetchone()
                out["visibility"] = str(vis_row[0]) if vis_row and vis_row[0] else None
            except Exception:  # noqa: BLE001 — 公開範囲は補足の事実（言えなければ言わない）
                session.rollback()
                out["visibility"] = None
        finally:
            session.close()
    except Exception:  # noqa: BLE001
        logger.debug("citing course part check failed for %s", course_id, exc_info=True)
        return out
    if not row or not row[0]:
        out["has_part"] = False
        return out
    document_id = str(row[0])
    out["has_part"] = document_id in doc_ids
    if not out["has_part"]:
        return out
    scope = row[1] if isinstance(row[1], dict) else {}
    if not scope and isinstance(row[1], str):
        try:
            scope = json.loads(row[1]) or {}
        except Exception:  # noqa: BLE001
            scope = {}
    keys = {str(component_id)}
    keys.update(str(k) for k in (scope.get("legacy_ids") or []) if str(k or "").strip())
    try:
        out["anchored"] = course_has_component_anchor(
            course_data, component_keys=keys, document_id=document_id,
        )
    except Exception:  # noqa: BLE001
        logger.debug("citing course anchor check failed for %s", course_id, exc_info=True)
        out["anchored"] = None
    return out


def _explanation_delivered_to_course(explanation_id: str, course_id: str) -> bool:
    """説明がそのコースの学生に届く条件を満たすか（IK-1023・判定の正本は governance の SQL）。

    取れなければ偽（届くと言わない — fail-closed）。
    """
    session = _pg_session()
    try:
        row = session.execute(
            sa_text(
                "SELECT EXISTS (SELECT 1 FROM component_explanations e "
                "WHERE e.id = CAST(:id AS uuid)" + _xgov.LEARNER_EXPLANATION_SCOPE_SQL + ")"
            ),
            {"id": explanation_id, "course_id": course_id},
        ).fetchone()
    except Exception:  # noqa: BLE001
        session.rollback()
        logger.debug("citation delivery check failed for %s", explanation_id, exc_info=True)
        return False
    finally:
        session.close()
    return bool(row and row[0])


def _stamp_citation_source_version(citation_id: str, component_id: str | None, user_id: str | None) -> None:
    """引用行に引用元 document の版（Release）を刻み、引用者を当該版へ auto-pin する。

    引用元 document がまだ共有版として発行されていなければ何もしない（source_* は NULL のまま）。
    """
    if not component_id or not user_id:
        return
    session = _pg_session()
    try:
        comp = session.execute(
            sa_text("SELECT document_id::text FROM theory_components_live WHERE id = CAST(:id AS uuid)"),
            {"id": component_id},
        ).fetchone()
    finally:
        session.close()
    raw_doc = (comp[0] if comp else "") or ""
    if not raw_doc:
        return
    resolved = _resolve_document(raw_doc)
    canonical = resolved["id"] if resolved else raw_doc

    from core.versioning import releases as _vreleases
    from core.versioning import subscriptions as _vsubs

    release_id = _vsubs.resolve_effective_release_id("document", canonical, user_id)
    if not release_id:
        return
    rel = _vreleases.get_release(release_id)
    version_no = rel.get("version_no") if rel else None
    _vsubs.ensure_pin("document", canonical, user_id, release_id)

    session = _pg_session()
    try:
        session.execute(
            sa_text("""
                UPDATE component_citations
                SET source_object_type = 'document',
                    source_object_id = :oid,
                    source_release_id = CAST(:rid AS uuid),
                    source_version_no = :vno
                WHERE id = CAST(:cid AS uuid)
            """),
            {"oid": canonical, "rid": release_id, "vno": version_no, "cid": citation_id},
        )
        session.commit()
    except Exception:
        session.rollback()
        logger.debug("failed to stamp citation %s", citation_id, exc_info=True)
    finally:
        session.close()


@router.get("/courses/{course_id}/sharing-dashboard")
def sharing_dashboard(
    course_id: str,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """引用数・承認の厚みの集団集計(個人追跡ではなく集計)。"""
    _ensure_viewable(course_id, current_user)
    session = _pg_session()
    try:
        rows = session.execute(
            sa_text(
                _EXPLANATION_SELECT
                + " WHERE e.course_id = :course_id"
                + " ORDER BY COALESCE(s.endorser_count, 0) DESC, COALESCE(c.cnt, 0) DESC"
            ),
            {"course_id": course_id},
        ).fetchall()
    finally:
        session.close()
    explanations = [_row_to_explanation_out(row) for row in rows]
    totals = {
        "explanation_count": len(explanations),
        "shared_count": sum(1 for e in explanations if e.shared),
        "endorsed_count": sum(1 for e in explanations if e.endorsement_summary.get("endorser_count", 0) > 0),
        "citation_total": sum(e.citation_count for e in explanations),
    }
    return {"course_id": course_id, "totals": totals, "explanations": [e.model_dump() for e in explanations]}


# --- Phase 3: 質問 → コンポーネント候補 → 教員確定 -----------------------------


def _claims_for_course(course_id: str, current_user: dict, limit: int = 100) -> list[dict]:
    """コースの資料に紐づく theory_claims を候補母集団として取得する。"""
    course_data = (
        get_viewable_course_data(current_user["id"], course_id)
        or _system_admin_course_data(course_id)
        or {}
    )
    document_ids: list[str] = []
    material_ids: list[str] = []
    for source in course_sources(course_data):
        if source.get("document_id"):
            document_ids.append(str(source["document_id"]))
        if source.get("material_id"):
            material_ids.append(str(source["material_id"]))
    session = _pg_session()
    try:
        if material_ids:
            mid_placeholders = ", ".join(f":mid_{i}" for i in range(len(material_ids)))
            mid_rows = session.execute(
                sa_text(
                    f"SELECT DISTINCT document_id FROM chunks "
                    f"WHERE material_id IN ({mid_placeholders}) AND document_id IS NOT NULL"
                ),
                {f"mid_{i}": m for i, m in enumerate(material_ids)},
            ).fetchall()
            document_ids.extend(str(r[0]) for r in mid_rows if r[0])
        document_ids = list(dict.fromkeys(document_ids))
        if not document_ids:
            return []
        # migration 080 以降 theory_claims.document_id は uuid（バインドを明示キャストする）。
        placeholders = ", ".join(f"CAST(:doc_{i} AS uuid)" for i in range(len(document_ids)))
        params = {f"doc_{i}": d for i, d in enumerate(document_ids)}
        params["limit"] = limit
        rows = session.execute(
            sa_text(
                f"SELECT id, text FROM theory_claims_live "
                f"WHERE document_id IN ({placeholders}) AND review_status != 'rejected' "
                f"ORDER BY updated_at DESC LIMIT :limit"
            ),
            params,
        ).fetchall()
        return [{"id": str(r[0]), "text": str(r[1] or "")} for r in rows]
    finally:
        session.close()


def _insert_candidate_component(course_id: str, name: str, component_type: str, summary: str, user_id: str) -> str:
    session = _pg_session()
    try:
        row = session.execute(
            sa_text("""
                INSERT INTO theory_components
                    (course_id, name, component_type, summary, status, review_status, created_by)
                VALUES
                    (:course_id, :name, :component_type, :summary, 'candidate', 'teacher_review_required', CAST(:created_by AS uuid))
                RETURNING id
            """),
            {
                "course_id": course_id,
                "name": name,
                "component_type": component_type,
                "summary": summary,
                "created_by": user_id,
            },
        ).fetchone()
        session.commit()
        return str(row[0])
    except Exception:
        session.rollback()
        logger.exception("Failed to insert candidate component")
        raise HTTPException(status_code=500, detail="Failed to insert candidate component")
    finally:
        session.close()


@router.post("/theory-components/candidates/from-query")
def create_candidates_from_query(
    body: CandidateFromQueryRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """受講者質問 + AI 回答からコンポーネント候補を生成する(§5)。

    すべて candidate / teacher_review_required 状態で保存する。
    claim 紐づけの最終確定は必ず教員(ここでは confirmed=False の候補に留める)。
    """
    _ensure_editable(body.course_id, current_user)
    existing_claims = _claims_for_course(body.course_id, current_user, limit=max(1, min(body.max_claims, 300)))
    try:
        with usage_context("admin:component_candidates", user_id=current_user["id"], course_id=body.course_id):
            result = generate_component_candidates(body.question, body.answer_text, existing_claims)
    except CandidateGenerationError:
        raise HTTPException(
            status_code=503,
            detail="候補の生成に失敗しました。しばらくしてからもう一度お試しください。",
        )

    created: list[dict] = []
    for candidate in result.components:
        component_id = _insert_candidate_component(
            body.course_id, candidate.name, candidate.component_type, candidate.summary, current_user["id"],
        )
        # AI 提示の claim 候補は confirmed=False(教員が確定するまで候補扱い)。
        backing = [
            {
                "claim_id": link.claim_id,
                "reason": link.reason,
                "confidence": link.confidence,
                "confirmed": False,
            }
            for link in candidate.backing_claims
        ]
        session = _pg_session()
        try:
            exp_row = session.execute(
                sa_text("""
                    INSERT INTO component_explanations
                        (component_id, course_id, kind, author_id, title, body,
                         backing_claims, origin_query_id, review_status, shared)
                    VALUES
                        (CAST(:cid AS uuid), :course_id, 'personal', CAST(:author AS uuid),
                         :title, :body, CAST(:backing AS jsonb), :origin, 'teacher_review_required', FALSE)
                    RETURNING id
                """),
                {
                    "cid": component_id,
                    "course_id": body.course_id,
                    "author": current_user["id"],
                    "title": candidate.name,
                    "body": candidate.explanation_body or candidate.summary,
                    "backing": json.dumps(backing, ensure_ascii=False),
                    "origin": body.origin_query_id or "",
                },
            ).fetchone()
            session.commit()
        except Exception:
            session.rollback()
            logger.exception("Failed to create candidate explanation")
            raise HTTPException(status_code=500, detail="Failed to create candidate explanation")
        finally:
            session.close()
        explanation_id = str(exp_row[0])
        _record_review_event(
            AUDIT_ENTITY_EXPLANATION, explanation_id, "", "teacher_review_required", current_user.get("id"),
            {"action": "candidate_from_query", "origin_query_id": body.origin_query_id or ""},
        )
        created.append({
            "component_id": component_id,
            "explanation_id": explanation_id,
            "name": candidate.name,
            "component_type": candidate.component_type,
            "summary": candidate.summary,
            "reason": candidate.reason,
            "confidence": candidate.confidence,
            "backing_claims": backing,
        })
    return {"course_id": body.course_id, "candidates": created, "claims_considered": len(existing_claims)}


# ---------------------------------------------------------------------------
# 同じ構造のモジュールを持つ論文（theory_module_layer_design.md §13.7・Phase 1）
# ---------------------------------------------------------------------------


def _resolve_peer_document_id(ref: Optional[str]) -> str:
    """照合の相手の参照（UUID / material_id）→ documents.id。解決できなければ空。"""
    if not str(ref or "").strip():
        return ""
    try:
        resolved = _resolve_document(str(ref).strip())
    except Exception:  # noqa: BLE001 — 相手が引けなくても照合は成立させる
        return ""
    return str((resolved or {}).get("id") or "")


@router.get("/documents/{document_id}/theory-modules/related", response_model=None)
def get_document_theory_modules_related(
    document_id: str,
    peer_document_id: Optional[str] = None,
    current_user: dict = Depends(_require_teacher),
) -> dict:
    """保存済みの外枠モジュールごとに、構造の指紋が完全一致する他の論文のタイトルを列挙する。

    正本は設計書 §13.7。読み取り専用・LLM 0 回・監査なし。読むのは
    ``knowledge_theory_modules_live``（保存行）だけで、``GET .../theory-modules`` の読み時
    導出には触れない（TM11）。相手の論文は**閲覧できるものだけ**をタイトルで出し、閲覧できない
    論文にも同じ構造があることは ``hidden``（真偽値）と事実文でだけ言う（件数は出さない）。
    相手 document の可視性判定は概念レジストリの一覧と同じ ``_document_access_checker``
    （fail-closed）を共用する。
    """
    _ensure_document_viewable(document_id, current_user)  # TM9
    # 関数内 import: routes.library はモジュール読み込み時に本モジュールを import しないが、
    # ルーター登録順に依存しないよう遅延させる（可視性判定を二重実装しない）。
    from routes.library import _document_access_checker
    from core.library import schema as library_schema
    from core.library import structural_matches
    from core.theory_modules import related as tm_related
    from core.theory_modules.schema import RULE_VERSION

    resolved = _resolve_document(document_id)
    canonical_id = str((resolved or {}).get("id") or "")
    if not canonical_id:
        return {
            "document_id": document_id,
            "available": False,
            "facts": [tm_related.FACT_RELATED_NOT_SAVED],
            "modules": [],
            "checked_module_keys": [],
            "ineligible_module_keys": [],
            "near_structure": [],
            "near_structure_note": "",
            "hidden": False,
        }
    can_view = _document_access_checker(str(current_user.get("id") or ""))
    session = _pg_session()
    try:
        related = structural_matches.build_related_for_document(
            session,
            canonical_id,
            rule_version=RULE_VERSION,
            can_view=can_view,
            candidate_key_for=library_schema.build_structural_candidate_key,
            # 照合の相手（レーダーの起点など）。閲覧できないものは無視する（§21 C）。
            peer_document_id=_resolve_peer_document_id(peer_document_id),
        )
    except Exception:
        logger.debug("theory_modules related: lookup failed for document %s", document_id, exc_info=True)
        raise HTTPException(status_code=500, detail="同じ構造の論文を照合できませんでした。")
    finally:
        session.close()
    return project_teacher_dto(canonical_id, related)
