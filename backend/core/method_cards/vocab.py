"""手法のカード — 型の語彙の正本（MC1・§5.1）。

設計: ``docs/features/method_cards_design.md`` §5（語彙）/ §20.2（Phase 1 の契約）。

- ``METHOD_KINDS`` は順序つき ``(kind_key, family, label, mark)``。族の並びは
  ``core.theory_modules.schema.ICON_FAMILIES``、族の中の並びは設計書 §5.2 の表の順。
  日本語ラベルの正本もここ（JS は印の絵だけを持ち、キー集合の一致をテストで固定する — AD7 と同じ分け方）。
- **分野の語を入れない**（MC1）。型に入らない手順は族のカードへ送る（``unspecified`` を語彙に足さない）。
- 線形化・構成・診断・比較・検証には型を置かない（族のカードだけ。§5.2）。
- 同梱カード（``backend/library_common/method_cards.json``）のキー集合と一致させる（テストで固定）。

FastAPI / sqlalchemy / LLM を import しない純データ。
"""

from __future__ import annotations

from typing import Any

#: 順序つき ``(kind_key, family, label, mark)``。kind_key は ``{family}.{型}``。
METHOD_KINDS: tuple[tuple[str, str, str, str], ...] = (
    # 定義
    ("defines.as_combination", "defines", "組み合わせで定める", "＋"),
    ("defines.as_average", "defines", "平均として定める", "⟨⟩"),
    ("defines.by_integral_transform", "defines", "積分・変換で定める", "∫"),
    ("defines.by_decomposition", "defines", "分解して定める", "⊕"),
    ("defines.by_derivative", "defines", "微分で定める", "∂"),
    ("defines.assume_form", "defines", "形を仮定して置く", "仮"),
    ("defines.choose_frame", "defines", "取り方を選ぶ", "選"),
    ("defines.implicitly", "defines", "条件から定める", "解"),
    ("defines.apply_definition", "defines", "定義を当てはめる", "当"),
    # 正規化
    ("normalizes.divide_by_reference", "normalizes", "基準の量で割る", "÷"),
    ("normalizes.fix_convention", "normalizes", "係数の約束を決める", "約"),
    ("normalizes.absorb_into_coefficient", "normalizes", "係数に吸収する", "吸"),
    # 近似
    ("approximates.truncate_order", "approximates", "次数で打ち切る", "n次"),
    ("approximates.take_limit", "approximates", "極限をとる", "→"),
    ("approximates.neglect_term", "approximates", "小さい項を落とす", "−"),
    ("approximates.replace_simpler", "approximates", "簡単な形で置き換える", "≃"),
    # 代入
    ("substitutes.insert_expression", "substitutes", "式を入れる", "式"),
    ("substitutes.change_variables", "substitutes", "変数を取り替える", "↔"),
    ("substitutes.rewrite_by_identity", "substitutes", "恒等式で書き換える", "≡"),
    # 求解
    ("solves.simultaneous", "solves", "連立して解く", "{"),
    ("solves.order_by_order", "solves", "次数ごとに解く", "n"),
    ("solves.numerical", "solves", "数値で解く", "#"),
    ("solves.for_unknown", "solves", "ある量について解く", "x="),
    # 消去
    ("eliminates.solve_and_substitute", "eliminates", "解いて代入して消す", "∴"),
    ("eliminates.combine_to_cancel", "eliminates", "組み合わせて打ち消す", "±"),
    ("eliminates.integrate_out", "eliminates", "積分して消す", "∫"),
    # 導出
    ("derives.by_calculation", "derives", "計算を進めて求める", "⇒"),
    ("derives.from_principle", "derives", "原理・保存則から導く", "§"),
    ("derives.by_fitting", "derives", "当てはめで決める", "∿"),
    ("derives.by_estimate", "derives", "見積もりで求める", "∼"),
    # 制約
    ("constrains.fix_value", "constrains", "値を固定する", "＝"),
    ("constrains.impose_condition", "constrains", "条件を課す", "!"),
    ("constrains.restrict_domain", "constrains", "範囲を限る", "⊂"),
)

