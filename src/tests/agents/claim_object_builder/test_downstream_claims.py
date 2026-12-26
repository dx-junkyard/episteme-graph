"""後段の入力で主張の ID 空間と上限が揃うこと（IK-1460 / IK-1461 / IK-1462）。"""
from episteme_graph.agents.claim_object_builder.builder import ClaimObjectBuilder
from episteme_graph.agents.claim_qualification.schema import (
    ClaimQualificationResult,
    QualifiedSpanRecord,
)
from episteme_graph.agents.component_assembly.input_builder import ComponentAssemblyInputBuilder
from episteme_graph.agents.dsl_linking.input_builder import DSLLinkingInputBuilder
from episteme_graph.agents.dsl_linking.schema import DSL_VERSION, DSLLinkingResult, DSLNode
from episteme_graph.agents.thesis_reconstruction.schema import (
    THESIS_VERSION,
    ThesisReconstructionResult,
)

BUILDERS = (DSLLinkingInputBuilder(), ComponentAssemblyInputBuilder())

# 名詞の並列を機械分割が文の断片に切っていた形（seq 23754 / 23786 と同じ構文）。
NOUN_COORDINATION = (
    "As noted above, a sample with smooth surface texture and mass around the "
    "average that rests on the plate has unit response."
)
CONDITIONAL = (
    "If such trials were to turn out well and moreover produced a second "
    "sample, one would be able to assign a tighter bound."
)
# 判定の無い span では機械分割が review suggestion として残る形。
TWO_CLAUSES = "The method derives the relation and the analysis shows the bound."


def _span(i, text, *, atomic=(), section="sec_1", tier="paper_supporting", edits=None):
    return QualifiedSpanRecord(
        span_id=f"span_{i}", block_id=f"b{i}", section_id=section, text=text,
        role_labels=["result"],
        qualification={"status": "accepted", "claim_tier": tier,
                       "claim_type_candidate": "result", "granularity": "good"},
        edit_suggestions=dict(edits or {}), reason="r", confidence=0.8,
        atomic_claims=[
            {"text": t, "atomicity": "atomic", "status": "accepted"} for t in atomic
        ],
    )


def _qualified(spans):
    return ClaimQualificationResult("doc", None, list(spans), [], [], {})


def _thesis(central, **support):
    return ThesisReconstructionResult(
        document_id="doc", thesis_version=THESIS_VERSION, cartridge_id=None,
        central_thesis={"text": "t", "claim_ids": list(central), "equation_ids": [],
                        "evidence_block_ids": [], "reason": "", "confidence": 0.9},
        alternative_theses=[],
        support_structure={
            k: [{"text": k, "claim_ids": list(v), "equation_ids": []}] for k, v in support.items()
        },
        excluded_from_core=[], thesis_graph_hints=[], review_notes=[], confidence=0.9,
    )


def _build_claims(spans):
    return ClaimObjectBuilder().build("doc", spans)


def test_thesis_parent_refs_resolve_inside_accepted_claims_even_over_limit():
    spans = [
        _span(i, f"Core item {i}.", atomic=[f"Core {i} holds.", f"Core {i} scales."], tier="paper_core")
        for i in range(6)
    ] + [
        _span(9, "Late pair.", atomic=["Late first.", "Late second."],
              section="sec_9", tier="background"),
    ]
    objs = _build_claims(spans)
    thesis = _thesis(["claim_span_0"], diagnostic_consequences=["claim_span_9"])
    for builder in BUILDERS:
        out = builder.build(_qualified(spans), thesis=thesis, claim_objects=objs,
                            config={"max_claims": 3})
        ids = [c["claim_id"] for c in out.accepted_claims]
        assert len(ids) == len(set(ids)) == 4 + 3
        assert [n["claim_ids"] for n in out.thesis_nodes] == [
            ["claim_span_0_sub01", "claim_span_0_sub02"],
            ["claim_span_9_sub01", "claim_span_9_sub02"],
        ]
        assert {x for n in out.thesis_nodes for x in n["claim_ids"]} <= set(ids)


def test_component_child_rows_carry_the_span_tier_and_block():
    spans = [_span(1, "Pair.", atomic=["First holds.", "Second holds."], tier="paper_core")]
    out = ComponentAssemblyInputBuilder().build(_qualified(spans), claim_objects=_build_claims(spans))
    assert [(c["claim_tier"], c["block_id"]) for c in out.accepted_claims] == [("paper_core", "b1")] * 2


