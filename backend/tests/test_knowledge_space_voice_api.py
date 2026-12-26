"""知識の空間の声 — API（``docs/features/knowledge_space_voice_design.md`` §6.2〜6.4・§9）。

実 app + ``TestClient``。``_get_current_user``・可視性・索引の読み込み・STT・TTS を差し替える（DB・外部 API に接続しない）。
"""

from __future__ import annotations

import base64
import importlib.util
import re
import sys
from pathlib import Path

import pytest

try:
    from fastapi.testclient import TestClient
    _HAS_FASTAPI = True
except ImportError:  # pragma: no cover
    _HAS_FASTAPI = False

pytestmark = pytest.mark.skipif(not _HAS_FASTAPI, reason="FastAPI not installed")

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

_spec = importlib.util.spec_from_file_location(
    "_knowledge_space_core_fixtures_voice_api", Path(__file__).with_name("test_knowledge_space_core.py")
)
fixtures = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fixtures)

from core.knowledge_space import builder, schema, voice  # noqa: E402
from core.llm_usage.context import current_usage_context  # noqa: E402
from core.llm_worker.cost_gate import CostGate  # noqa: E402

STUDENT = {"id": "s1", "role": "STUDENT"}
RESEARCHER = {"id": "r1", "role": "RESEARCHER"}
TEACHER = {"id": "t1", "role": "TEACHER"}
VISIBLE = {"r1": {fixtures.D1, fixtures.D2}, "t1": {fixtures.D1, fixtures.D2, fixtures.D3}}

TRANSCRIBE = "/api/admin/knowledge-space/voice/transcribe"
SPEAK = "/api/admin/knowledge-space/voice/speak"


@pytest.fixture
def env(monkeypatch):
    from api.main import app
    from dependencies import _get_current_user
    import routes.knowledge_space as ks
    import routes.knowledge_space_voice as ksv

    calls: dict = {"stt": [], "tts": [], "limit": 200}

    monkeypatch.setattr(ks, "list_research_visible_document_ids", lambda uid: set(VISIBLE.get(str(uid), set())))
    monkeypatch.setattr(ks, "load_index",
                        lambda allowed: builder.build_index(fixtures._material(visible=tuple(sorted(allowed)))))
    monkeypatch.setattr(ksv, "_voice_gate", CostGate())

    class _Settings:
        @property
        def knowledge_space_voice_max_calls_per_day(self):
            return calls["limit"]

    monkeypatch.setattr(ksv, "get_settings", lambda: _Settings())

    def fake_stt(data, filename, *, language="ja", model=None, **kwargs):
        ctx = current_usage_context()
        calls["stt"].append({"data": data, "filename": filename, "language": language,
                             "kwargs": kwargs, "feature": ctx.feature, "user_id": ctx.user_id})
        return calls.get("stt_result", "こんにちは")

    def fake_tts(spoken, *_a, **_k):
        ctx = current_usage_context()
        calls["tts"].append({"spoken": spoken, "feature": ctx.feature})
        return calls.get("tts_result", b"\x00mp3")

    monkeypatch.setattr(ksv, "transcribe_audio", fake_stt)
    monkeypatch.setattr(ksv, "generate_tts_audio", fake_tts)
    user = {"current": RESEARCHER}
    app.dependency_overrides[_get_current_user] = lambda: user["current"]
    try:
        yield {"client": TestClient(app), "user": user, "calls": calls, "ksv": ksv}
    finally:
        app.dependency_overrides.pop(_get_current_user, None)


def _post_audio(client, data=b"audio-bytes", **form):
    return client.post(TRANSCRIBE, files={"audio": ("chunk.webm", data, "audio/webm")}, data=form)


def test_capabilities_declared_research_read():
    from core.role_policy import CAP_RESEARCH_READ
    from core.route_capabilities import ROUTE_CAPABILITIES

    assert ROUTE_CAPABILITIES["knowledge_space_voice.transcribe_knowledge_space_voice"] == CAP_RESEARCH_READ
    assert ROUTE_CAPABILITIES["knowledge_space_voice.speak_knowledge_space_voice"] == CAP_RESEARCH_READ


