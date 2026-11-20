"""論文の図解（PV層）— 教員向け API（``routes/visual_explainer.py``）と、既存の説明レビュー API
（``routes/element_explanations.py``）の図の行での振る舞い。

正本: ``docs/features/paper_visual_explainer_design.md`` §8・§10.1・§11。実 DB・LLM に触らない。
"""

from __future__ import annotations

import re
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from fastapi.testclient import TestClient  # noqa: F401
    _HAS_FASTAPI = True
except Exception:  # pragma: no cover
    _HAS_FASTAPI = False

pytestmark = pytest.mark.skipif(not _HAS_FASTAPI, reason="FastAPI 未導入")

from core.visual_explainer import schema as _pv_schema  # noqa: E402
from tests.test_visual_explainer_store import (  # noqa: E402
    DOC,
    FP,
    FakePlateSession,
    save_fixture,
)

_UID = "44444444-4444-4444-4444-444444444444"


def _headers(role: str = "TEACHER", sub: str = _UID):
    import jwt

    payload = {"sub": sub, "role": role, "username": "u1", "email": "u1@test.com"}
    return {"Authorization": "Bearer " + jwt.encode(payload, "test-secret-key", algorithm="HS256")}


@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from api.main import app

    return TestClient(app)


@pytest.fixture
def env(monkeypatch):
    """図解ルートの DB・権限・素材・監査・上限を差し替える。"""
    from fastapi import HTTPException

    import routes.visual_explainer as ve
    from core.llm_worker.cost_gate import CostGate

    session = FakePlateSession()
    state = SimpleNamespace(
        session=session,
        viewable={DOC},
        editable={DOC},
        events=[],
        material={"has_material": True, "fingerprint": FP},
        limit=5,
        builder_calls=[],
        builder_result=None,
    )

    def _gate(allowed):
        def _ensure(doc, user):
            if doc not in allowed:
                raise HTTPException(status_code=404, detail="Document not found")
            return [{"document_id": DOC}]
        return _ensure

    monkeypatch.setattr(ve, "_ensure_document_viewable", _gate(state.viewable))
    monkeypatch.setattr(ve, "_ensure_document_editable", _gate(state.editable))
    monkeypatch.setattr(ve, "get_session", lambda: session)
    monkeypatch.setattr(ve.store, "document_material_state", lambda doc: dict(state.material))
    monkeypatch.setattr(
        ve, "record_review_event",
        lambda et, eid, old, new, uid, meta: state.events.append(
            {"entity_type": et, "entity_id": eid, "old": old, "new": new, "metadata": meta}
        ),
    )
    monkeypatch.setattr(ve, "_visual_explainer_cost_gate", CostGate())
    monkeypatch.setattr(
        ve, "get_settings",
        lambda: SimpleNamespace(visual_explainer_max_calls_per_day=state.limit),
    )

    def _fake_build(document_id, *, user_id, use_findings=False, model=None):
        state.builder_calls.append(
            {"document_id": document_id, "user_id": user_id, "use_findings": use_findings, "model": model}
        )
        if state.builder_result is not None:
            return state.builder_result
        ids = save_fixture(session)
        return {"status": "saved", "saved_ids": ids,
                "dropped": [{"title": "落とした図", "reason": "数値が素材に見当たりません"}],
                "notice": "", "verification_ran": True}

    from core.visual_explainer import builder

    monkeypatch.setattr(builder, "build_and_store_plates", _fake_build)
    return state


# ---------------------------------------------------------------------------
# GET
# ---------------------------------------------------------------------------


