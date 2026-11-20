"""論文の図解（PV層）— 動画の保存・状態・裏ジョブ（``video.py``）と描画クライアント（``render_client.py``）。

正本: ``docs/features/paper_visual_explainer_design.md`` §17.4〜§17.6。
固定すること: 状態遷移・15 分の中断・stale・ハッシュ一致時だけ配信・作成中は begin_render が書かない・
裏ジョブはどこで失敗しても failed と事実文・作っている間に図が変わったら failed・
``DELETE FROM`` を書かない・描画クライアントは例外を外に出さない。
DB・音声合成・LLM・描画コンテナは呼ばない（すべてフェイク）。
"""

from __future__ import annotations

import base64
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.visual_explainer import render_client, store, video  # noqa: E402

DOC = "550e8400-e29b-41d4-a716-446655440601"
P1 = "550e8400-e29b-41d4-a716-446655440611"
P2 = "550e8400-e29b-41d4-a716-446655440612"


def _plate(pid, order, narration="この図は導出の流れを示します。次に結果を述べます。"):
    return {
        "id": pid,
        "document_id": DOC,
        "status": "approved",
        "role": "visual_plate",
        "body": "説明",
        "created_at": "2026-11-18",
        "evidence": {
            "plate_type": "glance",
            "order": order,
            "title": f"題{order}",
            "narration": narration,
            "language": "ja",
            "spec": {"question": "問い", "approach": "方法", "finding": "結果"},
        },
    }


class _Result:
    def __init__(self, row=None, rowcount=0):
        self._row = row
        self.rowcount = rowcount

    def fetchone(self):
        return self._row


class FakeVideoSession:
    """``document_plate_videos`` を 1 行だけ持つ偽のセッション（SQL の語で振り分ける）。"""

    def __init__(self):
        self.row: dict | None = None
        self.expired = False
        self.sql: list[str] = []
        self.commits = 0
        self.rollbacks = 0
        self.closed = 0

    def _norm(self, stmt):
        return " ".join(str(getattr(stmt, "text", stmt)).split())

    def execute(self, stmt, params=None):
        sql = self._norm(stmt)
        params = params or {}
        self.sql.append(sql)
        r = self.row
        if sql.startswith("SELECT title"):
            return _Result(("論文の題", "x.pdf"))
        if sql.startswith("SELECT status, content_hash"):
            if not r:
                return _Result(None)
            return _Result((r["status"], r["content_hash"], r["degraded"], r["notice"],
                            r["video_data"] is not None, self.expired))
        if sql.startswith("SELECT video_data, content_hash"):
            ok = r and r["status"] == "ready" and r["content_hash"] == params["hash"]
            return _Result((r["video_data"], r["content_hash"]) if ok else None)
        if sql.startswith("SELECT content_hash"):
            ok = r and r["status"] == "ready" and r["video_data"] is not None and r["content_hash"] == params["hash"]
            return _Result((r["content_hash"],) if ok else None)
        if sql.startswith("SELECT video_data"):
            ok = r and r["status"] == "ready"
            return _Result((r["video_data"],) if ok else None)
        if sql.startswith("INSERT INTO document_plate_videos"):
            if r and r["status"] == "rendering" and not self.expired:
                return _Result(None)
            self.expired = False
            self.row = {
                "status": "rendering", "content_hash": params["hash"], "language": params["language"],
                "degraded": False, "notice": "", "video_data": None, "direction": {},
                "created_by": params["created_by"], "started_at": "T1",
            }
            return _Result(("T1",))
        if sql.startswith("UPDATE document_plate_videos"):
            if not r or r["status"] != "rendering":
                return _Result(rowcount=0)
            if "started_at" in params and params["started_at"] != r["started_at"]:
                return _Result(rowcount=0)
            if "status = 'ready'" in sql:
                r.update(status="ready", content_hash=params["hash"], video_data=params["video"],
                         degraded=params["degraded"], notice=params["notice"], direction=params["direction"])
            else:
                r.update(status="failed", notice=params["notice"], video_data=None, direction=params["direction"])
            return _Result(rowcount=1)
        raise AssertionError(f"unexpected SQL: {sql}")

    def commit(self):
        self.commits += 1

    def rollback(self):
        self.rollbacks += 1

    def close(self):
        self.closed += 1


