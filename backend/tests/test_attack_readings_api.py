"""攻略の型のライブラリ Phase 2 — 攻略の読み取りの API と読み時の導出（§8 / §9・実 DB 不使用）。"""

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

import routes.attack_patterns as route  # noqa: E402
from core.attack_patterns import builder, derive, readings_store, schema  # noqa: E402
from tests.guardrail_helpers import iter_app_routes  # noqa: E402
from tests.test_attack_patterns_resolve import strategy_cards  # noqa: E402

DOC = str(uuid.UUID(int=7))
DOC_B = str(uuid.UUID(int=8))
READING_ID = str(uuid.UUID(int=9))
TEACHER = {"id": "22222222-2222-2222-2222-222222222222", "role": "TEACHER"}
NUMERIC_KEYS = {"count", "counts", "ratio", "share", "confidence", "score", "weight", "total", "n"}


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


def _cards():
    return strategy_cards()


def _first_card():
    cards = _cards()
    key = sorted(cards)[0]
    return key, cards[key]


def _row(**over):
    key, card = _first_card()
    row = {"id": READING_ID, "document_id": DOC, "obstacle_kind": "small_ratio", "strategy_entry_id": card["entry_id"],
           "concession_kind": "", "obstacle_claim_keys": ["k1:a"], "concession_claim_keys": ["k1:gone"],
           "step_keys": ["k1:s1"], "about_entry_ids": ["e1"], "status": "confirmed", "origin": "ai_reading",
           "reading_key": "ar1:x", "basis": {}, "decided_by": None, "dismiss_reason": "", "created_by": None}
    row.update(over)
    return row


INDEX = {
    "claims": {"k1:a": {"claim_id": "c1", "text": "The bias is unknown.", "about_entry_ids": ["e1"]}},
    "steps": {"k1:s1": {"step_id": "s1", "step_ref": "d1:s1", "operation": "truncate_series", "step_index": 1}},
}


# --- 読み時の導出（純関数）-----------------------------------------------------
class TestDerive:
    def test_reading_dto_resolves_and_reports_replaced_refs(self):
        dto = derive.reading_dto(_row(), INDEX, strategy_cards=_cards(), entry_names={"e1": "銀河バイアス"})
        assert dto["obstacle_claims"][0]["text"] == "The bias is unknown."
        assert dto["concession_claims"] == [] and dto["refs_replaced"] is True
        assert schema.FACT_REFS_REPLACED in dto["facts"]
        assert dto["strategy"]["card_key"] == _first_card()[0]
        assert dto["concession_from_card"] is True and dto["concession_name"]
        assert dto["about"] == [{"entry_id": "e1", "name": "銀河バイアス"}]
        assert dto["steps"][0]["step_ref"] == "d1:s1"
        assert not (_keys(derive.strip_private(dto)) & NUMERIC_KEYS)

    def test_missing_obstacle_and_strategy_are_fact_lines(self):
        dto = derive.reading_dto(_row(obstacle_claim_keys=[], strategy_entry_id=None), INDEX, strategy_cards=_cards())
        assert schema.FACT_OBSTACLE_NOT_STATED in dto["facts"] and schema.FACT_STRATEGY_UNDECIDED in dto["facts"]

    def test_storyline_orders_by_stage_and_puts_undecided_last(self):
        cards = _cards()
        no_steps = derive.reading_dto(_row(id="r2", step_keys=[]), INDEX, strategy_cards=cards)
        with_steps = derive.reading_dto(_row(id="r1"), INDEX, strategy_cards=cards)
        items, facts = derive.storyline([no_steps, with_steps])
        if with_steps["stage_key"]:
            assert [i["reading_id"] for i in items] == ["r1", "r2"]
        assert items[-1]["facts"] == [schema.FACT_ORDER_UNDECIDED]
        assert schema.FACT_ORDER_UNDECIDED in facts
        assert derive.storyline([])[1] == [schema.FACT_NO_CONFIRMED_READINGS]

    def test_compare_attacks_three_way(self):
        cards = _cards()
        _, card = _first_card()
        a = [_row(obstacle_kind="small_ratio"), _row(obstacle_kind="too_costly")]
        b = [_row(obstacle_kind="small_ratio", strategy_entry_id=None), _row(obstacle_kind="finite_data", status="candidate")]
        out = derive.compare_attacks(a, b, cards)
        # 確定だけで作る呼び方: B の型未定の行は「同じ妨げに別の攻略」、候補は数えない。
        assert [x["obstacle_kind"] for x in out["same_obstacle"]] == ["small_ratio"]
        assert [x["obstacle_kind"] for x in out["a_only"]] == ["too_costly"]
        assert out["b_only"] == [] and out["same_strategy"] == []
        assert out["same_obstacle"][0]["b"][0]["strategy"] is None

    def test_table_usage_and_papers(self):
        cards = _cards()
        usage = derive.table_usage([_row(), _row(document_id=DOC_B)], cards, {DOC: "Paper A"})
        assert usage["small_ratio"]["papers"] == [{"document_id": DOC, "title": "Paper A"}]
        assert usage["small_ratio"]["used_strategies"]
        papers = derive.papers_dto([_row()], {DOC: "Paper A"}, hidden=True)
        assert papers["papers_hidden"] is True and papers["papers_facts"] == [schema.FACT_HIDDEN_PAPERS]


