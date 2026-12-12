"""1 通に問いが複数ある発話の検索（IK-1440）。

問い全体の埋め込み 1 本では 1 つ目の問いの箇所が上位を占め、残りの問いの章が検索に入らなかった。
問いごとの上位の行を top_k 件の中に残す（件数は増やさない・可視性の絞り込みは同じ SQL）。
"""
from __future__ import annotations

from pathlib import Path

from api import services

BACKEND = Path(__file__).resolve().parents[1]


class TestSplitQuestionParts:
    def test_single_question_returns_empty(self):
        assert services.split_question_parts("面積が離散になるのはどの式からですか。") == ()

    def test_statement_plus_one_question_returns_empty(self):
        assert services.split_question_parts("量子幾何の章を読みました。面積の式はどこにありますか？") == ()

    def test_three_questions_are_split(self):
        parts = services.split_question_parts(
            "なぜ線と面に積分した量を使うのですか。作用のどこに γ が入りますか？ 面積の式はどうなりますか"
        )
        assert len(parts) == 3
        assert parts[1].startswith("作用のどこに")

    def test_numbered_lines(self):
        parts = services.split_question_parts("1. なぜぼかすのか\n2. γ はどこで入るのか\n3. 体積はどう定義するのか\n4. 余りは何か")
        assert parts == ("なぜぼかすのか", "γ はどこで入るのか", "体積はどう定義するのか")

    def test_kika_is_not_a_question_cue(self):
        # 「幾何」の「何」は問いの目印にしない
        assert services.split_question_parts("量子幾何の章です。古典幾何との違いの節です。") == ()

    def test_duplicates_collapse(self):
        assert services.split_question_parts("γ はどこで入りますか。γ はどこで入りますか。") == ()


class TestKeepQuestionPartRows:
    def _rows(self, n):
        return [{"id": f"c{i}", "score": 1.0 - i * 0.05} for i in range(n)]

    def test_no_parts_is_plain_truncation(self):
        out = services._keep_question_part_rows(self._rows(10), [], 4)
        assert [r["id"] for r in out] == ["c0", "c1", "c2", "c3"]

    def test_part_row_replaces_the_lowest(self):
        out = services._keep_question_part_rows(self._rows(10), ["c9"], 4)
        assert {r["id"] for r in out} == {"c0", "c1", "c2", "c9"}
        assert len(out) == 4

    def test_part_rows_take_at_most_half(self):
        out = services._keep_question_part_rows(self._rows(12), ["c11", "c10", "c9", "c8"], 4)
        ids = {r["id"] for r in out}
        assert len(out) == 4 and {"c11", "c10"} <= ids and "c0" in ids and "c8" not in ids

    def test_unknown_ids_are_ignored(self):
        out = services._keep_question_part_rows(self._rows(6), ["zzz"], 3)
        assert [r["id"] for r in out] == ["c0", "c1", "c2"]

    def test_zero_top_k(self):
        assert services._keep_question_part_rows(self._rows(3), ["c2"], 0) == []


class TestWiring:
    def test_chat_core_passes_question_parts(self):
        src = (BACKEND / "api" / "routes" / "learning.py").read_text(encoding="utf-8")
        assert "query_parts=split_question_parts(_turn_question)" in src

    def test_part_search_reuses_the_same_visibility_filter(self):
        src = (BACKEND / "api" / "services.py").read_text(encoding="utf-8")
        start = src.index("def search_chunks_with_metadata(")
        body = src[start: src.index("def _keep_question_part_rows(")]
        # 問いごとの検索は、全体の検索と同じ params（doc_ids を含む）と同じ SQL を使う
        assert '{**params, "query_vector": str(part_vector)' in body
        assert body.count("search_chunks_sql(dim, doc_filter_sql") == 2

    def test_empty_scope_still_returns_without_sql(self):
        assert services.search_chunks_with_metadata("a？ b？", allowed_document_ids=[], query_parts=("a？", "b？")) == []


class TestPreferFocusKeepsPartRows:
    """焦点の切り詰め（8 件）で、問いごとに控えた行を落とさない。"""

    def _focus(self):
        from core.focus_document import FocusDocument

        return FocusDocument(document_ids=("d1",), source="explicit")

    def _rows(self, n):
        return [{"id": f"c{i}", "document_id": "d1", "score": 0.9 - i * 0.02} for i in range(n)]

    def test_without_keep_ids_is_unchanged(self):
        from core.focus_document import prefer_focus

        out = prefer_focus(self._rows(12), self._focus(), limit=8)
        assert [r["id"] for r in out] == [f"c{i}" for i in range(8)]

    def test_kept_row_survives_truncation(self):
        from core.focus_document import prefer_focus

        out = prefer_focus(self._rows(12), self._focus(), limit=8, keep_ids=("c11", "c10"))
        ids = [r["id"] for r in out]
        assert len(ids) == 8 and "c11" in ids and "c10" in ids and "c0" in ids
        assert "c7" not in ids and "c6" not in ids

    def test_kept_row_must_be_adoptable(self):
        from core.focus_document import prefer_focus

        out = prefer_focus(self._rows(12), self._focus(), limit=8, keep_ids=("c11",), adopted_ids=[f"c{i}" for i in range(9)])
        assert "c11" not in [r["id"] for r in out]

    def test_kept_row_outside_focus_is_not_forced(self):
        from core.focus_document import prefer_focus

        rows = self._rows(11) + [{"id": "x", "document_id": "other", "score": 0.3}]
        out = prefer_focus(rows, self._focus(), limit=8, keep_ids=("x",))
        assert "x" not in [r["id"] for r in out]
