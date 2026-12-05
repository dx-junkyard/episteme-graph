"""論文レーダー §26（2026-11-26・IK-1225〜IK-1229）— 教師ペルソナ T2 の所見 7・8・9・12 の是正。

1. 供給: 否定・除外の文脈の句を外す / 論文自身が名付けた名前・複数語の固有名の修飾語・単位の組・
   数詞の切れ端・採った句の切れ端を供給しない / 主張の概念の 1 語は自己要約に現れるときだけ
2. 検索式: 長い句は完全一致に加えて内容語のすべて（画面の一致チップも同じ規則）
3. 距離帯: 実測校正した閾値（0.60 / 0.50）と、帯の決め方の事実文
4. 着地予測: コースが無くても起点の配置から照合する分野を選ぶ
5. 比較文: 留保は固定の注意書き 1 つ・本文は断定調 / 関係の種類の決め方

実データの形（開発 DB の 06b3d852 / 18f79546 / 3ae398d3 / bf2204b2）を写す。arXiv・LLM は呼ばない。
"""

from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
sys.path.insert(0, str(BACKEND.parent / "src"))

from core.label_vocab import (  # noqa: E402
    RADAR_DISTANCE_LABEL_FAR,
    RADAR_DISTANCE_LABEL_MID,
    RADAR_DISTANCE_LABEL_NEAR,
    RADAR_DISTANCE_SCALE,
)
from core.paper_discovery import compare, radar, search  # noqa: E402

from tests.test_paper_radar_core import _seed_session  # noqa: E402

HORNDESKI_TITLE = (
    "Linear perturbation theory and structure formation in a Horndeski theory of gravity "
    "without dark matter"
)
HORNDESKI_SUMMARY = (
    "We study the formation and evolution of the cosmic large-scale structure (LSS) in a "
    "scalar-tensor Horndeski theory of gravity without dark matter. We impose that this theory "
    "reduces to Refracted Gravity (RG) in the weak-field limit. RG provides the gravitational "
    "boost required to describe both the dynamics of galaxies and galaxy clusters without dark "
    "matter."
)
MERCURY_TITLE = "Mercury (Hg): a relativistic N-body simulation for Horndeski gravity"
MERCURY_SUMMARY = (
    "We present Mercury, a relativistic $N$-body code for cosmological simulations in the "
    "$α$-basis formulation of Horndeski gravity. This generalises our previous implementation "
    "of Horndeski subclass models, namely $k$-essence and kinetic gravity braiding (KGB). "
    "We demonstrate the latter using nKGB, the Cubic Galileon, and Brans--Dicke models."
)


def _texts(pairs):
    return [text for text, _source in pairs]


class TestNegatedContext:
    def test_without_phrase_is_cut(self):
        body, negated = radar.split_negated_phrases("structure in a Horndeski theory without dark matter")
        assert negated == ["dark matter"]
        assert "dark matter" not in body

    def test_two_word_negators_and_gap_articles(self):
        _body, negated = radar.split_negated_phrases(
            "a fluid model instead of the scalar field and rather than general relativity"
        )
        assert negated == ["scalar field", "general relativity"]

    def test_title_negation_never_supplies_the_contrast(self):
        supply = _texts(radar.title_thesis_keyphrases(HORNDESKI_TITLE, "", summary=HORNDESKI_SUMMARY))
        assert "dark matter" not in [s.casefold() for s in supply]
        assert "Horndeski theory of gravity" in supply

    def test_concepts_obey_the_title_negation(self):
        kept = radar.filter_concept_phrases(
            ["cold dark matter", "Refracted Gravity"], title=HORNDESKI_TITLE,
            summary=HORNDESKI_SUMMARY,
        )
        assert kept == ["Refracted Gravity"]


class TestSupplyQuality:
    def test_introduced_name_is_not_supplied(self):
        assert radar.introduced_names([MERCURY_SUMMARY]) == ["Mercury"]
        supply = _texts(radar.title_thesis_keyphrases(MERCURY_TITLE, "", summary=MERCURY_SUMMARY))
        assert "Mercury" not in supply
        assert "Horndeski gravity" in supply

    def test_capital_modifier_of_multiword_name_is_not_a_proper_noun(self):
        nouns = radar.proper_noun_keyphrases([MERCURY_SUMMARY], limit=5)
        assert "Cubic" not in nouns
        assert "Galileon" in nouns

    def test_unit_pair_is_not_a_keyphrase(self):
        assert not radar.is_quality_keyphrase("h/Mpc")
        assert not radar.is_quality_keyphrase("Mpc/h")
        assert radar.is_quality_keyphrase("Mpc/h units")

    def test_number_word_fragment_is_not_supplied(self):
        thesis = "We derive two independent kurtosis relations. The two independent relations hold."
        supply = _texts(radar.title_thesis_keyphrases("Kurtosis relations", thesis))
        assert not any(s.casefold().startswith("two ") for s in supply)

    def test_fragment_upgrades_to_the_material_phrase(self):
        title = "Kurtosis consistency relation in large-scale structure as a probe of gravity theories"
        thesis = "Derive consistency relation and consistency relation from large-scale structure"
        summary = "We construct the kurtosis consistency relations for gravity theories."
        supply = _texts(radar.title_thesis_keyphrases(title, thesis, summary=summary))
        assert "Kurtosis consistency relation" in supply
        assert "Kurtosis consistency" not in supply

    def test_unrelated_overlap_stays_separate(self):
        assert radar._fragment_join(
            "large scale structure", "structure formation", ["large scale structure in structure formation"]
        ) == ""

    def test_single_word_concept_needs_the_self_summary(self):
        kept = radar.filter_concept_phrases(
            ["offset", "kurtosis", "galaxy bias"],
            title="Kurtosis consistency relation", summary="We build relations.",
        )
        assert kept == ["kurtosis", "galaxy bias"]


