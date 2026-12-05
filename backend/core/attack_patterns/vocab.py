"""攻略の型のライブラリ — 妨げの型・手放すものの型の語彙とカードのキーの正本（AK1・§4）。

設計: ``docs/features/attack_pattern_library_design.md`` §4（語彙・Phase 0 の実測で直した版）/ §5.1（置き場）。

- ``OBSTACLE_KINDS`` は順序つき ``(key, name, tell)``（§4.1 の表の逐語）。``CONCESSION_KINDS`` は
  ``(key, name, meaning)``（§4.2 の表の逐語）。日本語の名前の正本はここで、JS に持たない（DTO の文字列を描く）。
- **分野の語を入れない**（AK1）。入らないものは ``other`` に置く（捨てない）。
- 攻略の型のカードのキーは ``strategy:{slug}``、同梱カードの ``seed_key``（= ``library_entries.candidate_key``）は
  ``ak|{slug}``。手法のカード（``family:`` / ``kind:`` / ``named:``・``mc|…``）とは接頭辞で分ける
  （same-name-different-referents — 画面の名前は「攻略の型」）。

FastAPI / sqlalchemy / LLM を import しない純データ。手法のカードのモジュールも import しない
（``core.method_cards.schema`` がこのモジュールを読むため、循環させない）。
"""

from __future__ import annotations

import re
from typing import Any

#: 妨げの型（§4.1・11 + その他）。``(key, name, tell)``。
OBSTACLE_KINDS: tuple[tuple[str, str, str], ...] = (
    ("small_ratio", "小さい比がある",
     "遅い・弱い・遠い・長いなど、1 より十分小さい比で量を並べられる"),
    ("unknown_part", "分からない部分がある",
     "計算に入るが、理論から値を決められない部分・未知の係数がある"),
    ("coupled_degrees", "自由度が絡み合っている",
     "式が互いに結ばれていて、そのままでは 1 つずつ解けない"),
    ("observation_geometry", "測り方の形が邪魔をする",
     "観測者の位置・向き・測る範囲・測る座標が、理論の量と測る量をずらす"),
    ("too_costly", "計算が重すぎる",
     "式は書けるが、必要な回数・精度では計算できない"),
    ("finite_data", "データが有限",
     "標本・実現の数が限られ、値と一緒に不確かさが要る"),
    ("no_closed_form", "解析の道具が効かない",
     "閉じた形で解けない・展開が破綻する・いつもの変換が使えない"),
    ("tool_too_narrow", "いまの模型・道具の前提が狭い",
     "表したい効果や対象を、いまの模型・道具では表せない"),
    ("too_many_options", "候補・自由度が広すぎる",
     "族・場合・項が多すぎて、扱いきれない／決めきれない"),
    ("procedure_artifact", "手続きが見かけの効果を持ち込む",
     "正則化・単位・事前分布・解像度・乱数・二重に数える、などの取り方が結果をずらす"),
    ("validity_unknown", "正しいかが分からない",
     "結果・道具・近似が正しいか、効果がどこから来たかを確かめる必要がある"),
    ("other", "その他",
     "上のどれでもない（保存し、語彙の見直しに使う）"),
)

#: 手放すものの型（§4.2・5 + その他）。``(key, name, meaning)``。
CONCESSION_KINDS: tuple[tuple[str, str, str], ...] = (
    ("nothing", "何も手放さない",
     "等価な書き換え。条件を満たせば元に戻せる"),
    ("detail", "細部を手放す",
     "高い次数・細かい尺度・点の間を落とす。誤差として残る"),
    ("determination", "値を決める権利を手放す",
     "理論から決めるのをやめ、観測・当てはめ・周辺化・外の値に委ねる"),
    ("scope", "適用範囲を手放す",
     "扱う範囲・場合を限る。範囲の外は言わない"),
    ("assurance", "確かさの保証を手放す",
     "正しさ・最適性・独立性・不確かさの見積もりの保証が無いまま進み、結果を目安・暫定として扱う"),
    ("other", "その他",
     "上のどれでもない"),
)

OTHER = "other"
CONCESSION_NOTHING = "nothing"

#: 攻略の型のカードのキーの接頭辞と、同梱カードの ``seed_key`` の接頭辞。
CARD_KEY_PREFIX = "strategy:"
SEED_KEY_PREFIX = "ak|"
#: ライブラリの種別（``core/schema.py::LIBRARY_ENTRY_TYPES`` に足した値）。
ENTRY_TYPE = "strategy"

#: slug の形（英小文字・数字・ハイフン）。
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")

#: 「どの妨げにも使われる」の段の名前（妨げが空のカードを並べる段・§3 / §8）。
ANY_OBSTACLE_NAME = "どの妨げにも使われる"

