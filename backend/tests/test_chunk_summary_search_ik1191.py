"""IK-1191: チャンクの日本語の要約の埋め込みにも問いを当てる検索と、chat_context ログの matched_by。

- 検索の SQL（GREATEST(本文, COALESCE(要約, -1))・2 つの近傍・matched_by）
- 要約の無い行（古い形の行）は text に後退する
- chat_context ログの chunks[] / carry.carried[] の matched_by、採用下限 0.30 は不変

外部 DB・LLM への実接続は行わない。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

_API_DIR = str(Path(__file__).resolve().parents[1] / "api")
if _API_DIR not in sys.path:
    sys.path.insert(0, _API_DIR)

from api import services

_BACKEND = Path(__file__).resolve().parents[1]


class _Result:
    def __init__(self, rows=(), rowcount=1):
        self._rows = list(rows)
        self.rowcount = rowcount

    def mappings(self):
        return self

    def all(self):
        return list(self._rows)

    def fetchall(self):
        return list(self._rows)


# ---------------------------------------------------------------------------
# 検索
# ---------------------------------------------------------------------------


class TestSearchSql:
    def test_score_is_greatest_of_text_and_summary(self):
        sql = services.search_chunks_sql(3072, "AND c.document_id = ANY(CAST(:doc_ids AS uuid[]))")
        assert "GREATEST(text_score, ja_score) AS score" in sql
        assert "COALESCE(1 - (c.embedding_ja::halfvec(3072) <=> CAST(:query_vector AS halfvec(3072))), -1) AS ja_score" in sql
        assert "1 - (c.embedding::halfvec(3072) <=> CAST(:query_vector AS halfvec(3072))) AS text_score" in sql
        assert "ORDER BY GREATEST(text_score, ja_score) DESC" in sql
        assert "CASE WHEN ja_score > text_score THEN 'summary_ja' ELSE 'text' END AS matched_by" in sql

    def test_two_index_friendly_candidate_sets_share_filters(self):
        doc_filter = "AND c.document_id = ANY(CAST(:doc_ids AS uuid[]))"
        sql = services.search_chunks_sql(3072, doc_filter)
        assert "UNION" in sql
        assert sql.count(doc_filter) == 2
        assert sql.count(services._NON_CONTENT_SECTION_FILTER_SQL) == 2
        assert "ORDER BY (c.embedding::halfvec(3072) <=> CAST(:query_vector AS halfvec(3072)))" in sql
        assert "ORDER BY (c.embedding_ja::halfvec(3072) <=> CAST(:query_vector AS halfvec(3072)))" in sql
        assert "c.embedding_ja IS NOT NULL" in sql


class _SearchSession:
    def __init__(self, rows):
        self.rows = rows
        self.sql: list[str] = []

    def execute(self, sql, params=None):
        self.sql.append(str(sql))
        return _Result(self.rows)

    def close(self):
        pass


def _row(chunk_id, score, matched_by=None, *, doc="doc-1"):
    base = (chunk_id, f"Body text of {chunk_id} that is long enough to be content.", "Paper", "paper.pdf",
            score, "mat-1", "Four-phase training", [], doc, "", "")
    return base + ((matched_by,) if matched_by is not None else ())


class TestSearchChunksWithMetadata:
    @pytest.fixture
    def run_search(self, monkeypatch):
        import core.learning_experience as lx

        calls = {"embed": 0}

        def _embed(q):
            calls["embed"] += 1
            return [0.0] * 8

        monkeypatch.setattr(services, "embed_text", _embed)
        monkeypatch.setattr(services, "get_embedding_dim", lambda: 8)
        monkeypatch.setattr(lx, "approved_chunk_ids", lambda session, ids: set())

        def _run(rows):
            session = _SearchSession(rows)
            monkeypatch.setattr(services, "_pg_session", lambda: session)
            result = services.search_chunks_with_metadata("四段階の学習の第3段階", allowed_document_ids=None)
            return result, session, calls

        return _run

    def test_matched_by_is_carried_per_row(self, run_search):
        result, session, calls = run_search([
            _row("c-ja", 0.42, "summary_ja"),
            _row("c-text", 0.31, "text", doc="doc-2"),
        ])
        assert [(r["id"], r["matched_by"]) for r in result] == [("c-ja", "summary_ja"), ("c-text", "text")]
        assert result[0]["score"] == pytest.approx(0.42)
        # 問いの埋め込みは 1 回・検索の SQL は 1 本
        assert calls["embed"] == 1
        assert sum("WITH candidates AS" in s for s in session.sql) == 1

    def test_rows_without_summary_column_fall_back_to_text(self, run_search):
        result, _, _ = run_search([_row("c-old", 0.5)])
        assert result[0]["matched_by"] == "text"

    def test_unknown_matched_by_value_is_text(self, run_search):
        result, _, _ = run_search([_row("c-x", 0.5, "other")])
        assert result[0]["matched_by"] == "text"


# ---------------------------------------------------------------------------
# chat_context ログ
# ---------------------------------------------------------------------------


class TestChatContextLog:
    def test_log_entry_has_matched_by(self):
        from routes import learning

        entry = learning._chat_context_log_entry(
            {"id": "c1", "document_id": "d", "score": 0.4, "text": "x", "matched_by": "summary_ja"},
            None, "retrieved",
        )
        assert entry["matched_by"] == "summary_ja"
        assert entry["score"] == 0.4

    def test_log_entry_without_search_has_none(self):
        from routes import learning

        entry = learning._chat_context_log_entry({"id": "c1", "text": "x"}, None, "carried")
        assert entry["matched_by"] is None

    def test_carry_log_records_matched_by(self):
        src = (_BACKEND / "api" / "routes" / "learning.py").read_text(encoding="utf-8")
        assert '"matched_by": p["row"].get("matched_by")' in src

    def test_adoption_floor_unchanged(self):
        src = (_BACKEND / "api" / "routes" / "learning.py").read_text(encoding="utf-8")
        assert 'if r["score"] >= 0.30:' in src
        assert 'if float(r.get("score") or 0.0) < 0.30:' in src