class TestContentHash:
    def test_depends_on_ids_narration_and_order(self):
        rows = [_plate(P1, 0), _plate(P2, 1)]
        h = video.content_hash(rows)
        assert h and h == video.content_hash(list(reversed(rows)))
        assert h != video.content_hash([_plate(P1, 0, narration="別の原稿です。"), _plate(P2, 1)])
        assert h != video.content_hash([_plate(P1, 1), _plate(P2, 0)])
        assert h != video.content_hash([_plate(P1, 0)])
        assert video.content_hash([]) == ""


class TestStateMachine:
    def test_none_without_row(self):
        s = FakeVideoSession()
        state = video.read_state(s, DOC, [_plate(P1, 0)])
        assert state == {"status": "none", "stale": False, "degraded": False, "notice": "", "has_video": False}

    def test_begin_ready_and_serve(self):
        s = FakeVideoSession()
        rows = [_plate(P1, 0)]
        h = video.content_hash(rows)
        started = video.begin_render(s, DOC, content_hash=h, language="ja", created_by="t")
        assert started == "T1"
        assert video.read_state(s, DOC, rows)["status"] == "rendering"
        assert video.get_ready_video(s, DOC, rows) is None
        assert video.mark_ready(s, DOC, content_hash=h, direction={"version": 1}, video_bytes=b"MP4",
                                duration_ms=1000, degraded=False, started_at=started)
        state = video.read_state(s, DOC, rows)
        assert state["status"] == "ready" and state["has_video"] and not state["stale"]
        assert video.get_ready_video(s, DOC, rows) == b"MP4"
        assert video.has_ready_video(s, DOC, rows) is True
        assert video.get_video_for_teacher(s, DOC) == b"MP4"

    def test_begin_is_refused_while_rendering(self):
        s = FakeVideoSession()
        assert video.begin_render(s, DOC, content_hash="h", language="ja", created_by="t") is not None
        assert video.begin_render(s, DOC, content_hash="h", language="ja", created_by="t") is None

    def test_rendering_over_15_minutes_reads_as_interrupted_and_can_restart(self):
        s = FakeVideoSession()
        video.begin_render(s, DOC, content_hash="h", language="ja", created_by="t")
        s.expired = True
        state = video.read_state(s, DOC, [_plate(P1, 0)])
        assert state["status"] == "failed" and state["notice"] == video.NOTICE_INTERRUPTED
        assert video.begin_render(s, DOC, content_hash="h", language="ja", created_by="t") is not None

    def test_changed_plates_are_stale_and_not_served(self):
        s = FakeVideoSession()
        rows = [_plate(P1, 0)]
        h = video.content_hash(rows)
        video.begin_render(s, DOC, content_hash=h, language="ja", created_by="t")
        video.mark_ready(s, DOC, content_hash=h, direction={}, video_bytes=b"MP4", duration_ms=1, degraded=False)
        changed = [_plate(P1, 0), _plate(P2, 1)]
        state = video.read_state(s, DOC, changed)
        assert state["status"] == "ready" and state["stale"] is True
        assert video.get_ready_video(s, DOC, changed) is None
        assert video.has_ready_video(s, DOC, changed) is False
        assert video.get_ready_video(s, DOC, []) is None
        # 教員の試写は stale でも返す
        assert video.get_video_for_teacher(s, DOC) == b"MP4"

    def test_failed_keeps_notice(self):
        s = FakeVideoSession()
        video.begin_render(s, DOC, content_hash="h", language="ja", created_by="t")
        assert video.mark_failed(s, DOC, notice=video.NOTICE_RENDER_FAILED)
        state = video.read_state(s, DOC, [_plate(P1, 0)])
        assert state["status"] == "failed" and state["notice"] == video.NOTICE_RENDER_FAILED
        assert video.get_video_for_teacher(s, DOC) is None

    def test_mark_does_not_touch_another_render(self):
        s = FakeVideoSession()
        video.begin_render(s, DOC, content_hash="h", language="ja", created_by="t")
        assert not video.mark_ready(s, DOC, content_hash="h", direction={}, video_bytes=b"x",
                                    duration_ms=1, degraded=False, started_at="OLD")
        assert s.row["status"] == "rendering"


