"""手法のカード Phase 3 — 名前のある手法の API（§22.5・実 DB 不使用）。"""

from __future__ import annotations

import inspect
import json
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
from core.method_cards import name_builder, named_links, readings, schema, store  # noqa: E402
from tests.guardrail_helpers import iter_app_routes  # noqa: E402

DOC = str(uuid.UUID(int=7))
STEP_UUID = str(uuid.UUID(int=9))
TEACHER = {"id": "22222222-2222-2222-2222-222222222222", "role": "TEACHER"}
NAMED_SEED = BACKEND / "library_common" / "method_cards_named.json"


def _cards() -> dict:
    cards = {}
    for index, entry in enumerate(json.loads(NAMED_SEED.read_text(encoding="utf-8"))):
        row = store.card_row({
            "id": f"00000000-0000-0000-0000-{index:012d}", "name": entry["name"], "aliases": entry["aliases"],
            "summary": entry["summary"], "body": entry["body"], "review_status": "candidate",
            "latest_version_no": 0, "candidate_key": entry["seed_key"],
        })
        cards[row["card_key"]] = row
    return cards


class _Session:
    def __init__(self):
        self.closed = 0

    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        self.closed += 1


@pytest.fixture
def env(monkeypatch):
    session = _Session()
    audits: list[tuple] = []
    state = {"session": session, "audits": audits, "existing": None, "readings": {}, "decided": []}
    monkeypatch.setattr(route, "get_session", lambda: session)
    monkeypatch.setattr(route, "_ensure_document_editable", lambda doc, user: [{"document_id": DOC}])
    monkeypatch.setattr(route, "record_review_event", lambda *a, **k: audits.append(a))
    monkeypatch.setattr(route, "_load_cards", _cards)
    step_row = {"id": STEP_UUID, "agent_derivation_id": "d1", "agent_step_id": "d1:s1", "operation": "approximate",
                "chain_type": "equation_chain", "input_equation_ids": ["e1"], "output_equation_ids": ["e2"]}
    monkeypatch.setattr(readings, "find_live_step", lambda s, d, a, b: state.get("step_row", step_row))
    monkeypatch.setattr(readings, "load_step_readings", lambda s, d: state["readings"])
    monkeypatch.setattr(named_links, "live_link_for_step", lambda s, sid: state["existing"])

    from core.deliberation import identity_links

    def fake_link(**kwargs):
        state["created"] = kwargs
        return {"id": "l1", "status": "candidate", "mapping_justification": kwargs["justification"],
                "evidence": [], "outcome": state.get("outcome", "created")}

    monkeypatch.setattr(name_builder, "create_step_link", fake_link)

    def fake_decide(link_id, *, status, decided_by, reason=""):
        state["decided"].append((link_id, status))
        return {"id": link_id, "status": status, "mapping_justification": "manual_curation", "evidence": []}

    monkeypatch.setattr(identity_links, "decide", fake_decide)
    monkeypatch.setattr(identity_links, "get_by_id", lambda link_id: {
        "id": link_id, "status": (state["existing"] or {}).get("status", "candidate"),
        "mapping_justification": "llm_candidate", "evidence": []})
    return state


def _approx_key():
    return next(k for k, r in _cards().items() if r["method_card"]["family"] == "approximates")


# --- 構造 ---------------------------------------------------------------------
def test_routes_exist_without_delete():
    from main import app

    pairs = {
        (method, r.path)
        for r in iter_app_routes(app)
        if "method-names" in getattr(r, "path", "")
        for method in (r.methods or set())
        if method != "HEAD"
    }
    assert pairs == {
        ("POST", "/api/admin/documents/{document_id}/method-names"),
        ("POST", "/api/admin/documents/{document_id}/method-names/draft"),
    }


def test_write_endpoints_require_teacher_and_edit():
    for fn in (route.create_method_name, route.draft_method_name):
        dep = inspect.signature(fn).parameters["current_user"].default
        assert getattr(dep, "dependency", None) is route._require_teacher
        assert "_ensure_document_editable(" in inspect.getsource(fn)


def test_student_is_forbidden():
    from fastapi.testclient import TestClient
    from dependencies import ROLE_STUDENT, _create_token
    from main import app

    token = _create_token("33333333-3333-3333-3333-333333333333", "stu", "stu@x", ROLE_STUDENT)
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {token}"}
    body = {"step": "d1:s1", "card_key": "named:taylor-expansion"}
    assert client.post(f"/api/admin/documents/{DOC}/method-names", json=body, headers=headers).status_code == 403
    assert client.post(f"/api/admin/documents/{DOC}/method-names/draft", json={"step": "d1:s1"},
                       headers=headers).status_code == 403


