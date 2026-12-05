"""部品の短い名前の API（``routes/theory_part_names.py``）と DTO 合流のテスト（実 DB 不使用）。"""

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

import routes.theory_components as tc  # noqa: E402
import routes.theory_part_names as route  # noqa: E402
from core.theory_part_names import schema, store  # noqa: E402

DOC = str(uuid.UUID(int=7))
NAME_ID = str(uuid.UUID(int=8))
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
    monkeypatch.setattr(route, "get_session", lambda: session)
    monkeypatch.setattr(route, "_ensure_document_editable", lambda doc, user: [{"document_id": DOC}])
    monkeypatch.setattr(route, "record_review_event", lambda *a, **k: audits.append(a))
    return {"session": session, "audits": audits}


def _row(**over):
    row = {"id": NAME_ID, "document_id": DOC, "part_key": "m2:a", "part_kind": "module", "name": "名前",
           "status": "candidate", "origin": "ai", "basis": {"heading": "内部素材"}}
    row.update(over)
    return row


# --- 構造 ---------------------------------------------------------------------
def test_routes_exist_without_delete():
    methods = {(tuple(sorted(r.methods)), r.path) for r in route.router.routes}
    assert (("POST",), "/api/admin/documents/{document_id}/theory-modules/names/propose") in methods
    assert (("POST",), "/api/admin/documents/{document_id}/theory-modules/names") in methods
    assert (("PATCH",), "/api/admin/theory-part-names/{name_id}") in methods
    assert all("DELETE" not in m for m, _ in methods)


def test_all_endpoints_require_teacher():
    for fn in (route.propose_part_names, route.create_part_name, route.patch_part_name):
        dep = inspect.signature(fn).parameters["current_user"].default
        assert getattr(dep, "dependency", None) is route._require_teacher


def test_router_uses_teacher_display_route():
    from display_route import TeacherDisplayRoute

    assert route.router.route_class is TeacherDisplayRoute


# --- propose ------------------------------------------------------------------
def _stub_dto(monkeypatch, dto):
    monkeypatch.setattr(route, "build_theory_modules_for_document", lambda doc: dto)
    monkeypatch.setattr(route, "build_paper_layer_for_document", lambda doc: {"paper": {}})


def test_propose_creates_candidates_and_audits(env, monkeypatch):
    _stub_dto(monkeypatch, {"available": True})
    from core.theory_part_names import builder

    def fake_build(session, doc, *, dto, paper, user_id, model, language, before_llm):
        before_llm()
        return {"status": "saved", "created": [_row()], "dropped": [], "skipped_facts": [], "facts": ["ok"]}

    monkeypatch.setattr(builder, "build_and_store_names", fake_build)
    consumed = []
    monkeypatch.setattr(route, "consume_daily_quota", lambda *a, **k: consumed.append(k["limit"]))
    out = route.propose_part_names(DOC, None, current_user=TEACHER)
    assert out["status"] == "saved" and consumed == [20]
    assert set(out["created"][0]) == {"id", "part_key", "part_kind", "name", "status", "origin"}  # basis を返さない
    assert env["session"].committed == 1 and env["session"].closed == 1
    assert env["audits"][0][0] == "theory_part_name" and env["audits"][0][5]["action"] == "theory_part_name.propose"


def test_propose_quota_exceeded_is_429_and_nothing_saved(env, monkeypatch):
    _stub_dto(monkeypatch, {"available": True})
    from core.theory_part_names import builder

    def fake_build(session, doc, *, before_llm, **kw):
        before_llm()
        pytest.fail("上限超過のあとに生成してはならない")

    monkeypatch.setattr(builder, "build_and_store_names", fake_build)

    def deny(*a, **k):
        raise HTTPException(status_code=429, detail="limit")

    monkeypatch.setattr(route, "consume_daily_quota", deny)
    with pytest.raises(HTTPException) as exc:
        route.propose_part_names(DOC, None, current_user=TEACHER)
    assert exc.value.status_code == 429 and env["session"].rolled_back == 1 and env["audits"] == []


