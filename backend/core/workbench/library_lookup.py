"""作業台から共通ライブラリを読む（読み取り専用・決定論・埋め込みを呼ばない）。

S1 所見 5・S2-F4: 部品を作る場面から共通ライブラリが見えず、「同じものがあるか」を知る手段が
無かった。S1 所見 4: 枠を作る場面で、軸の手がかり（ライブラリの確定済みの項目）が見えなかった。

- **確定済み・生きた項目だけ**（``review_status='confirmed'`` かつ ``status='active'``）。候補は
  学習者に届けない（概念レジストリ KR2）。教員向けの類似検索（``/api/admin/library/entries/similar``）
  は埋め込みを呼ぶので使わない。
- 照合は 3 つの決定論の規則（どれも数を返さない。一致の理由を語彙で返す）:
  ``same_name``（正規化したラベルの完全一致 — 名前と別名）/ ``name_overlap``（名前・別名が
  語として相手の文に現れる — ``alias_matching`` の語境界付き照合。部分文字列一致は使わない）/
  ``same_form``（部品の内容の LaTeX と、式の項目の一致した形が同じ骨格）。
- 返すのは名前・種別のラベル・要約の先頭だけ（作った人・出所の論文は返さない）。
"""

from __future__ import annotations

import logging
import re
from typing import Any, Iterable, Mapping, Sequence

from sqlalchemy import text as sa_text

logger = logging.getLogger(__name__)

MATCH_SAME_NAME = "same_name"
MATCH_NAME_OVERLAP = "name_overlap"
MATCH_SAME_FORM = "same_form"
MATCH_REASON_LABELS: dict[str, str] = {
    MATCH_SAME_NAME: "名前（別名）が同じ",
    MATCH_NAME_OVERLAP: "名前が語として重なる",
    MATCH_SAME_FORM: "式の形が同じ",
}
_ORDER = (MATCH_SAME_NAME, MATCH_SAME_FORM, MATCH_NAME_OVERLAP)

#: 照合結果の上限・一覧の上限（手がかりの一覧は名前の列挙だけ）。
MAX_MATCHES = 8
MAX_LISTED = 80
#: 語として照合に使うラベルの最短の長さ（正規化後）。短い記号（``f`` など）で当てない。
MIN_OVERLAP_LABEL_CHARS = 3

FACT_NO_MATCH = "共通ライブラリ（確定済みの項目）には、まだ似た項目がありません。"
FACT_EMPTY_LIBRARY = "共通ライブラリには、まだ確定済みの項目がありません。"

_INLINE_MATH_RE = re.compile(r"\$([^$]+)\$")


def _normalize(value: Any) -> str:
    from core.atlas_gaps.schema import normalize_label

    return normalize_label(str(value or ""))


def _strip_prefix(name: str) -> str:
    """ペルソナ試験の接頭辞（``[S1] `` など）を照合からだけ外す（表示はそのまま）。"""
    return re.sub(r"^\s*\[[^\]]{1,8}\]\s*", "", name or "")


def _mentions(text: str, label: str) -> bool:
    if not text or not label:
        return False
    try:
        from episteme_graph.agents.alias_matching import text_mentions_alias
    except Exception:  # noqa: BLE001 — src が無い環境では語の照合を諦める（同名・同形だけ）
        return False
    return text_mentions_alias(text, label)


_ASCII_WORD_RE = re.compile(r"[A-Za-z][A-Za-z\-]{3,}")
#: 語の重なりに数えない一般的な英単語（固有名・専門語だけで当てる）。
_STOP_WORDS = frozenset({"with", "from", "that", "this", "theory", "model", "equation", "formula", "definition"})


def _ascii_words(text: str) -> set[str]:
    """4 文字以上の英字の語（小文字）。固有名（Kaiser・Horndeski など）の重なりを見る。"""
    return {w.casefold() for w in _ASCII_WORD_RE.findall(str(text or "")) if w.casefold() not in _STOP_WORDS}


def _latex_candidates(text: str) -> list[str]:
    raw = str(text or "")
    found = [m.group(1) for m in _INLINE_MATH_RE.finditer(raw)]
    if not found and ("\\" in raw or "=" in raw):
        found = [raw]
    return found


def _skeleton_digest(latex: str) -> str:
    try:
        from core.library import equation_skeleton as es
    except Exception:  # noqa: BLE001
        return ""
    result = es.skeleton(latex)
    return result.digest if es.is_substantial(result) else ""


