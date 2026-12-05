"""手法のカード Phase 3 — 同梱の名前のある手法の原案 60 枚（§22.1）。"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.method_cards import schema, vocab  # noqa: E402

NAMED_SEED = BACKEND / "library_common" / "method_cards_named.json"
SEED = BACKEND / "library_common" / "method_cards.json"
SCRIPT = BACKEND / "scripts" / "build_method_card_seed.py"


@pytest.fixture(scope="module")
def entries():
    return json.loads(NAMED_SEED.read_text(encoding="utf-8"))


def test_sixty_candidates_with_named_seed_keys(entries):
    assert len(entries) == 60
    keys = [e["seed_key"] for e in entries]
    assert len(set(keys)) == 60
    for entry in entries:
        assert entry["seed_key"].startswith("mc|named|")
        assert entry["review_status"] == "candidate"  # 候補で入る（凍結しない）
        assert entry["entry_type"] == "method"
        card_key = vocab.card_key_for_seed_key(entry["seed_key"])
        assert card_key == entry["body"]["method_card"]["key"]
        assert vocab.parse_card_key(card_key)[0] == vocab.LEVEL_NAMED


def test_parents_are_in_vocab(entries):
    """親は同じ族の型（METHOD_KINDS）か、型を置かない場合の同じ族のカード。"""
    kind_parents = 0
    for entry in entries:
        body = entry["body"]["method_card"]
        assert schema.named_parent_is_valid(body["parent"], body["family"]), entry["seed_key"]
        level, rest = vocab.parse_card_key(body["parent"])
        if level == vocab.LEVEL_KIND:
            assert vocab.kind_row(rest) is not None
            kind_parents += 1
    assert kind_parents >= 50


def test_every_body_passes_the_schema(entries):
    for entry in entries:
        normalized = schema.validate_method_card_body(entry["body"]["method_card"])
        assert normalized == entry["body"]["method_card"]
        schema.validate_card_name(vocab.LEVEL_NAMED, entry["name"])
        assert schema.validate_aliases(entry["aliases"]) == entry["aliases"]


def test_examples_are_not_bundled_and_compare_with_is_normalized(entries):
    for entry in entries:
        body = entry["body"]["method_card"]
        assert "examples" not in body
        assert "examples" not in entry
        assert "origin" not in body  # 同梱の原案は origin を持たない（§22.1 の出所ラベル）
        for item in body.get("compare_with") or []:
            assert set(item) == {"key", "line"}
            assert vocab.parse_card_key(item["key"]) is not None


def test_named_compare_targets_exist(entries):
    keys = {e["body"]["method_card"]["key"] for e in entries}
    for entry in entries:
        for item in entry["body"]["method_card"].get("compare_with") or []:
            if item["key"].startswith("named:"):
                assert item["key"] in keys


def test_phase1_seed_is_unchanged():
    data = json.loads(SEED.read_text(encoding="utf-8"))
    assert len(data) == 45
    assert not any(e["seed_key"].startswith("mc|named|") for e in data)


def test_build_script_check_passes():
    proc = subprocess.run(
        [sys.executable, str(SCRIPT), "--check"], capture_output=True, text=True, cwd=str(ROOT), check=False,
    )
    assert proc.returncode == 0, proc.stderr
    assert "method_cards_named.json 60 cards" in proc.stdout


def test_seed_import_passes_aliases_and_keeps_candidates_unfrozen():
    """seed.py は aliases を create_entry に渡し、候補は凍結しない（既存の取り込みの経路のまま）。"""
    src = (BACKEND / "core" / "library" / "seed.py").read_text(encoding="utf-8")
    assert 'aliases=entry.get("aliases") or []' in src
    assert "if candidate.get(\"review_status\") == schema.REVIEW_STATUS_CANDIDATE:" in src
