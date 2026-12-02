"""手法のカード Phase 3 — 語彙・解決の順・カードの DTO・一望・理論モジュール DTO（§22.1 / §22.3 / §22.5）。"""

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

from core.method_cards import projection, resolve, schema, store, vocab  # noqa: E402
from core.theory_modules import builder  # noqa: E402

SEED = BACKEND / "library_common" / "method_cards.json"
NAMED_SEED = BACKEND / "library_common" / "method_cards_named.json"
FIXTURES = BACKEND / "tests" / "fixtures" / "theory_modules"
FIXTURE = "arxiv_2407_01221v2_tex.json"


def _cards() -> dict:
    rows = json.loads(SEED.read_text(encoding="utf-8")) + json.loads(NAMED_SEED.read_text(encoding="utf-8"))
    cards = {}
    for index, entry in enumerate(rows):
        row = store.card_row({
            "id": f"00000000-0000-0000-0000-{index:012d}", "name": entry["name"], "aliases": entry.get("aliases"),
            "summary": entry["summary"], "body": entry["body"], "review_status": "candidate",
            "latest_version_no": 0, "candidate_key": entry["seed_key"],
        })
        cards[row["card_key"]] = row
    return cards


def _link(status="confirmed", card_key="named:taylor-expansion", **over):
    cards = _cards()
    row = cards[card_key]
    link = {"id": "l1", "status": status, "mapping_justification": "manual_curation", "quote": "",
            "step_id": "s1", "entry_id": row["entry_id"], "card_key": card_key, "name": row["name"],
            "family": row["method_card"]["family"], "parent": row["method_card"]["parent"],
            "origin": "", "entry_review_status": "candidate"}
    link.update(over)
    return link


# --- 語彙 ----------------------------------------------------------------------
def test_named_card_keys_parse_and_roundtrip():
    assert vocab.parse_card_key("named:taylor-expansion") == ("named", "taylor-expansion")
    assert vocab.parse_card_key("named:Bad Slug") is None
    assert vocab.seed_key_for("named:taylor-expansion") == "mc|named|taylor-expansion"
    assert vocab.card_key_for_seed_key("mc|named|taylor-expansion") == "named:taylor-expansion"
    assert vocab.LEVEL_NAMED not in vocab.LEVELS and vocab.LEVEL_NAMED in vocab.CARD_LEVELS


def test_draft_slug_is_deterministic_and_normalized():
    a = vocab.draft_slug_for_name("テイラー展開")
    assert a == vocab.draft_slug_for_name(" テイラー展開 ")
    assert a.startswith("d-") and len(a) == 18 and vocab.is_named_slug(a)


# --- 解決の順（resolve.py にだけ書く） -------------------------------------------
def _reading(status, family="approximates", kind="approximates.take_limit"):
    return {"id": "r", "status": status, "family": family, "kind_key": kind, "analysis_family": "approximates",
            "evidence_quote": "q", "origin": "ai"}


def test_confirmed_link_wins_over_everything():
    ref = resolve.card_ref_for_step("apply_definition", "defines", _reading("confirmed"), _link("confirmed"))
    assert ref["card_key"] == "named:taylor-expansion" and ref["level"] == "named"
    assert ref["link"] == "confirmed" and ref["reading"] is None
    assert ref["mark"] == "n次"  # 親の型の印をそのまま使う


def test_confirmed_reading_and_word_beat_candidate_link():
    ref = resolve.card_ref_for_step("approximate", "approximates", _reading("confirmed"), _link("candidate"))
    assert ref["card_key"] == "kind:approximates.take_limit" and "link" not in ref
    ref = resolve.card_ref_for_step("apply_definition", "defines", None, _link("candidate"))
    assert ref["card_key"] == "kind:defines.apply_definition"


def test_candidate_link_beats_candidate_reading_and_family():
    ref = resolve.card_ref_for_step("approximate", "approximates", _reading("candidate"), _link("candidate"))
    assert ref["card_key"] == "named:taylor-expansion" and ref["link"] == "candidate"
    ref = resolve.card_ref_for_step("approximate", "approximates", None, _link("candidate"))
    assert ref["level"] == "named"


def test_include_candidate_false_ignores_candidate_links():
    ref = resolve.card_ref_for_step("approximate", "approximates", None, _link("candidate"), include_candidate=False)
    assert ref["card_key"] == "family:approximates"


def test_existing_callers_without_link_are_unchanged():
    ref = resolve.card_ref_for_step("approximate", "approximates", None)
    assert ref == {"card_key": "family:approximates", "level": "family", "name": ref["name"], "mark": None,
                   "reading": None}


def test_family_parented_named_card_has_no_mark_and_kind_level_ref_goes_to_family():
    link = _link("confirmed", card_key="named:hartlap-correction")
    ref = resolve.card_ref_for_step("construct", "constructs", None, link)
    assert ref["mark"] is None and ref["parent_card_key"] == "family:constructs"
    assert resolve.kind_level_ref(ref)["level"] == "family"
    kind_ref = resolve.kind_level_ref(resolve.card_ref_for_step("x", "approximates", None, _link("candidate")))
    assert kind_ref["card_key"] == "kind:approximates.truncate_order" and kind_ref["reading"] == "candidate"