def match_entries(
    entries: Sequence[Mapping[str, Any]],
    *,
    name: str,
    statement: str = "",
    limit: int = MAX_MATCHES,
) -> list[dict]:
    """確定済みの項目の並びから、部品の名前・内容に似たものを選ぶ（純関数）。

    ``entries`` の各要素は ``{id, name, entry_type, entry_type_label, summary, labels: [..],
    form_latex}``。戻り値は ``[{entry_id, name, entry_type_label, summary, reasons, reason_labels}]``
    （理由の強い順 → 名前の順）。
    """
    query_name = _strip_prefix(str(name or ""))
    query_norm = _normalize(query_name)
    query_text = " ".join(x for x in (query_name, str(statement or "")) if x)
    query_digests = {d for d in (_skeleton_digest(x) for x in _latex_candidates(statement)) if d}
    # 英字の固有名（Horndeski など）は名前だけでなく内容からも拾う（第 3 周 M6: 内容に書いた語で当たらなかった）。
    query_words = _ascii_words(query_text)
    out: list[dict] = []
    for entry in entries:
        labels = [str(entry.get("name") or "")] + [str(x) for x in entry.get("labels") or []]
        labels = [_strip_prefix(x) for x in labels if x]
        norms = {_normalize(x) for x in labels if _normalize(x)}
        reasons: list[str] = []
        if query_norm and query_norm in norms:
            reasons.append(MATCH_SAME_NAME)
        if query_digests and entry.get("form_latex"):
            if _skeleton_digest(str(entry.get("form_latex"))) in query_digests:
                reasons.append(MATCH_SAME_FORM)
        if MATCH_SAME_NAME not in reasons and query_text:
            for label in labels:
                if len(_normalize(label)) < MIN_OVERLAP_LABEL_CHARS:
                    continue
                # 項目の名前（別名）が、部品の名前・内容に語として現れる。逆向き（部品の名前が項目の名前に
                # 含まれる）は使わない — 日本語には語の境目が無く「雑音」が「ガウス雑音」に当たるため。
                if _mentions(query_text, label) or (_ascii_words(label) & query_words):
                    reasons.append(MATCH_NAME_OVERLAP)
                    break
        if not reasons:
            continue
        reasons = [r for r in _ORDER if r in reasons]
        out.append(
            {
                "entry_id": str(entry.get("id") or ""),
                "name": str(entry.get("name") or ""),
                "entry_type_label": str(entry.get("entry_type_label") or ""),
                "summary": " ".join(str(entry.get("summary") or "").split())[:160],
                "reasons": reasons,
                "reason_labels": [MATCH_REASON_LABELS[r] for r in reasons],
            }
        )
    out.sort(key=lambda m: (_ORDER.index(m["reasons"][0]), m["name"]))
    return out[: max(0, int(limit))]


def load_confirmed_entries(session: Any) -> list[dict]:
    """確定済み・生きた項目（名前・種別・要約・別名・式の一致した形）。読めなければ空。"""
    try:
        from core.library import schema as library_schema

        rows = session.execute(
            sa_text(
                """
                SELECT e.id::text AS id, e.name, e.entry_type, e.summary,
                       e.body->>'matched_form_latex' AS form_latex,
                       COALESCE(
                           (SELECT array_agg(l.label ORDER BY l.label)
                              FROM library_entry_labels l
                             WHERE l.entry_id = e.id AND l.kind IN ('alternate', 'hidden')
                               AND COALESCE(l.status, 'active') <> 'dismissed'),
                           ARRAY[]::text[]
                       ) AS labels
                  FROM library_entries e
                 WHERE e.review_status = 'confirmed' AND e.status = 'active'
                 ORDER BY e.name
                """
            )
        ).mappings().fetchall()
    except Exception:  # noqa: BLE001 — 表の無い環境・列の違いは「無い」として続ける
        logger.debug("workbench library lookup unavailable", exc_info=True)
        try:
            session.rollback()
        except Exception:  # noqa: BLE001
            pass
        return []
    out = []
    for r in rows or []:
        entry_type = str(r.get("entry_type") or "")
        out.append(
            {
                "id": str(r.get("id") or ""),
                "name": str(r.get("name") or ""),
                "entry_type": entry_type,
                "entry_type_label": library_schema.ENTRY_TYPE_LABELS.get(entry_type, ""),
                "summary": str(r.get("summary") or ""),
                "form_latex": str(r.get("form_latex") or ""),
                "labels": [str(x) for x in (r.get("labels") or []) if x],
            }
        )
    return out


def listing(entries: Iterable[Mapping[str, Any]], *, limit: int = MAX_LISTED) -> list[dict]:
    """手がかりの一覧（名前と種別のラベルだけ）。"""
    out = []
    for entry in entries:
        out.append({"name": str(entry.get("name") or ""), "entry_type_label": str(entry.get("entry_type_label") or "")})
        if len(out) >= limit:
            break
    return out


__all__ = [
    "FACT_EMPTY_LIBRARY",
    "FACT_NO_MATCH",
    "MATCH_REASON_LABELS",
    "listing",
    "load_confirmed_entries",
    "match_entries",
]
