"""component_assembly の式・DSL の上限が先頭切り捨てにならず、報告されること（IK-1469）。"""
from episteme_graph.agents.claim_qualification.schema import ClaimQualificationResult
from episteme_graph.agents.component_assembly.agent import ComponentAssemblyAgent
from episteme_graph.agents.component_assembly.input_builder import ComponentAssemblyInputBuilder
from episteme_graph.agents.dsl_linking.schema import (
    DSL_VERSION,
    DSLEdge,
    DSLLinkingResult,
    DSLNode,
)
from episteme_graph.agents.equation_semantics.schema import EquationSemanticsResult

from tests.agents.component_assembly.test_input_builder import _equations

BUILDER = ComponentAssemblyInputBuilder()
QUALIFIED = ClaimQualificationResult("doc", None, [], [], [], {})


def _eqs(n, section_of=lambda i: f"sec_{i // 10}"):
    records = []
    for i in range(n):
        record = _equations().equations[0]
        record.equation_id = f"eq_{i}"
        record.source_extraction.source_location["section_id"] = section_of(i)
        records.append(record)
    return EquationSemanticsResult("doc", None, [], records)


def _dsl(n_nodes, edges, refs=lambda i: {}):
    return DSLLinkingResult(
        "doc", DSL_VERSION,
        [DSLNode(f"n{i}", "Relation", f"v{i}", "equation", refs(i), "r", 0.9) for i in range(n_nodes)],
        [DSLEdge(f"e{k}", f"n{a}", f"n{b}", "REQUIRES", "needs", "+", {}, "r", 0.9)
         for k, (a, b) in enumerate(edges)],
        [], [], 0.8,
    )


def test_equations_over_limit_keep_referenced_ones_and_every_section():
    dsl = _dsl(1, [], refs=lambda i: {"equation_ids": ["eq_39"]})
    out = BUILDER.build(QUALIFIED, equations=_eqs(40), dsl=dsl)
    ids = [e["equation_id"] for e in out.equations]
    assert len(ids) == 24 and "eq_39" in ids
    assert {e["section_id"] for e in out.equations} == {f"sec_{i}" for i in range(4)}
    # ID の許可リストは全件のまま。
    assert len(out.available_equations) == 40
    report = out.material_coverage["equations"]
    assert (report["population"], report["processed"], report["reasons"]) == (40, 24, ["max_equations"])


def test_equations_cited_by_dsl_are_all_shown_even_over_the_limit():
    """seq 22418 では中心命題・DSL が指す式の大半が、先頭 24 件の外にあった。"""
    dsl = _dsl(1, [], refs=lambda i: {"equation_ids": [f"eq_{k}" for k in range(30, 40)]})
    out = BUILDER.build(QUALIFIED, equations=_eqs(40), dsl=dsl, config={"max_equations": 4})
    assert [e["equation_id"] for e in out.equations] == [f"eq_{k}" for k in range(30, 40)]


def test_selected_edges_keep_both_endpoints_over_the_node_limit():
    dsl = _dsl(12, [(0, 11), (3, 10)])
    out = BUILDER.build(QUALIFIED, dsl=dsl, config={"max_dsl_nodes": 2})
    shown = {n["node_id"] for n in out.dsl_nodes}
    assert {"n0", "n11", "n3", "n10"} <= shown and len(shown) == 6
    assert set(out.material_coverage) == {"dsl_nodes"}


def test_dsl_items_are_stratified_by_the_section_of_their_refs():
    eqs = _eqs(20, section_of=lambda i: "sec_a" if i < 18 else "sec_b")
    dsl = _dsl(20, [], refs=lambda i: {"equation_ids": [f"eq_{i}"]})
    out = BUILDER.build(QUALIFIED, equations=eqs, dsl=dsl, config={"max_dsl_nodes": 4})
    ids = [n["node_id"] for n in out.dsl_nodes]
    assert len(ids) == 4 and set(ids) & {"n18", "n19"}