def test_propose_no_material_is_200_with_facts_and_no_quota(env, monkeypatch):
    _stub_dto(monkeypatch, {"available": False})
    monkeypatch.setattr(route, "consume_daily_quota", lambda *a, **k: pytest.fail("素材が無いのに消費した"))
    out = route.propose_part_names(DOC, None, current_user=TEACHER)
    assert out["status"] == "skipped" and out["created"] == [] and out["facts"]


def test_propose_builder_exception_degrades_to_200(env, monkeypatch):
    _stub_dto(monkeypatch, {"available": True})
    from core.theory_part_names import builder

    monkeypatch.setattr(builder, "build_and_store_names", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("x")))
    out = route.propose_part_names(DOC, None, current_user=TEACHER)
    assert out["status"] == "failed" and out["facts"] == [schema.FACT_LLM_FAILED]
    assert env["session"].rolled_back == 1


def test_propose_permission_failure_propagates_first(monkeypatch):
    def deny(doc, user):
        raise HTTPException(status_code=404, detail="Document not found")

    monkeypatch.setattr(route, "_ensure_document_editable", deny)
    monkeypatch.setattr(route, "build_theory_modules_for_document", lambda d: pytest.fail("権限の前に読んだ"))
    with pytest.raises(HTTPException) as exc:
        route.propose_part_names(DOC, None, current_user=TEACHER)
    assert exc.value.status_code == 404


def test_propose_rejects_unknown_model_and_language(env, monkeypatch):
    with pytest.raises(HTTPException) as exc:
        route.propose_part_names(DOC, route.PartNamesProposeRequest(language="fr"), current_user=TEACHER)
    assert exc.value.status_code == 422


# --- PATCH --------------------------------------------------------------------
def test_patch_not_found_is_404(env, monkeypatch):
    monkeypatch.setattr(route.store, "get", lambda s, i: None)
    with pytest.raises(HTTPException) as exc:
        route.patch_part_name(NAME_ID, route.PartNamePatch(action="approve"), current_user=TEACHER)
    assert exc.value.status_code == 404


def test_patch_without_edit_permission_is_404(env, monkeypatch):
    monkeypatch.setattr(route.store, "get", lambda s, i: _row())

    def deny(doc, user):
        raise HTTPException(status_code=404, detail="Document not found")

    monkeypatch.setattr(route, "_ensure_document_editable", deny)
    monkeypatch.setattr(route.store, "approve", lambda *a, **k: pytest.fail("権限なしで書いた"))
    with pytest.raises(HTTPException) as exc:
        route.patch_part_name(NAME_ID, route.PartNamePatch(action="approve"), current_user=TEACHER)
    assert exc.value.status_code == 404


def test_patch_actions_and_audit(env, monkeypatch):
    monkeypatch.setattr(route.store, "get", lambda s, i: _row())
    monkeypatch.setattr(route.store, "approve", lambda s, **k: _row(status="approved"))
    monkeypatch.setattr(route.store, "dismiss", lambda s, **k: _row(status="dismissed"))
    monkeypatch.setattr(route.store, "rename",
                        lambda s, **k: _row(id=str(uuid.UUID(int=9)), name=k["name"], status="approved", origin="teacher"))
    assert route.patch_part_name(NAME_ID, route.PartNamePatch(action="approve"), current_user=TEACHER)["name"]["status"] == "approved"
    assert route.patch_part_name(NAME_ID, route.PartNamePatch(action="dismiss"), current_user=TEACHER)["name"]["status"] == "dismissed"
    out = route.patch_part_name(NAME_ID, route.PartNamePatch(action="rename", name="直した"), current_user=TEACHER)
    assert out["name"]["origin"] == "teacher" and "basis" not in out["name"]
    assert [a[5]["action"] for a in env["audits"]] == [
        "theory_part_name.approve", "theory_part_name.dismiss", "theory_part_name.rename"]


def test_patch_state_error_maps_to_409_or_422(env, monkeypatch):
    monkeypatch.setattr(route.store, "get", lambda s, i: _row(status="superseded"))
    monkeypatch.setattr(route.store, "approve", lambda s, **k: (_ for _ in ()).throw(store.PartNameStateError("x")))
    with pytest.raises(HTTPException) as exc:
        route.patch_part_name(NAME_ID, route.PartNamePatch(action="approve"), current_user=TEACHER)
    assert exc.value.status_code == 409
    monkeypatch.setattr(route.store, "get", lambda s, i: _row())
    monkeypatch.setattr(route.store, "rename", lambda s, **k: (_ for _ in ()).throw(store.PartNameStateError("長い")))
    with pytest.raises(HTTPException) as exc:
        route.patch_part_name(NAME_ID, route.PartNamePatch(action="rename", name="x"), current_user=TEACHER)
    assert exc.value.status_code == 422