class TestGet:
    def test_lists_candidates_approved_dismissed_in_order(self, client, env):
        ids = save_fixture(env.session)
        env.session.rows[0]["status"] = "approved"
        env.session.rows[1]["status"] = "dismissed"
        env.session.add(role="visual_plate", status="superseded",
                        evidence={"order": 0, "title": "古い"})
        env.session.add(role="discussion_seed", status="approved", body="問い？")

        r = client.get(f"/api/admin/documents/{DOC}/visual-explainer", headers=_headers())
        assert r.status_code == 200
        body = r.json()
        assert body["has_material"] is True and "notice" not in body
        assert [p["plate_id"] for p in body["plates"]] == ids
        assert [p["status"] for p in body["plates"]][:3] == ["approved", "dismissed", "candidate"]
        assert all(p["stale"] is False for p in body["plates"])
        # 音声の担当（未実装・例外）は「音声なし」に倒れる
        assert all(p["has_audio"] is False for p in body["plates"])
        assert "plate_spec" in body["plates"][0]
        assert "source_fingerprint" not in r.text and "confidence" not in r.text

    def test_stale_and_no_material(self, client, env):
        save_fixture(env.session)
        env.material = {"has_material": False, "fingerprint": "0" * 64}
        r = client.get(f"/api/admin/documents/{DOC}/visual-explainer", headers=_headers())
        body = r.json()
        assert body["has_material"] is False and body["notice"]
        assert all(p["stale"] is True for p in body["plates"])
        assert body["plates"][0]["stale_notice"] == "この図は前の解析結果から作られています"

    def test_no_fingerprint_means_no_stale(self, client, env):
        save_fixture(env.session)
        env.material = {"has_material": True, "fingerprint": None}
        r = client.get(f"/api/admin/documents/{DOC}/visual-explainer", headers=_headers())
        assert all(p["stale"] is False for p in r.json()["plates"])

    def test_audio_flags_are_used_when_available(self, client, env, monkeypatch):
        ids = save_fixture(env.session)
        from core.visual_explainer import audio

        monkeypatch.setattr(audio, "audio_flags", lambda session, rows, **kw: {ids[2]: True})
        r = client.get(f"/api/admin/documents/{DOC}/visual-explainer", headers=_headers())
        flags = [p["has_audio"] for p in r.json()["plates"]]
        assert flags == [False, False, True, False, False, False]

    def test_can_edit_true_for_editor(self, client, env):
        r = client.get(f"/api/admin/documents/{DOC}/visual-explainer", headers=_headers())
        assert r.json()["can_edit"] is True

    def test_can_edit_false_for_view_only(self, client, env):
        env.editable.clear()
        r = client.get(f"/api/admin/documents/{DOC}/visual-explainer", headers=_headers())
        assert r.status_code == 200
        assert r.json()["can_edit"] is False

    def test_can_edit_false_when_unresolvable(self, client, env, monkeypatch):
        import routes.visual_explainer as ve

        def _boom(doc, user):
            raise RuntimeError("db down")

        monkeypatch.setattr(ve, "_ensure_document_editable", _boom)
        r = client.get(f"/api/admin/documents/{DOC}/visual-explainer", headers=_headers())
        assert r.status_code == 200 and r.json()["can_edit"] is False

    def test_can_edit_asks_the_same_gate_as_the_write_routes(self, client, env, monkeypatch):
        """ボタンの有効・無効は、書き込みのルートが通すのと同じゲートで決める。

        別の判定を書くと「押せないのに API は通る」食い違いが出る（コース経由の編集など）。
        """
        import inspect

        import routes.visual_explainer as ve

        calls = []

        def _spy(doc, user):
            calls.append((doc, user.get("role")))
            return [{"document_id": DOC}]

        monkeypatch.setattr(ve, "_ensure_document_editable", _spy)
        r = client.get(f"/api/admin/documents/{DOC}/visual-explainer", headers=_headers())
        assert r.json()["can_edit"] is True
        assert calls and calls[0][0] == DOC
        source = inspect.getsource(ve._can_edit)
        assert "_ensure_document_editable(" in source
        assert "resolve_document_access" not in source

    def test_not_viewable_is_404(self, client, env):
        env.viewable.clear()
        r = client.get(f"/api/admin/documents/{DOC}/visual-explainer", headers=_headers())
        assert r.status_code == 404

    def test_students_are_rejected(self, client, env):
        r = client.get(f"/api/admin/documents/{DOC}/visual-explainer", headers=_headers("STUDENT"))
        assert r.status_code in (401, 403)


# ---------------------------------------------------------------------------
# POST propose
# ---------------------------------------------------------------------------


