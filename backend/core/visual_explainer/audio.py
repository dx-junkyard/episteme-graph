"""論文の図解 — 図ごとの読み上げ音声（担当 C）。

表 ``document_plate_audio_cache``（migration 099）。キーは ``(explanation_id, voice)``。
配信は ``text_hash`` がいまの原稿のハッシュ（``store.narration_hash``）と一致するときだけ
（§9.2 の二重の歯止め — 原稿の編集は行の ID が変わるのでキーの上でも切れ、同じ行のまま
原稿が変わってもハッシュで切れる）。生成は教員の明示操作だけで、読み上げ前に
``core.tts.strip_text_for_speech`` を通し ``core.tts.generate_tts_audio(text, language)`` を呼ぶ
（言語は図の ``evidence.language``。ハードコードしない）。U層 feature
``admin:visual_explainer_tts``。学習者の経路では生成しない（PV8）。

この表は派生キャッシュで、古い行は ``ON CONFLICT … DO UPDATE`` で上書きする。行を消す文は
書かない（教材の物理削除は ``core/versioning/deletion.py::_purge_document`` が扱う）。
承認済みかどうかの判定はルート側で行う（ここは図の行を受け取るだけ）。

FastAPI を import しない（``core/`` の規約）。
"""

from __future__ import annotations

import base64
from typing import Any

from core.visual_explainer import store

#: 図の行に ``evidence.language`` が無いときの読み上げ言語（設計書 §9.2「無ければ ja」）。
FALLBACK_LANGUAGE = "ja"
#: 配信する音声の MIME（``core.tts.generate_tts_audio`` は MP3 を返す）。
AUDIO_CONTENT_TYPE = "audio/mp3"
#: U層の帰属 feature（``core/llm_usage/schema.py::KNOWN_FEATURES`` に登録済み）。
USAGE_FEATURE = "admin:visual_explainer_tts"
#: 合成が音声を返さなかったときの事実文（数値・内部情報を含めない）。
NOTICE_NOT_GENERATED = "音声を作れませんでした。時間をおいてもう一度試してください。"


def _evidence(plate_row: dict) -> dict:
    ev = plate_row.get("evidence") if isinstance(plate_row, dict) else None
    return ev if isinstance(ev, dict) else {}


def _narration(plate_row: dict) -> str:
    """原稿そのもの（ハッシュはこれに掛ける約束）。空白だけの原稿は空として扱う。"""
    value = _evidence(plate_row).get("narration")
    if not isinstance(value, str) or not value.strip():
        return ""
    return value


def _language(plate_row: dict) -> str:
    value = _evidence(plate_row).get("language")
    return value.strip() if isinstance(value, str) and value.strip() else FALLBACK_LANGUAGE


def _resolve_voice(voice: str | None) -> str:
    if voice:
        return voice
    from core.config import get_settings

    return get_settings().lecture_tts_voice


def _current_hash(plate_row: dict) -> str | None:
    narration = _narration(plate_row)
    if not narration:
        return None
    return store.narration_hash(narration)


