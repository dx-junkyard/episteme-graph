"""ks_loop 第 1 周 担当 C — 既存の画面（攻略の型・手法のカード・2 本の論文の比較）の是正（IK-1320〜IK-1323）。

- B5: 教員・研究者の面は候補も見せる（確定と分けた「候補（未確認）」の段）。学習者向けは確定だけ（AK-O1 不変）。
- 比較の主語は論文の題（「この論文」と言わない）。
- 確定の画面から原文へ（主張の逐語と在りか）。確定の理由は任意で監査に残す。
- B1（既存側）: 攻略の型の可視集合は論文単位で開ける論文だけ（``services.list_research_visible_document_ids``）。
- カードの「何も手放さない」と「論文によって変わります」が並んで矛盾に読める件（典型と添える）。
"""

from __future__ import annotations

import ast
import sys
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import routes.attack_patterns as route  # noqa: E402
from core.attack_patterns import derive, projection, readings_store, schema  # noqa: E402
from tests.test_attack_patterns_resolve import strategy_cards  # noqa: E402

DOC = str(uuid.UUID(int=7))
DOC_B = str(uuid.UUID(int=8))
DOC_C = str(uuid.UUID(int=10))
TEACHER = {"id": "22222222-2222-2222-2222-222222222222", "role": "TEACHER"}
JS = ROOT / "frontend" / "public" / "js"


def _cards():
    return strategy_cards()


def _first_card():
    cards = _cards()
    key = sorted(cards)[0]
    return key, cards[key]


def _row(**over):
    _key, card = _first_card()
    row = {"id": str(uuid.uuid4()), "document_id": DOC, "obstacle_kind": "small_ratio",
           "strategy_entry_id": card["entry_id"], "concession_kind": "", "obstacle_claim_keys": [],
           "concession_claim_keys": [], "step_keys": [], "about_entry_ids": [], "status": "confirmed",
           "origin": "ai_reading", "reading_key": "ar1:x", "basis": {}, "decided_by": None,
           "dismiss_reason": "", "created_by": None}
    row.update(over)
    return row


# --- store ---------------------------------------------------------------------
class _Recorder:
    def __init__(self):
        self.calls: list = []

    def execute(self, stmt, params=None):
        self.calls.append((str(stmt), dict(params or {})))

        class _R:
            def mappings(self):
                return self

            def fetchall(self):
                return []

        return _R()


def test_load_readings_filters_status_and_fails_closed():
    rec = _Recorder()
    assert readings_store.load_readings(rec, visible_document_ids=set(), statuses=("confirmed",)) == []
    assert readings_store.load_readings(rec, visible_document_ids={DOC}, statuses=("dismissed", "nope")) == []
    assert rec.calls == []  # 空の集合・語彙外の状態だけなら SQL を出さない
    readings_store.load_readings(rec, visible_document_ids={DOC}, statuses=readings_store.LISTABLE_STATUSES)
    sql, params = rec.calls[0]
    assert "status = ANY(:statuses)" in sql and sorted(params["statuses"]) == ["candidate", "confirmed"]
    rec2 = _Recorder()
    readings_store.load_confirmed_readings(rec2, visible_document_ids={DOC})
    assert rec2.calls[0][1]["statuses"] == ["confirmed"]


# --- derive --------------------------------------------------------------------
def test_papers_dto_separates_candidates_and_skips_confirmed_docs():
    rows = [_row()]
    cand = [_row(status="candidate"), _row(document_id=DOC_B, status="candidate")]
    titles = {DOC: "Paper A", DOC_B: "Paper B"}
    out = derive.papers_dto(rows, titles, hidden=False, candidate_rows=cand,
                            details={DOC_B: {"concessions": ["細部を手放す"], "methods": []}})
    assert [p["title"] for p in out["papers"]] == ["Paper A"]
    assert out["candidate_papers"] == [{"document_id": DOC_B, "title": "Paper B", "concessions": ["細部を手放す"]}]
    assert out["candidate_papers_label"] == schema.CANDIDATE_SECTION_LABEL
    # 候補を渡さない呼び方（学習者・旧来）はキーを足さない
    assert "candidate_papers" not in derive.papers_dto(rows, titles, hidden=False)


