"""攻略の型のライブラリ — 教員向け API のテスト（§9・Phase 1・実 DB 不使用）。"""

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

import routes.attack_patterns as route  # noqa: E402
from core.attack_patterns import schema  # noqa: E402
from tests.guardrail_helpers import iter_app_routes  # noqa: E402
from tests.test_attack_patterns_resolve import TAGS, method_cards, strategy_cards  # noqa: E402

TEACHER = {"id": "22222222-2222-2222-2222-222222222222", "role": "TEACHER"}
DOC = "11111111-1111-1111-1111-111111111111"

#: 数を出さない（AK7）— DTO のキーに現れてはいけない語。
NUMERIC_KEYS = {"count", "counts", "ratio", "share", "confidence", "score", "weight", "total", "n"}


class _Session:
    def __init__(self):
        self.closed = 0

    def close(self):
        self.closed += 1


@pytest.fixture
def env(monkeypatch):
    session = _Session()
    calls: dict[str, list] = {"gate": []}
    monkeypatch.setattr(route, "get_session", lambda: session)
    monkeypatch.setattr(route.store, "load_cards", lambda s: strategy_cards())
    monkeypatch.setattr(route, "_load_method_cards", lambda: method_cards(TAGS))

    def _gate(doc, user):
        calls["gate"].append(doc)
        if doc == "hidden":
            raise HTTPException(status_code=404, detail="Document not found")
        return [{"document_id": DOC}]

    monkeypatch.setattr(route, "_ensure_document_viewable", _gate)
    reading = {"status": "confirmed", "family": "approximates", "kind_key": "approximates.truncate_order"}
    monkeypatch.setattr(route.store, "load_reverse_material", lambda s, d: {
        "steps": [{"agent_derivation_id": "d1", "agent_step_id": "d1:s1", "operation": "truncate_series"}],
        "readings": {"d1:s1": reading}, "links": {},
    })
    # Phase 2 の読み取り（この環境では行なし）。
    monkeypatch.setattr(route, "_visible_documents", lambda user: {DOC})
    monkeypatch.setattr(route.readings_store, "load_confirmed_readings", lambda s, **k: [])
    monkeypatch.setattr(route.readings_store, "load_readings", lambda s, **k: [])
    monkeypatch.setattr(route.readings_store, "confirmed_outside_exists", lambda s, **k: False)
    monkeypatch.setattr(route.readings_store, "load_document_readings", lambda s, d, **k: [])
    monkeypatch.setattr(route.derive, "load_ref_index", lambda s, d, rows: {"claims": {}, "steps": {}})
    monkeypatch.setattr(route.derive, "load_entry_names", lambda s, ids: {})
    monkeypatch.setattr(route, "_titles", lambda s, ids: {})
    import core.attack_patterns.material as material_mod

    monkeypatch.setattr(material_mod, "load_material", lambda s, d, **k: {"items": {}, "handles": {}, "coverage": {}})
    return {"session": session, "calls": calls}


def _keys(value) -> set[str]:
    out: set[str] = set()
    if isinstance(value, dict):
        for k, v in value.items():
            out.add(k)
            out |= _keys(v)
    elif isinstance(value, list):
        for v in value:
            out |= _keys(v)
    return out


class TestRegistration:
    def test_routes_without_delete(self):
        from main import app

        pairs = {
            (method, r.path)
            for r in iter_app_routes(app)
            if getattr(r, "path", "").startswith("/api/admin/attack-patterns")
            or getattr(r, "path", "").endswith("/attack-readings")
            for method in (r.methods or set())
            if method != "HEAD"
        }
        assert pairs == {
            ("GET", "/api/admin/attack-patterns"),
            ("GET", "/api/admin/attack-patterns/compare"),
            ("GET", "/api/admin/attack-patterns/{strategy_key}"),
            ("GET", "/api/admin/documents/{document_id}/attack-readings"),
            ("POST", "/api/admin/documents/{document_id}/attack-readings"),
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
        for path in (
            "/api/admin/attack-patterns",
            "/api/admin/attack-patterns/strategy:truncate-expansion",
            f"/api/admin/documents/{DOC}/attack-readings",
        ):
            assert client.get(path, headers={"Authorization": f"Bearer {token}"}).status_code == 403, path


class TestTable:
    def test_table(self, env):
        body = route.list_attack_patterns(current_user=TEACHER)
        assert len(body["rows"]) == 11
        assert body["any_obstacle"]["strategies"]
        assert not (_keys(body) & NUMERIC_KEYS)
        assert env["session"].closed >= 1
        small = next(r for r in body["rows"] if r["obstacle_key"] == "small_ratio")
        assert small["papers"] == [] and schema.FACT_NO_EXAMPLE_FOR_OBSTACLE in small["facts"]

    def test_db_unavailable_is_fail_soft(self, monkeypatch):
        def _boom():
            raise RuntimeError("db down")

        monkeypatch.setattr(route, "get_session", _boom)
        body = route.list_attack_patterns(current_user=TEACHER)
        assert body["facts"] == [schema.FACT_NO_CARDS]


class TestCard:
    def test_card(self, env):
        dto = route.get_attack_pattern("strategy:truncate-expansion", current_user=TEACHER)
        assert dto["available"] is True
        assert dto["methods"][0]["card_key"] == "kind:approximates.truncate_order"
        assert dto["papers"] == [] and dto["papers_facts"] == [schema.FACT_NO_PAPERS]
        assert "intent" not in json.dumps(dto, ensure_ascii=False)
        assert not (_keys(dto) & NUMERIC_KEYS)

    def test_unknown_key_is_available_false_not_404(self, env):
        dto = route.get_attack_pattern("strategy:nope", current_user=TEACHER)
        assert dto["available"] is False and dto["facts"]

    def test_colon_in_path_reaches_the_card(self, env):
        from fastapi.testclient import TestClient
        from dependencies import ROLE_TEACHER, _create_token
        from main import app

        token = _create_token(TEACHER["id"], "t", "t@x", ROLE_TEACHER)
        res = TestClient(app).get(
            "/api/admin/attack-patterns/strategy:truncate-expansion",
            headers={"Authorization": f"Bearer {token}"},
        )
        assert res.status_code == 200
        assert res.json()["card_key"] == "strategy:truncate-expansion"


class TestReadings:
    def test_readings_go_through_the_view_gate(self, env):
        dto = route.get_attack_readings(DOC, current_user=TEACHER)
        assert env["calls"]["gate"] == [DOC]
        assert dto["storyline"] == [] and dto["readings"] == []
        assert [i["strategy"]["card_key"] for i in dto["reverse_lookup"]] == ["strategy:truncate-expansion"]
        assert dto["reverse_lookup_label"] == schema.REVERSE_LOOKUP_LABEL
        assert not (_keys(dto) & NUMERIC_KEYS)

    def test_invisible_is_404(self, env):
        with pytest.raises(HTTPException) as exc:
            route.get_attack_readings("hidden", current_user=TEACHER)
        assert exc.value.status_code == 404

    def test_material_failure_is_fail_soft(self, env, monkeypatch):
        def _boom(s, d):
            raise RuntimeError("db down")

        monkeypatch.setattr(route.store, "load_reverse_material", _boom)
        dto = route.get_attack_readings(DOC, current_user=TEACHER)
        assert dto["reverse_lookup"] == [] and schema.FACT_REVERSE_UNAVAILABLE in dto["facts"]
