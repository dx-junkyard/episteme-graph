"""知識の空間の声 — ガードレール（``docs/features/knowledge_space_voice_design.md`` §6.4・§9・KV7〜KV9）。"""

from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.knowledge_space import voice  # noqa: E402

ROUTE = BACKEND / "api" / "routes" / "knowledge_space_voice.py"
VOICE_IO = BACKEND / "api" / "voice_io.py"
DELIB = BACKEND / "api" / "routes" / "deliberation.py"
FEATURES = (voice.FEATURE_VOICE_STT, voice.FEATURE_VOICE_TTS)


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_voice_sources_have_no_write_sql_or_confirm_calls():
    """KV7: 声と文字起こしを保存しない・声から確定の API を呼ばない。"""
    for path in (ROUTE, VOICE_IO):
        src = _read(path)
        for pattern in (r"\bINSERT\b", r"\bUPDATE\b", r"\bDELETE\b", r"\.commit\(", r"get_session",
                        r"record_review_event", r"approve", r"review_status", r"confirm"):
            assert not re.search(pattern, src), (path.name, pattern)


def test_deliberation_voice_routes_delegate_to_voice_io():
    """3 本目の複製を書かない（§6.4）。グラフレビューの音声は voice_io の本体を通す。"""
    src = _read(DELIB)
    section = src.split("# 音声対話（グラフレビュー画面のハンズフリー入出力）")[1]
    assert "voice_io.transcribe_voice(" in section
    assert "voice_io.speak_voice(" in section
    assert "base64.b64encode" not in section
    for path in (ROUTE,):
        body = _read(path)
        assert "voice_io.transcribe_voice(" in body and "voice_io.speak_voice(" in body
        assert "b64encode" not in body


def test_route_is_not_a_display_route_and_uses_teacher_gate():
    src = _read(ROUTE)
    assert "TeacherDisplayRoute" not in src.replace("``TeacherDisplayRoute``", "")
    assert src.count("Depends(_require_teacher)") == 2


def test_route_registered_in_main():
    src = _read(BACKEND / "api" / "main.py")
    assert "from routes import knowledge_space_voice as knowledge_space_voice_routes" in src
    assert "app.include_router(knowledge_space_voice_routes.router)" in src


def test_features_registered_and_read_only_voice_scene():
    from core import llm_policy
    from core.llm_usage.schema import KNOWN_FEATURES

    for feature in FEATURES:
        assert feature in KNOWN_FEATURES
        scene = llm_policy.scene_for_feature(feature)
        assert scene == llm_policy.SCENE_LEARNING_VOICE
        assert llm_policy.is_read_only_scene(scene)


def test_disclosure_declares_voice_touchpoints_including_graph_review():
    from core import disclosure_axes

    features = {
        tp.feature
        for spec in disclosure_axes.all_data_kinds()
        for tp in spec.ai_touchpoints
    }
    for feature in (*FEATURES, "deliberation:voice_stt", "deliberation:voice_tts"):
        assert feature in features, feature


def test_settings_defaults():
    from core.config import Settings

    fields = Settings.model_fields
    assert fields["knowledge_space_voice_max_calls_per_day"].default == 200
    assert fields["knowledge_space_talk_max_calls_per_day"].default == 120


def test_limit_detail_has_no_numbers():
    assert "上限" in voice.VOICE_LIMIT_DETAIL
    assert not re.search(r"\d", voice.VOICE_LIMIT_DETAIL)


def test_transcribe_audio_prompt_is_optional_and_omitted_when_none(monkeypatch):
    """``prompt=None`` のとき API への引数は従来と同じ（``prompt`` キーを渡さない）。"""
    from core import llm

    captured: list[dict] = []

    class _Resp:
        text = " ok "

    class _Transcriptions:
        def create(self, **kwargs):
            captured.append(kwargs)
            return _Resp()

    class _Audio:
        transcriptions = _Transcriptions()

    class _Client:
        audio = _Audio()

    class _Settings:
        llm_provider = "openai"
        llm_transcribe_model = "whisper-1"

    monkeypatch.setattr(llm, "get_settings", lambda: _Settings())
    monkeypatch.setattr(llm, "_get_openai_client", lambda: _Client())
    llm.transcribe_audio(b"x", "a.webm", language="ja")
    llm.transcribe_audio(b"x", "a.webm", language="ja", prompt="密度ゆらぎ")
    assert set(captured[0]) == {"model", "file", "language"}
    assert captured[1]["prompt"] == "密度ゆらぎ"