def test_limits_come_from_env_and_zero_means_unlimited(monkeypatch):
    dsl = _dsl(80, [(i, i + 1) for i in range(79)])
    monkeypatch.setenv("COMPONENT_ASSEMBLY_MAX_EQUATIONS", "3")
    monkeypatch.setenv("COMPONENT_ASSEMBLY_MAX_DSL_EDGES", "2")
    monkeypatch.setenv("COMPONENT_ASSEMBLY_MAX_DSL_NODES", "1")
    out = BUILDER.build(QUALIFIED, equations=_eqs(40), dsl=dsl)
    assert (len(out.equations), len(out.dsl_edges)) == (3, 2)
    for name in ("EQUATIONS", "DSL_EDGES", "DSL_NODES"):
        monkeypatch.setenv(f"COMPONENT_ASSEMBLY_MAX_{name}", "0")
    out = BUILDER.build(QUALIFIED, equations=_eqs(40), dsl=dsl)
    assert (len(out.equations), len(out.dsl_edges), len(out.dsl_nodes)) == (40, 79, 80)
    assert out.material_coverage == {}


def test_stage_coverage_covers_materials_only_when_they_are_given():
    assert BUILDER.compute_input_coverage(QUALIFIED)["unit"] == "claims"
    facts = BUILDER.compute_input_coverage(QUALIFIED, equations=_eqs(40), dsl=_dsl(2, []))
    assert (facts["population"], facts["processed"]) == (42, 26)
    assert facts["reasons"] == ["max_equations"] and facts["unit"] == "context_items"
    assert set(facts["details"]["materials"]) == {"equations", "dsl_nodes"}


def test_agent_reports_what_was_not_shown():
    class _Fails:
        def generate(self, *args, **kwargs):
            raise RuntimeError("no llm")

    agent = ComponentAssemblyAgent()
    agent._llm_client = _Fails()
    result = agent.run(QUALIFIED, equations=_eqs(40), dsl=_dsl(1, []))
    assert "equations" in str(result.to_dict().get("diagnostics", {}).get(
        "component_assembly_material_coverage"))


# --- IK-1498: ID だけの行・導出の中身・空の available_claims ---------------------


def _chains():
    from types import SimpleNamespace as NS
    step = NS(input_equation_ids=["eq_0", "eq_1"], output_equation_ids=["eq_2"],
              input_claim_ids=[], output_claim_ids=[], operation="substitute")
    return NS(chains=[
        NS(derivation_id="derivation_eq_2", chain_type="equation_chain", steps=[step]),
        NS(derivation_id="derivation_claim_s1", chain_type="claim_chain", steps=[
            NS(input_equation_ids=[], output_equation_ids=[], operation="infer",
               input_claim_ids=[a], output_claim_ids=[b]) for a, b in (("c1", "c2"), ("c2", "c3"))
        ]),
        NS(derivation_id="derivation_empty", chain_type="claim_chain", steps=[]),
    ])


def test_equations_outside_the_detailed_list_say_what_they_are():
    out = BUILDER.build(QUALIFIED, equations=_eqs(40))
    detailed = {e["equation_id"] for e in out.equations}
    for row in out.available_equations:
        assert ("latex_head" in row or "summary" in row) is (row["equation_id"] not in detailed)


def test_derivations_are_shown_with_inputs_outputs_and_operation():
    from episteme_graph.agents.component_assembly.prompt import ComponentAssemblyPromptFactory

    out = BUILDER.build(QUALIFIED, equations=_eqs(3), derivations=_chains())
    # 指せる ID の一覧は全件のまま、中身のある chain だけ内容を添える。
    assert out.available_derivation_ids == [
        "derivation_eq_2", "derivation_claim_s1", "derivation_empty"]
    assert out.available_derivations == [{
        "derivation_id": "derivation_eq_2", "chain_type": "equation_chain",
        "steps": ["eq_0, eq_1 -> eq_2 (substitute)"],
    }, {
        # 主張の並びは 1 行にまとめる（同じ ID を入力と出力に 2 度書かない）。
        "derivation_id": "derivation_claim_s1", "chain_type": "claim_chain",
        "steps": ["c1 -> c2 -> c3"],
    }]
    content = ComponentAssemblyPromptFactory().build_messages(out)[-1]["content"]
    assert "eq_0, eq_1 -> eq_2 (substitute)" in content


def test_emptied_available_claims_points_to_accepted_claims():
    from episteme_graph.agents.component_assembly.prompt import ComponentAssemblyPromptFactory

    out = BUILDER.build(QUALIFIED, equations=_eqs(1))
    out.available_claims = [{"claim_id": "c1", "text": "t"}]
    out.prompt_available_claims = []
    content = ComponentAssemblyPromptFactory().build_messages(out)[-1]["content"]
    assert '"available_claims":' not in content
    assert "The citable claims are the rows of accepted_claims" in content
