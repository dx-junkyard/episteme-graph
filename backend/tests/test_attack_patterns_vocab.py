"""攻略の型のライブラリ — 語彙の正本のテスト（AK1・§4）。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.attack_patterns import vocab  # noqa: E402

DESIGN = ROOT / "docs" / "features" / "attack_pattern_library_design.md"

#: 分野の語（AK1）。語彙に入れない。
DOMAIN_TERMS = (
    "宇宙", "重力", "銀河", "ハロー", "パワースペクトル", "バイアス", "くりこみ", "EFT", "粒子", "素粒子", "量子",
    "cosmolog", "galaxy", "gravity", "halo",
)


def _design_table(heading: str) -> list[tuple[str, str, str]]:
    text = DESIGN.read_text(encoding="utf-8")
    start = text.index(heading)
    rows: list[tuple[str, str, str]] = []
    for line in text[start:].splitlines()[1:]:
        if line.startswith("### ") or line.startswith("## "):
            break
        m = re.match(r"^\| `([a-z_]+)` \| (.+?) \| (.+?) \|$", line.strip())
        if m:
            rows.append((m.group(1), m.group(2), m.group(3)))
    return rows


def test_obstacle_kinds_match_design_table_verbatim():
    assert list(vocab.OBSTACLE_KINDS) == _design_table("### 4.1 妨げの型")


def test_concession_kinds_match_design_table_verbatim():
    assert list(vocab.CONCESSION_KINDS) == _design_table("### 4.2 手放すものの型")


def test_sizes_and_other_last():
    assert len(vocab.OBSTACLE_KINDS) == 12 and vocab.OBSTACLE_KINDS[-1][0] == "other"
    assert len(vocab.CONCESSION_KINDS) == 6 and vocab.CONCESSION_KINDS[-1][0] == "other"
    assert len(set(vocab.obstacle_keys())) == len(vocab.obstacle_keys())
    assert len(set(vocab.concession_keys())) == len(vocab.concession_keys())


def test_no_domain_terms_in_vocab():
    text = " ".join(" ".join(row) for row in (*vocab.OBSTACLE_KINDS, *vocab.CONCESSION_KINDS))
    for term in DOMAIN_TERMS:
        assert term not in text, term


def test_card_keys_round_trip():
    assert vocab.card_key_for_slug("truncate-expansion") == "strategy:truncate-expansion"
    assert vocab.parse_strategy_key("strategy:truncate-expansion") == "truncate-expansion"
    assert vocab.seed_key_for("strategy:a-b") == "ak|a-b"
    assert vocab.card_key_for_seed_key("ak|a-b") == "strategy:a-b"
    for bad in ("", "strategy:", "strategy:Bad_Slug", "kind:approximates.truncate_order", "mc|kind|x"):
        assert vocab.parse_strategy_key(bad) is None
        assert vocab.card_key_for_seed_key(bad) == ""


def test_prefixes_do_not_collide_with_method_cards():
    from core.method_cards import vocab as mc_vocab

    assert vocab.CARD_KEY_PREFIX not in (
        mc_vocab.CARD_KEY_FAMILY_PREFIX, mc_vocab.CARD_KEY_KIND_PREFIX, mc_vocab.CARD_KEY_NAMED_PREFIX,
    )
    assert vocab.SEED_KEY_PREFIX != mc_vocab.SEED_KEY_PREFIX
    assert mc_vocab.parse_card_key("strategy:x") is None


def test_entry_type_is_registered():
    from core import schema as core_schema
    from core.library import schema as library_schema

    assert vocab.ENTRY_TYPE in core_schema.LIBRARY_ENTRY_TYPES
    assert library_schema.ENTRY_TYPE_LABELS[vocab.ENTRY_TYPE] == "攻略の型"
    assert library_schema.is_valid_entry_type(vocab.ENTRY_TYPE)


def test_migration_107_seeds_only_the_entry_type():
    sql = (BACKEND / "db" / "107_attack_strategy_entry_type.sql").read_text(encoding="utf-8")
    assert "INSERT INTO knowledge_entry_types" in sql
    assert "('strategy', '攻略の型')" in sql
    assert "ON CONFLICT (entry_type) DO NOTHING" in sql
    for forbidden in ("DELETE", "DROP", "CREATE TABLE", "ALTER TABLE"):
        assert forbidden not in sql.upper().replace("DELETE 文は無い", ""), forbidden
