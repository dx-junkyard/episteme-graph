"""IK-1015: ID を外した跡（空の差し込み欄・区切りだけの括弧）と操作名を材料にしない。"""
from __future__ import annotations

from episteme_graph.agents.narrative_annotator.input_builder import (
    NarrativeInputBuilder,
    human_text,
    prompt_edges,
    prompt_nodes,
)
from tests.agents.narrative_annotator.test_readable_material_ik0753 import _graph


def test_derive_template_is_dropped_even_with_a_single_operation():
    assert human_text("Derive eq_tex_b16 from eq_tex_b14 via define") == ""
    assert human_text("Derive eq_14 from eq_13 via apply_constraint") == ""
    prose = "Derive the bound from the data via maximisation of the likelihood."
    assert human_text(prose) == prose


def test_id_lists_are_dropped_with_their_separators_and_prose_is_kept():
    text = "Theory flow: Theory basis output feeds Elimination (eq_tex_b1, eq_3, eq_tex_b2, eq_25)."
    assert human_text(text) == "Theory flow: Theory basis output feeds Elimination."
    assert human_text("The state (a, b) is kept.") == "The state (a, b) is kept."


def test_edge_equations_are_shown_as_printed_numbers():
    graph = _graph()
    graph.edges[0].evidence_equation_ids = ["eq_tex_b1", "eq_3", "eq_2_7"]
    [edge] = prompt_edges(NarrativeInputBuilder().build(graph))
    assert edge["equations"] == ["(3)", "(2.7)"]


def test_theory_object_that_repeats_operation_or_description_is_omitted():
    graph = _graph()
    basis, relation = graph.nodes[0], graph.nodes[1]
    basis.operation, basis.theory_object = "apply_definition", "apply definition"
    relation.description = "The first attempts used the metric variables."
    relation.theory_object = "The first attempts used the metri"
    nodes = prompt_nodes(NarrativeInputBuilder().build(graph))
    assert all("theory_object" not in n for n in nodes)
    basis.theory_object = "B, C"
    assert prompt_nodes(NarrativeInputBuilder().build(graph))[0]["theory_object"] == "B, C"