_OBSTACLE_BY_KEY: dict[str, tuple[str, str, str]] = {row[0]: row for row in OBSTACLE_KINDS}
_CONCESSION_BY_KEY: dict[str, tuple[str, str, str]] = {row[0]: row for row in CONCESSION_KINDS}


def obstacle_keys() -> list[str]:
    return [row[0] for row in OBSTACLE_KINDS]


def concession_keys() -> list[str]:
    return [row[0] for row in CONCESSION_KINDS]


def obstacle_row(key: Any) -> tuple[str, str, str] | None:
    return _OBSTACLE_BY_KEY.get(str(key or "").strip())


def concession_row(key: Any) -> tuple[str, str, str] | None:
    return _CONCESSION_BY_KEY.get(str(key or "").strip())


def obstacle_name(key: Any) -> str:
    row = obstacle_row(key)
    return row[1] if row else ""


def concession_name(key: Any) -> str:
    row = concession_row(key)
    return row[1] if row else ""


#: 論文によって変わる手放すものの言い方（ks_loop 第 2 周 Y2・IK-1341）。カード・比較・攻略の表・空間のどこでも
#: :func:`concession_phrase` の 1 句だけを使う（「典型」と「論文によって変わります」を別々の行に並べない）。
CONCESSION_VARIES_PHRASE = "論文によって変わります"
CONCESSION_VARIES_TEMPLATE = "論文によって変わります（典型: {name}）"


def concession_phrase(key: Any, varies: Any = False) -> str:
    """手放すものの型の言い方の**正本**（1 句）。

    - ``varies`` が真（論文によって変わる攻略の型のカードの値）: 「論文によって変わります（典型: 〜）」。
      型が語彙に無ければ「論文によって変わります」だけ。
    - それ以外: 型の名前（語彙に無ければ空）。
    論文自身の読み取りの値（``concession_kind``）を言うときは ``varies`` を渡さない（その論文の値は 1 つ）。
    """
    name = concession_name(key)
    if varies:
        return CONCESSION_VARIES_TEMPLATE.format(name=name) if name else CONCESSION_VARIES_PHRASE
    return name


def is_slug(slug: Any) -> bool:
    return bool(SLUG_RE.match(str(slug or "").strip()))


def card_key_for_slug(slug: Any) -> str:
    return CARD_KEY_PREFIX + str(slug or "").strip()


def parse_strategy_key(card_key: Any) -> str | None:
    """``strategy:{slug}`` → slug。形が違えば ``None``。"""
    text = str(card_key or "").strip()
    if not text.startswith(CARD_KEY_PREFIX):
        return None
    slug = text[len(CARD_KEY_PREFIX):]
    return slug if is_slug(slug) else None


def is_strategy_key(card_key: Any) -> bool:
    return parse_strategy_key(card_key) is not None


def seed_key_for(card_key: Any) -> str:
    """``strategy:{slug}`` → ``ak|{slug}``。形が違えば ``""``。"""
    slug = parse_strategy_key(card_key)
    return f"{SEED_KEY_PREFIX}{slug}" if slug else ""


def card_key_for_seed_key(seed_key: Any) -> str:
    """``ak|{slug}`` → ``strategy:{slug}``。形が違えば ``""``。"""
    text = str(seed_key or "").strip()
    if not text.startswith(SEED_KEY_PREFIX):
        return ""
    slug = text[len(SEED_KEY_PREFIX):]
    return card_key_for_slug(slug) if is_slug(slug) else ""


def obstacle_vocab_dto() -> list[dict]:
    """語彙の DTO（``other`` を含む・表の順）。"""
    return [{"key": k, "name": n, "tell": t} for k, n, t in OBSTACLE_KINDS]


def concession_vocab_dto() -> list[dict]:
    return [{"key": k, "name": n, "meaning": m} for k, n, m in CONCESSION_KINDS]


__all__ = [
    "ANY_OBSTACLE_NAME",
    "CARD_KEY_PREFIX",
    "CONCESSION_KINDS",
    "CONCESSION_NOTHING",
    "CONCESSION_VARIES_PHRASE",
    "CONCESSION_VARIES_TEMPLATE",
    "ENTRY_TYPE",
    "OBSTACLE_KINDS",
    "OTHER",
    "SEED_KEY_PREFIX",
    "SLUG_RE",
    "card_key_for_seed_key",
    "card_key_for_slug",
    "concession_keys",
    "concession_name",
    "concession_phrase",
    "concession_row",
    "concession_vocab_dto",
    "is_slug",
    "is_strategy_key",
    "obstacle_keys",
    "obstacle_name",
    "obstacle_row",
    "obstacle_vocab_dto",
    "parse_strategy_key",
    "seed_key_for",
]
