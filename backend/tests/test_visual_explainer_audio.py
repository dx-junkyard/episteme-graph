"""論文の図解（PV層）— 図ごとの読み上げ音声の core（``core/visual_explainer/audio.py``）。

正本: ``docs/features/paper_visual_explainer_design.md`` §9.2（二重の歯止め・
``stale-derivative-served``）。DB・音声合成は呼ばない（フェイクのセッションと差し替え）。
"""

from __future__ import annotations

import ast
import hashlib
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _p in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core import tts  # noqa: E402
from core.visual_explainer import audio  # noqa: E402
from core.visual_explainer import store  # noqa: E402

AUDIO_SRC_PATH = BACKEND / "core" / "visual_explainer" / "audio.py"
PLATE_ID = "550e8400-e29b-41d4-a716-446655440301"
DOC_ID = "550e8400-e29b-41d4-a716-446655440302"


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@pytest.fixture(autouse=True)
def _patch_hash(monkeypatch):
    # 担当 A の store.narration_hash の代わり（原稿そのものに掛ける決定論ハッシュ）。
    monkeypatch.setattr(store, "narration_hash", _hash)


def _plate(narration="この図は導出の流れを示します。", language="ja", plate_id=PLATE_ID):
    return {
        "id": plate_id,
        "document_id": DOC_ID,
        "status": "approved",
        "role": "visual_plate",
        "body": "説明文",
        "evidence": {"plate_type": "chain", "order": 0, "title": "流れ", "narration": narration,
                     "language": language},
    }


class _FakeSession:
    """document_plate_audio_cache の最小の模型（SQL の形で振り分ける）。"""

    def __init__(self):
        self.cache: dict[tuple[str, str], dict] = {}
        self.statements: list[str] = []

    def execute(self, stmt, params=None):
        sql = str(stmt)
        params = params or {}
        self.statements.append(sql)
        if sql.strip().startswith("INSERT"):
            self.cache[(params["eid"], params["voice"])] = {
                "audio": params["audio"], "duration": params["duration"],
                "language": params["language"], "hash": params["hash"],
            }
            return _Result()
        if "ANY(:ids)" in sql:
            rows = [
                (eid, row["hash"]) for (eid, voice), row in self.cache.items()
                if eid in params["ids"] and voice == params["voice"]
            ]
            return _Result(rows=rows)
        row = self.cache.get((params["eid"], params["voice"]))
        if row and row["hash"] == params["hash"]:
            return _Result(row=(row["audio"], row["duration"], row["language"], row["hash"]))
        return _Result()


class _Result:
    def __init__(self, row=None, rows=None):
        self._row, self._rows = row, rows or []

    def fetchone(self):
        return self._row

    def fetchall(self):
        return self._rows


def _seed(session, plate, *, text_hash=None, voice=None):
    from core.config import get_settings

    session.cache[(plate["id"], voice or get_settings().lecture_tts_voice)] = {
        "audio": b"mp3-bytes", "duration": 1500, "language": "ja",
        "hash": text_hash or _hash(plate["evidence"]["narration"]),
    }


class TestGetCachedAudio:
    def test_returns_audio_for_current_narration(self):
        s, plate = _FakeSession(), _plate()
        _seed(s, plate)
        got = audio.get_cached_audio(s, plate)
        assert got["content_type"] == "audio/mp3"
        assert got["duration_ms"] == 1500
        assert got["audio_base64"]

    def test_stale_narration_is_not_served(self):
        s, plate = _FakeSession(), _plate()
        _seed(s, plate, text_hash=_hash("前の原稿"))
        assert audio.get_cached_audio(s, plate) is None

    def test_empty_narration_returns_none_without_sql(self):
        s, plate = _FakeSession(), _plate(narration="   ")
        _seed(s, plate, text_hash=_hash("   "))
        assert audio.get_cached_audio(s, plate) is None
        assert s.statements == []

    def test_missing_row_returns_none(self):
        assert audio.get_cached_audio(_FakeSession(), _plate()) is None

    def test_other_voice_is_not_served(self):
        s, plate = _FakeSession(), _plate()
        _seed(s, plate, voice="other-voice")
        assert audio.get_cached_audio(s, plate) is None


