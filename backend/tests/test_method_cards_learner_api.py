"""手法のカード — 学習者向け API のテスト（Phase 4・§11・MC-O1・実 DB 不使用）。

- 凍結版のカードだけ（凍結版の無いカードは ``available:false`` + 事実文・参照なし）。
- 学習者向けの DTO は許可したキーだけ（``entry_id`` / 攻略の型の欄 / ``frozen`` を返さない）。
- 兄弟・親・子は凍結版を持つものだけ。
- ``document_id`` + ``step`` はコースのソースの中だけ（それ以外は 404）。読み取り・結び付けは確定済みだけ。
- 式と絵の仕様は学習者向けの表示投影を素通しする（``VERBATIM_KEYS``）。
- 「まだ分からない」: 学生は痕跡 kind ``card_unclear``（payload はキー・版・段だけ）・教員は記録しない・
  凍結版の無いカードは 404・重複を作らない・取り消しは本人だけ。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import routes.method_cards_learning as route  # noqa: E402
from core.method_cards import learner, store  # noqa: E402

SEED = BACKEND / "library_common" / "method_cards.json"
STUDENT = {"id": "33333333-3333-3333-3333-333333333333", "role": "STUDENT"}
TEACHER = {"id": "22222222-2222-2222-2222-222222222222", "role": "TEACHER"}
COURSE = "course-1"
DOC = "11111111-1111-1111-1111-111111111111"

KIND_KEY = "kind:approximates.truncate_order"
FAMILY_KEY = "family:approximates"


def _seed() -> list[dict]:
    return json.loads(SEED.read_text(encoding="utf-8"))


def _frozen(keys: set[str] | None = None) -> dict:
    """同梱カードを凍結版の行に変換する（``keys`` を指定したらそのカードだけ）。"""
    out = {}
    for i, entry in enumerate(_seed()):
        row = store.frozen_card_row({
            "id": f"0000000{i % 10}-0000-0000-0000-{i:012d}",
            "candidate_key": entry["seed_key"],
            "latest_version_no": 2,
            "content": {
                "name": entry["name"], "summary": entry["summary"], "body": entry["body"],
                "review_status": "confirmed", "aliases": [],
            },
        })
        if row is None:
            continue
        if keys is None or row["card_key"] in keys:
            out[row["card_key"]] = row
    return out


class _Session:
    def __init__(self):
        self.closed = 0
        self.committed = 0

    def close(self):
        self.closed += 1

    def commit(self):
        self.committed += 1

    def rollback(self):
        pass


@pytest.fixture
def env(monkeypatch):
    state = {"frozen": _frozen(), "sources": {DOC}, "traces": [], "existing": None, "withdraw": False,
             "reading": None, "link": None}
    session = _Session()
    monkeypatch.setattr(route, "get_session", lambda: session)
    monkeypatch.setattr(route, "get_accessible_course_data", lambda uid, cid: {"id": cid} if cid == COURSE else None)
    monkeypatch.setattr(route, "list_course_source_document_ids", lambda data: set(state["sources"]))
    monkeypatch.setattr(route.store, "load_frozen_cards", lambda s: state["frozen"])
    monkeypatch.setattr(route.store, "load_requires", lambda s, eid: [])
    monkeypatch.setattr(route.store, "load_step_material", lambda s, d, did, sid: {
        "step": {"operation": "approximate", "input_equation_ids": ["e1"], "output_equation_ids": [],
                 "source_evidence_ids": ["v1"]},
        "equations": {"e1": {"label": "4", "source_extraction": {"latex": r"\sum_{n} a_n"}}},
        "evidence": {"v1": "original sentence"},
    })
    monkeypatch.setattr(route.readings, "load_step_readings",
                        lambda s, d: {"d1:s1": state["reading"]} if state["reading"] else {})
    monkeypatch.setattr(route.named_links, "load_step_links",
                        lambda s, d: {"d1:s1": state["link"]} if state["link"] else {})

    def _record(user_id, course_id, topic_id, *, kind, text, context_label, extra_payload, status):
        state["traces"].append({"user_id": user_id, "course_id": course_id, "kind": kind, "text": text,
                                "payload": extra_payload, "status": status})
        return "44444444-4444-4444-4444-444444444444"

    monkeypatch.setattr(route, "record_interest_trace", _record)
    monkeypatch.setattr(route.unclear, "open_trace_for", lambda s, uid, cid, key, v: state["existing"])
    monkeypatch.setattr(route.unclear, "withdraw", lambda s, uid, tid: state["withdraw"])
    return state


class TestCardDto:
    def test_frozen_card_is_available_with_learner_keys_only(self, env):
        dto = route.get_learner_method_card(COURSE, KIND_KEY, current_user=STUDENT)
        assert dto["available"] is True
        assert set(dto) <= learner.LEARNER_CARD_KEYS
        for hidden in ("entry_id", "frozen", "concession", "serves_strategies", "requires", "intent"):
            assert hidden not in dto
        assert dto["status_label"] == "教員が確認"
        assert dto["version_no"] == 2

    def test_unfrozen_card_is_unavailable_without_a_ref(self, env):
        env["frozen"] = _frozen({FAMILY_KEY})
        dto = route.get_learner_method_card(COURSE, KIND_KEY, current_user=STUDENT)
        assert dto["available"] is False
        assert dto["card_ref"] is None
        assert dto["facts"] == [learner.FACT_CARD_NOT_FROZEN]

    def test_nothing_frozen_means_bundled_candidates_never_reach_learners(self, env):
        env["frozen"] = {}
        for key in (FAMILY_KEY, KIND_KEY):
            assert route.get_learner_method_card(COURSE, key, current_user=STUDENT)["available"] is False

    def test_siblings_and_parent_only_list_frozen_cards(self, env):
        env["frozen"] = _frozen({KIND_KEY})
        dto = route.get_learner_method_card(COURSE, KIND_KEY, current_user=STUDENT)
        assert dto["parent_ref"] is None  # 族のカードは凍結されていない
        assert [s["card_key"] for s in dto["siblings"]] == [KIND_KEY]
        env["frozen"] = _frozen()
        dto = route.get_learner_method_card(COURSE, KIND_KEY, current_user=STUDENT)
        assert dto["parent_ref"]["card_key"] == FAMILY_KEY
        assert len(dto["siblings"]) > 1

    def test_unknown_course_is_404(self, env):
        with pytest.raises(HTTPException) as exc:
            route.get_learner_method_card("other", KIND_KEY, current_user=STUDENT)
        assert exc.value.status_code == 404

    def test_learner_projection_keeps_formulas_and_sketch(self, env):
        from display_route import project_learner_payload

        dto = route.get_learner_method_card(COURSE, KIND_KEY, document_id=DOC, step="d1:s1", current_user=STUDENT)
        projected = project_learner_payload(dto)
        assert projected.get("general_form") == dto.get("general_form")
        assert projected.get("sketch") == dto.get("sketch")
        assert projected["context"]["step_formulas"] == dto["context"]["step_formulas"]
        assert projected["context"]["step_formulas"]["inputs"][0]["latex"] == r"\sum_{n} a_n"


class TestStepContext:
    def test_document_outside_the_course_is_404(self, env):
        env["sources"] = set()
        with pytest.raises(HTTPException) as exc:
            route.get_learner_method_card(COURSE, KIND_KEY, document_id=DOC, step="d1:s1", current_user=STUDENT)
        assert exc.value.status_code == 404

    def test_both_document_and_step_are_required(self, env):
        with pytest.raises(HTTPException) as exc:
            route.get_learner_method_card(COURSE, KIND_KEY, document_id=DOC, current_user=STUDENT)
        assert exc.value.status_code == 422

    def test_candidate_reading_is_not_shown(self, env):
        env["reading"] = {"status": "candidate", "family": "approximates", "kind_key": "approximates.drop_small_terms",
                          "evidence_quote": "x"}
        dto = route.get_learner_method_card(COURSE, KIND_KEY, document_id=DOC, step="d1:s1", current_user=STUDENT)
        assert "reading" not in dto["context"]
        # 候補の読み取りは行き先にも使わない（語 → 族へ落ちる）
        assert dto["context"]["step_card"]["card_key"] == FAMILY_KEY

    def test_confirmed_reading_is_shown_and_routes_the_step(self, env):
        env["reading"] = {"status": "confirmed", "family": "approximates", "kind_key": "approximates.truncate_order",
                          "evidence_quote": "lowest order"}
        dto = route.get_learner_method_card(COURSE, KIND_KEY, document_id=DOC, step="d1:s1", current_user=STUDENT)
        assert dto["context"]["reading"]["name"]
        assert dto["context"]["step_card"]["card_key"] == KIND_KEY

    def test_candidate_named_link_is_not_used(self, env):
        env["link"] = {"status": "candidate", "card_key": "named:some-method", "name": "x",
                       "parent": KIND_KEY, "method_card": {"parent": KIND_KEY}}
        dto = route.get_learner_method_card(COURSE, KIND_KEY, document_id=DOC, step="d1:s1", current_user=STUDENT)
        assert dto["context"]["step_card"]["level"] != "named"

    def test_step_card_falls_back_when_the_kind_is_not_frozen(self, env):
        env["frozen"] = _frozen({FAMILY_KEY})
        env["reading"] = {"status": "confirmed", "family": "approximates", "kind_key": "approximates.truncate_order",
                          "evidence_quote": "lowest order"}
        dto = route.get_learner_method_card(COURSE, FAMILY_KEY, document_id=DOC, step="d1:s1", current_user=STUDENT)
        assert dto["context"]["step_card"]["card_key"] == FAMILY_KEY


class TestUnclear:
    def test_student_records_a_trace_with_key_version_level_only(self, env):
        out = route.post_learner_method_card_unclear(COURSE, KIND_KEY, current_user=STUDENT)
        assert out["recorded"] is True
        assert len(env["traces"]) == 1
        trace = env["traces"][0]
        assert trace["kind"] == "card_unclear"
        assert trace["text"] == ""
        assert trace["payload"] == {"card_key": KIND_KEY, "version_no": 2, "level": "kind"}
        assert trace["course_id"] == COURSE

    def test_teacher_is_not_recorded(self, env):
        out = route.post_learner_method_card_unclear(COURSE, KIND_KEY, current_user=TEACHER)
        assert out["recorded"] is False
        assert env["traces"] == []

    def test_unfrozen_card_is_404(self, env):
        env["frozen"] = {}
        with pytest.raises(HTTPException) as exc:
            route.post_learner_method_card_unclear(COURSE, KIND_KEY, current_user=STUDENT)
        assert exc.value.status_code == 404

    def test_duplicate_returns_the_existing_trace(self, env):
        env["existing"] = "55555555-5555-5555-5555-555555555555"
        out = route.post_learner_method_card_unclear(COURSE, KIND_KEY, current_user=STUDENT)
        assert out["trace_id"] == env["existing"]
        assert env["traces"] == []

    def test_withdraw_of_someone_elses_or_missing_trace_is_404(self, env):
        env["withdraw"] = False
        with pytest.raises(HTTPException) as exc:
            route.post_learner_method_card_unclear_withdraw("x", current_user=STUDENT)
        assert exc.value.status_code == 404
        env["withdraw"] = True
        assert route.post_learner_method_card_unclear_withdraw("x", current_user=STUDENT)["ok"] is True


class TestRegistration:
    def test_routes_are_learner_display_routes(self):
        from main import app
        from tests.guardrail_helpers import iter_app_routes

        found = {
            (tuple(sorted(r.methods or ())), r.path): type(r).__name__
            for r in iter_app_routes(app)
            if "method-cards" in getattr(r, "path", "") and r.path.startswith("/api/learning")
        }
        paths = {path for (_m, path) in found}
        assert paths == {
            "/api/learning/courses/{course_id}/method-cards/{card_key}",
            "/api/learning/courses/{course_id}/method-cards/{card_key}/unclear",
            "/api/learning/method-cards/unclear/{trace_id}/withdraw",
        }
