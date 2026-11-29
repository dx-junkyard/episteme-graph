"""作業台で論文を呼ぶ題（純関数。S3 第 2 周: ファイル名が題として出る・同じ題の論文が 2 行並ぶ）。

- 題がファイル名そのもの（``arXiv-2508.06322v2``）か空のときは、arXiv のメタデータの写し
  （``paper_discovery_arxiv_metadata_cache`` の題）を使う。写しが無ければファイル名のまま。
- 読める論文の中で同じ題が 2 本以上あるときだけ、題の後ろに「（TeX 版・取り込み 2026-07-02）」を添える
  （同じ論文の別の取り込み = 別 document。形式の言い方は ``identity_links.document_format_label`` が正本）。
"""

from __future__ import annotations

import re
from typing import Any, Mapping, Sequence

_FILENAME_LIKE_RE = re.compile(r"^arxiv[-_ ]?\d{4}\.\d{4,5}(v\d+)?(\.(tar\.gz|tgz|pdf))?$", re.IGNORECASE)


def _date(value: Any) -> str:
    if hasattr(value, "date"):
        try:
            return value.date().isoformat()
        except Exception:  # noqa: BLE001
            pass
    text = str(value or "")
    return text[:10] if len(text) >= 10 else ""


def looks_like_filename(title: str, filename: str = "") -> bool:
    t = " ".join(str(title or "").split())
    if not t:
        return True
    stem = re.sub(r"\.(tar\.gz|tgz|pdf)$", "", str(filename or ""), flags=re.IGNORECASE)
    return t == str(filename or "") or (bool(stem) and t == stem) or bool(_FILENAME_LIKE_RE.match(t))


def display_titles(rows: Sequence[Mapping[str, Any]], arxiv_titles: Mapping[str, str] | None = None) -> dict[str, str]:
    """``rows`` = ``[{id, title, filename, source_url, created_at, arxiv_id}]`` → ``{id: 表示する題}``。"""
    from core.deliberation.identity_links import document_format_label

    arxiv_titles = arxiv_titles or {}
    base: dict[str, str] = {}
    for r in rows:
        doc = str(r.get("id") or "")
        title = " ".join(str(r.get("title") or "").split())
        filename = str(r.get("filename") or "")
        if looks_like_filename(title, filename):
            cached = " ".join(str(arxiv_titles.get(str(r.get("arxiv_id") or ""), "")).split())
            title = cached or title or filename
        base[doc] = title
    counts: dict[str, int] = {}
    for t in base.values():
        counts[t.casefold()] = counts.get(t.casefold(), 0) + 1
    out: dict[str, str] = {}
    for r in rows:
        doc = str(r.get("id") or "")
        title = base[doc]
        if title and counts.get(title.casefold(), 0) > 1:
            hint = [x for x in (document_format_label(r.get("filename"), r.get("source_url")), "取り込み " + _date(r.get("created_at")) if _date(r.get("created_at")) else "") if x]
            if hint:
                title = f"{title}（{'・'.join(hint)}）"
        out[doc] = title
    return out


__all__ = ["display_titles", "looks_like_filename"]
