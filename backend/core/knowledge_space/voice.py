"""知識の空間の声 — 聞き取りの手がかりと写り込みの判定（純関数）。

正本は ``docs/features/knowledge_space_voice_design.md`` §6.2・§7（KV7・KV8）。

- ``build_transcription_hint(index, ref)``: いまの場所・1 つ先・2 つ先の予告の**名前と別名**を
  重複なし・決定論の順・字数の上限つきで 1 行にする。索引は route が利用者の読める論文だけで組んだもの
  （``routes/knowledge_space.index_for_user``）なので、読めない論文の名前は入らない（KV8）。
  手がかりは文字起こしに渡すだけで保存しない（KV7）。
- ``is_hint_echo(text, hint)``: 無音・雑音のとき文字起こしが手がかりをそのまま書き写す既知の挙動を
  見分ける。写り込みなら route は空の文字起こしとして返す。

FastAPI / LLM のクライアントを import しない。
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Iterable, Mapping

from core.knowledge_space import builder, schema
from core.text_hygiene import strip_control_sequences

#: U層の feature（読み取り専用の音声の scene に束ねる — ``llm_policy.scene_for_feature``）。
FEATURE_VOICE_STT = "admin:knowledge_space_voice_stt"
FEATURE_VOICE_TTS = "admin:knowledge_space_voice_tts"

#: 声の日次上限に達したときの事実文（数を出さない — KV9）。
VOICE_LIMIT_DETAIL = (
    "きょうの声の入出力の上限に達しました。明日もう一度お試しください。文字の対話と検索はこのまま使えます。"
)

#: 手がかりの字数の上限。文字起こしの prompt は先頭のおよそ 224 トークンしか効かず、日本語は
#: 1 字 ≒ 1 トークン前後になるため、余裕を見て 200 字で切る（名前の途中では切らない）。
HINT_MAX_CHARS = 200

#: 名前 1 つの字数の上限（長い題 1 本で手がかりが埋まらないように。超える名前は入れない）。
HINT_NAME_MAX_CHARS = 60

#: 手がかりの区切り。
HINT_SEPARATOR = "、"

#: 写り込みと見なす最短の字数（正規化後）。これより短い発話（「戻って」「一つ目へ」など）は、
#: たまたま手がかりの中に含まれていても落とさない — 短い指示語を誤って消すほうが害が大きい。
ECHO_MIN_CHARS = 12

_MATH_CHARS_RE = re.compile(r"[$\\{}]")
_WS_RE = re.compile(r"\s+")


def _clean_name(value: Any) -> str:
    text = strip_control_sequences(schema.display_name(value))
    text = _MATH_CHARS_RE.sub("", text)
    return _WS_RE.sub(" ", text).strip()


def _names_of(node: Mapping[str, Any] | None) -> list[str]:
    if not node:
        return []
    return [node.get("name"), *(node.get("_aliases") or [])]


def _ordered_refs(index: Mapping[str, Any], ref: str) -> list[str]:
    """いまの場所 → 1 つ先（画面のまとまりの順）→ 2 つ先の予告。"""
    dto = builder.build_neighborhood(index, ref)
    if dto is None:
        return []
    refs: list[str] = [ref]
    previews: list[str] = []
    for group in dto.get("groups") or []:
        for item in group.get("items") or []:
            node = item.get("node") or {}
            if node.get("ref"):
                refs.append(str(node["ref"]))
            for p in item.get("preview") or []:
                if p.get("ref"):
                    previews.append(str(p["ref"]))
    return refs + previews


def build_transcription_hint(index: Mapping[str, Any], ref: str) -> str:
    """索引 + いまの場所 → 聞き取りの手がかり（1 行）。``ref`` が索引に無ければ空文字。"""
    nodes = (index or {}).get("nodes") or {}
    if not ref or ref not in nodes:
        return ""
    try:
        refs = _ordered_refs(index, ref)
    except Exception:  # noqa: BLE001 — 手がかりは補助。組めなければ手がかりなしで続ける
        return ""
    seen: set[str] = set()
    parts: list[str] = []
    total = 0
    for r in refs:
        for raw in _names_of(nodes.get(r)):
            name = _clean_name(raw)
            key = _normalize(name)
            if not name or not key or key in seen or len(name) > HINT_NAME_MAX_CHARS:
                continue
            extra = len(name) + (len(HINT_SEPARATOR) if parts else 0)
            if total + extra > HINT_MAX_CHARS:
                return HINT_SEPARATOR.join(parts)
            seen.add(key)
            parts.append(name)
            total += extra
    return HINT_SEPARATOR.join(parts)


def _normalize(text: Any) -> str:
    """比べるための正規化（NFKC・小文字化・空白と記号を落とす）。"""
    value = unicodedata.normalize("NFKC", str(text or "")).casefold()
    return "".join(ch for ch in value if ch.isalnum())


def _hint_pieces(hint: str) -> Iterable[str]:
    return [p for p in (_normalize(x) for x in str(hint or "").split(HINT_SEPARATOR)) if p]


def is_hint_echo(text: Any, hint: Any) -> bool:
    """文字起こしの結果 ``text`` が手がかり ``hint`` の写り込みか。

    写り込み = 正規化した文が手がかり（区切りを落として連ねたもの）の中にそのまま現れ、かつ
    ①名前 1 つの中に収まらない（名前の境目をまたぐ）②``ECHO_MIN_CHARS`` 字以上、の両方を満たすとき。
    名前を 1 つだけ言った発話（その場所へ行きたい）は①で残り、短い指示語は②で残る。
    """
    norm = _normalize(text)
    if len(norm) < ECHO_MIN_CHARS:
        return False
    pieces = list(_hint_pieces(str(hint or "")))
    if not pieces:
        return False
    if norm not in "".join(pieces):
        return False
    return not any(norm in piece for piece in pieces)


__all__ = [
    "ECHO_MIN_CHARS",
    "FEATURE_VOICE_STT",
    "FEATURE_VOICE_TTS",
    "HINT_MAX_CHARS",
    "VOICE_LIMIT_DETAIL",
    "build_transcription_hint",
    "is_hint_echo",
]
