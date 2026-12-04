"""攻略の型のライブラリ Phase 3 — 学習者側の組み立て（§11・AK-O1・実 DB 不使用）。

- 学習者に届くのは確定した読み取りと、凍結版のある攻略の型のカードだけ。
- 凍結版の無いカードの行は、攻略の型の名前とカードの参照を付けない（キー自体を付けない）。
- 予想の選択肢は凍結版の攻略の型が 2 つ以上のときだけ・名前順・正解の欄なし。
- 可視の document 集合は必須キーワード引数・空集合 / 集合外は SQL を出さない。
"""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.attack_patterns import learner, readings_store, schema, vocab  # noqa: E402

SEED = BACKEND / "library_common" / "attack_cards.json"
DOC = str(uuid.UUID(int=7))


def _seed() -> list[dict]:
    return json.loads(SEED.read_text(encoding="utf-8"))


def frozen_strategy_cards(keys: set[str] | None = None) -> dict:
    """同梱カードを凍結版の行に変換する（``keys`` を指定したらそのカードだけ）。"""
    out = {}
    for i, entry in enumerate(_seed()):
        row = learner.frozen_strategy_row({
            "id": str(uuid.UUID(int=100 + i)),
            "candidate_key": entry["seed_key"],
            "latest_version_no": 1,
            "content": {"name": entry["name"], "summary": entry["summary"], "body": entry["body"],
                        "review_status": "confirmed"},
        })
        assert row is not None
        if keys is None or row["card_key"] in keys:
            out[row["card_key"]] = row
    return out


ALL = frozen_strategy_cards()
KEYS = sorted(ALL)
KEY_A, KEY_B = KEYS[0], KEYS[1]


def entry_id(key: str) -> str:
    return ALL[key]["entry_id"]


def row(**over) -> dict:
    base = {
        "id": str(uuid.UUID(int=9)), "document_id": DOC, "obstacle_kind": "small_ratio",
        "strategy_entry_id": entry_id(KEY_A), "concession_kind": "", "obstacle_claim_keys": ["k1:a"],
        "concession_claim_keys": ["k1:b"], "step_keys": ["k1:s1"], "about_entry_ids": [],
        "status": "confirmed", "origin": "ai_reading", "reading_key": "ar1:x", "basis": {},
        "decided_by": "teacher-1", "dismiss_reason": "", "created_by": "teacher-1",
    }
    base.update(over)
    return base


INDEX = {
    "claims": {
        "k1:a": {"claim_id": str(uuid.UUID(int=21)), "text": "The ratio is small.", "about_entry_ids": []},
        "k1:b": {"claim_id": str(uuid.UUID(int=22)), "text": "Higher orders are dropped.", "about_entry_ids": []},
    },
    "steps": {"k1:s1": {"step_id": str(uuid.UUID(int=23)), "step_ref": "d1:s1",
                        "operation": "truncate_series", "step_index": 1}},
}


def _all_keys(value) -> set[str]:
    out: set[str] = set()
    if isinstance(value, dict):
        for k, v in value.items():
            out.add(k)
            out |= _all_keys(v)
    elif isinstance(value, list):
        for v in value:
            out |= _all_keys(v)
    return out


def _all_strings(value) -> list[str]:
    if isinstance(value, dict):
        return [s for v in value.values() for s in _all_strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _all_strings(v)]
    return [value] if isinstance(value, str) else []


class TestFrozenRow:
    def test_unfrozen_or_malformed_rows_are_dropped(self):
        entry = _seed()[0]
        assert learner.frozen_strategy_row({
            "id": "x", "candidate_key": entry["seed_key"], "latest_version_no": 0,
            "content": {"name": entry["name"], "body": entry["body"]},
        }) is None
        assert learner.frozen_strategy_row({
            "id": "x", "candidate_key": "", "latest_version_no": 2, "content": {"name": "n", "body": {}},
        }) is None

    def test_name_comes_from_the_frozen_content(self):
        entry = _seed()[0]
        got = learner.frozen_strategy_row({
            "id": "x", "candidate_key": entry["seed_key"], "latest_version_no": 3,
            "content": {"name": "凍結版の名前", "body": entry["body"], "review_status": "confirmed"},
        })
        assert got["name"] == "凍結版の名前" and got["version_no"] == 3


