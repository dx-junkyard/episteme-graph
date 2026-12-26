"""Tests for ComponentGranularityAnalyzer Step 1 behavior."""
from episteme_graph.agents.component_assembly.granularity_analyzer import ComponentGranularityAnalyzer
from episteme_graph.agents.component_assembly.schema import (
    COMPONENTS_VERSION,
    ComponentAssemblyResult,
    ComponentRecord,
)


ANALYZER = ComponentGranularityAnalyzer()


def _component(**kwargs):
    defaults = dict(
        component_id="comp_1",
        component_type="RelationComponent",
        label="linearized bias relation",
        summary="Reusable relation component.",
        inputs=[{"name": "input"}],
        outputs=[{"name": "output"}],
        preconditions=[],
        cautions=[],
        dependencies=[],
        evidence_refs={
            "claim_ids": ["claim_1"],
            "equation_ids": ["eq_1"],
            "thesis_refs": [],
            "dsl_refs": {"node_ids": [], "edge_ids": []},
        },
        reason="source backed",
        confidence=0.8,
        review_notes=[],
        responsibility_type="equation_system",
        primary_operation="linearize",
        internal_flow=[{"from": "eq_0", "relation": "linearize", "to": "eq_1"}],
    )
    defaults.update(kwargs)
    return ComponentRecord(**defaults)


def _result(components):
    return ComponentAssemblyResult(
        "doc",
        COMPONENTS_VERSION,
        None,
        components,
        [],
        [],
        0.8,
    )


def test_analyzer_annotates_without_changing_component_count():
    components = [
        _component(
            component_id="comp_big",
            evidence_refs={
                "claim_ids": ["claim_1"],
                "equation_ids": [f"eq_{i}" for i in range(10)],
                "thesis_refs": [],
                "dsl_refs": {"node_ids": [], "edge_ids": []},
            },
            linked_equation_ids=[f"eq_{i}" for i in range(10)],
        )
    ]
    result = _result(components)

    analyzed = ANALYZER.analyze(result)

    assert len(analyzed.components) == 1
    component = analyzed.components[0]
    assert component.component_id == "comp_big"
    assert component.component_quality["granularity_status"] == "too_coarse"
    assert component.split_recommendation["required"] is True
    assert component.split_recommendation["suggested_components"]
    assert analyzed.diagnostics["component_granularity"]["component_quality"][0]["component_id"] == "comp_big"


def test_analyzer_detects_mixed_responsibility_with_canonical_aliases():
    # Domain-neutral (#395/#396): mixed responsibilities are detected from the
    # generic operation families of the component's own operations, not from
    # paper-specific summary text. Here a "construct model" + "derive" component
    # mixes model construction and derivation.
    component = _component(
        label="Model construction and derived consequence",
        summary="Constructs a model and derives a consequence.",
        responsibility_type="final_constraint",
        primary_operation="construct model",
        secondary_operations=["derive consequence"],
        internal_flow=[{"from": "eq_0", "relation": "derive", "to": "eq_1"}],
    )

    analyzed = ANALYZER.analyze(_result([component]))

    quality = analyzed.components[0].component_quality
    assert analyzed.components[0].responsibility_type == "constraint"
    assert quality["granularity_status"] == "mixed_responsibility"
    assert quality["split_required"] is True
    detected = {item["responsibility_type"] for item in quality["suggested_split"]}
    # Generic families map to >= 2 distinct responsibilities (constraint from the
    # declared responsibility_type, plus model/derivation from the operations).
    assert "constraint" in detected
    assert len(detected) >= 2


