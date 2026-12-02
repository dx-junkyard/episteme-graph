"""攻略の型のライブラリ Phase 3 — 学習者向け API（§11・AK-O1・実 DB 不使用）。

- カード: 受講ゲート・凍結版だけ・現れる論文はこのコースの教材の中だけ。
- 筋: このコースのソースの中だけ（それ以外は 404）・document 直付けは ``can_view`` ゲート・確定が無ければ ``available:false``。
- discuss の開幕: 確定した読み取りのある論文にだけ ``attack_storyline_available`` の印・確定ゼロなら DTO は不変。
- 手法のカードの学習者 DTO: 凍結版のある攻略の型だけを ``serves_strategies`` に・無ければキーなし。
"""

from __future__ import annotations

import copy
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import routes.attack_patterns_learning as route  # noqa: E402
from core.attack_patterns import learner  # noqa: E402
from tests.guardrail_helpers import iter_app_routes  # noqa: E402
from tests.test_attack_patterns_learner_core import ALL, INDEX, KEY_A, KEY_B, entry_id, row  # noqa: E402

COURSE = "course-1"
DOC = str(uuid.UUID(int=7))
OTHER = str(uuid.UUID(int=8))
STUDENT = {"id": "33333333-3333-3333-3333-333333333333", "role": "STUDENT"}


class _Session:
    def __init__(self):
        self.closed = 0

    def close(self):
        self.closed += 1


@pytest.fixture
def env(monkeypatch):
    state = {"sources": {DOC}, "frozen": dict(ALL), "rows": [row()], "confirmed_papers": [DOC],
             "can_view": True, "found": True}
    session = _Session()
    monkeypatch.setattr(route, "get_session", lambda: session)
    monkeypatch.setattr(route, "get_accessible_course_data", lambda uid, cid: {"id": cid} if cid == COURSE else None)
    monkeypatch.setattr(route, "list_course_source_document_ids", lambda data: set(state["sources"]))
    monkeypatch.setattr(route, "resolve_document_access", lambda uid, ref: SimpleNamespace(
        found=state["found"], can_view=state["can_view"], document_id=DOC if ref in (DOC, "mat-1") else ref,
    ))
    monkeypatch.setattr(learner, "load_frozen_strategy_cards", lambda s: state["frozen"])
    monkeypatch.setattr(learner, "_load_frozen_method_cards", lambda s: {})
    monkeypatch.setattr(learner.readings_store, "load_document_readings",
                        lambda s, d, *, statuses: [r for r in state["rows"] if r["status"] in statuses])
    monkeypatch.setattr(learner.derive, "load_ref_index", lambda s, d, rows: INDEX)

    def _confirmed(session, *, visible_document_ids, strategy_entry_id=None, **_k):
        state["papers_visible"] = set(visible_document_ids)
        return [{"document_id": d} for d in state["confirmed_papers"] if d in set(visible_document_ids)]

    monkeypatch.setattr(learner.readings_store, "load_confirmed_readings", _confirmed)
    monkeypatch.setattr(learner.derive, "load_document_titles", lambda s, ids: {d: f"題 {d[-1]}" for d in ids})
    import core.method_cards.store as mc_store

    monkeypatch.setattr(mc_store, "load_frozen_cards", lambda s: {})
    state["session"] = session
    return state


class TestRegistration:
    def test_routes_are_registered_with_learner_display_route(self):
        from display_route import LearnerDisplayRoute
        from main import app

        paths = {r.path: r for r in iter_app_routes(app) if "/api/learning" in getattr(r, "path", "")}
        for path in (
            "/api/learning/courses/{course_id}/attack-patterns/{strategy_key}",
            "/api/learning/courses/{course_id}/documents/{document_id}/attack-storyline",
            "/api/learning/documents/{document_ref}/attack-storyline",
        ):
            assert path in paths, path
            assert isinstance(paths[path], LearnerDisplayRoute)
            assert paths[path].methods == {"GET"}


class TestCard:
    def test_course_gate(self, env):
        with pytest.raises(HTTPException) as exc:
            route.get_learner_attack_pattern("other", KEY_A, current_user=STUDENT)
        assert exc.value.status_code == 404

    def test_frozen_card_with_course_papers(self, env):
        env["confirmed_papers"] = [DOC, OTHER]
        dto = route.get_learner_attack_pattern(COURSE, KEY_A, current_user=STUDENT)
        assert dto["available"] is True
        assert set(dto) <= learner.LEARNER_CARD_KEYS
        assert env["papers_visible"] == {DOC}
        assert [p["document_id"] for p in dto["papers"]] == [DOC]
        assert env["session"].closed == 1

    def test_unfrozen_card_is_unavailable(self, env):
        env["frozen"] = {KEY_B: ALL[KEY_B]}
        dto = route.get_learner_attack_pattern(COURSE, KEY_A, current_user=STUDENT)
        assert dto["available"] is False and dto["card_ref"] is None

    def test_card_survives_db_failure(self, env, monkeypatch):
        def _boom(_s):
            raise RuntimeError("db down")

        monkeypatch.setattr(learner, "load_frozen_strategy_cards", _boom)
        dto = route.get_learner_attack_pattern(COURSE, KEY_A, current_user=STUDENT)
        assert dto["available"] is False


