"""コース外の論文議論（センチネル ``_doc:``）の痕跡を、わたしの地図で辿れるようにする（IK-1257）。

fake rows のみ。正本: docs/features/personal_map_nearby_design.md（範囲モード）/
docs/features/corpus_roaming_design.md §5（センチネル）。
"""

from __future__ import annotations

from core.discuss.context import document_context_id
from core.personal_graph import journey, nearby, queries
from core.personal_graph.schema import PersonalAnchor, PersonalNode

_DOC = "11111111-1111-1111-1111-111111111111"
_OTHER = "22222222-2222-2222-2222-222222222222"


def _node(course_id=None, node_id="t1"):
    return PersonalNode(
        id=node_id, node_kind="question", label="q",
        anchor=PersonalAnchor(anchor_type="topic", anchor_id="_discussion", anchor_label="論文との議論"),
        topic_id="_discussion", course_id=course_id or document_context_id(_DOC),
        created_at="", facts=[], source={},
    )


def _graph(doc):
    return {
        "nodes": [{
            "component_id": f"m-{doc}", "graph_layer": "main", "label": "Theory basis",
            "linked_equation_ids": ["eq_a"],
        }],
        "edges": [],
    }


class _Net:
    nodes: list = []


def _patch(monkeypatch, *, graphs, links=None, names=None, others=None, cited=()):
    monkeypatch.setattr(queries, "fetch_topic_claim_binding", lambda cid, topic_id: {})
    monkeypatch.setattr(queries, "fetch_trace_cited_document_ids", lambda tid: list(cited))
    monkeypatch.setattr(queries, "fetch_component_graph", lambda d: _graph(d) if d in graphs else {})
    monkeypatch.setattr(queries, "fetch_document_titles", lambda ids: {d: f"論文{d[:2]}" for d in ids})
    monkeypatch.setattr(queries, "fetch_component_ledger_statuses", lambda ids, **_kw: {})
    monkeypatch.setattr(queries, "fetch_confirmed_identity_links", lambda d: list((links or {}).get(d, [])))
    monkeypatch.setattr(queries, "fetch_library_entry_names", lambda ids: {i: n for i, n in (names or {}).items() if i in ids})
    monkeypatch.setattr(queries, "fetch_confirmed_links_for_shared_part", lambda sp: list((others or {}).get(sp, [])))
    monkeypatch.setattr(nearby, "_resolve_range_atlas_context", lambda cid, tid: None)
    monkeypatch.setattr(nearby, "_claim_summaries_for_graphs", lambda entries: {})


def _range(start, can_view=None):
    return nearby._nearby_for_topic_anchor(
        start, _Net(), mode="near", center_component_id=None,
        can_view_document=can_view, user_id="u1",
    )


class TestSentinelCourseDocuments:
    def test_sentinel_resolves_to_the_one_document_without_db(self):
        # センチネルは learning_courses に流さない（DB に触れずに 1 論文を返す）。
        assert queries.fetch_course_document_ids(document_context_id(_DOC)) == {_DOC}


class TestDocumentDiscussionRange:
    def test_range_shows_the_discussed_paper(self, monkeypatch):
        _patch(monkeypatch, graphs={_DOC})
        result = _range(_node())
        assert result["available"] is True
        assert result["mode"] == nearby.MODE_RANGE
        assert nearby.FACT_RANGE_DOCUMENT_DISCUSSION in result["facts"]
        # 「トピック」の言い回しを使わない・着地画面（コース外に無い）を勧めない。
        assert not any("トピック" in f for f in result["facts"])
        assert result["facts"][-1] == nearby.FACT_DOCUMENT_DISCUSS_SHARPEN
        assert "着地画面" not in nearby.FACT_DOCUMENT_DISCUSS_SHARPEN

    def test_invisible_document_is_not_shown(self, monkeypatch):
        _patch(monkeypatch, graphs={_DOC})
        result = _range(_node(), can_view=lambda u, d: False)
        assert result["available"] is False

    def test_paper_level_shared_part_thread(self, monkeypatch):
        link = {"instance_element_type": "equation", "instance_element_id": "eq_x", "shared_part_id": "sp1"}
        _patch(
            monkeypatch, graphs={_DOC},
            links={_DOC: [link]}, names={"sp1": "CPL パラメータ化"},
            others={"sp1": [link, {"instance_document_id": _OTHER, "shared_part_id": "sp1"}]},
        )
        # 式 eq_x はどの main ノードにも束ねられていないが、論文単位の対応は出す。
        result = _range(_node(), can_view=lambda u, d: True)
        joined = "".join(result["facts"])
        assert "共通部品『CPL パラメータ化』" in joined
        assert f"論文『論文{_OTHER[:2]}』" in joined

    def test_shared_part_hidden_when_other_paper_invisible(self, monkeypatch):
        link = {"instance_element_type": "equation", "instance_element_id": "eq_x", "shared_part_id": "sp1"}
        _patch(
            monkeypatch, graphs={_DOC},
            links={_DOC: [link]}, names={"sp1": "CPL"},
            others={"sp1": [{"instance_document_id": _OTHER}]},
        )
        result = _range(_node(), can_view=lambda u, d: d == _DOC)
        assert not any("共通部品" in f for f in result["facts"])

    def test_inactive_entry_gives_no_thread(self, monkeypatch):
        # 凍結版の名前が引けない（未凍結・retired）部品は糸にしない（IK-0954）。
        link = {"instance_element_type": "equation", "instance_element_id": "eq_x", "shared_part_id": "sp1"}
        _patch(monkeypatch, graphs={_DOC}, links={_DOC: [link]}, names={},
               others={"sp1": [{"instance_document_id": _OTHER}]})
        result = _range(_node(), can_view=lambda u, d: True)
        assert not any("共通部品" in f for f in result["facts"])


class TestDocumentDiscussionJourney:
    def test_journey_starts_from_the_discussed_paper_without_citations(self, monkeypatch):
        link = {"instance_element_type": "equation", "instance_element_id": "eq_x", "shared_part_id": "sp1"}
        _patch(
            monkeypatch, graphs={_DOC}, links={_DOC: [link]}, names={"sp1": "CPL"},
            others={"sp1": [{"instance_document_id": _OTHER}]},
        )
        start = _node()
        topic_range = journey._cited_range_for_node("u1", start, can_view_document=lambda u, d: True)
        assert topic_range["basis"] == "document"
        assert topic_range["paper_links"][0]["document_id"] == _OTHER

        class _N:
            nodes = [start]
        result = journey.build_person_journey(
            start, _N(), {}, [], {}, {}, {}, set(), topic_range=topic_range,
        )
        facts = [s["fact"] for s in result["steps"]]
        assert facts[0] == journey.FACT_DOCUMENT_RANGE_PREAMBLE
        assert any("共通部品『CPL』" in f and "論文どうしの対応" in f for f in facts)
        doc_steps = [s for s in result["steps"] if s["ref"]["kind"] == "document"]
        assert doc_steps and doc_steps[0]["ref"]["id"] == _OTHER


class TestSharpenFact:
    def test_course_discussion_keeps_landing_outlet(self):
        assert nearby.sharpen_fact_for(_node(course_id="c1")) == nearby.FACT_DISCUSS_SHARPEN

    def test_document_discussion_points_to_the_opening_equations(self):
        assert nearby.sharpen_fact_for(_node()) == nearby.FACT_DOCUMENT_DISCUSS_SHARPEN
