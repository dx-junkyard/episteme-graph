"""論文レーダー — ループ量子重力の周回（r1）の是正（paper_radar_design.md §28・IK-1390〜1395）。

材料は ``uxsim/runs/lqg_loop/r1/radar_*.json``（実物の応答）から判定に使う欄だけを抜いた
``fixtures/paper_radar/lqg_loop_r1.json``。ネットワークにも DB にも接続しない。

1. 既定で検索に使う語は題名・承認済み部品・確認済みの地図の語だけ（中心命題・主張は外す）
2. 主張の断片（記号・前置詞・述語の形）を供給しない
3. 該当件数は段階の事実文（数字を出さない）
4. 候補の多くに同じ値が付く着地・新しい面・近さは候補ごとに出さない
5. 取り出す順（一致の強い順 / 新しい順）— arXiv の呼び出しは 1 回のまま
6. 総説・講義の印（題・コメント・掲載情報・要旨の語から決定論）
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api")):
    if _path not in sys.path:
        sys.path.insert(0, str(_path))

from core.label_vocab import (  # noqa: E402
    DOCUMENT_GENRE_LABELS,
    RADAR_FETCH_ORDER_LABELS,
)
from core.paper_discovery import arxiv_client, radar, schema, search  # noqa: E402
from tests.test_paper_radar_core import (  # noqa: E402
    _entry,
    _seed_session,
    _stub_band,
    _stub_fetch_by_ids,
    _stub_search,
)

FIXTURE = json.loads(
    (BACKEND / "tests" / "fixtures" / "paper_radar" / "lqg_loop_r1.json").read_text(
        encoding="utf-8"
    )
)
FRONTEND = BACKEND.parent / "frontend" / "public"


# ---------------------------------------------------------------------------
# 1. 既定で有効にする語（IK-1390）
# ---------------------------------------------------------------------------


class TestDefaultEnabledKeyphrases:
    def test_review_default_keeps_only_the_title_subject(self):
        """2104.04394 の既定: 主張の概念・中心命題の語は外し、題名の主題だけで網を張る。"""
        supplied = [
            dict(item, enabled=True)
            for item in FIXTURE["review_default"]["seed_keyphrase_candidates"]
        ]
        out = radar.apply_default_enabled(supplied)
        enabled = [c["text"] for c in out if c["enabled"]]
        assert enabled == ["Loop Quantum Gravity"]
        # 外した語も残る（情報を落とさない — 教員のクリックで足せる）。
        assert len(out) == len(supplied)
        query = radar.build_radar_query("near", ["gr-qc"], out)
        assert "general relativity" not in query
        assert "cosmic microwave background" not in query
        assert "unchanged" not in query
        assert '"Loop Quantum Gravity"' in query

    def test_fallback_enables_thesis_when_nothing_else(self):
        out = radar.apply_default_enabled(
            [
                {"text": "modified gravity", "source": "thesis", "enabled": True},
                {"text": "kurtosis", "source": "concept", "enabled": True},
            ]
        )
        assert [c["enabled"] for c in out] == [True, False]

    def test_fallback_enables_concepts_when_only_concepts(self):
        out = radar.apply_default_enabled(
            [{"text": "spin foam", "source": "concept", "enabled": True}]
        )
        assert out[0]["enabled"] is True

    def test_human_confirmed_sources_stay_enabled(self):
        out = radar.apply_default_enabled(
            [
                {"text": "dark energy", "source": "component", "enabled": True},
                {"text": "Galaxy clustering", "source": "skeleton", "enabled": True},
                {"text": "growth rate", "source": "concept", "enabled": True},
                {"text": "my phrase", "source": "manual", "enabled": False},
            ]
        )
        assert [c["enabled"] for c in out] == [True, True, False, False]

    def test_supply_says_why_chips_are_off(self):
        supply = radar.keyphrase_supply(
            radar.apply_default_enabled(
                [
                    {"text": "Loop Quantum Gravity", "source": "title", "enabled": True},
                    {"text": "general relativity", "source": "thesis", "enabled": True},
                ]
            )
        )
        assert supply["default_note"] == radar.NOTE_KEYPHRASE_DEFAULT_SCOPE
        assert not re.search(r"\d", supply["default_note"])
        assert "default_note" not in radar.keyphrase_supply(
            [{"text": "dark energy", "source": "component", "enabled": True}]
        )


# ---------------------------------------------------------------------------
# 2. 主張の断片（IK-1391）
# ---------------------------------------------------------------------------


class TestClaimFragments:
    @pytest.mark.parametrize(
        "phrase",
        [
            "gamma-simplicity constraint on B",
            "short-wavelength spectrum unchanged",
            "area spectrum of A",
            "transition amplitude for spin networks",
        ],
    )
    def test_fragments_are_rejected(self, phrase):
        assert radar.is_claim_fragment_phrase(phrase)

    @pytest.mark.parametrize(
        "phrase",
        [
            "holonomies and fluxes",
            "large-angle CMB anomalies",
            "loop quantum cosmology",
            "Fingers of God",
            "Barbero-Immirzi parameter",
            "kurtosis",
        ],
    )
    def test_noun_phrases_are_kept(self, phrase):
        assert not radar.is_claim_fragment_phrase(phrase)


# ---------------------------------------------------------------------------
# 3. 該当件数（IK-1392）
# ---------------------------------------------------------------------------


class TestTotalScopeNote:
    def test_stages(self):
        assert search.total_scope_note(3, 3) == search.TOTAL_NOTE_ALL
        assert search.total_scope_note(949, 30) == search.TOTAL_NOTE_PART
        assert search.total_scope_note(127408, 40) == search.TOTAL_NOTE_VERY_BROAD
        assert search.total_scope_note(0, 0) == ""
        assert search.total_scope_note("x", 3) == ""

    def test_notes_carry_no_numbers(self):
        for note in (
            search.TOTAL_NOTE_ALL, search.TOTAL_NOTE_PART, search.TOTAL_NOTE_VERY_BROAD,
        ):
            assert not re.search(r"\d", note)

    @pytest.mark.parametrize("name", ["admin-paper-radar.js", "admin-paper-discovery.js"])
    def test_screens_do_not_print_the_raw_count(self, name):
        src = (FRONTEND / "js" / name).read_text(encoding="utf-8")
        assert "String(state.total)" not in src
        assert "state.totalNote" in src


# ---------------------------------------------------------------------------
# 4. 候補の間で区別にならない注釈（IK-1394）
# ---------------------------------------------------------------------------


def _shown_landings(items):
    return [
        c["landing"]["node_label"]
        for c in items
        if isinstance(c.get("landing"), dict) and not c["landing"].get("common")
    ]


class TestThinCommonAnnotations:
    def test_spinfoam_search_moves_the_hub_landing_to_one_fact(self):
        candidates = FIXTURE["s2_spinfoam"]["candidates"]
        items, facts = radar.thin_common_annotations(candidates)
        shown = _shown_landings(items)
        assert "運動学的量子化" not in shown
        assert "スピンフォーム模型" in shown
        assert any("運動学的量子化" in f for f in facts)
        # 着地の近さが全件同じ段階 → 候補ごとには書かない。
        assert all("nearness_label" not in c["landing"] for c in items if c.get("landing"))
        assert any("かなり近い" in f for f in facts)
        # 「新しい面」から Ashtekar-Lewandowski 測度（ハブ）が消える。
        assert not any(
            "Ashtekar-Lewandowski 測度" in (c.get("new_facets") or []) for c in items
        )
        # 着地を測れなかったとは言わない（キーは残り、common の印だけ付く）。
        assert sum(1 for c in items if c.get("landing")) == sum(
            1 for c in candidates if c.get("landing")
        )

    def test_review_default_hides_chern_simons_everywhere(self):
        items, facts = radar.thin_common_annotations(FIXTURE["review_default"]["candidates"])
        assert "Chern-Simons 理論" not in _shown_landings(items)
        assert not any("Chern-Simons 理論" in (c.get("new_facets") or []) for c in items)
        # 近さに 2 段階あるときは近さを残す。
        assert any(c["landing"].get("nearness_label") for c in items if c.get("landing"))

    def test_s3_area_hides_hub_facets(self):
        items, _facts = radar.thin_common_annotations(FIXTURE["s3_area"]["candidates"])
        facets = {f for c in items for f in c.get("new_facets") or []}
        assert not facets & {"Ashtekar-Lewandowski 測度", "Chern-Simons 理論", "ブラックホール"}

    def test_input_is_not_mutated_and_facts_have_no_numbers(self):
        candidates = FIXTURE["s1_lqc"]["candidates"]
        before = json.dumps(candidates, ensure_ascii=False, sort_keys=True)
        _items, facts = radar.thin_common_annotations(candidates)
        assert json.dumps(candidates, ensure_ascii=False, sort_keys=True) == before
        assert facts
        for fact in facts:
            assert not re.search(r"\d", fact)

    def test_few_candidates_are_left_alone(self):
        items = [
            {"arxiv_id": "a", "landing": {"node_label": "X", "nearness_label": "近い"}},
            {"arxiv_id": "b", "landing": {"node_label": "X", "nearness_label": "近い"}},
        ]
        out, facts = radar.thin_common_annotations(items)
        assert facts == []
        assert out[0]["landing"] == items[0]["landing"]


# ---------------------------------------------------------------------------
# 5. 取り出す順（IK-1393）
# ---------------------------------------------------------------------------


class TestFetchOrder:
    def test_vocabulary_and_labels_match(self):
        assert tuple(RADAR_FETCH_ORDER_LABELS) == schema.RADAR_FETCH_ORDERS

    def test_default_depends_on_distance_and_keyphrases(self):
        phrases = [{"text": "spin foam", "enabled": True}]
        assert radar.resolve_fetch_order(None, "near", phrases) == "match"
        assert radar.resolve_fetch_order(None, "near", []) == "newest"
        assert radar.resolve_fetch_order(None, "mid", phrases) == "newest"
        assert radar.resolve_fetch_order("newest", "near", phrases) == "newest"
        with pytest.raises(ValueError):
            radar.resolve_fetch_order("relevance_score", "near", phrases)

    def test_run_radar_search_asks_arxiv_once_with_the_order(self, monkeypatch):
        _stub_fetch_by_ids(monkeypatch, [_entry("2608.20293", categories=["astro-ph.CO"])])
        calls: list = []
        _stub_search(
            monkeypatch,
            [_entry("2608.00002", title="A Review of Dark Energy", summary="s")],
            recorder=calls,
        )
        _stub_band(monkeypatch)
        result = radar.run_radar_search(
            _seed_session(), "doc-1", distance="near",
            keyphrases=[{"text": "dark energy", "enabled": True}],
        )
        assert len(calls) == 1
        assert calls[0][1]["sort_by"] == arxiv_client.ARXIV_SORT_BY_MATCH
        assert result["fetch_order"] == "match"
        assert result["fetch_order_label"] == RADAR_FETCH_ORDER_LABELS["match"]
        assert result["band_population_note"] == radar.NOTE_BAND_POPULATION_RELEVANCE

        calls.clear()
        result = radar.run_radar_search(
            _seed_session(), "doc-1", distance="near", fetch_order="newest",
            keyphrases=[{"text": "dark energy", "enabled": True}],
        )
        assert calls[0][1]["sort_by"] == "submittedDate"
        assert result["band_population_note"] == radar.NOTE_BAND_POPULATION

    def test_arxiv_client_accepts_the_match_sort(self):
        assert arxiv_client.ARXIV_SORT_BY_MATCH in arxiv_client.SORT_BY_VALUES


# ---------------------------------------------------------------------------
# 6. 総説・講義の印（IK-1395）
# ---------------------------------------------------------------------------


class TestDocumentGenre:
    @pytest.mark.parametrize(
        "arxiv_id,kind",
        [
            ("2612.10143", "review"),   # Loop Quantum Cosmology: A Review of the Current Status
            ("2403.09364", "review"),   # Spinfoam Models for Quantum Gravity: Overview
            ("2607.22412", "lecture"),  # Les Houches lectures on Spinfoam Path Integrals
            ("2611.39722", "lecture"),  # Lecture Notes in Loop Quantum Gravity. LN5
        ],
    )
    def test_real_titles(self, arxiv_id, kind):
        titles = {
            c["arxiv_id"]: c["title"]
            for name in ("s1_lqc", "s2_spinfoam", "s3_area")
            for c in FIXTURE[name]["candidates"]
        }
        genre = radar.document_genre({"title": titles[arxiv_id]})
        assert genre["kind"] == kind
        assert genre["label"] == DOCUMENT_GENRE_LABELS[kind]
        assert genre["basis"] == "title"
        assert genre["cue"].casefold() in titles[arxiv_id].casefold()

    def test_research_titles_get_no_mark(self):
        marked = [
            c["arxiv_id"]
            for c in FIXTURE["s2_spinfoam"]["candidates"]
            if radar.document_genre({"title": c["title"]})
        ]
        assert sorted(marked) == ["2403.09364", "2607.22412"]

    @pytest.mark.parametrize(
        "comment",
        [
            "Accepted for publication in Physical Review D",
            "Under review at a journal",
            "12 pages, 3 figures",
        ],
    )
    def test_submission_comments_are_not_reviews(self, comment):
        assert radar.document_genre({"title": "A model", "comment": comment}) is None

    def test_comment_journal_and_summary_cues(self):
        assert radar.document_genre(
            {"title": "X", "comment": "Lecture notes for a summer school"}
        )["kind"] == "lecture"
        assert radar.document_genre(
            {"title": "X", "comment": "Invited review for a special issue"}
        )["kind"] == "review"
        assert radar.document_genre(
            {"title": "X", "journal_ref": "Living Reviews in Relativity 16 (2013) 3"}
        )["basis"] == "journal_ref"
        assert radar.document_genre(
            {"title": "X", "summary": "This report is addressed to non-experts."}
        )["kind"] == "review"
        # 研究論文に普通に出る言い方は数えない。
        assert radar.document_genre(
            {"title": "X", "summary": "We review the setup and then derive new bounds."}
        ) is None

    def test_atom_comment_and_journal_ref_are_parsed_but_not_in_the_dto(self):
        atom = """<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <entry>
    <id>http://arxiv.org/abs/2607.22412v1</id>
    <title>Spinfoam path integrals</title>
    <summary>s</summary>
    <arxiv:comment>Lecture notes, 80 pages</arxiv:comment>
    <arxiv:journal_ref>Lect. Notes Phys. 1 (2026)</arxiv:journal_ref>
  </entry>
