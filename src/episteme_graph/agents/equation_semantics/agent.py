"""EquationSemanticsAgent: recover local semantic roles for equation blocks.

Issue #245: candidates → EquationAcceptanceGate → LLM semantics の3段パイプライン。
"""
from __future__ import annotations

import logging
from dataclasses import asdict

from episteme_graph.agents.content_normalization import (
    CONTENT_HASH_VERSION,
    equation_content_hash,
)
from episteme_graph.agents.document_structure.schema import DocumentStructureResult
from episteme_graph.agents.item_checkpoint import ItemCheckpoint, item_fingerprint
from episteme_graph.agents.paper_skeleton.schema import PaperSkeletonResult
from episteme_graph.agents.rhetorical_role.schema import RhetoricalRoleResult

from episteme_graph.agents.cartridge_loader import load_cartridge_or_none

from .acceptance_gate import EquationAcceptanceGate
from .cartridge_loader import CartridgeLoader
from .fidelity import apply_fidelity_guards
from .image_extractor import EquationImageExtractor
from .input_builder import EquationSemanticsInputBuilder
from .llm_client import EquationSemanticsLLMClient
from .prompt import EquationSemanticsPromptFactory
from .reconstruction_layer import EquationReconstructionLayer
from .repair import EquationSemanticsRepairer, _fallback_record, _parse_record
from .schema import (
    ROLE_IN_ARGUMENT_VOCAB,
    CartridgeContext,
    EquationCandidate,
    EquationConsistency,
    EquationConfidencePolicy,
    EquationRecord,
    EquationReconstruction,
    EquationSemantics,
    EquationSemanticsResult,
    EquationSourceExtraction,
    _record_from_dict,
    derive_role_in_argument,
)
from .validator import (
    EquationSemanticsValidator,
    restrict_io_links_to_neighbors,
    scrub_internal_ids_from_summary,
    restrict_linked_spans_to_candidates,
)

logger = logging.getLogger(__name__)


def _make_provisional_record(candidate: EquationCandidate) -> EquationRecord:
    """Create a minimal reviewable EquationRecord for a provisional candidate (issue #259).

    confidence_policy.can_support_claim is always False for provisional records.
    """
    src_loc = dict(candidate.source_location) if candidate.source_location else {}
    source_extraction = EquationSourceExtraction(
        raw_text=candidate.raw_text,
        latex=None,
        plain_text=candidate.raw_text or None,
        source_location=src_loc,
        extraction_source=str(src_loc.get("extraction_source") or "pdf_text_layer"),
        extraction_status=candidate.extraction_status,
        needs_math_review=True,
        review_reason=list(candidate.review_reason),
    )
    reconstruction = EquationReconstruction.make_none()
    semantics = EquationSemantics(
        equation_type="unknown",
        secondary_types=[],
        semantic_status="unknown",
        confidence=0.0,
        reason="provisional_candidate_no_llm_analysis",
        defined_symbols=[],
        used_symbols=[],
        assumptions=[],
        input_equation_ids=[],
        output_equation_ids=[],
        linked_text_spans=[],
        source_evidence_ids=[],
        linked_claim_ids=[],
        summary="Reviewable provisional equation candidate; source extraction is incomplete and requires math review.",
        review_flags=["needs_reconstruction", "partial_extraction"],
    )
    equation_consistency = EquationConsistency.derive(
        source_extraction=source_extraction,
        reconstruction=reconstruction,
        label=candidate.matched_label,
        semantics=semantics,
    )
    confidence_policy = EquationConfidencePolicy(
        can_support_claim=False,
        can_be_used_in_derivation=False,
        can_be_rendered_as_final_formula=False,
        allowed_downstream_use="semantic_hint_only",
        can_be_displayed_in_course=True,
        display_requires_note=True,
        must_not_treat_as_source_extracted=True,
    )
    eq_id = f"eq_provisional_{candidate.candidate_id}"
    candidate.accepted_equation_id = eq_id
    return EquationRecord(
        equation_id=eq_id,
        document_id=candidate.document_id,
        label=candidate.matched_label,
        candidate_trace_ids=[candidate.candidate_id],
        source_extraction=source_extraction,
        reconstruction=reconstruction,
        semantics=semantics,
        confidence_policy=confidence_policy,
        equation_consistency=equation_consistency,
    )


