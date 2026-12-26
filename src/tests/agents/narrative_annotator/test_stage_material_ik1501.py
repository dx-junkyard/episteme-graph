"""IK-1501 / IK-1502: 段の材料が空・同じにならず、読む順に逆らう辺が分かること。"""
from __future__ import annotations

from types import SimpleNamespace

from episteme_graph.agents.component_graph.schema import ComponentGraphEdge
from episteme_graph.agents.narrative_annotator.input_builder import (
    NarrativeInputBuilder,
    prompt_edges,
    prompt_nodes,
)
from episteme_graph.agents.narrative_annotator.prompt import NarrativePromptFactory
from tests.agents.narrative_annotator.test_readable_material_ik0753 import _graph

CLAIMS = SimpleNamespace(claims=[
    SimpleNamespace(claim_id="claim_span_3", text="The electron speed is bounded from below."),
])
EQUATIONS = SimpleNamespace(equations=[
    SimpleNamespace(equation_id="eq_shared", semantics=SimpleNamespace(summary="Shared relation.")),
    SimpleNamespace(equation_id="eq_own", semantics=SimpleNamespace(summary="Own relation of the stage.")),
])


def _two_nodes():
    graph = _graph()
    first, second = graph.nodes[0], graph.nodes[1]
    first.linked_equation_ids = ["eq_shared"]
    second.linked_equation_ids = ["eq_shared", "eq_own"]
    second.linked_claim_ids = ["claim_span_3"]
    first.concepts = ["common", "alpha"]
    second.concepts = ["common", "beta"]
    return graph


def _build(graph):
    return NarrativeInputBuilder().build(graph, equations=EQUATIONS, claim_objects=CLAIMS)


def test_a_node_without_description_is_explained_by_its_claims_and_equations():
    node = prompt_nodes(_build(_two_nodes()))[1]
    assert "description" not in node
    assert node["teaching_takeaways"] == ["The electron speed is bounded from below."]
    # その段だけが持つ式が先。
    assert node["equation_summaries"] == ["Own relation of the stage.", "Shared relation."]


def test_concepts_of_every_node_are_listed_once_and_nodes_keep_their_own():
    built = _build(_two_nodes())
    assert built.shared_concepts == ["common"]
    assert [n["concepts"] for n in prompt_nodes(built)] == [["alpha"], ["beta"]]
    content = NarrativePromptFactory().build_messages(built)[-1]["content"]
    assert "## Shared Concepts" in content and '["common"]' in content


def test_own_concepts_behind_a_common_head_are_not_cut_off():
    graph = _two_nodes()
    head = [f"common {i}" for i in range(8)]
    graph.nodes[0].concepts, graph.nodes[1].concepts = head + ["alpha"], head + ["beta"]
    assert [n["concepts"] for n in prompt_nodes(_build(graph))] == [["alpha"], ["beta"]]


def test_a_single_node_keeps_its_concepts():
    graph = _two_nodes()
    graph.nodes = [graph.nodes[0]]
    built = _build(graph)
    assert built.shared_concepts == [] and prompt_nodes(built)[0]["concepts"] == ["common", "alpha"]


def test_opposite_edges_are_marked_with_direction_and_counterpart():
    graph = _two_nodes()
    assert "opposite_ref" not in prompt_edges(_build(graph))[0]
    graph.edges.append(ComponentGraphEdge(
        edge_id="edge_0002", source="theory_op_0002", target="theory_op_0001",
        edge_type="constrains", support_status="source_inferred",
        evidence_claims=[], reasoning="",
    ))
    forward, back = prompt_edges(_build(graph))
    assert (forward["direction"], forward["opposite_ref"]) == ("forward", "E2")
    assert (back["direction"], back["opposite_ref"]) == ("back", "E1")