def test_non_atomic_thesis_ref_is_not_offered_as_a_citable_id_to_components():
    spans = [_span(1, TWO_CLAUSES), _span(2, "The bound holds.")]
    out = ComponentAssemblyInputBuilder().build(
        _qualified(spans), thesis=_thesis(["claim_span_1", "claim_span_2"]),
        claim_objects=_build_claims(spans),
    )
    node = out.thesis_nodes[0]
    assert node["claim_ids"] == ["claim_span_2"]
    assert node["non_atomic_claim_ids"] == ["claim_span_1"]


def test_limit_comes_from_env_and_is_stratified_and_reported(monkeypatch):
    spans = [_span(i, f"Result {i} holds.", tier="paper_core") for i in range(60)]
    spans.append(_span(99, "Limit case.", section="sec_9", tier="background"))
    for builder, env in zip(BUILDERS, ("DSL_LINKING_MAX_CLAIMS", "COMPONENT_ASSEMBLY_MAX_CLAIMS")):
        monkeypatch.delenv(env, raising=False)
        assert len(builder.build(_qualified(spans)).accepted_claims) == 48
        monkeypatch.setenv(env, "5")
        rows = builder.build(_qualified(spans)).accepted_claims
        assert len(rows) == 5 and "sec_9" in {r["section_id"] for r in rows}
        facts = builder.compute_input_coverage(_qualified(spans))
        assert (facts["population"], facts["processed"]) == (61, 5)
        assert facts["reasons"] == ["max_claims"]
        assert facts["details"]["unprocessed_sections"] == ["sec_1"]
        monkeypatch.setenv(env, "0")
        assert len(builder.build(_qualified(spans)).accepted_claims) == 61
        assert builder.compute_input_coverage(_qualified(spans))["reasons"] == []


def test_dsl_cited_claims_stay_displayed_under_the_component_budget():
    spans = [
        _span(i, f"Statement {i} " + "about the analysis result " * 6, section=f"sec_{i % 5}")
        for i in range(300)
    ]
    objs = _build_claims(spans)
    cited = [f"claim_span_{i}" for i in (120, 240, 299)]
    dsl = DSLLinkingResult(
        document_id="doc", dsl_version=DSL_VERSION, edges=[], graph_hints=[], review_notes=[],
        confidence=0.8,
        nodes=[DSLNode(node_id="n1", node_type="Result", node_value="v", source_kind="claim",
                       source_refs={"claim_ids": cited, "equation_ids": [], "thesis_refs": []},
                       reason="", confidence=0.8)],
    )
    out = ComponentAssemblyInputBuilder().build(
        _qualified(spans), dsl=dsl, claim_objects=objs,
        config={"max_claims": 5, "max_input_chars": 60_000},
    )
    shown = {c["claim_id"] for c in out.accepted_claims + out.prompt_available_claims}
    assert set(cited) <= shown and len(shown) < 300


def test_deterministic_split_children_are_not_dsl_input_rows():
    spans = [_span(1, TWO_CLAUSES)]
    objs = _build_claims(spans)
    children = [c for c in objs.claims if c.parent_claim_id]
    assert children and all(
        not c.is_atomic and c.support_status == "review_required" for c in children
    )
    rows = DSLLinkingInputBuilder().build(_qualified(spans), claim_objects=objs).accepted_claims
    assert [r["claim_id"] for r in rows] == ["claim_span_1"]
    assert rows[0]["is_atomic"] is False
    assert [s["claim_id"] for s in rows[0]["split_suggestions"]] == [c.claim_id for c in children]


def test_explicit_single_proposition_verdict_is_not_overruled_by_the_heuristic():
    for text in (NOUN_COORDINATION, CONDITIONAL):
        claims = _build_claims([_span(1, text, edits={"should_split": False})]).claims
        assert [(c.claim_id, c.atomicity, c.text) for c in claims] == [("claim_span_1", "atomic", text)]


def test_heuristic_still_guards_without_verdict_or_with_two_sentences():
    no_verdict = _build_claims([_span(1, TWO_CLAUSES)]).claims
    assert not any(c.is_atomic for c in no_verdict)
    two = "The first bound holds for photons. The second bound holds for electrons."
    claims = _build_claims([_span(1, two, edits={"should_split": False})]).claims
    assert not any(c.is_atomic for c in claims)
