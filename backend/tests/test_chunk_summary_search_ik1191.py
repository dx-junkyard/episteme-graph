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


_DOC_FILTER = "AND c.document_id = ANY(CAST(:doc_ids AS uuid[]))"
_IN_FOCUS = "c.document_id = ANY(CAST(:summary_doc_ids AS uuid[]))"


class TestSearchSql:
    def test_score_is_greatest_of_text_and_focus_summary(self):
        sql = services.search_chunks_sql(3072, _DOC_FILTER, summary_in_focus=True)
        assert "GREATEST(text_score, ja_score) AS score" in sql
        assert (
            f"CASE WHEN {_IN_FOCUS} THEN COALESCE(1 - (c.embedding_ja::halfvec(3072) <=> "
            "CAST(:query_vector AS halfvec(3072))), -1) ELSE -1 END AS ja_score"
        ) in sql
        assert "1 - (c.embedding::halfvec(3072) <=> CAST(:query_vector AS halfvec(3072))) AS text_score" in sql
        assert "ORDER BY GREATEST(text_score, ja_score) DESC" in sql
        assert "CASE WHEN ja_score > text_score THEN 'summary_ja' ELSE 'text' END AS matched_by" in sql

    def test_summary_branch_is_confined_to_focus_and_shares_filters(self):
        sql = services.search_chunks_sql(3072, _DOC_FILTER, summary_in_focus=True)
        assert "UNION" in sql
        assert sql.count(_DOC_FILTER) == 2
        assert sql.count(services._NON_CONTENT_SECTION_FILTER_SQL) == 2
        assert "ORDER BY (c.embedding::halfvec(3072) <=> CAST(:query_vector AS halfvec(3072)))" in sql
        assert "ORDER BY (c.embedding_ja::halfvec(3072) <=> CAST(:query_vector AS halfvec(3072)))" in sql
        # 要約の近傍の枝は焦点の論文の中だけ、score の要約側も焦点の外は -1（= 本文だけ）。
        branch = sql.split("UNION")[1].split("ORDER BY")[0]
        assert "c.embedding_ja IS NOT NULL" in branch
        assert f"AND {_IN_FOCUS}" in branch
        assert "ELSE -1 END AS ja_score" in sql

    def test_without_focus_text_only(self):
        sql = services.search_chunks_sql(3072, _DOC_FILTER)
        assert "UNION" not in sql
        assert "embedding_ja" not in sql
        assert ":summary_doc_ids" not in sql
        assert "CAST(-1 AS double precision) AS ja_score" in sql
        assert sql.count(_DOC_FILTER) == 1


class _SearchSession:
    def __init__(self, rows):
        self.rows = rows
        self.sql: list[str] = []
        self.params: list[dict] = []

    def execute(self, sql, params=None):
        self.sql.append(str(sql))
        self.params.append(dict(params or {}))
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

        def _run(rows, prefer=()):
            session = _SearchSession(rows)
            monkeypatch.setattr(services, "_pg_session", lambda: session)
            result = services.search_chunks_with_metadata(
                "四段階の学習の第3段階", allowed_document_ids=None, prefer_document_ids=prefer,
            )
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

    def test_adoption_decided_by_adoption_judge(self):
        # IK-1192: 採用の有無は類似度の下限ではなく採用の判定（失敗・無効時の落とし先が下限 0.30）。
        src = (_BACKEND / "api" / "routes" / "learning.py").read_text(encoding="utf-8")
        assert "if _adoption.is_adopted(r):" in src
        assert "if not adoption.is_adopted(r):" in src
        assert 'if r["score"] >= 0.30:' not in src
        from core.retrieval_adoption import FLOOR

        assert FLOOR == 0.30


class TestSummaryOnlyInsideFocus:
    @pytest.fixture
    def run_search(self, monkeypatch):
        import core.learning_experience as lx

        monkeypatch.setattr(services, "embed_text", lambda q: [0.0] * 8)
        monkeypatch.setattr(services, "get_embedding_dim", lambda: 8)
        monkeypatch.setattr(lx, "approved_chunk_ids", lambda session, ids: set())

        def _run(prefer):
            session = _SearchSession([])
            monkeypatch.setattr(services, "_pg_session", lambda: session)
            services.search_chunks_with_metadata("問い", allowed_document_ids=None, prefer_document_ids=prefer)
            return session

        return _run

    def test_prefer_documents_bound_as_summary_scope(self, run_search):
        session = run_search(("doc-b", "doc-a", "doc-a", ""))
        search_sql = next(s for s in session.sql if "WITH candidates AS" in s)
        assert ":summary_doc_ids" in search_sql
        params = session.params[session.sql.index(search_sql)]
        assert params["summary_doc_ids"] == ["doc-a", "doc-b"]

    def test_no_prefer_means_text_only(self, run_search):
        session = run_search(())
        search_sql = next(s for s in session.sql if "WITH candidates AS" in s)
        assert "embedding_ja" not in search_sql
        assert "summary_doc_ids" not in session.params[session.sql.index(search_sql)]
