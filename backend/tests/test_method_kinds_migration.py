"""手法のカード Phase 2 — migration 105（``method_step_kinds``）の形（§21.2）。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

SQL_PATH = BACKEND / "db" / "105_method_step_kinds.sql"


def _code() -> str:
    sql = SQL_PATH.read_text(encoding="utf-8")
    return "\n".join(line for line in sql.splitlines() if not line.strip().startswith("--"))


def test_idempotent_plain_sql_without_users_fk_or_seed():
    sql = SQL_PATH.read_text(encoding="utf-8")
    code = _code()
    assert "CREATE TABLE IF NOT EXISTS method_step_kinds" in code
    assert "REFERENCES users" not in code
    assert "REFERENCES documents(id) ON DELETE CASCADE" in code
    assert "%%" not in sql
    assert "INSERT INTO" not in code and "DELETE" not in code.upper().replace("ON DELETE CASCADE", "")
    for stmt in re.findall(r"CREATE (?:UNIQUE )?INDEX[^;]*;", code):
        assert "IF NOT EXISTS" in stmt, stmt


def test_live_rows_are_one_per_step():
    code = _code()
    assert re.search(
        r"CREATE UNIQUE INDEX IF NOT EXISTS uq_method_step_kinds_live\s+ON method_step_kinds \(step_id\)\s+"
        r"WHERE status IN \('candidate', 'confirmed'\)",
        code,
    )


def test_step_id_has_no_fk_and_vocab_is_not_a_check():
    code = _code()
    step_line = next(line for line in code.splitlines() if line.strip().startswith("step_id"))
    assert "REFERENCES" not in step_line
    family_line = next(line for line in code.splitlines() if line.strip().startswith("family "))
    kind_line = next(line for line in code.splitlines() if line.strip().startswith("kind_key"))
    assert "CHECK" not in family_line and "CHECK" not in kind_line


def test_status_and_origin_vocab_match_schema():
    from core.method_cards import schema

    code = _code()
    for status in schema.READING_STATUSES:
        assert f"'{status}'" in code
    for origin in schema.READING_ORIGINS:
        assert f"'{origin}'" in code
    assert set(schema.READING_LIVE_STATUSES) == {"candidate", "confirmed"}