# --- カードの DTO ---------------------------------------------------------------
def test_named_card_dto():
    dto = projection.build_card_dto(_cards(), "named:taylor-expansion")
    assert dto["available"] and dto["level"] == "named"
    assert dto["parent_ref"]["card_key"] == "kind:approximates.truncate_order"
    assert dto["path_label"].endswith(" › 次数で打ち切る") and dto["path_label"].count(" › ") == 2
    assert dto["status_label"] == schema.STATUS_LABEL_CANDIDATE
    assert dto["mark"] == "n次"
    assert isinstance(dto["aliases"], list) and dto["aliases"]
    assert "intent" not in json.dumps(dto, ensure_ascii=False)  # 画面に出さない欄
    assert dto["children"] == []
    # compare_with があればそれを並べる。
    assert [s["card_key"] for s in dto["siblings"]] == ["named:post-newtonian-expansion", "named:laplace-approximation"]


def test_named_card_without_compare_with_lists_same_parent_siblings():
    cards = _cards()
    key = next(k for k, r in cards.items() if k.startswith("named:") and not r["method_card"].get("compare_with"))
    dto = projection.build_card_dto(cards, key)
    assert any(s["is_self"] for s in dto["siblings"])
    parent = cards[key]["method_card"]["parent"]
    for sibling in dto["siblings"]:
        assert cards[sibling["card_key"]]["method_card"]["parent"] == parent


def test_ai_draft_status_label():
    cards = _cards()
    row = copy.deepcopy(cards["named:taylor-expansion"])
    row["method_card"]["origin"] = "ai_draft"
    cards["named:taylor-expansion"] = row
    assert projection.build_card_dto(cards, "named:taylor-expansion")["status_label"] == schema.STATUS_LABEL_AI_DRAFT
    row["review_status"] = "confirmed"
    assert projection.build_card_dto(cards, "named:taylor-expansion")["status_label"] == schema.STATUS_LABEL_CONFIRMED


def test_missing_named_card_is_unavailable_with_a_fact():
    dto = projection.build_card_dto({}, "named:taylor-expansion")
    assert dto["available"] is False and dto["facts"] == [schema.FACT_CARD_UNAVAILABLE]


def test_catalog_lists_named_under_kinds_and_families():
    catalog = projection.build_catalog(_cards())
    named_keys = []
    for group in catalog["groups"]:
        for fam in group["families"]:
            named_keys += [n["card_key"] for n in fam["named"]]
            for kind in fam["kinds"]:
                assert "named" in kind
                for n in kind["named"]:
                    assert n["mark"] == kind["mark"]  # 親の型の印
                named_keys += [n["card_key"] for n in kind["named"]]
    assert len(named_keys) == 60 and len(set(named_keys)) == 60
    assert "named:hartlap-correction" in {
        n["card_key"] for g in catalog["groups"] for f in g["families"] for n in f["named"]
    }


def test_method_link_dto_has_no_numbers():
    dto = projection.method_link_dto({**_link("candidate", mapping_justification="llm_candidate"), "quote": "We expand."})
    assert set(dto) == {"id", "status", "status_label", "name", "origin_label", "quote"}
    assert dto["status_label"] == schema.LINK_STATUS_LABEL_CANDIDATE and dto["origin_label"] == "AI の原案"
    assert projection.method_link_dto({"status": "rejected"}) is None
    assert projection.method_link_dto(None) is None


# --- 理論モジュール DTO ---------------------------------------------------------
@pytest.fixture(scope="module")
def fixture():
    return json.loads((FIXTURES / FIXTURE).read_text(encoding="utf-8"))


def _dto(fixture, readings=None, links=None):
    return builder.build_theory_modules(
        document_id=fixture["document_id"], artifacts=copy.deepcopy(fixture["artifacts"]),
        graph_json=copy.deepcopy(fixture["graph_json"]), step_readings=readings, step_links=links,
    )


def _first_member(dto, family):
    for module in dto["modules"]:
        for member in module["members"]:
            if member["family"] == family:
                return module, member
    raise AssertionError(family)


def _member_by_ref(dto, ref):
    for module in dto["modules"]:
        for member in module["members"]:
            if ref in member["step_refs"]:
                return module, member
    raise AssertionError(ref)


def test_members_carry_method_link_none_by_default(fixture):
    dto = _dto(fixture)
    for module in dto["modules"]:
        for member in module["members"]:
            assert member["method_link"] is None


def test_link_changes_the_card_but_not_the_family(fixture):
    base = _dto(fixture)
    _module, member = _first_member(base, "defines")
    ref = member["step_refs"][0]
    link = _link("confirmed", card_key="named:fourier-transform")
    dto = _dto(fixture, links={ref: link})
    module2, member2 = _member_by_ref(dto, ref)
    assert member2["family"] == member["family"]  # 結び付けは族を変えない
    assert member2["method_card"]["card_key"] == "named:fourier-transform"
    assert member2["method_link"]["status"] == "confirmed" and member2["method_link"]["name"]
    assert [m["family"] for m in module2["members"]] == [m["family"] for m in _member_by_ref(base, ref)[0]["members"]]


def test_records_and_fingerprints_do_not_depend_on_links(fixture):
    base = _dto(fixture)
    _module, member = _first_member(base, "defines")
    ref = member["step_refs"][0]
    dto = _dto(fixture, links={ref: _link("confirmed", card_key="named:fourier-transform")})
    assert [m["module_key"] for m in dto["modules"]] == [m["module_key"] for m in base["modules"]]
    import inspect

    assert "step_links" not in inspect.signature(builder.build_theory_module_records).parameters
