"""読む順の注記を、その論文の議論の面に出す（reading_path_design.md §13・RP-N1〜N3）。

指導者が読む順の項目に書いた「なぜ読むか」・問い・探す方向は、読む順の一覧の中でしか読めなかった。
論文を別の入口（論文の海・検索）から開いた若手には届かず、「この論文の値は後の論文で数え直された」
のような指導者の注記が、当の論文の議論で見えなかった（LQG 周回 C3）。

* RP-N1: 出すのは**本人に宛てられた**読む順（``store.list_readable``）の、**その論文の項目**だけ。
  論文の閲覧権限は呼び出し側（document 直付けの議論のゲート）が確かめ済みであること。
* RP-N2: 注記は指導者の文であって論文の本文ではない。画面でもプロンプトでも出どころを分けて示す。
* RP-N3: 読み取り専用・保存しない・LLM を呼ばない・数を出さない。
"""

from __future__ import annotations

from typing import Any

from core.reading_paths.schema import ITEM_PAPER

MAX_NOTES = 3
NOTE_TEXT_MAX = 600
QUESTIONS_MAX = 3

#: 画面の区画の見出しと添え書き（JS に書き写さない。DTO の ``heading`` / ``sub`` を描く）。
NOTES_HEADING = "紹介された読む順での注記"
NOTES_SUB = "指導者がこの論文について書いたものです。論文の本文ではありません。"

#: 議論の system 末尾に足す区画（RP-N2）。
NOTES_PROMPT_HEADER = "[指導者が「紹介された読む順」に書いた、この論文への注記]"
NOTES_PROMPT_INSTRUCTION = (
    "これは指導者が書いた注記で、論文の本文ではありません。"
    "注記が、この論文の主張を後の研究が訂正・批判していると述べているときは、"
    "問いがその主張に関わるかぎり、「指導者の注記によると」と出どころを言って触れてください。"
    "注記に書かれていないことを注記として述べないでください。"
)


def _clip(value: object, limit: int = NOTE_TEXT_MAX) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def notes_for_document(
    paths: list[dict], document_id: str, *, author_labels: dict[str, str] | None = None
) -> list[dict]:
    """読める読む順（新しい順）から、``document_id`` の項目の注記を最大 ``MAX_NOTES`` 件。

    なぜ読むか・問い・探す方向のどれも無い項目は出さない。同じ読む順に同じ論文が 2 度あれば先の 1 つ。
    """
    target = str(document_id or "").strip()
    if not target:
        return []
    labels = author_labels or {}
    out: list[dict] = []
    for path in paths or []:
        for item in path.get("items") or []:
            if not isinstance(item, dict) or item.get("kind") != ITEM_PAPER:
                continue
            if str(item.get("document_id") or "") != target:
                continue
            why = _clip(item.get("why"))
            direction = _clip(item.get("direction"))
            questions = [_clip(q, 300) for q in (item.get("questions") or []) if str(q or "").strip()][:QUESTIONS_MAX]
            if not (why or direction or questions):
                continue
            out.append(
                {
                    "path_title": _clip(path.get("title"), 120),
                    "author_label": str(labels.get(str(path.get("owner_id") or ""), "") or ""),
                    "why": why,
                    "questions": questions,
                    "direction": direction,
                }
            )
            break
        if len(out) >= MAX_NOTES:
            break
    return out


def load_notes(session: Any, *, user_id: str, document_id: str) -> list[dict]:
    """本人に宛てられた読む順から、この論文への注記を読む（SELECT のみ）。"""
    from core.account_display import fetch_display_labels, label_or_unregistered
    from core.reading_paths import store

    paths = store.list_readable(session, user_id=user_id)
    target = str(document_id or "")
    paths = [
        p for p in paths
        if any(isinstance(i, dict) and str(i.get("document_id") or "") == target for i in (p.get("items") or []))
    ]
    if not paths:
        return []
    owner_ids = sorted({str(p.get("owner_id") or "") for p in paths if p.get("owner_id")})
    try:
        raw = fetch_display_labels(session, owner_ids)
    except Exception:  # 表示名が引けなくても注記は出す
        raw = {}
    labels = {oid: label_or_unregistered(raw.get(oid)) for oid in owner_ids}
    return notes_for_document(paths, target, author_labels=labels)


def opening_section(notes: list[dict]) -> dict | None:
    """開幕画面の区画（注記が無ければ None = キーごと出さない）。"""
    if not notes:
        return None
    return {"heading": NOTES_HEADING, "sub": NOTES_SUB, "notes": notes}


def prompt_block(notes: list[dict]) -> str:
    """議論の system 末尾に足す区画（注記が無ければ空文字）。問いは載せない（なぜ読むか・探す方向だけ）。"""
    lines: list[str] = []
    for note in notes or []:
        body = " ".join(part for part in (note.get("why"), note.get("direction")) if part)
        if body:
            lines.append(f"- {body}")
    if not lines:
        return ""
    return "\n".join([NOTES_PROMPT_HEADER, *lines, NOTES_PROMPT_INSTRUCTION])
