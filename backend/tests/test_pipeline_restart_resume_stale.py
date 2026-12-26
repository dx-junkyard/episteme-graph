"""作り直しの途中で止まった run の再開で、作り直しより前の後段の成果を再利用しない（IK-1446）。"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.document_pipeline import orchestrator as o

ORDER = {"document_structure": 0, "paper_skeleton": 1, "rhetorical_role": 2, "claim_qualification": 3,
         "thesis_reconstruction": 4}
T0 = datetime(2026, 12, 11, 19, 16, tzinfo=timezone.utc)
MARKER = {"start_stage": "document_structure", "started_at": T0.isoformat()}


def test_stages_made_before_the_restart_are_stale():
    times = {
        "document_structure": T0 + timedelta(minutes=1),
        "paper_skeleton": T0 + timedelta(minutes=2),
        "claim_qualification": T0 - timedelta(minutes=48),
        "thesis_reconstruction": T0 - timedelta(minutes=40),
    }
    assert o.stale_stages_after_restart(MARKER, times, ORDER) == ["claim_qualification", "thesis_reconstruction"]


def test_stages_before_the_restart_point_are_never_stale():
    marker = {"start_stage": "rhetorical_role", "started_at": T0.isoformat()}
    times = {"document_structure": T0 - timedelta(days=1), "paper_skeleton": T0 - timedelta(days=1),
             "claim_qualification": T0 - timedelta(hours=1)}
    assert o.stale_stages_after_restart(marker, times, ORDER) == ["claim_qualification"]


def test_no_marker_or_unreadable_marker_reuses_everything():
    times = {"claim_qualification": T0 - timedelta(hours=1)}
    assert o.stale_stages_after_restart(None, times, ORDER) == []
    assert o.stale_stages_after_restart({}, times, ORDER) == []
    assert o.stale_stages_after_restart({"start_stage": "unknown", "started_at": T0.isoformat()}, times, ORDER) == []
    assert o.stale_stages_after_restart({"start_stage": "paper_skeleton", "started_at": "not-a-time"}, times, ORDER) == []


def test_naive_times_are_read_as_utc():
    times = {"claim_qualification": (T0 - timedelta(minutes=5)).replace(tzinfo=None)}
    assert o.stale_stages_after_restart(MARKER, times, ORDER) == ["claim_qualification"]


def test_wiring_in_the_orchestrator():
    src = Path(o.__file__).read_text(encoding="utf-8")
    # 再開（start_stage も target_stage も無い）のときだけ見る
    assert "if start_index is None and target_stage is None and previous_run:" in src
    assert "previous_artifacts.pop(stage, None)" in src
    # 作り直しの開始を run に残す（単一ステージの実行では残さない）
    assert "if start_stage and target_stage is None" in src
    assert '"stale_stages_recomputed": stale_after_restart' in src


def test_stage_model_record_does_not_reopen_a_finished_single_stage_run():
    """単一ステージの実行の後の使用モデルの記録が、completed の run を running に戻さない（IK-1447）。"""
    src = Path(o.__file__).read_text(encoding="utf-8")
    assert 'status="completed" if run_finished else "running",' in src
    assert "_stage_name, _had_artifact_before, run_finished=bool(stopped_inner)" in src
