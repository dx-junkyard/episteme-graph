"""紹介の枠 API（``api/routes/reading_paths.py``）のテスト（実 DB 不使用）。

正本: ``docs/features/reading_path_design.md`` §3（RP1〜RP8）・§5。TestClient でアプリ経由に呼び、
store・可視集合・論文層・監査を差し替える。
"""

from __future__ import annotations

import copy
import sys
import uuid
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

pytest.importorskip("fastapi")

from fastapi.testclient import TestClient  # noqa: E402

from core.reading_paths import schema as rp_schema  # noqa: E402
from core.reading_paths.store import ReadingPathConflictError  # noqa: E402
from routes import reading_paths as rp  # noqa: E402

TEACHER = {"id": str(uuid.UUID(int=1)), "role": "TEACHER"}
RESEARCHER = {"id": str(uuid.UUID(int=2)), "role": "RESEARCHER"}
STUDENT = {"id": str(uuid.UUID(int=3)), "role": "STUDENT"}
OUTSIDER = {"id": str(uuid.UUID(int=4)), "role": "STUDENT"}
GROUP = str(uuid.UUID(int=50))
D_OPEN = str(uuid.UUID(int=101))
D_PROC = str(uuid.UUID(int=102))
D_SECRET = str(uuid.UUID(int=103))
DOCS = {
    D_OPEN: {"title": "A new look at loop quantum gravity", "status": "completed"},
    D_PROC: {"title": "Holonomy-flux algebra", "status": "processing"},
    D_SECRET: {"title": "秘密の題の論文", "status": "completed"},
}
VISIBLE = {
    TEACHER["id"]: {D_OPEN, D_PROC, D_SECRET},
    RESEARCHER["id"]: {D_OPEN, D_PROC},
    STUDENT["id"]: {D_OPEN, D_PROC},
    OUTSIDER["id"]: {D_OPEN},
}
MEMBERS = {GROUP: {TEACHER["id"], RESEARCHER["id"], STUDENT["id"]}}
PAPER_LAYER = {
    "paper": {
        "sections": [
            {"section_id": "sec_2", "title": "Transition amplitudes", "level": 1,
             "equations": [{"equation_id": "eq_12", "display_label": "式 (12)"}]},
        ]
    }
}


class FakeSession:
    def commit(self):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


class FakeStore:
    ReadingPathConflictError = ReadingPathConflictError

    def __init__(self):
        self.rows: dict[str, dict] = {}

    def create_path(self, session, *, owner_id, title, intro, visibility, group_id, items):
        pid = str(uuid.uuid4())
        row = {"id": pid, "owner_id": owner_id, "title": title, "intro": intro, "visibility": visibility,
               "group_id": group_id, "items": copy.deepcopy(items), "status": "active", "revision": 1,
               "updated_at": "2026-12-11T00:00:00"}
        self.rows[pid] = row
        return copy.deepcopy(row)

    def list_owned(self, session, *, owner_id):
        return [copy.deepcopy(r) for r in self.rows.values() if r["owner_id"] == owner_id]

    def get_owned(self, session, *, owner_id, path_id):
        r = self.rows.get(path_id)
        return copy.deepcopy(r) if r and r["owner_id"] == owner_id else None

    def update_path(self, session, *, owner_id, path_id, expected_revision, **fields):
        r = self.rows.get(path_id)
        if not r or r["owner_id"] != owner_id:
            return None
        if r["revision"] != expected_revision:
            raise ReadingPathConflictError()
        r.update(copy.deepcopy(fields))
        r["revision"] += 1
        return copy.deepcopy(r)

    def set_status(self, session, *, owner_id, path_id, status):
        r = self.rows.get(path_id)
        if not r or r["owner_id"] != owner_id:
            return None
        old = r["status"]
        r["status"] = status
        return copy.deepcopy(r), old

    def _readable(self, r, uid):
        if r["status"] != "active":
            return False
        return (r["owner_id"] == uid or r["visibility"] == "public"
                or (r["visibility"] == "group" and uid in MEMBERS.get(r["group_id"] or "", set())))

    def list_readable(self, session, *, user_id):
        return [copy.deepcopy(r) for r in self.rows.values() if self._readable(r, user_id)]

    def get_readable(self, session, *, user_id, path_id):
        r = self.rows.get(path_id)
        return copy.deepcopy(r) if r and self._readable(r, user_id) else None

    def user_in_group(self, session, *, user_id, group_id):
        return user_id in MEMBERS.get(group_id, set())

    def fetch_document_rows(self, session, document_ids, *, allowed_document_ids):
        allowed = set(allowed_document_ids)
        return {d: dict(DOCS[d]) for d in document_ids if d in allowed and d in DOCS}

    def search_documents(self, session, *, query, allowed_document_ids, limit=30):
        return [{"document_id": d, **DOCS[d]} for d in sorted(allowed_document_ids) if query in DOCS[d]["title"]]


