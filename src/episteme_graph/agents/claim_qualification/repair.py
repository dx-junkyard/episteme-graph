"""Repair helpers for ClaimQualificationAgent."""
from __future__ import annotations

import logging

from episteme_graph.agents.llm_step import MAX_REPAIR_ATTEMPTS, run_repair_loop

from .context_lint import apply_context_lint
from .llm_client import ClaimQualificationLLMClient
from .prompt import ClaimQualificationPromptFactory
from .schema import (
    CLAIM_TIERS,
    EVIDENCE_ADEQUACY,
    GRANULARITIES,
    REVIEWABILITY,
    CartridgeContext,
    ClaimQualificationResult,
    QualificationLLMInput,
    QualifiedSpanRecord,
    ValidationIssue,
)

logger = logging.getLogger(__name__)

_MAX_REPAIR_ATTEMPTS = MAX_REPAIR_ATTEMPTS


class ClaimQualificationRepairer:
    def repair(
        self,
        llm_input: QualificationLLMInput,
        raw_output: dict,
        validation_issues: list[ValidationIssue],
        cartridge: CartridgeContext | None,
        llm_client: ClaimQualificationLLMClient,
        prompt_factory: ClaimQualificationPromptFactory,
        validator: object,
    ) -> QualifiedSpanRecord:
        def _validate(record: QualifiedSpanRecord) -> list[ValidationIssue]:
            # The validator works on a whole result, so wrap the single record.
            partial = _single_result(llm_input, record)
            return validator.validate(partial, cartridge)  # type: ignore[attr-defined]

        return run_repair_loop(
            build_messages=lambda raw, issues: prompt_factory.build_repair_messages(
                llm_input, raw, issues, cartridge
            ),
            generate=lambda messages: llm_client.generate(messages),
            parse=lambda raw: _parse_record(raw, llm_input),
            validate=_validate,
            # Success yields the bare record (no validation_issues field).
            on_success=lambda record, _remaining: record,
            on_exhausted=lambda _issues: _fallback_record(
                llm_input, "Repair failed after max attempts"
            ),
            raw_output=raw_output,
            validation_issues=validation_issues,
            log_label="Claim qualification",
        )


#: 不採択の span では後段が読まない区分軸と、語彙外のときに置く慎重側の値（IK-1459）。
_REJECTED_AXIS_DEFAULTS = (
    ("claim_tier", CLAIM_TIERS, "meta"),
    ("granularity", GRANULARITIES, "too_narrow"),
    ("evidence_adequacy", EVIDENCE_ADEQUACY, "weak"),
    ("reviewability", REVIEWABILITY, "poor"),
)


def _normalize_rejected_axes(qualification: dict) -> dict:
    """``rejected`` の区分軸にある語彙外の値を決定論で置き換える。

    不採択という結論は変わらないのに、補助の軸（granularity='unclear' 等）の語彙違反だけで同じ
    span を LLM に出し直していた。元の値は ``llm_out_of_vocab`` に残す。採択・保留の span は後段が
    軸を読むので対象にせず、従来どおり修復に回す。
    """
    if qualification.get("status") != "rejected":
        return qualification
    out = dict(qualification)
    dropped: dict[str, str] = {}
    for axis, vocab, default in _REJECTED_AXIS_DEFAULTS:
        if axis in out and out[axis] not in vocab:
            dropped[axis] = str(out[axis])
            out[axis] = default
    if dropped:
        out["llm_out_of_vocab"] = dropped
    return out


def _parse_record(raw: dict, llm_input: QualificationLLMInput) -> QualifiedSpanRecord:
    qualification = raw.get("qualification")
    if not isinstance(qualification, dict):
        qualification = {
            "status": raw.get("status", "deferred"),
            "claim_tier": raw.get("claim_tier", "background"),
            "claim_type_candidate": raw.get("claim_type_candidate", "unknown"),
            "granularity": raw.get("granularity", "too_narrow"),
            "evidence_adequacy": raw.get("evidence_adequacy", "weak"),
            "reviewability": raw.get("reviewability", "moderate"),
        }

    qualification = _normalize_rejected_axes(qualification)

    edit_suggestions = raw.get("edit_suggestions")
    if not isinstance(edit_suggestions, dict):
        edit_suggestions = {}
    edit_suggestions = {
        "should_split": bool(edit_suggestions.get("should_split", False)),
        "should_merge_with_prev": bool(edit_suggestions.get("should_merge_with_prev", False)),
        "should_merge_with_next": bool(edit_suggestions.get("should_merge_with_next", False)),
        "normalized_text_hint": str(edit_suggestions.get("normalized_text_hint", "")),
    }

    confidence = raw.get("confidence", 0.5)
    try:
        confidence = float(confidence)
    except (TypeError, ValueError):
        confidence = 0.5

    atomic_claims = _normalize_atomic_claims(raw, edit_suggestions, llm_input)
    # Deterministic context-dependency lint (issue #357): demote accepted
    # atomic claims whose text still leads with unresolved anaphora, and fill
    # the structured context_refs list.
    apply_context_lint(atomic_claims)

    return QualifiedSpanRecord(
        # 識別子は入力の正本（rhetorical_role がシステムで振った span_id）を使い、LLM の
        # 写しは読まない（IK-1178・利用者の規則 2026-11-07）。
        span_id=llm_input.span_id,
        block_id=llm_input.block_id,
        section_id=llm_input.section_id,
        text=raw.get("text", llm_input.span_text),
        role_labels=list(raw.get("role_labels", llm_input.role_labels)),
        qualification=qualification,
        edit_suggestions=edit_suggestions,
        reason=str(raw.get("reason", "")),
        confidence=max(0.0, min(1.0, confidence)),
        atomic_claims=atomic_claims,
    )


