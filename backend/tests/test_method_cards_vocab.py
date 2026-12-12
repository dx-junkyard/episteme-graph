"""手法のカード — 語彙のテスト（MC1・§5 / §20.2 / §20.5）。

語彙（``core/method_cards/vocab.py``）⇄ 見本の ``vocab.json`` ⇄ 同梱 JSON のキー一致・字数の上限が見本の
``tools/build.py`` と同じであること・下絵の型名が契約の正本 ``backend/core/method_cards/sketch_contract.json`` と同じであることを固定する。
印の表（JS の ``KIND_MARKS``）との一致は第 2 波（画面）で ``test_method_cards_ui_static.py`` に足す。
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

from core.method_cards import schema, vocab  # noqa: E402
from core.theory_modules.schema import ICON_FAMILIES  # noqa: E402

SAMPLES = ROOT / "docs" / "features" / "samples" / "method_cards"
SEED = BACKEND / "library_common" / "method_cards.json"
FAMILY_KEYS = [fam for fam, _verb in ICON_FAMILIES]
#: §5.2: 型を置く族（線形化・構成・診断・比較には型を置かない）。
FAMILIES_WITH_KINDS = {"defines", "normalizes", "approximates", "substitutes", "solves", "eliminates", "derives", "constrains"}


def test_kind_count_and_uniqueness():
    keys = vocab.kind_keys()
    assert len(keys) == 33
    assert len(set(keys)) == len(keys)
    labels = [row[2] for row in vocab.METHOD_KINDS]
    assert len(set(labels)) == len(labels)


def test_kind_key_prefix_is_its_family_and_families_are_known():
    for kind, family, label, mark in vocab.METHOD_KINDS:
        assert family in FAMILY_KEYS
        assert kind.split(".", 1)[0] == family
        assert label and mark


def test_only_the_declared_families_carry_kinds():
    assert {row[1] for row in vocab.METHOD_KINDS} == FAMILIES_WITH_KINDS


def test_kinds_are_grouped_in_icon_family_order():
    order = [row[1] for row in vocab.METHOD_KINDS]
    seen: list[str] = []
    for fam in order:
        if not seen or seen[-1] != fam:
            assert fam not in seen, "族の型がまとまって並んでいない"
            seen.append(fam)
    assert seen == [f for f in FAMILY_KEYS if f in FAMILIES_WITH_KINDS]


def test_vocab_matches_sample_vocab_json():
    sample = json.loads((SAMPLES / "vocab.json").read_text(encoding="utf-8"))
    expected = {k["key"]: (k["family"], k["label"], k["mark"]) for k in sample["kinds"]}
    actual = {row[0]: (row[1], row[2], row[3]) for row in vocab.METHOD_KINDS}
    assert actual == expected


def test_operation_to_kind_uses_exact_words_in_the_same_family():
    from episteme_graph.agents.component_graph.schema import classify_operation

    assert vocab.OPERATION_TO_KIND == {"apply_definition": "defines.apply_definition"}
    for operation, kind in vocab.OPERATION_TO_KIND.items():
        row = vocab.kind_row(kind)
        assert row is not None
        assert classify_operation(operation)[1] == row[1]


@pytest.mark.parametrize("card_key, seed_key", [
    ("family:approximates", "mc|family|approximates"),
    ("kind:approximates.truncate_order", "mc|kind|approximates.truncate_order"),
    ("named:taylor-expansion", "mc|named|taylor-expansion"),
])
def test_card_key_and_seed_key_roundtrip(card_key, seed_key):
    assert vocab.seed_key_for(card_key) == seed_key
    assert vocab.card_key_for_seed_key(seed_key) == card_key


@pytest.mark.parametrize("bad", ["", "approximates", "named:Bad Slug", "named:", "family:", "kind:"])
def test_malformed_card_keys_have_no_seed_key(bad):
    assert vocab.parse_card_key(bad) is None
    assert vocab.seed_key_for(bad) == ""


@pytest.mark.parametrize("bad", ["", "mc|named|Bad Slug", "mc|named|", "mc|kind|", "family|x", "mc|family"])
def test_malformed_seed_keys_have_no_card_key(bad):
    assert vocab.card_key_for_seed_key(bad) == ""


def test_seed_json_key_set_matches_vocab():
    entries = json.loads(SEED.read_text(encoding="utf-8"))
    keys = [e["body"]["method_card"]["key"] for e in entries]
    expected = [vocab.card_key_for_family(f) for f in FAMILY_KEYS] + [vocab.card_key_for_kind(k) for k in vocab.kind_keys()]
    assert keys == expected
    assert len(entries) == 45
    for entry in entries:
        assert entry["seed_key"] == vocab.seed_key_for(entry["body"]["method_card"]["key"])


def test_kind_card_names_match_vocab_labels():
    entries = json.loads(SEED.read_text(encoding="utf-8"))
    for entry in entries:
        key = entry["body"]["method_card"]["key"]
        parsed = vocab.parse_card_key(key)
        if parsed and parsed[0] == vocab.LEVEL_KIND:
            assert entry["name"] == vocab.kind_row(parsed[1])[2]


def test_text_limits_match_sample_build_script():
    src = (SAMPLES / "tools" / "build.py").read_text(encoding="utf-8")
    limits = eval(re.search(r"^LIMITS = (\{.*\})$", src, re.M).group(1))  # noqa: S307 — リポジトリ内の定数
    names = eval(re.search(r"^NAME_MAX = (\{.*\})$", src, re.M).group(1))  # noqa: S307
    assert schema.TEXT_LIMITS == limits
    assert schema.NAME_MAX == names
    assert "len(t) > 14 or len(d) > 44" in src
    assert (schema.GLOSSARY_TERM_MAX, schema.GLOSSARY_GLOSS_MAX) == (14, 44)
    assert "(40 if \"$\" in x else 18)" in src
    assert (schema.SKETCH_LABEL_MATH_MAX, schema.SKETCH_LABEL_MAX) == (40, 18)


def test_sketch_types_match_contract():
    contract = json.loads(
        (Path(__file__).resolve().parents[1] / "core" / "method_cards" / "sketch_contract.json").read_text(encoding="utf-8")
    )
    assert schema.SKETCH_TYPES == {t["type"] for t in contract["types"]}


def test_vocab_has_no_domain_words():
    # MC1: 型の語彙に分野の語（特定の理論・手法の固有名）を入れない。代表的な語で見張る。
    text = " ".join(row[2] for row in vocab.METHOD_KINDS)
    for word in ("くりこみ", "テイラー", "ゼルドビッチ", "宇宙", "粒子", "重力"):
        assert word not in text
