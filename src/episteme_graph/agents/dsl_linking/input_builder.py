"""Build LLM input for DSLLinkingAgent."""
from __future__ import annotations

from episteme_graph.agents.claim_qualification.schema import ClaimQualificationResult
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
from episteme_graph.agents.id_canonicalization import (
    canonicalize_claim_refs,
    claim_aliases_from_accepted_claims,
    legacy_claim_id_for_span,
)

from episteme_graph.agents.stratified_sampling import resolve_limit

from .schema import DSLLLMInput

#: thesis が参照しない主張の入力上限（0 = 上限なし・既定 ``DEFAULT_MAX_CLAIMS``）。
MAX_CLAIMS_ENV = "DSL_LINKING_MAX_CLAIMS"
_MAX_EQUATIONS = 24
_MAX_THESIS_NODES = 24


class DSLLinkingInputBuilder:
    def build(
        self,
        qualified_claims: ClaimQualificationResult,
        equations: EquationSemanticsResult | None = None,
        thesis: ThesisReconstructionResult | None = None,
        config: dict | None = None,
        claim_objects=None,
    ) -> DSLLLMInput:
        cfg = config or {}
        parent_children = parent_to_atomic_children(
            list(getattr(claim_objects, "claims", []) or [])
        )
        claim_selection = self._accepted_claims(
            qualified_claims,
            _max_claims(cfg),
            claim_objects=claim_objects,
            thesis=thesis,
        )
        accepted_claims = claim_selection.selected
        aliases = claim_aliases_from_accepted_claims(accepted_claims)
        return DSLLLMInput(
            document_id=qualified_claims.document_id,
            accepted_claims=accepted_claims,
            equations=self._equations(
                equations,
                int(cfg.get("max_equations", _MAX_EQUATIONS)),
                linked_equation_ids=_dsl_linked_equation_ids(
                    accepted_claims, claim_objects, thesis
                ),
            ),
            thesis_nodes=self._thesis_nodes(
                thesis,
                int(cfg.get("max_thesis_nodes", _MAX_THESIS_NODES)),
                claim_objects=claim_objects,
                claim_aliases=aliases,
                parent_children=parent_children,
            ),
            excluded_from_core=canonicalize_claim_refs(
                list(thesis.excluded_from_core if thesis else []),
                claim_objects,
                aliases,
            ),
            excluded_from_pipeline_input=claim_selection.excluded,
        )

    def compute_input_coverage(
        self,
        qualified_claims: ClaimQualificationResult,
        thesis: ThesisReconstructionResult | None = None,
        config: dict | None = None,
        claim_objects=None,
    ) -> dict:
        """入力に載せた主張の母集合・処理数（stage payload の ``coverage`` 用）。"""
        return claim_input_coverage(self._accepted_claims(
            qualified_claims, _max_claims(config), claim_objects=claim_objects, thesis=thesis,
        ))

    @staticmethod
    def _accepted_claims(
        qualified_claims: ClaimQualificationResult,
        limit: int,
        claim_objects=None,
        thesis=None,
    ):
        """主張の入力行を組む（IK-0807 / IK-0719 の dsl_linking 側）。

        claim object があるときは **claim object を母集合**にし、ID は claim object の
        ``claim_id`` 一系統に揃える。原子化された親（atomic な子を持つ親）は子に
        置き換え、親は子が無いときだけ ``atomicity`` を明示して渡す。qualified span は
        block_id・役割・tier を補う材料として突合するだけ。claim object が無い
        単独実行では従来どおり span 行を組み、``atomicity`` を span の atomic 候補から
        正直に付ける（判定できなければ ``unknown``）。
        """
        claims = list(getattr(claim_objects, "claims", []) or [])
        if claims:
            rows = _rows_from_claim_objects(qualified_claims, claims)
        else:
            rows = [_span_row(record) for record in qualified_claims.qualified_spans]
        return select_rows_keeping_thesis_refs(
            rows,
            limit,
            stage="dsl_linking",
            thesis_claim_ids=thesis_refs_in_rows(thesis, rows, claim_objects),
            headline_text=headline_text_for_selection(thesis=thesis),
        )

    @staticmethod
    def _equations(
        equations: EquationSemanticsResult | None,
        limit: int,
        linked_equation_ids=(),
    ) -> list[dict]:
        if not equations:
            return []
        # 先頭切り捨てをやめ、thesis・主張が参照する式 → 結果の式 → 残りを節単位の
        # 層化サンプリングで選ぶ（正本 ``equation_selection``・J-3）。
        records = list(equations.equations)
        selection = select_equation_indices(
            records, limit, linked_equation_ids=linked_equation_ids
        )
        result = []
        for record in (records[i] for i in selection.indices):
            loc = record.source_extraction.source_location
            sem = record.semantics
            result.append({
                "equation_id": record.equation_id,
                "block_id": loc.get("block_id", ""),
                "section_id": loc.get("section_id", ""),
                "label": record.label,
                "role": sem.equation_type,
                "secondary_roles": sem.secondary_types,
                "summary": sem.summary,
                "defined_symbols": [
                    {
                        "symbol": s.symbol,
                        "definition_status": s.definition_status,
                    }
                    for s in sem.defined_symbols
                ],
                "local_assumptions": sem.assumptions,
                "from_equations": sem.input_equation_ids,
                "confidence": sem.confidence,
            })
        return result

    @staticmethod
    def _thesis_nodes(
        thesis: ThesisReconstructionResult | None,
        limit: int,
        claim_objects=None,
        claim_aliases: dict[str, str] | None = None,
        parent_children: dict[str, list[str]] | None = None,
    ) -> list[dict]:
        if not thesis:
            return []

        def _refs(ids) -> list[str]:
            # 主張 ID は accepted_claims と同じ claim object の ``claim_id`` に揃え、
            # 原子化された親は atomic な子に展開する（IK-0807 / IK-0719）。
            canonical = canonicalize_claim_refs(
                {"claim_ids": list(ids or [])}, claim_objects, claim_aliases
            ).get("claim_ids", [])
            return expand_parent_refs(canonical, parent_children or {}, ordered=True)

        nodes = [{
            "thesis_ref": "central_thesis",
            "text": thesis.central_thesis.get("text", ""),
            "claim_ids": _refs(thesis.central_thesis.get("claim_ids", [])),
            "equation_ids": thesis.central_thesis.get("equation_ids", []),
            "evidence_block_ids": thesis.central_thesis.get("evidence_block_ids", []),
            "kind": "central_thesis",
            "confidence": thesis.central_thesis.get("confidence", thesis.confidence),
        }]
        for section, entries in (thesis.support_structure or {}).items():
            if not isinstance(entries, list):
                continue
            for idx, entry in enumerate(entries):
                nodes.append({
                    "thesis_ref": f"support:{section}:{idx}",
                    "text": entry.get("text", ""),
                    "claim_ids": _refs(entry.get("claim_ids", [])),
                    "equation_ids": entry.get("equation_ids", []),
                    "kind": section,
                    "support_type": entry.get("support_type"),
                    "confidence": entry.get("confidence", 0.0),
                })
                if len(nodes) >= limit:
                    return nodes
        return nodes[:limit]