def test_card_dto_fact_when_only_candidates():
    key, _card = _first_card()
    papers = derive.papers_dto([], {DOC_B: "Paper B"}, hidden=False,
                               candidate_rows=[_row(document_id=DOC_B, status="candidate")])
    dto = projection.build_card_dto(_cards(), {}, key, papers=papers)
    assert dto["papers"] == [] and dto["papers_facts"] == [schema.FACT_NO_CONFIRMED_PAPERS_WITH_CANDIDATES]
    assert dto["candidate_papers"][0]["title"] == "Paper B"


def test_table_usage_candidate_rows_and_fact():
    cards = _cards()
    usage = derive.table_usage([], cards, {DOC: "Paper A"}, candidate_rows=[_row(status="candidate")])
    assert usage["small_ratio"]["papers"] == []
    assert usage["small_ratio"]["candidate_papers"] == [{"document_id": DOC, "title": "Paper A"}]
    assert usage["small_ratio"]["candidate_strategies"]
    table = projection.build_table(cards, usage)
    small = next(r for r in table["rows"] if r["obstacle_key"] == "small_ratio")
    assert schema.FACT_NO_CONFIRMED_EXAMPLE_FOR_OBSTACLE in small["facts"]
    assert table["candidate_label"] == schema.CANDIDATE_SECTION_LABEL
    other = next(r for r in table["rows"] if r["obstacle_key"] != "small_ratio")
    assert schema.FACT_NO_EXAMPLE_FOR_OBSTACLE in other["facts"]


def test_compare_attacks_names_papers_by_title_and_marks_status_in_rows():
    """ks_loop 第 2 周 Y5: 確定と候補を段で切らず、行の中で左右それぞれの確かさを言う。"""
    cards = _cards()
    a = [_row(status="candidate")]
    b = [_row(document_id=DOC_B, status="candidate"), _row(document_id=DOC_B, obstacle_kind="too_costly")]
    out = derive.compare_attacks(a, b, cards, title_a="Kurtosis", title_b="", include_candidates=True)
    assert "candidates" not in out and "both" not in out
    row = out["same_strategy"][0]
    assert row["sure"] == "includes_candidate"
    assert {e["status"] for e in row["a"]} == {"candidate"}
    assert {e["status"] for e in row["b"]} == {"candidate", "confirmed"}
    assert all("この論文" not in f for f in out["facts"])
    plain = derive.compare_attacks([], [], cards)
    assert schema.FACT_NO_CONFIRMED_READINGS_FOR_TEMPLATE.format(title="論文 A") in plain["facts"]


def test_compare_attacks_prefers_reading_concession():
    cards = _cards()
    a = [_row(concession_kind="assurance")]
    out = derive.compare_attacks(a, [], cards)
    from core.attack_patterns import vocab

    texts = [e["concession_text"] for e in out["a_only"]]
    assert texts == [vocab.concession_name("assurance")]  # カードの値ではなく読み取りの値


def test_pick_source_quote_exact_sentence_then_paragraph_then_none():
    rows = [
        {"block_id": "b1", "section_id": "sec_1", "span_start": 0, "span_end": 10, "evidence_role": "sentence_quote",
         "evidence_text": "First one."},
        {"block_id": "b1", "section_id": "sec_1", "span_start": 0, "span_end": 40, "evidence_role": "source_quote",
         "evidence_text": "First one. Second sentence here."},
    ]
    hit = derive.pick_source_quote({"block_id": "b1", "span": (0, 10)}, rows)
    assert hit == {"text": "First one.", "scope": "sentence", "section_id": "sec_1"}
    para = derive.pick_source_quote({"block_id": "b1", "span": (11, 30)}, rows)
    assert para["scope"] == "paragraph" and para["text"].startswith("First one.")
    assert derive.pick_source_quote({"block_id": "b1", "span": None}, rows)["scope"] == "paragraph"
    assert derive.pick_source_quote({"block_id": "b2", "span": (0, 10)}, rows) is None
    assert derive.pick_source_quote({"block_id": "", "span": (0, 10)}, rows) is None
    assert derive._span_of("span_00000_00128_tex_b129") == (0, 128)
    assert derive._span_of("span_001") is None


