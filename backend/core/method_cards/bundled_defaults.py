"""手法のカード — 同梱 JSON から ``concession`` / ``serves`` を読み時に補う（攻略の型のライブラリ Phase 1 の後追い）。

同梱の取り込み（``core/library/seed.py``）は既存の行を上書きしないので、Phase 1 より前に取り込まれた手法のカードの
本文には ``concession`` / ``serves`` の欄が無い。DB には書かず、**本文に欄が無い（キー自体が無い）同梱由来のカード**
（``candidate_key`` = ``mc|…`` で引ける）に限り、同梱 JSON の値を既定値として使う。

- 教員が本文に欄を書いていればそちらが勝つ（空の列・空文字を明示した場合も本文が勝つ）。
- 補う入口はここ 1 箇所で、``core/method_cards/store.py`` のカードの行の組み立て（下書き・凍結版の両方）だけが呼ぶ。
  教員向け・学習者向けの読み手はどちらもその行を読む。
- 同梱 JSON の読み込みはプロセス内で 1 回（``lru_cache``）。読めなければ何も補わない（fail-soft）。

FastAPI / LLM / DB を import しない。
"""

from __future__ import annotations

import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

logger = logging.getLogger(__name__)

#: 補う欄（攻略の型のライブラリ Phase 1 で手法のカードに足した 2 欄）。
DEFAULTED_FIELDS: tuple[str, ...] = ("concession", "serves")

BUNDLE_DIR = Path(__file__).resolve().parent.parent.parent / "library_common"
BUNDLE_FILES: tuple[str, ...] = ("method_cards.json", "method_cards_named.json")


@lru_cache(maxsize=1)
def bundled_fields() -> dict[str, dict[str, Any]]:
    """``{seed_key: {concession?, serves?}}``（同梱 JSON に欄があるものだけ）。プロセス内で 1 回だけ読む。"""
    out: dict[str, dict[str, Any]] = {}
    for name in BUNDLE_FILES:
        try:
            entries = json.loads((BUNDLE_DIR / name).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 — 同梱が読めなければ補わない
            logger.warning("method_cards: bundled defaults unavailable: %s", name, exc_info=True)
            continue
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, Mapping):
                continue
            seed_key = str(entry.get("seed_key") or "").strip()
            body = entry.get("body") if isinstance(entry.get("body"), Mapping) else {}
            card = body.get("method_card") if isinstance(body.get("method_card"), Mapping) else {}
            fields = {f: card[f] for f in DEFAULTED_FIELDS if f in card}
            if seed_key and fields:
                out[seed_key] = fields
    return out


def with_bundled_defaults(seed_key: Any, method_card: Mapping[str, Any] | None) -> dict:
    """本文（``method_card``）に欄が無いときだけ、同梱 JSON の値を補った写しを返す（入力は変えない）。"""
    card = dict(method_card or {})
    defaults = bundled_fields().get(str(seed_key or "").strip())
    if not defaults:
        return card
    for field, value in defaults.items():
        if field not in card:
            card[field] = list(value) if isinstance(value, list) else value
    return card


__all__ = ["BUNDLE_FILES", "DEFAULTED_FIELDS", "bundled_fields", "with_bundled_defaults"]
