"""手法のカード — 手順・族からカードの参照を返す**唯一の解決器**（MC3・§8.1 / §20.2）。

設計: ``docs/features/method_cards_design.md`` §4.1（解決の順）/ §8.1 / §20.2。

- 戻り値は参照 ``{card_key, level, name, mark}`` だけ（説明文を載せない = MC3）。各面の DTO はこの参照を
  additive に足し、カードの中身は ``GET /api/admin/method-cards/{card_key}`` で引く。
- Phase 1 は DB を読まない（語彙だけ）。§4.1 の 1（名前のある手法）と 3（結び付け）は Phase 2 以降。
  順は 2（語 → 型・完全一致）→ 4（族）→ 5（``other`` / 語彙に無い族は ``None`` = MC11）。
- **§4.1 の順はここにだけ書く**。理論モジュール DTO の ``method_card`` は全部この関数を通す（テストで固定）。

FastAPI / sqlalchemy / LLM を import しない。``core.theory_modules.schema`` は関数の中で遅延 import する
（``core.theory_modules.builder`` がこのモジュールを import するため、循環を避ける）。
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

from core.method_cards import vocab


def _family_keys() -> set[str]:
    from core.theory_modules.schema import ICON_FAMILIES

    return {fam for fam, _verb in ICON_FAMILIES}


def card_ref_for_family(family: Any) -> dict | None:
    """族のカードの参照。``other`` と語彙に無い族は ``None``（ボタンにしない = MC11）。"""
    from core.theory_modules.schema import icon_family_label

    key = str(family or "").strip()
    if not key or key not in _family_keys():
        return None
    return {
        "card_key": vocab.card_key_for_family(key),
        "level": vocab.LEVEL_FAMILY,
        "name": icon_family_label(key),
        "mark": None,
    }


def card_ref_for_kind(kind_key: Any) -> dict | None:
    """型のカードの参照（語彙に無ければ ``None``）。"""
    row = vocab.kind_row(kind_key)
    if row is None:
        return None
    kind, _family, label, mark = row
    return {
        "card_key": vocab.card_key_for_kind(kind),
        "level": vocab.LEVEL_KIND,
        "name": label,
        "mark": mark,
    }


def card_ref_for_operation(operation: Any, family: Any) -> dict | None:
    """手順 1 つ（操作の語 + 族）からカードの参照（§4.1 の 2 → 4 → 5）。

    語 → 型は完全一致だけ（部分文字列で決めない）。型の族と手順の族が食い違うときは型を採らず族へ落とす
    （族の読み直しは Phase 2 の教員の確定でだけ反映する）。
    """
    fam = str(family or "").strip()
    op = str(operation or "").strip()
    kind = vocab.OPERATION_TO_KIND.get(op)
    if kind:
        row = vocab.kind_row(kind)
        if row is not None and row[1] == fam:
            return card_ref_for_kind(kind)
    return card_ref_for_family(fam)


def card_refs_for_members(members: Iterable[Mapping[str, Any]]) -> list[dict | None]:
    """手順の列（``{operation, family}`` の dict）→ 参照の列（同じ順・同じ長さ。N+1 にしない一括版）。"""
    return [
        card_ref_for_operation((member or {}).get("operation"), (member or {}).get("family"))
        for member in members or []
    ]


__all__ = [
    "card_ref_for_family",
    "card_ref_for_kind",
    "card_ref_for_operation",
    "card_refs_for_members",
]