class _JobEnv:
    def __init__(self, monkeypatch):
        self.session = FakeVideoSession()
        self.rows = [_plate(P1, 0), _plate(P2, 1)]
        self.rows_after = None
        self.cached = {P1: True, P2: False}
        self.generated: list[str] = []
        self.generate_ok = True
        self.render_result = {"ok": True, "video_bytes": b"MP4", "duration_ms": 9000, "error": ""}
        self.render_payloads: list[dict] = []
        self.direction_degraded = False
        self.read_count = 0
        from core.visual_explainer import audio, direction

        def approved(session, doc):
            self.read_count += 1
            if self.read_count > 1 and self.rows_after is not None:
                return self.rows_after
            return self.rows

        def cached(session, row, voice=None):
            pid = row["id"]
            return {"audio_base64": "QUJD", "duration_ms": 1} if self.cached.get(pid) else None

        def generate(session, row, *, user_id, voice=None):
            self.generated.append(row["id"])
            if self.generate_ok:
                self.cached[row["id"]] = True
                return {"generated": True, "has_audio": True}
            return {"generated": False, "notice": "x"}

        def build(rows, *, user_id, document_id, model=None, structured_fn=None):
            d = direction.empty_direction(rows)
            return d, self.direction_degraded

        class _Client:
            configured = True

            def render(inner, payload):
                self.render_payloads.append(payload)
                return self.render_result

        monkeypatch.setattr("core.postgres.get_session", lambda: self.session)
        monkeypatch.setattr(store, "approved_plates_for_document", approved)
        monkeypatch.setattr(audio, "get_cached_audio", cached)
        monkeypatch.setattr(audio, "generate_and_store", generate)
        monkeypatch.setattr(direction, "build_direction", build)
        monkeypatch.setattr(render_client, "render_client_from_settings", lambda *a, **k: _Client())
        self.started = video.begin_render(
            self.session, DOC, content_hash=video.content_hash(self.rows), language="ja", created_by="t"
        )

    def run(self):
        video.run_video_job(DOC, user_id="t", started_at=self.started)


@pytest.fixture
def job(monkeypatch):
    return _JobEnv(monkeypatch)


class TestRunVideoJob:
    def test_success(self, job):
        job.run()
        assert job.session.row["status"] == "ready"
        assert job.session.row["video_data"] == b"MP4"
        assert job.generated == [P2]  # 音声が既に在る図は作らない
        payload = job.render_payloads[0]
        assert payload["title"] == "論文の題" and payload["language"] == "ja"
        assert payload["width"] == 1280 and payload["height"] == 720
        assert [p["plate"]["plate_id"] for p in payload["plates"]] == [P1, P2]
        assert all(p["audio_base64"] == "QUJD" for p in payload["plates"])
        assert all(p["beats"] for p in payload["plates"])
        assert "review_findings" not in repr(payload)
        assert job.session.closed == 1

    def test_degraded_direction_is_recorded(self, job):
        job.direction_degraded = True
        job.run()
        assert job.session.row["status"] == "ready"
        assert job.session.row["degraded"] is True
        assert job.session.row["notice"] == video.NOTICE_DEGRADED

    def test_render_failure(self, job):
        job.render_result = {"ok": False, "video_bytes": None, "duration_ms": 0, "error": "boom"}
        job.run()
        assert job.session.row["status"] == "failed"
        assert job.session.row["notice"] == video.NOTICE_RENDER_FAILED

    def test_renderer_unreachable_notice(self, job):
        job.render_result = {"ok": False, "video_bytes": None, "duration_ms": 0, "error": "unreachable: x"}
        job.run()
        assert job.session.row["notice"] == video.NOTICE_RENDERER_UNREACHABLE

    def test_audio_failure(self, job):
        job.generate_ok = False
        job.run()
        assert job.session.row["status"] == "failed"
        assert job.session.row["notice"] == video.NOTICE_AUDIO_FAILED
        assert job.render_payloads == []

    def test_plates_changed_during_render(self, job):
        job.rows_after = [_plate(P1, 0)]
        job.run()
        assert job.session.row["status"] == "failed"
        assert job.session.row["notice"] == video.NOTICE_CHANGED_DURING

    def test_no_plates(self, job):
        job.rows = []
        job.run()
        assert job.session.row["status"] == "failed"
        assert job.session.row["notice"] == video.NOTICE_NO_PLATES

    def test_unexpected_exception_is_failed_not_raised(self, job, monkeypatch):
        from core.visual_explainer import direction

        def boom(*a, **k):
            raise RuntimeError("boom")

        monkeypatch.setattr(direction, "build_direction", boom)
        job.run()  # 例外を外に出さない
        assert job.session.row["status"] == "failed"
        assert job.session.row["notice"] == video.NOTICE_FAILED


