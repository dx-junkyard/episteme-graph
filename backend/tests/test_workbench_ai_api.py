"""作業台の AI の 2 本（``POST /frames/{id}/challenges`` / ``POST /frames/{id}/rival``）と、
対立する枠の読み取り専用（WB4）の API テスト。LLM・store・可視集合・題・埋め込みを差し替える。
"""

from __future__ import annotations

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

from core.workbench import challenger as wb_challenger  # noqa: E402
from core.workbench import fit as wb_fit  # noqa: E402
from core.workbench import material as wb_material  # noqa: E402
from core.workbench import rival as wb_rival  # noqa: E402
from core.workbench import schema  # noqa: E402
from routes import workbench as wb  # noqa: E402
from tests.workbench_fakes import FakeSession, FakeStore, doc_id, vec  # noqa: E402

STUDENT = {"id": str(uuid.UUID(int=10)), "role": "STUDENT"}
OTHER = {"id": str(uuid.UUID(int=11)), "role": "STUDENT"}
D1, D2, D3, HIDDEN = doc_id(1), doc_id(2), doc_id(3), doc_id(9)
VISIBLE = {STUDENT["id"]: [D1, D2, D3], OTHER["id"]: [D1]}
TITLES = {D1: "論文一", D2: "論文二", D3: "論文三", HIDDEN: "見えない論文"}
THESES = {D1: {"central_question": "", "central_thesis": "一の中心命題"},
          D3: {"central_question": "三の問い", "central_thesis": "三の中心命題"},
          HIDDEN: {"central_question": "", "central_thesis": "秘密の中心命題"}}


class _LLM:
    def __init__(self):
        self.calls = []
        self.output = None
        self.fail = False

    def __call__(self, *, messages, response_format, **kwargs):
        self.calls.append({"messages": messages, "response_format": response_format})
        if self.fail:
            raise RuntimeError("provider down")
        return response_format(**self.output)


@pytest.fixture
def env(monkeypatch):
    from api.main import app
    from dependencies import _get_current_user

    fake = FakeStore()
    for module in (wb, wb_fit, wb_challenger, wb_rival):
        monkeypatch.setattr(module, "store", fake)
    monkeypatch.setattr(wb, "_session", FakeSession)
    monkeypatch.setattr(wb, "_visible", lambda uid: list(VISIBLE.get(uid, [])))
    monkeypatch.setattr(
        wb, "_document_titles", lambda session, ids, visible: {d: TITLES[d] for d in ids if d in visible}
    )
    loaded = []

    def _theses(session, docs):
        loaded.append(list(docs))
        return {d: THESES.get(d, {}) for d in docs}

    monkeypatch.setattr(wb_material, "default_thesis_loader", _theses)
    llm = _LLM()
    monkeypatch.setattr(wb, "generate_text_with_structured_output", llm)
    centroids = {D1: vec(1, 0), D2: vec(0, 1), D3: vec(-1, -1)}
    monkeypatch.setattr(wb_fit, "_default_embed", lambda texts, *, owner_id: [vec(1, 0) for _ in texts])
    monkeypatch.setattr(wb_fit, "_default_centroid", lambda session, doc: centroids.get(doc))
    wb_fit.reset_daily_counter()
    for gate in (wb._challenge_gate, wb._rival_gate):
        gate.daily_counts.clear()
    user = {"current": STUDENT}
    app.dependency_overrides[_get_current_user] = lambda: user["current"]
    client = TestClient(app)
    try:
        yield {"client": client, "fake": fake, "user": user, "llm": llm, "loaded": loaded}
    finally:
        app.dependency_overrides.pop(_get_current_user, None)


def _frame(c, **body):
    r = c.post("/api/me/workbench/frames", json={"title": "私の枠", "question": "何を問うか", **body})
    assert r.status_code == 201, r.text
    return r.json()["frame"]


def _node(c, fid, kind="region", label="観測"):
    r = c.post(f"/api/me/workbench/frames/{fid}/nodes", json={"kind": kind, "label": label})
    assert r.status_code == 201, r.text
    return r.json()["node"]


def _limits(monkeypatch, **overrides):
    """ルートが読む設定の上限だけを差し替える（他の値は本物）。"""
    real = wb.get_settings()

    class _S:
        def __getattr__(self, name):
            return overrides[name] if name in overrides else getattr(real, name)

    monkeypatch.setattr(wb, "get_settings", lambda: _S())


