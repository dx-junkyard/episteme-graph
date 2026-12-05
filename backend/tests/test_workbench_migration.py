"""migration 102（作業台）の構造テスト（実 DB 不使用）。

DDL の CHECK 語彙が ``core/workbench/schema.py`` と一致すること・所有者列が users への FK を
持たない TEXT であること・論文が documents への FK（CASCADE）であること・シードしないことを固定する。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core.workbench import schema  # noqa: E402

SQL = (BACKEND / "db" / "102_workbench.sql").read_text(encoding="utf-8")
TABLES = (
    "workbench_frames",
    "workbench_frame_nodes",
    "workbench_frame_placements",
    "workbench_frame_fits",
    "workbench_parts",
    "workbench_part_instances",
    "workbench_challenges",
)


def _table_body(name: str) -> str:
    m = re.search(rf"CREATE TABLE IF NOT EXISTS {name} \((.*?)\n\);", SQL, re.DOTALL)
    assert m, name
    return m.group(1)


def _check_values(body: str, column: str) -> set[str]:
    m = re.search(rf"\b{column}\b[^\n]*\n?[^\n]*CHECK \({column} IN \(([^)]*)\)\)", body)
    if not m:
        m = re.search(rf"CHECK \(\s*{column}\s+IN \(([^)]*)\)\)", body)
    assert m, column
    return set(re.findall(r"'([^']+)'", m.group(1)))


def test_all_seven_tables_exist_idempotently():
    for name in TABLES:
        assert f"CREATE TABLE IF NOT EXISTS {name} (" in SQL


def test_check_vocabularies_match_schema():
    assert _check_values(_table_body("workbench_frames"), "scope_mode") == set(schema.SCOPE_MODES)
    assert _check_values(_table_body("workbench_frames"), "status") == set(schema.FRAME_STATUSES)
    assert _check_values(_table_body("workbench_frames"), "origin") == set(schema.FRAME_ORIGINS)
    assert _check_values(_table_body("workbench_frame_nodes"), "kind") == set(schema.NODE_KINDS)
    assert _check_values(_table_body("workbench_frame_nodes"), "status") == set(schema.NODE_STATUSES)
    assert _check_values(_table_body("workbench_frame_placements"), "source") == set(schema.PLACEMENT_SOURCES)
    assert _check_values(_table_body("workbench_frame_placements"), "status") == set(schema.PLACEMENT_STATUSES)
    nearness = re.search(r"nearness IN \(([^)]*)\)", _table_body("workbench_frame_placements")).group(1)
    assert set(re.findall(r"'([^']+)'", nearness)) == set(schema.NEARNESS_VALUES)
    assert _check_values(_table_body("workbench_parts"), "layer") == set(schema.PART_LAYERS)
    assert _check_values(_table_body("workbench_parts"), "status") == set(schema.PART_STATUSES)
    assert _check_values(_table_body("workbench_part_instances"), "element_type") == set(
        schema.INSTANCE_ELEMENT_TYPES
    )
    assert _check_values(_table_body("workbench_challenges"), "kind") == set(schema.CHALLENGE_KINDS)
    assert _check_values(_table_body("workbench_challenges"), "status") == set(schema.CHALLENGE_STATUSES)


def test_owner_is_text_without_users_fk():
    assert "owner_id            TEXT NOT NULL" in _table_body("workbench_frames")
    assert "owner_id         TEXT NOT NULL" in _table_body("workbench_parts")
    assert "REFERENCES users" not in SQL


def test_documents_fk_and_unique_placement():
    assert "document_id     UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE" in _table_body(
        "workbench_frame_placements"
    )
    assert "REFERENCES documents(id) ON DELETE CASCADE" in _table_body("workbench_part_instances")
    assert "UNIQUE (frame_id, document_id)" in _table_body("workbench_frame_placements")
    assert "embedding              vector(3072)" in _table_body("workbench_frame_nodes")


def test_no_seed_and_no_delete():
    assert not re.search(r"\bINSERT\s+INTO\b", SQL, re.IGNORECASE)
    assert not re.search(r"\bDELETE\s+FROM\b", SQL, re.IGNORECASE)
    assert "%%" not in SQL
