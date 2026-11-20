"""論文の図解 — 動画の演出（読み上げの文ごとに図のどこを見るか）。

設計: ``docs/features/paper_visual_explainer_design.md`` §17.3。

- beats は読み上げ原稿の**決定論の文分割**（:func:`split_narration`）。連結すると元の原稿に戻る。
  AI は文を書かない・並べ替えない。
- focus は図の部品のキー（``targets.enumerate_targets`` の閉じた表）。表に無いキーは落とし、
  1 文あたり :data:`MAX_FOCUS_PER_BEAT` 個まで（AI が返した順の先頭から・決定論）に切り詰める。
- emphasis は 1 枚に 1 つまで（最初の 1 つ）。強調する部品が無い文の emphasis は数えない。
- AI は 1 回の呼び出しで候補から選ぶだけ（``single_shot.structured_call``・U層
  ``admin:visual_explainer_direction``）。失敗・形の崩れは**演出なし**（全 beat ``focus: []``）で
  ``degraded=True`` を返す。例外を外に出さない（動画は止めない）。

LLM 関数はこのモジュールの属性 ``generate_text_with_structured_output`` を既定にする
（テストは ``patch("core.visual_explainer.direction.generate_text_with_structured_output")``）。
FastAPI を import しない。
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, create_model

from core.llm import generate_text_with_structured_output
from core.llm_usage import usage_context
from core.llm_worker.single_shot import structured_call
from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE
from core.visual_explainer import store
from core.visual_explainer.targets import enumerate_targets

logger = logging.getLogger(__name__)

FEATURE_DIRECTION = "admin:visual_explainer_direction"
DIRECTION_VERSION = 1
#: 1 文が指す部品の上限。
MAX_FOCUS_PER_BEAT = 1
#: これより短い断片（空白を除いた字数）は前の文に付ける（「ええ。」「(1)」など）。
MIN_SENTENCE_CHARS = 6

#: 演出の規則（契約フレーズ — 文言を変えるときはテストも変える）。
RULE_ONE_PART = "1 文に選ぶ部品は 1 つだけにする（2 つ以上選んでも先頭の 1 つしか使わない）。"
RULE_FOLLOW_LAYOUT = "文の順に、部品を左から右・上から下へたどるように選ぶ。"
RULE_COVER_ALL_PARTS = "どの文にも当たらない部品を残さないよう、その部品にいちばん近い内容の文に割り当てる。"
#: 各文に部品を 1 つ入れる。focus が空の文では描画側が直前の強調を持ち越すので、用語の定義の文を空にすると
#: 前の部品が光り続けて字幕とずれる（7 周目 V3 図5・V8 図2・V6 図6）。空にするのは部品に関係しない文だけ。
RULE_EVERY_SENTENCE_PART = (
    "各文には、その文がいちばん関係する部品を 1 つ入れる。用語の定義・言い換えの文は、その用語がラベルになっている部品を入れる。"
    "どの部品にも関係しない文（前置き・動機・まとめの一言）だけ focus を空にする。"
)
DIRECTION_RULES: tuple[str, ...] = (RULE_ONE_PART, RULE_EVERY_SENTENCE_PART, RULE_FOLLOW_LAYOUT, RULE_COVER_ALL_PARTS)

_TERMINATORS_JA = "。？！"
_TERMINATORS_ASCII = ".?!"
#: 文末の記号のあとに続けて同じ文に含める閉じ括弧・引用符。
_CLOSERS = "」』）)]】〕\"'’”"

__all__ = [
    "DIRECTION_RULES",
    "DIRECTION_VERSION",
    "DirectionLLMWire",
    "FEATURE_DIRECTION",
    "MAX_FOCUS_PER_BEAT",
    "build_direction",
    "empty_direction",
    "split_narration",
]


# ---------------------------------------------------------------------------
# 文分割（決定論）
# ---------------------------------------------------------------------------


def _raw_segments(text: str) -> list[str]:
    """文末記号・改行で切った断片（連結すると ``text`` に戻る）。``$…$`` の中では切らない。"""
    parts: list[str] = []
    start = 0
    in_math = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == "$" and (i == 0 or text[i - 1] != "\\"):
            in_math = not in_math
            i += 1
            continue
        boundary = False
        if ch == "\n":
            boundary = True
        elif not in_math and ch in _TERMINATORS_JA:
            boundary = True
        elif not in_math and ch in _TERMINATORS_ASCII:
            nxt = text[i + 1] if i + 1 < n else ""
            # 小数点（0.5）・略記の途中（e.g）では切らない: 次が空白・改行・終端・閉じ記号のときだけ。
            if nxt == "" or nxt.isspace() or nxt in _CLOSERS or nxt in _TERMINATORS_ASCII:
                boundary = True
        if not boundary:
            i += 1
            continue
        end = i + 1
        # 連続する文末記号（「…？！」「...」）と閉じ括弧はこの文に含める。
        while end < n and (text[end] in _TERMINATORS_JA or text[end] in _TERMINATORS_ASCII or text[end] in _CLOSERS):
            end += 1
        # 後ろの空白・改行もこの文に含める。
        while end < n and text[end].isspace():
            end += 1
        parts.append(text[start:end])
        start = end
        i = end
    if start < n:
        parts.append(text[start:])
    return parts


def split_narration(text: str) -> list[str]:
    """読み上げ原稿を文に分ける（決定論）。

    - 切れ目は「。」「？」「！」「.」「?」「!」と改行。``$…$`` の数式の中と小数点（``0.5``）では切らない。
    - ``"".join(split_narration(text)) == text`` が成り立つ。空・``None`` は ``[]``。
    - 空白を除いて :data:`MIN_SENTENCE_CHARS` 字未満の断片は前の文に付ける（先頭なら次の文へ）。
    """
    if not isinstance(text, str) or text == "":
        return []
    merged: list[str] = []
    carry = ""
    for seg in _raw_segments(text):
        if len(re.sub(r"\s", "", seg)) < MIN_SENTENCE_CHARS:
            if merged:
                merged[-1] += seg
            else:
                carry += seg
            continue
        merged.append(carry + seg)
        carry = ""
    if carry:
        if merged:
            merged[-1] += carry
        else:
            merged.append(carry)
    return merged


# ---------------------------------------------------------------------------
# LLM の出力スキーマ（閉じた形・長さ制約なし）
# ---------------------------------------------------------------------------

_FORBID = ConfigDict(extra="forbid")

BeatChoiceWire = create_model(
    "BeatChoiceWire",
    __config__=_FORBID,
    plate=(int, ...),
    sentence=(int, ...),
    focus=(list[str], ...),
    emphasis=(bool, ...),
)

DirectionLLMWire = create_model(
    "DirectionLLMWire",
    __config__=_FORBID,
    beats=(list[BeatChoiceWire], ...),  # type: ignore[valid-type]
)


# ---------------------------------------------------------------------------
# 演出の組み立て
# ---------------------------------------------------------------------------


def _evidence(row: Any) -> dict:
    ev = row.get("evidence") if isinstance(row, dict) else None
    return ev if isinstance(ev, dict) else {}


def _narration(row: dict) -> str:
    value = _evidence(row).get("narration")
    return value if isinstance(value, str) else ""


def _plate_entries(plates_rows: list[dict]) -> list[dict]:
    entries: list[dict] = []
    for row in plates_rows or []:
        if not isinstance(row, dict):
            continue
        evidence = _evidence(row)
        narration = _narration(row)
        targets = enumerate_targets(
            str(evidence.get("plate_type") or ""), evidence.get("spec"), evidence.get("overlay")
        )
        entries.append(
            {
                "plate_id": str(row.get("id") or ""),
                "title": evidence.get("title") if isinstance(evidence.get("title"), str) else "",
                "narration": narration,
                "sentences": split_narration(narration),
                "targets": targets,
                "section": evidence.get("section") if isinstance(evidence.get("section"), str) else "",
            }
        )
    return entries


#: 要点（emphasis）を付けてよい図の枚数（1 本あたり）。結果とまとめの図を優先する（12 周目: ほぼ毎枚に要点が付き、
#: どれが大事か分からなかった）。
MAX_EMPHASIS_PLATES = 3
EMPHASIS_PRIORITY_SECTIONS: tuple[str, ...] = ("result", "summary")


def limit_emphasis(plates: list[dict], sections: list[str]) -> list[dict]:
    """要点の付いた図が :data:`MAX_EMPHASIS_PLATES` 枚を超えたら、結果・まとめの図を優先して残し、ほかの要点を外す。

    ``plates`` は演出の図（``beats`` を持つ）、``sections`` は同じ並びの図の区画。入力の dict を書き換える。
    """
    marked = [i for i, p in enumerate(plates) if any(b.get("emphasis") for b in p.get("beats") or [])]
    if len(marked) <= MAX_EMPHASIS_PLATES:
        return plates
    preferred = [i for i in marked if (sections[i] if i < len(sections) else "") in EMPHASIS_PRIORITY_SECTIONS]
    others = [i for i in marked if i not in preferred]
    keep = set((preferred + others)[:MAX_EMPHASIS_PLATES])
    for i in marked:
        if i not in keep:
            for beat in plates[i].get("beats") or []:
                beat["emphasis"] = False
    return plates


def _direction_from(entries: list[dict], choices: dict[tuple[int, int], dict]) -> dict:
    plates: list[dict] = []
    for pi, entry in enumerate(entries):
        keys = {t["key"] for t in entry["targets"]}
        emphasised = False
        beats: list[dict] = []
        for si, sentence in enumerate(entry["sentences"]):
            choice = choices.get((pi, si)) or {}
            focus: list[str] = []
            for key in choice.get("focus") or []:
                if isinstance(key, str) and key in keys and key not in focus:
                    focus.append(key)
                if len(focus) >= MAX_FOCUS_PER_BEAT:
                    break
            emphasis = bool(choice.get("emphasis")) and bool(focus) and not emphasised
            if emphasis:
                emphasised = True
            beats.append({"text": sentence, "focus": focus, "emphasis": emphasis})
        plates.append(
            {
                "plate_id": entry["plate_id"],
                "narration_hash": store.narration_hash(entry["narration"]),
                "beats": beats,
            }
        )
    limit_emphasis(plates, [str(e.get("section") or "") for e in entries])
    return {"version": DIRECTION_VERSION, "plates": plates}


def empty_direction(plates_rows: list[dict]) -> dict:
    """演出なし（全 beat ``focus: []``）の direction。"""
    return _direction_from(_plate_entries(plates_rows), {})


def _build_prompt(entries: list[dict]) -> str:
    payload = []
    for pi, entry in enumerate(entries):
        payload.append(
            {
                "plate": pi,
                "title": entry["title"],
                "sentences": [{"sentence": si, "text": s} for si, s in enumerate(entry["sentences"])],
                "parts": [{"key": t["key"], "text": t["text"]} for t in entry["targets"]],
            }
        )
    return (
        "あなたは論文の図解を音声解説つきの動画にするときの演出を決めます。\n"
        "各図について、読み上げの文（sentence）ごとに、その文が述べている図の部品（parts の key）を"
        "選んでください。\n"
        "規則:\n"
        "- key は、その図の parts に書かれているものだけを使う。新しい key を作らない。\n"
        + "".join(f"- {rule}\n" for rule in DIRECTION_RULES)
        + "- emphasis（要点）は 1 本で " + str(MAX_EMPHASIS_PLATES) + " 枚の図まで。結果とまとめの図を優先し、"
        "その図の要点を述べている文を高々 1 つ選んで true にする。ほかの図では付けない。それ以外は false。\n"
        "- 文を書き換えない・並べ替えない。plate と sentence は与えた番号をそのまま返す。\n"
        "- 出力は beats の列（各要素 = plate・sentence・focus・emphasis）。\n\n"
        + UNTRUSTED_SOURCE_NOTICE
        + "\n\n[図と読み上げの文と部品の表]\n"
        + json.dumps(payload, ensure_ascii=False)
    )


def _choices_of(response: Any, entries: list[dict]) -> dict[tuple[int, int], dict] | None:
    """応答を ``{(plate, sentence): {"focus": [...], "emphasis": bool}}`` に。形が崩れていれば None。"""
    if isinstance(response, BaseModel):
        data = response.model_dump()
    elif isinstance(response, dict):
        data = response
    else:
        return None
    beats = data.get("beats")
    if not isinstance(beats, list):
        return None
    out: dict[tuple[int, int], dict] = {}
    for item in beats:
        if isinstance(item, BaseModel):
            item = item.model_dump()
        if not isinstance(item, dict):
            continue
        pi, si = item.get("plate"), item.get("sentence")
        if isinstance(pi, bool) or isinstance(si, bool) or not isinstance(pi, int) or not isinstance(si, int):
            continue
        if not (0 <= pi < len(entries)) or not (0 <= si < len(entries[pi]["sentences"])):
            continue  # 範囲外の番号は無視
        if (pi, si) in out:
            continue  # 同じ文の 2 回目以降は無視（最初の 1 つ）
        focus = item.get("focus")
        out[(pi, si)] = {
            "focus": [k for k in focus if isinstance(k, str)] if isinstance(focus, list) else [],
            "emphasis": item.get("emphasis") is True,
        }
    return out


def build_direction(
    plates_rows: list[dict],
    *,
    user_id: str | None,
    document_id: str | None,
    model: str | None = None,
    structured_fn: Callable[..., Any] | None = None,
) -> tuple[dict, bool]:
    """承認済みの図の行の列（``order`` 順）から §17.3 の ``direction`` を作る。

    戻り値は ``(direction, degraded)``。``degraded`` は AI の呼び出しが失敗した・形が崩れていて
    演出なしで作ったとき True。部品が 1 つも無い（選ぶ候補が無い）ときは AI を呼ばず演出なし・False。
    """
    try:
        entries = _plate_entries(plates_rows)
    except Exception:  # noqa: BLE001
        logger.warning("visual explainer direction: entries failed document=%s", document_id, exc_info=True)
        return {"version": DIRECTION_VERSION, "plates": []}, True
    if not any(e["targets"] and e["sentences"] for e in entries):
        return _direction_from(entries, {}), False
    try:
        content = _build_prompt(entries)
        with usage_context(FEATURE_DIRECTION, user_id=user_id or None, document_id=document_id or None):
            response = structured_call(
                content,
                DirectionLLMWire,
                structured_fn=structured_fn or generate_text_with_structured_output,
                model=model,
                degraded=None,
                log_label="visual explainer direction",
            )
        choices = _choices_of(response, entries)
    except Exception:  # noqa: BLE001 — 演出の失敗で動画を止めない
        logger.warning("visual explainer direction failed document=%s", document_id, exc_info=True)
        choices = None
    if choices is None:
        return _direction_from(entries, {}), True
    return _direction_from(entries, choices), False