class TestStoryline:
    def test_only_confirmed_rows(self):
        dto = learner.build_learner_storyline([row(status="candidate"), row(status="dismissed")], INDEX,
                                              strategy_cards=ALL)
        assert dto["available"] is False and dto["facts"] == [schema.FACT_NO_CONFIRMED_READINGS]

    def test_frozen_strategy_is_named(self):
        dto = learner.build_learner_storyline([row()], INDEX, strategy_cards=ALL)
        item = dto["storyline"][0]
        assert dto["available"] is True and dto["label"] == learner.STORYLINE_LABEL
        assert item["strategy"]["card_key"] == KEY_A
        assert item["obstacle_name"] == vocab.obstacle_name("small_ratio")
        assert item["obstacle_claims"] == [{"text": "The ratio is small."}]
        assert item["concession_claims"] == [{"text": "Higher orders are dropped."}]

    def test_unfrozen_strategy_has_no_key_and_no_name(self):
        cards = {k: v for k, v in ALL.items() if k != KEY_A}
        dto = learner.build_learner_storyline([row()], INDEX, strategy_cards=cards)
        item = dto["storyline"][0]
        assert "strategy" not in item
        assert ALL[KEY_A]["name"] not in json.dumps(dto, ensure_ascii=False)
        assert learner.FACT_STRATEGY_CARD_NOT_FROZEN in dto["facts"]
        assert schema.FACT_CARD_UNAVAILABLE not in item["facts"]
        assert schema.FACT_STRATEGY_UNDECIDED not in item["facts"]
        # 手放すものはカードから引かない（凍結版の無いカードの値を出さない）。
        assert item["concession_name"] == ""

    def test_no_internal_ids_teacher_names_or_numbers(self):
        dto = learner.build_learner_storyline([row(), row(strategy_entry_id=entry_id(KEY_B), id="r2")], INDEX,
                                              strategy_cards=ALL)
        keys = _all_keys(dto)
        for banned in ("stable_key", "claim_id", "step_ref", "reading_id", "decided_by", "created_by", "origin",
                       "origin_label", "status", "status_label", "dismiss_reason", "about", "confidence", "count"):
            assert banned not in keys, banned
        strings = _all_strings(dto)
        assert "teacher-1" not in strings
        assert not any(s.startswith("k1:") for s in strings)
        assert not any(s == INDEX["claims"]["k1:a"]["claim_id"] for s in strings)

    def test_predict_options_need_two_frozen_strategies(self):
        one = learner.build_learner_storyline([row()], INDEX, strategy_cards=ALL)
        assert "predict_options" not in one["storyline"][0]
        two = learner.build_learner_storyline(
            [row(), row(id="r2", strategy_entry_id=entry_id(KEY_B))], INDEX, strategy_cards=ALL
        )
        options = two["storyline"][0]["predict_options"]
        assert [o["name"] for o in options] == sorted(o["name"] for o in options)
        assert {o["card_key"] for o in options} == {KEY_A, KEY_B}
        assert all(set(o) == {"card_key", "name"} for o in options)
        assert all(item["predict_options"] == options for item in two["storyline"])
        assert not ({"answer", "correct", "is_correct", "correct_key"} & _all_keys(two))

    def test_unfrozen_strategies_are_not_options(self):
        cards = {k: v for k, v in ALL.items() if k != KEY_B}
        dto = learner.build_learner_storyline(
            [row(), row(id="r2", strategy_entry_id=entry_id(KEY_B))], INDEX, strategy_cards=cards
        )
        assert all("predict_options" not in item for item in dto["storyline"])

    def test_without_predict(self):
        dto = learner.build_learner_storyline(
            [row(), row(id="r2", strategy_entry_id=entry_id(KEY_B))], INDEX, strategy_cards=ALL, with_predict=False
        )
        assert all("predict_options" not in item for item in dto["storyline"])

    def test_replaced_refs_are_dropped_with_a_fact(self):
        dto = learner.build_learner_storyline([row(obstacle_claim_keys=["k1:gone"])], INDEX, strategy_cards=ALL)
        item = dto["storyline"][0]
        assert item["obstacle_claims"] == []
        assert schema.FACT_REFS_REPLACED in item["facts"]
        assert schema.FACT_OBSTACLE_NOT_STATED in item["facts"]

    def test_methods_only_from_frozen_method_cards(self):
        dto = learner.build_learner_storyline([row()], INDEX, strategy_cards=ALL, method_cards={})
        assert dto["storyline"][0]["methods"] == []


