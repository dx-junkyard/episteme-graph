"""手法のカード Phase 2 — 型の読み取りの材料（``kind_material.build_material``・純関数）と検査。"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.method_cards import kind_material, kind_prompt, schema  # noqa: E402
from core.method_cards.kind_validator import (  # noqa: E402
    REASON_QUOTE_NOT_VERBATIM,
    REASON_UNKNOWN_FAMILY,
    REASON_UNKNOWN_HANDLE,
    REASON_UNKNOWN_KIND,
    validate_readings,
)


def _step(sid, op="approximate", chain="equation_chain", ins=("e1",), outs=("e2",), **over):
    row = {
        "id": sid, "agent_derivation_id": "d1", "agent_step_id": f"d1:{sid}", "operation": op,
        "chain_type": chain, "input_equation_ids": list(ins), "output_equation_ids": list(outs),
        "source_evidence_ids": ["ev1"], "assumption_ids": [],
        "agent_payload": {"reason": "Lowest-order approximation of perturbation theory.",
                          "assumption_refs": ["small coupling"]},
    }
    row.update(over)
    return row


EQUATIONS = {"e1": {"latex": "f(x)=\\sum_n a_n x^n"}, "e2": {"latex": "f(x)\\approx a_0 + a_1 x"},
             "e3": {"latex": "y=1"}}
EVIDENCE = {"ev1": "We keep only the first-order term in the expansion."}


def test_targets_only_equation_member_steps_without_deterministic_kind():
    rows = [
        _step("s1"),
        _step("s2", chain="claim_chain"),
        _step("s3", ins=()),
        _step("s4", op="apply_definition"),  # 語だけで型が決まる（§4.1 の 2）
        _step("s5", op="transform", ins=("e3",)),  # other も読み直しの対象
    ]
    material = kind_material.build_material(rows, EQUATIONS, EVIDENCE)
    assert material["population"] == 2
    assert [i["operation"] for i in material["items"]] == ["approximate", "transform"]
    assert material["items"][1]["analysis_family"] == "other"


def test_same_material_steps_are_grouped_into_one_handle():
    rows = [_step("s1"), _step("s2", agent_derivation_id="d2")]
    material = kind_material.build_material(rows, EQUATIONS, EVIDENCE)
    assert material["population"] == 2
    assert len(material["items"]) == 1
    assert material["handles"]["S1"]["step_ids"] == ["s1", "s2"]


def test_excluded_steps_are_not_offered():
    material = kind_material.build_material([_step("s1"), _step("s2", ins=("e3",))], EQUATIONS, EVIDENCE,
                                            excluded_step_ids=["s1"])
    assert material["population"] == 1 and material["handles"]["S1"]["step_ids"] == ["s2"]


def test_item_shape_has_no_internal_ids():
    material = kind_material.build_material([_step("s1")], EQUATIONS, EVIDENCE)
    item = material["items"][0]
    assert set(item) == {"handle", "operation", "analysis_family", "summary_by_analysis", "assumptions",
                         "input_equations", "output_equations", "evidence"}
    text = repr(item)
    for internal in ("s1", "d1", "ev1", "e1", "e2"):
        assert f"'{internal}'" not in text
    assert item["evidence"] == [EVIDENCE["ev1"]]
    assert item["input_equations"] == [EQUATIONS["e1"]["latex"]]


def test_prompt_isolates_material_and_lists_closed_vocab():
    material = kind_material.build_material([_step("s1")], EQUATIONS, EVIDENCE)
    prompt = kind_prompt.build_reading_prompt(material["items"])
    from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE

    assert UNTRUSTED_SOURCE_NOTICE in prompt
    assert prompt.index(UNTRUSTED_SOURCE_NOTICE) < prompt.index(EVIDENCE["ev1"])
    assert "approximates.truncate_order" in prompt and schema.KIND_UNSPECIFIED in prompt
    families = {row["family"] for row in kind_prompt.family_catalog()}
    assert "other" not in families and "approximates" in families


# --- 検査 ---------------------------------------------------------------------
def _material():
    return kind_material.build_material([_step("s1"), _step("s2", op="substitute", ins=("e3",))], EQUATIONS, EVIDENCE)


def test_validator_accepts_valid_and_resolves_bare_kind():
    ok, bad = validate_readings(
        [{"handle": "S1", "family": "approximates", "kind": "truncate_order",
          "evidence_quote": "keep only the  first-order term"},
         {"handle": "S2", "family": "substitutes", "kind": "unspecified", "evidence_quote": "small coupling"}],
        _material(),
    )
    assert bad == []
    assert ok[0]["kind_key"] == "approximates.truncate_order" and ok[0]["step_ids"] == ["s1"]
    assert ok[1]["kind_key"] == "" and ok[1]["analysis_family"] == "substitutes"


def test_validator_drops_out_of_vocab_and_non_verbatim():
    ok, bad = validate_readings(
        [
            {"handle": "S9", "family": "approximates", "kind": "truncate_order", "evidence_quote": "small coupling"},
            {"handle": "S1", "family": "other", "kind": "unspecified", "evidence_quote": "small coupling"},
            {"handle": "S1", "family": "approximates", "kind": "substitutes.change_variables",
             "evidence_quote": "small coupling"},
            {"handle": "S1", "family": "approximates", "kind": "made_up", "evidence_quote": "small coupling"},
            {"handle": "S1", "family": "approximates", "kind": "truncate_order",
             "evidence_quote": "they truncated the series"},
            {"handle": "S1", "family": "approximates", "kind": "truncate_order", "evidence_quote": "ab"},
        ],
        _material(),
    )
    assert ok == []
    assert [d["reason"] for d in bad] == [
        REASON_UNKNOWN_HANDLE, REASON_UNKNOWN_FAMILY, REASON_UNKNOWN_KIND, REASON_UNKNOWN_KIND,
        REASON_QUOTE_NOT_VERBATIM, REASON_QUOTE_NOT_VERBATIM,
    ]


def test_validator_rejects_duplicate_handle_and_handles_outside_the_bundle():
    ok, bad = validate_readings(
        [{"handle": "S1", "family": "approximates", "kind": "truncate_order", "evidence_quote": "small coupling"},
         {"handle": "S1", "family": "approximates", "kind": "take_limit", "evidence_quote": "small coupling"},
         {"handle": "S2", "family": "substitutes", "kind": "unspecified", "evidence_quote": "small coupling"}],
        _material(), allowed_handles=["S1"],
    )
    assert [o["handle"] for o in ok] == ["S1"] and len(bad) == 2
