"""知識の空間 — 決定論の検索（非LLM・``docs/features/knowledge_space_design.md`` §4.2）。

- 対象は索引の点すべて（ライブラリのエントリ = 名前・別名・1 行の説明 / 凍結版の地図のノード名 /
  読める論文の題）。索引は ``builder.build_index`` が読める論文だけで組んだもの（KS3）。
- 順は 正規化の完全一致 → 部分一致 → 2 文字の重なり（重なりの多い順）。同じ段の中は 種類の段 → 名前。
- ``find_candidates`` は対話（talk）からも呼ぶ公開の純関数。

FastAPI / sqlalchemy / LLM を import しない。
"""

from __future__ import annotations

import unicodedata
from typing import Any, Mapping

from core.knowledge_space import builder, schema

TIER_EXACT = 0
TIER_PARTIAL = 1
TIER_BIGRAM = 2


def normalize(text: Any) -> str:
    """照合用の正規化（NFKC → casefold → 空白と ``$`` を除く）。"""
    value = unicodedata.normalize("NFKC", str(text or "")).casefold()
    return "".join(ch for ch in value if not ch.isspace() and ch != "$")


def _bigrams(text: str) -> set[str]:
    return {text[i:i + 2] for i in range(len(text) - 1)}


def _texts(node: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    """``(名前・別名, 1 行の説明)`` の正規化済みの列。"""
    names = [normalize(node.get("name"))] + [normalize(a) for a in node.get("_aliases") or []]
    lines = [normalize(node.get("line"))]
    return [n for n in names if n], [l for l in lines if l]


def score_node(node: Mapping[str, Any], query: str) -> tuple[int, int] | None:
    """``(段, -重なり)``。当たらなければ ``None``。``query`` は正規化済み。"""
    if not query:
        return None
    names, lines = _texts(node)
    if query in names:
        return TIER_EXACT, 0
    if any(query in text for text in names + lines) or any(len(n) >= 2 and n in query for n in names):
        return TIER_PARTIAL, 0
    grams = _bigrams(query)
    if not grams:
        return None
    overlap = max((len(grams & _bigrams(text)) for text in names + lines), default=0)
    return (TIER_BIGRAM, -overlap) if overlap > 0 else None


def find_candidates(index: Mapping[str, Any], query: Any, *, limit: int = schema.SEARCH_LIMIT) -> list[dict]:
    """問い合わせに近い点の DTO（``facts`` / ``open`` を除く）の列。決定論・``limit`` 件まで。"""
    q = normalize(query)
    if not q:
        return []
    scored = []
    for ref, node in (index.get("nodes") or {}).items():
        score = score_node(node, q)
        if score is not None:
            scored.append((score, -node["level"], node["name"], ref))
    scored.sort()
    out = []
    for _score, _level, _name, ref in scored[: max(0, int(limit))]:
        dto = builder.node_dto(index, ref)
        if dto is not None:
            out.append(dto)
    return out


def search(index: Mapping[str, Any], query: Any) -> dict:
    """``{results, fact?}``（``fact`` は 0 件のときだけ）。"""
    results = find_candidates(index, query)
    dto: dict = {"results": results}
    if not results:
        dto["fact"] = schema.FACT_SEARCH_NONE
    return dto


__all__ = ["find_candidates", "normalize", "score_node", "search"]
