"""攻略の型のライブラリ Phase 2 — migration 108（``paper_attack_readings``）の形（§7.2）。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

SQL_PATH = BACKEND / "db" / "108_paper_attack_readings.sql"


def _code() -> str:
    sql = SQL_PATH.read_text(encoding="utf-8")
    return "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))


def _line(name: str) -> str:
    return next(line for line in _code().splitlines() if line.strip().startswith(name + " "))


def test_idempotent_plain_sql_without_users_fk_view_or_seed():
    sql = SQL_PATH.read_text(encoding="utf-8")
    code = _code()
    assert "CREATE TABLE IF NOT EXISTS paper_attack_readings" in code
    assert "REFERENCES users" not in code
    assert "REFERENCES documents(id) ON DELETE CASCADE" in code
    assert "CREATE VIEW" not in code.upper().replace("OR REPLACE ", "") and "_live" not in code.replace("uq_paper_attack_readings_live", "")
    assert "%%" not in sql
    assert "INSERT INTO" not in code and "DELETE" not in code.upper().replace("ON DELETE CASCADE", "")
    for stmt in re.findall(r"CREATE (?:UNIQUE )?INDEX[^;]*;", code):
        assert "IF NOT EXISTS" in stmt, stmt


def test_columns_per_design():
    code = _code()
    for column in ("document_id", "obstacle_kind", "strategy_entry_id", "obstacle_claim_keys",
                   "concession_claim_keys", "step_keys", "about_entry_ids", "status", "origin", "reading_key",
                   "decided_by", "decided_at", "dismiss_reason", "created_by", "created_at", "concession_kind"):
        assert re.search(rf"^\s+{column}\s", code, re.M), column
    for text_col in ("created_by", "decided_by"):
        assert "TEXT" in _line(text_col) and "REFERENCES" not in _line(text_col)
    assert "REFERENCES" not in _line("strategy_entry_id")
    for vocab_col in ("obstacle_kind", "concession_kind"):
        assert "CHECK" not in _line(vocab_col)


def test_live_rows_are_one_per_reading_key():
    assert re.search(
        r"CREATE UNIQUE INDEX IF NOT EXISTS uq_paper_attack_readings_live\s+ON paper_attack_readings \(reading_key\)\s+"
        r"WHERE status IN \('candidate', 'confirmed'\)",
        _code(),
    )


def test_status_and_origin_vocab_match_store():
    from core.attack_patterns import readings_store as rs

    code = _code()
    for status in rs.VOCABULARY.statuses:
        assert f"'{status}'" in code
    for origin in (rs.ORIGIN_AI, rs.ORIGIN_TEACHER):
        assert f"'{origin}'" in code


def test_registered_in_docs():
    root = BACKEND.parent
    registry = (root / "docs" / "architecture" / "layer_registry.md").read_text(encoding="utf-8")
    model = (root / "docs" / "architecture" / "data-model.md").read_text(encoding="utf-8")
    assert "`108_paper_attack_readings`" in registry and "`108_paper_attack_readings.sql`" in model