RIVAL_OUTPUT = {
    "title": "手法の枠", "question": "どう確かめたか", "rationale": "対象ではなく手法で切ります。",
    "nodes": [{"kind": "region", "label": "数値で確かめる", "description": "", "parent": None}],
}


class TestChallengesApi:
    def test_shape_and_saved_rows(self, env):
        c, llm = env["client"], env["llm"]
        fid = _frame(c)["id"]
        _node(c, fid)
        llm.output = {"items": [
            {"document": "D3", "kind": "does_not_fit", "statement": "三は収まらない", "evidence_quote": "三の中心命題"},
            {"document": "D1", "kind": "straddles", "statement": "x", "evidence_quote": "言い換えた根拠"},
        ]}
        r = c.post(f"/api/me/workbench/frames/{fid}/challenges")
        assert r.status_code == 200, r.text
        body = r.json()
        assert set(body) == {"available", "facts", "challenges", "dropped"}
        assert body["available"] is True and body["dropped"] is True
        assert len(body["challenges"]) == 1
        ch = body["challenges"][0]
        for key in ("id", "document_id", "title", "statement", "evidence_quote", "status", "frame_revision"):
            assert key in ch
        assert ch["document_id"] == D3 and ch["title"] == "論文三" and ch["status"] == "open"
        assert ch["detail_kind"] == "does_not_fit" and ch["detail_kind_label"] == "どこにも収まらない"
        assert len(llm.calls) == 1
        # 枠の詳細の未対応の指摘に現れる
        detail = c.get(f"/api/me/workbench/frames/{fid}").json()
        assert [x["id"] for x in detail["challenges"]] == [ch["id"]]

    def test_unreadable_papers_never_reach_the_llm(self, env):
        c, llm = env["client"], env["llm"]
        fid = _frame(c, scope_mode="selected", scope_document_ids=[D1, HIDDEN])["id"]
        _node(c, fid)
        llm.output = {"items": []}
        r = c.post(f"/api/me/workbench/frames/{fid}/challenges")
        assert r.status_code == 200
        content = llm.calls[0]["messages"][0]["content"]
        assert "見えない論文" not in content and "秘密の中心命題" not in content
        assert HIDDEN not in sum(env["loaded"], [])

    def test_llm_failure_is_200_unavailable_and_saves_nothing(self, env):
        c, llm = env["client"], env["llm"]
        fid = _frame(c)["id"]
        _node(c, fid)
        llm.fail = True
        r = c.post(f"/api/me/workbench/frames/{fid}/challenges")
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is False and body["challenges"] == []
        assert body["facts"][0] == schema.FACT_CHALLENGE_FAILED
        assert env["fake"].challenges == {}

    def test_422_before_quota_and_llm(self, env):
        c, llm = env["client"], env["llm"]
        fid = _frame(c)["id"]
        r = c.post(f"/api/me/workbench/frames/{fid}/challenges")  # ノードなし
        assert r.status_code == 422
        assert llm.calls == [] and not wb._challenge_gate.daily_counts
        env["user"]["current"] = {"id": str(uuid.UUID(int=12)), "role": "STUDENT"}  # 読める論文なし
        fid2 = _frame(c)["id"]
        _node(c, fid2)
        assert c.post(f"/api/me/workbench/frames/{fid2}/challenges").status_code == 422
        assert llm.calls == [] and not wb._challenge_gate.daily_counts

    def test_other_user_404_without_consuming(self, env):
        c, llm = env["client"], env["llm"]
        fid = _frame(c)["id"]
        _node(c, fid)
        env["user"]["current"] = OTHER
        assert c.post(f"/api/me/workbench/frames/{fid}/challenges").status_code == 404
        assert c.post(f"/api/me/workbench/frames/{fid}/rival").status_code == 404
        assert llm.calls == [] and not wb._challenge_gate.daily_counts and not wb._rival_gate.daily_counts

    def test_daily_limit_429_without_digits(self, env, monkeypatch):
        c, llm = env["client"], env["llm"]
        _limits(monkeypatch, workbench_challenge_max_calls_per_day=2)
        fid = _frame(c)["id"]
        _node(c, fid)
        llm.output = {"items": []}
        for _ in range(2):
            assert c.post(f"/api/me/workbench/frames/{fid}/challenges").status_code == 200
        r = c.post(f"/api/me/workbench/frames/{fid}/challenges")
        assert r.status_code == 429
        assert not any(ch.isdigit() for ch in r.json()["detail"])
        assert len(llm.calls) == 2


