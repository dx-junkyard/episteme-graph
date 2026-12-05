"""作業台 API（``api/routes/workbench.py``）のテスト（実 DB・実 embedding・実ストレージ不使用）。

正本: ``docs/features/workbench_design.md`` §5。TestClient でアプリ経由に呼び、認証・store・
論文の可視集合・題の解決・埋め込み・受け入れ処理を差し替える。
"""

from __future__ import annotations

import re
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

from core.workbench import fit as wb_fit  # noqa: E402
from core.workbench import share as wb_share  # noqa: E402
from routes import workbench as wb  # noqa: E402
from tests.workbench_fakes import FakeSession, FakeStore, doc_id, vec  # noqa: E402

STUDENT = {"id": str(uuid.UUID(int=10)), "role": "STUDENT"}
OTHER = {"id": str(uuid.UUID(int=11)), "role": "STUDENT"}
D1, D2, D3, HIDDEN = doc_id(1), doc_id(2), doc_id(3), doc_id(9)
VISIBLE = {STUDENT["id"]: [D1, D2, D3], OTHER["id"]: [D1]}
TITLES = {D1: "論文一", D2: "論文二", D3: "論文三", HIDDEN: "見えない論文"}


@pytest.fixture
def env(monkeypatch):
    from api.main import app
    from dependencies import _get_current_user

    fake = FakeStore()
    for module in (wb, wb_fit, wb_share):
        monkeypatch.setattr(module, "store", fake)
    monkeypatch.setattr(wb, "_session", FakeSession)
    monkeypatch.setattr(wb, "_visible", lambda uid: list(VISIBLE.get(uid, [])))
    monkeypatch.setattr(
        wb, "_document_titles", lambda session, ids, visible: {d: TITLES[d] for d in ids if d in visible}
    )
    centroids = {D1: vec(1, 0), D2: vec(0, 1), D3: vec(-1, -1)}
    monkeypatch.setattr(wb_fit, "_default_embed", lambda texts, *, owner_id: [
        vec(1, 0) if t.startswith("A") else vec(0, 1) for t in texts
    ])
    monkeypatch.setattr(wb_fit, "_default_centroid", lambda session, doc: centroids.get(doc))
    wb_fit.reset_daily_counter()
    wb._upload_gate.daily_counts.clear()
    user = {"current": STUDENT}
    app.dependency_overrides[_get_current_user] = lambda: user["current"]
    client = TestClient(app)
    try:
        yield {"client": client, "fake": fake, "user": user}
    finally:
        app.dependency_overrides.pop(_get_current_user, None)


def _frame(client, **body):
    r = client.post("/api/me/workbench/frames", json={"title": "私の枠", **body})
    assert r.status_code == 201, r.text
    return r.json()["frame"]


def _node(client, frame_id, kind="region", label="A 領域"):
    r = client.post(f"/api/me/workbench/frames/{frame_id}/nodes", json={"kind": kind, "label": label})
    assert r.status_code == 201, r.text
    return r.json()


