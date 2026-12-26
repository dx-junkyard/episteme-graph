"""問いが名指しした章・式のラベルの箇所を検索に足す（IK-1448）。"""

from __future__ import annotations

import inspect

from api import services
from core import retrieval_adoption as ra


class TestNamedSectionTitles:
    def test_title_named_in_japanese_question(self):
        titles = ["Current approaches", "Canonical approach", "On quantum geometry"]
        assert services.named_section_titles(
            "章 Current approaches の本文では Master Constraint の狙いをどう書いていますか", titles
        ) == ["Current approaches"]

    def test_case_is_ignored_and_word_boundary_is_required(self):
        assert services.named_section_titles("current APPROACHES では", ["Current approaches"]) == ["Current approaches"]
        # 語の途中に現れただけでは当てない（F-7）。
        assert services.named_section_titles("xCurrent approachesy", ["Current approaches"]) == []

    def test_short_and_non_content_titles_are_not_counted(self):
        assert services.named_section_titles("Intro と References を見たい", ["Intro", "References"]) == []

    def test_shorter_title_inside_longer_match_is_dropped(self):
        got = services.named_section_titles(
            "Canonical approach の章", ["approach", "Canonical approach", "approaches to gravity"]
        )
        assert got == ["Canonical approach"]

    def test_limit(self):
        titles = ["Alpha section", "Beta section", "Gamma section"]
        got = services.named_section_titles("Alpha section, Beta section, Gamma section", titles)
        assert len(got) == services.NAMED_SECTION_LIMIT


class TestNamedLabelTokens:
    def test_tokens_keep_case_and_punctuation_inside(self):
        got = services.named_label_tokens("式 eq:area と diageuclid、それから 4dZBF を見たい。")
        assert "eq:area" in got and "diageuclid" in got and "4dZBF" in got

    def test_digits_and_short_tokens_are_not_labels(self):
        assert services.named_label_tokens("式 25 と C と 12 について") == []


class TestSearchWiring:
    def test_back_matter_only_chunks_are_filtered_in_sql(self):
        sql = services.search_chunks_sql(3072, "")
        assert "block_kinds" in sql and "back_matter" in sql

    def test_named_rows_share_visibility_filter_and_do_not_embed_again(self):
        src = inspect.getsource(services._named_location_rows)
        assert "scope_sql = doc_filter_sql" in src
        assert "embed_text(" not in src
        assert "jsonb_exists_any" in src  # ラベルは完全一致
        body = inspect.getsource(services.search_chunks_with_metadata)
        assert "allowed_document_ids is not None and int(top_k) > 0" in body
        assert '"named_location": True' in body


class TestAdoption:
    def _rows(self):
        rows = [{"id": f"c{i}", "score": 0.5 - i * 0.02} for i in range(7)]
        rows.append({"id": "named", "score": 0.12, "named_location": True})
        return rows

    def test_named_row_is_judged_even_outside_top_k(self):
        ids = [r["id"] for r in ra.judge_candidates(self._rows(), 5)]
        assert ids[:5] == ["c0", "c1", "c2", "c3", "c4"] and ids[-1] == "named"

    def test_no_candidates_when_k_is_zero(self):
        assert ra.judge_candidates(self._rows(), 0) == []

    def test_floor_fallback_adopts_named_row(self):
        result = ra.floor_adoption(self._rows())
        assert "named" in result.adopted_ids

    def test_judge_decides_for_named_row(self):
        rows = self._rows()

        def generate(messages, timeout_s):
            return "\n".join(f"[{i}]: {'yes' if i == 6 else 'no'}" for i in range(1, 7))

        result = ra.select_adopted_chunks(
            "q", rows, enabled=True, k=5, max_chars=200, generate=generate
        )
        assert result.adopted_ids == ["named"]
