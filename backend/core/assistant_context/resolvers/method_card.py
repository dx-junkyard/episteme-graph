"""画面文脈アダプター — 手法のカードの解決器（手法のカード Phase 4 = ``method_cards_design.md`` §8.2）。

学習チャット（``screen="learning"``）とグラフレビュー（``screen="graph_review"``）の両方が同じ関数を
kind ``method_card`` として登録する。``sources["method_card"]`` は route が権限内で組んだカードの DTO
（学習者 = ``core/method_cards/learner.py`` の凍結版だけ — MC-O1 / 教員 = ``core/method_cards/projection.py``
の下書きも可）。本モジュールは渡された DTO しか見ない（DB も LLM も触らない = SA3）。

- 画面の ``selection.method_card_key`` と DTO の ``card_key`` が一致し、``available`` のときだけ事実を出す。
  一致しない・カードが無いときは黙って何も出さない（SA2）。
- 出すのは**一般の説明の欄**だけ（一言・同系の中での特徴・変わらないもの・失われるもの・使う場面・効かなくなる条件）
  と見出し・出所の文。論文固有の主張を混ぜない（MC4）。数を書かない（MC7 / SA4）。
- 上限はコード定数（``MAX_METHOD_CARD_FACTS`` / ``MAX_METHOD_CARD_FACT_CHARS`` — SA7）。
- 入力を mutate しない・例外を外へ出さない。
"""

from __future__ import annotations

from typing import Any, Mapping

from core.text_excerpt import excerpt as _excerpt
from core.text_hygiene import strip_control_sequences

from ..schema import (
    MAX_METHOD_CARD_FACT_CHARS,
    MAX_METHOD_CARD_FACTS,
    METHOD_CARD_FIELD_TEMPLATES,
    METHOD_CARD_OPEN_TEMPLATE,
    METHOD_CARD_STATUS_TEMPLATE,
    ScreenContext,
    selected_method_card_key,
)


def _text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    cleaned = " ".join(strip_control_sequences(value).split())
    return _excerpt(cleaned, MAX_METHOD_CARD_FACT_CHARS) if cleaned else ""


def resolve_method_card(ctx: ScreenContext, sources: Mapping[str, Any]) -> list[str]:
    """開いている手法のカードの一般の説明を事実文にする（無ければ ``[]``）。"""
    try:
        key = selected_method_card_key(ctx.selection)
        card = sources.get("method_card") if isinstance(sources, Mapping) else None
        if not key or not isinstance(card, Mapping) or not card.get("available"):
            return []
        if str(card.get("card_key") or "") != key:
            return []
        name = _text(card.get("name"))
        if not name:
            return []
        path = _text(card.get("path_label"))
        facts = [METHOD_CARD_OPEN_TEMPLATE.format(name=name, path=f"（{path}）" if path else "")]
        status = _text(card.get("status_label"))
        if status:
            facts.append(METHOD_CARD_STATUS_TEMPLATE.format(label=status))
        for field, template in METHOD_CARD_FIELD_TEMPLATES:
            value = _text(card.get(field))
            if value:
                facts.append(template.format(value=value))
        return facts[:MAX_METHOD_CARD_FACTS]
    except Exception:  # pragma: no cover - 防御的（SA2 fail-soft）
        return []


__all__ = ["resolve_method_card"]