def test_permission_denial_propagates(env, monkeypatch):
    def deny(doc, user):
        raise HTTPException(status_code=404, detail="Document not found")

    monkeypatch.setattr(route, "_ensure_document_editable", deny)
    with pytest.raises(HTTPException) as exc:
        route.create_method_name(DOC, route.MethodNameCreateRequest(step="d1:s1", card_key=_approx_key()),
                                 current_user=TEACHER)
    assert exc.value.status_code == 404
    with pytest.raises(HTTPException) as exc:
        route.draft_method_name(DOC, route.MethodNameDraftRequest(step="d1:s1"), current_user=TEACHER)
    assert exc.value.status_code == 404


# --- 手で結ぶ -------------------------------------------------------------------
def test_manual_link_is_created_and_confirmed(env):
    key = _approx_key()
    out = route.create_method_name(DOC, route.MethodNameCreateRequest(step="d1:s1", card_key=key), current_user=TEACHER)
    assert env["created"]["justification"] == "manual_curation"
    assert env["decided"] == [("l1", "confirmed")]
    assert out["link"]["status"] == "confirmed" and out["link"]["step_ref"] == "d1:s1"
    assert out["link"]["status_label"] == schema.LINK_STATUS_LABEL_CONFIRMED
    assert out["card_ref"]["card_key"] == key and out["card_ref"]["level"] == "named"
    actions = [a[5]["action"] for a in env["audits"]]
    assert actions == ["identity_link.create", "identity_link.confirmed"]
    assert all(a[0] == "deliberation" for a in env["audits"])


@pytest.mark.parametrize("card_key", ["kind:approximates.take_limit", "family:approximates", "named:Bad Slug"])
def test_manual_link_accepts_named_keys_only(env, card_key):
    with pytest.raises(HTTPException) as exc:
        route.create_method_name(DOC, route.MethodNameCreateRequest(step="d1:s1", card_key=card_key),
                                 current_user=TEACHER)
    assert exc.value.status_code == 422


def test_manual_link_unknown_card_and_missing_step(env):
    with pytest.raises(HTTPException) as exc:
        route.create_method_name(DOC, route.MethodNameCreateRequest(step="d1:s1", card_key="named:no-such-card"),
                                 current_user=TEACHER)
    assert exc.value.status_code == 422
    env["step_row"] = None
    with pytest.raises(HTTPException) as exc:
        route.create_method_name(DOC, route.MethodNameCreateRequest(step="d1:s1", card_key=_approx_key()),
                                 current_user=TEACHER)
    assert exc.value.status_code == 404


def test_manual_link_rejects_another_family(env):
    key = next(k for k, r in _cards().items() if r["method_card"]["family"] == "eliminates")
    with pytest.raises(HTTPException) as exc:
        route.create_method_name(DOC, route.MethodNameCreateRequest(step="d1:s1", card_key=key), current_user=TEACHER)
    assert exc.value.status_code == 422


def test_manual_link_conflicts_with_another_live_link(env):
    env["existing"] = {"id": "other", "status": "candidate", "shared_part_id": "someone-else"}
    with pytest.raises(HTTPException) as exc:
        route.create_method_name(DOC, route.MethodNameCreateRequest(step="d1:s1", card_key=_approx_key()),
                                 current_user=TEACHER)
    assert exc.value.status_code == 409


def test_manual_link_confirms_the_same_candidate(env):
    key = _approx_key()
    env["existing"] = {"id": "same", "status": "candidate", "shared_part_id": _cards()[key]["entry_id"]}
    out = route.create_method_name(DOC, route.MethodNameCreateRequest(step="d1:s1", card_key=key), current_user=TEACHER)
    assert env["decided"] == [("same", "confirmed")] and "created" not in env
    assert out["link"]["status"] == "confirmed"


def test_manual_link_does_not_revive_a_rejected_pair(env):
    env["outcome"] = "existing_rejected"
    with pytest.raises(HTTPException) as exc:
        route.create_method_name(DOC, route.MethodNameCreateRequest(step="d1:s1", card_key=_approx_key()),
                                 current_user=TEACHER)
    assert exc.value.status_code == 409
    assert env["decided"] == []


