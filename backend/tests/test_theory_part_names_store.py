"""部品の短い名前の store（``core/theory_part_names/store.py``）のテスト（実 DB 不使用・簡易インメモリ DB）。"""

from __future__ import annotations

import json
import sys
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core.theory_part_names import schema, store  # noqa: E402

DOC = str(uuid.UUID(int=1))


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return self

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class FakeSession:
    """``theory_part_names`` だけを理解する最小のインメモリ実装。"""

    def __init__(self):
        self.rows: list[dict] = []
        self.sql: list[str] = []

    def add(self, **over):
        row = {"id": str(uuid.uuid4()), "document_id": DOC, "part_key": "m2:a", "part_kind": "module",
               "name": "名前", "status": "candidate", "origin": "ai", "basis": {}, "created_by": None,
               "decided_by": None, "created_at": None, "decided_at": None}
        row.update(over)
        self.rows.append(row)
        return row

    def execute(self, sql, params=None):
        text = " ".join(str(sql).split())
        params = params or {}
        self.sql.append(text)
        if text.startswith("SELECT") and "WHERE id =" in text:
            return _Result([r for r in self.rows if r["id"] == params["id"]])
        if text.startswith("SELECT") and "status = 'dismissed'" in text:
            return _Result([r for r in self.rows if r["status"] == "dismissed" and r["document_id"] == params["d"]])
        if text.startswith("SELECT") and "status IN ('candidate', 'approved')" in text:
            return _Result([r for r in self.rows if r["status"] in ("candidate", "approved")
                            and r["document_id"] == params["d"]])
        if text.startswith("UPDATE"):
            for r in self.rows:
                if r["id"] == params["id"]:
                    r["status"] = params["s"]
                    r["decided_by"] = params["by"]
            return _Result([])
        if text.startswith("INSERT"):
            live = [r for r in self.rows if r["document_id"] == params["d"] and r["part_key"] == params["k"]
                    and r["status"] in ("candidate", "approved")]
            if params["status"] in ("candidate", "approved") and live:
                raise AssertionError("部分一意索引違反: 先に旧行を倒すこと")
            row = self.add(document_id=params["d"], part_key=params["k"], part_kind=params["kind"],
                           name=params["name"], status=params["status"], origin=params["origin"],
                           basis=json.loads(params["basis"]), created_by=params["by"])
            return _Result([row])
        raise AssertionError(f"想定外の SQL: {text}")


def test_invalid_uuid_and_empty_items_do_not_touch_db():
    s = FakeSession()
    assert store.get(s, "not-a-uuid") is None
    assert store.list_live(s, "bad") == []
    assert store.insert_candidates(s, document_id=DOC, items=[]) == {"created": [], "skipped": []}
    assert s.sql == []


def _item(key="m2:a", name="新しい名前", kind="module"):
    return {"part_key": key, "part_kind": kind, "name": name, "basis": {"heading": "h"}}


def test_insert_supersedes_only_candidates_and_keeps_approved():
    s = FakeSession()
    cand = s.add(part_key="m2:a", status="candidate", name="旧候補")
    appr = s.add(part_key="m2:b", status="approved", origin="teacher", name="確定名")
    out = store.insert_candidates(s, document_id=DOC, items=[_item("m2:a"), _item("m2:b", "上書き狙い")])
    assert [c["part_key"] for c in out["created"]] == ["m2:a"]
    assert cand["status"] == "superseded"
    assert appr["status"] == "approved"  # PN4
    assert out["skipped"][0]["part_key"] == "m2:b"


def test_insert_skips_dismissed_same_name_only_for_same_part():
    s = FakeSession()
    s.add(part_key="m2:a", status="dismissed", name="見送った")
    out = store.insert_candidates(s, document_id=DOC, items=[_item("m2:a", "見送った"), _item("m2:z", "見送った")])
    assert [c["part_key"] for c in out["created"]] == ["m2:z"]
    assert out["skipped"][0]["reason"] == schema.REASON_DISMISSED


def test_approve_dismiss_transitions():
    s = FakeSession()
    row = s.add()
    assert store.approve(s, name_id=row["id"], actor_id="u1")["status"] == "approved"
    assert store.approve(s, name_id=row["id"], actor_id="u1")["status"] == "approved"  # 冪等
    assert store.dismiss(s, name_id=row["id"], actor_id="u1")["status"] == "dismissed"
    with pytest.raises(store.PartNameStateError):
        store.approve(s, name_id=row["id"], actor_id="u1")  # 見送り済みは確定できない


def test_rename_creates_teacher_row_and_supersedes_old():
    s = FakeSession()
    old = s.add(name="AI の名前")
    new = store.rename(s, name_id=old["id"], name="  教員の名前 ", actor_id="u1")
    assert old["status"] == "superseded"
    assert new["origin"] == "teacher" and new["status"] == "approved" and new["name"] == "教員の名前"
    assert new["id"] != old["id"] and new["part_key"] == old["part_key"]
    with pytest.raises(store.PartNameStateError):
        store.rename(s, name_id=old["id"], name="もう一度", actor_id="u1")  # 置き換え済みは直せない
    with pytest.raises(store.PartNameStateError):
        store.rename(s, name_id=new["id"], name="あ" * 15, actor_id="u1")


def test_create_by_teacher_supersedes_live_row():
    s = FakeSession()
    live = s.add(part_key="eq:eq_1", part_kind="bus")
    row = store.create_by_teacher(s, document_id=DOC, part_key="eq:eq_1", part_kind="bus", name="共通の式", actor_id="u1")
    assert live["status"] == "superseded"
    assert row["origin"] == "teacher" and row["status"] == "approved"
    with pytest.raises(store.PartNameStateError):
        store.create_by_teacher(s, document_id=DOC, part_key="", part_kind="bus", name="x", actor_id="u1")
    with pytest.raises(store.PartNameStateError):
        store.create_by_teacher(s, document_id=DOC, part_key="k", part_kind="nope", name="x", actor_id="u1")
