"""IK-1474 / IK-1475: 式の材料にならない断片と同じ式の重複に LLM を使わない・
TeX の式を括弧つきの数や文章の箱のせいで根拠から外さない。"""
from __future__ import annotations

import pytest

from episteme_graph.agents.document_structure.schema import TypedBlock
from episteme_graph.agents.equation_semantics.acceptance_gate import EquationAcceptanceGate
from episteme_graph.agents.equation_semantics.input_builder import EquationSemanticsInputBuilder
from episteme_graph.agents.equation_semantics.schema import (
    EquationConfidencePolicy,
    EquationConsistency,
    EquationReconstruction,
    EquationSemantics,
    EquationSourceExtraction,
)
from tests.agents.equation_semantics.test_inline_tex_source import _block, _structure
from tests.agents.equation_semantics.test_repair_budget import _candidate

BUILDER = EquationSemanticsInputBuilder()
GATE = EquationAcceptanceGate()


def _display(block_id, text, order):
    block = TypedBlock(block_id, 1, order, text, "equation_block", raw={})
    block.section_id = "sec_1"
    return block


def _excluded(structure):
    return BUILDER.compute_candidate_coverage(structure)["details"]["excluded_inline"]


def test_bare_delimiter_block_is_kept_as_candidate_but_not_sent_to_llm():
    """式番号「( 10」と「)」に割れた残り（seq 24834 ほか）。"""
    structure = _structure([
        _display("b1", "X k c k = 0 (3)", 0), _display("b2", ")", 1), _display("b3", "+ + = 0 . ( 83", 2),
    ])
    candidates = GATE.process(BUILDER.build_candidates(structure))
    assert [c.raw_text for c in candidates] == ["X k c k = 0 (3)", ")", "+ + = 0 . ( 83"]
    assert candidates[1].acceptance_status == "needs_merge"
    inputs = BUILDER.build_llm_inputs(
        structure, candidates, accepted_statuses={"accepted", "provisional"}
    )
    # 演算子と番号が残る断片は、本文から復元できた例があるので落とさない。
    assert [i.block_id for i in inputs] == ["b1", "b3"]
    assert all("b2" not in n["equation_id"] for i in inputs for n in i.neighbor_equations)


@pytest.mark.parametrize("text", ["(76)", "+ + = 0"])
def test_fragments_with_a_number_or_operator_stay_provisional_or_accepted(text):
    candidate = _candidate(text, source="pdf_text_layer")
    [out] = GATE.process([candidate])
    assert out.acceptance_status in {"provisional", "accepted"}


def test_inline_math_in_a_table_body_is_not_an_equation_candidate():
    block = _block("t1", r"$n=a+b$ | $n=a+b$")
    block.raw["in_table"] = True
    structure = _structure([block])
    assert BUILDER.build_candidates(structure) == []
    assert "table_body" in {e["reason"] for e in _excluded(structure)}


def test_same_tex_in_one_paragraph_is_one_candidate_and_the_rest_is_listed():
    text = r"We write $\gamma\geq\gamma'$ if every edge is a path; for all $\gamma\geq\gamma'$ it holds."
    structure = _structure([_block("b1", text), _block("b2", r"Again $\gamma\geq\gamma'$.", order=1)])
    candidates = BUILDER.build_candidates(structure)
    # 段落が違えば文脈も役割も違うので、まとめない。
    assert [c.source_location["block_id"] for c in candidates] == ["b1", "b2"]
    assert _excluded(structure) == [
        {"block_id": "b1", "text": r"\gamma\geq\gamma'", "reason": "repeated_in_block"}
    ]


def test_same_pdf_fragment_in_one_paragraph_stays_two_candidates():
    """PDF の「A) = d」は別の 2 式の切れ端だった（seq 25134 / 25136）。"""
    text = "the measure d ( A) = d AL (A) (A). The corresponding state is d s ( A) = d AL (A) s (A)."
    assert len(BUILDER.build_candidates(_structure([_block("b1", text, tex=False)]))) == 2


@pytest.mark.parametrize("text", [
    r"j^{(d+u)} \in \{ |j^{(d)} - j^{(u)}|, \ldots, j^{(d)}+j^{(u)}\}.",
    r"a_{S}^o & = & {\sqrt{3}\over 4} \, \hbox{\rm if $S$ is of type i)} \\ "
    r"a_{S}^o & = & {2\sqrt{2}\over 4} \, \hbox{\rm if $S$ is of type ii)}",
])
def test_complete_tex_equations_are_complete(text):
    [out] = GATE.process([_candidate(text)])
    assert (out.extraction_status, out.acceptance_status) == ("complete", "accepted")


def _policy(source):
    text = r"g(x) \Psi = \sum_\alpha \delta^{(2)}(x, v_\alpha) \Psi"
    src = EquationSourceExtraction(
        raw_text=text, latex=text, plain_text=None,
        source_location={"page": 1, "section_id": "sec_1", "block_id": "b1", "bbox": []},
        extraction_source=source, extraction_status="complete",
    )
    rec = EquationReconstruction.make_none()
    sem = EquationSemantics(
        "result", [], "source_backed", 0.9, "r", [], [], [], [], [], [], [], [], "s", [],
    )
    consistency = EquationConsistency.derive(
        source_extraction=src, reconstruction=rec, label="qae", semantics=sem
    )
    return EquationConfidencePolicy.derive(src, rec, sem, consistency)


def test_parenthesised_number_in_tex_is_not_read_as_the_printed_label():
    assert _policy("tex_source").can_support_claim is True
    # PDF の文字層には印字番号が入るので、食い違いの検査は残す。
    assert _policy("pdf_text_layer").can_support_claim is False
