"""Build ComponentAssemblyAgent LLM input."""
from __future__ import annotations

import json
from dataclasses import dataclass

from episteme_graph.agents.coverage_report import build_coverage_report
from episteme_graph.agents.stratified_sampling import (
    resolve_limit,
    select_indices,
    unprocessed_section_entries,
)
from episteme_graph.agents.claim_qualification.schema import ClaimQualificationResult
from episteme_graph.agents.dsl_linking.schema import DSLLinkingResult
from episteme_graph.agents.equation_semantics.schema import EquationSemanticsResult
from episteme_graph.agents.thesis_reconstruction.schema import ThesisReconstructionResult
from episteme_graph.agents.claim_object_builder.downstream_claims import (
    DEFAULT_MAX_CLAIMS,
    claim_input_coverage,
    claim_is_non_atomic,
    expand_parent_refs,
    match_span_record,
    parent_to_atomic_children,
    select_rows_keeping_thesis_refs,
    thesis_refs_in_rows,
)
from episteme_graph.agents.claim_selection import headline_text_for_selection
from episteme_graph.agents.equation_selection import (
    linked_equation_ids_from_claims,
    select_equation_indices,
)
from episteme_graph.agents.text_truncation import truncate_text
from episteme_graph.agents.id_canonicalization import (
    canonical_claim_id_for_span,
    canonicalize_claim_refs,
    legacy_claim_id_for_span,
)

from .schema import (
    CORE_COMPONENT_TYPES,
    CORE_DEPENDENCY_TYPES,
    CartridgeContext,
    ComponentAssemblyLLMInput,
    concept_name_list,
)
from .claim_centered_planner import ClaimCenteredComponentPlanner

#: thesis が参照しない主張の入力上限（0 = 上限なし・既定 ``DEFAULT_MAX_CLAIMS``）。
MAX_CLAIMS_ENV = "COMPONENT_ASSEMBLY_MAX_CLAIMS"
#: 式・DSL の入力上限（0 = 上限なし）。先頭切り捨てはせず ``_select_materials`` が選ぶ。
MAX_EQUATIONS_ENV = "COMPONENT_ASSEMBLY_MAX_EQUATIONS"
MAX_DSL_NODES_ENV = "COMPONENT_ASSEMBLY_MAX_DSL_NODES"
MAX_DSL_EDGES_ENV = "COMPONENT_ASSEMBLY_MAX_DSL_EDGES"
DEFAULT_MAX_EQUATIONS = 24
DEFAULT_MAX_DSL_NODES = 48
DEFAULT_MAX_DSL_EDGES = 64
_MAX_THESIS_NODES = 24
#: ID 一覧 ``available_claims`` に添える本文の長さ（全文は ``routing_claims``）。
_MAX_AVAILABLE_CLAIM_CHARS = 200
#: 詳細な ``equations`` に載らない式の、一覧の行に添える原文の頭と要約の長さ（IK-1498）。
_MAX_INDEX_LATEX_CHARS = 120
_MAX_INDEX_SUMMARY_CHARS = 160
# Character budget of the rendered input materials + available_* lists (JSON,
# indent=2 as in prompt.py). A 404KB single call was observed (2610.08751,
# available_claims ≈ 280KB, 2026-10-17). Over budget, only the *displayed*
# available_claims are reduced (accepted_claims duplicates and non-atomic rows
# first, then a section-stratified subset); the full list stays the ID
# whitelist. What was cut is reported in ``input_coverage``. A code constant —
# not an env knob — so the prompt size is reviewable in one place.
MAX_INPUT_CHARS = 200_000


@dataclass
class _Materials:
    """入力に載せる式・DSL の行と、上限で載せなかったものの報告（種別ごと）。"""

    equations: list[dict]
    dsl_nodes: list[dict]
    dsl_edges: list[dict]
    #: 種別 → ``build_coverage_report`` の形式（素材のある種別だけ）。
    coverage: dict[str, dict]