class TestFrames:
    def test_create_and_get(self, env):
        c = env["client"]
        frame = _frame(c, question="何を問うか")
        r = c.get(f"/api/me/workbench/frames/{frame['id']}")
        assert r.status_code == 200
        body = r.json()
        assert body["frame"]["question"] == "何を問うか"
        assert {d["title"] for d in body["scope_documents"]} == {"論文一", "論文二", "論文三"}
        assert "owner_id" not in body["frame"]

    def test_other_user_gets_404_everywhere(self, env):
        c = env["client"]
        frame = _frame(c)
        node = _node(c, frame["id"])["node"]
        env["user"]["current"] = OTHER
        fid = frame["id"]
        assert c.get(f"/api/me/workbench/frames/{fid}").status_code == 404
        assert c.patch(f"/api/me/workbench/frames/{fid}", json={"title": "x"}).status_code == 404
        assert c.post(f"/api/me/workbench/frames/{fid}/nodes", json={"kind": "region", "label": "x"}).status_code == 404
        assert c.patch(f"/api/me/workbench/frames/{fid}/nodes/{node['id']}", json={"label": "x"}).status_code == 404
        assert c.post(f"/api/me/workbench/frames/{fid}/fit").status_code == 404
        assert c.put(f"/api/me/workbench/frames/{fid}/placements/{D1}", json={"action": "overflow"}).status_code == 404
        assert c.get(f"/api/me/workbench/frames/{fid}/compare", params={"other": fid}).status_code == 404
        assert c.get("/api/me/workbench/frames").json()["frames"] == []

    def test_scope_only_keeps_readable_documents(self, env):
        frame = _frame(env["client"], scope_mode="selected", scope_document_ids=[D1, HIDDEN, "nope"])
        assert frame["scope_document_ids"] == [D1]

    def test_node_change_bumps_revision_and_marks_fit_stale(self, env):
        c = env["client"]
        frame = _frame(c)
        node = _node(c, frame["id"])
        assert node["frame_revision"] == 2
        c.post(f"/api/me/workbench/frames/{frame['id']}/fit")
        r = c.patch(f"/api/me/workbench/frames/{frame['id']}/nodes/{node['node']['id']}", json={"label": "A 改"})
        assert r.json()["frame_revision"] == 3
        detail = c.get(f"/api/me/workbench/frames/{frame['id']}").json()
        assert detail["fit_is_stale"] is True and detail["stale_fact"]

    def test_no_delete_methods(self, env):
        c = env["client"]
        frame = _frame(c)
        assert c.delete(f"/api/me/workbench/frames/{frame['id']}").status_code == 405


class TestFit:
    def test_fit_returns_counts_titles_and_diff(self, env):
        c = env["client"]
        frame = _frame(c)
        _node(c, frame["id"], "region", "A 領域")
        r = c.post(f"/api/me/workbench/frames/{frame['id']}/fit")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["available"] is True
        assert body["fit"]["placed_count"] == 1 and body["fit"]["overflow_count"] == 2
        assert body["fit"]["nodes"][0]["label"] == "A 領域"
        assert body["fit"]["nodes"][0]["documents"] == [{"document_id": D1, "title": "論文一"}]
        assert body["diff"]["has_previous"] is False

        _node(c, frame["id"], "concept", "B 概念")
        body2 = c.post(f"/api/me/workbench/frames/{frame['id']}/fit").json()
        assert body2["diff"]["placed_change"] == 1
        assert body2["diff"]["newly_placed"] == [{"document_id": D2, "title": "論文二", "to_labels": ["B 概念"]}]

    def test_self_placement_survives_and_is_counted(self, env):
        c = env["client"]
        frame = _frame(c)
        a = _node(c, frame["id"], "region", "A 領域")["node"]
        r = c.put(f"/api/me/workbench/frames/{frame['id']}/placements/{D3}",
                  json={"action": "place", "node_id": a["id"], "note": "自分で置いた"})
        assert r.status_code == 200, r.text
        assert r.json()["placement"]["source_label"] == "あなたが置いた"
        body = c.post(f"/api/me/workbench/frames/{frame['id']}/fit").json()
        docs = {d["document_id"] for d in body["fit"]["nodes"][0]["documents"]}
        assert D3 in docs

    def test_placement_on_unreadable_document_is_404(self, env):
        c = env["client"]
        frame = _frame(c)
        assert c.put(f"/api/me/workbench/frames/{frame['id']}/placements/{HIDDEN}",
                     json={"action": "overflow"}).status_code == 404

    def test_placing_on_axis_is_422(self, env):
        c = env["client"]
        frame = _frame(c)
        axis = _node(c, frame["id"], "axis", "軸")["node"]
        assert c.put(f"/api/me/workbench/frames/{frame['id']}/placements/{D1}",
                     json={"action": "place", "node_id": axis["id"]}).status_code == 422

    def test_compare(self, env):
        c = env["client"]
        a = _frame(c, title="枠A")
        _node(c, a["id"], "region", "A 領域")
        b = _frame(c, title="枠B")
        _node(c, b["id"], "region", "B 領域")
        c.post(f"/api/me/workbench/frames/{a['id']}/fit")
        c.post(f"/api/me/workbench/frames/{b['id']}/fit")
        body = c.get(f"/api/me/workbench/frames/{a['id']}/compare", params={"other": b["id"]}).json()
        assert body["only_a_placed"] == [{"document_id": D1, "title": "論文一"}]
        assert body["only_b_placed"] == [{"document_id": D2, "title": "論文二"}]
        assert body["both_overflow"] == [{"document_id": D3, "title": "論文三"}]