def test_student_403_researcher_and_teacher_200(env):
    client, user = env["client"], env["user"]
    user["current"] = STUDENT
    assert _post_audio(client).status_code == 403
    assert client.post(SPEAK, json={"text": "読み上げます"}).status_code == 403
    assert env["calls"]["stt"] == [] and env["calls"]["tts"] == []
    for who in (RESEARCHER, TEACHER):
        user["current"] = who
        r = _post_audio(client)
        assert r.status_code == 200, r.text
        assert r.json() == {"text": "こんにちは"}
        r = client.post(SPEAK, json={"text": "読み上げます"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["format"] == "mp3" and base64.b64decode(body["audio_base64"]) == b"\x00mp3"


def test_feature_attribution(env):
    _post_audio(env["client"])
    env["client"].post(SPEAK, json={"text": "読み上げます"})
    assert env["calls"]["stt"][0]["feature"] == voice.FEATURE_VOICE_STT
    assert env["calls"]["stt"][0]["user_id"] == "r1"
    assert env["calls"]["tts"][0]["feature"] == voice.FEATURE_VOICE_TTS


def test_400_413_and_gate_not_consumed(env):
    client, calls = env["client"], env["calls"]
    calls["limit"] = 1
    assert _post_audio(client, data=b"").status_code == 400
    big = b"x" * (env["ksv"].voice_io.VOICE_MAX_AUDIO_BYTES + 1)
    assert _post_audio(client, data=big).status_code == 413
    assert client.post(SPEAK, json={"text": "**[出典1]**"}).status_code == 400
    assert calls["stt"] == [] and calls["tts"] == []
    # 検査で落ちた要求は上限を焼かない → まだ 1 回使える
    assert _post_audio(client).status_code == 200
    r = client.post(SPEAK, json={"text": "読み上げます"})
    assert r.status_code == 429  # STT と TTS で共通の門


def test_429_without_numbers(env):
    env["calls"]["limit"] = 0
    r = _post_audio(env["client"])
    assert r.status_code == 429
    assert not re.search(r"\d", r.json()["detail"])
    assert "上限" in r.json()["detail"]
    r = env["client"].post(SPEAK, json={"text": "読み上げます"})
    assert r.status_code == 429
    assert env["calls"]["stt"] == [] and env["calls"]["tts"] == []


def test_503_when_provider_unsupported(env, monkeypatch):
    def boom(*_a, **_k):
        raise RuntimeError("transcribe_audio is not supported for provider 'google'")

    monkeypatch.setattr(env["ksv"], "transcribe_audio", boom)
    assert _post_audio(env["client"]).status_code == 503
    env["calls"]["tts_result"] = None
    assert env["client"].post(SPEAK, json={"text": "読み上げます"}).status_code == 503


def test_500_on_unexpected_failure(env, monkeypatch):
    def boom(*_a, **_k):
        raise ValueError("boom")

    monkeypatch.setattr(env["ksv"], "transcribe_audio", boom)
    monkeypatch.setattr(env["ksv"], "generate_tts_audio", boom)
    assert _post_audio(env["client"]).status_code == 500
    assert env["client"].post(SPEAK, json={"text": "読み上げます"}).status_code == 500


def test_hint_is_passed_when_node_is_readable(env):
    _post_audio(env["client"], node=schema.paper_ref(fixtures.D2))
    kwargs = env["calls"]["stt"][0]["kwargs"]
    assert kwargs["prompt"].startswith("論文2")
    assert "密度ゆらぎ" in kwargs["prompt"]


def test_node_as_query_is_accepted(env):
    client = env["client"]
    r = client.post(TRANSCRIBE, params={"node": schema.paper_ref(fixtures.D1)},
                    files={"audio": ("chunk.webm", b"a", "audio/webm")})
    assert r.status_code == 200
    assert env["calls"]["stt"][0]["kwargs"]["prompt"].startswith("論文1")


def test_unreadable_or_unknown_node_continues_without_hint(env):
    """KV8: 読めない論文・無い点・形の違う参照でも 404 にせず、手がかりなしで続ける。"""
    for node in (schema.paper_ref(fixtures.D3), schema.paper_ref(fixtures.HIDDEN),
                 "entry:aaaaaaaa-0000-0000-0000-0000000000ff", "nonsense"):
        env["calls"]["stt"].clear()
        r = _post_audio(env["client"], node=node)
        assert r.status_code == 200, (node, r.text)
        assert "prompt" not in env["calls"]["stt"][0]["kwargs"], node


def test_researcher_hint_excludes_unreadable_paper_titles(env):
    _post_audio(env["client"], node=schema.entry_ref(fixtures.E_KIND))
    assert "論文3" not in env["calls"]["stt"][0]["kwargs"]["prompt"]
    env["user"]["current"] = TEACHER
    _post_audio(env["client"], node=schema.entry_ref(fixtures.E_KIND))
    assert "論文3" in env["calls"]["stt"][1]["kwargs"]["prompt"]


def test_no_node_means_no_prompt(env):
    _post_audio(env["client"])
    assert "prompt" not in env["calls"]["stt"][0]["kwargs"]
    assert env["calls"]["stt"][0]["language"] == "ja"


def test_hint_echo_returns_empty_text(env):
    node = schema.paper_ref(fixtures.D2)
    _post_audio(env["client"], node=node)
    hint = env["calls"]["stt"][0]["kwargs"]["prompt"]
    env["calls"]["stt_result"] = hint
    r = _post_audio(env["client"], node=node)
    assert r.json() == {"text": ""}
    env["calls"]["stt_result"] = "戻って"
    assert _post_audio(env["client"], node=node).json() == {"text": "戻って"}


def test_speak_strips_markup(env):
    env["client"].post(SPEAK, json={"text": "**重要**: $E=mc^2$ です。[出典1]"})
    spoken = env["calls"]["tts"][0]["spoken"]
    assert "$" not in spoken and "*" not in spoken and "出典1" not in spoken