# --- 原案 -----------------------------------------------------------------------
def test_draft_passes_the_quota_gate_and_audits(env, monkeypatch):
    consumed = []
    monkeypatch.setattr(route, "consume_daily_quota", lambda *a, **k: consumed.append(k["limit"]))

    def fake_build(session, doc, step, *, user_id, model, before_llm):
        before_llm()
        return {"status": "saved", "decision": "existing",
                "link": {"id": "l1", "status": "candidate", "mapping_justification": "llm_candidate",
                         "name": "テイラー展開", "quote": "We expand."},
                "card_ref": {"card_key": "named:taylor-expansion", "level": "named"},
                "created_entry_id": "", "facts": [schema.FACT_NAMES_DRAFT_EXISTING]}

    monkeypatch.setattr(name_builder, "build_and_store_draft", fake_build)
    out = route.draft_method_name(DOC, route.MethodNameDraftRequest(step="d1:s1"), current_user=TEACHER)
    assert consumed == [20]
    assert set(out) == {"status", "decision", "link", "card_ref", "facts"}
    assert set(out["link"]) == {"id", "status", "status_label", "name", "origin_label", "quote", "step_ref"}
    assert env["audits"][0][0] == "library_entry" and env["audits"][0][5]["action"] == "method_name.draft"


def test_draft_quota_exceeded_is_429(env, monkeypatch):
    def deny(*a, **k):
        raise HTTPException(status_code=429, detail=route.NAME_QUOTA_MESSAGE)

    monkeypatch.setattr(route, "consume_daily_quota", deny)

    def fake_build(session, doc, step, *, before_llm, **kw):
        before_llm()
        pytest.fail("上限超過のあとに生成した")

    monkeypatch.setattr(name_builder, "build_and_store_draft", fake_build)
    with pytest.raises(HTTPException) as exc:
        route.draft_method_name(DOC, route.MethodNameDraftRequest(step="d1:s1"), current_user=TEACHER)
    assert exc.value.status_code == 429


def test_draft_unexpected_error_is_200_with_a_fact(env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(name_builder, "build_and_store_draft", boom)
    out = route.draft_method_name(DOC, route.MethodNameDraftRequest(step="d1:s1"), current_user=TEACHER)
    assert out["status"] == "failed" and out["facts"] == [schema.FACT_NAMES_LLM_FAILED] and out["link"] is None


def test_draft_rejects_bad_model_and_step(env, monkeypatch):
    with pytest.raises(HTTPException) as exc:
        route.draft_method_name(DOC, route.MethodNameDraftRequest(step="nocolon"), current_user=TEACHER)
    assert exc.value.status_code == 422
    monkeypatch.setattr(route.llm_policy, "validate_model_for_scene", lambda scene, model: "未知のモデルです")
    with pytest.raises(HTTPException) as exc:
        route.draft_method_name(DOC, route.MethodNameDraftRequest(step="d1:s1", model="nope"), current_user=TEACHER)
    assert exc.value.status_code == 422


# --- カード GET の appears_in ----------------------------------------------------
def test_named_card_get_has_appears_in_without_counts(env, monkeypatch):
    monkeypatch.setattr(named_links, "appears_in", lambda s, entry_id: ["doc-a", "doc-b"])
    monkeypatch.setattr(named_links, "document_titles", lambda s, ids: {d: f"Title {d}" for d in ids})

    class _Access:
        def __init__(self, ok):
            self.can_view = ok

    import services

    monkeypatch.setattr(services, "resolve_document_access", lambda uid, doc: _Access(doc == "doc-a"))
    dto = route.get_method_card("named:taylor-expansion", current_user=TEACHER)
    assert dto["available"] and dto["level"] == "named"
    assert dto["appears_in"] == {"documents": [{"document_id": "doc-a", "title": "Title doc-a"}],
                                 "hidden": True, "facts": []}
    assert "intent" not in json.dumps(dto, ensure_ascii=False)


def test_named_card_get_without_appearances_says_so(env, monkeypatch):
    monkeypatch.setattr(named_links, "appears_in", lambda s, entry_id: [])
    monkeypatch.setattr(named_links, "document_titles", lambda s, ids: {})
    dto = route.get_method_card("named:taylor-expansion", current_user=TEACHER)
    assert dto["appears_in"] == {"documents": [], "hidden": False, "facts": [schema.FACT_NAMED_NO_APPEARANCES]}


def test_catalog_has_named(env):
    catalog = route.list_method_cards(current_user=TEACHER)
    kinds = [k for g in catalog["groups"] for f in g["families"] for k in f["kinds"]]
    assert any(k["named"] for k in kinds)
