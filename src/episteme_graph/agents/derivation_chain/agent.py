"""DerivationChainAgent.

EquationSemanticsResult の derivation_links を統合し、終端式（leaf result equation）
から逆方向に traversal して導出 chain を構築する。

Issue #261: equation-only chain を Claim/Evidence/Assumption を含む推論チェーンへ拡張。
- claim_build_result を受け取り、equation リンクがない場合は claim order / claim_type から chain を生成する。

design:
- LLM-first ではなく、equation_semantics の局所リンクから決定論的に組み立てる
- LLM 補助は operation 名の正規化や teaching_takeaway 生成のために
  optional な enricher として差し込めるようにする（本実装では省略）
"""
from __future__ import annotations

from collections import defaultdict
from typing import Optional

from episteme_graph.agents.coverage_report import (
    COVERAGE_REPORT_KEY,
    build_coverage_report,
)
from episteme_graph.agents.equation_semantics.schema import (
    EquationRecord,
    EquationSemanticsResult,
)

from .schema import (
    RECONSTRUCTION_BACKED_REASON as _RECONSTRUCTION_BACKED_REASON,
    CONTROLLED_OPERATIONS,
    DEFAULT_OPERATION,
    OPERATION_ONTOLOGY,
    DerivationChainRecord,
    DerivationChainResult,
    DerivationStep,
    ValidationIssue,
)
from .system_derivation import (
    detect_system_level_derivations,
    reconstruction_backed_reason,
)


def _system_chain_issues(system_chains: list[DerivationChainRecord]) -> list[ValidationIssue]:
    """Surface review reasons from system-level derivations as validation issues (#386)."""
    issues: list[ValidationIssue] = []
    for chain in system_chains:
        for reason in chain.review_reasons or []:
            issues.append(ValidationIssue(
                rule_id=f"system_derivation_{reason}",
                severity="warning",
                message=f"system-level derivation {chain.derivation_id} flagged: {reason}",
                field=chain.derivation_id,
            ))
    return issues

# Mapping from claim_type → preferred operation (issue #261)
_CLAIM_TYPE_TO_OPERATION: dict[str, str] = {
    "assumption": "state_assumption",
    "definition": "apply_definition",
    "equation_definition": "apply_definition",
    "criterion": "apply_criterion",
    "observable_definition": "introduce_observable",
    "equation_relation": "apply_equation",
    "operator_relation": "apply_equation",
    "equation_transformation": "substitute",
    "measurement_or_update": "apply_measurement_or_update",
    "incompatibility_or_constraint": "apply_non_disturbance_or_independence",
    "comparison": "compare",
    "result": "infer_conclusion",
    "conclusion": "infer_conclusion",
    "causal_or_dependency_claim": "infer_intermediate_claim",
    "limitation": "flag_limitation",
}

# Generic operations that name no concrete theory operation (issue #361).
# Mirrors component_graph.schema.GENERIC_OPERATIONS so steps the graph layer
# would flag are reclassified here first.
_GENERIC_OPERATIONS = {"transform", "relate", "connect", "support", "associate", ""}

# Secondary equation roles → concrete OPERATION_ONTOLOGY verb (issue #361).
_SECONDARY_TYPE_TO_OPERATION = {
    "definition": "apply_definition",
    "result": "derive_result",
    "constraint": "apply_constraint",
    "approximation": "approximate",
    "transformation": "substitute",
}


