"""攻略の型のライブラリ — 解決器と DTO のテスト（§6 / §8・純関数・実 DB 不使用）。"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.attack_patterns import projection, resolve, schema, store, vocab  # noqa: E402
from core.method_cards import projection as mc_projection  # noqa: E402
from core.method_cards import store as mc_store  # noqa: E402

SEED = BACKEND / "library_common" / "attack_cards.json"
METHOD_SEED = BACKEND / "library_common" / "method_cards.json"
NAMED_SEED = BACKEND / "library_common" / "method_cards_named.json"


def strategy_cards() -> dict:
    out = {}
    for i, entry in enumerate(json.loads(SEED.read_text(encoding="utf-8"))):
        row = store.card_row({
            "id": f"ak-{i}", "name": entry["name"], "summary": entry["summary"], "body": entry["body"],
            "review_status": "candidate", "latest_version_no": 0, "candidate_key": entry["seed_key"],
        })
        out[row["card_key"]] = row
    return out


def method_cards(tags: dict | None = None) -> dict:
    """同梱の手法のカード（タグは同梱 JSON の値を消してから ``tags`` で置き直す — テストを同梱の値に依存させない）。"""
    out = {}
    entries = json.loads(METHOD_SEED.read_text(encoding="utf-8")) + json.loads(NAMED_SEED.read_text(encoding="utf-8"))
    for i, entry in enumerate(entries):
        body = copy.deepcopy(entry["body"])
        # 欄を空で明示する（欄そのものを消すと、読み時に同梱 JSON の値が補われる — bundled_defaults）。
        body["method_card"]["serves"] = []
        body["method_card"]["concession"] = ""
        body["method_card"].update((tags or {}).get(body["method_card"]["key"], {}))
        row = mc_store.card_row({
            "id": f"mc-{i}", "name": entry["name"], "summary": entry["summary"], "body": body,
            "review_status": "candidate", "latest_version_no": 0, "candidate_key": entry["seed_key"],
        })
        out[row["card_key"]] = row
    return out


def _named_under(cards: dict, parent: str) -> str:
    return next(k for k, r in cards.items() if k.startswith("named:") and r["method_card"].get("parent") == parent)


TAGS = {
    "kind:approximates.truncate_order": {"concession": "detail", "serves": ["strategy:truncate-expansion"]},
    "kind:approximates.neglect_term": {"concession": "detail", "serves": ["strategy:drop-small-terms", "strategy:missing"]},
}


class TestStore:
    def test_card_row_takes_key_from_body_or_candidate_key(self):
        entry = json.loads(SEED.read_text(encoding="utf-8"))[0]
        body = copy.deepcopy(entry["body"])
        body["attack_card"].pop("key")
        row = store.card_row({"id": "x", "name": entry["name"], "body": body, "candidate_key": entry["seed_key"]})
        assert row["card_key"] == "strategy:truncate-expansion"
        row = store.card_row({"id": "x", "name": "n", "body": entry["body"], "candidate_key": None})
        assert row["card_key"] == "strategy:truncate-expansion"

    def test_invalid_body_is_skipped(self):
        assert store.card_row({"id": "x", "name": "n", "body": {"attack_card": {"key": "strategy:a"}}}) is None
        assert store.card_row({"id": "x", "name": "n", "body": {"method_card": {}}}) is None

    def test_load_cards_reads_strategy_entries_only(self):
        captured = {}

        class _Result:
            def mappings(self):
                return self

            def fetchall(self):
                return []

        class _Session:
            def execute(self, sql, params):
                captured["sql"] = str(sql)
                captured["params"] = params
                return _Result()

        assert store.load_cards(_Session()) == {}
        assert captured["params"] == {"entry_type": "strategy"}
        assert "review_status <> 'dismissed'" in captured["sql"]
        for verb in ("DELETE ", "UPDATE ", "INSERT "):
            assert verb not in captured["sql"].upper()


class TestMethodToStrategy:
    def test_strategies_for_kind(self):
        refs = resolve.strategies_for_method("kind:approximates.truncate_order", method_cards(TAGS), strategy_cards())
        assert [r["card_key"] for r in refs] == ["strategy:truncate-expansion"]
        assert refs[0]["concession_name"] == "細部を手放す"

    def test_missing_strategy_is_dropped(self):
        refs = resolve.strategies_for_method("kind:approximates.neglect_term", method_cards(TAGS), strategy_cards())
        assert [r["card_key"] for r in refs] == ["strategy:drop-small-terms"]

    def test_named_inherits_parent_serves_when_absent(self):
        cards = method_cards(TAGS)
        named = _named_under(cards, "kind:approximates.truncate_order")
        assert resolve.effective_serves(cards, named) == ["strategy:truncate-expansion"]
        assert resolve.serves_inherited(cards, named) is True
        own = method_cards({**TAGS, named: {"serves": ["strategy:restrict-scope"]}})
        assert resolve.effective_serves(own, named) == ["strategy:restrict-scope"]
        assert resolve.serves_inherited(own, named) is False

    def test_family_cards_serve_nothing(self):
        assert resolve.effective_serves(method_cards(TAGS), "family:approximates") == []

    def test_methods_for_strategy_lists_kinds_then_inherited_named(self):
        cards = method_cards(TAGS)
        refs = resolve.methods_for_strategy("strategy:truncate-expansion", cards)
        assert refs[0]["card_key"] == "kind:approximates.truncate_order"
        assert refs[0]["inherited"] is False
        named = [r for r in refs if r["level"] == "named"]
        assert named and all(r["inherited"] for r in named)
        assert resolve.methods_for_strategy("kind:x", cards) == []


class TestTable:
    def test_rows_per_obstacle_and_any_obstacle(self):
        table = projection.build_table(strategy_cards())
        assert [r["obstacle_key"] for r in table["rows"]] == [k for k in vocab.obstacle_keys() if k != "other"]
        small = next(r for r in table["rows"] if r["obstacle_key"] == "small_ratio")
        assert {s["card_key"] for s in small["strategies"]} == {"strategy:truncate-expansion", "strategy:drop-small-terms"}
        assert all(r["papers"] == [] for r in table["rows"])
        any_keys = {s["card_key"] for s in table["any_obstacle"]["strategies"]}
        assert any_keys == {
            "strategy:rechoose-representation", "strategy:simple-configuration",
            "strategy:restrict-scope", "strategy:solve-numerically",
        }
        assert table["any_obstacle"]["name"] == "どの妨げにも使われる"
        assert len(table["vocab"]["obstacle_kinds"]) == 12

    def test_row_without_cards_has_a_fact(self):
        cards = {k: v for k, v in strategy_cards().items() if "small_ratio" not in v["attack_card"]["obstacles"]}
        small = next(r for r in projection.build_table(cards)["rows"] if r["obstacle_key"] == "small_ratio")
        assert small["strategies"] == [] and small["facts"] == [schema.FACT_NO_CARD_FOR_OBSTACLE]
        assert projection.build_table({})["facts"] == [schema.FACT_NO_CARDS]


class TestCardDto:
    def test_card_dto(self):
        dto = projection.build_card_dto(strategy_cards(), method_cards(TAGS), "strategy:truncate-expansion")
        assert dto["available"] is True
        assert dto["obstacles"][0]["name"] == "小さい比がある" and dto["obstacles"][0]["tell"]
        assert dto["concession_name"] == "細部を手放す"
        assert dto["methods"][0]["card_key"] == "kind:approximates.truncate_order"
        assert [a["card_key"] for a in dto["alternatives"]] == ["strategy:drop-small-terms"]
        assert dto["papers"] == []
        assert "intent" not in json.dumps(dto, ensure_ascii=False)

    def test_any_obstacle_card_has_no_alternatives(self):
        dto = projection.build_card_dto(strategy_cards(), {}, "strategy:restrict-scope")
        assert dto["any_obstacle"] is True and dto["alternatives"] == []
        assert schema.FACT_ANY_OBSTACLE in dto["facts"]
        assert dto["methods_facts"] == [schema.FACT_NO_METHODS]
        # 申し送り d: 妨げが空のときの段の名前は攻略の表の any_obstacle.name と同じ文字列
        assert dto["any_obstacle_name"] == projection.build_table(strategy_cards())["any_obstacle"]["name"]

    def test_any_obstacle_name_empty_when_obstacles(self):
        dto = projection.build_card_dto(strategy_cards(), {}, "strategy:truncate-expansion")
        assert dto["any_obstacle_name"] == ""

    def test_unavailable(self):
        assert projection.build_card_dto({}, {}, "strategy:nope")["facts"] == [schema.FACT_CARD_UNAVAILABLE]
        assert projection.build_card_dto({}, {}, "kind:x")["facts"] == [schema.FACT_CARD_KEY_UNKNOWN]


class TestMethodCardDto:
    def test_method_card_dto_has_strategy_fields(self):
        cards = method_cards(TAGS)
        dto = mc_projection.build_card_dto(cards, "kind:approximates.truncate_order", strategy_cards())
        assert dto["concession"] == "detail" and dto["concession_name"] == "細部を手放す"
        assert dto["serves_strategies"] == [{
            "card_key": "strategy:truncate-expansion", "name": "小さい量のべきで展開して止める",
            "concession_name": "細部を手放す",
            "concession_varies": False, "concession_text": "細部を手放す",
        }]
        named = _named_under(cards, "kind:approximates.truncate_order")
        named_dto = mc_projection.build_card_dto(cards, named, strategy_cards())
        assert [s["card_key"] for s in named_dto["serves_strategies"]] == ["strategy:truncate-expansion"]
        assert named_dto["concession"] == ""  # concession は引き継がない

    def test_without_strategy_cards_fields_are_empty(self):
        dto = mc_projection.build_card_dto(method_cards(TAGS), "kind:approximates.truncate_order")
        assert dto["serves_strategies"] == [] and dto["concession_name"] == "細部を手放す"


class TestReverseLookup:
    def _material(self, **extra):
        return {
            "steps": [
                {"agent_derivation_id": "d1", "agent_step_id": "d1:s1", "operation": "truncate_series"},
                {"agent_derivation_id": "d1", "agent_step_id": "d1:s2", "operation": "define_quantity"},
            ],
            "readings": {}, "links": {}, **extra,
        }

    def test_confirmed_reading_reaches_strategy(self):
        reading = {"status": "confirmed", "family": "approximates", "kind_key": "approximates.truncate_order"}
        items = resolve.reverse_lookup(
            self._material(readings={"d1:s1": reading}), method_cards(TAGS), strategy_cards()
        )
        assert [i["strategy"]["card_key"] for i in items] == ["strategy:truncate-expansion"]
        assert items[0]["methods"][0]["reading"] == "confirmed"
        assert items[0]["step_keys"] == ["d1:s1"]

    def test_family_only_steps_give_nothing(self):
        assert resolve.reverse_lookup(self._material(), method_cards(TAGS), strategy_cards()) == []

    def test_readings_dto_shape(self):
        dto = projection.build_readings_dto([])
        assert set(dto) == {"storyline", "readings", "reverse_lookup", "reverse_lookup_label", "facts"}
        assert dto["reverse_lookup_label"] == "手法からの逆引き（論文の文との対応は未確認）"
        assert schema.FACT_REVERSE_EMPTY in dto["facts"]
        assert schema.FACT_REVERSE_NO_STEPS in projection.build_readings_dto([], has_steps=False)["facts"]
        assert schema.FACT_REVERSE_UNAVAILABLE in projection.build_readings_dto([], reverse_failed=True)["facts"]