class _NoSQL:
    def execute(self, *_a, **_k):  # pragma: no cover
        raise AssertionError("SQL を出してはいけない")


class TestStorylineGate:
    def test_empty_or_outside_allowed_set_issues_no_sql(self):
        assert learner.learner_storyline(_NoSQL(), DOC, allowed_document_ids=set())["available"] is False
        other = str(uuid.UUID(int=99))
        assert learner.learner_storyline(_NoSQL(), DOC, allowed_document_ids={other})["available"] is False
        assert learner.learner_storyline(_NoSQL(), "not-a-uuid", allowed_document_ids={DOC})["available"] is False

    def test_allowed_set_is_keyword_only(self):
        import inspect

        sig = inspect.signature(learner.learner_storyline)
        assert sig.parameters["allowed_document_ids"].kind is inspect.Parameter.KEYWORD_ONLY

    def test_confirmed_only_status_is_requested(self, monkeypatch):
        seen = {}

        def _load(session, document_id, *, statuses):
            seen["statuses"] = tuple(statuses)
            return []

        monkeypatch.setattr(readings_store, "load_document_readings", _load)
        dto = learner.learner_storyline(object(), DOC, allowed_document_ids={DOC})
        assert dto["available"] is False and seen["statuses"] == (readings_store.STATUS_CONFIRMED,)

    def test_document_ids_helper_issues_no_sql_for_empty(self):
        assert learner.documents_with_storyline(_NoSQL(), document_ids=[]) == set()
        assert readings_store.confirmed_document_ids(_NoSQL(), document_ids=["x"]) == set()


class TestCard:
    def test_unfrozen_card_is_unavailable(self):
        cards = {k: v for k, v in ALL.items() if k != KEY_A}
        dto = learner.build_learner_card(cards, {}, KEY_A, papers=[])
        assert dto == {"available": False, "card_key": KEY_A, "card_ref": None,
                       "facts": [learner.FACT_STRATEGY_NOT_FROZEN]}

    def test_bad_key(self):
        dto = learner.build_learner_card(ALL, {}, "kind:x")
        assert dto["available"] is False and dto["facts"] == [schema.FACT_CARD_KEY_UNKNOWN]

    def test_learner_keys_only_and_frozen_neighbours(self):
        only_a = {KEY_A: ALL[KEY_A]}
        dto = learner.build_learner_card(only_a, {}, KEY_A, papers=[{"document_id": DOC, "title": "論文A"}])
        assert dto["available"] is True
        assert set(dto) <= learner.LEARNER_CARD_KEYS
        for hidden in ("entry_id", "frozen", "origin", "intent", "papers_hidden"):
            assert hidden not in dto
        assert dto["status_label"] == schema.STATUS_LABEL_CONFIRMED
        assert dto["alternatives"] == []
        assert dto["methods"] == [] and dto["methods_facts"] == [learner.FACT_NO_LEARNER_METHODS]
        assert dto["papers"] == [{"document_id": DOC, "title": "論文A"}] and dto["papers_facts"] == []

    def test_no_papers_is_closed_world_for_the_course(self):
        dto = learner.build_learner_card(ALL, {}, KEY_A, papers=[])
        assert dto["papers_facts"] == [learner.FACT_NO_LEARNER_PAPERS]
        assert "このコースの教材の中では" in learner.FACT_NO_LEARNER_PAPERS