class TestAudioFlags:
    def test_empty_input_issues_no_sql(self):
        s = _FakeSession()
        assert audio.audio_flags(s, []) == {}
        assert s.statements == []

    def test_flags_follow_current_hash_in_one_query(self):
        s = _FakeSession()
        fresh = _plate(plate_id="550e8400-e29b-41d4-a716-446655440311")
        stale = _plate(plate_id="550e8400-e29b-41d4-a716-446655440312")
        none = _plate(plate_id="550e8400-e29b-41d4-a716-446655440313")
        empty = _plate(plate_id="550e8400-e29b-41d4-a716-446655440314", narration="")
        _seed(s, fresh)
        _seed(s, stale, text_hash=_hash("古い原稿"))
        flags = audio.audio_flags(s, [fresh, stale, none, empty])
        assert flags == {fresh["id"]: True, stale["id"]: False, none["id"]: False, empty["id"]: False}
        assert len(s.statements) == 1


class TestGenerateAndStore:
    def test_generates_with_plate_language_and_upserts(self, monkeypatch):
        calls = []

        def fake_tts(text, language="ja"):
            calls.append((text, language))
            return b"audio"

        monkeypatch.setattr(tts, "generate_tts_audio", fake_tts)
        s, plate = _FakeSession(), _plate(narration="式 $x^2$ を読む。", language="en")
        result = audio.generate_and_store(s, plate, user_id="t1")
        assert result == {"generated": True, "has_audio": True}
        assert calls and calls[0][1] == "en"
        assert "$" not in calls[0][0]  # strip_text_for_speech を通している
        assert audio.get_cached_audio(s, plate) is not None
        assert any("ON CONFLICT (explanation_id, voice) DO UPDATE" in q for q in s.statements)

    def test_none_from_tts_is_not_stored(self, monkeypatch):
        monkeypatch.setattr(tts, "generate_tts_audio", lambda text, language="ja": None)
        s, plate = _FakeSession(), _plate()
        result = audio.generate_and_store(s, plate, user_id="t1")
        assert result["generated"] is False and result["notice"]
        assert s.cache == {}
        assert not any(q.strip().startswith("INSERT") for q in s.statements)

    def test_empty_narration_raises(self, monkeypatch):
        monkeypatch.setattr(tts, "generate_tts_audio", lambda *a, **k: pytest.fail("called"))
        with pytest.raises(ValueError):
            audio.generate_and_store(_FakeSession(), _plate(narration=""), user_id="t1")

    def test_fatal_error_propagates(self, monkeypatch):
        def boom(text, language="ja"):
            raise tts.TtsFatalError("no key")

        monkeypatch.setattr(tts, "generate_tts_audio", boom)
        s = _FakeSession()
        with pytest.raises(tts.TtsFatalError):
            audio.generate_and_store(s, _plate(), user_id="t1")
        assert s.cache == {}

    def test_usage_context_feature(self, monkeypatch):
        from core.llm_usage import context as usage_ctx

        seen = []

        def fake_tts(text, language="ja"):
            seen.append(usage_ctx._current_context.get())
            return b"a"

        monkeypatch.setattr(tts, "generate_tts_audio", fake_tts)
        audio.generate_and_store(_FakeSession(), _plate(), user_id="t1")
        assert seen and seen[0].feature == "admin:visual_explainer_tts"
        assert seen[0].document_id == DOC_ID


class TestSourceGuardrails:
    def test_audio_does_not_import_fastapi(self):
        tree = ast.parse(AUDIO_SRC_PATH.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                assert not any(a.name.split(".")[0] == "fastapi" for a in node.names)
            if isinstance(node, ast.ImportFrom):
                assert (node.module or "").split(".")[0] != "fastapi"

    def test_audio_has_no_delete(self):
        assert "DELETE FROM" not in AUDIO_SRC_PATH.read_text(encoding="utf-8").upper()

    def test_language_is_not_hardcoded_in_tts_call(self):
        src = AUDIO_SRC_PATH.read_text(encoding="utf-8")
        assert 'generate_tts_audio(spoken, language=language)' in src