class DerivationChainAgent:
    """EquationSemanticsResult (and optionally ClaimObjectBuildResult) から DerivationChain を組み立てる。"""

    def __init__(self) -> None:
        pass

    def run(
        self,
        equations: EquationSemanticsResult,
        *,
        cartridge_id: str | None = None,
        claim_link_index: dict[str, list[str]] | None = None,
        claim_build_result: object | None = None,
        evidence_registry: object | None = None,
    ) -> DerivationChainResult:
        all_records: list[EquationRecord] = list(equations.equations)
        all_records_by_id: dict[str, EquationRecord] = {r.equation_id: r for r in all_records}
        blocked_equation_ids = {
            r.equation_id
            for r in all_records
            if not getattr(r.confidence_policy, "can_be_used_in_derivation", False)
        }
        records = [r for r in all_records if r.equation_id not in blocked_equation_ids]

        blocked_issues = [
            ValidationIssue(
                rule_id="derivation_excludes_inconsistent_equation",
                severity="warning",
                message=f"equation {eq_id!r} cannot be used in derivations due to confidence/consistency policy",
                field=eq_id,
            )
            for eq_id in sorted(blocked_equation_ids)
        ]
        summary_stats = self._summary_stats(all_records, records, blocked_equation_ids)

        # 式が1本も使えないときだけ claim chain 単独になる（従来の挙動）。1本でも
        # 使えるなら式の chain を組み、claim chain は**その chain が触れていない節**を
        # 補う（併走）。全式が使えなかった事実は summary_stats と validation_issues の
        # 両方に理由付きで残す。
        if not records:
            if all_records:
                blocked_issues.append(ValidationIssue(
                    rule_id="derivation_all_equations_blocked",
                    severity="warning",
                    message=(
                        "every equation is blocked from derivation use by the "
                        "confidence/consistency policy; only claim-based chains remain"
                    ),
                ))
            claim_chains = self._build_claim_chains(
                equations.document_id,
                claim_build_result,
                evidence_registry,
                cartridge_id,
            )
            if claim_chains:
                return DerivationChainResult(
                    document_id=equations.document_id,
                    cartridge_id=cartridge_id,
                    chains=claim_chains,
                    validation_issues=blocked_issues + [ValidationIssue(
                        rule_id="derivation_equation_only_fallback",
                        severity="info",
                        message="No usable equations; derivation chains built from claim source order.",
                    )],
                    summary_stats=summary_stats,
                )
            return DerivationChainResult(
                document_id=equations.document_id,
                cartridge_id=cartridge_id,
                chains=[],
                validation_issues=blocked_issues + [ValidationIssue(
                    rule_id="derivation_no_equations",
                    severity="warning",
                    message="No equations in input; nothing to chain.",
                )],
                summary_stats=summary_stats,
            )

        eq_by_id: dict[str, EquationRecord] = {r.equation_id: r for r in records}
        # Adjacency: from -> to (the local link "this eq is derived from those")
        from_map: dict[str, list[str]] = defaultdict(list)
        # Reverse: to -> from (which downstream equations cite this one as input)
        children: dict[str, list[str]] = defaultdict(list)
        for r in records:
            srcs = list(r.semantics.input_equation_ids or [])
            for s in srcs:
                if s in eq_by_id:
                    from_map[r.equation_id].append(s)
                    children[s].append(r.equation_id)
                elif s in blocked_equation_ids:
                    continue

        # Identify "leaf result" equations: have inbound links but no outbound usage,
        # or are tagged as equation_result.
        leaf_ids: list[str] = []
        for r in records:
            primary = r.semantics.equation_type
            has_inputs = bool(from_map.get(r.equation_id))
            has_consumers = bool(children.get(r.equation_id))
            if primary == "result" and has_inputs:
                leaf_ids.append(r.equation_id)
            elif has_inputs and not has_consumers:
                leaf_ids.append(r.equation_id)

        if not leaf_ids:
            # Fallback: any equation with inputs becomes a leaf.
            leaf_ids = [r.equation_id for r in records if from_map.get(r.equation_id)]

        chains: list[DerivationChainRecord] = []
        issues: list[ValidationIssue] = list(blocked_issues)
        seen_pairs: set[tuple[str, str]] = set()
        chain_counter = 0

        for leaf_id in leaf_ids:
            chain_counter += 1
            steps, sections = self._walk_back(leaf_id, from_map, eq_by_id, claim_link_index or {})
            if not steps:
                continue
            # Deduplicate identical chains (same edge set).
            edge_signature = tuple(
                (tuple(s.input_equation_ids), tuple(s.output_equation_ids))
                for s in steps
            )
            if edge_signature in seen_pairs:
                continue
            seen_pairs.add(edge_signature)

            derivation_id = f"derivation_{leaf_id}"
            chains.append(DerivationChainRecord(
                derivation_id=derivation_id,
                document_id=equations.document_id,
                source_section_ids=sorted(sections),
                steps=steps,
                teaching_takeaway=self._generate_takeaway(steps, eq_by_id),
                blackbox_policy_suggestion={
                    "expand_steps": [s.step_id for s in steps[-2:]],
                    "blackbox_steps": [s.step_id for s in steps[:-2]] if len(steps) > 2 else [],
                },
                review_status=_chain_review_status(steps),
                review_reason=_chain_review_reason(steps),
                confidence_gate=_merge_step_confidence_gates(steps),
            ))

        # Quality checks (issue #237 / #261 acceptance criteria)
        for chain in chains:
            chain_has_any_assumption = any(
                s.assumption_refs or s.assumption_ids for s in chain.steps
            )
            chain_has_any_claim = any(
                s.required_claim_ids or s.input_claim_ids or s.output_claim_ids
                for s in chain.steps
            )
            for s in chain.steps:
                has_eq_input = bool(s.input_equation_ids)
                has_claim_input = bool(s.input_claim_ids or s.required_claim_ids)
                if not has_eq_input and not has_claim_input:
                    issues.append(ValidationIssue(
                        rule_id="derivation_step_missing_input",
                        severity="warning",
                        message=f"step {s.step_id} has no input_equation_ids or input_claim_ids",
                        field=chain.derivation_id,
                    ))
                has_eq_output = bool(s.output_equation_ids)
                has_claim_output = bool(s.output_claim_ids)
                if not has_eq_output and not has_claim_output:
                    issues.append(ValidationIssue(
                        rule_id="derivation_step_missing_output",
                        severity="warning",
                        message=f"step {s.step_id} has no output_equation_ids or output_claim_ids",
                        field=chain.derivation_id,
                    ))
                if not s.operation or s.operation in {DEFAULT_OPERATION, "relate"}:
                    issues.append(ValidationIssue(
                        rule_id="derivation_step_generic_operation",
                        severity="info",
                        message=f"step {s.step_id} uses generic operation {s.operation!r}",
                        field=chain.derivation_id,
                    ))
                # Unresolved step references (issue #261)
                for ref in (s.input_equation_ids + s.output_equation_ids):
                    if ref and ref not in eq_by_id:
                        if ref in all_records_by_id:
                            issues.append(ValidationIssue(
                                rule_id="derivation_step_references_blocked_eq",
                                severity="warning",
                                message=f"step {s.step_id} references blocked equation {ref!r}",
                                field=chain.derivation_id,
                            ))
                            continue
                        issues.append(ValidationIssue(
                            rule_id="derivation_step_unresolved_eq_ref",
                            severity="warning",
                            message=f"step {s.step_id} references unknown equation {ref!r}",
                            field=chain.derivation_id,
                        ))
            if not chain_has_any_assumption:
                issues.append(ValidationIssue(
                    rule_id="derivation_chain_missing_assumptions",
                    severity="warning",
                    message=f"chain {chain.derivation_id} has no assumption_refs on any step",
                    field=chain.derivation_id,
                ))
            if not chain_has_any_claim and (claim_link_index or claim_build_result):
                issues.append(ValidationIssue(
                    rule_id="derivation_chain_missing_claim_links",
                    severity="warning",
                    message=f"chain {chain.derivation_id} has no claim links on any step",
                    field=chain.derivation_id,
                ))
            if not chain.teaching_takeaway:
                issues.append(ValidationIssue(
                    rule_id="derivation_chain_missing_teaching_takeaway",
                    severity="warning",
                    message=f"chain {chain.derivation_id} has no teaching_takeaway",
                    field=chain.derivation_id,
                ))

        # System-level derivations (issue #386): detect multi-equation operations
        # (solve / eliminate / constrain over an equation group) that local
        # adjacency chains do not capture. Additive — never mutates local chains.
        system_chains = detect_system_level_derivations(
            equations,
            existing_chains=chains,
            claim_link_index=claim_link_index or {},
            next_index=1,
        )
        if system_chains:
            chains.extend(system_chains)
            issues.extend(_system_chain_issues(system_chains))

        # 併走（2026-09-19）: 式の chain が触れていない節を claim chain で補う。
        # 以前は「使える式が1本でもあれば claim chain を作らない」だったため、式が
        # 数本だけ生き残った論文では本文の論理の大半が chain から落ちていた。
        # 逆に式 chain が覆っている節を claim chain でもう一度なぞると同じ論理が
        # 二重に出るので、節単位で重複を避ける（推測での接続はしない）。
        covered_sections = {
            str(section_id)
            for chain in chains
            for section_id in (chain.source_section_ids or [])
            if section_id
        }
        complement_chains = self._build_claim_chains(
            equations.document_id,
            claim_build_result,
            evidence_registry,
            cartridge_id,
            exclude_section_ids=covered_sections,
        )
        if complement_chains:
            chains.extend(complement_chains)
            issues.append(ValidationIssue(
                rule_id="derivation_claim_chain_complement",
                severity="info",
                message=(
                    "claim-based chains were added for sections that the equation "
                    "chains do not cover"
                ),
            ))

        return DerivationChainResult(
            document_id=equations.document_id,
            cartridge_id=cartridge_id,
            chains=chains,
            validation_issues=issues,
            summary_stats=summary_stats,
        )

    # ------------------------------------------------------------------
    @staticmethod
    def _summary_stats(
        all_records: list[EquationRecord],
        usable_records: list[EquationRecord],
        blocked_equation_ids: set[str],
    ) -> dict:
        """「式のうち何本を導出に使えたか」を共通形式で報告する（P0-10 / F-18）。

        ``population`` = 入力の式レコード全件 / ``processed`` = 導出に使えた式。
        件数は report の3値で言い尽くし、``details`` には件数ではなく**どの式か**を
        入れる（黙って claim chain に落ちるのを防ぐための材料）。
        """
        return {
            COVERAGE_REPORT_KEY: build_coverage_report(
                population=len(all_records),
                processed=len(usable_records),
                reasons=["equation_confidence_policy"],
                unit="equations",
                details={"blocked_equation_ids": sorted(blocked_equation_ids)},
            ),
        }

    # ------------------------------------------------------------------
    def _walk_back(
        self,
        leaf_id: str,
        from_map: dict[str, list[str]],
        eq_by_id: dict[str, EquationRecord],
        claim_link_index: dict[str, list[str]],
    ) -> tuple[list[DerivationStep], set[str]]:
        steps: list[DerivationStep] = []
        sections: set[str] = set()
        visited_edges: set[tuple[tuple[str, ...], str]] = set()
        # BFS by output equation
        frontier: list[str] = [leaf_id]
        step_counter = 0

        while frontier:
            current = frontier.pop(0)
            sources = from_map.get(current) or []
            if not sources:
                continue
            key = (tuple(sorted(sources)), current)
            if key in visited_edges:
                continue
            visited_edges.add(key)
            step_counter += 1

            current_record = eq_by_id.get(current)
            section_id = (
                current_record.source_extraction.source_location.get("section_id")
                if current_record else None
            )
            if section_id:
                sections.add(section_id)

            assumptions: list[str] = []
            if current_record:
                assumptions = list(current_record.semantics.assumptions)

            operation = self._infer_operation(current_record)
            operation = self._refine_generic_operation(operation, current_record)
            operation, operation_subtype, subtype_source = self._resolve_step_operation(operation)
            linked_claims = list(claim_link_index.get(current, []))
            sem_claims = list(current_record.semantics.linked_claim_ids) if current_record else []
            all_claim_ids = sorted(set(linked_claims + sem_claims))
            ev_ids = list(current_record.semantics.source_evidence_ids) if current_record else []
            step = DerivationStep(
                step_id=f"step_{step_counter:03d}",
                input_equation_ids=list(sources),
                operation=operation,
                output_equation_ids=[current],
                operation_subtype=operation_subtype,
                subtype_source=subtype_source,
                required_claim_ids=all_claim_ids,
                assumption_refs=assumptions,
                reason=current_record.semantics.summary if current_record else "",
                confidence=current_record.semantics.confidence if current_record else 0.0,
                input_claim_ids=[],
                output_claim_ids=[],
                assumption_ids=assumptions,
                source_evidence_ids=ev_ids,
                review_status="teacher_review_required",
                # 復元由来の式に支えられた step であることを残す（2026-09-19）。
                # PDF 由来の式は「AI が文脈から復元した LaTeX」なので、この step を
                # 強い（source_backed な）根拠として扱ってはいけない。
                review_reason=_reconstruction_backed_reason([current] + list(sources), eq_by_id),
                confidence_gate=_confidence_gate([]),
            )
            steps.append(step)
            for s in sources:
                if from_map.get(s):
                    frontier.append(s)

        # Reverse so steps go input → output chronologically
        steps.reverse()
        # Renumber for readability
        for idx, s in enumerate(steps, start=1):
            s.step_id = f"step_{idx:03d}"
        return steps, sections

    def _build_claim_chains(
        self,
        document_id: str,
        claim_build_result: object | None,
        evidence_registry: object | None,
        cartridge_id: str | None,
        exclude_section_ids: set[str] | None = None,
    ) -> list[DerivationChainRecord]:
        """Claim type/source order ベースで軽量な chain を生成する (issue #261).

        ``exclude_section_ids`` に入っている節は飛ばす（式の chain が既に覆っている節を
        claim でもう一度なぞらないための併走用フィルタ。2026-09-19）。
        """
        if not claim_build_result:
            return []
        claims = getattr(claim_build_result, "claims", []) or []
        if not claims:
            return []

        # Build evidence lookup: evidence_id → evidence record
        ev_by_block: dict[str, list[str]] = {}
        for ev_rec in getattr(evidence_registry, "records", []) or []:
            src = getattr(ev_rec, "source", None)
            bid = getattr(src, "block_id", None) if src else None
            ev_id = getattr(ev_rec, "evidence_id", None)
            if bid and ev_id:
                ev_by_block.setdefault(bid, []).append(ev_id)

        # Group claims by section, preserve order
        section_groups: dict[str, list] = {}
        no_section: list = []
        for c in claims:
            sid = getattr(c, "section_id", None) or ""
            if sid:
                section_groups.setdefault(sid, []).append(c)
            else:
                no_section.append(c)

        chains: list[DerivationChainRecord] = []
        chain_counter = 0

        excluded = {str(s) for s in (exclude_section_ids or set())}
        for section_id, section_claims in section_groups.items():
            if str(section_id) in excluded:
                continue
            if len(section_claims) < 2:
                continue
            chain_counter += 1
            steps: list[DerivationStep] = []
            # The first claim is the starting point, not a derivation from
            # nothing. Keep it as the input of the first transition.
            prev_claim_id = getattr(section_claims[0], "claim_id", None)

            for step_idx, claim in enumerate(section_claims[1:], start=1):
                claim_id = getattr(claim, "claim_id", None) or f"claim_{step_idx}"
                claim_type = getattr(claim, "claim_type", "unknown") or "unknown"
                operation = _CLAIM_TYPE_TO_OPERATION.get(claim_type, "infer_intermediate_claim")
                operation, operation_subtype, subtype_source = self._resolve_step_operation(operation)

                # Evidence IDs for this claim
                source_ev_ids = list(dict.fromkeys(
                    list(getattr(section_claims[step_idx - 1], "source_evidence_ids", []) or [])
                    + list(getattr(claim, "source_evidence_ids", []) or [])
                ))

                steps.append(DerivationStep(
                    step_id=f"step_{step_idx:03d}",
                    input_equation_ids=[],
                    operation=operation,
                    output_equation_ids=[],
                    operation_subtype=operation_subtype,
                    subtype_source=subtype_source,
                    required_claim_ids=[prev_claim_id] if prev_claim_id else [],
                    assumption_refs=list(claim_id for c2 in section_claims[:step_idx]
                                        if getattr(c2, "claim_type", "") == "assumption"
                                        for claim_id in [getattr(c2, "claim_id", "")]),
                    reason=getattr(claim, "review_note", "") or "",
                    confidence=float(getattr(claim, "confidence", 0.5) or 0.5),
                    input_claim_ids=[prev_claim_id] if prev_claim_id else [],
                    output_claim_ids=[claim_id],
                    assumption_ids=[],
                    source_evidence_ids=source_ev_ids,
                    review_status="teacher_review_required",
                    review_reason="source_order_only",
                ))
                prev_claim_id = claim_id

            chains.append(DerivationChainRecord(
                derivation_id=f"derivation_claim_{chain_counter:04d}",
                document_id=document_id,
                source_section_ids=[section_id],
                steps=steps,
                teaching_takeaway=f"Candidate progression through {len(section_claims)} claims in section {section_id}; source order alone does not establish a derivation",
                blackbox_policy_suggestion={},
                source_scope={"section_id": section_id},
                linked_component_ids=[],
                chain_type="claim_chain",
                review_status=_chain_review_status(steps),
                review_reason=_chain_review_reason(steps),
                confidence_gate=_merge_step_confidence_gates(steps),
            ))

        return chains

    @staticmethod
    def _generate_takeaway(
        steps: list[DerivationStep],
        eq_by_id: dict[str, EquationRecord],
    ) -> str:
        if not steps:
            return ""
        first_inputs = steps[0].input_equation_ids
        last_output = steps[-1].output_equation_ids
        if not first_inputs or not last_output:
            return ""
        ops = [s.operation for s in steps if s.operation]
        op_summary = " -> ".join(ops) if ops else "transform"
        return (
            f"Derive {', '.join(last_output)} from {', '.join(first_inputs)} "
            f"via {op_summary}"
        )

    @staticmethod
    def _resolve_step_operation(operation: str) -> tuple[str, str | None, str]:
        """Map a step operation onto the controlled vocabulary (issue #433).

        Returns ``(operation, operation_subtype, subtype_source)``. A verb in
        CONTROLLED_OPERATIONS passes through unchanged. A domain-specific or
        otherwise unknown verb is demoted: the controlled ``operation`` becomes
        the generic DEFAULT_OPERATION while the original name is preserved in
        ``operation_subtype`` with ``subtype_source="inferred"`` provenance, so no
        information is lost and the controlled field stays domain-agnostic.
        """
        op = str(operation or "").strip()
        if op in CONTROLLED_OPERATIONS:
            return op, None, "unknown"
        if not op:
            return DEFAULT_OPERATION, None, "unknown"
        return DEFAULT_OPERATION, op, "inferred"

    @staticmethod
    def _infer_operation(record: Optional[EquationRecord]) -> str:
        if record is None:
            return DEFAULT_OPERATION
        # Domain-neutral operation inference (issues #395 / #398): map the
        # equation's *role* (and generic operation verbs in its text) to a
        # generic operation verb. No paper-specific observable / parameter /
        # method names are produced by core logic.
        text = " ".join([
            str(getattr(record, "label", "") or ""),
            record.semantics.summary or "",
            record.semantics.reason or "",
        ]).lower()
        for needle, verb in (
            ("lineariz", "linearize"),
            ("substitut", "substitute"),
            ("eliminat", "eliminate"),
            ("solve", "solve"),
            ("approximat", "approximate"),
            ("normaliz", "normalize"),
            ("constrain", "apply_constraint"),
        ):
            if needle in text:
                return verb
        primary = record.semantics.equation_type
        mapping = {
            "definition": "define",
            "relation": "relate",
            "transformation": "transform",
            "approximation": "approximate",
            "result": "derive_result",
            "constraint": "apply_constraint",
        }
        return mapping.get(primary, DEFAULT_OPERATION)

    @staticmethod
    def _refine_generic_operation(operation: str, record: Optional[EquationRecord]) -> str:
        """Single deterministic reclassification of a generic operation (#361).

        Before a step is emitted with a generic operation (which the graph
        layer would push toward the debug layer), try once to pick a concrete
        OPERATION_ONTOLOGY verb from the equation's own signals: secondary
        roles first, then defined symbols. When no signal supports a concrete
        verb the operation stays generic — review keeps it honest.
        """
        if record is None or str(operation or "").strip().lower() not in _GENERIC_OPERATIONS:
            return operation
        sem = record.semantics
        for secondary in sem.secondary_types or []:
            mapped = _SECONDARY_TYPE_TO_OPERATION.get(str(secondary).strip().lower())
            if mapped:
                return mapped
        has_definition = any(
            str(getattr(s, "definition_status", "") or "") in ("defined", "redefined")
            for s in (sem.defined_symbols or [])
        )
        if has_definition:
            return "apply_definition"
        return operation