</feed>"""
        _total, entries = arxiv_client.parse_atom(atom)
        assert entries[0].comment == "Lecture notes, 80 pages"
        assert entries[0].journal_ref.startswith("Lect. Notes")
        assert "comment" not in entries[0].to_dict()
        assert radar.document_genre(entries[0])["basis"] == "comment"

    def test_run_radar_search_attaches_the_mark(self, monkeypatch):
        _stub_fetch_by_ids(monkeypatch, [_entry("2608.20293", categories=["astro-ph.CO"])])
        _stub_search(
            monkeypatch,
            [
                _entry("2608.00002", title="Lectures on dark energy", summary="s"),
                _entry("2608.00003", title="Bounds on w", summary="s"),
            ],
        )
        _stub_band(monkeypatch)
        result = radar.run_radar_search(_seed_session(), "doc-1", distance="near")
        by_id = {c["arxiv_id"]: c for c in result["candidates"]}
        assert by_id["2608.00002"]["document_genre"]["kind"] == "lecture"
        assert "document_genre" not in by_id["2608.00003"]


# ---------------------------------------------------------------------------
# 7. 画面（3 点セットと逐語ミラー）
# ---------------------------------------------------------------------------


class TestRadarScreen:
    def _src(self):
        return (FRONTEND / "js" / "admin-paper-radar.js").read_text(encoding="utf-8")

    def test_fetch_order_selector_has_its_anchor_and_mirrors_labels(self):
        src = self._src()
        assert 'data-ui-anchor="materials.radar-fetch-order"' in src
        for key, label in RADAR_FETCH_ORDER_LABELS.items():
            assert '{ value: "%s", label: "%s" }' % (key, label) in src
        assert "payload.fetch_order = state.fetchOrder" in src

    def test_common_landing_and_genre_are_rendered_from_the_server(self):
        src = self._src()
        assert "if (landing.common) return \"\";" in src
        assert "candidate.document_genre" in src
        assert "keyphrase_supply.default_note" in src
        # 種類のラベルは JS に持たない（サーバの label を描く）。
        for label in DOCUMENT_GENRE_LABELS.values():
            assert label not in src

    def test_manual_section_and_anchor_table(self):
        from core.help_kb.admin_ui_anchors import ADMIN_UI_ANCHORS

        assert (
            ADMIN_UI_ANCHORS["materials.radar-fetch-order"]
            == "teacher/11-admin-materials.md#radar-fetch-order"
        )
        manual = (BACKEND.parent / "docs" / "manual" / "teacher" / "11-admin-materials.md")
        assert "{#radar-fetch-order}" in manual.read_text(encoding="utf-8")

    def test_admin_html_bumps_the_script_versions(self):
        html = (FRONTEND / "admin.html").read_text(encoding="utf-8")
        assert "admin-paper-radar.js?v=paper-radar-20261211-1" in html
