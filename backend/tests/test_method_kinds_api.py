"""手法のカード Phase 2 — 型の読み取りの API（§21.4・実 DB 不使用）。

- POST propose / POST 手での付与 / PATCH 確定・見送り。DELETE なし。全部 ``_require_teacher`` + 編集権限。
- propose の順: 権限 → モデル検証 → 材料 → 日次上限（AI を呼ぶ直前）→ 生成 → 保存 → 監査。
- PATCH の不在・権限なしは同じ 404。カードの ``context.reading``。
"""

from __future__ import annotations

import inspect
import sys
import uuid
from pathlib import Path

import pytest
from fastapi import HTTPException

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import routes.method_cards as route  # noqa: E402
from core.method_cards import kind_builder, readings, schema  # noqa: E402
from tests.guardrail_helpers import iter_app_routes  # noqa: E402

DOC = str(uuid.UUID(int=7))
READING_ID = str(uuid.UUID(int=8))
STEP_UUID = str(uuid.UUID(int=9))
TEACHER = {"id": "22222222-2222-2222-2222-222222222222", "role": "TEACHER"}


class _Session:
    def __init__(self):
        self.committed = 0
        self.rolled_back = 0
        self.closed = 0

    def commit(self):
        self.committed += 1

    def rollback(self):
        self.rolled_back += 1

    def close(self):
        self.closed += 1


@pytest.fixture
def env(monkeypatch):
    session = _Session()
    audits: list[tuple] = []
    gates: list[str] = []
    monkeypatch.setattr(route, "get_session", lambda: session)

    def _gate(doc, user):
        gates.append(doc)
        return [{"document_id": DOC}]

    monkeypatch.setattr(route, "_ensure_document_editable", _gate)
    monkeypatch.setattr(route, "record_review_event", lambda *a, **k: audits.append(a))
    return {"session": session, "audits": audits, "gates": gates}


def _row(**over):
    row = {"id": READING_ID, "document_id": DOC, "step_id": STEP_UUID, "family": "approximates",
           "kind_key": "approximates.truncate_order", "analysis_family": "defines", "evidence_quote": "quote",
           "origin": "ai", "status": "candidate", "basis": {"model": "m"}, "created_by": None, "decided_by": None}
    row.update(over)
    return row


# --- 構造 ---------------------------------------------------------------------
def test_routes_exist_without_delete():
    from main import app

    pairs = {
        (method, r.path)
        for r in iter_app_routes(app)
        if "method-kinds" in getattr(r, "path", "") or "method-step-kinds" in getattr(r, "path", "")
        for method in (r.methods or set())
        if method != "HEAD"
    }
    assert pairs == {
        ("POST", "/api/admin/documents/{document_id}/method-kinds/propose"),
        ("POST", "/api/admin/documents/{document_id}/method-kinds"),
        ("PATCH", "/api/admin/method-step-kinds/{reading_id}"),
    }


def test_all_write_endpoints_require_teacher():
    for fn in (route.propose_method_kinds, route.create_method_kind, route.patch_method_kind):
        dep = inspect.signature(fn).parameters["current_user"].default
        assert getattr(dep, "dependency", None) is route._require_teacher


def test_student_is_forbidden():
    from fastapi.testclient import TestClient
    from dependencies import ROLE_STUDENT, _create_token
    from main import app

    token = _create_token("33333333-3333-3333-3333-333333333333", "stu", "stu@x", ROLE_STUDENT)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {token}"}
    assert client.post(f"/api/admin/documents/{DOC}/method-kinds/propose", json={}, headers=headers).status_code == 403
    assert client.post(f"/api/admin/documents/{DOC}/method-kinds", json={"step": "d:s", "card_key": "family:defines"},
                       headers=headers).status_code == 403
    assert client.patch(f"/api/admin/method-step-kinds/{READING_ID}", json={"action": "approve"},
                        headers=headers).status_code == 403