def _estimate_duration_ms(audio_bytes: bytes) -> int:
    # レクチャー音声（routes/lecture_studio/scripts.py）と同じ近似（128kbps の MP3）。
    return max(1000, len(audio_bytes) * 8 // 128)


def get_cached_audio(session: Any, plate_row: dict, *, voice: str | None = None) -> dict | None:
    """いまの原稿に対するキャッシュを返す。

    返す形は ``{"audio_base64": str, "duration_ms": int, "content_type": "audio/mp3",
    "language": str}``。原稿が空・行なし・``text_hash`` 不一致なら None。
    """
    from sqlalchemy import text as sa_text

    current = _current_hash(plate_row)
    plate_id = str(plate_row.get("id") or "") if isinstance(plate_row, dict) else ""
    if not current or not plate_id:
        return None
    row = session.execute(
        sa_text(
            """
            SELECT audio_data, duration_ms, language, text_hash
            FROM document_plate_audio_cache
            WHERE explanation_id = CAST(:eid AS uuid) AND voice = :voice
              AND text_hash = :hash
            """
        ),
        {"eid": plate_id, "voice": _resolve_voice(voice), "hash": current},
    ).fetchone()
    if not row:
        return None
    audio_data, duration_ms, language, text_hash = row[0], row[1], row[2], row[3]
    # 問い合わせ側でも絞っているが、ハッシュの一致はここでも確かめる（二重の歯止め）。
    if text_hash != current or not audio_data:
        return None
    return {
        "audio_base64": base64.b64encode(bytes(audio_data)).decode("ascii"),
        "duration_ms": int(duration_ms or 0),
        "content_type": AUDIO_CONTENT_TYPE,
        "language": language or _language(plate_row),
    }


def audio_flags(session: Any, plate_rows: list[dict], *, voice: str | None = None) -> dict[str, bool]:
    """図の行 ID → いまの原稿に対する音声が在るか（1 回の問い合わせ）。

    空リストのときは SQL を発行しない。原稿が空の図は False。
    """
    flags: dict[str, bool] = {}
    hashes: dict[str, str] = {}
    for row in plate_rows or []:
        if not isinstance(row, dict):
            continue
        plate_id = str(row.get("id") or "")
        if not plate_id:
            continue
        flags[plate_id] = False
        current = _current_hash(row)
        if current:
            hashes[plate_id] = current
    if not hashes:
        return flags

    from sqlalchemy import text as sa_text

    rows = session.execute(
        sa_text(
            """
            SELECT explanation_id::text, text_hash
            FROM document_plate_audio_cache
            WHERE explanation_id::text = ANY(:ids) AND voice = :voice
            """
        ),
        {"ids": list(hashes.keys()), "voice": _resolve_voice(voice)},
    ).fetchall()
    for explanation_id, text_hash in rows:
        key = str(explanation_id)
        if key in hashes and text_hash == hashes[key]:
            flags[key] = True
    return flags


def generate_and_store(session: Any, plate_row: dict, *, user_id: str, voice: str | None = None) -> dict:
    """1 枚ぶんの音声を作って upsert する（承認済みの行だけ。呼び出し側が確かめる）。

    - 原稿が空なら ``ValueError``
    - 合成が None を返したら保存せず ``{"generated": False, "notice": 事実文}``
    - 成功したら ``(explanation_id, voice)`` で upsert し ``{"generated": True, "has_audio": True}``
    - ``core.tts.TtsFatalError`` は呼び出し側へ上げる

    commit は呼び出し側が行う。
    """
    from sqlalchemy import text as sa_text

    from core import tts
    from core.llm_usage.context import usage_context

    narration = _narration(plate_row)
    if not narration:
        raise ValueError("読み上げ原稿が空の図には音声を作れません。")
    plate_id = str(plate_row.get("id") or "")
    document_id = str(plate_row.get("document_id") or "")
    if not plate_id or not document_id:
        raise ValueError("図の行に ID か教材の ID がありません。")

    language = _language(plate_row)
    resolved_voice = _resolve_voice(voice)
    spoken = tts.strip_text_for_speech(narration)
    with usage_context(USAGE_FEATURE, user_id=user_id, document_id=document_id):
        audio_bytes = tts.generate_tts_audio(spoken, language=language)
    if not audio_bytes:
        return {"generated": False, "notice": NOTICE_NOT_GENERATED}

    session.execute(
        sa_text(
            """
            INSERT INTO document_plate_audio_cache
                (document_id, explanation_id, voice, language, text_hash, audio_data, duration_ms)
            VALUES
                (CAST(:did AS uuid), CAST(:eid AS uuid), :voice, :language, :hash, :audio, :duration)
            ON CONFLICT (explanation_id, voice) DO UPDATE SET
                document_id = EXCLUDED.document_id,
                language = EXCLUDED.language,
                text_hash = EXCLUDED.text_hash,
                audio_data = EXCLUDED.audio_data,
                duration_ms = EXCLUDED.duration_ms,
                created_at = now()
            """
        ),
        {
            "did": document_id,
            "eid": plate_id,
            "voice": resolved_voice,
            "language": language,
            "hash": store.narration_hash(narration),
            "audio": audio_bytes,
            "duration": _estimate_duration_ms(audio_bytes),
        },
    )
    return {"generated": True, "has_audio": True}


__all__ = [
    "AUDIO_CONTENT_TYPE",
    "FALLBACK_LANGUAGE",
    "NOTICE_NOT_GENERATED",
    "USAGE_FEATURE",
    "audio_flags",
    "generate_and_store",
    "get_cached_audio",
]