@pytest.fixture
def env(monkeypatch):
    from api.main import app
    from dependencies import _get_current_user

    fake = FakeStore()
    audits: list[tuple] = []
    monkeypatch.setattr(rp, "rp_store", fake)
    monkeypatch.setattr(rp, "_session", FakeSession)
    monkeypatch.setattr(rp, "_visible", lambda uid: set(VISIBLE.get(uid, set())))
    monkeypatch.setattr(rp, "paper_layer_loader", lambda doc: PAPER_LAYER)
    monkeypatch.setattr(rp, "record_review_event", lambda *a: audits.append(a))
    monkeypatch.setattr(rp, "fetch_display_labels", lambda session, ids: {i: "指導者" for i in ids})
    user = {"current": TEACHER}
    app.dependency_overrides[_get_current_user] = lambda: user["current"]
    try:
        yield {"client": TestClient(app), "fake": fake, "user": user, "audits": audits}
    finally:
        app.dependency_overrides.pop(_get_current_user, None)


def _items():
    return [
        {"kind": "heading", "text": "段 1: 基礎"},
        {"kind": "paper", "document_id": D_OPEN, "why": "頂点振幅の定義を読む",
         "look_at": {"kind": "equation", "section_id": "sec_2", "equation_id": "eq_12", "label": "勝手なラベル"},
         "questions": ["単純性拘束はどの項か"], "direction": "spin foam"},
        {"kind": "paper", "document_id": D_PROC, "why": "解析が終わったら", "questions": []},
        {"kind": "paper", "document_id": D_SECRET, "why": "秘密の理由", "questions": ["秘密の問い"],
         "direction": "秘密の方向"},
    ]


def _create(env, **extra):
    body = {"title": "LQG 入門の読む順", "visibility": "group", "group_id": GROUP, "items": _items()}
    body.update(extra)
    r = env["client"].post("/api/admin/reading-paths", json=body)
    assert r.status_code == 201, r.text
    return r.json()