def _max_claims(config: dict | None) -> int:
    return resolve_limit(config, "max_claims", MAX_CLAIMS_ENV, default=DEFAULT_MAX_CLAIMS)


def _dsl_linked_equation_ids(accepted_claims, claim_objects, thesis) -> set[str]:
    """thesis（中心命題・支持構造）と入力に載る主張が参照する式 ID。"""
    linked = linked_equation_ids_from_claims(
        (row.get("claim_id") for row in accepted_claims or []), claim_objects
    )
    if thesis is not None:
        for eid in (thesis.central_thesis or {}).get("equation_ids", []) or []:
            if eid:
                linked.add(str(eid))
        for entries in (thesis.support_structure or {}).values():
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if isinstance(entry, dict):
                    for eid in entry.get("equation_ids", []) or []:
                        if eid:
                            linked.add(str(eid))
    return linked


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
    source_span_ids = list(getattr(claim, "source_span_ids", []) or [])
    qualification = dict(getattr(record, "qualification", None) or {}) if record is not None else {}
    row = {
        "claim_id": str(getattr(claim, "claim_id", "") or ""),
        "legacy_claim_id": legacy_claim_id_for_span(record) if record is not None else "",
        "span_id": str(source_span_ids[0]) if source_span_ids else "",
        "block_id": str(getattr(record, "block_id", "") or "") if record is not None else "",
        "section_id": getattr(claim, "section_id", None),
        "text": str(getattr(claim, "text", "") or ""),
        "role_labels": (
            list(getattr(record, "role_labels", None) or [])
            if record is not None
            else [str(getattr(claim, "claim_type", "unknown") or "unknown")]
        ),
        "claim_tier": qualification.get("claim_tier"),
        "claim_type_candidate": str(getattr(claim, "claim_type", "unknown") or "unknown"),
        "reason": str(getattr(claim, "qualification_reason", "") or getattr(record, "reason", "") or ""),
        "confidence": float(getattr(claim, "confidence", 0.0) or 0.0),
    }
    _attach_claim_object_metadata(row, claim)
    parent_id = str(getattr(claim, "parent_claim_id", "") or "")
    if parent_id:
        row["parent_claim_id"] = parent_id
    return row


