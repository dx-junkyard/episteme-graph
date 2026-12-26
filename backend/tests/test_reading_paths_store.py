"""紹介の枠の core（schema / store / projection / look_choices）とガードレールのテスト（実 DB 不使用）。

正本: ``docs/features/reading_path_design.md`` §3・§4。
"""

from __future__ import annotations

import ast
import re
import sys
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.reading_paths import look_choices, projection, schema, store  # noqa: E402

CORE_DIR = BACKEND / "core" / "reading_paths"
MIGRATION = BACKEND / "db" / "112_reading_paths.sql"


class RecordingSession:
    def __init__(self, rows=None):
        self.calls: list[tuple[str, dict]] = []
        self._rows = rows or []

    def execute(self, sql, params=None):
        self.calls.append((str(sql), dict(params or {})))
        rows = self._rows

        class _Result:
            def fetchall(self_inner):
                return rows

            def fetchone(self_inner):
                return rows[0] if rows else None

        return _Result()


class TestSchema:
    def test_normalize_items_keeps_order_and_drops_client_label(self):
        doc = str(uuid.UUID(int=7))
        items = schema.normalize_items([
            {"kind": "heading", "text": " 段 1 "},
            {"kind": "paper", "document_id": doc.upper(), "why": "x\x1b[0m",
             "look_at": {"kind": "section", "section_id": "sec_1", "label": "自由文"},
             "questions": ["q1", "", "q2"]},
        ])
        assert items[0] == {"kind": "heading", "text": "段 1"}
        assert items[1]["document_id"] == doc
        assert items[1]["look_at"] == {"kind": "section", "section_id": "sec_1"}  # ラベルは持たない
        assert items[1]["questions"] == ["q1", "q2"]
        assert "\x1b" not in items[1]["why"]

    @pytest.mark.parametrize("raw", [
        [{"kind": "note"}],
        [{"kind": "paper", "document_id": "not-a-uuid"}],
        [{"kind": "paper", "document_id": str(uuid.UUID(int=1)), "questions": ["a", "b", "c", "d"]}],
        [{"kind": "heading", "text": ""}],
        [{"kind": "heading", "text": "x"}] * (schema.MAX_ITEMS + 1),
    ])
    def test_invalid_items_are_rejected(self, raw):
        with pytest.raises(schema.ReadingPathValidationError):
            schema.normalize_items(raw)

    def test_visibility_vocabulary_matches_migration(self):
        sql = MIGRATION.read_text(encoding="utf-8")
        m = re.search(r"visibility IN \(([^)]*)\)", sql)
        assert m and {v.strip(" '") for v in m.group(1).split(",")} == set(schema.VISIBILITIES)
        m = re.search(r"status IN \(([^)]*)\)", sql)
        assert m and {v.strip(" '") for v in m.group(1).split(",")} == set(schema.STATUSES)


class TestStore:
    def test_fetch_document_rows_issues_no_sql_without_visible_intersection(self):
        session = RecordingSession()
        assert store.fetch_document_rows(session, ["a", "b"], allowed_document_ids=[]) == {}
        assert store.fetch_document_rows(session, ["a"], allowed_document_ids=["b"]) == {}
        assert session.calls == []

    def test_fetch_document_rows_passes_only_the_intersection(self):
        session = RecordingSession()
        store.fetch_document_rows(session, ["a", "secret"], allowed_document_ids=["a", "c"])
        sql, params = session.calls[0]
        assert "ANY(:doc_ids)" in sql and params["doc_ids"] == ["a"]

    def test_allowed_document_ids_is_required_keyword(self):
        with pytest.raises(TypeError):
            store.fetch_document_rows(RecordingSession(), ["a"])  # type: ignore[call-arg]
        with pytest.raises(TypeError):
            projection.project_path_for_reader({}, document_rows={}, author_label="", is_mine=False)  # type: ignore[call-arg]

    def test_readable_query_filters_in_sql(self):
        session = RecordingSession()
        store.list_readable(session, user_id=str(uuid.UUID(int=1)))
        sql = session.calls[0][0]
        assert "group_members" in sql and "rp.status = 'active'" in sql and "visibility = 'public'" in sql

    def test_search_documents_without_visible_set_issues_no_sql(self):
        session = RecordingSession()
        assert store.search_documents(session, query="x", allowed_document_ids=[]) == []
        assert session.calls == []


class TestProjection:
    def test_invisible_item_carries_only_the_fact(self):
        doc = str(uuid.UUID(int=9))
        path = {"id": "p", "title": "t", "items": [
            {"kind": "paper", "document_id": doc, "why": "理由", "questions": ["問い"], "direction": "方向"}]}
        out = projection.project_path_for_reader(
            path, allowed_document_ids=[], document_rows={doc: {"title": "題"}}, author_label="", is_mine=False)
        item = out["items"][0]
        assert item == {"kind": "paper", "available": False, "open_state": "not_visible",
                        "state_fact": schema.FACT_NOT_VISIBLE}


class TestLookChoices:
    def test_build_and_resolve(self):
        layer = {"paper": {"sections": [
            {"section_id": "s1", "title": "Intro", "equations": []},
            {"section_id": "s2", "title": "Amplitudes", "equations": [{"equation_id": "e1", "display_label": "式 (3)"}]},
            {"section_id": "", "title": "落ちる"},
        ]}}
        choices = look_choices.build_look_choices(layer)
        assert [s["section_id"] for s in choices["sections"]] == ["s1", "s2"]
        assert look_choices.resolve_look_at({"kind": "equation", "equation_id": "e1"}, choices)["label"] == "式 (3)"
        assert look_choices.resolve_look_at({"kind": "section", "section_id": "nope"}, choices) is None
        assert look_choices.build_look_choices(None) == {"available": False, "sections": []}


class TestGuardrails:
    def test_core_does_not_import_fastapi(self):
        for path in CORE_DIR.glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""]
                    assert not any(n.startswith("fastapi") for n in names), path.name

    def test_no_delete_statement(self):
        for path in list(CORE_DIR.glob("*.py")) + [MIGRATION, BACKEND / "api" / "routes" / "reading_paths.py"]:
            assert "DELETE FROM" not in path.read_text(encoding="utf-8").upper(), path.name

    def test_migration_is_idempotent_and_unseeded(self):
        sql = MIGRATION.read_text(encoding="utf-8")
        assert "CREATE TABLE IF NOT EXISTS reading_paths" in sql
        assert re.search(r"^\s*INSERT", sql, re.M) is None
        for line in sql.splitlines():
            if line.strip().upper().startswith("CREATE INDEX"):
                assert "IF NOT EXISTS" in line.upper()

    def test_reading_paths_declared_in_account_lifecycle(self):
        from core.account_lifecycle import RETAIN_TABLES

        assert "reading_paths" in {t.table for t in RETAIN_TABLES}

    def test_routes_declare_research_work(self):
        from core.role_policy import CAP_RESEARCH_WORK
        from core.route_capabilities import ROUTE_CAPABILITIES

        declared = {k: v for k, v in ROUTE_CAPABILITIES.items() if k.startswith("reading_paths.")}
        assert len(declared) == 8 and set(declared.values()) == {CAP_RESEARCH_WORK}
