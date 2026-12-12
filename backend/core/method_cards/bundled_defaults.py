"""手法のカード — 同梱 JSON から ``concession`` / ``serves`` と絵（``sketch`` / ``picture``）を読み時に補う。

同梱の取り込み（``core/library/seed.py``）は既存の行を上書きしないので、Phase 1 より前に取り込まれた手法のカードの
本文には ``concession`` / ``serves`` の欄が無い。DB には書かず、**本文に欄が無い（キー自体が無い）同梱由来のカード**
（``candidate_key`` = ``mc|…`` で引ける）に限り、同梱 JSON の値を既定値として使う。

- 教員が本文に欄を書いていればそちらが勝つ（空の列・空文字を明示した場合も本文が勝つ）。
- 補う入口はここ 1 箇所で、``core/method_cards/store.py`` のカードの行の組み立て（下書き・凍結版の両方）だけが呼ぶ。
  教員向け・学習者向けの読み手はどちらもその行を読む。
- 同梱 JSON の読み込みはプロセス内で 1 回（``lru_cache``）。読めなければ何も補わない（fail-soft）。

**絵（§24 SK6）**: 下絵・絵の部品を直しても、同梱の取り込みは既存の行を上書きしないので既存の DB に届かない。
:func:`pictures_follow_bundle` が真の行（同梱由来・候補のまま・凍結版なし・人が本文を編集していない）に限り、
本文の ``card.sketch`` / ``card.picture`` を同梱 JSON のものに置き換えた写しを読み時に使う（DB には書かない）。

「人が本文を編集していない」は次で判定する（確かに言える条件だけ。欠けていれば補わない側に倒す）:

- ``library_entries.body`` を書き換える経路は ``core.library.store.create_entry`` と ``update_entry`` だけで、
  ``update_entry`` は必ず ``revision`` を 1 進め ``updated_by`` を書く（他の UPDATE は status・review_status・
  latest_version_no・domain_key・standardization_status だけを書き、本文に触れない）。
- 同梱の取り込みは ``create_entry(created_by="bundled_import")`` で、作った直後は ``revision = 1``・
  ``updated_by = created_by``。

よって ``created_by == "bundled_import"`` かつ ``revision == 1`` かつ ``updated_by`` が空か ``"bundled_import"`` の行は、
作られてから一度も本文（名前・別名・要約を含む）が編集されていない。名前だけを直した行も ``revision`` が進むので補わない
（本文を区別できないため、補わない側に倒す）。凍結版の読み口（``frozen_card_row``）は絵を補わない（凍結版の本文が勝つ）。

FastAPI / LLM / DB を import しない。
"""

from __future__ import annotations

import copy
import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping

logger = logging.getLogger(__name__)

#: 補う欄（攻略の型のライブラリ Phase 1 で手法のカードに足した 2 欄）。
DEFAULTED_FIELDS: tuple[str, ...] = ("concession", "serves")
#: 同梱に従わせる絵の欄（``body.method_card.card`` の中・§24 SK6）。
PICTURE_FIELDS: tuple[str, ...] = ("sketch", "picture")
#: 同梱の取り込みの目印（``core.library.seed.SEED_CREATED_BY`` と同じ値 — テストで固定）。
SEED_CREATED_BY = "bundled_import"
#: 同梱由来の手法のカードの ``candidate_key`` の接頭辞（``vocab.SEED_KEY_PREFIX`` と同じ値 — テストで固定）。
SEED_KEY_PREFIX = "mc|"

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