#: 操作の語 → 型（決定論・§4.1 の 2）。実測で語だけで型が決まるのは ``apply_definition`` だけ（§19.2）。
#: 完全一致だけで引く（部分文字列一致にしない — substring-match-false-positive）。
OPERATION_TO_KIND: dict[str, str] = {
    "apply_definition": "defines.apply_definition",
}

#: カードのキーの接頭辞（同梱 JSON の ``body.method_card.key`` と同じ形）。
CARD_KEY_FAMILY_PREFIX = "family:"
CARD_KEY_KIND_PREFIX = "kind:"

#: 同梱カードの ``seed_key``（= ``library_entries.candidate_key``）の接頭辞。
SEED_KEY_PREFIX = "mc|"

LEVEL_FAMILY = "family"
LEVEL_KIND = "kind"
LEVELS: tuple[str, ...] = (LEVEL_FAMILY, LEVEL_KIND)

_KIND_BY_KEY: dict[str, tuple[str, str, str, str]] = {row[0]: row for row in METHOD_KINDS}


def kind_keys() -> list[str]:
    """型のキー（表の順）。"""
    return [row[0] for row in METHOD_KINDS]


def kind_row(kind_key: Any) -> tuple[str, str, str, str] | None:
    """型の行（無ければ ``None``）。"""
    return _KIND_BY_KEY.get(str(kind_key or "").strip())


def kinds_of_family(family: Any) -> list[tuple[str, str, str, str]]:
    """その族の型（表の順）。型を置かない族は空。"""
    key = str(family or "").strip()
    return [row for row in METHOD_KINDS if row[1] == key]


def card_key_for_family(family: Any) -> str:
    return CARD_KEY_FAMILY_PREFIX + str(family or "").strip()


def card_key_for_kind(kind_key: Any) -> str:
    return CARD_KEY_KIND_PREFIX + str(kind_key or "").strip()


def parse_card_key(card_key: Any) -> tuple[str, str] | None:
    """``family:x`` → ``("family", "x")`` / ``kind:a.b`` → ``("kind", "a.b")``。形が違えば ``None``。"""
    text = str(card_key or "").strip()
    for level, prefix in ((LEVEL_FAMILY, CARD_KEY_FAMILY_PREFIX), (LEVEL_KIND, CARD_KEY_KIND_PREFIX)):
        if text.startswith(prefix) and len(text) > len(prefix):
            return level, text[len(prefix):]
    return None


def seed_key_for(card_key: Any) -> str:
    """カードのキー → 同梱カードの ``seed_key``（``mc|family|x`` / ``mc|kind|a.b``）。形が違えば ``""``。"""
    parsed = parse_card_key(card_key)
    if not parsed:
        return ""
    level, rest = parsed
    return f"{SEED_KEY_PREFIX}{level}|{rest}"


def card_key_for_seed_key(seed_key: Any) -> str:
    """``seed_key`` → カードのキー（``seed_key_for`` の逆）。形が違えば ``""``。"""
    text = str(seed_key or "").strip()
    if not text.startswith(SEED_KEY_PREFIX):
        return ""
    level, _, rest = text[len(SEED_KEY_PREFIX):].partition("|")
    if level not in LEVELS or not rest:
        return ""
    return f"{level}:{rest}"


__all__ = [
    "CARD_KEY_FAMILY_PREFIX",
    "CARD_KEY_KIND_PREFIX",
    "LEVELS",
    "LEVEL_FAMILY",
    "LEVEL_KIND",
    "METHOD_KINDS",
    "OPERATION_TO_KIND",
    "SEED_KEY_PREFIX",
    "card_key_for_family",
    "card_key_for_kind",
    "card_key_for_seed_key",
    "kind_keys",
    "kind_row",
    "kinds_of_family",
    "parse_card_key",
    "seed_key_for",
]
