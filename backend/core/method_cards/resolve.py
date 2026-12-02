"""手法のカード — 手順・族からカードの参照を返す**唯一の解決器**（MC3・§8.1 / §20.2）。

設計: ``docs/features/method_cards_design.md`` §4.1（解決の順）/ §8.1 / §20.2。

- 戻り値は参照 ``{card_key, level, name, mark}`` だけ（説明文を載せない = MC3）。各面の DTO はこの参照を
  additive に足し、カードの中身は ``GET /api/admin/method-cards/{card_key}`` で引く。
- DB を読まない（語彙と、呼び出し側が渡す読み取り・結び付けだけ）。順は ``card_ref_for_step`` の docstring。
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


def card_ref_for_named(row: Mapping[str, Any] | None) -> dict | None:
    """名前のある手法のカードの参照（§22.1）。``row`` はカードの行（``store.card_row``）か結び付け
    （``named_links.link_row``）。印は親の型の印をそのまま使う（親が族なら ``None``）。形が違えば ``None``。
    """
    if not isinstance(row, Mapping):
        return None
    card_key = str(row.get("card_key") or "").strip()
    parsed = vocab.parse_card_key(card_key)
    if parsed is None or parsed[0] != vocab.LEVEL_NAMED:
        return None
    method_card = row.get("method_card") if isinstance(row.get("method_card"), Mapping) else {}
    parent = str(row.get("parent") or method_card.get("parent") or "").strip()
    parent_parsed = vocab.parse_card_key(parent)
    mark = None
    if parent_parsed is not None and parent_parsed[0] == vocab.LEVEL_KIND:
        kind = vocab.kind_row(parent_parsed[1])
        mark = kind[3] if kind else None
    return {
        "card_key": card_key,
        "level": vocab.LEVEL_NAMED,
        "name": str(row.get("name") or ""),
        "mark": mark,
        "parent_card_key": parent if parent_parsed is not None else "",
    }


def kind_level_ref(ref: Mapping[str, Any] | None) -> dict | None:
    """参照を族・型の段に戻す（名前のある手法なら親の型か族の参照。凡例・主役の印が使う）。

    名前のある手法の参照の ``link`` が候補なら ``reading: candidate``、確定なら ``reading: None``。
    """
    if not isinstance(ref, Mapping):
        return None
    if ref.get("level") != vocab.LEVEL_NAMED:
        return dict(ref)
    parsed = vocab.parse_card_key(ref.get("parent_card_key"))
    if parsed is None:
        return None
    level, rest = parsed
    base = card_ref_for_kind(rest) if level == vocab.LEVEL_KIND else card_ref_for_family(rest)
    if base is None:
        return None
    return {**base, "reading": "candidate" if ref.get("link") == "candidate" else None}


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


def reading_kind_key(reading: Mapping[str, Any] | None) -> str:
    """読み取りの型のキー（語彙にあり、読み取りの族に属するときだけ。外れていれば ``""``）。

    語彙から外した型の行は残すが、行き先には使わない（族のカードへ落とす = MC11）。
    """
    if not isinstance(reading, Mapping):
        return ""
    row = vocab.kind_row(reading.get("kind_key"))
    if row is None or row[1] != str(reading.get("family") or "").strip():
        return ""
    return row[0]


def reading_family(reading: Mapping[str, Any] | None) -> str:
    """読み取りの族（語彙の族・``other`` 以外のときだけ。外れていれば ``""``）。"""
    if not isinstance(reading, Mapping):
        return ""
    fam = str(reading.get("family") or "").strip()
    return fam if fam in _family_keys() else ""


def card_ref_for_step(
    operation: Any,
    family: Any,
    reading: Mapping[str, Any] | None = None,
    link: Mapping[str, Any] | None = None,
    *,
    include_candidate: bool = True,
) -> dict | None:
    """手順 1 つ（操作の語 + 解析の族 + 型の読み取り + 名前のある手法の結び付け）からカードの参照（§4.1 / §22.3）。

    **順はここにだけ書く**: 確定の結び付け（名前のある手法）→ 確定の読み取り → 語 → 候補の結び付け →
    候補の読み取り（候補はどちらも教員の画面だけ・``include_candidate``）→ 族。戻り値の参照に
    ``reading``（``confirmed`` / ``candidate`` / ``None``）を足し、名前のある手法の参照には ``link``
    （``confirmed`` / ``candidate``）も足す。

    - 確定の読み取りは族の読み直しも含めて行き先を変える（型が無ければ読み取った族のカード）。
    - 候補の読み取りは型があるときだけ行き先にする（族だけの候補は族を変えない — 解析の族のカードへ）。
    - 結び付けは行き先だけを変え、族は変えない（族の実効値は理論モジュールの builder が読み取りだけから決める）。
    - ``family`` は解析の族。``other`` で読み取りも結び付けも無ければ ``None``（MC11）。
    """
    link_status = str((link or {}).get("status") or "").strip() if isinstance(link, Mapping) else ""
    if link_status == "confirmed":
        named = card_ref_for_named(link)
        if named is not None:
            return {**named, "reading": None, "link": "confirmed"}
    status = str((reading or {}).get("status") or "").strip() if isinstance(reading, Mapping) else ""
    if status == "confirmed" and reading_family(reading):
        kind = reading_kind_key(reading)
        ref = card_ref_for_kind(kind) if kind else card_ref_for_family(reading_family(reading))
        if ref is not None:
            return {**ref, "reading": "confirmed"}
    base = card_ref_for_operation(operation, family)
    if base is not None and base.get("level") == vocab.LEVEL_KIND:
        return {**base, "reading": None}
    if include_candidate and link_status == "candidate":
        named = card_ref_for_named(link)
        if named is not None:
            return {**named, "reading": None, "link": "candidate"}
    if include_candidate and status == "candidate" and reading_family(reading):
        kind = reading_kind_key(reading)
        if kind:
            ref = card_ref_for_kind(kind)
            if ref is not None:
                return {**ref, "reading": "candidate"}
    if base is None:
        return None
    return {**base, "reading": None}


def _parent_ref(ref: Mapping[str, Any]) -> dict | None:
    """参照の 1 つ上の段（名前のある手法 → 親の型か族 / 型 → 族 / 族 → ``None``）。"""
    level = ref.get("level")
    if level == vocab.LEVEL_NAMED:
        base = kind_level_ref(ref)
        return {k: base[k] for k in ("card_key", "level", "name", "mark")} if base else None
    if level == vocab.LEVEL_KIND:
        parsed = vocab.parse_card_key(ref.get("card_key"))
        row = vocab.kind_row(parsed[1]) if parsed else None
        return card_ref_for_family(row[1]) if row else None
    return None


def learner_card_ref_for_step(
    operation: Any,
    family: Any,
    reading: Mapping[str, Any] | None = None,
    link: Mapping[str, Any] | None = None,
    *,
    frozen: Mapping[str, Any] | Iterable[str],
) -> dict | None:
    """学習者向けの参照（Phase 4・MC-O1）: 候補を含めず、**凍結版のあるカード**に解決できたときだけ返す。

    順は ``card_ref_for_step(..., include_candidate=False)``（確定の結び付け → 確定の読み取り → 語 → 族）。
    当たったカードに凍結版が無ければ 1 つ上の段（名前のある手法 → 型 → 族）へ落とし、どこにも凍結版が
    無ければ ``None``（ボタンを出さない = MC11）。戻り値は ``{card_key, level, name, mark}`` だけ
    （``reading`` / ``link`` の状態は学習者に出さない — 確定済みしか使わないので区別が無い）。

    ``frozen`` は凍結版のあるカードのキーの集合、または ``{card_key: row}``（``row["name"]`` があれば
    見出しを凍結版の名前にする）。
    """
    names: Mapping[str, Any] = frozen if isinstance(frozen, Mapping) else {}
    keys = set(frozen.keys()) if isinstance(frozen, Mapping) else set(frozen or ())
    ref = card_ref_for_step(operation, family, reading, link, include_candidate=False)
    seen: set[str] = set()
    while ref is not None and ref.get("card_key") not in seen:
        key = str(ref.get("card_key") or "")
        seen.add(key)
        if key in keys:
            row = names.get(key) if isinstance(names.get(key), Mapping) else {}
            return {
                "card_key": key,
                "level": ref.get("level"),
                "name": str((row or {}).get("name") or ref.get("name") or ""),
                "mark": ref.get("mark"),
            }
        ref = _parent_ref(ref)
    return None


def card_refs_for_members(members: Iterable[Mapping[str, Any]]) -> list[dict | None]:
    """手順の列（``{operation, family}`` の dict）→ 参照の列（同じ順・同じ長さ。N+1 にしない一括版）。"""
    return [
        card_ref_for_operation((member or {}).get("operation"), (member or {}).get("family"))
        for member in members or []
    ]


__all__ = [
    "card_ref_for_family",
    "card_ref_for_kind",
    "card_ref_for_named",
    "kind_level_ref",
    "card_ref_for_operation",
    "card_ref_for_step",
    "card_refs_for_members",
    "learner_card_ref_for_step",
    "reading_family",
    "reading_kind_key",
]