class ComponentAssemblyInputBuilder:
    def __init__(self) -> None:
        self._claim_planner = ClaimCenteredComponentPlanner()

    def build(
        self,
        qualified_claims: ClaimQualificationResult,
        equations: EquationSemanticsResult | None = None,
        thesis: ThesisReconstructionResult | None = None,
        dsl: DSLLinkingResult | None = None,
        cartridge: CartridgeContext | None = None,
        config: dict | None = None,
        claim_objects=None,
        evidence_registry=None,
        derivations=None,
    ) -> ComponentAssemblyLLMInput:
        cfg = config or {}
        claim_selection = self._accepted_claims(
            qualified_claims,
            _max_claims(cfg),
            claim_objects=claim_objects,
            thesis=thesis,
        )
        accepted_claims = claim_selection.selected
        claim_aliases = _claim_aliases(accepted_claims)
        thesis_nodes = self._thesis_nodes(
            thesis,
            int(cfg.get("max_thesis_nodes", _MAX_THESIS_NODES)),
            claim_objects=claim_objects,
            claim_aliases=claim_aliases,
        )
        materials = self._select_materials(
            equations,
            dsl,
            cfg,
            accepted_claims=accepted_claims,
            thesis_nodes=thesis_nodes,
            claim_objects=claim_objects,
            claim_aliases=claim_aliases,
        )
        claim_centered_plan = self._claim_planner.build(
            accepted_claims=accepted_claims,
            thesis_nodes=thesis_nodes,
        ).to_dict()
        llm_input = ComponentAssemblyLLMInput(
            document_id=qualified_claims.document_id,
            cartridge_id=cartridge.cartridge_id if cartridge else qualified_claims.cartridge_id,
            accepted_claims=accepted_claims,
            equations=materials.equations,
            thesis_nodes=thesis_nodes,
            dsl_nodes=materials.dsl_nodes,
            dsl_edges=materials.dsl_edges,
            allowed_component_types=self.allowed_component_types(cartridge),
            allowed_dependency_types=self.allowed_dependency_types(cartridge),
            normalized_terms=self._normalized_terms(cartridge) if cartridge else None,
            available_claims=self._available_claims(claim_objects),
            available_evidence=self._available_evidence(evidence_registry),
            available_equations=self._available_equations_index(
                equations, detailed_ids={e["equation_id"] for e in materials.equations}
            ),
            available_dsl_nodes=self._available_dsl_nodes(dsl),
            available_dsl_edges=self._available_dsl_edges(dsl),
            available_derivation_ids=self._available_derivation_ids(derivations),
            available_derivations=self._available_derivations(derivations),
            routing_claims=self._routing_claims(claim_objects),
            routing_equations=self._equations(list(getattr(equations, "equations", None) or [])),
            claim_centered_plan=claim_centered_plan,
            excluded_from_pipeline_input=claim_selection.excluded,
            material_coverage={
                kind: report
                for kind, report in materials.coverage.items()
                if report["truncated"]
            },
        )
        _fit_input_budget(
            llm_input,
            int(cfg.get("max_input_chars", MAX_INPUT_CHARS)),
            claim_sections=_claim_section_index(claim_objects),
        )
        return llm_input

    def compute_input_coverage(
        self,
        qualified_claims: ClaimQualificationResult,
        thesis: ThesisReconstructionResult | None = None,
        config: dict | None = None,
        claim_objects=None,
        equations: EquationSemanticsResult | None = None,
        dsl: DSLLinkingResult | None = None,
    ) -> dict:
        """入力に載せた素材の母集合・処理数（stage payload の ``coverage`` 用）。

        ``equations`` / ``dsl`` を渡さなければ主張だけ（unit ``claims``）。渡したときは
        単位の違う素材を合算し（unit ``context_items``）、どの上限に当たったかを理由
        コードで、種別ごとの内訳を ``details.materials`` で示す。
        """
        selection = self._accepted_claims(
            qualified_claims, _max_claims(config), claim_objects=claim_objects, thesis=thesis,
        )
        facts = claim_input_coverage(selection)
        if equations is None and dsl is None:
            return facts
        claim_aliases = _claim_aliases(selection.selected)
        materials = self._select_materials(
            equations,
            dsl,
            config or {},
            accepted_claims=selection.selected,
            thesis_nodes=self._thesis_nodes(
                thesis,
                int((config or {}).get("max_thesis_nodes", _MAX_THESIS_NODES)),
                claim_objects=claim_objects,
                claim_aliases=claim_aliases,
            ),
            claim_objects=claim_objects,
            claim_aliases=claim_aliases,
        ).coverage
        return {
            "population": facts["population"] + sum(r["population"] for r in materials.values()),
            "processed": facts["processed"] + sum(r["processed"] for r in materials.values()),
            "reasons": facts["reasons"] + [c for r in materials.values() for c in r["reasons"]],
            "unit": "context_items",
            "details": {**facts["details"], "materials": materials},
        }

    @classmethod
    def _select_materials(
        cls,
        equations: EquationSemanticsResult | None,
        dsl: DSLLinkingResult | None,
        cfg: dict,
        *,
        accepted_claims: list[dict],
        thesis_nodes: list[dict],
        claim_objects=None,
        claim_aliases: dict[str, str] | None = None,
    ) -> _Materials:
        """式・DSL を上限まで選ぶ（決定論）。

        節単位の層化で配る。同じ入力が指すものは必ず載せる（IK-1460 と同じ規則）:
        載せた辺の両端のノードは上限に数えず、中心命題・DSL が指す式は上限の枠から先に
        採る。残りの式は ``equation_selection`` の正本規則（主張が指す式 → 結果の式 → 層化）。
        """
        records = list(getattr(equations, "equations", None) or [])
        sections = {
            str(r.equation_id): str((r.source_extraction.source_location or {}).get("section_id") or "")
            for r in records
        }
        claim_sections = {
            **{str(c.get("claim_id") or ""): str(c.get("section_id") or "") for c in accepted_claims},
            **_claim_section_index(claim_objects),
        }

        def _section_of(refs: dict | None) -> str:
            refs = refs or {}
            for key, index in (("claim_ids", claim_sections), ("equation_ids", sections)):
                for ref in refs.get(key) or []:
                    if index.get(str(ref)):
                        return index[str(ref)]
            return ""

        coverage: dict[str, dict] = {}

        def _report(kind: str, population: int, processed: int, unprocessed: list[dict]) -> None:
            if population:
                coverage[kind] = build_coverage_report(
                    population=population,
                    processed=processed,
                    reasons=[f"max_{kind}"],
                    unit=kind,
                    details={"unprocessed_sections": unprocessed} if unprocessed else None,
                )

        def _pick(kind: str, rows: list[dict], refs_key: str, limit: int, pinned: set[int]) -> list[dict]:
            def section_key_of(row: dict) -> str:
                return _section_of(row.get(refs_key))

            rest = [i for i in range(len(rows)) if i not in pinned]
            chosen = sorted(
                pinned | set(select_indices(rows, rest, limit, section_key_of=section_key_of))
            )
            _report(kind, len(rows), len(chosen), unprocessed_section_entries(
                rows, range(len(rows)), chosen, section_key_of=section_key_of,
            ))
            return [rows[i] for i in chosen]

        all_nodes = cls._dsl_nodes(dsl, claim_objects=claim_objects, claim_aliases=claim_aliases)
        all_edges = cls._dsl_edges(dsl, claim_objects=claim_objects, claim_aliases=claim_aliases)
        edges = _pick("dsl_edges", all_edges, "evidence_refs", resolve_limit(
            cfg, "max_dsl_edges", MAX_DSL_EDGES_ENV, default=DEFAULT_MAX_DSL_EDGES,
        ), set())
        endpoints = {e["from_node_id"] for e in edges} | {e["to_node_id"] for e in edges}
        nodes = _pick("dsl_nodes", all_nodes, "source_refs", resolve_limit(
            cfg, "max_dsl_nodes", MAX_DSL_NODES_ENV, default=DEFAULT_MAX_DSL_NODES,
        ), {i for i, n in enumerate(all_nodes) if n["node_id"] in endpoints})

        # 中心命題・DSL が指す式は必ず載せ、上限の残りを主張が指す式 → 結果の式 → 層化で埋める。
        cited = {
            str(v)
            for refs in (
                *thesis_nodes,
                *(n.get("source_refs") or {} for n in nodes),
                *(e.get("evidence_refs") or {} for e in edges),
            )
            for v in refs.get("equation_ids") or []
        }
        limit = resolve_limit(cfg, "max_equations", MAX_EQUATIONS_ENV, default=DEFAULT_MAX_EQUATIONS)
        shown = [i for i, r in enumerate(records) if str(r.equation_id) in cited]
        others = [i for i, r in enumerate(records) if str(r.equation_id) not in cited]
        if limit <= 0 or len(shown) < limit:
            picked = select_equation_indices(
                [records[i] for i in others],
                limit - len(shown) if limit > 0 else 0,
                linked_equation_ids=linked_equation_ids_from_claims(
                    [c.get("claim_id") for c in accepted_claims], claim_objects
                ),
            )
            shown = sorted(shown + [others[i] for i in picked.indices])
        _report("equations", len(records), len(shown), unprocessed_section_entries(
            records, range(len(records)), shown,
            section_key_of=lambda r: sections.get(str(r.equation_id), ""),
        ))
        return _Materials(
            equations=cls._equations([records[i] for i in shown]),
            dsl_nodes=nodes,
            dsl_edges=edges,
            coverage=coverage,
        )

    @staticmethod
    def allowed_component_types(cartridge: CartridgeContext | None) -> list[str]:
        values = list(CORE_COMPONENT_TYPES)
        if cartridge:
            raw = cartridge.component_types.get("component_types", [])
            for item in raw:
                if isinstance(item, dict) and item.get("id"):
                    values.append(str(item["id"]))
                elif isinstance(item, str):
                    values.append(item)
        return sorted(set(values))

    @staticmethod
    def allowed_dependency_types(cartridge: CartridgeContext | None) -> list[str]:
        values = list(CORE_DEPENDENCY_TYPES)
        if cartridge:
            raw = cartridge.relation_types.get("relation_types", [])
            for item in raw:
                if isinstance(item, dict) and item.get("id"):
                    values.append(str(item["id"]).lower())
                elif isinstance(item, str):
                    values.append(item.lower())
        return sorted(set(values))

    @staticmethod
    def _accepted_claims(
        result: ClaimQualificationResult,
        limit: int,
        claim_objects=None,
        thesis=None,
    ):
        claims = []
        seen_claim_ids: set[str] = set()
        claim_index = _claim_object_index(claim_objects)
        has_claim_objects = bool(claim_index)
        for record in result.qualified_spans:
            claim_id = canonical_claim_id_for_span(record, claim_objects)
            claim_obj = claim_index.get(claim_id)
            # claim_object_builder is the source of truth for claim IDs (issue
            # #340). A span that doesn't resolve to a final claim object would
            # inject a provisional/legacy ID that the assembly preflight rejects
            # (accepted_claim_ids_not_available); its claims, if any, are added
            # from claim_objects below instead.
            if has_claim_objects and claim_obj is None:
                continue
            if has_claim_objects and claim_is_non_atomic(claim_obj):
                continue
            row = {
                "claim_id": claim_id,
                "legacy_claim_id": legacy_claim_id_for_span(record),
                "span_id": record.span_id,
                "block_id": record.block_id,
                "section_id": record.section_id,
                "text": record.text,
                "role_labels": record.role_labels,
                "claim_tier": record.qualification.get("claim_tier"),
                "claim_type_candidate": record.qualification.get("claim_type_candidate"),
                "reason": record.reason,
                "confidence": record.confidence,
            }
            if claim_obj:
                _attach_claim_object_metadata(row, claim_obj)
            claims.append(row)
            if claim_id:
                seen_claim_ids.add(claim_id)
        records = list(result.qualified_spans or [])
        for claim_obj in list(getattr(claim_objects, "claims", []) or []):
            claim_id = str(getattr(claim_obj, "claim_id", "") or "")
            if not claim_id or claim_id in seen_claim_ids or claim_is_non_atomic(claim_obj):
                continue
            parent = claim_index.get(str(getattr(claim_obj, "parent_claim_id", "") or ""))
            parent_record = match_span_record(parent, records) if parent is not None else None
            claims.append(
                _claim_object_row(claim_obj, match_span_record(claim_obj, records, parent_record))
            )
            seen_claim_ids.add(claim_id)
        # The limit is stratified by section so result-heavy papers keep
        # formalism / model claims in the accepted set (2026-10-17), and it never
        # drops a claim the thesis refers to (IK-1460).
        return select_rows_keeping_thesis_refs(
            claims,
            limit,
            stage="component_assembly",
            thesis_claim_ids=thesis_refs_in_rows(thesis, claims, claim_objects),
            headline_text=headline_text_for_selection(thesis=thesis),
        )

    @staticmethod
    def _equations(records: list) -> list[dict]:
        result = []
        for record in records:
            src = record.source_extraction
            sem = record.semantics
            cp = getattr(record, "confidence_policy", None)
            block_id = src.source_location.get("block_id", "")
            result.append({
                "equation_id": record.equation_id,
                "block_id": block_id,
                "section_id": src.source_location.get("section_id"),
                "label": record.label,
                "latex": src.latex,
                "plain_text": src.plain_text,
                "role": sem.equation_type,
                "secondary_types": list(sem.secondary_types),
                "semantic_status": sem.semantic_status,
                "summary": sem.summary,
                "defined_symbols": [
                    {"symbol": s.symbol, "definition_status": s.definition_status}
                    for s in sem.defined_symbols
                ],
                "used_symbols": list(sem.used_symbols),
                "local_assumptions": list(sem.assumptions),
                "from_equations": list(sem.input_equation_ids),
                "to_equations": list(sem.output_equation_ids),
                "source_evidence_ids": list(sem.source_evidence_ids),
                "linked_claim_ids": list(sem.linked_claim_ids),
                "review_flags": list(sem.review_flags),
                "needs_math_review": bool(src.needs_math_review),
                "extraction_status": src.extraction_status,
                "reconstruction_status": getattr(record.reconstruction, "status", "none"),
                "confidence_policy": {
                    "can_support_claim": bool(getattr(cp, "can_support_claim", False)),
                    "can_be_used_in_derivation": bool(getattr(cp, "can_be_used_in_derivation", False)),
                    "can_be_rendered_as_final_formula": bool(getattr(cp, "can_be_rendered_as_final_formula", False)),
                    "allowed_downstream_use": str(getattr(cp, "allowed_downstream_use", "semantic_hint_only")),
                    "can_be_displayed_in_course": bool(getattr(cp, "can_be_displayed_in_course", True)),
                    "display_requires_note": bool(getattr(cp, "display_requires_note", True)),
                    "must_not_treat_as_source_extracted": bool(getattr(cp, "must_not_treat_as_source_extracted", True)),
                },
                "confidence": sem.confidence,
            })
        return result

    @staticmethod
    def _thesis_nodes(
        thesis: ThesisReconstructionResult | None,
        limit: int,
        claim_objects=None,
        claim_aliases: dict[str, str] | None = None,
    ) -> list[dict]:
        if not thesis:
            return []
        claim_index = _claim_object_index(claim_objects)
        parent_children = parent_to_atomic_children(list(claim_index.values()))

        def _refs(ids) -> dict:
            # The thesis cites spans (= composite parents); accepted_claims carries
            # their atomic children, so refs are expanded to the same ID space.
            # A claim with no atomic child cannot back a component (#345): it is
            # kept under its own key instead of as a citable claim_id (IK-1462).
            expanded = expand_parent_refs(
                canonicalize_claim_refs(
                    {"claim_ids": list(ids or [])}, claim_objects, claim_aliases
                ).get("claim_ids", []),
                parent_children,
                ordered=True,
            )
            non_atomic = [
                cid for cid in expanded
                if cid in claim_index and claim_is_non_atomic(claim_index[cid])
            ]
            out = {"claim_ids": [cid for cid in expanded if cid not in non_atomic]}
            if non_atomic:
                out["non_atomic_claim_ids"] = non_atomic
            return out

        nodes = [{
            "thesis_ref": "central_thesis",
            "text": thesis.central_thesis.get("text", ""),
            **_refs(thesis.central_thesis.get("claim_ids", [])),
            "equation_ids": thesis.central_thesis.get("equation_ids", []),
            "kind": "central_thesis",
        }]
        for section, entries in (thesis.support_structure or {}).items():
            if not isinstance(entries, list):
                continue
            for idx, entry in enumerate(entries):
                nodes.append({
                    "thesis_ref": f"support:{section}:{idx}",
                    "text": entry.get("text", ""),
                    **_refs(entry.get("claim_ids", [])),
                    "equation_ids": entry.get("equation_ids", []),
                    "kind": section,
                    "support_type": entry.get("support_type"),
                })
                if len(nodes) >= limit:
                    return nodes
        return nodes[:limit]

    @staticmethod
    def _dsl_nodes(
        dsl: DSLLinkingResult | None,
        claim_objects=None,
        claim_aliases: dict[str, str] | None = None,
    ) -> list[dict]:
        if not dsl:
            return []
        return [
            {
                "node_id": node.node_id,
                "node_type": node.node_type,
                "node_value": node.node_value,
                "source_kind": node.source_kind,
                "source_refs": canonicalize_claim_refs(
                    node.source_refs,
                    claim_objects,
                    claim_aliases,
                ),
                "confidence": node.confidence,
            }
            for node in dsl.nodes
        ]

    @staticmethod
    def _dsl_edges(
        dsl: DSLLinkingResult | None,
        claim_objects=None,
        claim_aliases: dict[str, str] | None = None,
    ) -> list[dict]:
        if not dsl:
            return []
        return [
            {
                "edge_id": edge.edge_id,
                "from_node_id": edge.from_node_id,
                "to_node_id": edge.to_node_id,
                "core_predicate": edge.core_predicate,
                "domain_verb": edge.domain_verb,
                "polarity": edge.polarity,
                "evidence_refs": canonicalize_claim_refs(
                    edge.evidence_refs,
                    claim_objects,
                    claim_aliases,
                ),
                "confidence": edge.confidence,
            }
            for edge in dsl.edges
        ]

    @staticmethod
    def _normalized_terms(cartridge: CartridgeContext) -> list[dict]:
        terms = []
        if cartridge.aliases:
            for canonical, aliases in cartridge.aliases.items():
                terms.append({"canonical": canonical, "aliases": aliases})
        return terms

    @staticmethod
    def _available_claims(claim_objects) -> list[dict]:
        """Build available claim ID list from ClaimObjectBuildResult."""
        if not claim_objects:
            return []
        result = []
        for claim in getattr(claim_objects, "claims", []) or []:
            result.append({
                "claim_id": claim.claim_id,
                "claim_type": claim.claim_type,
                "text": truncate_text(claim.text, _MAX_AVAILABLE_CLAIM_CHARS)[0],
                "source_evidence_ids": list(claim.source_evidence_ids or []),
                "equation_ids": list(claim.equation_ids or []),
                "support_status": claim.support_status,
                "review_status": claim.review_status,
                "atomicity": getattr(claim, "atomicity", "atomic"),
                "is_atomic": bool(getattr(claim, "is_atomic", True)),
                "split_suggestions": list(getattr(claim, "split_suggestions", []) or []),
                "concepts": _concept_names(claim),
                "concept_assignment_status": str(
                    getattr(claim, "concept_assignment_status", "review_required") or "review_required"
                ),
            })
        return result

    @staticmethod
    def _routing_claims(claim_objects) -> list[dict]:
        """分割後の振り分けが読む主張の全文と確度（prompt には載せない・IK-1479）。"""
        return [
            {
                "claim_id": claim.claim_id,
                "text": str(claim.text or ""),
                "confidence": getattr(claim, "confidence", None),
            }
            for claim in getattr(claim_objects, "claims", []) or []
        ]

    @staticmethod
    def _available_evidence(evidence_registry) -> list[dict]:
        """Build available evidence ID list from EvidenceRegistryResult."""
        if not evidence_registry:
            return []
        result = []
        for record in getattr(evidence_registry, "records", []) or []:
            src = getattr(record, "source", None)
            result.append({
                "evidence_id": record.evidence_id,
                "block_id": src.block_id if src else None,
                "evidence_role": record.evidence_role,
            })
        return result

    @staticmethod
    def _available_equations_index(equations, detailed_ids=None) -> list[dict]:
        """Build available equation ID list from EquationSemanticsResult.

        An equation left out of the detailed ``equations`` list by its limit is still
        citable, so its row says what it is (label, LaTeX head, short summary) —
        otherwise only an ID is offered (IK-1498). ``detailed_ids=None`` = no
        detailed list to complement.
        """
        if not equations:
            return []
        result = []
        for record in getattr(equations, "equations", []) or []:
            src = record.source_extraction
            sem = record.semantics
            cp = getattr(record, "confidence_policy", None)
            content = {}
            if detailed_ids is not None and record.equation_id not in detailed_ids:
                content = {
                    "label": record.label,
                    "latex_head": truncate_text(src.latex or "", _MAX_INDEX_LATEX_CHARS)[0],
                    "summary": truncate_text(sem.summary or "", _MAX_INDEX_SUMMARY_CHARS)[0],
                }
            result.append({
                "equation_id": record.equation_id,
                **{k: v for k, v in content.items() if v},
                "block_id": src.source_location.get("block_id", ""),
                "role": sem.equation_type,
                "semantic_status": sem.semantic_status,
                "needs_math_review": bool(src.needs_math_review),
                "review_flags": list(sem.review_flags),
                "reconstruction_status": getattr(record.reconstruction, "status", "none"),
                "confidence_policy": {
                    "can_support_claim": bool(getattr(cp, "can_support_claim", False)),
                    "can_be_used_in_derivation": bool(getattr(cp, "can_be_used_in_derivation", False)),
                    "can_be_rendered_as_final_formula": bool(getattr(cp, "can_be_rendered_as_final_formula", False)),
                    "allowed_downstream_use": str(getattr(cp, "allowed_downstream_use", "semantic_hint_only")),
                    "can_be_displayed_in_course": bool(getattr(cp, "can_be_displayed_in_course", True)),
                    "display_requires_note": bool(getattr(cp, "display_requires_note", True)),
                    "must_not_treat_as_source_extracted": bool(getattr(cp, "must_not_treat_as_source_extracted", True)),
                },
                "confidence": sem.confidence,
            })
        return result

    @staticmethod
    def _available_dsl_nodes(dsl) -> list[dict]:
        if not dsl:
            return []
        return [{"node_id": n.node_id} for n in dsl.nodes]

    @staticmethod
    def _available_dsl_edges(dsl) -> list[dict]:
        if not dsl:
            return []
        return [{"edge_id": e.edge_id} for e in dsl.edges]

    @staticmethod
    def _available_derivation_ids(derivations) -> list[str]:
        """指せる導出は chain の ID だけ（重複なし）。

        ``step_001`` … は chain ごとに番号が振り直されて文書内で一意でなく、部品の
        ``linked_derivation_ids`` の読み手も chain の ID だけを引く（IK-1476）。
        """
        if not derivations:
            return []
        ids: list[str] = []
        for chain in getattr(derivations, "chains", []) or []:
            # DerivationChainRecord uses derivation_id, not chain_id (issue #262)
            chain_id = getattr(chain, "derivation_id", None) or getattr(chain, "chain_id", None)
            if chain_id and str(chain_id) not in ids:
                ids.append(str(chain_id))
        return ids

    @staticmethod
    def _available_derivations(derivations) -> list[dict]:
        """指せる導出の中身（どの式・主張から何へ・どの操作で）。

        ID だけでは ``derivation_eq_9`` が何を導くのか読めず、部品への結び付けが推測に
        なる（IK-1498）。1 step を 1 行にし、chain が step を持たないときは chain 自身の
        入出力を使う。
        """
        rows: dict[str, dict] = {}
        for chain in getattr(derivations, "chains", None) or []:
            chain_id = str(getattr(chain, "derivation_id", None) or getattr(chain, "chain_id", None) or "")
            if not chain_id or chain_id in rows:
                continue
            items = list(getattr(chain, "steps", None) or []) or [chain]
            if str(getattr(chain, "chain_type", "") or "") == "claim_chain":
                # 主張の並びなので、step ごとに前後を書かず 1 行にする（分量を抑える）。
                ordered = dict.fromkeys(
                    str(cid) for item in items
                    for name in ("input_claim_ids", "output_claim_ids")
                    for cid in getattr(item, name, None) or []
                )
                steps = [" -> ".join(ordered)] if ordered else []
            else:
                steps = [line for item in items if (line := _derivation_step_line(item))]
            rows[chain_id] = {
                "derivation_id": chain_id,
                "chain_type": str(getattr(chain, "chain_type", "") or ""),
                "steps": steps,
            }
        return [row for row in rows.values() if row["steps"]]