# --- API ----------------------------------------------------------------------
class _Session:
    def __init__(self):
        self.committed = self.rolled_back = self.closed = 0

    def commit(self):
        self.committed += 1

    def rollback(self):
        self.rolled_back += 1

    def close(self):
        self.closed += 1


@pytest.fixture
def env(monkeypatch):
    session = _Session()
    audits: list = []
    gates: list = []
    monkeypatch.setattr(route, "get_session", lambda: session)
    monkeypatch.setattr(route, "_load_strategy_cards", _cards)
    monkeypatch.setattr(route, "_load_method_cards", lambda: {})
    monkeypatch.setattr(route, "record_review_event", lambda *a, **k: audits.append(a))
    monkeypatch.setattr(route, "_visible_documents", lambda user: {DOC})
    monkeypatch.setattr(route, "_titles", lambda s, ids: {DOC: "Paper A"})
    monkeypatch.setattr(route.derive, "load_ref_index", lambda s, d, rows: INDEX)
    monkeypatch.setattr(route.derive, "load_entry_names", lambda s, ids: {"e1": "銀河バイアス"})

    def _gate(doc, user):
        gates.append(doc)
        if doc == "hidden":
            raise HTTPException(status_code=404, detail="Document not found")
        return [{"document_id": DOC}]

    monkeypatch.setattr(route, "_ensure_document_editable", _gate)
    monkeypatch.setattr(route, "_ensure_document_viewable", _gate)
    return {"session": session, "audits": audits, "gates": gates}


def test_route_set_and_order():
    from main import app

    pairs = [
        (method, r.path)
        for r in iter_app_routes(app)
        if "attack-" in getattr(r, "path", "") and getattr(r, "path", "").startswith("/api/admin/")
        for method in sorted(r.methods or set())
        if method != "HEAD"
    ]
    assert set(pairs) == {
        ("GET", "/api/admin/attack-patterns"),
        ("GET", "/api/admin/attack-patterns/compare"),
        ("GET", "/api/admin/attack-patterns/{strategy_key}"),
        ("GET", "/api/admin/documents/{document_id}/attack-readings"),
        ("POST", "/api/admin/documents/{document_id}/attack-readings/propose"),
        ("POST", "/api/admin/documents/{document_id}/attack-readings"),
        ("PATCH", "/api/admin/attack-readings/{reading_id}"),
    }
    paths = [p for _m, p in pairs]
    assert paths.index("/api/admin/attack-patterns/compare") < paths.index("/api/admin/attack-patterns/{strategy_key}")