def _normalize_atomic_claims(
    raw: dict,
    edit_suggestions: dict,
    llm_input: QualificationLLMInput,
) -> list[dict]:
    """Normalize LLM atomic-rewrite output (issue #317).

    Reads the rich ``atomic_claims`` field; for backward compatibility, falls back
    to legacy ``edit_suggestions.split_claims`` ({text, claim_type}) entries.
    Every entry is coerced to the full atomic-claim shape so the downstream
    ClaimObjectBuilder can treat them as confirmed LLM-rewritten candidates.
    """
    entries = raw.get("atomic_claims")
    legacy = False
    if not isinstance(entries, list) or not entries:
        # Backward compat: older prompt emitted edit_suggestions.split_claims.
        entries = (raw.get("edit_suggestions") or {}).get("split_claims")
        legacy = True
    if not isinstance(entries, list):
        return []

    normalized: list[dict] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        text = str(entry.get("text", "")).strip()
        if not text:
            continue
        atomicity = str(entry.get("atomicity", "atomic")).strip().lower()
        if atomicity not in ("atomic", "non_atomic"):
            atomicity = "atomic"
        status = str(entry.get("status", "")).strip().lower()
        if status not in ("accepted", "review_required"):
            status = "review_required" if atomicity == "non_atomic" else "accepted"
        try:
            conf = float(entry.get("confidence", llm_input and 0.0))
        except (TypeError, ValueError):
            conf = 0.0
        normalized.append({
            "text": text,
            "normalized_text": str(entry.get("normalized_text", "") or text).strip(),
            "claim_type_candidate": str(
                entry.get("claim_type_candidate")
                or entry.get("claim_type")
                or ""
            ).strip(),
            "atomicity": atomicity,
            "status": status,
            # 1 回の判定は 1 span なので出典 span は入力の span_id に決まる。LLM に写させた
            # 値は読まない（長い span_id の写し間違いで出典が切れないように — IK-1178）。
            "source_span_id": str(
                getattr(llm_input, "span_id", None) or entry.get("source_span_id") or ""
            ),
            "evidence_quote": str(entry.get("evidence_quote", "") or ""),
            "qualification_reason": str(
                entry.get("qualification_reason", "")
                or ("legacy split_claims candidate" if legacy else "")
            ),
            # Structured intra-document references (issue #357); filled by the
            # context lint after normalization.
            "context_refs": list(entry.get("context_refs") or []),
            "confidence": max(0.0, min(1.0, conf)),
        })
    return normalized


def _fallback_record(llm_input: QualificationLLMInput, reason: str) -> QualifiedSpanRecord:
    return QualifiedSpanRecord(
        span_id=llm_input.span_id,
        block_id=llm_input.block_id,
        section_id=llm_input.section_id,
        text=llm_input.span_text,
        role_labels=llm_input.role_labels,
        qualification={
            "status": "deferred",
            "claim_tier": "background",
            "claim_type_candidate": "unknown",
            "granularity": "too_narrow",
            "evidence_adequacy": "weak",
            "reviewability": "poor",
        },
        edit_suggestions={
            "should_split": False,
            "should_merge_with_prev": False,
            "should_merge_with_next": False,
            "normalized_text_hint": "",
        },
        reason=reason,
        confidence=0.0,
    )


def _single_result(
    llm_input: QualificationLLMInput,
    record: QualifiedSpanRecord,
) -> ClaimQualificationResult:
    accepted = [record] if record.qualification.get("status") == "accepted" else []
    rejected = [record.__dict__] if record.qualification.get("status") == "rejected" else []
    deferred = [record.__dict__] if record.qualification.get("status") == "deferred" else []
    return ClaimQualificationResult(
        document_id=llm_input.document_id,
        cartridge_id=llm_input.cartridge_id,
        qualified_spans=accepted,
        rejected_spans=rejected,
        deferred_spans=deferred,
        summary_stats={
            "accepted": len(accepted),
            "rejected": len(rejected),
            "deferred": len(deferred),
            "split_suggested": 1 if record.edit_suggestions.get("should_split") else 0,
            "merge_suggested": 1 if (
                record.edit_suggestions.get("should_merge_with_prev")
                or record.edit_suggestions.get("should_merge_with_next")
            ) else 0,
        },
    )