class TestStoryline:
    def test_document_outside_the_course_is_404(self, env):
        with pytest.raises(HTTPException) as exc:
            route.get_learner_course_attack_storyline(COURSE, OTHER, current_user=STUDENT)
        assert exc.value.status_code == 404

    def test_course_storyline(self, env):
        dto = route.get_learner_course_attack_storyline(COURSE, DOC.upper(), current_user=STUDENT)
        assert dto["available"] is True and dto["document_id"] == DOC
        assert dto["storyline"][0]["strategy"]["card_key"] == KEY_A

    def test_no_confirmed_rows_is_unavailable(self, env):
        env["rows"] = [row(status="candidate")]
        dto = route.get_learner_course_attack_storyline(COURSE, DOC, current_user=STUDENT)
        assert dto["available"] is False and dto["storyline"] == []

    def test_document_ref_gate(self, env):
        env["can_view"] = False
        with pytest.raises(HTTPException) as exc:
            route.get_learner_document_attack_storyline("mat-1", current_user=STUDENT)
        assert exc.value.status_code == 404
        env["can_view"], env["found"] = True, False
        with pytest.raises(HTTPException) as exc2:
            route.get_learner_document_attack_storyline("mat-1", current_user=STUDENT)
        assert exc2.value.status_code == 404
        assert exc.value.detail == exc2.value.detail

    def test_document_ref_storyline(self, env):
        dto = route.get_learner_document_attack_storyline("mat-1", current_user=STUDENT)
        assert dto["available"] is True

    def test_display_projection_keeps_the_storyline(self, env):
        from core.display_projection import project_for_learner

        dto = route.get_learner_course_attack_storyline(COURSE, DOC, current_user=STUDENT)
        projected = project_for_learner(copy.deepcopy(dto))
        assert projected["storyline"][0]["obstacle_claims"] == dto["storyline"][0]["obstacle_claims"]
        assert projected["storyline"][0]["strategy"]["card_key"] == KEY_A


class TestDiscussOpeningFlag:
    def _opening(self, monkeypatch, found: set[str]):
        import routes.learning as learning_route

        calls = {}

        def _with(session, *, document_ids):
            calls["ids"] = list(document_ids)
            return set(found)

        monkeypatch.setattr(learner, "documents_with_storyline", _with)
        monkeypatch.setattr(learning_route, "_pg_session", lambda: _Session())
        result = {"documents": [{"document_id": DOC, "title": "A"}, {"document_id": OTHER, "title": "B"}]}
        return learning_route, result, calls

    def test_flag_only_for_documents_with_confirmed_readings(self, monkeypatch):
        mod, result, calls = self._opening(monkeypatch, {DOC})
        mod._attach_attack_storyline_flags(result, [DOC, OTHER])
        assert result["documents"][0]["attack_storyline_available"] is True
        assert "attack_storyline_available" not in result["documents"][1]
        assert sorted(calls["ids"]) == sorted([DOC, OTHER])

    def test_no_confirmed_readings_leaves_the_dto_unchanged(self, monkeypatch):
        mod, result, _calls = self._opening(monkeypatch, set())
        before = copy.deepcopy(result)
        mod._attach_attack_storyline_flags(result, [DOC, OTHER])
        assert result == before

    def test_documents_outside_the_allowed_set_are_not_asked(self, monkeypatch):
        mod, result, calls = self._opening(monkeypatch, {DOC, OTHER})
        mod._attach_attack_storyline_flags(result, [DOC])
        assert calls["ids"] == [DOC]
        assert "attack_storyline_available" not in result["documents"][1]

    def test_failure_is_soft(self, monkeypatch):
        import routes.learning as learning_route

        def _boom():
            raise RuntimeError("db down")

        monkeypatch.setattr(learning_route, "_pg_session", _boom)
        result = {"documents": [{"document_id": DOC}]}
        before = copy.deepcopy(result)
        learning_route._attach_attack_storyline_flags(result, [DOC])
        assert result == before

    def test_both_opening_routes_attach_the_flag(self):
        import inspect

        import routes.learning as learning_route

        for fn in (learning_route.get_discussion_opening, learning_route.get_document_discussion_opening):
            assert "_attach_attack_storyline_flags(" in inspect.getsource(fn)


class TestMethodCardServes:
    def test_serves_strategies_only_frozen(self, monkeypatch):
        import routes.method_cards_learning as mc_route
        from core.method_cards import learner as mc_learner
        from tests.test_attack_patterns_resolve import method_cards as seed_method_cards
        from tests.test_method_cards_learner_api import _frozen

        kind_key = "kind:approximates.truncate_order"
        frozen = _frozen({kind_key})
        frozen[kind_key]["method_card"] = dict(frozen[kind_key]["method_card"], serves=[KEY_A, KEY_B])
        assert seed_method_cards  # 同梱の読み出しが壊れていないこと

        monkeypatch.setattr(mc_route, "get_session", lambda: _Session())
        monkeypatch.setattr(mc_route, "get_accessible_course_data", lambda uid, cid: {"id": cid})
        monkeypatch.setattr(mc_route.store, "load_frozen_cards", lambda s: frozen)
        monkeypatch.setattr(mc_route.store, "load_requires", lambda s, eid: [])
        monkeypatch.setattr(mc_route, "_load_frozen_strategy_cards", lambda: {KEY_B: ALL[KEY_B]})
        dto = mc_route.get_learner_method_card(COURSE, kind_key, current_user=STUDENT)
        assert [s["card_key"] for s in dto["serves_strategies"]] == [KEY_B]
        assert set(dto) <= mc_learner.LEARNER_CARD_KEYS

        monkeypatch.setattr(mc_route, "_load_frozen_strategy_cards", lambda: {})
        dto2 = mc_route.get_learner_method_card(COURSE, kind_key, current_user=STUDENT)
        assert "serves_strategies" not in dto2
