"""論文の図解（PV層）— 動画の API（``routes/visual_explainer_video.py``）と確認画面の ``video`` ブロック。

正本: ``docs/features/paper_visual_explainer_design.md`` §17.5。
固定すること:

- 教員の POST の順序: 権限（404）→ 承認済みゼロ（422）→ 描画環境なし（503）→ 作成中（409）→
  上限（429・数字なし）→ 202 + 裏スレッド + 監査
- 学習者の 2 本は条件が欠ければ同じ 404・同じ detail、``Cache-Control: private, no-store``
- 学習者ルートの関数の中に LLM・音声合成・描画・ジョブ起動の呼び出しが無い（ソース検査）
- 学習者ルーターは ``LearnerDisplayRoute``

DB・LLM・音声合成・描画は呼ばない（関数直呼び + モジュール属性の差し替え）。
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from fastapi import HTTPException  # noqa: E402

from routes import visual_explainer_video as route  # noqa: E402
from services import DocumentAccess  # noqa: E402

ROUTE_SRC_PATH = BACKEND / "api" / "routes" / "visual_explainer_video.py"
DOC_ID = "550e8400-e29b-41d4-a716-446655440702"
OTHER_DOC_ID = "550e8400-e29b-41d4-a716-446655440703"
LEARNER = {"id": "learner-1", "role": "STUDENT"}
TEACHER = {"id": "teacher-1", "role": "TEACHER"}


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


def _plate():
    return {"id": "p1", "document_id": DOC_ID, "status": "approved", "role": "visual_plate",
            "evidence": {"narration": "原稿です。", "language": "en", "order": 0}}


class _Env:
    def __init__(self, monkeypatch):
        self.session = _Session()
        self.calls: list[str] = []
        self.rows = [_plate()]
        self.editable = True
        self.viewable = True
        self.configured = True
        self.state = {"status": "none"}
        self.quota_ok = True
        self.begin_result = "T1"
        self.begin_kwargs = None
        self.jobs: list[tuple] = []
        self.audit: list[tuple] = []
        self.ready_video = b"MP4"
        self.teacher_video = b"MP4"
        self.course_data = {"sources": [{"material_id": DOC_ID}]}
        self.course_docs = {DOC_ID}
        self.access = DocumentAccess(document_id=DOC_ID, can_view=True, can_edit=False)

        def editable(doc, user):
            self.calls.append("permission")
            if not self.editable:
                raise HTTPException(status_code=404, detail="Document not found")
            return [{"document_id": DOC_ID}]

        def viewable(doc, user):
            if not self.viewable:
                raise HTTPException(status_code=404, detail="Document not found")
            return [{"document_id": DOC_ID}]

        def approved(session, doc):
            self.calls.append("approved")
            return list(self.rows) if doc.lower() == DOC_ID else []

        class _Client:
            @property
            def configured(inner):
                self.calls.append("renderer")
                return self.configured

        def read_state(session, doc, rows):
            self.calls.append("state")
            return dict(self.state)

        def quota(gate, *, user_id, limit, message):
            self.calls.append("quota")
            if not self.quota_ok:
                raise HTTPException(status_code=429, detail=message)

        def begin(session, doc, **kwargs):
            self.calls.append("begin")
            self.begin_kwargs = kwargs
            return self.begin_result

        monkeypatch.setattr(route, "_pg_session", lambda: self.session)
        monkeypatch.setattr(route, "_ensure_document_editable", editable)
        monkeypatch.setattr(route, "_ensure_document_viewable", viewable)
        monkeypatch.setattr(route.plate_store, "approved_plates_for_document", approved)
        monkeypatch.setattr(route.plate_render_client, "render_client_from_settings", lambda *a, **k: _Client())
        monkeypatch.setattr(route.plate_video, "read_state", read_state)
        monkeypatch.setattr(route, "consume_daily_quota", quota)
        monkeypatch.setattr(route.plate_video, "begin_render", begin)
        monkeypatch.setattr(route, "_start_job", lambda *a: self.jobs.append(a))
        monkeypatch.setattr(route, "record_review_event", lambda *a, **k: self.audit.append(a))
        monkeypatch.setattr(route.plate_video, "get_ready_video", lambda s, doc, rows: self.ready_video)
        monkeypatch.setattr(route.plate_video, "get_video_for_teacher", lambda s, doc: self.teacher_video)
        monkeypatch.setattr(route, "get_accessible_course_data", lambda uid, cid: self.course_data)
        monkeypatch.setattr(route, "list_course_source_document_ids", lambda cd: set(self.course_docs))
        monkeypatch.setattr(route, "resolve_document_access", lambda uid, ref: self.access)


@pytest.fixture
def env(monkeypatch):
    return _Env(monkeypatch)


def _post_status(env):
    with pytest.raises(HTTPException) as exc:
        route.generate_visual_explainer_video(DOC_ID, current_user=TEACHER)
    return exc.value


class TestTeacherGenerate:
    def test_happy_path_is_202_and_starts_job(self, env):
        out = route.generate_visual_explainer_video(DOC_ID, current_user=TEACHER)
        assert out["status"] == "rendering" and out["status_label"] == "作成中" and out["notice"]
        assert env.calls == ["permission", "approved", "renderer", "state", "quota", "begin"]
        assert env.jobs == [(DOC_ID, "teacher-1", "T1")]
        assert env.session.committed == 1
        assert env.begin_kwargs["language"] == "en"
        assert env.audit and env.audit[0][5]["action"] == "visual_plate.video_generate"
        assert env.audit[0][1] == DOC_ID
        status_code = [
            d for d in route.admin_router.routes if d.path.endswith("/visual-explainer/video") and "POST" in d.methods
        ][0].status_code
        assert status_code == 202

    def test_no_permission_is_404_first(self, env):
        env.editable = False
        env.rows = []
        env.configured = False
        assert _post_status(env).status_code == 404
        assert env.calls == ["permission"]

    def test_no_approved_is_422(self, env):
        env.rows = []
        env.configured = False
        assert _post_status(env).status_code == 422
        assert "quota" not in env.calls and env.jobs == []

    def test_renderer_not_configured_is_503(self, env):
        env.configured = False
        env.state = {"status": "rendering"}
        err = _post_status(env)
        assert err.status_code == 503
        assert "state" not in env.calls and "quota" not in env.calls

    def test_rendering_is_409_before_quota(self, env):
        env.state = {"status": "rendering"}
        env.quota_ok = False
        assert _post_status(env).status_code == 409
        assert "quota" not in env.calls and env.jobs == []

    def test_quota_is_429_without_numbers(self, env):
        env.quota_ok = False
        err = _post_status(env)
        assert err.status_code == 429
        assert not re.search(r"\d", err.detail)
        assert "begin" not in env.calls and env.jobs == []

    def test_race_on_begin_is_409(self, env):
        env.begin_result = None
        assert _post_status(env).status_code == 409
        assert env.jobs == [] and env.audit == []


class TestTeacherPreview:
    def test_returns_mp4(self, env):
        resp = route.preview_visual_explainer_video(DOC_ID, current_user=TEACHER)
        assert resp.body == b"MP4" and resp.media_type == "video/mp4"

    def test_missing_is_404(self, env):
        env.teacher_video = None
        with pytest.raises(HTTPException) as exc:
            route.preview_visual_explainer_video(DOC_ID, current_user=TEACHER)
        assert exc.value.status_code == 404

    def test_cannot_view_is_404(self, env):
        env.viewable = False
        with pytest.raises(HTTPException) as exc:
            route.preview_visual_explainer_video(DOC_ID, current_user=TEACHER)
        assert exc.value.status_code == 404


def _expect_learner_404(fn, *args):
    with pytest.raises(HTTPException) as exc:
        fn(*args, current_user=LEARNER)
    assert exc.value.status_code == 404
    assert exc.value.detail == route.LEARNER_NOT_FOUND_DETAIL


class TestLearnerRoutes:
    def test_course_happy_path(self, env):
        resp = route.get_course_visual_video("c1", DOC_ID, current_user=LEARNER)
        assert resp.body == b"MP4" and resp.media_type == "video/mp4"
        assert resp.headers["cache-control"] == "private, no-store"

    def test_course_not_enrolled(self, env):
        env.course_data = None
        _expect_learner_404(route.get_course_visual_video, "c1", DOC_ID)

    def test_course_document_outside_sources(self, env):
        _expect_learner_404(route.get_course_visual_video, "c1", OTHER_DOC_ID)

    def test_course_no_ready_video(self, env):
        env.ready_video = None
        _expect_learner_404(route.get_course_visual_video, "c1", DOC_ID)

    def test_course_no_approved_plates(self, env):
        env.rows = []
        _expect_learner_404(route.get_course_visual_video, "c1", DOC_ID)

    def test_document_happy_path(self, env):
        resp = route.get_document_visual_video("ref", current_user=LEARNER)
        assert resp.body == b"MP4"
        assert resp.headers["cache-control"] == "private, no-store"

    def test_document_cannot_view(self, env):
        env.access = DocumentAccess(document_id=DOC_ID, can_view=False, can_edit=False)
        _expect_learner_404(route.get_document_visual_video, "ref")

    def test_document_unknown(self, env):
        env.access = DocumentAccess(document_id=None, can_view=False, can_edit=False)
        _expect_learner_404(route.get_document_visual_video, "ref")

    def test_document_no_video(self, env):
        env.ready_video = None
        _expect_learner_404(route.get_document_visual_video, "ref")

    def test_learner_router_is_projected(self):
        from display_route import LearnerDisplayRoute

        assert route.learning_router.route_class is LearnerDisplayRoute


def _function_sources(src: str, names: set[str]) -> dict[str, str]:
    tree = ast.parse(src)
    return {
        n.name: ast.get_source_segment(src, n)
        for n in ast.walk(tree)
        if isinstance(n, ast.FunctionDef) and n.name in names
    }


class TestLearnerRouteSource:
    def test_learner_path_never_calls_llm_tts_render_or_job(self):
        src = ROUTE_SRC_PATH.read_text(encoding="utf-8")
        fns = _function_sources(
            src, {"get_course_visual_video", "get_document_visual_video", "_ready_video_response"}
        )
        assert len(fns) == 3
        for name, body in fns.items():
            for term in (
                "generate_text", "generate_tts", "generate_and_store", "build_direction",
                "render(", "render_client", "run_video_job", "_start_job", "begin_render",
                "consume_daily_quota",
            ):
                assert term not in body, (name, term)

    def test_no_delete_route(self):
        src = ROUTE_SRC_PATH.read_text(encoding="utf-8")
        assert ".delete(" not in src and "DELETE FROM" not in src.upper()


class TestTeacherPayloadVideoBlock:
    """``routes/visual_explainer.py::_teacher_payload`` の ``video`` ブロック。"""

    @pytest.fixture
    def payload_env(self, monkeypatch):
        from routes import visual_explainer as ve

        state = {"value": {"status": "ready", "stale": True, "degraded": False, "notice": "", "has_video": True}}

        class _S(_Session):
            pass

        monkeypatch.setattr(ve, "get_session", lambda: _S())
        monkeypatch.setattr(ve.store, "list_plates", lambda s, d: [_plate()])
        monkeypatch.setattr(ve.store, "document_material_state", lambda d: {"has_material": True})
        monkeypatch.setattr(ve, "_audio_flags", lambda s, rows: {})
        from core.visual_explainer import render_client, video

        class _Client:
            configured = True

        monkeypatch.setattr(render_client, "render_client_from_settings", lambda *a, **k: _Client())

        def read_state(session, doc, rows):
            if isinstance(state["value"], Exception):
                raise state["value"]
            return state["value"]

        monkeypatch.setattr(video, "read_state", read_state)
        return ve, state

    def test_stale_ready_block(self, payload_env):
        ve, _ = payload_env
        block = ve._teacher_payload(DOC_ID)["video"]
        assert block["status"] == "ready" and block["status_label"] == "作成済み"
        assert block["stale"] is True and block["stale_notice"]
        assert block["can_generate"] is True and block["renderer_configured"] is True
        assert block["has_video"] is True

    def test_read_failure_falls_back_to_none(self, payload_env):
        ve, state = payload_env
        state["value"] = RuntimeError("db")
        block = ve._teacher_payload(DOC_ID)["video"]
        assert block["status"] == "none" and block["status_label"] == "動画はまだありません"
        assert block["stale"] is False and "stale_notice" not in block

    def test_rendering_cannot_generate(self, payload_env):
        ve, state = payload_env
        state["value"] = {"status": "rendering", "stale": False, "degraded": False, "notice": "", "has_video": False}
        assert ve._teacher_payload(DOC_ID)["video"]["can_generate"] is False