def test_reading_dto_carries_source_quote_and_section():
    index = {"claims": {"k1:a": {"claim_id": "c1", "text": "Rewritten.", "about_entry_ids": [],
                                 "section_id": "sec_2",
                                 "source_quote": {"text": "Verbatim.", "scope": "sentence", "section_id": "sec_2"}}},
             "steps": {}}
    dto = derive.reading_dto(_row(obstacle_claim_keys=["k1:a"]), index, strategy_cards=_cards())
    claim = dto["obstacle_claims"][0]
    assert claim["text"] == "Rewritten." and claim["source_quote"] == "Verbatim."
    assert claim["source_quote_label"] == schema.SOURCE_QUOTE_LABELS["sentence"] and claim["section_id"] == "sec_2"


# --- routes --------------------------------------------------------------------
class _Session:
    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


@pytest.fixture
def env(monkeypatch):
    audits: list = []
    monkeypatch.setattr(route, "get_session", lambda: _Session())
    monkeypatch.setattr(route, "_load_strategy_cards", _cards)
    monkeypatch.setattr(route, "_load_method_cards", lambda: {})
    monkeypatch.setattr(route, "record_review_event", lambda *a, **k: audits.append(a))
    monkeypatch.setattr(route, "_visible_documents", lambda user: {DOC, DOC_B})
    monkeypatch.setattr(route, "_titles", lambda s, ids: {DOC: "Paper A", DOC_B: "Paper B"})
    monkeypatch.setattr(route.readings_store, "confirmed_outside_exists", lambda s, **k: False)
    monkeypatch.setattr(route.derive, "paper_details", lambda s, rows, **k: {})

    def _listable(s, *, visible_document_ids, statuses, **k):
        rows = [_row(), _row(document_id=DOC_B, status="candidate")]
        return [r for r in rows if r["status"] in statuses and r["document_id"] in visible_document_ids]

    monkeypatch.setattr(route.readings_store, "load_readings", _listable)
    return {"audits": audits}


def test_card_table_compare_show_candidates_for_teachers(env):
    key, _card = _first_card()
    dto = route.get_attack_pattern(key, current_user=TEACHER)
    assert [p["title"] for p in dto["papers"]] == ["Paper A"]
    assert [p["title"] for p in dto["candidate_papers"]] == ["Paper B"]
    table = route.list_attack_patterns(current_user=TEACHER)
    small = next(r for r in table["rows"] if r["obstacle_key"] == "small_ratio")
    assert [p["title"] for p in small["candidate_papers"]] == ["Paper B"]
    out = route.compare_attack_patterns(about=None, obstacle="small_ratio", current_user=TEACHER)
    assert [p["title"] for g in out["candidate_groups"] for p in g["papers"]] == ["Paper B"]
    assert out["candidate_label"] == schema.CANDIDATE_SECTION_LABEL


