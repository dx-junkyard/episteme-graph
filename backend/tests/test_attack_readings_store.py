"""攻略の型のライブラリ Phase 2 — 攻略の読み取りの store（§7.2 / §7.4 / §7.5・実 DB 不使用）。

SQL の部分はメモリの表に差し替え、状態遷移の規則（AK3 / AK8）だけを確かめる。
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.attack_patterns import readings_store as rs  # noqa: E402

DOC = str(uuid.UUID(int=1))
TEACHER = "22222222-2222-2222-2222-222222222222"


@pytest.fixture
def table(monkeypatch):
    rows: dict[str, dict] = {}

    def _insert(session, *, document_id, item, key, origin, status, basis, created_by, decided):
        rid = str(uuid.uuid4())
        rows[rid] = {
            "id": rid, "document_id": document_id, "obstacle_kind": rs.normalize_obstacle_kind(item.get("obstacle_kind")),
            "strategy_entry_id": item.get("strategy_entry_id"), "concession_kind": item.get("concession_kind") or "",
            "obstacle_claim_keys": list(item.get("obstacle_claim_keys") or []),
            "concession_claim_keys": list(item.get("concession_claim_keys") or []),
            "step_keys": list(item.get("step_keys") or []), "about_entry_ids": list(item.get("about_entry_ids") or []),
            "status": status, "origin": origin, "reading_key": key, "basis": dict(basis or {}),
            "decided_by": str(created_by) if decided else None, "dismiss_reason": "", "created_by": created_by,
        }
        return dict(rows[rid])

    def _set_status(session, reading_id, status, *, actor_id, reason="", decided):
        rows[reading_id]["status"] = status
        if reason:
            rows[reading_id]["dismiss_reason"] = reason
        if decided:
            rows[reading_id]["decided_by"] = str(actor_id)
        return dict(rows[reading_id])

    monkeypatch.setattr(rs, "_insert", _insert)
    monkeypatch.setattr(rs, "_set_status", _set_status)
    monkeypatch.setattr(rs, "get", lambda s, rid: dict(rows[rid]) if rid in rows else None)
    monkeypatch.setattr(rs, "keys_with_any_row", lambda s, d: {
        r["reading_key"] for r in rows.values() if r["status"] in ("candidate", "confirmed", "dismissed")})
    monkeypatch.setattr(rs, "load_document_readings", lambda s, d, statuses=("candidate", "confirmed"): [
        dict(r) for r in rows.values() if r["status"] in statuses])
    monkeypatch.setattr(rs, "live_row_for_key", lambda s, k: next(
        (dict(r) for r in rows.values() if r["reading_key"] == k and r["status"] in ("candidate", "confirmed")), None))
    return rows


def _item(obstacle="small_ratio", claims=("k1:a",), strategy="strategy:truncate-expansion", **over):
    item = {"obstacle_kind": obstacle, "obstacle_claim_keys": list(claims), "strategy_key": strategy,
            "strategy_entry_id": str(uuid.UUID(int=5)) if strategy else None, "step_keys": ["k1:s"],
            "concession_claim_keys": [], "about_entry_ids": []}
    item.update(over)
    return item


def test_reading_key_is_deterministic_and_order_free():
    a = rs.reading_key(DOC, "small_ratio", ["k1:b", "k1:a"], "strategy:x")
    assert a == rs.reading_key(DOC, "small_ratio", ["k1:a", "k1:b", "k1:a"], "strategy:x")
    assert a != rs.reading_key(DOC, "small_ratio", ["k1:a"], "strategy:x")
    assert a != rs.reading_key(DOC, "too_costly", ["k1:a", "k1:b"], "strategy:x")
    assert rs.reading_key(DOC, "nonsense", [], "") == rs.reading_key(DOC, "other", [], "")


def test_insert_candidates_skips_existing_keys_and_supersedes_only_candidates(table):
    first = rs.insert_candidates(None, document_id=DOC, items=[_item(), _item(claims=("k1:b",))])
    assert len(first["created"]) == 2
    confirmed_id = first["created"][0]["id"]
    rs.decide(None, reading_id=confirmed_id, action="approve", actor_id=TEACHER)
    dismissed = rs.insert_candidates(None, document_id=DOC, items=[_item(claims=("k1:c",))],
                                     supersede_unproduced=False)["created"][0]
    rs.decide(None, reading_id=dismissed["id"], action="dismiss", actor_id=TEACHER, reason="違う")
    # 作り直し: 確定・見送り・候補（k1:b）のどれも今回は出ず、新しい k1:d だけが出た。
    again = rs.insert_candidates(None, document_id=DOC, items=[_item(), _item(claims=("k1:c",)), _item(claims=("k1:d",))])
    assert [c["obstacle_claim_keys"] for c in again["created"]] == [["k1:d"]]
    assert set(again["skipped"]) == {table[confirmed_id]["reading_key"], table[dismissed["id"]]["reading_key"]}
    assert table[confirmed_id]["status"] == "confirmed"  # 人の確定を倒さない
    assert table[dismissed["id"]]["status"] == "dismissed"  # 見送りを再提案・復活させない
    superseded = [r for r in table.values() if r["status"] == "superseded"]
    assert [r["obstacle_claim_keys"] for r in superseded] == [["k1:b"]]


def test_decide_requires_reason_for_dismiss_and_actor(table):
    row = rs.insert_candidates(None, document_id=DOC, items=[_item()])["created"][0]
    with pytest.raises(rs.ReadingStateError):
        rs.decide(None, reading_id=row["id"], action="dismiss", actor_id=TEACHER, reason="  ")
    with pytest.raises(rs.ReadingStateError):
        rs.decide(None, reading_id=row["id"], action="approve", actor_id=None)
    new = rs.decide(None, reading_id=row["id"], action="approve", actor_id=TEACHER)
    assert new["status"] == "confirmed" and new["decided_by"] == TEACHER
    with pytest.raises(rs.ReadingStateError):
        rs.decide(None, reading_id=row["id"], action="approve", actor_id=TEACHER)


def test_create_by_teacher_is_confirmed_and_replaces_candidate(table):
    cand = rs.insert_candidates(None, document_id=DOC, items=[_item()])["created"][0]
    row = rs.create_by_teacher(None, document_id=DOC, item=_item(), actor_id=TEACHER)
    assert row["status"] == "confirmed" and row["origin"] == rs.ORIGIN_TEACHER
    assert table[cand["id"]]["status"] == "superseded"
    with pytest.raises(rs.ReadingStateError):
        rs.create_by_teacher(None, document_id=DOC, item=_item(), actor_id=TEACHER)


def test_reassign_makes_a_new_confirmed_row(table):
    row = rs.insert_candidates(None, document_id=DOC, items=[_item()])["created"][0]
    new = rs.reassign(None, reading_id=row["id"], actor_id=TEACHER,
                      changes={"strategy_key": "", "strategy_entry_id": None},
                      current_strategy_key="strategy:truncate-expansion")
    assert new["status"] == "confirmed" and new["strategy_entry_id"] is None
    assert table[row["id"]]["status"] == "superseded"
    assert new["basis"]["revision_of"] == row["id"]
    with pytest.raises(rs.ReadingStateError):  # 変えるものが無い
        rs.reassign(None, reading_id=new["id"], actor_id=TEACHER, changes={"strategy_key": ""}, current_strategy_key="")


def test_reassign_refuses_collision(table):
    a = rs.insert_candidates(None, document_id=DOC, items=[_item(), _item(obstacle="too_costly")])["created"]
    with pytest.raises(rs.ReadingStateError):
        rs.reassign(None, reading_id=a[0]["id"], actor_id=TEACHER, changes={"obstacle_kind": "too_costly"},
                    current_strategy_key="strategy:truncate-expansion")


class _Recorder:
    def __init__(self):
        self.sql: list[str] = []

    def execute(self, stmt, params=None):
        self.sql.append(str(stmt))
        raise AssertionError("SQL must not be issued")


def test_empty_visible_set_issues_no_sql():
    rec = _Recorder()
    assert rs.load_confirmed_readings(rec, visible_document_ids=set()) == []
    assert rs.confirmed_outside_exists(rec, visible_document_ids=[]) is False
    assert rs.get(rec, "not-a-uuid") is None
    assert rec.sql == []


def test_visible_is_required_keyword():
    import inspect

    for fn in (rs.load_confirmed_readings, rs.confirmed_outside_exists):
        param = inspect.signature(fn).parameters["visible_document_ids"]
        assert param.kind is inspect.Parameter.KEYWORD_ONLY and param.default is inspect.Parameter.empty