class EquationSemanticsAgent:
    def __init__(
        self,
        cartridge_base_dir: str | None = None,
        llm_model: str | None = None,
    ) -> None:
        self._cartridge_loader = CartridgeLoader(cartridge_base_dir)
        self._input_builder = EquationSemanticsInputBuilder()
        self._acceptance_gate = EquationAcceptanceGate()
        self._reconstruction_layer = EquationReconstructionLayer()
        self._image_extractor = EquationImageExtractor()
        self._prompt_factory = EquationSemanticsPromptFactory()
        self._llm_client = EquationSemanticsLLMClient(model=llm_model)
        self._validator = EquationSemanticsValidator()
        self._repairer = EquationSemanticsRepairer()
        #: 直近の run() で前回の状態から採り、LLM を呼ばなかった式の数（IK-1467）。
        self.resumed_equations = 0

    def run(
        self,
        structure: DocumentStructureResult,
        skeleton: PaperSkeletonResult | None = None,
        roles: RhetoricalRoleResult | None = None,
        cartridge_id: str | None = None,
        config: dict | None = None,
        progress_callback=None,
        checkpoint: dict | None = None,
        checkpoint_callback=None,
    ) -> EquationSemanticsResult:
        """Recover the semantics of every accepted / provisional equation.

        ``checkpoint`` / ``checkpoint_callback`` (IK-1467): validated records are handed
        out after every equation, and equations whose input is unchanged in a state passed
        back are not asked again. The format is owned by ``item_checkpoint.py``.
        """
        self.resumed_equations = 0
        cartridge = self._load_cartridge(cartridge_id)

        # Step 1: 候補生成 (全 equation_block から EquationCandidate を作る)
        candidates = self._input_builder.build_candidates(
            structure, skeleton=skeleton, roles=roles, cartridge=cartridge, config=config
        )
        if not candidates:
            return EquationSemanticsResult.make_fallback(
                structure.document_id, cartridge_id, None, "No equation blocks for semantics"
            )

        # Step 2: Acceptance gate (accepted / rejected / needs_merge / context_only / provisional を分類)
        classified_candidates = self._acceptance_gate.process(candidates)
        classified_candidates = self._reconstruction_layer.prepare_candidates(classified_candidates)
        reconstructable = self._reconstruction_layer.reconstructable_candidates(classified_candidates)

        if not reconstructable:
            logger.info(
                "document=%s: all %d equation candidates were rejected/context-only by acceptance gate",
                structure.document_id,
                len(classified_candidates),
            )
            result = EquationSemanticsResult(
                document_id=structure.document_id,
                cartridge_id=cartridge.cartridge_id if cartridge else cartridge_id,
                equation_candidates=classified_candidates,
                equations=[],
            )
            result.validation_issues = self._validator.validate(result, cartridge)
            return result

        # Step 3: LLM 入力構築
        # PDF 数式テキストは inline/display を問わず信用しない。accepted/provisional
        # すべてを復元対象にし、source text は監査用にだけ保持する。
        llm_inputs = self._input_builder.build_llm_inputs(
            structure,
            reconstructable,
            skeleton=skeleton,
            roles=roles,
            cartridge=cartridge,
            accepted_statuses={"accepted", "provisional"},
            force_reconstruction=True,
        )

        # Step 4: LLM semantics analysis
        candidate_by_id = {c.candidate_id: c for c in reconstructable}
        records: list[EquationRecord] = []
        neighbor_issues: list = []
        total = len(llm_inputs)
        done = ItemCheckpoint(checkpoint, checkpoint_callback)

        for idx, llm_input in enumerate(llm_inputs, start=1):
            candidate = candidate_by_id.get(llm_input.candidate_id)
            image = None if llm_input.source_is_trusted else self._image_extractor.crop_candidate(
                getattr(structure, "source_file", None),
                candidate.source_location if candidate else None,
            )
            messages = self._prompt_factory.build_messages(llm_input, cartridge)
            if image:
                messages[-1]["content"] += (
                    "\n\n## Equation Image\n"
                    "A cropped image of the equation candidate is attached. "
                    "Use the image as the primary source for LaTeX reconstruction; "
                    "use surrounding text only for disambiguation."
                )
            # candidate_id は実行のたびに変わる乱数入りの番地で、本文中の式では equation_id にも
            # 入る。照合・保存では置き換え記号にし、復元のとき今回の値に戻す。
            run_local_id = candidate.candidate_id if candidate else None
            fingerprint = item_fingerprint(
                messages,
                asdict(llm_input),
                asdict(candidate) if candidate else None,
                image.__dict__ if image else None,
                run_local_id=run_local_id,
            )
            record = done.restore(
                fingerprint,
                lambda data: self._load_validated(data, llm_input, image, cartridge),
                run_local_id,
            )
            if record is None:
                try:
                    raw_output = self._llm_client.generate(
                        messages,
                        image=image.__dict__ if image else None,
                    )
                    if not image and llm_input.needs_reconstruction:
                        raw_output["_vision_ocr"] = {
                            "attempted": False,
                            "used": False,
                            "provider": None,
                            "model": None,
                            "reason": "equation_image_unavailable",
                        }
                except Exception as exc:
                    logger.exception(
                        "Equation semantics failed for document=%s block_id=%s",
                        structure.document_id,
                        llm_input.block_id,
                    )
                    fallback = _fallback_record(llm_input, candidate, str(exc))
                    _attach_source_image(fallback, image)
                    records.append(fallback)
                    if progress_callback:
                        progress_callback(idx, total)
                    continue

                record = _parse_record(raw_output, llm_input, candidate)
                _attach_source_image(record, image)
                partial = EquationSemanticsResult(
                    document_id=structure.document_id,
                    cartridge_id=llm_input.cartridge_id,
                    equation_candidates=[],
                    equations=[record],
                )
                issues = self._validator.validate(partial, cartridge)
                if [i for i in issues if i.severity == "error"]:
                    logger.warning(
                        "Equation semantics validation repair for document=%s block_id=%s errors=%d",
                        structure.document_id,
                        llm_input.block_id,
                        len([i for i in issues if i.severity == "error"]),
                    )
                    record = self._repairer.repair(
                        llm_input=llm_input,
                        candidate=candidate,
                        raw_output=raw_output,
                        validation_issues=issues,
                        cartridge=cartridge,
                        llm_client=self._llm_client,
                        prompt_factory=self._prompt_factory,
                        validator=self._validator,
                        image=image.__dict__ if image else None,
                    )
                    _attach_source_image(record, image)
                # 代替の記録（LLM の失敗・修復の打ち切り）は残さず、再開時に問い直す。
                fallback = _fallback_record(llm_input, candidate, record.semantics.reason)
                _attach_source_image(fallback, image)
                if record != fallback:
                    # 後段の後処理より前の姿を残す（再利用時も同じ後処理と指摘を通す）。
                    # 切り抜き画像は再開時に作り直せるので状態に入れない。
                    stored = asdict(record)
                    stored["source_extraction"]["source_image"] = None
                    done.record(fingerprint, stored, run_local_id)
            neighbor_issues.extend(
                restrict_io_links_to_neighbors(record, llm_input.neighbor_equations)
            )
            neighbor_issues.extend(
                restrict_linked_spans_to_candidates(record, llm_input.candidate_text_spans)
            )
            neighbor_issues.extend(scrub_internal_ids_from_summary(record))
            # accepted_equation_id を candidate に書き込む
            if candidate:
                candidate.accepted_equation_id = record.equation_id
            records.append(record)
            if progress_callback:
                progress_callback(idx, total)

        self.resumed_equations = done.reused

        # Issue #416: guarantee completeness — every accepted/provisional candidate
        # must resolve to a final EquationRecord. A candidate can be silently lost
        # before reaching the LLM loop (e.g. its source block could not be
        # resolved in build_llm_inputs). Recover such candidates with a reasoned
        # provisional record instead of dropping them; downstream artifacts must
        # never reference an equation id that has no record.
        self._recover_dropped_candidates(reconstructable, records)

        _apply_content_hashes(records)
        # Issue #439: every accepted equation carries a role_in_argument from the
        # controlled vocabulary, derived deterministically from its type +
        # derivation links when the LLM left it empty/invalid.
        for record in records:
            sem = getattr(record, "semantics", None)
            if sem is None:
                continue
            if getattr(sem, "role_in_argument", "") not in ROLE_IN_ARGUMENT_VOCAB:
                sem.role_in_argument = derive_role_in_argument(
                    sem.equation_type,
                    input_equation_ids=sem.input_equation_ids,
                    output_equation_ids=sem.output_equation_ids,
                )
        result = EquationSemanticsResult(
            document_id=structure.document_id,
            cartridge_id=cartridge.cartridge_id if cartridge else cartridge_id,
            equation_candidates=classified_candidates,
            equations=records,
        )
        # Issue #368: deterministic fidelity guards (prose LaTeX, I/O link
        # referential integrity, unverifiable symbol loss). Run before final
        # validation so blocked policies are validated consistently.
        fidelity_issues = apply_fidelity_guards(result)
        result.validation_issues = self._validator.validate(result, cartridge) + fidelity_issues + neighbor_issues
        return result

    def _load_validated(
        self,
        data: dict,
        llm_input,
        image: object | None,
        cartridge: CartridgeContext | None,
    ) -> EquationRecord | None:
        """Rebuild a checkpointed record; ``None`` if it no longer validates."""
        record = _record_from_dict(data)
        _attach_source_image(record, image)
        partial = EquationSemanticsResult(
            document_id=llm_input.document_id,
            cartridge_id=llm_input.cartridge_id,
            equation_candidates=[],
            equations=[record],
        )
        issues = self._validator.validate(partial, cartridge)
        return None if any(i.severity == "error" for i in issues) else record

    @staticmethod
    def _recover_dropped_candidates(
        reconstructable: list[EquationCandidate],
        records: list[EquationRecord],
    ) -> None:
        """Guarantee the candidate→registry promotion invariant (#416, #431).

        Any accepted/provisional candidate that is not represented in the
        registry is recovered with a minimal provisional record so the
        candidate→record relation is complete and no downstream stage can
        reference a missing equation. A candidate counts as registered — using
        the same domain-agnostic ID-set definition as the ExportValidationGate —
        when either:

          - a record traces it via ``candidate_trace_ids``, or
          - its ``accepted_equation_id`` resolves to an existing record.

        Recovery is keyed on those ID links only, so the inclusion relationship
        holds by construction regardless of how a candidate reached (or failed to
        reach) the LLM loop. The strict #431 invariant is about ``accepted``
        candidates; ``provisional`` is recovered too so it never dangles either.
        """
        record_ids = {r.equation_id for r in records}
        traced_candidate_ids = {
            cid for r in records for cid in r.candidate_trace_ids
        }
        for candidate in reconstructable:
            if candidate.acceptance_status not in {"accepted", "provisional"}:
                continue
            accepted_id = candidate.accepted_equation_id
            registered = (
                (accepted_id and accepted_id in record_ids)
                or candidate.candidate_id in traced_candidate_ids
            )
            if registered:
                continue
            if "candidate_dropped_before_record" not in candidate.review_reason:
                candidate.review_reason.append("candidate_dropped_before_record")
            logger.warning(
                "document=%s candidate=%s produced no equation record; "
                "recovering as provisional (#416/#431)",
                candidate.document_id,
                candidate.candidate_id,
            )
            provisional = _make_provisional_record(candidate)
            record_ids.add(provisional.equation_id)
            traced_candidate_ids.update(provisional.candidate_trace_ids)
            records.append(provisional)

    def _load_cartridge(self, cartridge_id: str | None) -> CartridgeContext | None:
        if not cartridge_id:
            return None
        return load_cartridge_or_none(self._cartridge_loader, cartridge_id)


def _apply_content_hashes(records: list[EquationRecord]) -> None:
    """Deterministic content hashes for cross-paper matching (issue #362)."""
    for record in records:
        src = record.source_extraction
        latex = src.latex
        plain = src.plain_text
        if not (latex or plain):
            rec = record.reconstruction
            latex = rec.latex
            plain = rec.plain_text
        record.content_hash = equation_content_hash(latex, plain)
        record.content_hash_version = CONTENT_HASH_VERSION


def _attach_source_image(record: EquationRecord, image: object | None) -> None:
    if not image:
        return
    try:
        record.source_extraction.source_image = {
            "mime_type": getattr(image, "mime_type"),
            "data_base64": getattr(image, "data_base64"),
            "page": getattr(image, "page"),
            "bbox": list(getattr(image, "bbox")),
            "source": "equation_semantics_bbox_crop",
        }
    except Exception:
        logger.warning("Failed to attach equation source image for %s", record.equation_id, exc_info=True)