class TestChallenges:
    def test_respond_requires_owner_and_note(self, env):
        c, fake = env["client"], env["fake"]
        frame = _frame(c)
        ch = fake.create_challenge(None, owner_id=STUDENT["id"], frame_id=frame["id"], statement="s",
                                   evidence_quote="q", allowed_document_ids=[D1], document_id=D1)
        assert c.patch(f"/api/me/workbench/challenges/{ch['id']}",
                       json={"status": "dismissed", "response_note": ""}).status_code == 422
        r = c.patch(f"/api/me/workbench/challenges/{ch['id']}",
                    json={"status": "addressed", "response_note": "領域を足した"})
        assert r.status_code == 200 and r.json()["challenge"]["status"] == "addressed"
        env["user"]["current"] = OTHER
        assert c.patch(f"/api/me/workbench/challenges/{ch['id']}",
                       json={"status": "dismissed", "response_note": "x"}).status_code == 404


class TestParts:
    def test_create_instance_share(self, env, monkeypatch):
        c = env["client"]
        r = c.post("/api/me/workbench/parts", json={
            "layer": "assumption", "name": "断熱近似", "statement": "熱の出入りを無視する",
            "interface": {"inputs": ["温度"], "extra": ["落ちる"]},
        })
        assert r.status_code == 201, r.text
        part = r.json()["part"]
        assert "extra" not in part["interface"] and part["layer_label"] == "前提"
        assert c.post(f"/api/me/workbench/parts/{part['id']}/instances",
                      json={"document_id": HIDDEN, "element_type": "passage"}).status_code == 404
        r = c.post(f"/api/me/workbench/parts/{part['id']}/instances",
                   json={"document_id": D1, "element_type": "passage", "quote": "q", "symbol_map": {"T": "温度"}})
        assert r.status_code == 201
        listed = c.get("/api/me/workbench/parts").json()["parts"][0]
        assert listed["instances"][0]["document_title"] == "論文一"
        assert listed["instances"][0]["symbol_map"] == [{"symbol": "T", "meaning": "温度"}]

        created = []
        from core.library import store as library_store

        monkeypatch.setattr(library_store, "get_entry_by_candidate_key", lambda key: None)
        monkeypatch.setattr(library_store, "create_entry",
                            lambda **kw: created.append(kw) or {"id": str(uuid.UUID(int=55)), **kw})
        monkeypatch.setattr(wb, "record_review_event", lambda *a, **k: None)
        r = c.post(f"/api/me/workbench/parts/{part['id']}/share")
        assert r.status_code == 200, r.text
        assert r.json()["part"]["shared"] is True
        assert created[0]["review_status"] == "candidate" and created[0]["entry_type"] == "assumption"
        assert created[0]["source_document_ids"] == [D1]

    def test_other_user_cannot_touch_part(self, env):
        c = env["client"]
        part = c.post("/api/me/workbench/parts", json={"layer": "term", "name": "x"}).json()["part"]
        env["user"]["current"] = OTHER
        assert c.patch(f"/api/me/workbench/parts/{part['id']}", json={"name": "y"}).status_code == 404
        assert c.post(f"/api/me/workbench/parts/{part['id']}/share").status_code == 404
        assert c.get("/api/me/workbench/parts").json()["parts"] == []


