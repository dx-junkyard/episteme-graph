"""IK-1457 / IK-1458: 補助欄の語彙違反で式を出し直さない・復元できない式に式を書かせない・
関係命令の別名を持つ TeX 式を unparsed にしない。"""
from __future__ import annotations

import pytest

from episteme_graph.agents.equation_semantics.acceptance_gate import EquationAcceptanceGate
from episteme_graph.agents.equation_semantics.prompt import EquationSemanticsPromptFactory
from episteme_graph.agents.equation_semantics.repair import _parse_record
from episteme_graph.agents.equation_semantics.schema import (
    LINKED_TEXT_RELATIONS,
    UNSPECIFIED_TEXT_RELATION,
    EquationCandidate,
)
from tests.agents.equation_semantics.test_repair import _base_raw, _llm_input, _validate


def _candidate(text, *, source="tex_source"):
    return EquationCandidate(
        candidate_id="eqcand_1", document_id="doc",
        source_location={"page": 1, "section_id": "sec_1", "block_id": "blk_e1",
                         "bbox": [], "extraction_source": source},
        raw_text=text, matched_label="1",
        detection_method=["document_structure_equation_block"], candidate_score=1.0,
        extraction_status="unparsed", acceptance_status="rejected",
        needs_math_review=False, review_reason=[],
    )


def _pdf_candidate():
    c = _candidate("- - = 0 (10)", source="pdf_text_layer")
    c.extraction_status, c.acceptance_status, c.needs_math_review = "partial", "accepted", True
    return c


def _pdf_input():
    llm_input = _llm_input()
    llm_input.needs_reconstruction = True
    llm_input.extraction_status = "partial"
    return llm_input


def _errors(record):
    return {i.rule_id for i in _validate(record) if i.severity == "error"}


def _rules(record):
    return {i.rule_id for i in _validate(record)}


def test_out_of_vocab_auxiliary_values_do_not_trigger_repair_and_are_kept():
    raw = _base_raw(
        secondary_types=["assumption", "relation"],
        linked_text_spans=[
            {"handle": "S1", "relation": "introduced_by"},
            {"handle": "S3", "relation": "supports_claim"},
        ],
        defined_symbols=[{"symbol": "N", "definition_status": "introduced"}],
        review_flags=["made_up_flag"],
    )
    record = _parse_record(raw, _llm_input(), _candidate("N = a + b"))
    assert _errors(record) == set()
    assert record.semantics.secondary_types == ["relation"]
    # span との対応は残し、関係だけを「指定なし」にする
    assert record.semantics.linked_text_spans == [
        {"handle": "S1", "relation": "introduced_by"},
        {"handle": "S3", "relation": UNSPECIFIED_TEXT_RELATION},
    ]
    assert record.semantics.defined_symbols[0].definition_status == "unknown"
    assert record.source_extraction.source_location["llm_out_of_vocab"] == {
        "secondary_types": ["assumption"],
        "review_flags": ["made_up_flag"],
        "linked_text_spans": ["S3: supports_claim"],
        "defined_symbols": ["N: introduced"],
    }
    assert "llm_out_of_vocab_value_dropped" in _rules(record)
    # 入力の raw は書き換えない（修復 prompt の Previous Output に使う）
    assert raw["secondary_types"] == ["assumption", "relation"]


def test_primary_equation_type_out_of_vocab_still_goes_to_repair():
    record = _parse_record(
        _base_raw(equation_type="assumption"), _llm_input(), _candidate("N = a + b")
    )
    assert "invalid_equation_type" in _errors(record)


def test_unspecified_relation_is_not_offered_to_the_llm():
    assert UNSPECIFIED_TEXT_RELATION not in LINKED_TEXT_RELATIONS


def _unreconstructable(**over):
    raw = _base_raw(
        equation_type="relation", semantic_status="unknown", confidence=0.25,
        defined_symbols=[], review_flags=["low_confidence"],
        reconstruction={
            "latex": None, "plain_text": None, "status": "none", "method": [],
            "supporting_refs": [], "confidence": 0.1, "review_required": True,
            "review_reason": ["the terms are diagrams absent from the text layer"],
        },
    )
    raw.update(over)
    return raw


def test_declared_unreconstructable_equation_is_accepted_with_reason():
    record = _parse_record(_unreconstructable(), _pdf_input(), _pdf_candidate())
    assert _errors(record) == set()
    assert "equation_not_reconstructable" in _rules(record)
    assert record.reconstruction.status == "none"
    assert record.reconstruction.latex is None
    assert record.reconstruction.review_required is True
    assert record.reconstruction.review_reason == [
        "the terms are diagrams absent from the text layer"
    ]
    assert "reconstruction_only" not in record.semantics.review_flags
    assert record.confidence_policy.can_support_claim is False
    assert record.confidence_policy.can_be_used_in_derivation is False


@pytest.mark.parametrize("over", [
    {"confidence": 0.8},
    {"semantic_status": "context_inferred"},
    {"reconstruction": {"status": "none", "latex": None, "plain_text": None, "review_reason": []}},
    {"reconstruction": {}},
])
def test_skipping_reconstruction_without_declaring_it_is_still_an_error(over):
    record = _parse_record(_unreconstructable(**over), _pdf_input(), _pdf_candidate())
    assert "missing_mandatory_reconstruction" in _errors(record)


def test_pdf_prompt_states_the_shape_the_validator_accepts():
    content = EquationSemanticsPromptFactory().build_messages(_pdf_input())[1]["content"]
    assert "cannot be reconstructed at all, use 'none'" in content
    assert "never invent an equation" in content


@pytest.mark.parametrize("text", [
    r"3 H_\star \dot\phi_\star + V^\prime(\phi_\star) \simeq 0,",
    r"k\, \langle \psi | Q | \psi\rangle \,\, \le\,\, s_{k}^{2}",
    r"|\xi|\lesssim 10^{11}(-\eta)^{4/3}.",
    r"\begin{aligned} && \sum_v \pi_A(v) \\ &\rightarrow& \int d^3x \pi(\vec x) \end{aligned}",
    r"f(x) \simeq_0 g(x)",
])
def test_tex_relation_commands_are_recognised_as_equation_body(text):
    result = EquationAcceptanceGate().process([_candidate(text)])[0]
    assert (result.extraction_status, result.acceptance_status) == ("complete", "accepted")


def test_longer_command_name_is_not_mistaken_for_a_relation():
    result = EquationAcceptanceGate().process([_candidate(r"\left( \hat{H} \right) \psi")])[0]
    assert result.extraction_status == "unparsed"