class TestRenderClient:
    def test_not_configured(self):
        out = render_client.RenderClient("", timeout_s=10).render({})
        assert out["ok"] is False and out["error"] == render_client.ERROR_NOT_CONFIGURED

    def test_success_decodes_video(self):
        sent = []

        def transport(payload):
            sent.append(payload)
            return {"ok": True, "video_base64": base64.b64encode(b"MP4").decode(), "duration_ms": 1234}

        client = render_client.RenderClient("http://r/", timeout_s=10, transport=transport)
        assert client.configured and client.base_url == "http://r"
        out = client.render({"title": "t"})
        assert out == {"ok": True, "video_bytes": b"MP4", "duration_ms": 1234, "error": ""}
        assert sent == [{"title": "t"}]

    @pytest.mark.parametrize(
        "response",
        [
            {"ok": False, "error": "bad"},
            {"ok": True},
            {"ok": True, "video_base64": "!!!notbase64"},
            "not a dict",
        ],
    )
    def test_bad_responses_fail(self, response):
        out = render_client.RenderClient("http://r", timeout_s=10, transport=lambda p: response).render({})
        assert out["ok"] is False and out["video_bytes"] is None and out["error"]

    def test_exceptions_do_not_escape(self):
        def unreachable(payload):
            raise render_client.RenderUnreachable("refused")

        def broken(payload):
            raise RuntimeError("HTTP 500")

        out = render_client.RenderClient("http://r", timeout_s=10, transport=unreachable).render({})
        assert out["ok"] is False and out["error"].startswith(render_client.ERROR_UNREACHABLE)
        out = render_client.RenderClient("http://r", timeout_s=10, transport=broken).render({})
        assert out["ok"] is False and "500" in out["error"]

    def test_from_settings(self):
        class S:
            video_renderer_url = "http://video-renderer:8000"
            visual_explainer_video_timeout_seconds = 120

        client = render_client.render_client_from_settings(S())
        assert client.configured and client.timeout_s == 120


class TestSourceGuardrails:
    @pytest.mark.parametrize("name", ["video.py", "render_client.py", "direction.py"])
    def test_no_delete(self, name):
        src = (BACKEND / "core" / "visual_explainer" / name).read_text(encoding="utf-8")
        assert "DELETE FROM" not in src.upper()

    def test_statuses_match_migration_and_labels(self):
        from core.label_vocab import PLATE_VIDEO_STATUS_LABELS

        sql = (BACKEND / "db" / "100_paper_visual_explainer_video.sql").read_text(encoding="utf-8")
        for status in video.VIDEO_STATUSES:
            assert f"'{status}'" in sql
        assert set(PLATE_VIDEO_STATUS_LABELS) == set(video.VIDEO_STATUSES) | {video.STATUS_NONE}
