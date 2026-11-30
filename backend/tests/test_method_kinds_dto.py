"""手法のカード Phase 2 — 理論モジュール DTO への読み取りの反映（§21.3 / §21.4）。

- 確定した読み取りだけが族（アイコン・工程の並び）を変える。候補は変えない（印と文で示すだけ）。
- 保存行（``build_theory_module_records``）・stable_key・構造の指紋は読み取りの有無で変わらない（TM11 / TM12）。
- 参照の解決は ``resolve.card_ref_for_step`` だけを通す（§4.1 の順）。
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.method_cards import resolve, schema  # noqa: E402
from core.theory_modules import builder  # noqa: E402

FIXTURES = BACKEND / "tests" / "fixtures" / "theory_modules"
FIXTURE = "arxiv_2407_01221v2_tex.json"


@pytest.fixture(scope="module")
def fixture():
    return json.loads((FIXTURES / FIXTURE).read_text(encoding="utf-8"))


def _dto(fixture, readings=None):
    return builder.build_theory_modules(
        document_id=fixture["document_id"], artifacts=copy.deepcopy(fixture["artifacts"]),
        graph_json=copy.deepcopy(fixture["graph_json"]), step_readings=readings,
    )


def _first_member(dto, family=None):
    for module in dto["modules"]:
        for member in module["members"]:
            if family is None or member["family"] == family:
                return module, member
    raise AssertionError("no member")


def _reading(status, family="approximates", kind="approximates.truncate_order", **over):
    row = {"id": "r1", "status": status, "family": family, "kind_key": kind, "analysis_family": "defines",
           "evidence_quote": "We keep only the first-order term.", "origin": "ai"}
    row.update(over)
    return row


def _member_by_ref(dto, ref):
    for module in dto["modules"]:
        for member in module["members"]:
            if ref in member["step_refs"]:
                return module, member
    raise AssertionError(ref)


def test_without_readings_members_have_no_kind_reading(fixture):
    dto = _dto(fixture)
    for module in dto["modules"]:
        assert "primary_mark" in module
        for member in module["members"]:
            assert member["kind_reading"] is None
            assert "analysis_family" not in member
            assert member["method_card"] is None or member["method_card"]["reading"] is None
    assert isinstance(dto["kind_legend"], list)


def test_candidate_reading_does_not_change_the_family(fixture):
    base = _dto(fixture)
    _module, member = _first_member(base, "defines")
    ref = member["step_refs"][0]
    dto = _dto(fixture, {ref: _reading("candidate")})
    module2, member2 = _member_by_ref(dto, ref)
    assert member2["family"] == "defines" and "analysis_family" not in member2
    assert member2["method_card"]["card_key"] == "kind:approximates.truncate_order"
    assert member2["method_card"]["reading"] == "candidate"
    kr = member2["kind_reading"]
    assert kr["status"] == "candidate" and kr["status_label"] == schema.READING_STATUS_LABEL_CANDIDATE
    assert kr["name"] == "次数で打ち切る" and kr["mark"] == "n次" and kr["family_differs"] is True
    assert set(kr) == {"id", "status", "status_label", "family_label", "name", "mark", "quote",
                       "family_differs", "analysis_family_label", "origin_label"}
    # 族は変わらない（process_icons / primary_family も同じ）。
    base_module, _ = _member_by_ref(base, ref)
    assert module2["process_icons"] == base_module["process_icons"]
    assert module2["primary_family"] == base_module["primary_family"]
    legend = {row["card_key"]: row for row in dto["kind_legend"]}
    assert legend["kind:approximates.truncate_order"]["reading"] == "candidate"


def test_confirmed_reading_changes_the_family(fixture):
    base = _dto(fixture)
    _module, member = _first_member(base, "defines")
    ref = member["step_refs"][0]
    dto = _dto(fixture, {ref: _reading("confirmed")})
    module2, member2 = _member_by_ref(dto, ref)
    assert member2["family"] == "approximates" and member2["analysis_family"] == "defines"
    assert member2["method_card"]["reading"] == "confirmed"
    assert member2["kind_reading"]["status_label"] == schema.READING_STATUS_LABEL_CONFIRMED
    assert "approximates" in [icon["family"] for icon in module2["process_icons"]]
    if len(module2["members"]) == 1:
        assert module2["primary_family"] == "approximates"
        assert module2["primary_mark"] == {"mark": "n次", "name": "次数で打ち切る", "reading": "confirmed"}


def test_confirmed_family_only_reading_points_to_the_family_card(fixture):
    base = _dto(fixture)
    _module, member = _first_member(base, "defines")
    ref = member["step_refs"][0]
    dto = _dto(fixture, {ref: _reading("confirmed", family="substitutes", kind="")})
    _m, member2 = _member_by_ref(dto, ref)
    assert member2["family"] == "substitutes"
    assert member2["method_card"]["card_key"] == "family:substitutes"
    assert member2["kind_reading"]["mark"] is None and member2["kind_reading"]["name"] == "代入"


def test_out_of_vocab_kind_falls_back_to_the_family(fixture):
    base = _dto(fixture)
    _module, member = _first_member(base, "defines")
    ref = member["step_refs"][0]
    dto = _dto(fixture, {ref: _reading("confirmed", kind="approximates.removed_kind")})
    _m, member2 = _member_by_ref(dto, ref)
    assert member2["method_card"]["card_key"] == "family:approximates"


def test_records_and_fingerprints_do_not_depend_on_readings(fixture):
    base = _dto(fixture)
    readings = {}
    for module in base["modules"]:
        for member in module["members"]:
            for ref in member["step_refs"]:
                readings[ref] = _reading("confirmed", family="eliminates", kind="eliminates.integrate_out")
    _dto_with, records_with = builder._build(
        fixture["document_id"], copy.deepcopy(fixture["artifacts"]), copy.deepcopy(fixture["graph_json"]), {},
        None, readings,
    )
    _dto_without, records_without = builder._build(
        fixture["document_id"], copy.deepcopy(fixture["artifacts"]), copy.deepcopy(fixture["graph_json"]), {},
    )
    assert records_with == records_without
    assert {m["module_key"] for m in _dto_with["modules"]} == {m["module_key"] for m in base["modules"]}
    # 族は変わっている（表示だけ）。
    assert all(m["primary_family"] == "eliminates" for m in _dto_with["modules"])
    import inspect

    assert "step_readings" not in inspect.signature(builder.build_theory_module_records).parameters


def test_card_ref_for_step_order():
    conf = _reading("confirmed", family="defines", kind="defines.as_average")
    cand = _reading("candidate", family="approximates", kind="approximates.take_limit")
    # 1. 確定の読み取りは語の型にも勝つ
    assert resolve.card_ref_for_step("apply_definition", "defines", conf)["card_key"] == "kind:defines.as_average"
    # 2. 語 → 型は候補に勝つ
    ref = resolve.card_ref_for_step("apply_definition", "defines", cand)
    assert ref["card_key"] == "kind:defines.apply_definition" and ref["reading"] is None
    # 4. 候補（教員の画面だけ）
    assert resolve.card_ref_for_step("approximate", "approximates", cand)["reading"] == "candidate"
    assert resolve.card_ref_for_step("approximate", "approximates", cand, include_candidate=False)["level"] == "family"
    # 5. 族・other は None
    assert resolve.card_ref_for_step("transform", "other", None) is None
    # 族だけの候補は族を変えない
    fam_only = _reading("candidate", family="defines", kind="")
    assert resolve.card_ref_for_step("approximate", "approximates", fam_only)["card_key"] == "family:approximates"
    # 見送り・superseded の読み取りは効かない
    for status in ("dismissed", "superseded"):
        assert resolve.card_ref_for_step("approximate", "approximates", _reading(status))["level"] == "family"


def test_primary_mark_is_withheld_when_kind_belongs_to_another_family():
    """族の読み直しが未確定の候補（別の族の型）は、主役のバッジに印を付けない。"""
    from core.theory_modules.builder import _primary_mark

    rows = [{"family": "normalizes", "method_card": {
        "card_key": "kind:defines.assume_form", "level": "kind", "name": "x", "mark": "仮", "reading": "candidate"}}]
    assert _primary_mark(rows, "normalizes") is None
    rows[0]["family"] = "defines"
    assert _primary_mark(rows, "defines") == {"mark": "仮", "name": "x", "reading": "candidate"}