def _derivation_step_line(item) -> str:
    """``eq_1, eq_2 -> eq_3 (substitute)``。入出力が無ければ空。"""
    def _side(name: str) -> str:
        ids = [
            str(v)
            for field_name in (f"{name}_equation_ids", f"{name}_claim_ids")
            for v in getattr(item, field_name, None) or []
        ]
        return ", ".join(dict.fromkeys(ids))

    source, target = _side("input"), _side("output")
    if not source and not target:
        return ""
    operation = str(getattr(item, "operation", "") or "")
    arrow = f"{source or '?'} -> {target or '?'}"
    return f"{arrow} ({operation})" if operation else arrow


def _claim_aliases(accepted_claims: list[dict]) -> dict[str, str]:
    return {
        c["legacy_claim_id"]: c["claim_id"]
        for c in accepted_claims
        if c.get("legacy_claim_id") and c.get("claim_id") != c.get("legacy_claim_id")
    }


def _max_claims(config: dict | None) -> int:
    return resolve_limit(config, "max_claims", MAX_CLAIMS_ENV, default=DEFAULT_MAX_CLAIMS)


def _concept_names(claim: object) -> list[str]:
    """claim の concepts を概念名の list[str] に正規化する（P0-3）。

    正規化規則（str は 1 要素・``concept_type="symbol"`` と最小長未満の除外）の
    正本は :func:`schema.concept_name_list`。ここで独自に展開し直さない。
    """
    return concept_name_list(getattr(claim, "concepts", []))