def test_compare_path_does_not_fall_into_strategy_key():
    from fastapi.testclient import TestClient
    from dependencies import ROLE_TEACHER, _create_token
    from main import app

    token = _create_token(TEACHER["id"], "t", "t@x", ROLE_TEACHER)
    res = TestClient(app).get("/api/admin/attack-patterns/compare", headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 422  # about も obstacle も無い — カードの available:false ではない


def test_document_readings_dto(env, monkeypatch):
    monkeypatch.setattr(route.store, "load_reverse_material", lambda s, d: {"steps": [], "readings": {}, "links": {}})
    monkeypatch.setattr(route.readings_store, "load_document_readings",
                        lambda s, d, **k: [_row(), _row(id="cand", status="candidate", reading_key="ar1:y")])
    import core.attack_patterns.material as material_mod
    from tests.test_attack_readings_material import sample_material

    monkeypatch.setattr(material_mod, "load_material", lambda s, d, **k: sample_material())
    dto = route.get_attack_readings(DOC, current_user=TEACHER)
    assert env["gates"] == [DOC, DOC]  # 閲覧のゲート → 編集権限の判定（can_edit）
    assert dto["can_edit"] is True
    assert [r["id"] for r in dto["readings"]] == [READING_ID]
    assert [r["id"] for r in dto["candidates"]] == ["cand"]
    assert dto["storyline"] and dto["reverse_lookup_label"] == schema.REVERSE_LOOKUP_LABEL
    assert dto["material"]["obstacle_claims"][0]["stable_key"] == "k1:claim1"
    assert not any(k.startswith("_") for r in dto["readings"] for k in r)
    assert not (_keys(dto) & NUMERIC_KEYS)


def test_document_readings_can_edit_false_without_edit_permission(env, monkeypatch):
    monkeypatch.setattr(route.store, "load_reverse_material", lambda s, d: {"steps": [], "readings": {}, "links": {}})
    monkeypatch.setattr(route.readings_store, "load_document_readings", lambda s, d, **k: [])

    def _no_edit(doc, user):
        raise HTTPException(status_code=404, detail="Document not found")

    monkeypatch.setattr(route, "_ensure_document_editable", _no_edit)
    dto = route.get_attack_readings(DOC, current_user=TEACHER)
    assert dto["can_edit"] is False


def test_document_readings_invisible_is_404(env):
    with pytest.raises(HTTPException) as exc:
        route.get_attack_readings("hidden", current_user=TEACHER)
    assert exc.value.status_code == 404


def test_propose_order_and_audit(env, monkeypatch):
    order: list[str] = []

    def _build(session, doc, *, user_id, model, before_llm):
        order.append("build")
        before_llm()
        return {"status": "saved", "created": [_row(status="candidate")], "dropped": [], "dropped_handles": [],
                "coverage": {}, "superseded": [], "facts": [schema.FACT_READINGS_SAVED]}

    monkeypatch.setattr(builder, "build_and_store_readings", _build)
    monkeypatch.setattr(route, "consume_daily_quota", lambda *a, **k: order.append("quota"))
    out = route.propose_attack_readings(DOC, current_user=TEACHER)
    assert order == ["build", "quota"] and env["gates"] == [DOC]
    assert out["status"] == "saved" and out["created"][0]["status"] == "candidate"
    assert env["session"].committed == 1
    assert env["audits"][0][0] == "attack_reading"


def test_propose_quota_429_rolls_back(env, monkeypatch):
    def _build(session, doc, *, user_id, model, before_llm):
        before_llm()

    def _quota(*a, **k):
        raise HTTPException(status_code=429, detail=route.QUOTA_MESSAGE)

    monkeypatch.setattr(builder, "build_and_store_readings", _build)
    monkeypatch.setattr(route, "consume_daily_quota", _quota)
    with pytest.raises(HTTPException) as exc:
        route.propose_attack_readings(DOC, current_user=TEACHER)
    assert exc.value.status_code == 429 and env["session"].rolled_back == 1


def test_propose_invalid_model_is_422_before_quota(env, monkeypatch):
    monkeypatch.setattr(route.llm_policy, "validate_model_for_scene", lambda scene, m: "unknown model")
    monkeypatch.setattr(route, "consume_daily_quota", lambda *a, **k: pytest.fail("quota must not be used"))
    with pytest.raises(HTTPException) as exc:
        route.propose_attack_readings(DOC, route.AttackReadingsProposeRequest(model="nope"), current_user=TEACHER)
    assert exc.value.status_code == 422


def test_create_by_teacher_validates_refs_and_vocab(env, monkeypatch):
    key, card = _first_card()
    made = {}

    def _create(session, *, document_id, item, actor_id):
        made.update(item)
        return _row(status="confirmed", origin="teacher")

    monkeypatch.setattr(route.readings_store, "create_by_teacher", _create)
    body = route.AttackReadingCreateRequest(obstacle_kind="small_ratio", obstacle_claim_keys=["k1:a"],
                                            strategy_key=key, step_keys=["k1:s1"])
    out = route.create_attack_reading(DOC, body, current_user=TEACHER)
    assert out["reading"]["status"] == "confirmed"
    assert made["strategy_entry_id"] == card["entry_id"] and made["about_entry_ids"] == ["e1"]
    for bad in (
        route.AttackReadingCreateRequest(obstacle_kind="nope", step_keys=["k1:s1"]),
        route.AttackReadingCreateRequest(obstacle_kind="small_ratio"),
        route.AttackReadingCreateRequest(obstacle_kind="small_ratio", step_keys=["k1:unknown"]),
        route.AttackReadingCreateRequest(obstacle_kind="small_ratio", step_keys=["k1:s1"], strategy_key="strategy:none"),
    ):
        with pytest.raises(HTTPException) as exc:
            route.create_attack_reading(DOC, bad, current_user=TEACHER)
        assert exc.value.status_code == 422


def test_patch_actions(env, monkeypatch):
    monkeypatch.setattr(route.readings_store, "get", lambda s, rid: _row(status="candidate") if rid == READING_ID else None)
    monkeypatch.setattr(route.readings_store, "decide",
                        lambda s, *, reading_id, action, actor_id, reason="": _row(status="dismissed"))
    with pytest.raises(HTTPException) as exc:  # 見送りは理由必須
        route.patch_attack_reading(READING_ID, route.AttackReadingPatch(action="dismiss"), current_user=TEACHER)
    assert exc.value.status_code == 422
    out = route.patch_attack_reading(READING_ID, route.AttackReadingPatch(action="dismiss", reason="違う"),
                                     current_user=TEACHER)
    assert out["reading"]["status"] == "dismissed"
    with pytest.raises(HTTPException) as exc:
        route.patch_attack_reading(str(uuid.UUID(int=99)), route.AttackReadingPatch(action="approve"),
                                   current_user=TEACHER)
    assert exc.value.status_code == 404
    with pytest.raises(HTTPException) as exc:
        route.patch_attack_reading(READING_ID, route.AttackReadingPatch(action="delete"), current_user=TEACHER)
    assert exc.value.status_code == 422


def test_patch_without_edit_permission_is_404(env, monkeypatch):
    monkeypatch.setattr(route.readings_store, "get", lambda s, rid: _row(document_id="hidden"))
    with pytest.raises(HTTPException) as exc:
        route.patch_attack_reading(READING_ID, route.AttackReadingPatch(action="approve"), current_user=TEACHER)
    assert exc.value.status_code == 404


def test_patch_state_conflict_is_409(env, monkeypatch):
    monkeypatch.setattr(route.readings_store, "get", lambda s, rid: _row())

    def _decide(*a, **k):
        raise readings_store.ReadingStateError("この読み取りはすでに確定しています。")

    monkeypatch.setattr(route.readings_store, "decide", _decide)
    with pytest.raises(HTTPException) as exc:
        route.patch_attack_reading(READING_ID, route.AttackReadingPatch(action="approve"), current_user=TEACHER)
    assert exc.value.status_code == 409


def test_card_papers_and_compare(env, monkeypatch):
    key, card = _first_card()
    seen = {}

    def _confirmed(s, *, visible_document_ids, **filters):
        seen.setdefault("visible", []).append(set(visible_document_ids))
        return [_row()]

    def _listable(s, *, visible_document_ids, statuses, **filters):
        seen.setdefault("visible", []).append(set(visible_document_ids))
        return [r for r in [_row()] if r["status"] in statuses]

    monkeypatch.setattr(route.readings_store, "load_confirmed_readings", _confirmed)
    monkeypatch.setattr(route.readings_store, "load_readings", _listable)
    monkeypatch.setattr(route.readings_store, "confirmed_outside_exists", lambda s, **k: True)
    dto = route.get_attack_pattern(key, current_user=TEACHER)
    assert dto["papers"] == [{"document_id": DOC, "title": "Paper A"}] and dto["papers_hidden"] is True
    out = route.compare_attack_patterns(about="33333333-3333-3333-3333-333333333333", obstacle=None,
                                        current_user=TEACHER)
    assert out["groups"][0]["papers"] == [{"document_id": DOC, "title": "Paper A"}]
    assert schema.FACT_HIDDEN_PAPERS in out["facts"]
    assert all(v == {DOC} for v in seen["visible"])
    with pytest.raises(HTTPException):
        route.compare_attack_patterns(about=None, obstacle="nope", current_user=TEACHER)


def test_paper_compare_gets_an_attack_section(monkeypatch):
    import core.paper_compare as pc

    monkeypatch.setattr("core.attack_patterns.derive.compare_attacks_for_documents",
                        lambda s, a, b, **k: {"both": [], "a_only": [], "b_only": [], "facts": [], "label": "x"})
    out = pc._attack_section(object(), DOC, DOC_B)
    assert set(out) >= {"both", "a_only", "b_only"}

    def _boom(s, a, b, **k):
        raise RuntimeError("no table")

    monkeypatch.setattr("core.attack_patterns.derive.compare_attacks_for_documents", _boom)

    class _S:
        def rollback(self):
            pass

    assert pc._attack_section(_S(), DOC, DOC_B) is None


def test_builder_signature_allows_injection():
    params = inspect.signature(builder.build_and_store_readings).parameters
    assert "generate_fn" in params and "before_llm" in params
    assert callable(builder.build_prompt_for_document) and callable(builder.store_readings_from_response)