def test_patch_rejects_unknown_action(env):
    with pytest.raises(HTTPException) as exc:
        route.patch_part_name(NAME_ID, route.PartNamePatch(action="delete"), current_user=TEACHER)
    assert exc.value.status_code == 422


def test_create_by_teacher_derives_kind_from_key(env, monkeypatch):
    seen = {}

    def fake(session, **k):
        seen.update(k)
        return _row(part_key=k["part_key"], part_kind=k["part_kind"], name=k["name"], status="approved", origin="teacher")

    monkeypatch.setattr(route.store, "create_by_teacher", fake)
    route.create_part_name(DOC, route.PartNameCreateRequest(part_key="eq:eq_1", name="共通の式"), current_user=TEACHER)
    assert seen["part_kind"] == "bus"
    route.create_part_name(DOC, route.PartNameCreateRequest(part_key="sink:eq_1", name="結果"), current_user=TEACHER)
    assert seen["part_kind"] == "sink"


# --- DTO 合流 -----------------------------------------------------------------
def _fake_store(monkeypatch, rows):
    import core.theory_part_names.store as pn_store
    import core.postgres as pg

    monkeypatch.setattr(pn_store, "list_live", lambda s, d: rows)
    monkeypatch.setattr(pg, "get_session", lambda: _Session())


def _dto():
    return {
        "available": True,
        "modules": [{"module_key": "m2:a"}, {"module_key": "m2:b"}],
        "foundations": [{"equation_id": "eq_9"}],
        "sinks": [{"output_equations": [{"equation_id": "eq_b"}, {"equation_id": "eq_a"}]}],
    }


def test_merge_attaches_names_to_current_parts_only(monkeypatch):
    rows = [
        _row(part_key="m2:a", name="外枠の名前"),
        _row(id="x2", part_key="eq:eq_9", name="母線", status="approved", origin="teacher"),
        _row(id="x3", part_key="sink:eq_a,eq_b", name="結果"),
        _row(id="x4", part_key="m2:gone", name="古い名前"),  # いまの部品に無い
    ]
    _fake_store(monkeypatch, rows)
    out = tc._merge_part_names(DOC, _dto())
    assert out["modules"][0]["name"] == {"id": NAME_ID, "text": "外枠の名前", "status": "candidate", "origin": "ai"}
    assert "name" not in out["modules"][1]
    assert out["foundations"][0]["name"]["origin"] == "teacher"
    assert out["sinks"][0]["name"]["text"] == "結果"
    assert out["names_available"] is True
    assert "古い名前" not in str(out)


def test_merge_without_names_adds_no_name_keys(monkeypatch):
    _fake_store(monkeypatch, [])
    out = tc._merge_part_names(DOC, _dto())
    assert out["names_available"] is False
    assert all("name" not in m for m in out["modules"])


def test_merge_failure_is_fail_soft(monkeypatch):
    import core.postgres as pg

    monkeypatch.setattr(pg, "get_session", lambda: (_ for _ in ()).throw(RuntimeError("db down")))
    dto = _dto()
    assert tc._merge_part_names(DOC, dto) is dto
    assert "names_available" not in dto


def test_teacher_projection_keeps_names_and_hides_internal_ids(monkeypatch):
    _fake_store(monkeypatch, [_row(part_key="m2:a", name="外枠の名前")])
    dto = tc._merge_part_names(DOC, _dto())
    monkeypatch.setattr(tc, "_equation_records_for_document", lambda d, a: {})
    out = tc.project_teacher_dto(DOC, dto, artifacts={})
    name = out["modules"][0]["name"]
    assert name["text"] == "外枠の名前" and name["status"] == "candidate" and name["id"] == NAME_ID
    assert "part_key" not in str(out["modules"][0]["name"])