# --- propose ------------------------------------------------------------------
def test_propose_saves_audits_and_consumes_quota_once(env, monkeypatch):
    def fake_build(session, doc, *, user_id, model, before_llm):
        before_llm()
        return {"status": "saved", "created": [_row()], "dropped": [],
                "coverage": {"population": 1, "processed": 1, "truncated": 0, "reasons": []}, "facts": ["ok"]}

    monkeypatch.setattr(kind_builder, "build_and_store_readings", fake_build)
    consumed = []
    monkeypatch.setattr(route, "consume_daily_quota", lambda *a, **k: consumed.append(k["limit"]))
    out = route.propose_method_kinds(DOC, None, current_user=TEACHER)
    assert out["status"] == "saved" and consumed == [20]
    created = out["created"][0]
    assert "basis" not in created and "evidence_quote" not in created and "created_by" not in created
    assert created["status_label"] == schema.READING_STATUS_LABEL_CANDIDATE and created["mark"] == "n次"
    assert created["card_ref"]["card_key"] == "kind:approximates.truncate_order"
    assert out["coverage"]["population"] == 1
    assert env["session"].committed == 1 and env["session"].closed == 1
    assert env["audits"][0][0] == "method_step_kind"
    assert env["audits"][0][5]["action"] == "method_step_kind.propose"


def test_propose_quota_exceeded_is_429_and_nothing_saved(env, monkeypatch):
    def fake_build(session, doc, *, before_llm, **kw):
        before_llm()
        pytest.fail("上限超過のあとに生成した")

    monkeypatch.setattr(kind_builder, "build_and_store_readings", fake_build)

    def deny(*a, **k):
        raise HTTPException(status_code=429, detail="limit")

    monkeypatch.setattr(route, "consume_daily_quota", deny)
    with pytest.raises(HTTPException) as exc:
        route.propose_method_kinds(DOC, None, current_user=TEACHER)
    assert exc.value.status_code == 429 and env["session"].rolled_back == 1 and env["audits"] == []


def test_propose_permission_is_checked_before_anything(env, monkeypatch):
    def deny(doc, user):
        raise HTTPException(status_code=404, detail="Document not found")

    monkeypatch.setattr(route, "_ensure_document_editable", deny)
    monkeypatch.setattr(kind_builder, "build_and_store_readings", lambda *a, **k: pytest.fail("権限の前に読んだ"))
    with pytest.raises(HTTPException) as exc:
        route.propose_method_kinds(DOC, None, current_user=TEACHER)
    assert exc.value.status_code == 404


def test_propose_invalid_model_is_422_before_quota(env, monkeypatch):
    monkeypatch.setattr(route.llm_policy, "validate_model_for_scene", lambda scene, model: "カタログ外のモデルです。")
    monkeypatch.setattr(route, "consume_daily_quota", lambda *a, **k: pytest.fail("検証の前に消費した"))
    with pytest.raises(HTTPException) as exc:
        route.propose_method_kinds(DOC, route.MethodKindsProposeRequest(model="nope"), current_user=TEACHER)
    assert exc.value.status_code == 422


