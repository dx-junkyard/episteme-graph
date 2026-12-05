"""攻略の型のライブラリ — カードの形・同梱 JSON・手法のカードの欄 2 つのテスト（§5.2 / §6）。"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(ROOT / "src"), str(BACKEND / "scripts")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.attack_patterns import schema, vocab  # noqa: E402
from core.method_cards import schema as mc_schema  # noqa: E402

SEED = BACKEND / "library_common" / "attack_cards.json"
METHOD_SEEDS = (BACKEND / "library_common" / "method_cards.json", BACKEND / "library_common" / "method_cards_named.json")


def _entries() -> list[dict]:
    return json.loads(SEED.read_text(encoding="utf-8"))


def _body(**override) -> dict:
    body = copy.deepcopy(_entries()[0]["body"]["attack_card"])
    body.update(override)
    return body


class TestBundledJson:
    def test_has_23_cards_with_unique_keys(self):
        entries = _entries()
        assert len(entries) == 23
        keys = [e["body"]["attack_card"]["key"] for e in entries]
        assert len(set(keys)) == len(keys)
        assert len({e["seed_key"] for e in entries}) == 23

    def test_every_card_passes_the_schema_and_is_a_candidate(self):
        for entry in _entries():
            key = entry["body"]["attack_card"]["key"]
            assert entry["entry_type"] == "strategy"
            assert entry["review_status"] == "candidate"
            assert entry["seed_key"] == vocab.seed_key_for(key)
            assert schema.validate_attack_card_body(entry["body"]["attack_card"]) == entry["body"]["attack_card"]
            schema.validate_card_name(entry["name"])

    def test_nothing_cards_say_nothing_is_given_up(self):
        nothing = [e for e in _entries() if e["body"]["attack_card"]["concession"] == "nothing"]
        assert nothing
        for entry in nothing:
            assert schema.NOTHING_PHRASE in entry["body"]["attack_card"]["pays_line"]

    def test_json_is_regenerated_from_the_draft(self):
        import build_attack_card_seed as builder

        entries, problems = builder.build_entries()
        assert problems == []
        assert builder.render(entries) == SEED.read_text(encoding="utf-8")


class TestSchema:
    def test_rejects_unknown_obstacle_and_other(self):
        for bad in (["nope"], ["other"], ["small_ratio", "small_ratio"], ["small_ratio", "unknown_part", "too_costly"]):
            with pytest.raises(ValueError):
                schema.validate_attack_card_body(_body(obstacles=bad))

    def test_empty_obstacles_is_allowed(self):
        assert schema.validate_attack_card_body(_body(obstacles=[]))["obstacles"] == []

    def test_rejects_unknown_concession(self):
        with pytest.raises(ValueError):
            schema.validate_attack_card_body(_body(concession="everything"))

    def test_nothing_requires_the_phrase(self):
        with pytest.raises(ValueError):
            schema.validate_attack_card_body(_body(concession="nothing", pays_line="細部が落ちる。"))
        ok = schema.validate_attack_card_body(_body(concession="nothing", pays_line="打ち消しが厳密なら何も手放さない。"))
        assert ok["concession"] == "nothing"

    def test_rejects_internal_ids_numbers_and_long_text(self):
        for field, value in (
            ("move_line", "eq_op_12 を消す。"),
            ("pays_line", "誤差が 3% 残る。"),
            ("tell_line", "あ" * 200),
        ):
            with pytest.raises(ValueError):
                schema.validate_attack_card_body(_body(**{field: value}))

    def test_rejects_bad_key_and_extra_fields(self):
        with pytest.raises(ValueError):
            schema.validate_attack_card_body(_body(key="kind:approximates.truncate_order"))
        with pytest.raises(ValueError):
            schema.validate_attack_card_body(_body(score=1))


class TestMethodCardFields:
    def _kind_body(self, **extra):
        entry = json.loads(METHOD_SEEDS[0].read_text(encoding="utf-8"))
        kind = next(e for e in entry if e["body"]["method_card"]["level"] == "kind")
        body = copy.deepcopy(kind["body"]["method_card"])
        body.pop("concession", None)
        body.pop("serves", None)
        body.update(extra)
        return body

    def test_concession_and_serves_are_optional_and_validated(self):
        base = mc_schema.validate_method_card_body(self._kind_body())
        assert "concession" not in base and "serves" not in base
        ok = mc_schema.validate_method_card_body(
            self._kind_body(concession="detail", serves=["strategy:truncate-expansion"])
        )
        assert ok["concession"] == "detail" and ok["serves"] == ["strategy:truncate-expansion"]
        assert "serves" not in mc_schema.validate_method_card_body(self._kind_body(serves=[]))
        for bad in (
            {"concession": "everything"},
            {"serves": ["kind:approximates.truncate_order"]},
            {"serves": ["strategy:a", "strategy:b", "strategy:c"]},
        ):
            with pytest.raises(ValueError):
                mc_schema.validate_method_card_body(self._kind_body(**bad))

    def test_family_cards_do_not_take_serves(self):
        entry = json.loads(METHOD_SEEDS[0].read_text(encoding="utf-8"))
        family = copy.deepcopy(next(e for e in entry if e["body"]["method_card"]["level"] == "family")["body"]["method_card"])
        family["serves"] = ["strategy:truncate-expansion"]
        with pytest.raises(ValueError):
            mc_schema.validate_method_card_body(family)

    def test_bundled_method_cards_tags_are_consistent(self):
        """同梱の手法のカード: nothing の loses の書き出し・serves は同梱の攻略の型だけ・族には付けない。"""
        strategy_keys = {e["body"]["attack_card"]["key"] for e in _entries()}
        for path in METHOD_SEEDS:
            for entry in json.loads(path.read_text(encoding="utf-8")):
                method_card = entry["body"]["method_card"]
                if method_card.get("concession") == "nothing":
                    assert method_card["card"]["loses"].startswith("何も失われない"), method_card["key"]
                for target in method_card.get("serves") or []:
                    assert target in strategy_keys, (method_card["key"], target)
                if method_card["level"] == "family":
                    assert not method_card.get("serves"), method_card["key"]

    def test_builder_without_tags_file_has_no_attack_fields(self):
        import build_method_card_seed as builder

        entries, problems = builder.build_entries({})
        named, named_problems = builder.build_named_entries({})
        assert problems == [] and named_problems == []
        for entry in entries + named:
            assert "concession" not in entry["body"]["method_card"]
            assert "serves" not in entry["body"]["method_card"]

    def test_builder_merges_tags_and_warns(self, tmp_path):
        import build_method_card_seed as builder

        tags = {
            "kind:approximates.truncate_order": {"concession": "detail", "serves": ["strategy:truncate-expansion"]},
            "kind:defines.as_combination": {"concession": "nothing"},
            "kind:missing.card": {"concession": "detail"},
        }
        entries, problems = builder.build_entries(tags)
        assert problems == []
        by_key = {e["body"]["method_card"]["key"]: e["body"]["method_card"] for e in entries}
        assert by_key["kind:approximates.truncate_order"]["serves"] == ["strategy:truncate-expansion"]
        warnings = builder.tag_warnings(entries, tags)
        assert any("kind:missing.card" in w for w in warnings)
        loses = by_key["kind:defines.as_combination"]["card"]["loses"]
        if not loses.startswith("何も失われない"):
            assert any("kind:defines.as_combination" in w for w in warnings)