def _claim_object_index(claim_objects) -> dict[str, object]:
    return {
        str(getattr(claim, "claim_id", "") or ""): claim
        for claim in list(getattr(claim_objects, "claims", []) or [])
        if getattr(claim, "claim_id", None)
    }


def _attach_claim_object_metadata(row: dict, claim: object) -> None:
    row.update({
        "text": str(getattr(claim, "text", row.get("text", "")) or row.get("text", "")),
        "claim_type_candidate": str(
            getattr(claim, "claim_type", row.get("claim_type_candidate", "unknown"))
            or row.get("claim_type_candidate", "unknown")
        ),
        "atomicity": str(getattr(claim, "atomicity", "atomic") or "atomic"),
        "is_atomic": bool(getattr(claim, "is_atomic", True)),
        "split_suggestions": list(getattr(claim, "split_suggestions", []) or []),
        "source_evidence_ids": list(getattr(claim, "source_evidence_ids", []) or []),
        "concepts": _concept_names(claim),
        "concept_assignment_status": str(
            getattr(claim, "concept_assignment_status", "review_required") or "review_required"
        ),
        # Human-readable section title (issue #359) so downstream prompts can
        # show where the claim came from without the structure artifact.
        "section_title": getattr(claim, "section_title", None),
    })
    if getattr(claim, "qualification_reason", None):
        row["reason"] = str(getattr(claim, "qualification_reason"))
    if getattr(claim, "confidence", None) is not None:
        row["confidence"] = float(
            getattr(claim, "confidence", row.get("confidence", 0.0)) or 0.0
        )


