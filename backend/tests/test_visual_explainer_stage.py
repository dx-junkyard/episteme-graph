"""論文の図解 — 解析パイプライン末尾のステージ ``visual_explainer``（設計書 §21.4）。

確かめること:
- ステージは末尾（completed の直前）にあり、LLM を呼ぶと宣言し、M層のステージ別選択の対象ではない。
- 生成は教員の「図解を作る」と同じ ``build_and_store_plates`` を通り、**今回の run の解析結果**を素材に渡す。
- 教員が承認した図のある教材・設定で切ったときは AI を呼ばず、理由を残す。
- 失敗しても run を止めない。
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

BACKEND = Path(__file__).resolve().parents[1]
for _p in (str(BACKEND), str(BACKEND.parent / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.document_pipeline import orchestrator as orch  # noqa: E402
from core.visual_explainer import builder, store  # noqa: E402

STAGE = "visual_explainer"


class _Session:
    def close(self):
        pass


def _ctx(artifacts=None):
    return SimpleNamespace(
        document_id="doc-1", material_id="m-1", all_artifacts=lambda: artifacts if artifacts is not None else {}
    )


def _settings(enabled=True):
    return SimpleNamespace(visual_explainer_pipeline_enabled=enabled)


class TestRegistration:
    def test_stage_is_last_before_completed(self):
        assert orch.PIPELINE_STAGES[-1] == "completed"
        assert orch.PIPELINE_STAGES[-2] == STAGE
        named = [s.name for s in orch._PIPELINE_STEPS if s.name]
        assert named[-1] == STAGE

    def test_stage_declares_llm_without_model_policy(self):
        step = next(s for s in orch._PIPELINE_STEPS if s.name == STAGE)
        assert step.llm_kind == orch.LLM_KIND_TEXT
        assert step.model_policy is False
        assert STAGE in orch.LLM_CALLING_STAGE_NAMES and STAGE not in orch.LLM_STAGE_NAMES

    def test_stage_has_labels(self):
        from api.routes.lecture_studio.pipeline import DOCUMENT_PIPELINE_STAGE_LABELS
        from core.coverage_facts import EXTRA_STAGE_LABELS as STAGE_LABELS

        assert DOCUMENT_PIPELINE_STAGE_LABELS[STAGE] == STAGE_LABELS[STAGE]


class TestBody:
    def _patch(self, monkeypatch, *, approved=(), enabled=True, outcome=None, raises=None):
        calls = []
        monkeypatch.setattr("core.config.get_settings", lambda: _settings(enabled))
        monkeypatch.setattr("core.postgres.get_session", lambda: _Session())
        monkeypatch.setattr(store, "approved_plates_for_document", lambda session, doc: list(approved))

        def fake_build(document_id, **kwargs):
            calls.append({"document_id": document_id, **kwargs})
            if raises:
                raise raises
            return outcome or {"status": "saved", "saved_ids": ["a", "b"], "notice": "ok", "verification_ran": True}

        monkeypatch.setattr(builder, "build_and_store_plates", fake_build)
        return calls

    def test_builds_with_current_run_artifacts(self, monkeypatch):
        calls = self._patch(monkeypatch)
        artifacts = {"paper_skeleton": {"x": 1}}
        payload = orch._build_visual_explainer(_ctx(artifacts))
        assert calls and calls[0]["document_id"] == "doc-1"
        assert calls[0]["artifacts"] is artifacts
        assert payload == {
            "status": "completed", "result": "saved", "notice": "ok", "verification_ran": True, "plates_saved": 2,
        }

    def test_skips_when_teacher_approved_plates_exist(self, monkeypatch):
        calls = self._patch(monkeypatch, approved=[{"id": "p"}])
        payload = orch._build_visual_explainer(_ctx())
        assert calls == []
        assert payload["skipped_reason"] == orch.VISUAL_EXPLAINER_SKIP_APPROVED and payload["llm_calls"] == 0

    def test_skips_when_disabled_by_setting(self, monkeypatch):
        calls = self._patch(monkeypatch, enabled=False)
        payload = orch._build_visual_explainer(_ctx())
        assert calls == []
        assert payload["skipped_reason"] == orch.VISUAL_EXPLAINER_SKIP_DISABLED

    def test_failure_is_non_fatal(self, monkeypatch):
        self._patch(monkeypatch, raises=RuntimeError("boom"))
        payload = orch._build_visual_explainer(_ctx())
        assert payload["status"] == "completed" and "boom" in payload["error"]
