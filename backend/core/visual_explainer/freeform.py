"""論文の図解 — AI が自由に描いた図（SVG）の入口。

設計: ``docs/features/paper_visual_explainer_design.md`` §21（PV3 の改訂 — 2026-12-13 オーナー裁定）。

「特有の概念」の図は閉じた部品ではなく AI が描いた SVG を持つ。SVG を保存してよい形にするのは
**ここの :func:`clean_svg` だけ**で、中身は教材図スタジオのサニタイザ
（``core/teaching_figures/sanitizer.py`` — 要素と属性の許可リスト・外部参照と script の拒否・viewBox 必須）を
そのまま使う。サニタイザを通らない SVG は保存しない（``schema.FreeformSpec`` が保存の前に必ず通す）。

図の中の文字（``<text>`` / ``<tspan>`` / ``<title>`` / ``<desc>``）は :func:`svg_texts` で取り出し、
機械検査（内部 ID・禁止語・数値）と独立照合に渡す。マークアップそのものは検査の対象にしない。
"""

from __future__ import annotations

from typing import Any

from core.teaching_figures.sanitizer import SvgRejected, sanitize_svg

#: 自由描画の SVG の上限（バイト）。
FREEFORM_SVG_MAX_BYTES = 120_000
#: 図に描かれているものの説明（alt）の上限。
FREEFORM_ALT_MAX_CHARS = 200

_TEXT_TAGS = frozenset({"text", "tspan", "title", "desc"})


def clean_svg(source: Any) -> str:
    """SVG を保存・配信できる形に直して返す。通らなければ ``SvgRejected``（``.reason`` は事実文）。"""
    return sanitize_svg(str(source or ""), max_bytes=FREEFORM_SVG_MAX_BYTES).svg


def svg_texts(svg: Any) -> list[str]:
    """SVG の中の文字（出現順・空白だけのものは除く）。読めない SVG は空。"""
    raw = str(svg or "")
    if not raw.strip():
        return []
    try:
        from lxml import etree

        parser = etree.XMLParser(resolve_entities=False, no_network=True, huge_tree=False)
        root = etree.fromstring(raw.encode("utf-8"), parser=parser)
    except Exception:  # noqa: BLE001 — 読めない SVG の文字は無いものとして扱う（保存は clean_svg が止める）
        return []
    out: list[str] = []
    for node in root.iter():
        tag = node.tag
        if not isinstance(tag, str):
            continue
        local = tag.rsplit("}", 1)[-1]
        if local not in _TEXT_TAGS:
            continue
        for piece in (node.text, node.tail if local == "tspan" else None):
            text = " ".join(str(piece or "").split())
            if text:
                out.append(text)
    return out


__all__ = [
    "FREEFORM_ALT_MAX_CHARS",
    "FREEFORM_SVG_MAX_BYTES",
    "SvgRejected",
    "clean_svg",
    "svg_texts",
]