def _claim_object_row(claim: object, record=None) -> dict:
    """``record`` = the span the claim came from (tier / roles / block_id live there)."""
    source_span_ids = list(getattr(claim, "source_span_ids", []) or [])
    row = {
        "claim_id": str(getattr(claim, "claim_id", "") or ""),
        "legacy_claim_id": "",
        "span_id": str(source_span_ids[0]) if source_span_ids else "",
        "block_id": str(getattr(record, "block_id", "") or ""),
        "section_id": getattr(claim, "section_id", None),
        "text": str(getattr(claim, "text", "") or ""),
        "role_labels": (
            list(getattr(record, "role_labels", None) or [])
            or [str(getattr(claim, "claim_type", "unknown") or "unknown")]
        ),
        "claim_tier": (getattr(record, "qualification", None) or {}).get("claim_tier"),
        "claim_type_candidate": str(getattr(claim, "claim_type", "unknown") or "unknown"),
        "reason": str(getattr(claim, "qualification_reason", "") or ""),
        "confidence": float(getattr(claim, "confidence", 0.0) or 0.0),
    }
    _attach_claim_object_metadata(row, claim)
    return row


def _claim_section_index(claim_objects) -> dict[str, str]:
    return {
        str(getattr(claim, "claim_id", "") or ""): str(getattr(claim, "section_id", "") or "")
        for claim in list(getattr(claim_objects, "claims", []) or [])
        if getattr(claim, "claim_id", None)
    }


