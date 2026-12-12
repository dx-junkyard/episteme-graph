"""知識の空間の声（文字起こし・読み上げ）。

正本は ``docs/features/knowledge_space_voice_design.md`` §6.2〜6.4（KV5・KV7〜KV9）。

- 2 本とも ``research.read``（``core/route_capabilities.py``）。書き込みなし・DB は索引を読むだけ。
- 声と文字起こしの結果は保存しない（KV7）。手がかりは利用者の読める論文で組んだ索引から作る（KV8）。
- 上限は声専用の日次の門（文字起こしと読み上げで共通・対話の上限とは別）。消費は 400 / 413 の検査の後。
- 本体は ``api/voice_io.py``（グラフレビューの音声ルートと同じ補助関数）。
- 応答は文字起こしの文と音声だけなので ``TeacherDisplayRoute`` は付けない。
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from pydantic import BaseModel

import voice_io
from dependencies import _require_teacher
from routes import knowledge_space as ks_routes

from core.config import get_settings
from core.knowledge_space import voice as ks_voice
from core.llm import transcribe_audio
from core.llm_worker.cost_gate import CostGate, today_str
from core.tts import generate_tts_audio

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin", tags=["knowledge-space"])

#: 声の日次上限（本人キー。文字起こしと読み上げで共通。プロセスローカルの in-memory カウンタ）。
_voice_gate = CostGate()


def _consume_voice(user_id: str) -> bool:
    limit = int(getattr(get_settings(), "knowledge_space_voice_max_calls_per_day", 200))
    return _voice_gate.check_and_count(daily_limit=limit, daily_key=(today_str(), user_id))


def _hint_for(node: str | None, current_user: dict) -> str:
    """``node`` の聞き取りの手がかり。解決できない・読めない・索引が組めないときは空（手がかりなしで続ける）。"""
    if not node:
        return ""
    try:
        index, ref = ks_routes.resolve_center(node, current_user)
    except HTTPException:
        return ""
    except Exception:  # noqa: BLE001
        logger.warning("knowledge_space voice: hint lookup failed", exc_info=True)
        return ""
    return ks_voice.build_transcription_hint(index, ref)


class KnowledgeSpaceVoiceSpeakRequest(BaseModel):
    text: str


@router.post("/knowledge-space/voice/transcribe")
async def transcribe_knowledge_space_voice(
    audio: UploadFile = File(...),
    node: str | None = Form(None),
    node_q: str | None = Query(None, alias="node"),
    language: str = Query("ja"),
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """1 発話分の音声を文字起こしする。手がかりの写り込みは空として返す。"""
    data = await audio.read()
    user_id = str(current_user.get("id") or "")
    # 入力の検査（400 / 413）は voice_io の中で消費より先に行う。手がかりは空の音声には組まない。
    hint = _hint_for(node or node_q, current_user) if data and len(data) <= voice_io.VOICE_MAX_AUDIO_BYTES else ""
    text = voice_io.transcribe_voice(
        data,
        audio.filename,
        language=language,
        user_id=user_id,
        feature=ks_voice.FEATURE_VOICE_STT,
        consume=lambda: _consume_voice(user_id),
        limit_detail=ks_voice.VOICE_LIMIT_DETAIL,
        transcribe_fn=transcribe_audio,
        prompt=hint or None,
    )
    if hint and ks_voice.is_hint_echo(text, hint):
        return {"text": ""}
    return {"text": text}


@router.post("/knowledge-space/voice/speak")
def speak_knowledge_space_voice(
    body: KnowledgeSpaceVoiceSpeakRequest,
    current_user: dict = Depends(_require_teacher),
) -> dict[str, Any]:
    """返事の文を MP3(base64) にする。読み上げ前に ``strip_text_for_speech`` を通す。"""
    user_id = str(current_user.get("id") or "")
    return voice_io.speak_voice(
        body.text,
        user_id=user_id,
        feature=ks_voice.FEATURE_VOICE_TTS,
        consume=lambda: _consume_voice(user_id),
        limit_detail=ks_voice.VOICE_LIMIT_DETAIL,
        tts_fn=generate_tts_audio,
    )
