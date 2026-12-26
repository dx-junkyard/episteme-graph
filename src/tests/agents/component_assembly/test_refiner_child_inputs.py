"""IK-1476〜IK-1479: 導出 ID の一意性・概念名の保持・分割した子の入出力と依存・振り分けの材料。"""
from __future__ import annotations

import json
from types import SimpleNamespace

from episteme_graph.agents.component_assembly.component_refiner import (
    ComponentRefiner,
    _chain_siblings,
    _claim_index,
    _equation_index,
    _suggested_io,
)
from episteme_graph.agents.component_assembly.enrichment import enrich_component_assembly
from episteme_graph.agents.component_assembly.input_builder import ComponentAssemblyInputBuilder
from episteme_graph.agents.component_assembly.prompt import ComponentAssemblyPromptFactory
from episteme_graph.agents.component_assembly.schema import (
    COMPONENTS_VERSION,
    ComponentAssemblyResult,
)
from episteme_graph.agents.derivation_chain.schema import (
    DerivationChainRecord,
    DerivationStep,
)
from tests.agents.component_assembly.test_enrichment import _component as _enrich_component
from tests.agents.component_assembly.test_enrichment import _llm_input
from tests.agents.component_assembly.test_input_material_limits import QUALIFIED, _eqs
from tests.agents.component_assembly.test_refiner_radar_w1_regressions import _component

BUILDER = ComponentAssemblyInputBuilder()


def _chain(derivation_id, steps, chain_type="equation_chain"):
    return DerivationChainRecord(derivation_id, "doc", [], steps, chain_type=chain_type)


def _step(step_id, inputs, operation, outputs, **kwargs):
    return DerivationStep(step_id, inputs, operation, outputs, **kwargs)


def _derivations(*chains):
    return SimpleNamespace(chains=list(chains))


# --- IK-1476 -----------------------------------------------------------------

def test_available_derivation_ids_are_unique_chain_ids():
    ids = BUILDER._available_derivation_ids(_derivations(
        _chain("derivation_a", [_step("step_001", ["eq_1"], "define", ["eq_2"])]),
        _chain("derivation_b", [_step("step_001", ["eq_2"], "derive_result", ["eq_3"])]),
        _chain("derivation_b", []),
    ))
    assert ids == ["derivation_a", "derivation_b"]


# --- IK-1477 -----------------------------------------------------------------

def test_concepts_named_by_the_llm_survive_enrichment():
    component = _enrich_component("comp_a", support_distance=0, linked_claim_ids=["claim_1"])
    component.concepts = ["deformed dispersion relation", "Skewness", "b_1"]
    component.prerequisite_concepts = ["effective field theory"]
    result = ComponentAssemblyResult("doc", COMPONENTS_VERSION, None, [component], [], [], 0.8)
    for _ in range(2):  # 修復の後にもう一度通るので、繰り返しても増えない
        result = enrich_component_assembly(result, _llm_input())
    out = result.components[0]
    # 決定論で拾った名前が先・記号は従来どおり概念にしない。
    assert out.concepts == ["Skewness", "Kurtosis", "deformed dispersion relation"]
    assert out.prerequisite_concepts == ["effective field theory"]


# --- IK-1478 -----------------------------------------------------------------

def _refine(component, *chains):
    result = ComponentAssemblyResult("doc", COMPONENTS_VERSION, None, [component], [], [], 0.8)
    return ComponentRefiner().refine(result, None, _derivations(*chains)).components


SYSTEM = _chain(
    "system_derivation_0001",
    [_step("sys_1_step_1", [f"eq_{i}" for i in range(70)], "apply_constraint", ["eq_90"],
           eliminated_symbols=["A"])],
    chain_type="system_level",
)
LOCAL = _chain("derivation_a", [
    _step("step_001", ["eq_2"], "derive_result", ["eq_3"]),
    _step("step_002", ["eq_1"], "define", ["eq_2"]),
])


def test_system_level_step_does_not_reach_a_component_by_sharing_an_equation():
    children = _refine(_component("comp_1", linked_equation_ids=["eq_1", "eq_2", "eq_3"]), LOCAL, SYSTEM)
    assert len(children) == 2
    assert {e for c in children for e in c.linked_equation_ids} == {"eq_1", "eq_2", "eq_3"}


def test_system_level_step_is_used_when_the_component_names_it():
    children = _refine(
        _component("comp_1", linked_equation_ids=["eq_1"],
                   linked_derivation_ids=["system_derivation_0001"]),
        LOCAL, SYSTEM,
    )
    assert "eq_69" in {e for c in children for e in c.linked_equation_ids}


def test_sibling_dependency_follows_the_equations_not_the_listing_order():
    derive, define = _refine(
        _component("comp_1", linked_equation_ids=["eq_1", "eq_2", "eq_3"]), LOCAL
    )
    assert derive.output_equation_ids == ["eq_3"]
    assert derive.dependencies[0]["component_refs"] == [define.component_id]
    assert define.dependencies == []


def test_suggested_children_use_from_equations_only_for_direction():
    first = _component("c__r1", linked_equation_ids=["eq_2"], output_equation_ids=["eq_2"])
    second = _component("c__r2", linked_equation_ids=["eq_1"], input_equation_ids=["eq_1"])
    _chain_siblings([first, second], {"eq_2": {"from_equations": ["eq_1"]}}, "r", io_from_steps=False)
    assert first.dependencies[0]["component_refs"] == ["c__r2"] and not second.dependencies
    # つながりが分からなければ従来の並び順。
    third, fourth = _component("d__r1"), _component("d__r2")
    _chain_siblings([third, fourth], {}, "r", io_from_steps=False)
    assert fourth.dependencies[0]["component_refs"] == ["d__r1"]


def test_suggested_child_does_not_list_the_same_equation_as_input_and_output():
    parent, spec = _component("comp_1"), {"name": "X"}
    assert "equation_ids" not in _suggested_io("input", spec, ["eq_1"], parent)[0]
    assert _suggested_io("output", spec, ["eq_1"], parent)[0]["equation_ids"] == ["eq_1"]
    assert _suggested_io("input", spec, ["eq_1", "eq_2"], parent)[0]["equation_ids"] == ["eq_1"]
    assert _suggested_io("output", spec, ["eq_1", "eq_2"], parent)[0]["equation_ids"] == ["eq_2"]


# --- IK-1479 -----------------------------------------------------------------

def test_routing_reads_whole_claims_and_all_equation_summaries():
    text = "The absence of a positive correlation " + "is shown by the intervals " * 12 + "here."
    claim = SimpleNamespace(
        claim_id="claim_1", claim_type="result", text=text, source_evidence_ids=[],
        equation_ids=[], support_status="source_backed",
        review_status="teacher_review_required", confidence=0.85, section_id="sec_1",
    )
    llm_input = BUILDER.build(
        QUALIFIED, equations=_eqs(40), claim_objects=SimpleNamespace(claims=[claim])
    )
    info = _claim_index(llm_input)["claim_1"]
    assert (info["text"], info["confidence"]) == (text, 0.85)
    assert len(llm_input.equations) == 24
    index = _equation_index(llm_input)
    assert len(index) == 40 and all(eq.get("summary") for eq in index.values())
    # ID 一覧の本文は上限のまま・切ったことが分かる。全文の表は prompt に載らない。
    listed = llm_input.available_claims[0]["text"]
    assert len(listed) <= 200 and listed.endswith("…")
    prompt = json.dumps(ComponentAssemblyPromptFactory().build_messages(llm_input), ensure_ascii=False)
    assert "routing_claims" not in prompt and "routing_equations" not in prompt