def _rendered_size(llm_input: ComponentAssemblyLLMInput, available_claims: list[dict]) -> int:
    payload = {
        "document_id": llm_input.document_id,
        "accepted_claims": llm_input.accepted_claims,
        "equations": llm_input.equations,
        "thesis_nodes": llm_input.thesis_nodes,
        "dsl_nodes": llm_input.dsl_nodes,
        "dsl_edges": llm_input.dsl_edges,
        "normalized_terms": llm_input.normalized_terms,
        "claim_centered_plan": llm_input.claim_centered_plan,
        "available_claims": available_claims,
        "available_evidence": llm_input.available_evidence,
        "available_equations": llm_input.available_equations,
        "available_dsl_nodes": llm_input.available_dsl_nodes,
        "available_dsl_edges": llm_input.available_dsl_edges,
        "available_derivation_ids": llm_input.available_derivation_ids,
        "available_derivations": llm_input.available_derivations,
    }
    return len(json.dumps(payload, ensure_ascii=False, indent=2))


def _dsl_cited_claim_ids(llm_input: ComponentAssemblyLLMInput) -> set[str]:
    cited: set[str] = set()
    for item, key in (
        *((node, "source_refs") for node in llm_input.dsl_nodes or []),
        *((edge, "evidence_refs") for edge in llm_input.dsl_edges or []),
    ):
        cited.update(str(v) for v in (item.get(key) or {}).get("claim_ids") or [])
    return cited


