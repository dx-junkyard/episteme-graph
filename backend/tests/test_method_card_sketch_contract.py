"""手法のカードの下絵 — 契約の正本と検査（``method_cards_design.md`` §24 SK1 / SK4）。

固定すること:

1. 契約の正本は ``backend/core/method_cards/sketch_contract.json`` だけ（見本フォルダに写しが無い）。
2. 全 30 型が ``label`` / ``use_when`` / ``draws`` / ``slots`` を持ち、分野の語を含まない。
3. ``schema.SKETCH_TYPES`` は契約から導かれ、描画 ``method-card-sketch.js`` の ``TYPE_NAMES`` と同じ型・同じ並び。
4. ``schema.Sketch`` が 型に無い欄・欄の種類の違い・配列の要素の語彙外・配列の個数の範囲外（``slot_counts``）・
   整数の範囲外（``slot_ranges``）・型に無い選択肢・選択肢の語彙外の値を拒む。
5. 同梱の全カードの下絵が検査を通る（組み立てスクリプトは独自の検査を持たず schema に委譲する）。
6. ``sketch_contract`` は ``schema`` を import しない（循環を作らない）・FastAPI / sqlalchemy / LLM を import しない。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.method_cards import schema, sketch_contract  # noqa: E402

CONTRACT_PATH = BACKEND / "core" / "method_cards" / "sketch_contract.json"
CONTRACT = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
SKETCH_JS = (ROOT / "frontend" / "public" / "js" / "method-card-sketch.js").read_text(encoding="utf-8")
BUNDLE_FILES = ("method_cards.json", "method_cards_named.json")


def _bundled_sketches():
    for name in BUNDLE_FILES:
        for entry in json.loads((BACKEND / "library_common" / name).read_text(encoding="utf-8")):
            sketch = entry["body"]["method_card"]["card"].get("sketch")
            if sketch:
                yield entry["seed_key"], sketch


class TestCanonicalSource:
    def test_contract_lives_in_backend_only(self):
        assert CONTRACT_PATH.exists()
        assert sketch_contract.CONTRACT_PATH == CONTRACT_PATH
        assert not (ROOT / "docs" / "features" / "samples" / "method_cards" / "sketch_contract.json").exists()

    def test_seed_script_and_sample_tools_read_backend_contract(self):
        seed_src = (BACKEND / "scripts" / "build_method_card_seed.py").read_text(encoding="utf-8")
        assert "_check_sketch_contract" not in seed_src
        assert 'SAMPLES / "sketch_contract.json"' not in seed_src
        tool_src = (ROOT / "docs" / "features" / "samples" / "method_cards" / "tools" / "build.py").read_text(encoding="utf-8")
        assert '"backend" / "core" / "method_cards" / "sketch_contract.json"' in tool_src
        assert 'HERE / "sketch_contract.json"' not in tool_src

    def test_contract_module_is_pure_and_does_not_import_schema(self):
        src = (BACKEND / "core" / "method_cards" / "sketch_contract.py").read_text(encoding="utf-8")
        code = "\n".join(line for line in src.splitlines() if line.startswith(("import ", "from ")))
        for word in ("fastapi", "sqlalchemy", "pydantic", "core.llm", "method_cards.schema", "method_cards import schema"):
            assert word not in code, word


class TestContractShape:
    def test_thirty_types_with_names_and_use_when(self):
        types = CONTRACT["types"]
        assert len(types) == 30
        assert len({t["type"] for t in types}) == 30
        for t in types:
            assert t["label"] and len(t["label"]) <= 16, t["type"]
            assert t["use_when"].endswith("とき"), t["type"]
            assert t["draws"], t["type"]
            assert isinstance(t["slots"], dict) and t["slots"], t["type"]

    def test_labels_are_unique(self):
        labels = [t["label"] for t in CONTRACT["types"]]
        assert len(set(labels)) == len(labels)

    def test_slot_kinds_and_values_refer_to_existing_slots(self):
        for t in CONTRACT["types"]:
            for slot, kind in (t.get("slot_kinds") or {}).items():
                assert slot in t["slots"], (t["type"], slot)
                assert kind in sketch_contract.SLOT_KINDS and kind != sketch_contract.SLOT_KIND_TEXT
            for slot, values in (t.get("slot_values") or {}).items():
                assert sketch_contract.slot_kind(t, slot) == sketch_contract.SLOT_KIND_LIST, (t["type"], slot)
                assert values and all(isinstance(v, str) for v in values)

    def test_counts_and_ranges_refer_to_the_right_slot_kinds(self):
        for t in CONTRACT["types"]:
            for slot, pair in (t.get("slot_counts") or {}).items():
                assert sketch_contract.slot_kind(t, slot) == sketch_contract.SLOT_KIND_LIST, (t["type"], slot)
                assert isinstance(pair, list) and len(pair) == 2 and isinstance(pair[0], int), (t["type"], slot)
            for slot, pair in (t.get("slot_ranges") or {}).items():
                assert sketch_contract.slot_kind(t, slot) == sketch_contract.SLOT_KIND_INTEGER, (t["type"], slot)
                assert isinstance(pair, list) and len(pair) == 2 and isinstance(pair[0], int), (t["type"], slot)
            for slot, kind in (t.get("slot_kinds") or {}).items():
                # 配列の欄は個数の範囲を、整数の欄は値の範囲を宣言する
                if kind == sketch_contract.SLOT_KIND_LIST:
                    assert slot in (t.get("slot_counts") or {}), (t["type"], slot)
                else:
                    assert slot in (t.get("slot_ranges") or {}), (t["type"], slot)

    def test_option_note_mentions_every_option_value(self):
        for t in CONTRACT["types"]:
            for option, values in (t.get("options") or {}).items():
                note = t.get("option_note") or ""
                for value in values:
                    assert value in note, (t["type"], option, value)

    def test_list_slots_are_the_ones_the_renderer_reads_as_arrays(self):
        # 描画が arr(L.xxx) で読む欄 = 契約の list 欄（型ごと）。
        parts = re.split(r"\n  T\.(\w+) = function", SKETCH_JS)
        rendered = {}
        for i in range(1, len(parts), 2):
            body = parts[i + 1].split("var TYPE_NAMES")[0]
            rendered[parts[i]] = set(re.findall(r"arr\(L\.(\w+)", body))
        for t in CONTRACT["types"]:
            lists = {s for s, k in (t.get("slot_kinds") or {}).items() if k == sketch_contract.SLOT_KIND_LIST}
            assert lists == rendered.get(t["type"], set()), t["type"]

    def test_renderer_reads_only_contract_slots_and_options(self):
        parts = re.split(r"\n  T\.(\w+) = function", SKETCH_JS)
        by_type = {t["type"]: t for t in CONTRACT["types"]}
        for i in range(1, len(parts), 2):
            name, body = parts[i], parts[i + 1].split("var TYPE_NAMES")[0]
            spec = by_type[name]
            assert set(re.findall(r"L\.(\w+)", body)) == set(spec["slots"]), name
            assert set(re.findall(r"opt\.(\w+)", body)) == set(spec.get("options") or {}), name

    def test_no_domain_words(self):
        text = json.dumps(CONTRACT, ensure_ascii=False)
        for word in ("くりこみ", "テイラー", "宇宙", "粒子", "重力", "量子", "銀河", "素粒子", "光子"):
            assert word not in text, word


class TestTypesAgree:
    def test_schema_types_derive_from_contract(self):
        assert schema.SKETCH_TYPES == frozenset(t["type"] for t in CONTRACT["types"])
        assert sketch_contract.sketch_type_names() == tuple(t["type"] for t in CONTRACT["types"])

    def test_js_type_names_match_contract_in_order(self):
        match = re.search(r"var TYPE_NAMES = \[(.*?)\];", SKETCH_JS, re.S)
        assert match
        assert re.findall(r'"([a-z_]+)"', match.group(1)) == list(sketch_contract.sketch_type_names())

    def test_label_limits_come_from_contract_module(self):
        assert schema.SKETCH_LABEL_MAX == sketch_contract.SKETCH_LABEL_MAX == 18
        assert schema.SKETCH_LABEL_MATH_MAX == sketch_contract.SKETCH_LABEL_MATH_MAX == 40


class TestSketchValidation:
    def _ok(self, **kw):
        return schema.Sketch.model_validate({"type": "terms_drop", "labels": {}, "options": {}, **kw})

    def test_valid_sketch_passes(self):
        self._ok(labels={"terms": ["$a$", "$b$"], "drop_from": 2, "keep": "残す"})

    @pytest.mark.parametrize(
        "sketch",
        [
            {"type": "terms_drop", "labels": {"unknown": "x"}},
            {"type": "terms_drop", "labels": {"terms": "a + b"}},
            {"type": "terms_drop", "labels": {"terms": ["a", 3]}},
            {"type": "terms_drop", "labels": {"drop_from": "2"}},
            {"type": "terms_drop", "labels": {"drop_from": True}},
            {"type": "terms_drop", "labels": {"keep": ["残す"]}},
            {"type": "terms_drop", "options": {"shape": "line"}},
            {"type": "approx_window", "options": {"shape": "zigzag"}},
            {"type": "combine_blocks", "labels": {"ops": ["%"]}},
            {"type": "terms_drop", "labels": {"terms": ["a"]}},
            {"type": "terms_drop", "labels": {"terms": ["a", "b", "c", "d", "e", "f"]}},
            {"type": "terms_drop", "labels": {"terms": ["a", "b", "c"], "drop_from": 1}},
            {"type": "terms_drop", "labels": {"terms": ["a", "b", "c"], "drop_from": 4}},
            {"type": "split_parts", "labels": {"parts": ["a", "b", "c", "d"]}},
            {"type": "principle_branch", "labels": {"results": ["a", "b", "c"]}},
            {"type": "steps_chain", "labels": {"boxes": ["a", "b", "c"], "moves": ["1", "2", "3"]}},
            {"type": "combine_blocks", "labels": {"parts": ["a", "b"], "ops": ["+", "×"]}},
            {"type": "cancel_pair", "labels": {"row1": ["a", "b", "c"], "row2": ["a", "b"], "cancel": 3}},
            {"type": "ladder_orders", "labels": {"steps": ["a", "b", "c", "d", "e"]}},
            {"type": "split_parts", "options": {"join": "union"}},
            {"type": "no_such_type"},
        ],
    )
    def test_contract_violations_are_rejected(self, sketch):
        with pytest.raises(ValueError):
            schema.Sketch.model_validate({"labels": {}, "options": {}, **sketch})

    def test_card_body_validation_uses_the_same_check(self):
        name, entry = next(
            (e["seed_key"], e) for e in json.loads((BACKEND / "library_common" / "method_cards.json").read_text(encoding="utf-8"))
            if e["body"]["method_card"]["card"].get("sketch")
        )
        body = json.loads(json.dumps(entry["body"]["method_card"]))
        body["card"]["sketch"]["labels"]["not_a_slot"] = "x"
        with pytest.raises(ValueError):
            schema.validate_method_card_body(body)

    @pytest.mark.parametrize(
        "sketch",
        [
            {"type": "split_parts", "labels": {"parts": ["a", "b"]}, "options": {"join": "product"}},
            {"type": "steps_chain", "labels": {"boxes": ["a", "b", "c", "d"], "moves": ["1"], "loop_label": "x"},
             "options": {"loop": "back"}},
            {"type": "principle_branch", "labels": {"results": ["a"]}, "options": {"mark": "turn"}},
            {"type": "two_forms", "options": {"relation": "equal"}},
            {"type": "curve_root", "options": {"level": "zero"}},
            {"type": "points_mean", "options": {"weights": "varied"}},
            {"type": "area_integral", "options": {"range": "to_infinity"}},
            {"type": "compare_bars", "options": {"scale": "orders"}},
            {"type": "transform_pair", "options": {"spectrum": "curve"}},
            {"type": "cancel_pair", "labels": {"row1": ["a", "b", "c"], "row2": ["a", "b"], "cancel": 2}},
            {"type": "terms_drop", "labels": {"drop_from": 3}},
        ],
    )
    def test_added_options_and_bounds_pass(self, sketch):
        schema.Sketch.model_validate({"labels": {}, "options": {}, **sketch})

    def test_problems_list_is_empty_for_valid(self):
        assert sketch_contract.sketch_problems("ruler_rescale", {"top": "a"}, {"ratio": "one_and_half"}) == []

    def test_terms_drop_rhs_lowers_the_term_limit(self):
        # 右辺の札があるときの項は 4 個まで（"5-rhs"）。右辺が無ければ 5 個まで。
        five = ["a", "b", "c", "d", "e"]
        assert sketch_contract.sketch_problems("terms_drop", {"terms": five, "drop_from": 2}, {}) == []
        assert sketch_contract.sketch_problems("terms_drop", {"terms": five[:4], "drop_from": 2, "rhs": "S"}, {}) == []
        assert sketch_contract.sketch_problems("terms_drop", {"terms": five, "drop_from": 2, "rhs": "S"}, {})
        assert sketch_contract.sketch_problems("terms_drop", {"terms": five, "drop_from": 2, "rhs": " "}, {}) == []


def test_every_bundled_sketch_passes():
    count = 0
    for seed_key, sketch in _bundled_sketches():
        schema.Sketch.model_validate(sketch)
        assert sketch_contract.sketch_problems(sketch["type"], sketch.get("labels"), sketch.get("options")) == [], seed_key
        count += 1
    assert count > 0