class TestPapers:
    def test_student_can_upload_until_daily_limit(self, env, monkeypatch):
        accepted = []

        def _accept(**kwargs):
            accepted.append(kwargs)
            return {"task_id": "t", "material_id": "m", "status": "pending"}

        monkeypatch.setattr(wb, "_accept_material_source", _accept)
        c = env["client"]
        files = {"file": ("paper.pdf", b"%PDF-1.4 x", "application/pdf")}
        for _ in range(3):
            assert c.post("/api/me/workbench/papers/upload", files=files).status_code == 202
        r = c.post("/api/me/workbench/papers/upload", files=files)
        assert r.status_code == 429
        assert not re.search(r"\d", r.json()["detail"])
        assert len(accepted) == 3
        kw = accepted[0]
        assert kw["analyze_images"] is False and kw["models_option"] is None
        assert kw["current_user"]["id"] == STUDENT["id"]
        assert "cartridge_id" not in kw and "source_url" not in kw

    def test_upload_rejects_other_formats(self, env):
        r = env["client"].post("/api/me/workbench/papers/upload", files={"file": ("a.docx", b"x", "x")})
        assert r.status_code == 400


class TestUploadedPapersStayPrivate:
    """利用者が取り込んだ論文が教員向けの一覧・G層に混ざらないこと（§9 pre-mortem）。"""

    def test_accept_does_not_set_visibility_and_default_is_private(self):
        admin_src = (BACKEND / "api" / "routes" / "admin.py").read_text(encoding="utf-8")
        start = admin_src.index("def _accept_material_source(")
        body = admin_src[start: admin_src.index("\ndef ", start + 10)]
        insert = body[body.index("INSERT INTO documents"): body.index("VALUES", body.index("INSERT INTO documents"))]
        assert "visibility" not in insert
        mig = (BACKEND / "db" / "009_groups_visibility.sql").read_text(encoding="utf-8")
        assert "visibility TEXT NOT NULL DEFAULT 'private'" in mig

    def test_teacher_material_list_is_scoped_by_owner_and_visibility(self):
        admin_src = (BACKEND / "api" / "routes" / "admin.py").read_text(encoding="utf-8")
        start = admin_src.index("def list_materials(")
        body = admin_src[start: admin_src.index("\ndef ", start + 10)]
        assert "d.uploaded_by = CAST(:user_id AS uuid)" in body
        assert "OR d.visibility = 'public'" in body

    def test_guidance_rules_read_only_the_users_own_documents(self):
        src = (BACKEND / "core" / "admin_assistant" / "next_steps.py").read_text(encoding="utf-8")
        for match in re.finditer(r"FROM documents\b(?P<rest>[^\"]{0,400})", src):
            rest = match.group("rest")
            if "WHERE" in rest.split("FROM", 1)[0] or "WHERE" in rest:
                assert "uploaded_by" in rest or "_USABLE_MATERIAL_SQL" in rest or "{_USABLE" in rest, rest[:200]

    def test_papers_list_is_the_visible_set(self, env, monkeypatch):
        captured = {}

        class _S(FakeSession):
            def execute(self, sql, params=None):
                captured["sql"], captured["params"] = str(sql), params

                class _R:
                    def fetchall(self_inner):
                        return [(D1, "論文一", "completed", True, None)]

                return _R()

        monkeypatch.setattr(wb, "_session", _S)
        body = env["client"].get("/api/me/workbench/papers").json()
        assert captured["params"]["ids"] == [D1, D2, D3]
        assert body["papers"] == [
            {"document_id": D1, "title": "論文一", "status": "completed", "is_mine": True, "created_at": None}
        ]