def _fit_input_budget(
    llm_input: ComponentAssemblyLLMInput,
    max_chars: int,
    *,
    claim_sections: dict[str, str],
) -> None:
    """Keep the rendered input under ``max_chars`` by thinning the displayed claims.

    Only ``available_claims`` is thinned (it is the bulk of the input and a
    reference list). Steps, each applied only while still over budget:
    1. drop rows already shown in ``accepted_claims`` (their IDs stay valid);
    2. drop non-atomic rows (they cannot back a component — #345);
    3. keep the claims cited by the DSL graph in the same prompt (its refs must
       stay resolvable, IK-1460) plus a section-stratified subset
       (``stratified_sampling.select_indices``) sized from the remaining budget.
    The full ``available_claims`` list is untouched (validation whitelist), and
    the cut is reported as a coverage report in ``llm_input.input_coverage``.
    """
    full = list(llm_input.available_claims or [])
    if max_chars <= 0 or not full or _rendered_size(llm_input, full) <= max_chars:
        return
    reasons: list[str] = ["max_input_chars"]
    accepted_ids = {str(c.get("claim_id") or "") for c in llm_input.accepted_claims}
    shown = [row for row in full if str(row.get("claim_id") or "") not in accepted_ids]
    if _rendered_size(llm_input, shown) > max_chars:
        shown = [row for row in shown if row.get("is_atomic", True) is not False]
    if _rendered_size(llm_input, shown) > max_chars and shown:
        cited = _dsl_cited_claim_ids(llm_input)
        pinned = [row for row in shown if str(row.get("claim_id") or "") in cited]
        rest = [row for row in shown if str(row.get("claim_id") or "") not in cited]
        base = _rendered_size(llm_input, pinned)
        per_row = max(1, (_rendered_size(llm_input, shown) - base) // max(1, len(rest)))
        keep_n = max(0, (max_chars - base) // per_row)
        while True:
            picked = select_indices(
                rest,
                range(len(rest)),
                keep_n,
                section_key_of=lambda row: claim_sections.get(str(row.get("claim_id") or ""), ""),
            ) if keep_n > 0 else []
            candidate = pinned + [rest[i] for i in picked]
            if keep_n <= 0 or _rendered_size(llm_input, candidate) <= max_chars:
                shown = candidate
                break
            keep_n = int(keep_n * 0.9)
    shown_ids = {str(row.get("claim_id") or "") for row in shown}
    omitted = [
        str(row.get("claim_id") or "")
        for row in full
        if str(row.get("claim_id") or "") not in shown_ids
        and str(row.get("claim_id") or "") not in accepted_ids
    ]
    omitted_sections: list[str] = []
    for cid in omitted:
        sec = claim_sections.get(cid, "")
        if sec not in omitted_sections:
            omitted_sections.append(sec)
    llm_input.prompt_available_claims = shown
    llm_input.input_coverage = build_coverage_report(
        population=len(full),
        processed=len(full) - len(omitted),
        reasons=reasons,
        unit="available_claim",
        details={
            "omitted_claim_ids": omitted,
            "omitted_sections": omitted_sections,
        } if omitted else None,
    )
