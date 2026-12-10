"""手法のカードの下絵 — 同梱の直しを読み時に届ける（``method_cards_design.md`` §24 SK6・実 DB 不使用）。

同梱由来・候補のまま・凍結版なし・人が本文を編集していない行だけ、``card.sketch`` / ``card.picture`` を同梱 JSON の
ものにそろえる。人が編集した行・凍結版の読み口・判定に要る列が欠けた行は本文が勝つ。DB には書かない。
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
for _path in (str(BACKEND), str(BACKEND.parent / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.library import seed as library_seed  # noqa: E402
from core.method_cards import bundled_defaults, store, vocab  # noqa: E402

BUNDLE = json.loads((BACKEND / "library_common" / "method_cards.json").read_text(encoding="utf-8"))


def _entry_with(field: str) -> dict:
    for entry in BUNDLE:
        if entry["body"]["method_card"]["card"].get(field):
            return entry
    raise AssertionError(f"同梱に {field} を持つカードがない")


SKETCH_ENTRY = _entry_with("sketch")
SEED = SKETCH_ENTRY["seed_key"]
NEW_SKETCH = SKETCH_ENTRY["body"]["method_card"]["card"]["sketch"]
OLD_SKETCH = {"type": "two_forms", "labels": {"form_a": "古い"}, "options": {}}


def _old_body() -> dict:
    body = copy.deepcopy(SKETCH_ENTRY["body"]["method_card"])
    body["card"]["sketch"] = copy.deepcopy(OLD_SKETCH)
    return body


def _row(**overrides) -> dict:
    row = {
        "id": "e1",
        "candidate_key": SEED,
        "name": SKETCH_ENTRY["name"],
        "body": {"method_card": _old_body()},
        "review_status": "candidate",
        "latest_version_no": 0,
        "revision": 1,
        "created_by": "bundled_import",
        "updated_by": "bundled_import",
    }
    row.update(overrides)
    return row


def test_constants_match_their_sources():
    assert bundled_defaults.SEED_CREATED_BY == library_seed.SEED_CREATED_BY
    assert bundled_defaults.SEED_KEY_PREFIX == vocab.SEED_KEY_PREFIX


def test_untouched_bundled_candidate_follows_bundle_sketch():
    mc = store.card_row(_row())["method_card"]
    assert mc["card"]["sketch"] == NEW_SKETCH
    assert "picture" not in mc["card"]


def test_input_row_is_not_modified():
    row = _row()
    before = copy.deepcopy(row)
    store.card_row(row)
    assert row == before


def test_updated_by_null_still_counts_as_untouched():
    assert store.card_row(_row(updated_by=None))["method_card"]["card"]["sketch"] == NEW_SKETCH


@pytest.mark.parametrize(
    "overrides",
    [
        {"revision": 2},  # 人が本文（名前・要約を含む）を編集した
        {"updated_by": "11111111-1111-1111-1111-111111111111"},
        {"created_by": "11111111-1111-1111-1111-111111111111"},  # 人が作った（AI の原案など）
        {"created_by": None},
        {"review_status": "confirmed"},  # 確定した
        {"review_status": "dismissed"},
        {"latest_version_no": 1},  # 凍結版がある
        {"candidate_key": "mc|kind|not_in_bundle.nope"},
        {"candidate_key": "cand|x"},
    ],
)
def test_human_touched_or_frozen_rows_keep_their_body(overrides):
    row = store.card_row(_row(**overrides))
    if row is None:  # candidate_key がカードでない形
        return
    assert row["method_card"]["card"]["sketch"] == OLD_SKETCH


@pytest.mark.parametrize("missing", ["revision", "created_by", "updated_by", "latest_version_no", "review_status"])
def test_rows_without_the_columns_are_not_touched(missing):
    row = _row()
    del row[missing]
    assert store.card_row(row)["method_card"]["card"]["sketch"] == OLD_SKETCH


def test_frozen_reader_never_follows_bundle():
    row = store.frozen_card_row({
        "id": "e1", "candidate_key": SEED, "latest_version_no": 1,
        "content": {"name": "n", "review_status": "confirmed", "body": {"method_card": _old_body()}},
    })
    assert row["method_card"]["card"]["sketch"] == OLD_SKETCH


def test_bundle_picture_replaces_sketch_and_vice_versa():
    picture_entry = _entry_with("picture")
    body = copy.deepcopy(picture_entry["body"]["method_card"])
    body["card"].pop("picture")
    body["card"]["sketch"] = copy.deepcopy(OLD_SKETCH)
    mc = store.card_row(_row(candidate_key=picture_entry["seed_key"], body={"method_card": body}))["method_card"]
    assert mc["card"]["picture"] == picture_entry["body"]["method_card"]["card"]["picture"]
    assert "sketch" not in mc["card"]


def test_concession_and_serves_defaults_are_unchanged():
    entry = next(e for e in BUNDLE if e["body"]["method_card"].get("serves"))
    body = {k: v for k, v in entry["body"]["method_card"].items() if k not in ("serves", "concession")}
    # 人が編集した行でも、欄が無ければ従来どおり補う（絵の補いとは別の規則）。
    mc = store.card_row({"id": "e1", "candidate_key": entry["seed_key"], "name": "n", "body": {"method_card": body},
                         "revision": 3, "created_by": "someone"})["method_card"]
    assert mc["serves"] == entry["body"]["method_card"]["serves"]
    assert mc["card"] == body["card"]


def test_with_bundled_defaults_without_entry_leaves_pictures():
    mc = bundled_defaults.with_bundled_defaults(SEED, _old_body())
    assert mc["card"]["sketch"] == OLD_SKETCH


def test_card_sql_selects_the_columns_the_check_needs():
    for column in ("revision", "created_by", "updated_by", "latest_version_no", "review_status"):
        assert column in store._CARD_SQL


def test_store_still_writes_nothing():
    src = (BACKEND / "core" / "method_cards" / "bundled_defaults.py").read_text(encoding="utf-8")
    for word in ("sqlalchemy", "session.execute", "INSERT INTO", "DELETE FROM"):
        assert word not in src
