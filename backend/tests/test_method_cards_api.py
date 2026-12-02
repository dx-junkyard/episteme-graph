"""手法のカード — 教員向け API のテスト（§11 / §20.3 / §20.5・実 DB 不使用）。

- GET 2 本だけ・``TeacherDisplayRoute``・``_require_teacher``（学生は 403）。
- ``document_id`` + ``step`` は document の閲覧ゲートを先に通す（不可視と不在は同じ 404）。
- 未取込・語彙に無いキーは 404 ではなく ``available:false`` + 事実文。``intent`` は返さない。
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

import routes.method_cards as route  # noqa: E402
from core.method_cards import schema, store  # noqa: E402
from tests.guardrail_helpers import iter_app_routes  # noqa: E402

SEED = BACKEND / "library_common" / "method_cards.json"
TEACHER = {"id": "22222222-2222-2222-2222-222222222222", "role": "TEACHER"}
DOC = "11111111-1111-1111-1111-111111111111"


def _cards() -> dict:
    out = {}
    for i, entry in enumerate(json.loads(SEED.read_text(encoding="utf-8"))):
        row = store.card_row({
            "id": f"id-{i}", "name": entry["name"], "summary": entry["summary"], "body": entry["body"],
            "review_status": "candidate", "latest_version_no": 0, "candidate_key": entry["seed_key"],
        })
        out[row["card_key"]] = row
    return out


class _Session:
    def __init__(self):
        self.closed = 0

    def close(self):
        self.closed += 1


@pytest.fixture
def env(monkeypatch):
    session = _Session()
    calls: dict[str, list] = {"gate": [], "material": []}
    monkeypatch.setattr(route, "get_session", lambda: session)
    monkeypatch.setattr(route.store, "load_cards", lambda s: _cards())

    def _gate(doc, user):
        calls["gate"].append(doc)
        return [{"document_id": DOC}]

    monkeypatch.setattr(route, "_ensure_document_viewable", _gate)

    def _material(s, document_id, derivation_id, step_id):
        calls["material"].append((document_id, derivation_id, step_id))
        return {
            "step": {"input_equation_ids": ["e1"], "output_equation_ids": [], "source_evidence_ids": ["v1"]},
            "equations": {"e1": {"label": "4", "source_extraction": {"latex": "a=b"}}},
            "evidence": {"v1": "original sentence"},
        }

    monkeypatch.setattr(route.store, "load_step_material", _material)
    return {"session": session, "calls": calls}


class TestRegistration:
    def test_only_get_routes_under_admin(self):
        from main import app

        pairs = {
            (method, route_obj.path)
            for route_obj in iter_app_routes(app)
            if getattr(route_obj, "path", "").startswith("/api/admin/method-cards")
            for method in (route_obj.methods or set())
            if method != "HEAD"
        }
        assert pairs == {
            ("GET", "/api/admin/method-cards"),
            ("GET", "/api/admin/method-cards/{card_key}"),
            # Phase 4（§9.1・MC-O2）: 「まだ分からない」の k-匿名の集約。
            ("GET", "/api/admin/method-cards/unclear-insights"),
        }

    def test_router_uses_teacher_display_route(self):
        from display_route import TeacherDisplayRoute

        assert route.router.route_class is TeacherDisplayRoute
        assert route.router.prefix == "/api/admin"

    def test_student_is_forbidden(self):
        from fastapi.testclient import TestClient
        from dependencies import ROLE_STUDENT, _create_token
        from main import app

        token = _create_token("33333333-3333-3333-3333-333333333333", "stu", "stu@x", ROLE_STUDENT)
        client = TestClient(app)
        for path in ("/api/admin/method-cards", "/api/admin/method-cards/family:defines"):
            res = client.get(path, headers={"Authorization": f"Bearer {token}"})
            assert res.status_code == 403, path


class TestCatalog:
    def test_catalog(self, env):
        body = route.list_method_cards(current_user=TEACHER)
        assert [g["group"] for g in body["groups"]] == ["place", "transform", "reduce", "check"]
        assert env["session"].closed == 1

    def test_db_unavailable_is_fail_soft(self, monkeypatch):
        def _boom():
            raise RuntimeError("db down")

        monkeypatch.setattr(route, "get_session", _boom)
        body = route.list_method_cards(current_user=TEACHER)
        assert not any(f["card_ref"]["available"] for g in body["groups"] for f in g["families"])


class TestCard:
    def test_card_without_context(self, env):
        dto = route.get_method_card("kind:approximates.truncate_order", current_user=TEACHER)
        assert dto["available"] is True
        assert dto["name"] == "次数で打ち切る"
        assert "context" not in dto
        assert "intent" not in json.dumps(dto, ensure_ascii=False)
        assert env["calls"]["gate"] == []

    def test_unknown_key_is_available_false_not_404(self, env):
        dto = route.get_method_card("kind:no.such", current_user=TEACHER)
        assert dto["available"] is False
        assert dto["facts"] == [schema.FACT_CARD_KEY_UNKNOWN]

    def test_unloaded_card_is_available_false(self, env, monkeypatch):
        monkeypatch.setattr(route.store, "load_cards", lambda s: {})
        dto = route.get_method_card("family:defines", current_user=TEACHER)
        assert dto["available"] is False
        assert dto["facts"] == [schema.FACT_CARD_UNAVAILABLE]

    def test_context_goes_through_the_viewable_gate_first(self, env):
        dto = route.get_method_card("family:defines", document_id="material-x", step="d1:s2", current_user=TEACHER)
        assert env["calls"]["gate"] == ["material-x"]
        # 素材の読み出しは正規化した document_id（UUID）で行う。
        assert env["calls"]["material"] == [(DOC, "d1", "s2")]
        ctx = dto["context"]
        assert ctx["available"] is True
        assert ctx["step_formulas"]["inputs"][0]["latex"] == "a=b"
        assert ctx["evidence"] == [{"quote": "original sentence"}]

    @pytest.mark.parametrize("status", [403, 404])
    def test_gate_error_propagates_before_any_read(self, env, monkeypatch, status):
        def _deny(doc, user):
            raise HTTPException(status_code=status, detail="Document not found")

        monkeypatch.setattr(route, "_ensure_document_viewable", _deny)
        with pytest.raises(HTTPException) as exc:
            route.get_method_card("family:defines", document_id=DOC, step="d1:s2", current_user=TEACHER)
        assert exc.value.status_code == status
        assert env["calls"]["material"] == []

    @pytest.mark.parametrize("kwargs", [{"document_id": DOC}, {"step": "d1:s2"}])
    def test_document_and_step_must_come_together(self, env, kwargs):
        with pytest.raises(HTTPException) as exc:
            route.get_method_card("family:defines", current_user=TEACHER, **kwargs)
        assert exc.value.status_code == 422

    def test_malformed_step_is_422_after_the_gate(self, env):
        with pytest.raises(HTTPException) as exc:
            route.get_method_card("family:defines", document_id=DOC, step="nostep", current_user=TEACHER)
        assert exc.value.status_code == 422
        assert env["calls"]["gate"] == [DOC]

    def test_missing_step_is_a_fact_not_an_error(self, env, monkeypatch):
        monkeypatch.setattr(route.store, "load_step_material", lambda *a: None)
        dto = route.get_method_card("family:defines", document_id=DOC, step="d1:s9", current_user=TEACHER)
        assert dto["available"] is True
        assert dto["context"]["facts"] == [schema.FACT_STEP_NOT_FOUND]

    def test_material_read_failure_is_fail_soft(self, env, monkeypatch):
        def _boom(*a):
            raise RuntimeError("db")

        monkeypatch.setattr(route.store, "load_step_material", _boom)
        dto = route.get_method_card("family:defines", document_id=DOC, step="d1:s9", current_user=TEACHER)
        assert dto["context"]["facts"] == [schema.FACT_STEP_NOT_FOUND]
