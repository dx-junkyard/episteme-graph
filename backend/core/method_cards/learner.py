"""手法のカード — 学習者側の組み立て（Phase 4・§8.2 / §10.3 / §15 MC-O1）。

設計: ``docs/features/method_cards_design.md`` §6.4 / §8.2（降下路・対話の画面文脈）/ §9.2（前提）/
§10.3（学習者向けは凍結版だけ）/ §15（MC-O1 = 学習者に届くのは凍結版と確定済みの結び付けだけ）。

- **凍結版だけ**: 入力の ``cards`` は ``store.load_frozen_cards``（最新の凍結版の content）。下書き・候補の
  カードはここに来ない。同梱カードは候補で取り込まれ凍結されていないので、教員が確定 → 凍結するまで
  学習者には出ない（``available:false`` + 事実文 — 画面はボタンを出さない）。
- **確定済みだけ**: 手順のカードの解決は ``resolve.learner_card_ref_for_step``（候補の読み取り・候補の結び付けを
  使わない・凍結版の無い段は 1 つ上へ落とす）。``reading_context`` も確定のときだけ。
- **並びも凍結版だけ**: 兄弟・親・子・名前のある手法の比較の相手は、凍結版を持つカードだけを並べる。
- 学習者向けの DTO は許可したキーだけ（攻略の型の欄・``entry_id``・``frozen`` 等の教員向けの欄を落とす）。
  式と絵の仕様（``general_form`` / ``sketch`` / ``picture`` / ``step_formulas``）は
  ``display_projection.VERBATIM_KEYS`` で射影の書き換えを止める。
- 数を出さない（MC7）。LLM を呼ばない（学習者の経路は LLM 0 回 — §12）。

FastAPI / LLM を import しない。DB を読む関数（``step_card_resolver``）はセッションを受け取り SELECT だけを出す。
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Mapping

from core.method_cards import projection, resolve, schema, vocab

logger = logging.getLogger(__name__)

#: 凍結版の無いカード（MC-O1）。教員が確定して凍結するまで学習者には出ない事実を隠さない。
FACT_CARD_NOT_FROZEN = "このカードは、教員がまだ確認していないため表示できません。"
#: 手順の文脈で開いたが、その論文がこのコースの教材に無い（不可視と不在は同じ 404 — route が返す）。
FACT_STEP_CARD_OTHER = "この手順は、いま開いているカードとは別の種類の手法として扱われています。"

#: 学習者向けのカードの DTO に残すキー（これ以外は落とす）。
LEARNER_CARD_KEYS: frozenset[str] = frozenset({
    "available", "card_key", "card_ref", "level", "family", "family_label", "group", "group_label",
    "path_label", "name", "mark", "aliases", "status_label", "version_no",
    "one_line", "contrast_line", "keeps", "loses", "use_when", "breaks_when",
    "general_form", "sketch", "picture", "glossary",
    "prerequisites", "siblings", "parent_ref", "children", "facts", "context",
    # 攻略の型のライブラリ Phase 3（attack_pattern_library_design.md §11）: 凍結版のある攻略の型だけ。無ければキーを付けない。
    "serves_strategies",
})

_REF_KEYS: tuple[str, ...] = ("card_key", "level", "name", "mark")


def _ref(ref: Mapping[str, Any] | None, cards: Mapping[str, dict]) -> dict | None:
    """凍結版を持つカードの参照だけ（無ければ ``None``）。見出しは凍結版の名前。"""
    if not isinstance(ref, Mapping):
        return None
    key = str(ref.get("card_key") or "")
    row = cards.get(key)
    if row is None:
        return None
    out = {k: ref.get(k) for k in _REF_KEYS}
    if row.get("name"):
        out["name"] = row["name"]
    return out


def unavailable_dto(card_key: str, fact: str = FACT_CARD_NOT_FROZEN) -> dict:
    """凍結版の無いカード（MC-O1）。参照は返さない（画面はボタンを出さない）。"""
    return {"available": False, "card_key": str(card_key or ""), "card_ref": None, "facts": [fact]}


def prerequisites_dto(requires_rows: list[Mapping[str, Any]], cards: Mapping[str, dict], *, learner: bool) -> list[dict]:
    """前提（``requires`` の 1 段）の DTO: ``[{name, card_ref}]``。

    先がカードを持ち、``cards`` に在る（学習者 = 凍結版がある）ならカードの参照。持たなければ名前だけ。
    学習者向けは凍結版の名前しか出さない（凍結版の無い概念は出さない）。教員向けは下書きの名前。
    """
    out: list[dict] = []
    seen: set[str] = set()
    for row in requires_rows or []:
        card_key = str(row.get("card_key") or "")
        card_ref = None
        if card_key and card_key in cards:
            base = projection._ref_for_card_key(card_key, cards)  # noqa: SLF001 — 参照の正本は resolve 経由
            card_ref = _ref(base, cards) if learner else (
                {k: base.get(k) for k in _REF_KEYS} if base else None
            )
        if learner:
            name = str((cards.get(card_key) or {}).get("name") or row.get("frozen_name") or "")
        else:
            name = str((cards.get(card_key) or {}).get("name") or row.get("draft_name") or "")
        if not name or name in seen:
            continue
        seen.add(name)
        out.append({"name": name, "card_ref": card_ref})
    return out


def build_learner_card_dto(
    cards: Mapping[str, dict],
    card_key: str,
    *,
    requires_rows: list[Mapping[str, Any]] | None = None,
    strategy_cards: Mapping[str, dict] | None = None,
) -> dict:
    """学習者向けのカードの DTO（凍結版だけ・許可したキーだけ）。凍結版が無ければ ``available:false``。

    ``strategy_cards`` は凍結版のある攻略の型のカード（``core.attack_patterns.learner.load_frozen_strategy_cards``）。
    仕える攻略の型が 1 つも無ければ ``serves_strategies`` のキーを付けない。
    """
    key = str(card_key or "").strip()
    if vocab.parse_card_key(key) is None:
        return unavailable_dto(key, schema.FACT_CARD_KEY_UNKNOWN)
    row = cards.get(key)
    if row is None:
        return unavailable_dto(key)
    try:
        dto = projection.build_card_dto(cards, key)
    except Exception:  # noqa: BLE001 — 組み立ての失敗は画面を止めない（MC11）
        logger.warning("method_cards: learner card dto failed for %s", key, exc_info=True)
        return unavailable_dto(key, schema.FACT_CARD_UNAVAILABLE)
    if not dto.get("available"):
        return unavailable_dto(key)
    dto["card_ref"] = _ref(dto.get("card_ref"), cards)
    dto["parent_ref"] = _ref(dto.get("parent_ref"), cards)
    dto["children"] = [c for c in (_ref(c, cards) for c in dto.get("children") or []) if c]
    siblings: list[dict] = []
    for sib in dto.get("siblings") or []:
        base = _ref(sib, cards)
        if base is None:
            continue
        siblings.append({**base, "contrast_line": str(sib.get("contrast_line") or ""),
                         "is_self": bool(sib.get("is_self"))})
    dto["siblings"] = siblings
    dto["status_label"] = schema.STATUS_LABEL_CONFIRMED
    dto["version_no"] = int(row.get("version_no") or row.get("latest_version_no") or 0)
    dto["prerequisites"] = prerequisites_dto(list(requires_rows or []), cards, learner=True)
    dto.pop("serves_strategies", None)
    if strategy_cards:
        try:
            from core.attack_patterns.learner import serves_strategies_for_learner

            serves = serves_strategies_for_learner(cards, strategy_cards, key)
        except Exception:  # noqa: BLE001 — 攻略の型が引けなくてもカードは返す（MC11）
            logger.warning("method_cards: learner serves_strategies failed for %s", key, exc_info=True)
            serves = []
        if serves:
            dto["serves_strategies"] = serves
    return {k: v for k, v in dto.items() if k in LEARNER_CARD_KEYS}


def _confirmed(value: Mapping[str, Any] | None) -> Mapping[str, Any] | None:
    if isinstance(value, Mapping) and str(value.get("status") or "") == "confirmed":
        return value
    return None


def learner_step_context(
    material: Mapping[str, Any] | None,
    *,
    reading: Mapping[str, Any] | None,
    link: Mapping[str, Any] | None,
    cards: Mapping[str, dict],
    card_key: str,
) -> dict:
    """§6.4 の区画（学習者向け）: 式と逐語根拠 + 確定の読み取りだけ + この手順のカード（凍結版のあるもの）。"""
    from core.theory_modules.builder import analysis_family_for_operation

    context = projection.build_step_context(material)
    operation = str(((material or {}).get("step") or {}).get("operation") or "")
    analysis = analysis_family_for_operation(operation) if operation else ""
    confirmed_reading = _confirmed(reading)
    confirmed_link = _confirmed(link)
    if confirmed_reading is not None:
        reading_dto = projection.reading_context_dto(confirmed_reading, analysis or confirmed_reading.get("analysis_family"))
        if reading_dto is not None:
            context["reading"] = reading_dto
    step_ref = None
    if material:
        step_ref = resolve.learner_card_ref_for_step(
            operation, analysis, confirmed_reading, confirmed_link, frozen=cards
        )
    context["step_card"] = step_ref
    if step_ref is not None and step_ref.get("card_key") != card_key:
        context.setdefault("facts", []).append(FACT_STEP_CARD_OTHER)
    return context


def step_card_resolver(
    session: Any, document_id: str, cards: Mapping[str, dict]
) -> Callable[[str, str, str], dict | None]:
    """降下路の出典リビール向け: ``(derivation_id, step_id, operation) -> 参照 | None``（確定 → 語 → 族）。

    確定の読み取りと確定の結び付けを 1 回ずつまとめて読む（N+1 にしない）。読めなければ語 → 族だけで解決する
    （fail-soft）。凍結版の無いカードには解決しない。
    """
    from core.knowledge_objects.stable_key import derivation_step_agent_id
    from core.method_cards import named_links, readings
    from core.theory_modules.builder import analysis_family_for_operation

    step_readings: Mapping[str, dict] = {}
    step_links: Mapping[str, dict] = {}
    try:
        step_readings = readings.load_step_readings(session, document_id) or {}
    except Exception:  # noqa: BLE001
        logger.debug("method_cards: learner readings unavailable", exc_info=True)
    try:
        step_links = named_links.load_step_links(session, document_id) or {}
    except Exception:  # noqa: BLE001
        logger.debug("method_cards: learner links unavailable", exc_info=True)

    def _resolve(derivation_id: str, step_id: str, operation: str) -> dict | None:
        if not cards:
            return None
        key = derivation_step_agent_id(str(derivation_id or ""), str(step_id or "")) if derivation_id and step_id else ""
        reading = _confirmed(step_readings.get(key)) if key else None
        link = _confirmed(step_links.get(key)) if key else None
        return resolve.learner_card_ref_for_step(
            operation, analysis_family_for_operation(str(operation or "")), reading, link, frozen=cards
        )

    return _resolve


def step_card_resolver_for_document(document_id: str) -> Callable[[str, str, str], dict | None] | None:
    """降下路向け: 自前のセッションで凍結版のカード・確定の読み取り・確定の結び付けを 1 回ずつ読み、
    ``step_card_resolver`` の関数を返す。凍結版のカードが 1 枚も無い・DB に届かないときは ``None``
    （呼び出し側は ``method_card`` を付けない — MC11）。
    """
    from core.postgres import get_session

    try:
        session = get_session()
    except Exception:  # noqa: BLE001
        logger.debug("method_cards: learner resolver session unavailable", exc_info=True)
        return None
    try:
        from core.method_cards import store

        cards = store.load_frozen_cards(session)
        if not cards:
            return None
        return step_card_resolver(session, document_id, cards)
    except Exception:  # noqa: BLE001
        logger.debug("method_cards: learner resolver unavailable", exc_info=True)
        return None
    finally:
        session.close()


__all__ = [
    "FACT_CARD_NOT_FROZEN",
    "FACT_STEP_CARD_OTHER",
    "LEARNER_CARD_KEYS",
    "build_learner_card_dto",
    "learner_step_context",
    "prerequisites_dto",
    "step_card_resolver",
    "step_card_resolver_for_document",
    "unavailable_dto",
]
