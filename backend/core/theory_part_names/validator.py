"""部品の短い名前 — 機械検査（項目単位で落とす・非 LLM）。

設計: ``docs/features/theory_architecture_diagram_design.md`` §12.4。

落とす理由: 持ち手が素材に無い / 空 / 長さ超過 / 改行 / 内部 ID の形 / 素材に無い数字 / 記号だけ /
同じ操作内の重複（2 つ目以降）/ 見送り済みと同じ文字列。落ちた項目だけを返し、他は通す。
"""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping

from core.display_projection import INTERNAL_ID_TOKEN_RE
from core.theory_modules.schema import contains_internal_id
from core.theory_part_names import schema
from core.theory_part_names.material import numbers_in

_WORD_CHAR_RE = re.compile(r"[ぁ-んァ-ヶ一-龥a-zA-Z]{2,}")


def validate_names(
    items: Iterable[Mapping[str, Any]],
    material: Mapping[str, Any],
    *,
    dismissed: Mapping[str, set[str]] | None = None,
) -> tuple[list[dict], list[dict]]:
    """``(通った項目, 落ちた項目)``。通った項目は ``{handle, part_key, part_kind, name}``。

    落ちた項目は ``{handle, name, reason}``。``items`` の各要素は ``{handle, name}``。
    """
    handles = material.get("handles") or {}
    allowed_numbers = numbers_in(material.get("allowed_text"))
    dismissed = dismissed or {}
    accepted: list[dict] = []
    dropped: list[dict] = []
    used_names: set[str] = set()
    used_handles: set[str] = set()

    for raw in items or []:
        handle = str((raw or {}).get("handle") or "").strip()
        original = str((raw or {}).get("name") or "")
        name = schema.clean_name(original)

        def _drop(reason: str) -> None:
            dropped.append({"handle": handle, "name": name, "reason": reason})

        if handle not in handles or handle in used_handles:
            _drop(schema.REASON_UNKNOWN_HANDLE)
            continue
        if not name:
            _drop(schema.REASON_EMPTY)
            continue
        if "\n" in original.strip() or "\r" in original.strip():
            _drop(schema.REASON_MULTILINE)
            continue
        if len(name) > schema.NAME_MAX_CHARS:
            _drop(schema.REASON_TOO_LONG.format(limit=schema.NAME_MAX_CHARS))
            continue
        if contains_internal_id(name) or INTERNAL_ID_TOKEN_RE.search(name):
            _drop(schema.REASON_INTERNAL_ID)
            continue
        if not _WORD_CHAR_RE.search(name):
            _drop(schema.REASON_SYMBOL_ONLY)
            continue
        if numbers_in(name) - allowed_numbers:
            _drop(schema.REASON_UNSUPPORTED_NUMBER)
            continue
        folded = name.casefold()
        if folded in used_names:
            _drop(schema.REASON_DUPLICATE)
            continue
        part_key = handles[handle]["part_key"]
        if folded in dismissed.get(part_key, set()):
            _drop(schema.REASON_DISMISSED)
            continue
        used_names.add(folded)
        used_handles.add(handle)
        accepted.append({
            "handle": handle,
            "part_key": part_key,
            "part_kind": handles[handle]["part_kind"],
            "name": name,
        })
    return accepted, dropped
