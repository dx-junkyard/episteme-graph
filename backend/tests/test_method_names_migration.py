"""手法のカード Phase 3 — migration 106（同一性リンクの instance 型に derivation_step を足す・§22.2）。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.deliberation import schema as dschema  # noqa: E402

MIGRATION = BACKEND / "db" / "106_method_named_links.sql"


def _sql() -> str:
    return MIGRATION.read_text(encoding="utf-8")


def _check_values(sql: str) -> set[str]:
    block = sql[sql.index("CHECK (instance_element_type IN ("):]
    block = block[: block.index("))")]
    return set(re.findall(r"'([a-z_]+)'", block))


def test_check_set_equals_code_set():
    """CHECK の語彙とコード側の正本（IDENTITY_LINKABLE_ELEMENT_TYPES）が一致する。"""
    assert _check_values(_sql()) == set(dschema.IDENTITY_LINKABLE_ELEMENT_TYPES)


def test_derivation_step_is_linkable_but_not_a_w_layer_element_type():
    assert dschema.ELEMENT_DERIVATION_STEP == "derivation_step"
    assert dschema.ELEMENT_DERIVATION_STEP in dschema.IDENTITY_LINKABLE_ELEMENT_TYPES
    assert dschema.ELEMENT_DERIVATION_STEP not in dschema.ELEMENT_TYPES
    assert dschema.ELEMENT_DERIVATION_STEP not in dschema.DIALOGUE_SESSION_ELEMENT_TYPES
    # 既存の値をすべて残す。
    for kept in ("figure", "theory_component", "theory_claim", "equation", "symbol", "theory_module"):
        assert kept in dschema.IDENTITY_LINKABLE_ELEMENT_TYPES


def test_guarded_rewrite_is_idempotent_and_does_not_fight_earlier_migrations():
    sql = _sql()
    assert "NOT LIKE '%derivation_step%'" in sql  # plain SQL（% は 1 個）
    assert "%%" not in sql
    assert "IF NOT EXISTS" in sql
    # 082（symbol）・086（theory_module）のガードが毎起動に張り直しを起こさない（両方を含む）。
    values = _check_values(sql)
    assert {"symbol", "theory_module"} <= values


def test_no_row_deletion_or_seed():
    sql = _sql().upper()
    assert "DELETE FROM" not in sql
    assert "INSERT INTO" not in sql
    assert "CREATE TABLE" not in sql
