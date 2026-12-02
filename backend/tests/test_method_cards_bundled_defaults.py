"""手法のカード — 同梱 JSON から concession / serves を読み時に補う（指揮側 e・実 DB 不使用）。

Phase 1 より前に取り込まれた同梱カードの本文には欄が無い。DB には書かず、本文に欄が無いときだけ同梱 JSON の値を
既定値として使う。教員が本文に欄を書いていれば（空でも）本文が勝つ。同梱に無いキーは補わない。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.method_cards import bundled_defaults, store  # noqa: E402

BUNDLE = json.loads((BACKEND / "library_common" / "method_cards.json").read_text(encoding="utf-8"))


def _bundled_entry():
    for entry in BUNDLE:
        mc = entry["body"]["method_card"]
        if mc.get("serves") and mc.get("concession"):
            return entry
    raise AssertionError("同梱に serves / concession を持つカードがない")


ENTRY = _bundled_entry()
SEED = ENTRY["seed_key"]
OLD_BODY = {k: v for k, v in ENTRY["body"]["method_card"].items() if k not in ("serves", "concession")}


def test_missing_fields_are_filled_from_bundle():
    row = store.card_row({"id": "e1", "candidate_key": SEED, "name": "n", "body": {"method_card": OLD_BODY}})
    mc = row["method_card"]
    assert mc["serves"] == ENTRY["body"]["method_card"]["serves"]
    assert mc["concession"] == ENTRY["body"]["method_card"]["concession"]
    assert "serves" not in OLD_BODY  # 入力は変えない


def test_frozen_row_is_filled_too():
    row = store.frozen_card_row({
        "id": "e1", "candidate_key": SEED, "latest_version_no": 2,
        "content": {"name": "n", "body": {"method_card": OLD_BODY}},
    })
    assert row["method_card"]["serves"] == ENTRY["body"]["method_card"]["serves"]


def test_body_wins_even_when_empty():
    body = dict(OLD_BODY, serves=[], concession="")
    mc = store.card_row({"id": "e1", "candidate_key": SEED, "name": "n", "body": {"method_card": body}})["method_card"]
    assert mc["serves"] == [] and mc["concession"] == ""
    body2 = dict(OLD_BODY, serves=["strategy:own"])
    mc2 = store.card_row({"id": "e1", "candidate_key": SEED, "name": "n", "body": {"method_card": body2}})["method_card"]
    assert mc2["serves"] == ["strategy:own"]
    assert mc2["concession"] == ENTRY["body"]["method_card"]["concession"]


def test_unknown_key_is_not_filled():
    mc = bundled_defaults.with_bundled_defaults("mc|named|not-in-bundle", {"level": "named"})
    assert "serves" not in mc and "concession" not in mc


def test_bundle_is_read_once():
    bundled_defaults.bundled_fields.cache_clear()
    bundled_defaults.bundled_fields()
    bundled_defaults.bundled_fields()
    assert bundled_defaults.bundled_fields.cache_info().misses == 1