class TestRelaxedQueryTerm:
    def test_of_compound_also_matches_all_content_words(self):
        term = search.keyphrase_query_term("Horndeski theory of gravity")
        assert term == (
            '(all:"Horndeski theory of gravity" OR '
            '(all:"Horndeski" AND all:"theory" AND all:"gravity"))'
        )

    def test_lowercase_general_phrase_stays_exact(self):
        assert search.keyphrase_query_term("Linear perturbation theory") == 'all:"Linear perturbation theory"'
        assert search.keyphrase_query_term("dark matter") == 'all:"dark matter"'

    def test_distinctive_word_triggers_relaxation(self):
        assert search.keyphrase_matches_all_words("relativistic N-body simulation")
        assert not search.keyphrase_matches_all_words("kinetic gravity braiding")

    def test_chip_matching_uses_the_same_rule(self):
        entry = {"title": "Horndeski gravity on nonlinear scales", "summary": "A theory test."}
        hits = search.matched_keyphrases(entry, [{"text": "Horndeski theory of gravity"}])
        assert hits == ["Horndeski theory of gravity"]
        assert search.matched_keyphrases(entry, [{"text": "Linear perturbation theory"}]) == []

    def test_query_builder_uses_the_term(self):
        query = search.build_search_query(["astro-ph.CO"], ["Horndeski theory of gravity", "dark energy"])
        assert '(all:"Horndeski" AND all:"theory" AND all:"gravity")' in query
        assert 'all:"dark energy"' in query


class TestDistanceBands:
    def test_calibrated_bands_split_the_same_field(self):
        # 実測（§26）: 同じ下位分野 ≥ 0.60 / 同じ分野の別主題 0.50〜0.60 / それ未満。
        assert RADAR_DISTANCE_SCALE.label_for(0.67) == RADAR_DISTANCE_LABEL_NEAR
        assert RADAR_DISTANCE_SCALE.label_for(0.54) == RADAR_DISTANCE_LABEL_MID
        assert RADAR_DISTANCE_SCALE.label_for(0.47) == RADAR_DISTANCE_LABEL_FAR

    def test_band_note_says_how_bands_are_decided(self):
        assert "起点の論文の本文" in radar.NOTE_BAND_POPULATION
        assert "候補の中での比較" not in radar.NOTE_BAND_POPULATION
        assert "取得していない論文" in radar.NOTE_BAND_POPULATION


class TestDomainFromPlacement:
    PLACEMENTS = [
        {"document_id": "doc-1", "domain_key": "astrophysics", "node_id": "n1", "status": "inferred"},
        {"document_id": "doc-1", "domain_key": "astrophysics", "node_id": "n2", "status": "inferred"},
        {"document_id": "doc-1", "domain_key": "particle_physics", "node_id": "n3", "status": "inferred"},
        {"document_id": "doc-1", "domain_key": "particle_physics", "node_id": "n4", "status": "superseded"},
        {"document_id": "doc-1", "domain_key": "particle_physics", "node_id": "n5", "status": "rejected"},
    ]

    def test_most_placed_live_domain(self):
        session = _seed_session(courses=[], placements=self.PLACEMENTS)
        assert radar.placement_domain_key(session, "doc-1") == "astrophysics"

    def test_seed_falls_back_to_placement(self):
        session = _seed_session(courses=[], placements=self.PLACEMENTS)
        seed = radar.resolve_seed(session, "doc-1", fetch_arxiv=False)
        assert seed["domain_key"] == "astrophysics"
        assert seed["domain_source"] == radar.DOMAIN_SOURCE_PLACEMENT

    def test_course_binding_wins(self):
        session = _seed_session(placements=self.PLACEMENTS)
        seed = radar.resolve_seed(session, "doc-1", fetch_arxiv=False)
        assert seed["domain_source"] == radar.DOMAIN_SOURCE_COURSE

    def test_no_course_no_placement_keeps_the_no_domain_fact(self):
        session = _seed_session(courses=[])
        seed = radar.resolve_seed(session, "doc-1", fetch_arxiv=False)
        assert seed["domain_key"] == "" and seed["domain_source"] == ""
        assert radar.relation_facts(seed, None, lambda key: None)[0] == radar.FACT_RELATION_NO_DOMAIN

    def test_placement_domain_is_disclosed_when_compared(self):
        seed = {"domain_key": "astrophysics", "domain_source": radar.DOMAIN_SOURCE_PLACEMENT}
        context = {"anchors": [], "skeleton_version": "2026.1"}
        facts = radar.relation_facts(seed, context, lambda key: context)
        assert radar.FACT_RELATION_DOMAIN_FROM_PLACEMENT in facts
        no_anchor = radar.relation_facts(seed, None, lambda key: None)
        assert radar.FACT_RELATION_NO_ANCHORS in no_anchor


class TestCompareStyle:
    def _prompt(self):
        return compare.build_prompt({"title": "t", "summary": "s"}, [])

    def test_style_rule_replaces_per_sentence_hedging(self):
        prompt = self._prompt()
        assert compare.COMPARE_STYLE_RULE in prompt
        assert "推量形で書く" not in prompt
        assert "〜ようだ" in compare.COMPARE_STYLE_RULE  # 付けない語として名指しする

    def test_relation_order_rule(self):
        prompt = self._prompt()
        assert compare.COMPARE_RELATION_ORDER_RULE in prompt
        assert prompt.index(compare.COMPARE_RELATION_ORDER_RULE) > prompt.index("relation_kind は次のいずれか")

    def test_caveat_still_fixed_on_the_server(self):
        assert "AI の推定" in compare.CAVEAT