def test_propose_builder_exception_degrades_to_200(env, monkeypatch):
    monkeypatch.setattr(kind_builder, "build_and_store_readings",
                        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    out = route.propose_method_kinds(DOC, None, current_user=TEACHER)
    assert out["status"] == "failed" and out["facts"] == [schema.FACT_KINDS_LLM_FAILED]
    assert env["session"].rolled_back == 1


# --- 手での付与 ---------------------------------------------------------------
def test_create_by_teacher_confirms(env, monkeypatch):
    monkeypatch.setattr(readings, "find_live_step",
                        lambda s, doc, did, sid: {"id": STEP_UUID, "operation": "approximate"})
    captured = {}

    def fake_set(session, **kw):
        captured.update(kw)
        return _row(status="confirmed", origin="teacher", family=kw["family"], kind_key=kw["kind_key"],
                    analysis_family=kw["analysis_family"], evidence_quote="")

    monkeypatch.setattr(readings, "set_by_teacher", fake_set)
    out = route.create_method_kind(
        DOC, route.MethodKindCreateRequest(step="d1:s1", card_key="kind:substitutes.change_variables"),
        current_user=TEACHER,
    )
    assert captured["family"] == "substitutes" and captured["kind_key"] == "substitutes.change_variables"
    assert captured["analysis_family"] == "approximates"
    assert out["reading"]["status"] == "confirmed" and out["reading"]["step_ref"] == "d1:s1"
    assert out["reading"]["origin_label"] == "教員が選んだ型"
    assert env["session"].committed == 1 and env["audits"][0][5]["action"] == "method_step_kind.create"


@pytest.mark.parametrize("card_key", ["family:other", "kind:nope.nope", "foo", "family:"])
def test_create_rejects_unknown_card_keys(env, card_key):
    with pytest.raises(HTTPException) as exc:
        route.create_method_kind(DOC, route.MethodKindCreateRequest(step="d1:s1", card_key=card_key),
                                 current_user=TEACHER)
    assert exc.value.status_code == 422


def test_create_unknown_step_is_404(env, monkeypatch):
    monkeypatch.setattr(readings, "find_live_step", lambda *a: None)
    with pytest.raises(HTTPException) as exc:
        route.create_method_kind(DOC, route.MethodKindCreateRequest(step="d1:s1", card_key="family:defines"),
                                 current_user=TEACHER)
    assert exc.value.status_code == 404


# --- PATCH --------------------------------------------------------------------
def test_patch_approve(env, monkeypatch):
    monkeypatch.setattr(readings, "get", lambda s, rid: _row())
    monkeypatch.setattr(readings, "decide", lambda s, **kw: _row(status="confirmed"))
    out = route.patch_method_kind(READING_ID, route.MethodKindPatch(action="approve"), current_user=TEACHER)
    assert out["reading"]["status"] == "confirmed"
    assert env["gates"] == [DOC]
    assert env["audits"][0][5]["action"] == "method_step_kind.approve"


def test_patch_missing_is_404(env, monkeypatch):
    monkeypatch.setattr(readings, "get", lambda s, rid: None)
    with pytest.raises(HTTPException) as exc:
        route.patch_method_kind(READING_ID, route.MethodKindPatch(action="approve"), current_user=TEACHER)
    assert exc.value.status_code == 404


@pytest.mark.parametrize("status", [403, 404])
def test_patch_without_edit_permission_is_the_same_404(env, monkeypatch, status):
    monkeypatch.setattr(readings, "get", lambda s, rid: _row())

    def deny(doc, user):
        raise HTTPException(status_code=status, detail="x")

    monkeypatch.setattr(route, "_ensure_document_editable", deny)
    monkeypatch.setattr(readings, "decide", lambda *a, **k: pytest.fail("権限なしで判断した"))
    with pytest.raises(HTTPException) as exc:
        route.patch_method_kind(READING_ID, route.MethodKindPatch(action="dismiss"), current_user=TEACHER)
    assert exc.value.status_code == 404 and exc.value.detail == route.READING_NOT_FOUND


def test_patch_already_decided_is_409(env, monkeypatch):
    monkeypatch.setattr(readings, "get", lambda s, rid: _row(status="dismissed"))

    def fail(*a, **k):
        raise readings.ReadingStateError("判断済み")

    monkeypatch.setattr(readings, "decide", fail)
    with pytest.raises(HTTPException) as exc:
        route.patch_method_kind(READING_ID, route.MethodKindPatch(action="approve"), current_user=TEACHER)
    assert exc.value.status_code == 409 and env["session"].rolled_back == 1


def test_patch_rejects_unknown_action(env):
    with pytest.raises(HTTPException) as exc:
        route.patch_method_kind(READING_ID, route.MethodKindPatch(action="rename"), current_user=TEACHER)
    assert exc.value.status_code == 422


# --- カードの context.reading ---------------------------------------------------
def test_card_context_carries_the_reading(monkeypatch):
    session = _Session()
    monkeypatch.setattr(route, "get_session", lambda: session)
    monkeypatch.setattr(route, "_ensure_document_viewable", lambda doc, user: [{"document_id": DOC}])
    monkeypatch.setattr(route.store, "load_cards", lambda s: {})
    monkeypatch.setattr(route.store, "load_step_material",
                        lambda s, doc, did, sid: {"step": {"operation": "define"}, "equations": {}, "evidence": {}})
    monkeypatch.setattr(readings, "load_step_readings", lambda s, doc: {"d1:s1": _row()})
    dto = route.get_method_card("kind:approximates.truncate_order", document_id=DOC, step="d1:s1",
                                current_user=TEACHER)
    reading = dto["context"]["reading"]
    assert set(reading) == {"status_label", "name", "quote", "facts"}
    assert reading["name"] == "次数で打ち切る"
    assert schema.FACT_READING_CANDIDATE in reading["facts"]
    assert any("定義" in fact for fact in reading["facts"])  # 解析の族（定義）と違う事実


def test_card_context_without_reading_has_no_key(monkeypatch):
    session = _Session()
    monkeypatch.setattr(route, "get_session", lambda: session)
    monkeypatch.setattr(route, "_ensure_document_viewable", lambda doc, user: [{"document_id": DOC}])
    monkeypatch.setattr(route.store, "load_cards", lambda s: {})
    monkeypatch.setattr(route.store, "load_step_material", lambda *a: None)
    monkeypatch.setattr(readings, "load_step_readings", lambda s, doc: {})
    dto = route.get_method_card("family:defines", document_id=DOC, step="d1:s1", current_user=TEACHER)
    assert "reading" not in dto["context"]