class TestAuthoring:
    def test_create_resolves_look_at_label_from_paper_layer(self, env):
        path = _create(env)
        look = path["items"][1]["look_at"]
        assert look["label"] == "式 (12)"  # クライアントのラベルは捨てる（RP4）
        assert look["section_label"] == "Transition amplitudes"
        assert env["audits"] and env["audits"][0][0] == "reading_path"

    def test_unknown_look_at_is_422(self, env):
        items = _items()
        items[1]["look_at"] = {"kind": "section", "section_id": "sec_free_text"}
        r = env["client"].post("/api/admin/reading-paths", json={"title": "t", "items": items})
        assert r.status_code == 422

    def test_student_cannot_author(self, env):
        env["user"]["current"] = STUDENT
        r = env["client"].post("/api/admin/reading-paths", json={"title": "t", "items": []})
        assert r.status_code == 403

    def test_researcher_can_author_but_not_public(self, env):
        env["user"]["current"] = RESEARCHER
        items = [i for i in _items() if i.get("document_id") != D_SECRET]
        r = env["client"].post("/api/admin/reading-paths", json={"title": "t", "items": items})
        assert r.status_code == 201, r.text
        r = env["client"].post("/api/admin/reading-paths", json={"title": "t", "visibility": "public", "items": []})
        assert r.status_code == 422

    def test_author_cannot_place_invisible_paper(self, env):
        env["user"]["current"] = RESEARCHER
        r = env["client"].post("/api/admin/reading-paths", json={"title": "t", "items": _items()})
        assert r.status_code == 422

    def test_group_must_be_own_group(self, env):
        r = env["client"].post("/api/admin/reading-paths", json={
            "title": "t", "visibility": "group", "group_id": str(uuid.UUID(int=99)), "items": []})
        assert r.status_code == 422

    def test_other_author_gets_404_and_revision_conflict_409(self, env):
        path = _create(env)
        env["user"]["current"] = RESEARCHER
        assert env["client"].get(f"/api/admin/reading-paths/{path['id']}").status_code == 404
        env["user"]["current"] = TEACHER
        body = {"title": "改題", "visibility": "group", "group_id": GROUP, "items": _items(), "revision": 99}
        assert env["client"].put(f"/api/admin/reading-paths/{path['id']}", json=body).status_code == 409
        body["revision"] = path["revision"]
        r = env["client"].put(f"/api/admin/reading-paths/{path['id']}", json=body)
        assert r.status_code == 200 and r.json()["title"] == "改題"

    def test_retire_and_restore_are_transitions(self, env):
        path = _create(env)
        r = env["client"].post(f"/api/admin/reading-paths/{path['id']}/retire")
        assert r.json()["status"] == "retired"
        env["user"]["current"] = STUDENT
        assert env["client"].get("/api/learning/reading-paths").json()["paths"] == []
        env["user"]["current"] = TEACHER
        assert env["client"].post(f"/api/admin/reading-paths/{path['id']}/restore").json()["status"] == "active"
        assert len(env["fake"].rows) == 1  # 行は消えない（RP7）

    def test_no_delete_route(self):
        from api.main import app
        from tests.guardrail_helpers import collect_route_pairs

        pairs = [(p, m) for p, m in collect_route_pairs(app) if "reading-paths" in p]
        assert pairs and not [p for p, m in pairs if m == "DELETE"]

    def test_look_choices_404_for_invisible(self, env):
        env["user"]["current"] = RESEARCHER
        r = env["client"].get(f"/api/admin/reading-paths/documents/{D_SECRET}/look-choices")
        assert r.status_code == 404
        r = env["client"].get(f"/api/admin/reading-paths/documents/{D_OPEN}/look-choices")
        assert r.status_code == 200 and r.json()["sections"][0]["equations"][0]["label"] == "式 (12)"

    def test_document_search_has_state_fact(self, env):
        r = env["client"].get("/api/admin/reading-paths/documents", params={"q": "Holonomy"})
        doc = r.json()["documents"][0]
        assert doc["open_state"] == "processing" and doc["state_fact"] == rp_schema.FACT_PROCESSING


class TestReader:
    def test_group_member_reads_and_invisible_item_hides_everything(self, env):
        path = _create(env)
        env["user"]["current"] = STUDENT
        listing = env["client"].get("/api/learning/reading-paths").json()["paths"]
        assert [p["id"] for p in listing] == [path["id"]]
        body = env["client"].get(f"/api/learning/reading-paths/{path['id']}").json()
        text = repr(body)
        for secret in ("秘密の題の論文", "秘密の理由", "秘密の問い", "秘密の方向", D_SECRET):
            assert secret not in text  # RP3: 題・本文・ID を漏らさない
        hidden = body["items"][3]
        assert hidden["available"] is False and hidden["state_fact"] == rp_schema.FACT_NOT_VISIBLE
        opened = body["items"][1]
        assert opened["can_open"] is True and opened["look_at"]["look_label"] == "式 (12)"
        assert body["items"][2]["can_open"] is False and body["items"][2]["state_fact"] == rp_schema.FACT_PROCESSING

    def test_outsider_gets_404(self, env):
        path = _create(env)
        env["user"]["current"] = OUTSIDER
        assert env["client"].get("/api/learning/reading-paths").json()["paths"] == []
        assert env["client"].get(f"/api/learning/reading-paths/{path['id']}").status_code == 404

    def test_private_path_only_for_owner(self, env):
        path = _create(env, visibility="private", group_id=None)
        env["user"]["current"] = STUDENT
        assert env["client"].get(f"/api/learning/reading-paths/{path['id']}").status_code == 404
        env["user"]["current"] = TEACHER
        body = env["client"].get(f"/api/learning/reading-paths/{path['id']}").json()
        assert body["is_mine"] is True and body["items"][3]["paper_title"] == "秘密の題の論文"

    def test_reader_dto_has_no_counts(self, env):
        path = _create(env)
        env["user"]["current"] = STUDENT
        body = env["client"].get(f"/api/learning/reading-paths/{path['id']}").json()
        keys = set()

        def walk(node):
            if isinstance(node, dict):
                keys.update(node)
                for v in node.values():
                    walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)

        walk(body)
        assert not {k for k in keys if "count" in k or k in {"read", "progress", "owner_id"}}


def test_learning_router_is_learner_display_route():
    from display_route import LearnerDisplayRoute

    assert rp.learning_router.route_class is LearnerDisplayRoute
