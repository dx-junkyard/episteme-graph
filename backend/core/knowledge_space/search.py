"""知識の空間 — 決定論の検索（非LLM・``docs/features/knowledge_space_design.md`` §4.2）。

- 対象は索引の点すべて（ライブラリのエントリ = 名前・別名・1 行の説明 / 凍結版の地図のノード名 /
  読める論文の題）。索引は ``builder.build_index`` が読める論文だけで組んだもの（KS3）。
- 順は 正規化の完全一致 → 部分一致 → 2 文字の重なり（重なりの多い順）。同じ段の中は 種類の段 → 名前。
- ``find_candidates`` は対話（talk）からも呼ぶ公開の純関数。

FastAPI / sqlalchemy / LLM を import しない。
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any, Mapping

from core.knowledge_space import builder, schema

TIER_EXACT = 0
#: 名前・別名の部分一致（説明文の部分一致より前に並べる — 第 2 周 X5）。
TIER_PARTIAL = 1
TIER_PARTIAL_LINE = 2
TIER_BIGRAM = 3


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
    if any(query in text for text in names) or any(len(n) >= 2 and n in query for n in names):
        return TIER_PARTIAL, 0
    if any(query in text for text in lines):
        return TIER_PARTIAL_LINE, 0
    grams = _bigrams(query)
    if not grams:
        return None
    overlap = max((len(grams & _bigrams(text)) for text in names + lines), default=0)
    # 2 文字の重なりは、問い合わせの 2 文字組の過半が重なるときだけ当てる（「ループ」→「リープフロッグ法」・
    # 「繰り込み」→「平均化（N 回）」のような 1 組だけの重なりを出さない — 第 2 周 X5）。
    return (TIER_BIGRAM, -overlap) if overlap * 2 > len(grams) else None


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
            where = str((index.get("nodes") or {}).get(ref, {}).get("_where") or "")
            if where:
                # 分野の点はどの地図か（分野の名前・領域）を添える（第 2 周 X5）。
                dto["where"] = where
            out.append(dto)
    return out


#: 発話を語に割る（第 1 周 B4）。ASCII の語（2 字以上）と、ひらがな・記号で区切った漢字・カタカナの
#: 連なり（2 字以上）。ひらがなは語に数えない（「ループの話」→「ループ」「話」ではなく「ループ」）。
#: マニュアル検索の n-gram（``help_kb.index.tokenize_cjk_ngrams``）は 2 字の重なりで拾うため、
#: 名前の照合には緩すぎる（「ループ」→「リープフロッグ」）。語の切り方はここに 1 つだけ置く。
_ASCII_TERM_RE = re.compile(r"[0-9A-Za-z][0-9A-Za-z_\-]+")
_CJK_TERM_RE = re.compile(r"[゠-ヿ一-鿿㐀-䶿ｦ-ﾟ々〆ヵヶー]{2,}")
TERM_LIMIT = 12


def message_terms(text: Any) -> list[str]:
    """発話 → 照合に使う語（正規化済み・出現順・重複なし・``TERM_LIMIT`` 語まで）。"""
    raw = unicodedata.normalize("NFKC", str(text or ""))
    found: list[tuple[int, str]] = []
    for m in _ASCII_TERM_RE.finditer(raw):
        found.append((m.start(), m.group(0)))
    for m in _CJK_TERM_RE.finditer(raw):
        found.append((m.start(), m.group(0)))
    out: list[str] = []
    for _pos, term in sorted(found):
        q = normalize(term)
        if len(q) >= 2 and q not in out:
            out.append(q)
        if len(out) >= TERM_LIMIT:
            break
    return out


def _term_score(node: Mapping[str, Any], terms: list[str]) -> tuple[int, int] | None:
    """語ごとの照合（完全一致・部分一致だけ。2 文字の重なりは使わない）。``(段, -当たった語の数)``。"""
    names, lines = _texts(node)
    best = None
    hits = 0
    for term in terms:
        if term in names:
            tier = TIER_EXACT
        elif any(term in text for text in names) or any(len(n) >= 2 and n in term for n in names):
            tier = TIER_PARTIAL
        elif any(term in text for text in lines):
            tier = TIER_PARTIAL_LINE
        else:
            continue
        hits += 1
        best = tier if best is None else min(best, tier)
    return (best, -hits) if best is not None else None


def find_candidates_for_message(index: Mapping[str, Any], message: Any, *,
                                limit: int = schema.SEARCH_LIMIT) -> list[dict]:
    """対話の発話に近い点（発話全体の照合 + 語ごとの照合を合わせる・決定論）。

    発話全体を 1 つの問い合わせにすると、長い日本語の文は部分一致せず 2 文字の重なりに落ちる
    （第 1 周 B4）。語ごとの照合を先に、全体の照合（従来の ``find_candidates``）を後に並べる。
    """
    terms = message_terms(message)
    scored = []
    for ref, node in (index.get("nodes") or {}).items():
        score = _term_score(node, terms) if terms else None
        if score is not None:
            scored.append((score, -node["level"], node["name"], ref))
    scored.sort()
    refs: list[str] = [ref for *_rest, ref in scored]
    q = normalize(message)
    if q:
        whole = []
        for ref, node in (index.get("nodes") or {}).items():
            s = score_node(node, q)
            if s is not None and s[0] != TIER_BIGRAM:
                whole.append((s, -node["level"], node["name"], ref))
        whole.sort()
        refs.extend(ref for *_rest, ref in whole if ref not in refs)
    out = []
    for ref in refs[: max(0, int(limit))]:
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


__all__ = ["find_candidates", "find_candidates_for_message", "message_terms", "normalize", "score_node", "search"]
