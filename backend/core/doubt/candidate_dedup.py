"""台帳の LLM 候補列（scope_candidates / falsification_candidates）の追記で、同じ内容の候補を重ねない（IK-1179）。

候補の worker は再抽出（管理画面の明示リフレッシュ・analyzed_at の巻き戻し）のたびに
``列 = 列 || 新候補`` で追記していた。候補の ``candidate_id`` は毎回 uuid4 で新しく振られる
（システム採番 — これは正しい）ので、同じ提案が ID だけ違う別行として並び、教員の画面に
同じ候補が 2 度 3 度出た。却下（dismissed）した候補も、同じ内容が再抽出されると候補に戻っていた。

規則: 追記の前に、候補の**内容**（提案の欄を正規化した文）の hash で既存（status を問わない）と
同じ追記の中の重複を除く。ID・作成時刻・確信度・理由・逐語の根拠は内容に含めない
（同じ提案を言い直しただけの別行を作らない）。DB・LLM を import しない。
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from typing import Any, Iterable

#: 検証スコープ候補の内容の欄（4 軸）。
SCOPE_CANDIDATE_CONTENT_FIELDS: tuple[str, ...] = ("condition", "domain", "precision", "system")
#: 反証条件候補の内容の欄。
FALSIFICATION_CANDIDATE_CONTENT_FIELDS: tuple[str, ...] = ("statement", "kind")

_SPACE_RE = re.compile(r"\s+")
_TRAILING_PUNCT = " 。．.、,;；:："


def normalize_content_text(value: Any) -> str:
    """比較用の正規化（NFKC・大文字小文字・空白の畳み・末尾の句読点）。"""
    text = unicodedata.normalize("NFKC", str(value or ""))
    text = _SPACE_RE.sub(" ", text).strip().casefold()
    return text.rstrip(_TRAILING_PUNCT).strip()


def candidate_content_key(candidate: Any, fields: Iterable[str]) -> str:
    """候補の内容の hash（欄名つき・正規化済み）。全欄が空なら空文字。"""
    if not isinstance(candidate, dict):
        return ""
    values = {f: normalize_content_text(candidate.get(f)) for f in fields}
    if not any(values.values()):
        return ""
    material = json.dumps(values, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def new_candidates_only(
    existing: Any,
    new: list[dict],
    fields: Iterable[str],
) -> tuple[list[dict], int]:
    """``new`` から、既存の列（status を問わない）と同じ内容・同じ追記内の重複を除く。

    戻り値は ``(追記する候補, 除いた件数)``。内容が全欄空の候補は比べず残す（判断材料が無い）。
    """
    fields = tuple(fields)
    rows = existing
    if isinstance(rows, str):
        try:
            rows = json.loads(rows)
        except (TypeError, ValueError):
            rows = []
    if not isinstance(rows, list):
        rows = []
    seen = {key for key in (candidate_content_key(r, fields) for r in rows) if key}
    kept: list[dict] = []
    skipped = 0
    for candidate in new or []:
        key = candidate_content_key(candidate, fields)
        if key and key in seen:
            skipped += 1
            continue
        if key:
            seen.add(key)
        kept.append(candidate)
    return kept, skipped


__all__ = [
    "FALSIFICATION_CANDIDATE_CONTENT_FIELDS",
    "SCOPE_CANDIDATE_CONTENT_FIELDS",
    "candidate_content_key",
    "new_candidates_only",
    "normalize_content_text",
]
