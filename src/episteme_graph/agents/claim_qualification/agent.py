"""ClaimQualificationAgent: quality gate for role-labeled claim candidates."""
from __future__ import annotations

import logging
from dataclasses import asdict

from episteme_graph.agents.document_structure.schema import DocumentStructureResult
from episteme_graph.agents.paper_skeleton.schema import PaperSkeletonResult
from episteme_graph.agents.rhetorical_role.schema import RhetoricalRoleResult

from episteme_graph.agents.cartridge_loader import load_cartridge_or_none
from episteme_graph.agents.coverage_report import COVERAGE_REPORT_KEY
from episteme_graph.agents.item_checkpoint import ItemCheckpoint, item_fingerprint

from .cartridge_loader import CartridgeLoader
from .context_lint import unresolved_fragments
from .input_builder import ClaimQualificationInputBuilder
from .llm_client import ClaimQualificationLLMClient
from .prompt import ClaimQualificationPromptFactory
from .repair import ClaimQualificationRepairer, _fallback_record, _parse_record
from .schema import (
    DETERMINISTIC_REJECT_REASON,
    CartridgeContext,
    ClaimQualificationResult,
    QualifiedSpanRecord,
)
from .validator import ClaimQualificationValidator

logger = logging.getLogger(__name__)


def _deterministic_reject_record(llm_input) -> QualifiedSpanRecord:
    """LLM を呼ばずに作る reject の記録（IK-0803）。

    rhetorical_role が reject 候補にし、役割が主張になり得ない語彙だけの span。
    confidence は rhetorical_role の値を引き継ぐ（判断の出所を偽らない）。
    """
    reject_reason = llm_input.deterministic_reject_reason or DETERMINISTIC_REJECT_REASON
    confidence = llm_input.role_confidence
    try:
        confidence = max(0.0, min(1.0, float(confidence)))
    except (TypeError, ValueError):
        confidence = 0.0
    return QualifiedSpanRecord(
        span_id=llm_input.span_id,
        block_id=llm_input.block_id,
        section_id=llm_input.section_id,
        text=llm_input.span_text,
        role_labels=list(llm_input.role_labels),
        qualification={
            "status": "rejected",
            "claim_tier": "meta",
            "claim_type_candidate": "meta",
            "granularity": "good",
            "evidence_adequacy": "weak",
            "reviewability": "good",
            "qualification_reason": reject_reason,
        },
        edit_suggestions={
            "should_split": False,
            "should_merge_with_prev": False,
            "should_merge_with_next": False,
            "normalized_text_hint": "",
        },
        reason=reject_reason,
        confidence=confidence,
    )