class TestRivalApi:
    def test_shape_and_rival_is_separate_frame(self, env):
        c, llm = env["client"], env["llm"]
        frame = _frame(c)
        _node(c, frame["id"], label="観測")
        llm.output = RIVAL_OUTPUT
        r = c.post(f"/api/me/workbench/frames/{frame['id']}/rival")
        assert r.status_code == 200, r.text
        body = r.json()
        assert set(body) == {"available", "facts", "rival", "compare"}
        assert body["available"] is True
        rv = body["rival"]
        assert set(rv) >= {"frame", "scope_documents", "nodes", "placements", "fits", "challenges"}
        assert rv["frame"]["origin"] == "ai_rival" and rv["frame"]["rival_of_frame_id"] == frame["id"]
        assert [n["label"] for n in rv["nodes"]] == ["数値で確かめる"]
        assert rv["fits"] and rv["fits"][0]["placed_count"] >= 1
        cmp = body["compare"]
        assert cmp["a"]["frame_id"] == frame["id"] and cmp["b"]["frame_id"] == rv["frame"]["id"]
        assert set(cmp) == {"common_documents", "a", "b", "only_a_placed", "only_b_placed",
                            "both_overflow", "undetermined", "cross"}
        own = c.get(f"/api/me/workbench/frames/{frame['id']}").json()
        assert [n["label"] for n in own["nodes"]] == ["観測"]  # 本人の枠は変わらない

    def test_rival_frame_is_read_only_except_archiving(self, env):
        c, llm = env["client"], env["llm"]
        frame = _frame(c)
        _node(c, frame["id"])
        llm.output = RIVAL_OUTPUT
        rv = c.post(f"/api/me/workbench/frames/{frame['id']}/rival").json()["rival"]
        rid, nid = rv["frame"]["id"], rv["nodes"][0]["id"]
        assert c.post(f"/api/me/workbench/frames/{rid}/nodes", json={"kind": "region", "label": "x"}).status_code == 409
        assert c.patch(f"/api/me/workbench/frames/{rid}/nodes/{nid}", json={"label": "y"}).status_code == 409
        assert c.put(f"/api/me/workbench/frames/{rid}/placements/{D1}", json={"action": "overflow"}).status_code == 409
        assert c.patch(f"/api/me/workbench/frames/{rid}", json={"title": "盗む"}).status_code == 409
        assert c.patch(f"/api/me/workbench/frames/{rid}", json={"scope_mode": "selected"}).status_code == 409
        r = c.patch(f"/api/me/workbench/frames/{rid}", json={"status": "archived"})
        assert r.status_code == 200 and r.json()["frame"]["status"] == "archived"
        assert c.get(f"/api/me/workbench/frames/{rid}").status_code == 200
        # 他人には存在しない（409 ではなく 404）
        env["user"]["current"] = OTHER
        assert c.post(f"/api/me/workbench/frames/{rid}/nodes", json={"kind": "region", "label": "x"}).status_code == 404

    def test_rival_failure_is_200_unavailable_and_saves_no_frame(self, env):
        c, llm = env["client"], env["llm"]
        frame = _frame(c)
        llm.fail = True
        before = len(env["fake"].frames)
        r = c.post(f"/api/me/workbench/frames/{frame['id']}/rival")
        assert r.status_code == 200
        body = r.json()
        assert body == {"available": False, "facts": body["facts"], "rival": None, "compare": None}
        assert body["facts"][0] == schema.FACT_RIVAL_FAILED
        assert len(env["fake"].frames) == before

    def test_rival_daily_limit_429(self, env, monkeypatch):
        c, llm = env["client"], env["llm"]
        _limits(monkeypatch, workbench_rival_max_calls_per_day=1)
        frame = _frame(c)
        llm.output = RIVAL_OUTPUT
        assert c.post(f"/api/me/workbench/frames/{frame['id']}/rival").status_code == 200
        assert c.post(f"/api/me/workbench/frames/{frame['id']}/rival").status_code == 429
        assert len(llm.calls) == 1

    def test_no_copy_api_exists(self, env):
        from api.main import app
        from tests.guardrail_helpers import iter_app_routes

        paths = {getattr(r, "path", "") for r in iter_app_routes(app)}
        assert "/api/me/workbench/frames/{frame_id}/rival" in paths
        wb_paths = sorted(p for p in paths if p.startswith("/api/me/workbench"))
        for p in wb_paths:
            assert not any(w in p for w in ("copy", "adopt", "import", "clone", "duplicate", "merge")), p