#: 正本は ``schema.RECONSTRUCTION_BACKED_REASON``（system 導出と共有）。後方互換の再エクスポート。
RECONSTRUCTION_BACKED_REASON = _RECONSTRUCTION_BACKED_REASON


def _reconstruction_backed_reason(
    equation_ids: list[str],
    eq_by_id: dict[str, EquationRecord],
) -> str:
    """step に関わる式のどれかが復元由来なら理由コードを返す（でなければ空文字）。"""
    return reconstruction_backed_reason(equation_ids, eq_by_id)


def _confidence_gate(blocked_eqs: list[str]) -> dict:
    if not blocked_eqs:
        return {
            "blocked_by_equation_ids": [],
            "blocked_reason": "",
            "downstream_allowed_use": "display_with_warning",
        }
    return {
        "blocked_by_equation_ids": list(blocked_eqs),
        "blocked_reason": "linked equation cannot support claim or derivation",
        "downstream_allowed_use": "blocked",
    }


def _merge_step_confidence_gates(steps: list[DerivationStep]) -> dict:
    blocked: list[str] = []
    for step in steps:
        gate = step.confidence_gate or {}
        blocked.extend(str(v) for v in gate.get("blocked_by_equation_ids") or [] if v)
    seen: set[str] = set()
    uniq = [v for v in blocked if not (v in seen or seen.add(v))]
    return _confidence_gate(uniq)


def _chain_review_status(steps: list[DerivationStep]) -> str:
    if any((s.confidence_gate or {}).get("blocked_by_equation_ids") for s in steps):
        return "teacher_review_required"
    return "teacher_review_required"


def _chain_review_reason(steps: list[DerivationStep]) -> str:
    gate = _merge_step_confidence_gates(steps)
    return gate.get("blocked_reason") or ""
