"""手法のカード Phase 2 — 読み取りの store（``core/method_cards/readings.py``・実 DB 不使用）。"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND / "api"), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.method_cards import readings, schema  # noqa: E402

DOC = str(uuid.UUID(int=1))
STEP_A = str(uuid.UUID(int=11))
STEP_B = str(uuid.UUID(int=12))


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def fetchall(self):
        return list(self._rows)

    def fetchone(self):
        return self._rows[0] if self._rows else None


class FakeSession:
    """method_step_kinds を dict の列で持つ最小の偽物（SQL の頭で振り分ける）。"""

    def __init__(self, rows=None, steps=None):
        self.rows: list[dict] = list(rows or [])
        self.steps: list[dict] = list(steps or [])
        self.sql: list[str] = []

    def execute(self, clause, params=None):
        sql = " ".join(str(clause).split())
        params = params or {}
        self.sql.append(sql)
        if sql.startswith("SELECT DISTINCT step_id"):
            return _Result([{"step_id": r["step_id"]} for r in self.rows
                            if r["document_id"] == params["d"] and r["status"] in ("candidate", "confirmed", "dismissed")])
        if sql.startswith("INSERT INTO method_step_kinds"):
            row = {
                "id": str(uuid.uuid4()), "document_id": params["d"], "step_id": params["s"],
                "family": params["family"], "kind_key": params["kind"], "analysis_family": params["analysis"],
                "evidence_quote": params["quote"], "origin": params["origin"], "status": params["status"],
                "basis": params["basis"], "created_by": params["by"], "decided_by": params["decided_by"],
                "decided_at": None, "created_at": None,
            }
            self.rows.append(row)
            return _Result([row])
        if sql.startswith("UPDATE method_step_kinds SET status = 'superseded'"):
            for r in self.rows:
                if r["step_id"] == params["s"] and r["status"] in ("candidate", "confirmed"):
                    r["status"] = "superseded"
            return _Result([])
        if sql.startswith("UPDATE method_step_kinds AS r SET status"):
            for r in self.rows:
                if r["id"] == params["id"] and r["status"] == params["old"]:
                    r["status"] = params["status"]
                    r["decided_by"] = params["by"]
                    return _Result([r])
            return _Result([])
        if sql.startswith("SELECT") and "WHERE r.id = CAST(:id AS uuid)" in sql:
            return _Result([r for r in self.rows if r["id"] == params["id"]])
        if sql.startswith("SELECT") and "JOIN knowledge_derivation_steps" in sql:
            out = []
            for r in self.rows:
                if r["status"] not in ("candidate", "confirmed"):
                    continue
                step = next((s for s in self.steps if s["id"] == r["step_id"] and not s.get("superseded")), None)
                if step is None:
                    continue
                out.append({**r, "agent_derivation_id": step["agent_derivation_id"], "agent_step_id": step["agent_step_id"]})
            return _Result(out)
        raise AssertionError(f"unexpected SQL: {sql}")


def _row(step_id, status="candidate", **over):
    row = {"id": str(uuid.uuid4()), "document_id": DOC, "step_id": step_id, "family": "approximates",
           "kind_key": "approximates.truncate_order", "analysis_family": "approximates", "evidence_quote": "q",
           "origin": "ai", "status": status, "basis": {}, "created_by": None, "decided_by": None,
           "decided_at": None, "created_at": None}
    row.update(over)
    return row


def _item(step_id, **over):
    item = {"step_id": step_id, "family": "approximates", "kind_key": "approximates.take_limit",
            "analysis_family": "approximates", "evidence_quote": "in the limit"}
    item.update(over)
    return item


@pytest.mark.parametrize("status", ["candidate", "confirmed", "dismissed"])
def test_insert_candidates_skips_steps_that_already_have_a_row(status):
    session = FakeSession(rows=[_row(STEP_A, status)])
    out = readings.insert_candidates(session, document_id=DOC, items=[_item(STEP_A), _item(STEP_B)])
    assert [r["step_id"] for r in out["created"]] == [STEP_B]
    assert out["skipped"] == [STEP_A]
    # 既存の行は触らない（確定・見送りを AI が倒さない）。
    assert session.rows[0]["status"] == status
    assert all(r["status"] == "candidate" and r["origin"] == "ai" for r in out["created"])


def test_insert_candidates_superseded_row_does_not_block():
    session = FakeSession(rows=[_row(STEP_A, "superseded")])
    out = readings.insert_candidates(session, document_id=DOC, items=[_item(STEP_A)])
    assert len(out["created"]) == 1


def test_insert_candidates_dedups_within_one_call_and_ignores_bad_ids():
    session = FakeSession()
    out = readings.insert_candidates(session, document_id=DOC, items=[_item(STEP_A), _item(STEP_A), _item("x")])
    assert len(out["created"]) == 1 and out["skipped"] == [STEP_A, "x"]


def test_decide_approve_and_dismiss_transitions():
    session = FakeSession(rows=[_row(STEP_A), _row(STEP_B, "confirmed")])
    approved = readings.decide(session, reading_id=session.rows[0]["id"], action="approve", actor_id="u1")
    assert approved["status"] == "confirmed" and approved["decided_by"] == "u1"
    dismissed = readings.decide(session, reading_id=session.rows[1]["id"], action="dismiss", actor_id="u1")
    assert dismissed["status"] == "dismissed"


@pytest.mark.parametrize("status,action", [("confirmed", "approve"), ("dismissed", "approve"),
                                           ("dismissed", "dismiss"), ("superseded", "dismiss")])
def test_decide_rejects_already_decided(status, action):
    session = FakeSession(rows=[_row(STEP_A, status)])
    with pytest.raises(readings.ReadingStateError):
        readings.decide(session, reading_id=session.rows[0]["id"], action=action, actor_id="u1")


def test_set_by_teacher_supersedes_previous_live_row_and_inserts_confirmed():
    session = FakeSession(rows=[_row(STEP_A, "candidate"), _row(STEP_A, "dismissed")])
    row = readings.set_by_teacher(session, document_id=DOC, step_id=STEP_A, family="defines",
                                  kind_key="", analysis_family="approximates", actor_id="t1")
    assert row["status"] == "confirmed" and row["origin"] == "teacher" and row["evidence_quote"] == ""
    assert [r["status"] for r in session.rows] == ["superseded", "dismissed", "confirmed"]


def test_load_step_readings_keys_by_composite_ref_and_skips_superseded_steps():
    steps = [
        {"id": STEP_A, "agent_derivation_id": "d1", "agent_step_id": "d1:s1"},
        {"id": STEP_B, "agent_derivation_id": "d2", "agent_step_id": "s9", "superseded": True},
    ]
    old_style = str(uuid.UUID(int=13))
    steps.append({"id": old_style, "agent_derivation_id": "d3", "agent_step_id": "s2"})
    session = FakeSession(rows=[_row(STEP_A), _row(STEP_B), _row(old_style, "confirmed"),
                                _row(STEP_A, "dismissed")], steps=steps)
    out = readings.load_step_readings(session, DOC)
    assert set(out) == {"d1:s1", "s2", "d3:s2"}
    assert out["d3:s2"]["status"] == "confirmed"


def test_not_a_uuid_issues_no_sql():
    session = FakeSession()
    assert readings.load_step_readings(session, "material-id") == {}
    assert readings.get(session, "nope") is None
    assert session.sql == []


def test_no_delete_in_store():
    src = (BACKEND / "core" / "method_cards" / "readings.py").read_text(encoding="utf-8")
    assert "DELETE" not in src.upper().replace("DELETE 文", "")


def test_statuses_are_the_schema_vocabulary():
    assert schema.READING_BLOCKING_STATUSES == ("candidate", "confirmed", "dismissed")
