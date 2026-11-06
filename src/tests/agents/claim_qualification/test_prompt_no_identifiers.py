"""claim_qualification の LLM に識別子を書かせない（2026-11-07・利用者の規則・IK-1178 の続き）。

出力スキーマから span_id / block_id / section_id / atomic の source_span_id を外し、
「source_span_id に入力の span_id を入れる」指示も外した。出力側（repair._parse_record）は
入力の値を使うので、LLM が書いても読まない。
"""
from __future__ import annotations

import json

from episteme_graph.agents.claim_qualification.prompt import (
    _OUTPUT_SCHEMA,
    _SYSTEM_CONTENT,
    ClaimQualificationPromptFactory,
)
from episteme_graph.agents.claim_qualification.repair import _parse_record
from episteme_graph.agents.claim_qualification.schema import QualificationLLMInput

SPAN_ID = "span_00000_00037_tex_b7"


def _input() -> QualificationLLMInput:
    return QualificationLLMInput(
        document_id="doc", cartridge_id=None, span_id=SPAN_ID, block_id="tex_b7",
        section_id="sec_2", section_title=None, backbone_block_type=None,
        headline_claim=None, span_text="We define the order parameter as phi.",
        role_labels=["definition"], is_claim_candidate=True, is_reject_candidate=False,
        prev_span_text=None, next_span_text=None, source_block_text=None,
    )


def test_output_schema_has_no_identifier_fields():
    for key in ("span_id", "block_id", "section_id"):
        assert key not in _OUTPUT_SCHEMA
    assert "source_span_id" not in _OUTPUT_SCHEMA["atomic_claims"][0]
    assert "source_span_id" not in _SYSTEM_CONTENT


def test_prompt_does_not_show_the_span_id():
    messages = ClaimQualificationPromptFactory().build_messages(_input(), None)
    content = "\n".join(m["content"] for m in messages)
    assert SPAN_ID not in content
    assert "source_span_id" not in content
    schema = json.dumps(_OUTPUT_SCHEMA)
    assert "span_id" not in schema


def test_output_without_identifiers_gets_them_from_the_input():
    raw = {
        "text": "We define the order parameter as phi.",
        "qualification": {"status": "accepted", "claim_type_candidate": "definition"},
        "atomic_claims": [{"text": "The order parameter is phi.", "atomicity": "atomic",
                           "status": "accepted", "evidence_quote": "order parameter"}],
    }
    record = _parse_record(raw, _input())
    assert (record.span_id, record.block_id, record.section_id) == (SPAN_ID, "tex_b7", "sec_2")
    assert record.atomic_claims[0]["source_span_id"] == SPAN_ID