@lru_cache(maxsize=1)
def bundled_pictures() -> dict[str, dict[str, Any]]:
    """``{seed_key: {"sketch": …|None, "picture": …|None}}``（同梱の全カード）。プロセス内で 1 回だけ読む。"""
    out: dict[str, dict[str, Any]] = {}
    for name in BUNDLE_FILES:
        try:
            entries = json.loads((BUNDLE_DIR / name).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001 — 同梱が読めなければ補わない
            logger.warning("method_cards: bundled pictures unavailable: %s", name, exc_info=True)
            continue
        for entry in entries if isinstance(entries, list) else []:
            if not isinstance(entry, Mapping):
                continue
            seed_key = str(entry.get("seed_key") or "").strip()
            body = entry.get("body") if isinstance(entry.get("body"), Mapping) else {}
            method_card = body.get("method_card") if isinstance(body.get("method_card"), Mapping) else {}
            card = method_card.get("card") if isinstance(method_card.get("card"), Mapping) else {}
            if seed_key:
                out[seed_key] = {f: card.get(f) for f in PICTURE_FIELDS}
    return out


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def pictures_follow_bundle(entry: Mapping[str, Any] | None) -> bool:
    """この ``library_entries`` の行の絵を同梱 JSON に従わせてよいか（§24 SK6）。

    すべて満たすときだけ真: 同梱由来（``candidate_key`` が ``mc|…`` で同梱にある）・候補のまま
    （``review_status == "candidate"``）・凍結版なし（``latest_version_no == 0``）・同梱の取り込みが作った
    （``created_by == "bundled_import"``）・一度も編集されていない（``revision == 1`` かつ ``updated_by`` が空か
    ``"bundled_import"``）。列が欠けている行は判定できないので偽。
    """
    if not isinstance(entry, Mapping):
        return False
    seed_key = str(entry.get("candidate_key") or "").strip()
    if not seed_key.startswith(SEED_KEY_PREFIX) or seed_key not in bundled_pictures():
        return False
    if str(entry.get("review_status") or "") != "candidate":
        return False
    if _as_int(entry.get("latest_version_no")) != 0:
        return False
    if str(entry.get("created_by") or "") != SEED_CREATED_BY:
        return False
    if _as_int(entry.get("revision")) != 1:
        return False
    if "updated_by" not in entry or str(entry.get("updated_by") or "") not in ("", SEED_CREATED_BY):
        return False
    return True


def with_bundled_pictures(seed_key: Any, method_card: Mapping[str, Any]) -> dict:
    """``card.sketch`` / ``card.picture`` を同梱 JSON のものにそろえた写しを返す（入力は変えない）。

    同梱に下絵があれば下絵を、絵の部品があれば絵の部品を置き、同梱に無い方は本文からも外す
    （カード 1 枚に絵の手段は 1 つ）。呼ぶ前に :func:`pictures_follow_bundle` で行を確かめること。
    """
    out = dict(method_card or {})
    pictures = bundled_pictures().get(str(seed_key or "").strip())
    if pictures is None or not isinstance(out.get("card"), Mapping):
        return out
    card = dict(out["card"])
    for field in PICTURE_FIELDS:
        value = pictures.get(field)
        if value:
            card[field] = copy.deepcopy(value)
        else:
            card.pop(field, None)
    out["card"] = card
    return out


def with_bundled_defaults(
    seed_key: Any, method_card: Mapping[str, Any] | None, *, entry: Mapping[str, Any] | None = None
) -> dict:
    """本文（``method_card``）に欄が無いときだけ、同梱 JSON の値を補った写しを返す（入力は変えない）。

    ``entry``（``library_entries`` の行）を渡し、:func:`pictures_follow_bundle` が真のときだけ、絵も同梱にそろえる。
    ``entry`` を渡さない呼び出し（凍結版の読み口など）は絵に触れない。
    """
    card = dict(method_card or {})
    defaults = bundled_fields().get(str(seed_key or "").strip())
    for field, value in (defaults or {}).items():
        if field not in card:
            card[field] = list(value) if isinstance(value, list) else value
    if entry is not None and pictures_follow_bundle(entry):
        card = with_bundled_pictures(seed_key, card)
    return card


__all__ = [
    "BUNDLE_FILES",
    "DEFAULTED_FIELDS",
    "PICTURE_FIELDS",
    "SEED_CREATED_BY",
    "bundled_fields",
    "bundled_pictures",
    "pictures_follow_bundle",
    "with_bundled_defaults",
    "with_bundled_pictures",
]
