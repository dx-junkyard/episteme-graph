"""紹介の枠の語彙・上限・項目の正規化（正本）。

設計書: ``docs/features/reading_path_design.md`` §4。FastAPI / sqlalchemy を import しない純関数。
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from core.label_vocab import SHARED_SCOPE_LABELS
from core.text_hygiene import strip_control_sequences

VISIBILITY_PRIVATE = "private"
VISIBILITY_GROUP = "group"
VISIBILITY_PUBLIC = "public"
VISIBILITIES = (VISIBILITY_PRIVATE, VISIBILITY_GROUP, VISIBILITY_PUBLIC)

#: 宛先の表示（既存の開示範囲の語彙の正本 ``label_vocab.SHARED_SCOPE_LABELS`` を使う — 訳語表を増やさない）。
VISIBILITY_LABELS = SHARED_SCOPE_LABELS

STATUS_ACTIVE = "active"
STATUS_RETIRED = "retired"
STATUSES = (STATUS_ACTIVE, STATUS_RETIRED)

ITEM_HEADING = "heading"
ITEM_PAPER = "paper"

LOOK_SECTION = "section"
LOOK_EQUATION = "equation"
LOOK_KINDS = (LOOK_SECTION, LOOK_EQUATION)

MAX_ITEMS = 40
MAX_QUESTIONS = 3
MAX_TITLE = 120
MAX_INTRO = 1000
MAX_WHY = 300
MAX_QUESTION = 300
MAX_DIRECTION = 120
MAX_HEADING = 120

# 読み手に出す事実文（RP3 / 項目の開ける状態）。
FACT_NOT_VISIBLE = "この論文は閲覧できません。"
FACT_PROCESSING = "この論文はまだ解析中です。解析が終わると議論を開けます。"
FACT_FAILED = "この論文は解析に失敗しているため、議論を開けません。"
FACT_MISSING = "この論文は見つかりません。"
FACT_LOOK_AT_GONE = "見る所は、いまの解析結果では見つかりません。"

OPEN_STATE_OPEN = "open"
OPEN_STATE_PROCESSING = "processing"
OPEN_STATE_FAILED = "failed"
OPEN_STATE_NOT_VISIBLE = "not_visible"


class ReadingPathValidationError(ValueError):
    """入力が語彙・上限に合わない（route は 422 にする）。"""


def clean_text(value: Any, *, limit: int) -> str:
    """制御文字を落とし、空白を畳み、上限で切る。"""
    if value is None:
        return ""
    text = strip_control_sequences(str(value))
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text[:limit]


def canonical_uuid(value: Any) -> str | None:
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError, AttributeError):
        return None


def normalize_visibility(value: Any) -> str:
    text = str(value or VISIBILITY_PRIVATE).strip()
    if text not in VISIBILITIES:
        raise ReadingPathValidationError("宛先は「非公開（自分のみ）・グループ限定・公開（全体）」のいずれかです。")
    return text


def normalize_look_at(value: Any) -> dict | None:
    """見る所の参照だけを取り出す（ラベルはここでは付けない = RP4。サーバが論文層から付ける）。"""
    if not isinstance(value, dict):
        return None
    kind = str(value.get("kind") or "").strip()
    if kind not in LOOK_KINDS:
        return None
    section_id = clean_text(value.get("section_id"), limit=200)
    equation_id = clean_text(value.get("equation_id"), limit=200)
    if kind == LOOK_SECTION and not section_id:
        return None
    if kind == LOOK_EQUATION and not equation_id:
        return None
    out: dict[str, str] = {"kind": kind}
    if section_id:
        out["section_id"] = section_id
    if kind == LOOK_EQUATION:
        out["equation_id"] = equation_id
    return out


def normalize_items(raw: Any) -> list[dict]:
    """順序つきの列を正規化する。語彙外の要素は 422（黙って落とさない）。"""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ReadingPathValidationError("項目は配列で渡してください。")
    if len(raw) > MAX_ITEMS:
        raise ReadingPathValidationError(f"項目は {MAX_ITEMS} 個までです。")
    out: list[dict] = []
    for entry in raw:
        if not isinstance(entry, dict):
            raise ReadingPathValidationError("項目の形が読めません。")
        kind = str(entry.get("kind") or "").strip()
        if kind == ITEM_HEADING:
            text = clean_text(entry.get("text"), limit=MAX_HEADING)
            if not text:
                raise ReadingPathValidationError("段の見出しが空です。")
            out.append({"kind": ITEM_HEADING, "text": text})
            continue
        if kind != ITEM_PAPER:
            raise ReadingPathValidationError("項目の種類は「段」か「論文」です。")
        document_id = canonical_uuid(entry.get("document_id"))
        if not document_id:
            raise ReadingPathValidationError("論文の項目に論文が選ばれていません。")
        questions_raw = entry.get("questions") or []
        if not isinstance(questions_raw, list):
            raise ReadingPathValidationError("問いは配列で渡してください。")
        questions = [clean_text(q, limit=MAX_QUESTION) for q in questions_raw]
        questions = [q for q in questions if q]
        if len(questions) > MAX_QUESTIONS:
            raise ReadingPathValidationError(f"問いは 1 項目に {MAX_QUESTIONS} 個までです。")
        item: dict[str, Any] = {
            "kind": ITEM_PAPER,
            "document_id": document_id,
            "why": clean_text(entry.get("why"), limit=MAX_WHY),
            "look_at": normalize_look_at(entry.get("look_at")),
            "questions": questions,
            "direction": clean_text(entry.get("direction"), limit=MAX_DIRECTION),
        }
        out.append(item)
    return out


def paper_document_ids(items: list[dict]) -> list[str]:
    """項目が指す論文（順序つき・重複なし）。"""
    seen: list[str] = []
    for item in items or []:
        if isinstance(item, dict) and item.get("kind") == ITEM_PAPER:
            doc_id = str(item.get("document_id") or "")
            if doc_id and doc_id not in seen:
                seen.append(doc_id)
    return seen


def open_state_for_status(status: Any) -> str:
    """documents.status → 読み手の開ける状態。"""
    text = str(status or "").strip()
    if text == "completed":
        return OPEN_STATE_OPEN
    if text == "failed":
        return OPEN_STATE_FAILED
    return OPEN_STATE_PROCESSING


def fact_for_open_state(state: str) -> str:
    return {
        OPEN_STATE_PROCESSING: FACT_PROCESSING,
        OPEN_STATE_FAILED: FACT_FAILED,
        OPEN_STATE_NOT_VISIBLE: FACT_NOT_VISIBLE,
    }.get(state, "")
