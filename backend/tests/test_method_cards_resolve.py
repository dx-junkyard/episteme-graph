"""手法のカード — 解決器のテスト（MC3 / MC11・§4.1 / §8.1 / §20.2 / §20.5）。

- ``core/method_cards/resolve.py`` が §4.1 の順（語 → 型 → 族 → ``None``）で参照を返す。
- 理論モジュール DTO の ``method_card`` が全部この解決器の戻り値と一致する（説明文を載せない・参照だけ）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.method_cards import resolve, vocab  # noqa: E402
from core.theory_modules import build_theory_modules  # noqa: E402
from core.theory_modules.schema import ICON_FAMILIES, icon_family_catalog, icon_family_label  # noqa: E402

FIXTURES = BACKEND / "tests" / "fixtures" / "theory_modules"
REF_KEYS = {"card_key", "level", "name", "mark"}


def _build(name: str) -> dict:
    fixture = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    return build_theory_modules(
        document_id=fixture["document_id"], artifacts=fixture["artifacts"], graph_json=fixture["graph_json"]
    )


@pytest.mark.parametrize("family", [fam for fam, _verb in ICON_FAMILIES])
def test_family_ref(family):
    ref = resolve.card_ref_for_family(family)
    assert ref == {
        "card_key": vocab.card_key_for_family(family),
        "level": "family",
        "name": icon_family_label(family),
        "mark": None,
    }


@pytest.mark.parametrize("family", ["other", "", None, "transforms", "no_such_family"])
def test_other_and_unknown_families_have_no_card(family):
    assert resolve.card_ref_for_family(family) is None
    assert resolve.card_ref_for_operation("define", family) is None


def test_kind_ref_carries_label_and_mark():
    ref = resolve.card_ref_for_kind("approximates.truncate_order")
    assert ref == {"card_key": "kind:approximates.truncate_order", "level": "kind", "name": "次数で打ち切る", "mark": "n次"}
    assert resolve.card_ref_for_kind("approximates.nope") is None


def test_operation_word_decides_kind_only_by_exact_match():
    assert resolve.card_ref_for_operation("apply_definition", "defines")["card_key"] == "kind:defines.apply_definition"
    # 部分文字列では決めない（substring-match-false-positive）。
    assert resolve.card_ref_for_operation("apply_definition_twice", "defines")["card_key"] == "family:defines"
    assert resolve.card_ref_for_operation("define", "defines")["card_key"] == "family:defines"


def test_kind_is_not_taken_when_the_step_family_differs():
    # 族の読み直しは Phase 2 の教員の確定でだけ反映する。語の型の族と手順の族が食い違えば族へ落とす。
    assert resolve.card_ref_for_operation("apply_definition", "normalizes")["card_key"] == "family:normalizes"


def test_bulk_resolution_keeps_order_and_length():
    members = [
        {"operation": "apply_definition", "family": "defines"},
        {"operation": "approximate", "family": "approximates"},
        {"operation": "aggregate", "family": "other"},
        {},
    ]
    refs = resolve.card_refs_for_members(members)
    assert [r["card_key"] if r else None for r in refs] == [
        "kind:defines.apply_definition", "family:approximates", None, None,
    ]


def test_refs_carry_no_explanation_text():
    for ref in [resolve.card_ref_for_family("defines"), resolve.card_ref_for_kind("defines.as_average")]:
        assert set(ref) == REF_KEYS


class TestTheoryModuleDto:
    @pytest.fixture(scope="class")
    def result(self):
        return _build("arxiv_2407_01221v2_tex.json")

    def test_icon_families_carry_family_refs(self, result):
        assert result["icon_families"] == icon_family_catalog()
        for row in result["icon_families"]:
            assert row["method_card"] == resolve.card_ref_for_family(row["family"])

    def test_process_icons_carry_family_refs(self, result):
        assert result["modules"]
        for module in result["modules"]:
            for icon in module["process_icons"]:
                assert icon["method_card"] == resolve.card_ref_for_family(icon["family"])

    def test_members_carry_refs_from_the_resolver(self, result):
        seen = 0
        for module in result["modules"]:
            for member in module["members"]:
                ref = member["method_card"]
                family_ref = resolve.card_ref_for_family(member["family"])
                if ref is None:
                    assert family_ref is None
                    continue
                seen += 1
                # Phase 2（§21.4）: 成員の参照には読み取りの出所 ``reading`` が足される（読み取りが無ければ None）。
                assert set(ref) == REF_KEYS | {"reading"} and ref["reading"] is None
                if ref["level"] == "family":
                    assert {k: v for k, v in ref.items() if k != "reading"} == family_ref
                else:
                    row = vocab.kind_row(vocab.parse_card_key(ref["card_key"])[1])
                    assert row is not None and row[1] == member["family"]
        assert seen

    def test_sinks_carry_refs(self, result):
        for sink in result["sinks"]:
            ref = sink["method_card"]
            assert ref is None or ref["card_key"] in (
                vocab.card_key_for_family(sink["family"]),
                *(vocab.card_key_for_kind(k) for k in vocab.kind_keys()),
            )

    def test_unavailable_dto_still_has_family_refs(self):
        result = _build("arxiv_2609_15375v1_pdf.json")
        assert result["available"] is False
        assert all("method_card" in row for row in result["icon_families"])