class TestPropose:
    def test_saved_returns_plates_and_dropped_and_audits(self, client, env):
        r = client.post(f"/api/admin/documents/{DOC}/visual-explainer/propose",
                        headers=_headers(), json={"use_findings": True})
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "saved"
        assert len(body["plates"]) == 6
        assert body["dropped"] == [{"title": "落とした図", "reason": "数値が素材に見当たりません"}]
        assert env.builder_calls[0]["use_findings"] is True
        assert env.builder_calls[0]["user_id"] == _UID
        event = env.events[-1]
        assert event["metadata"]["action"] == "visual_plate.propose"
        assert "confidence" not in repr(event)

    def test_skipped_is_422_with_notice(self, client, env):
        env.builder_result = {"status": "skipped", "saved_ids": [], "dropped": [],
                              "notice": "この論文には素材がありません。", "verification_ran": False}
        r = client.post(f"/api/admin/documents/{DOC}/visual-explainer/propose", headers=_headers(), json={})
        assert r.status_code == 422
        assert r.json()["detail"] == "この論文には素材がありません。"

    def test_failed_is_200_degraded(self, client, env):
        env.builder_result = {"status": "failed", "saved_ids": [], "dropped": [],
                              "notice": "作れませんでした。", "verification_ran": False}
        r = client.post(f"/api/admin/documents/{DOC}/visual-explainer/propose", headers=_headers(), json={})
        assert r.status_code == 200
        assert r.json() == {"status": "failed", "notice": "作れませんでした。", "dropped": []}

    def test_failed_carries_dropped_titles_and_reasons(self, client, env):
        env.builder_result = {"status": "failed", "saved_ids": [],
                              "dropped": [{"title": "全部落ちた図", "reason": "素材に無い数値"}],
                              "notice": "作れませんでした。", "verification_ran": True}
        r = client.post(f"/api/admin/documents/{DOC}/visual-explainer/propose", headers=_headers(), json={})
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "failed"
        assert body["dropped"] == [{"title": "全部落ちた図", "reason": "素材に無い数値"}]

    def test_saved_reports_can_edit_true(self, client, env):
        r = client.post(f"/api/admin/documents/{DOC}/visual-explainer/propose", headers=_headers(), json={})
        assert r.json()["can_edit"] is True

    def test_builder_exception_is_degraded(self, client, env, monkeypatch):
        from core.visual_explainer import builder

        def _boom(*a, **k):
            raise NotImplementedError

        monkeypatch.setattr(builder, "build_and_store_plates", _boom)
        r = client.post(f"/api/admin/documents/{DOC}/visual-explainer/propose", headers=_headers(), json={})
        assert r.status_code == 200 and r.json()["status"] == "failed"

    def test_legacy_builder_shape_is_understood(self, client, env):
        env.builder_result = {"saved_ids": [], "dropped": [], "verification_ran": False,
                              "skipped_reason": "no_source_material", "facts": ["素材がありません。"]}
        r = client.post(f"/api/admin/documents/{DOC}/visual-explainer/propose", headers=_headers(), json={})
        assert r.status_code == 422 and r.json()["detail"] == "素材がありません。"

    def test_quota_429_without_numbers_and_not_consumed_by_rejections(self, client, env):
        env.limit = 1
        env.editable.clear()
        r = client.post(f"/api/admin/documents/{DOC}/visual-explainer/propose", headers=_headers(), json={})
        assert r.status_code == 404
        env.editable.add(DOC)
        ok = client.post(f"/api/admin/documents/{DOC}/visual-explainer/propose", headers=_headers(), json={})
        assert ok.status_code == 200
        over = client.post(f"/api/admin/documents/{DOC}/visual-explainer/propose", headers=_headers(), json={})
        assert over.status_code == 429
        assert not re.search(r"\d", over.json()["detail"])
        assert len(env.builder_calls) == 1

    def test_invalid_model_is_422_before_quota(self, client, env, monkeypatch):
        import routes.visual_explainer as ve

        monkeypatch.setattr(ve.llm_policy, "validate_model_for_scene", lambda scene, model: "bad model")
        env.limit = 1
        r = client.post(f"/api/admin/documents/{DOC}/visual-explainer/propose",
                        headers=_headers(), json={"model": "nope"})
        assert r.status_code == 422
        assert env.builder_calls == []
        monkeypatch.setattr(ve.llm_policy, "validate_model_for_scene", lambda scene, model: None)
        r2 = client.post(f"/api/admin/documents/{DOC}/visual-explainer/propose",
                         headers=_headers(), json={"model": "ok-model"})
        assert r2.status_code == 200
        assert env.builder_calls[-1]["model"] == "ok-model"

    def test_not_editable_is_404(self, client, env):
        env.editable.clear()
        r = client.post(f"/api/admin/documents/{DOC}/visual-explainer/propose", headers=_headers(), json={})
        assert r.status_code == 404
        assert env.builder_calls == []


# ---------------------------------------------------------------------------
# PATCH
# ---------------------------------------------------------------------------


