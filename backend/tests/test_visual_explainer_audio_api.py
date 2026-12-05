"""論文の図解（PV層）— 図の音声 API（``routes/visual_explainer_audio.py``）。

正本: ``docs/features/paper_visual_explainer_design.md`` §9.2・§9.3（PV8）。
固定すること:

- 学習者の 2 本は 4 条件（受講 or 閲覧 / 承認済み / その document の行 / いまの原稿の音声）の
  どれが欠けても同じ 404・同じ detail で、音声合成を一度も呼ばない（IK-1193 を踏襲しない）
- 教員の POST: 権限なし 404 → 未承認 422 → 既存音声なら合成も上限も使わない → 429 は数字なし
  → 致命エラーは 502
- 学習者ルートの関数の中に合成の呼び出しが無い（ソース検査）

DB・音声合成は呼ばない（関数直呼び + モジュール属性の差し替え）。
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

from core import tts  # noqa: E402
from core.visual_explainer import audio as plate_audio  # noqa: E402
from routes import visual_explainer_audio as route  # noqa: E402
from services import DocumentAccess  # noqa: E402

ROUTE_SRC_PATH = BACKEND / "api" / "routes" / "visual_explainer_audio.py"
PLATE_ID = "550e8400-e29b-41d4-a716-446655440401"
DOC_ID = "550e8400-e29b-41d4-a716-446655440402"
OTHER_DOC_ID = "550e8400-e29b-41d4-a716-446655440403"
COURSE_ID = "course-1"
LEARNER = {"id": "learner-1", "role": "STUDENT"}
TEACHER = {"id": "teacher-1", "role": "TEACHER"}
CACHED = {"audio_base64": "QUJD", "duration_ms": 1200, "content_type": "audio/mp3", "language": "ja"}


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


def _plate(status="approved", document_id=DOC_ID):
    return {
        "id": PLATE_ID, "document_id": document_id, "status": status, "role": "visual_plate",
        "body": "説明", "evidence": {"narration": "原稿", "language": "ja", "order": 0},
    }


def _access(*, view=True, edit=False, document_id=DOC_ID):
    return DocumentAccess(document_id=document_id, can_view=view, can_edit=edit)


class _Env:
    """差し替えた境界の状態。"""

    def __init__(self, monkeypatch):
        self.monkeypatch = monkeypatch
        self.plate = _plate()
        self.cached = dict(CACHED)
        self.course_data = {"sources": [{"material_id": DOC_ID}]}
        self.course_docs = {DOC_ID}
        self.access = _access(edit=True)
        self.tts_calls = 0
        self.generate_calls = 0
        self.audit = []
        self.session = _Session()

        def no_tts(*a, **k):
            self.tts_calls += 1
            return b"audio"

        def fake_generate(session, row, *, user_id, voice=None):
            self.generate_calls += 1
            return {"generated": True, "has_audio": True}

        monkeypatch.setattr(tts, "generate_tts_audio", no_tts)
        monkeypatch.setattr(route, "_pg_session", lambda: self.session)
        monkeypatch.setattr(route.plate_store, "get_plate", lambda s, pid: self.plate)
        monkeypatch.setattr(route.plate_audio, "get_cached_audio", lambda s, row, voice=None: self.cached)
        monkeypatch.setattr(route.plate_audio, "generate_and_store", fake_generate)
        monkeypatch.setattr(route, "get_accessible_course_data", lambda uid, cid: self.course_data)
        monkeypatch.setattr(route, "list_course_source_document_ids", lambda cd: set(self.course_docs))
        monkeypatch.setattr(route, "resolve_document_access", lambda uid, ref: self.access)
        monkeypatch.setattr(route, "record_review_event", lambda *a, **k: self.audit.append((a, k)))


@pytest.fixture
def env(monkeypatch):
    return _Env(monkeypatch)


def _expect_learner_404(fn, *args):
    with pytest.raises(HTTPException) as exc:
        fn(*args, current_user=LEARNER)
    assert exc.value.status_code == 404
    assert exc.value.detail == route.LEARNER_NOT_FOUND_DETAIL
    return exc.value


# ---------------------------------------------------------------------------
# 学習者 — コース経由
# ---------------------------------------------------------------------------


class TestLearnerCourseRoute:
    def test_happy_path_returns_cached_audio(self, env):
        got = route.get_course_plate_audio(COURSE_ID, PLATE_ID, current_user=LEARNER)
        assert got == {"plate_id": PLATE_ID, "audio_base64": "QUJD", "duration_ms": 1200,
                       "content_type": "audio/mp3"}
        assert env.tts_calls == 0 and env.generate_calls == 0

    def test_not_enrolled_is_404(self, env):
        env.course_data = None
        _expect_learner_404(route.get_course_plate_audio, COURSE_ID, PLATE_ID)

    def test_not_approved_is_404(self, env):
        env.plate = _plate(status="candidate")
        _expect_learner_404(route.get_course_plate_audio, COURSE_ID, PLATE_ID)

    def test_document_outside_course_sources_is_404(self, env):
        env.plate = _plate(document_id=OTHER_DOC_ID)
        _expect_learner_404(route.get_course_plate_audio, COURSE_ID, PLATE_ID)

    def test_no_audio_is_404(self, env):
        env.cached = None
        _expect_learner_404(route.get_course_plate_audio, COURSE_ID, PLATE_ID)

    def test_missing_plate_is_404(self, env):
        env.plate = None
        _expect_learner_404(route.get_course_plate_audio, COURSE_ID, PLATE_ID)

    def test_non_visual_plate_row_is_404(self, env):
        env.plate = dict(_plate(), role="discussion_seed")
        _expect_learner_404(route.get_course_plate_audio, COURSE_ID, PLATE_ID)

    def test_non_uuid_plate_id_is_404(self, env):
        _expect_learner_404(route.get_course_plate_audio, COURSE_ID, "eq_blk_004")

    def test_every_failure_never_synthesizes(self, env):
        for setup in (
            lambda: setattr(env, "course_data", None),
            lambda: setattr(env, "plate", _plate(status="dismissed")),
            lambda: setattr(env, "plate", _plate(document_id=OTHER_DOC_ID)),
            lambda: setattr(env, "cached", None),
        ):
            setup()
            _expect_learner_404(route.get_course_plate_audio, COURSE_ID, PLATE_ID)
            assert env.tts_calls == 0 and env.generate_calls == 0
            env.__init__(env.monkeypatch)


# ---------------------------------------------------------------------------
# 学習者 — document 直付け
# ---------------------------------------------------------------------------


class TestLearnerDocumentRoute:
    def test_happy_path(self, env):
        env.access = _access(view=True)
        got = route.get_document_plate_audio(DOC_ID, PLATE_ID, current_user=LEARNER)
        assert got["plate_id"] == PLATE_ID and got["audio_base64"] == "QUJD"

    def test_cannot_view_is_404(self, env):
        env.access = _access(view=False)
        _expect_learner_404(route.get_document_plate_audio, DOC_ID, PLATE_ID)

    def test_unknown_document_is_404(self, env):
        env.access = DocumentAccess(document_id=None)
        _expect_learner_404(route.get_document_plate_audio, DOC_ID, PLATE_ID)

    def test_not_approved_is_404(self, env):
        env.plate = _plate(status="candidate")
        _expect_learner_404(route.get_document_plate_audio, DOC_ID, PLATE_ID)

    def test_plate_of_another_document_is_404(self, env):
        # 閲覧できる document A の URL で、別の document B の図の音声を取れない。
        env.plate = _plate(document_id=OTHER_DOC_ID)
        _expect_learner_404(route.get_document_plate_audio, DOC_ID, PLATE_ID)

    def test_no_audio_is_404(self, env):
        env.cached = None
        _expect_learner_404(route.get_document_plate_audio, DOC_ID, PLATE_ID)

    def test_material_id_ref_resolves_to_uuid(self, env):
        env.access = _access(view=True, document_id=DOC_ID.upper())
        got = route.get_document_plate_audio("paper.pdf", PLATE_ID, current_user=LEARNER)
        assert got["plate_id"] == PLATE_ID
        assert env.tts_calls == 0


# ---------------------------------------------------------------------------
# 教員
# ---------------------------------------------------------------------------


class TestTeacherGenerate:
    def test_unapproved_is_422(self, env):
        env.plate = _plate(status="candidate")
        with pytest.raises(HTTPException) as exc:
            route.generate_plate_audio(PLATE_ID, current_user=TEACHER)
        assert exc.value.status_code == 422
        assert exc.value.detail == "承認済みの図だけ音声を作れます。"
        assert env.generate_calls == 0

    def test_no_edit_permission_is_404(self, env):
        env.access = _access(view=True, edit=False)
        env.plate = _plate(status="candidate")  # 権限が先: 状態は漏らさない
        with pytest.raises(HTTPException) as exc:
            route.generate_plate_audio(PLATE_ID, current_user=TEACHER)
        assert exc.value.status_code == 404
        assert env.generate_calls == 0

    def test_missing_plate_is_404(self, env):
        env.plate = None
        with pytest.raises(HTTPException) as exc:
            route.generate_plate_audio(PLATE_ID, current_user=TEACHER)
        assert exc.value.status_code == 404

    def test_existing_audio_skips_synthesis_and_quota(self, env, monkeypatch):
        class _Gate:
            calls = 0

            def check_and_count(self, **k):
                _Gate.calls += 1
                return True

        monkeypatch.setattr(route, "_audio_cost_gate", _Gate())
        got = route.generate_plate_audio(PLATE_ID, current_user=TEACHER)
        assert got == {"plate_id": PLATE_ID, "generated": False, "has_audio": True, "notice": None}
        assert env.generate_calls == 0 and _Gate.calls == 0 and env.audit == []

    def test_generates_commits_and_audits(self, env):
        env.cached = None
        got = route.generate_plate_audio(PLATE_ID, current_user=TEACHER)
        assert got["generated"] is True and got["has_audio"] is True
        assert env.generate_calls == 1 and env.session.committed == 1
        (args, _kw), = env.audit
        assert args[0] == "element_explanation"
        assert args[5]["action"] == "visual_plate.audio_generate"

    def test_quota_429_has_no_digits(self, env, monkeypatch):
        env.cached = None

        class _Full:
            def check_and_count(self, **k):
                return False

        monkeypatch.setattr(route, "_audio_cost_gate", _Full())
        with pytest.raises(HTTPException) as exc:
            route.generate_plate_audio(PLATE_ID, current_user=TEACHER)
        assert exc.value.status_code == 429
        assert not re.search(r"[0-9０-９]", exc.value.detail)
        assert env.generate_calls == 0

    def test_tts_fatal_is_502(self, env, monkeypatch):
        env.cached = None

        def boom(session, row, *, user_id, voice=None):
            raise tts.TtsFatalError("no key")

        monkeypatch.setattr(route.plate_audio, "generate_and_store", boom)
        with pytest.raises(HTTPException) as exc:
            route.generate_plate_audio(PLATE_ID, current_user=TEACHER)
        assert exc.value.status_code == 502
        assert env.session.committed == 0 and env.session.rolled_back == 1

    def test_not_generated_is_not_audited(self, env, monkeypatch):
        env.cached = None
        monkeypatch.setattr(
            route.plate_audio, "generate_and_store",
            lambda s, r, *, user_id, voice=None: {"generated": False, "notice": "音声を作れませんでした。"},
        )
        got = route.generate_plate_audio(PLATE_ID, current_user=TEACHER)
        assert got["generated"] is False and got["has_audio"] is False and got["notice"]
        assert env.audit == []


class TestTeacherPreview:
    def test_candidate_with_audio_is_served(self, env):
        env.plate = _plate(status="candidate")
        env.access = _access(view=True, edit=False)
        got = route.preview_plate_audio(PLATE_ID, current_user=TEACHER)
        assert got["audio_base64"] == "QUJD"
        assert env.tts_calls == 0

    def test_no_view_is_404(self, env):
        env.access = _access(view=False)
        with pytest.raises(HTTPException) as exc:
            route.preview_plate_audio(PLATE_ID, current_user=TEACHER)
        assert exc.value.status_code == 404

    def test_no_audio_is_404(self, env):
        env.cached = None
        with pytest.raises(HTTPException) as exc:
            route.preview_plate_audio(PLATE_ID, current_user=TEACHER)
        assert exc.value.status_code == 404


# ---------------------------------------------------------------------------
# ソース検査
# ---------------------------------------------------------------------------


def _function_sources() -> dict[str, str]:
    src = ROUTE_SRC_PATH.read_text(encoding="utf-8")
    tree = ast.parse(src)
    return {
        node.name: ast.get_source_segment(src, node)
        for node in tree.body
        if isinstance(node, ast.FunctionDef)
    }


class TestRouteSourceGuardrails:
    LEARNER_FUNCS = ("get_course_plate_audio", "get_document_plate_audio", "_approved_plate_cached_audio")

    def test_learner_functions_never_synthesize(self):
        fns = _function_sources()
        for name in self.LEARNER_FUNCS:
            body = fns[name]
            for forbidden in ("generate_tts_audio", "generate_and_store", "consume_daily_quota"):
                assert forbidden not in body, (name, forbidden)

    def test_no_delete_routes(self):
        src = ROUTE_SRC_PATH.read_text(encoding="utf-8")
        assert ".delete(" not in src
        assert "DELETE FROM" not in src.upper()

    def test_learning_router_is_display_route(self):
        from display_route import LearnerDisplayRoute

        assert route.learning_router.route_class is LearnerDisplayRoute
        paths = {r.path for r in route.learning_router.routes}
        assert paths == {
            "/api/learning/courses/{course_id}/visual-plates/{plate_id}/audio",
            "/api/learning/documents/{ref}/visual-plates/{plate_id}/audio",
        }
        for r in route.learning_router.routes:
            assert r.response_model is route.PlateAudioResponse

    def test_generate_order_permission_status_quota(self):
        body = _function_sources()["generate_plate_audio"]
        i_perm = body.index("resolve_document_access")
        i_status = body.index("STATUS_APPROVED")
        i_cached = body.index("get_cached_audio")
        i_quota = body.index("consume_daily_quota")
        i_gen = body.index("generate_and_store")
        assert i_perm < i_status < i_cached < i_quota < i_gen

    def test_core_audio_module_used_by_attribute(self):
        # 担当 A の store を属性で呼ぶ（差し替え・スタブでも import が通る）。
        assert route.plate_audio is plate_audio