def test_suggested_split_routes_equations_by_role_not_round_robin():
    # #421 regression: a coarse component that mixes a definition responsibility
    # and a constraint responsibility must route its equations to the suggested
    # child whose responsibility matches the equation ROLE — the definition
    # equation to the definition child, the constraint equation to the constraint
    # child — never round-robin (which could drop a definition equation into the
    # constraint child).
    component = _component(
        component_id="comp_roles",
        responsibility_type="definition",
        primary_operation="define relation",
        secondary_operations=["evaluate condition"],
        evidence_refs={
            "claim_ids": ["claim_1"],
            "equation_ids": ["eq_def", "eq_con"],
            "thesis_refs": [],
            "dsl_refs": {"node_ids": [], "edge_ids": []},
        },
        definition_equation_ids=["eq_def"],
        constraint_equation_ids=["eq_con"],
        internal_flow=[
            {"from": "eq_def", "relation": "define", "to": "eq_con"},
        ],
    )

    analyzed = ANALYZER.analyze(_result([component]))
    quality = analyzed.components[0].component_quality
    assert quality["split_required"] is True

    suggested = {s["responsibility_type"]: s for s in quality["suggested_split"]}
    assert "definition" in suggested and "constraint" in suggested
    assert suggested["definition"]["linked_equation_ids"] == ["eq_def"]
    assert suggested["constraint"]["linked_equation_ids"] == ["eq_con"]
    # The definition equation never leaks into the constraint child.
    assert "eq_def" not in suggested["constraint"]["linked_equation_ids"]
    # Children never share an equation.
    seen: set[str] = set()
    for child in quality["suggested_split"]:
        eqs = set(child.get("linked_equation_ids") or [])
        assert not (eqs & seen)
        seen |= eqs


def test_teaching_takeaway_is_not_a_step1_split_reason():
    component = _component(
        component_id="comp_teaching",
        review_status="source_backed",
        teaching_takeaway=(
            "This sentence is deliberately long, multi-clause, and pedagogical, "
            "but the Step 1 analyzer must not use teaching granularity."
        ),
    )

    analyzed = ANALYZER.analyze(_result([component]))

    quality = analyzed.components[0].component_quality
    assert quality["granularity_status"] == "good"
    assert quality["split_required"] is False
    assert not any("teaching" in reason for reason in quality["split_reasons"])


def test_application_child_does_not_take_the_constraint_or_result_equations():
    """IK-1500: 責務名の順で先頭になる application が、他の責務の式を全部取っていた。"""
    component = _component(
        component_id="comp_app",
        responsibility_type="application",
        primary_operation="diagnose",
        secondary_operations=["evaluate condition"],
        evidence_refs={
            "claim_ids": ["claim_1"], "equation_ids": ["eq_con", "eq_other"],
            "thesis_refs": [], "dsl_refs": {"node_ids": [], "edge_ids": []},
        },
        constraint_equation_ids=["eq_con"],
        internal_flow=[{"from": "eq_other", "relation": "define", "to": "eq_con"}],
    )
    quality = ANALYZER.analyze(_result([component])).components[0].component_quality
    suggested = {s["responsibility_type"]: s for s in quality["suggested_split"]}
    assert {"application", "constraint"} <= set(suggested)
    assert suggested["constraint"]["linked_equation_ids"] == ["eq_con"]
    assert "eq_con" not in suggested["application"]["linked_equation_ids"]


def test_routing_hint_follows_the_equation_role_before_the_analyzer_candidate():
    """IK-1500: 低確度の式でも、役割に合う子が 1 つなら analyzer の候補より先にそれを示す。"""
    import json

    from episteme_graph.agents.component_assembly.component_refiner import _redistribute_links

    seen: list[dict] = []

    class _Client:
        def generate(self, messages):
            seen.append(json.loads(messages[-1]["content"]))
            return "{}"

    component = _component(evidence_refs={"claim_ids": [], "equation_ids": ["eq_def", "eq_res"]})
    suggested = [
        {"responsibility_type": "application", "linked_equation_ids": ["eq_def", "eq_res"]},
        {"responsibility_type": "definition", "linked_equation_ids": []},
    ]
    index = {
        "eq_def": {"role": "definition", "confidence": 0.1},
        "eq_res": {"role": "result", "confidence": 0.1},
    }
    _redistribute_links(component, suggested, index, {}, llm_client=_Client())
    hints = {a["artifact_id"]: a["suggested_responsibility"] for a in seen[0]["artifacts_to_route"]}
    # 役割だけでは責務が決まらない result は analyzer の候補のまま。
    assert hints == {"eq_def": "definition", "eq_res": "application"}