def test_approve_reason_goes_to_audit_only(env, monkeypatch):
    monkeypatch.setattr(route.readings_store, "get", lambda s, rid: _row(id=rid, status="candidate"))
    monkeypatch.setattr(route, "_ensure_document_editable", lambda d, u: [{"document_id": d}])
    monkeypatch.setattr(route.readings_store, "decide", lambda s, **k: _row(id=k["reading_id"], status="confirmed"))
    monkeypatch.setattr(route, "_public_rows", lambda s, d, rows, cards: [{"id": rows[0]["id"]}])
    rid = str(uuid.UUID(int=21))
    route.patch_attack_reading(rid, route.AttackReadingPatch(action="approve", reason="原文 ev_0017 と一致"),
                               current_user=TEACHER)
    assert env["audits"][-1][-1]["reason"] == "原文 ev_0017 と一致"
    route.patch_attack_reading(rid, route.AttackReadingPatch(action="approve"), current_user=TEACHER)
    assert "reason" not in env["audits"][-1][-1]


def test_visible_documents_use_research_scope(monkeypatch):
    import services

    called = {}

    def _research(uid):
        called["uid"] = uid
        return [DOC]

    monkeypatch.setattr(services, "list_research_visible_document_ids", _research, raising=False)
    monkeypatch.setattr(services, "list_visible_document_ids",
                        lambda uid: (_ for _ in ()).throw(AssertionError("course-wide set must not be used")))
    assert route._visible_documents(TEACHER) == {DOC} and called["uid"] == TEACHER["id"]
    monkeypatch.delattr(services, "list_research_visible_document_ids")
    assert route._visible_documents(TEACHER) == set()  # 判定できなければ空（fail-closed）


def test_route_does_not_use_course_wide_visibility():
    src = (BACKEND / "api" / "routes" / "attack_patterns.py").read_text(encoding="utf-8")
    assert "list_visible_document_ids" not in src and "list_research_visible_document_ids" in src


# --- 学習者向けは確定だけ（AK-O1）---------------------------------------------
def test_learner_paths_read_confirmed_only():
    for path in (BACKEND / "core" / "attack_patterns" / "learner.py",
                 BACKEND / "api" / "routes" / "attack_patterns_learning.py"):
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src)
        called = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        assert "load_readings" not in called, path
        assert "LISTABLE_STATUSES" not in src and "candidate_papers" not in src, path
        assert "include_candidates" not in src and "paper_details" not in src, path
    from core.attack_patterns import learner

    assert "candidate_papers" not in learner.LEARNER_CARD_KEYS


# --- 画面（静的）---------------------------------------------------------------
def test_method_card_renders_candidate_section_only_for_admin():
    src = (JS / "method-card.js").read_text(encoding="utf-8")
    assert "isLearner() ? [] :" in src and "candidate_papers_label" in src
    assert "candidate_groups" in src and "candidate_label" in src
    assert 'ak_typical: "典型: "' in src and "ak_paper_concession" in src


def test_graph_review_source_quote_and_locate():
    src = (JS / "admin-graph-review.js").read_text(encoding="utf-8")
    assert 'data-ui-anchor="graph-review.attack-source"' in src
    assert "source_quote" in src and "data-graph-review-attack-locate" in src
    assert "graph-review-attack-approve-reason" in src and "payload.reason = reason" in src


def test_paper_compare_marks_status_inside_rows():
    """ks_loop 第 2 周 Y5（§19.8）: 候補の段を別に描かず、行の中で確かさを言う。"""
    src = (JS / "admin-paper-compare.js").read_text(encoding="utf-8")
    assert "attacks.candidates" not in src and "attacks.same_strategy" in src and "entry.status_label" in src


def test_research_visible_resolver_is_the_real_services_function(monkeypatch):
    """担当 A の正本（実物）を import して、route がそれを呼ぶことを確かめる（差し替えの属性を作らない）。"""
    import inspect

    import services

    real = services.list_research_visible_document_ids
    assert list(inspect.signature(real).parameters) == ["user_id"]
    seen = {}

    def _spy(uid):
        seen["uid"] = uid
        return {DOC}

    monkeypatch.setattr(services, "list_research_visible_document_ids", _spy)  # raising=True: 実在が前提
    assert route._visible_documents(TEACHER) == {DOC} and seen["uid"] == TEACHER["id"]