class ClaimQualificationAgent:
    """Evaluate role-labeled spans for claim adoption, tier, and granularity."""

    def __init__(
        self,
        cartridge_base_dir: str | None = None,
        llm_model: str | None = None,
    ) -> None:
        self._cartridge_loader = CartridgeLoader(cartridge_base_dir)
        self._input_builder = ClaimQualificationInputBuilder()
        self._prompt_factory = ClaimQualificationPromptFactory()
        self._llm_client = ClaimQualificationLLMClient(model=llm_model)
        self._validator = ClaimQualificationValidator()
        self._repairer = ClaimQualificationRepairer()

    def run(
        self,
        structure: DocumentStructureResult,
        skeleton: PaperSkeletonResult,
        roles: RhetoricalRoleResult,
        cartridge_id: str | None = None,
        config: dict | None = None,
        progress_callback=None,
        checkpoint: dict | None = None,
        checkpoint_callback=None,
    ) -> ClaimQualificationResult:
        """Qualify every target span.

        ``checkpoint`` / ``checkpoint_callback`` (IK-1467): validated records are handed
        out after every span, and spans whose input is unchanged in a state passed back
        are not asked again. The format is owned by ``item_checkpoint.py``.
        """
        cartridge = self._load_cartridge(cartridge_id)
        llm_inputs, skipped_inputs, coverage = self._input_builder.build_partitioned(
            structure, skeleton, roles, cartridge=cartridge, config=config
        )
        # IK-0803: 決定論で reject と決まる span は LLM を呼ばずに記録する。
        deterministic_records = [_deterministic_reject_record(i) for i in skipped_inputs]
        # 上限を撤廃した（既定「上限なし」）ので、LLM 呼び出し回数は span 数に比例する。
        # 何回呼んだか（修復・参照再試行を含む）を summary_stats に残す（R-6）。
        calls_before = int(getattr(self._llm_client, "calls", 0) or 0)
        if not llm_inputs and not deterministic_records:
            fallback = ClaimQualificationResult.make_fallback(
                roles.document_id, cartridge_id, None, "No target spans for qualification"
            )
            # 「対象 span が無かった」のか「上限で 1 件も採れなかった」のかを
            # 読み手が区別できるよう、fallback でも取りこぼし報告は残す（P0-10）。
            fallback.summary_stats[COVERAGE_REPORT_KEY] = coverage
            return fallback

        records: list[QualifiedSpanRecord] = list(deterministic_records)
        total = len(llm_inputs)
        done = ItemCheckpoint(checkpoint, checkpoint_callback)
        for idx, llm_input in enumerate(llm_inputs, start=1):
            messages = self._prompt_factory.build_messages(llm_input, cartridge)
            fingerprint = item_fingerprint(messages, asdict(llm_input))
            restored = done.restore(
                fingerprint, lambda data: self._load_validated(data, llm_input, cartridge)
            )
            if restored is not None:
                records.append(restored)
                if progress_callback:
                    progress_callback(idx, total)
                continue
            try:
                raw_output = self._llm_client.generate(messages)
            except Exception as exc:
                logger.exception(
                    "Claim qualification failed for document=%s span_id=%s block_id=%s cartridge=%s",
                    roles.document_id,
                    llm_input.span_id,
                    llm_input.block_id,
                    llm_input.cartridge_id,
                )
                records.append(_fallback_record(llm_input, str(exc)))
                if progress_callback:
                    progress_callback(idx, total)
                continue

            record = _parse_record(raw_output, llm_input)
            record, raw_output = self._retry_unresolved_references(
                record, raw_output, llm_input, cartridge
            )
            partial = self._build_result(
                document_id=roles.document_id,
                cartridge_id=llm_input.cartridge_id,
                records=[record],
            )
            issues = self._validator.validate(partial, cartridge)
            errors = [i for i in issues if i.severity == "error"]
            if errors:
                logger.warning(
                    "Claim qualification validation repair required for document=%s span_id=%s errors=%d",
                    roles.document_id,
                    llm_input.span_id,
                    len(errors),
                )
                record = self._repairer.repair(
                    llm_input=llm_input,
                    raw_output=raw_output,
                    validation_issues=issues,
                    cartridge=cartridge,
                    llm_client=self._llm_client,
                    prompt_factory=self._prompt_factory,
                    validator=self._validator,
                )
            records.append(record)
            # 代替の記録（LLM の失敗・修復の打ち切り）は残さず、再開時に問い直す。
            if record != _fallback_record(llm_input, record.reason):
                done.record(fingerprint, asdict(record))
            if progress_callback:
                progress_callback(idx, total)

        result = self._build_result(
            document_id=roles.document_id,
            cartridge_id=cartridge.cartridge_id if cartridge else cartridge_id,
            records=records,
            coverage=coverage,
        )
        result.summary_stats["skipped_reject_candidates"] = len(deterministic_records)
        # 前回の状態から採り、LLM を呼ばなかった span の数（IK-1467）。
        result.summary_stats["resumed_spans"] = done.reused
        calls_after = getattr(self._llm_client, "calls", None)
        if isinstance(calls_after, int):
            result.summary_stats["llm_calls"] = max(calls_after - calls_before, 0)
        result.validation_issues = self._validator.validate(result, cartridge)
        return result

    def _load_validated(
        self, data: dict, llm_input, cartridge: CartridgeContext | None
    ) -> QualifiedSpanRecord | None:
        """Rebuild a checkpointed record; ``None`` if it no longer validates."""
        record = QualifiedSpanRecord(**data)
        partial = self._build_result(llm_input.document_id, llm_input.cartridge_id, [record])
        issues = self._validator.validate(partial, cartridge)
        return None if any(i.severity == "error" for i in issues) else record

    def _retry_unresolved_references(
        self,
        record: QualifiedSpanRecord,
        raw_output: dict,
        llm_input,
        cartridge: CartridgeContext | None,
    ):
        """Single targeted retry when the context lint demoted claims (#357).

        The lint in _parse_record demoted accepted atomic claims with
        unresolved anaphora; ask the LLM once to name the concrete referent.
        If the retry still leaves unresolved references (or fails), keep the
        demoted record — review_required, never silently accepted.
        """
        fragments = unresolved_fragments(record.atomic_claims)
        if not fragments:
            return record, raw_output
        try:
            retry_messages = self._prompt_factory.build_reference_repair_messages(
                llm_input, raw_output, fragments, cartridge
            )
            retry_raw = self._llm_client.generate(retry_messages)
        except Exception as exc:
            logger.warning(
                "Unresolved-reference retry failed for span_id=%s: %s",
                llm_input.span_id, exc,
            )
            return record, raw_output
        retry_record = _parse_record(retry_raw, llm_input)
        if unresolved_fragments(retry_record.atomic_claims):
            return record, raw_output
        # Information must never be lost (#357): a retry that silently drops
        # atomic claims is not a fix — keep the demoted original instead.
        if len(retry_record.atomic_claims) < len(record.atomic_claims):
            logger.warning(
                "Unresolved-reference retry for span_id=%s dropped atomic claims "
                "(%d -> %d); keeping the demoted original",
                llm_input.span_id,
                len(record.atomic_claims),
                len(retry_record.atomic_claims),
            )
            return record, raw_output
        return retry_record, retry_raw

    def _load_cartridge(self, cartridge_id: str | None) -> CartridgeContext | None:
        if not cartridge_id:
            return None
        return load_cartridge_or_none(self._cartridge_loader, cartridge_id)

    @staticmethod
    def _build_result(
        document_id: str,
        cartridge_id: str | None,
        records: list[QualifiedSpanRecord],
        coverage: dict | None = None,
    ) -> ClaimQualificationResult:
        accepted: list[QualifiedSpanRecord] = []
        rejected: list[dict] = []
        deferred: list[dict] = []
        split_suggested = 0
        merge_suggested = 0
        atomic_claims_total = 0

        for record in records:
            status = record.qualification.get("status")
            if status == "accepted":
                accepted.append(record)
            elif status == "rejected":
                rejected.append(record.__dict__)
            else:
                deferred.append(record.__dict__)

            if record.edit_suggestions.get("should_split"):
                split_suggested += 1
            if (
                record.edit_suggestions.get("should_merge_with_prev")
                or record.edit_suggestions.get("should_merge_with_next")
            ):
                merge_suggested += 1
            atomic_claims_total += len(getattr(record, "atomic_claims", None) or [])

        summary_stats: dict = {
            "accepted": len(accepted),
            "rejected": len(rejected),
            "deferred": len(deferred),
            "split_suggested": split_suggested,
            "merge_suggested": merge_suggested,
            "atomic_claims": atomic_claims_total,
        }
        if coverage is not None:
            summary_stats[COVERAGE_REPORT_KEY] = coverage

        return ClaimQualificationResult(
            document_id=document_id,
            cartridge_id=cartridge_id,
            qualified_spans=accepted,
            rejected_spans=rejected,
            deferred_spans=deferred,
            summary_stats=summary_stats,
        )