# ---------------------------------------------------------------------------
# accepted_claims の母集合（IK-0807）
# ---------------------------------------------------------------------------


def _rows_from_claim_objects(qualified_claims: ClaimQualificationResult, claims: list) -> list[dict]:
    records = list(qualified_claims.qualified_spans or [])
    parent_children = parent_to_atomic_children(claims)
    by_id = {str(getattr(c, "claim_id", "") or ""): c for c in claims}
    matched: dict[str, object] = {}

    def _record_for(claim) -> object | None:
        cid = str(getattr(claim, "claim_id", "") or "")
        if cid in matched:
            return matched[cid]
        parent_id = str(getattr(claim, "parent_claim_id", "") or "")
        parent_record = None
        if parent_id and parent_id in by_id and parent_id != cid:
            parent_record = match_span_record(by_id[parent_id], records)
        record = match_span_record(claim, records, parent_record)
        matched[cid] = record
        return record

    rows: list[dict] = []
    used_records: set[int] = set()
    for claim in claims:
        cid = str(getattr(claim, "claim_id", "") or "")
        if not cid:
            continue
        record = _record_for(claim)
        if record is not None:
            used_records.add(id(record))
        # 原子化された親は子に置き換える（子が無いときだけ親を明示付きで渡す）。
        if parent_children.get(cid):
            continue
        # atomic な子を持たない親は親だけを渡す。非 atomic な子（機械分割の断片を含む
        # review suggestion）は親と同じ文の重複で、親の split_suggestions に残っている。
        parent_id = str(getattr(claim, "parent_claim_id", "") or "")
        if (
            parent_id in by_id
            and parent_id != cid
            and claim_is_non_atomic(claim)
            and not parent_children.get(parent_id)
        ):
            continue
        rows.append(_claim_object_row(claim, record))
    # claim object に対応の無い採択 span（旧 artifact など）は落とさず、
    # atomic 判定ができないことを明示して渡す（P4）。
    for record in records:
        if id(record) in used_records:
            continue
        row = _span_row(record)
        row["atomicity"] = "unknown"
        row["is_atomic"] = False
        rows.append(row)
    return rows


def _span_row(record) -> dict:
    candidates = [c for c in getattr(record, "atomic_claims", None) or [] if isinstance(c, dict)]
    accepted_atomic = [
        c for c in candidates
        if str(c.get("atomicity") or "") == "atomic" and str(c.get("status") or "") == "accepted"
    ]
    if len(candidates) == 1 and len(accepted_atomic) == 1:
        atomicity = "atomic"
    elif candidates:
        atomicity = "composite"
    else:
        atomicity = "unknown"
    return {
        "claim_id": legacy_claim_id_for_span(record),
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
        "atomicity": atomicity,
        "is_atomic": atomicity == "atomic",
    }
