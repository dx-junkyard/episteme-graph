"""手法のカード — 型の読み取りの機械検査（項目単位で落とす・非 LLM・§4.3 / §21.3）。

設計: ``docs/features/method_cards_design.md`` §21.3。

落とす理由: 持ち手が材料に無い・重複 / 族が語彙に無い（``other`` を含む）/ 型がその族の語彙に無く
``unspecified`` でもない / ``evidence_quote`` が渡した材料の逐語でない（空白を正規化した部分文字列）。
落ちた項目だけを返し、他は通す。FastAPI / LLM / DB を import しない純関数。
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from core.method_cards import schema, vocab

REASON_UNKNOWN_HANDLE = "材料表に無い持ち手、または同じ持ち手の 2 つ目です。"
REASON_UNKNOWN_FAMILY = "族が一覧にありません。"
REASON_UNKNOWN_KIND = "型がその族の一覧にありません。"
REASON_QUOTE_NOT_VERBATIM = "根拠の引用が材料の逐語ではありません。"


def _family_keys() -> set[str]:
    from core.theory_modules.schema import ICON_FAMILIES

    return {fam for fam, _verb in ICON_FAMILIES}


def normalize_space(text: Any) -> str:
    return " ".join(str(text or "").split())


def _resolve_kind(family: str, kind: str) -> str | None:
    """``kind`` → 型のキー（``unspecified`` は ``""``）。その族の語彙に無ければ ``None``。"""
    text = kind.strip()
    if not text or text == schema.KIND_UNSPECIFIED:
        return ""
    candidates = [text] if "." in text else [f"{family}.{text}"]
    for key in candidates:
        row = vocab.kind_row(key)
        if row is not None and row[1] == family:
            return row[0]
    return None


def quote_is_verbatim(quote: Any, texts: Iterable[Any]) -> bool:
    needle = normalize_space(quote)
    if len(needle) < schema.KIND_QUOTE_MIN_CHARS:
        return False
    return any(needle in normalize_space(text) for text in texts or [])


def validate_readings(
    items: Iterable[Mapping[str, Any]],
    material: Mapping[str, Any],
    *,
    allowed_handles: Iterable[str] | None = None,
) -> tuple[list[dict], list[dict]]:
    """``(通った項目, 落ちた項目)``。

    通った項目 = ``{handle, family, kind_key, evidence_quote, analysis_family, step_ids}``（``kind_key`` は
    ``unspecified`` のとき ``""``）。落ちた項目 = ``{handle, reason}``。``allowed_handles`` はその束の持ち手。
    """
    handles: Mapping[str, Mapping[str, Any]] = material.get("handles") or {}
    allowed = set(allowed_handles) if allowed_handles is not None else set(handles)
    families = _family_keys()
    accepted: list[dict] = []
    dropped: list[dict] = []
    used: set[str] = set()
    for raw in items or []:
        handle = str((raw or {}).get("handle") or "").strip()
        family = str((raw or {}).get("family") or "").strip()
        kind = str((raw or {}).get("kind") or "").strip()
        quote = normalize_space((raw or {}).get("evidence_quote"))

        if handle not in handles or handle not in allowed or handle in used:
            dropped.append({"handle": handle, "reason": REASON_UNKNOWN_HANDLE})
            continue
        if family not in families:
            dropped.append({"handle": handle, "reason": REASON_UNKNOWN_FAMILY})
            continue
        kind_key = _resolve_kind(family, kind)
        if kind_key is None:
            dropped.append({"handle": handle, "reason": REASON_UNKNOWN_KIND})
            continue
        if not quote_is_verbatim(quote, handles[handle].get("texts") or []):
            dropped.append({"handle": handle, "reason": REASON_QUOTE_NOT_VERBATIM})
            continue
        used.add(handle)
        accepted.append({
            "handle": handle,
            "family": family,
            "kind_key": kind_key,
            "evidence_quote": quote,
            "analysis_family": str(handles[handle].get("analysis_family") or ""),
            "step_ids": list(handles[handle].get("step_ids") or []),
        })
    return accepted, dropped


__all__ = [
    "REASON_QUOTE_NOT_VERBATIM",
    "REASON_UNKNOWN_FAMILY",
    "REASON_UNKNOWN_HANDLE",
    "REASON_UNKNOWN_KIND",
    "normalize_space",
    "quote_is_verbatim",
    "validate_readings",
]