class TestPatch:
    def test_edit_returns_new_id_and_supersedes(self, client, env):
        ids = save_fixture(env.session)
        r = client.patch(f"/api/admin/visual-plates/{ids[1]}", headers=_headers(),
                         json={"narration": "直した原稿です。"})
        assert r.status_code == 200
        body = r.json()
        assert body["superseded_id"] == ids[1]
        assert body["plate"]["plate_id"] != ids[1]
        assert body["plate"]["narration"] == "直した原稿です。"
        assert body["plate"]["has_audio"] is False
        assert env.session.committed >= 1
        old = next(r for r in env.session.rows if r["id"] == ids[1])
        assert old["status"] == "superseded"
        assert env.events[-1]["metadata"]["action"] == "visual_plate.edit"

    def test_empty_patch_is_422(self, client, env):
        ids = save_fixture(env.session)
        r = client.patch(f"/api/admin/visual-plates/{ids[0]}", headers=_headers(), json={})
        assert r.status_code == 422

    def test_too_long_narration_is_422(self, client, env):
        ids = save_fixture(env.session)
        r = client.patch(f"/api/admin/visual-plates/{ids[0]}", headers=_headers(),
                         json={"narration": "あ" * (_pv_schema.NARRATION_MAX_CHARS + 1)})
        assert r.status_code == 422

    def test_missing_role_mismatch_and_forbidden_are_404(self, client, env):
        ids = save_fixture(env.session)
        seed = env.session.add(role="discussion_seed")
        for target in (str(uuid.uuid4()), seed["id"], "not-a-uuid"):
            r = client.patch(f"/api/admin/visual-plates/{target}", headers=_headers(), json={"body": "x"})
            assert r.status_code == 404, target
        env.editable.clear()
        r = client.patch(f"/api/admin/visual-plates/{ids[0]}", headers=_headers(), json={"body": "x"})
        assert r.status_code == 404

    def test_dismissed_is_422(self, client, env):
        ids = save_fixture(env.session)
        next(r for r in env.session.rows if r["id"] == ids[0])["status"] = "dismissed"
        r = client.patch(f"/api/admin/visual-plates/{ids[0]}", headers=_headers(), json={"body": "x"})
        assert r.status_code == 422


class TestNoDeleteRoute:
    def test_router_has_no_delete(self):
        import routes.visual_explainer as ve

        for route in ve.router.routes:
            assert "DELETE" not in getattr(route, "methods", set()), route.path


# ---------------------------------------------------------------------------
# 既存の説明レビュー API の図の行での振る舞い
# ---------------------------------------------------------------------------


class TestExistingReviewApiOnPlates:
    def test_list_marks_plates_stale_with_the_same_fingerprint(self, client, monkeypatch):
        import routes.element_explanations as er

        session = FakePlateSession()
        save_fixture(session)
        session.add(role="discussion_seed", status="candidate",
                    evidence={"source_fingerprint": FP})
        monkeypatch.setattr(er, "_ensure_document_viewable", lambda doc, user: [{"document_id": DOC}])
        monkeypatch.setattr(er, "get_session", lambda: session)
        monkeypatch.setattr(er, "_current_source_fingerprint", lambda doc: "0" * 64)
        r = client.get(f"/api/admin/documents/{DOC}/element-explanations", headers=_headers())
        rows = r.json()["explanations"]
        plates = [x for x in rows if x["role"] == "visual_plate"]
        assert len(plates) == 6 and all(p["stale"] is True for p in plates)
        assert all(x["stale"] is True for x in rows if x["role"] == "discussion_seed")

    def test_bulk_approve_of_plates_records_the_plate_reopen_path(self, client, monkeypatch):
        import routes.element_explanations as er

        session = FakePlateSession()
        ids = save_fixture(session)
        events = []
        monkeypatch.setattr(er, "_ensure_document_editable", lambda doc, user: [{"document_id": DOC}])
        monkeypatch.setattr(er, "get_session", lambda: session)
        monkeypatch.setattr(er, "record_review_event",
                            lambda et, eid, old, new, uid, meta: events.append(meta))

        def _bulk(sess, doc, idlist, *, new_status, user_id):
            updated = []
            for row in session.rows:
                if row["id"] in idlist:
                    row["status"] = new_status
                    updated.append(dict(row))
            return {"updated": updated, "skipped": []}

        monkeypatch.setattr("core.element_explanations.bulk_transition", _bulk)
        r = client.post(f"/api/admin/documents/{DOC}/element-explanations/bulk-review",
                        headers=_headers(), json={"action": "approve", "explanation_ids": ids[:2]})
        assert r.status_code == 200
        ctx = r.json()["decision_context"]
        assert ctx["reopen"]["path"] == "PATCH /api/admin/visual-plates/{plate_id}"
        assert "edit" in ctx["alternatives_available"]
        assert all(e["decision_context"]["reopen"] == ctx["reopen"] for e in events)