class TestServes:
    def test_only_frozen_strategies(self):
        from tests.test_attack_patterns_resolve import method_cards

        kind_key = "kind:approximates.truncate_order"
        mcards = method_cards({kind_key: {"serves": [KEY_A, KEY_B]}})
        both = learner.serves_strategies_for_learner(mcards, ALL, kind_key)
        assert [s["card_key"] for s in both] == [KEY_A, KEY_B]
        only = learner.serves_strategies_for_learner(mcards, {KEY_B: ALL[KEY_B]}, kind_key)
        assert [s["card_key"] for s in only] == [KEY_B]
        assert all(set(s) == {"card_key", "name", "concession_name", "concession_text"} for s in both)


@pytest.mark.parametrize("fact", [
    learner.FACT_STRATEGY_CARD_NOT_FROZEN, learner.FACT_STRATEGY_NOT_FROZEN, learner.FACT_NO_LEARNER_PAPERS,
    learner.FACT_NO_LEARNER_METHODS, learner.FACT_NO_LEARNER_ALTERNATIVES, learner.STORYLINE_LABEL,
])
def test_learner_facts_carry_no_digits(fact):
    assert not any(ch.isdigit() for ch in fact)


class TestConcessionWhenCardNotFrozen:
    """指揮側 f: 未凍結のカードでも、確定した読み取りの実効の手放すものの型（語彙の名前）は出す。"""

    def test_concession_name_from_unfrozen_card(self):
        concession = ALL[KEY_A]["attack_card"]["concession"]
        dto = learner.build_learner_storyline(
            [row()], INDEX, strategy_cards={}, concession_by_entry={entry_id(KEY_A): concession},
        )
        item = dto["storyline"][0]
        assert "strategy" not in item
        assert item["concession_kind"] == concession
        assert item["concession_name"] == vocab.concession_name(concession)
        assert schema.FACT_CONCESSION_FROM_CARD in item["facts"]
        # 攻略の型の名前はどの文字列にも出ない
        assert ALL[KEY_A]["name"] not in _all_strings(dto)

    def test_without_map_concession_stays_empty(self):
        item = learner.build_learner_storyline([row()], INDEX, strategy_cards={})["storyline"][0]
        assert item["concession_name"] == ""

    def test_reading_own_concession_wins(self):
        item = learner.build_learner_storyline(
            [row(concession_kind="nothing")], INDEX, strategy_cards={},
            concession_by_entry={entry_id(KEY_A): ALL[KEY_A]["attack_card"]["concession"]},
        )["storyline"][0]
        assert item["concession_kind"] == "nothing"
        assert schema.FACT_CONCESSION_FROM_CARD not in item["facts"]

    def test_concession_kinds_from_rows_keeps_vocab_only(self):
        rows = [
            {"id": "e1", "body": {"attack_card": {"concession": ALL[KEY_A]["attack_card"]["concession"], "name": "x"}}},
            {"id": "e2", "body": json.dumps({"attack_card": {"concession": "not_a_kind"}})},
            {"id": "e3", "body": {}},
        ]
        out = learner.concession_kinds_from_rows(rows)
        assert out == {"e1": ALL[KEY_A]["attack_card"]["concession"]}


class TestReadingFactsAndMaterial:
    """申し送り c: 手放すものがカード由来なら事実文・材料の切り詰めは DTO の事実文で返す。"""

    def test_reading_dto_adds_concession_from_card_fact(self):
        from core.attack_patterns import derive

        dto = derive.reading_dto(row(), INDEX, strategy_cards=ALL)
        assert dto["concession_from_card"] is True
        assert schema.FACT_CONCESSION_FROM_CARD in dto["facts"]

    def test_material_truncated_fact(self):
        from core.attack_patterns import derive

        out = derive.material_choices({"coverage": {"claims": {"truncated": True}}})
        assert out["truncated"] is True
        assert out["facts"] == [schema.FACT_MATERIAL_TRUNCATED]
        assert derive.material_choices({})["facts"] == []
