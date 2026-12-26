"""管理画面の音声入出力（文字起こし・読み上げ）の共通本体。

グラフレビューの音声ルート（`routes/deliberation.py`）と知識の空間の声
（`routes/knowledge_space_voice.py`）が同じ本体を通す（3 本目の複製を書かない —
`docs/features/knowledge_space_voice_design.md` §6.4）。

各ルートに残るもの: パス・権能（Depends）・上限の門（どのカウンタを消費するか）・
429 の事実文・U層の feature・文字起こしの手がかり。ここが受け持つのは
入力の検査（空 400 / 大きすぎ 413）→ 上限の消費 → 呼び出し → 失敗の写像
（未対応 503 / 想定外 500）→ 応答の形 だけ。

呼び出す STT / TTS の関数は引数で受ける（ルートのモジュール属性を呼び出し時に
渡すので、既存テストの ``monkeypatch.setattr(routes.deliberation, "transcribe_audio", …)``
がそのまま効く）。上限の消費は検査の後（拒否された要求で上限を焼かない）。
本モジュールは DB に触れない。
"""

from __future__ import annotations

import base64
import logging
from typing import Any, Callable

from fastapi import HTTPException

from core.llm_usage import usage_context
from core.tts import strip_text_for_speech

logger = logging.getLogger(__name__)

# アップロード音声の上限（無音区切りの 1 発話分。学習側の `_VOICE_MAX_AUDIO_BYTES` と同値）
VOICE_MAX_AUDIO_BYTES = 10 * 1024 * 1024

DETAIL_EMPTY_AUDIO = "音声データが空です。"
DETAIL_AUDIO_TOO_LARGE = "音声データが大きすぎます。"
DETAIL_TRANSCRIBE_FAILED = "音声の文字起こしに失敗しました。"
DETAIL_NOTHING_TO_SPEAK = "読み上げるテキストがありません。"
DETAIL_SPEAK_FAILED = "音声の生成に失敗しました。"
DETAIL_TTS_UNAVAILABLE = "読み上げ用の音声プロバイダを利用できません。"


def transcribe_voice(
    data: bytes,
    filename: str | None,
    *,
    language: str,
    user_id: str | None,
    feature: str,
    consume: Callable[[], bool],
    limit_detail: str,
    transcribe_fn: Callable[..., str],
    prompt: str | None = None,
    max_bytes: int = VOICE_MAX_AUDIO_BYTES,
) -> str:
    """1 発話分の音声を文字起こしする。失敗は ``HTTPException`` に写す。

    ``prompt`` が空なら ``transcribe_fn`` に ``prompt`` 引数を渡さない（従来の呼び出しと同じ形）。
    """
    if not data:
        raise HTTPException(status_code=400, detail=DETAIL_EMPTY_AUDIO)
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail=DETAIL_AUDIO_TOO_LARGE)
    if not consume():
        raise HTTPException(status_code=429, detail=limit_detail)
    kwargs: dict[str, Any] = {"language": language}
    if prompt:
        kwargs["prompt"] = prompt
    try:
        with usage_context(feature, user_id=user_id):
            return transcribe_fn(data, filename or "audio.webm", **kwargs)
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("voice transcribe failed (feature=%s)", feature)
        raise HTTPException(status_code=500, detail=DETAIL_TRANSCRIBE_FAILED) from exc


def speak_voice(
    text: str,
    *,
    user_id: str | None,
    feature: str,
    consume: Callable[[], bool],
    limit_detail: str,
    tts_fn: Callable[..., bytes | None],
) -> dict[str, Any]:
    """返事の文を MP3(base64) にする。読み上げ前に ``strip_text_for_speech`` を通す。"""
    spoken = strip_text_for_speech(text or "")
    if not spoken:
        raise HTTPException(status_code=400, detail=DETAIL_NOTHING_TO_SPEAK)
    if not consume():
        raise HTTPException(status_code=429, detail=limit_detail)
    try:
        with usage_context(feature, user_id=user_id):
            audio_bytes = tts_fn(spoken)
    except Exception as exc:  # noqa: BLE001
        logger.exception("voice speak failed (feature=%s)", feature)
        raise HTTPException(status_code=500, detail=DETAIL_SPEAK_FAILED) from exc
    if audio_bytes is None:
        raise HTTPException(status_code=503, detail=DETAIL_TTS_UNAVAILABLE)
    return {"audio_base64": base64.b64encode(audio_bytes).decode("ascii"), "format": "mp3"}


__all__ = [
    "VOICE_MAX_AUDIO_BYTES",
    "speak_voice",
    "transcribe_voice",
]
