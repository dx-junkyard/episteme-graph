"""攻略の型のライブラリ — 学習者側の組み立て（Phase 3・§11・AK-O1）。

設計: ``docs/features/attack_pattern_library_design.md`` §8（論文の筋）/ §11（学習者と作業台）/
§14（AK-O1 = 手法のカードの MC-O1 と同じ裁定 — 推奨どおり「未確定は学習者に見せない」で実装・裁定待ち）。

- **確定した読み取りだけ**: 学習者に届く読み取りは ``status='confirmed'`` の行だけ。候補・見送り・置き換わりを読まない。
  教員名・見送りの理由・出所（AI か教員か）も出さない。
- **凍結版のある攻略の型のカードだけ**: カードは ``library_entry_versions`` の最新の凍結版から読む
  （``load_frozen_strategy_cards``）。同梱カードは候補で取り込まれ凍結されていないので、教員が確定 → 凍結するまで
  学習者にはカードが出ない。そのとき筋の行は「妨げの型の名前（固定の語彙）+ 論文の逐語の文 + 手放した文」だけで、
  攻略の型の名前とカードの参照は付けない（**キー自体を付けない**）。
- **手法のカードも凍結版だけ**: 筋の行の「使った手法」は ``core.method_cards.resolve.learner_card_ref_for_step``
  （確定の読み取り・確定の結び付けだけ・凍結版の無い段は 1 つ上へ落とす）。
- **予測してから見る**（§11）: R層に種別を足さず、保存もしない。筋の各行に ``predict_options``（その論文の筋に出る、
  凍結版のある攻略の型の名前とキー・名前順・2 つ未満なら付けない）を足すだけ。正解のキー・正誤の欄を作らない
  （行の ``strategy`` が既にあるので、画面が「あなたの予想」と「論文の進み方」を並置する — UC2）。精読モードの
  判定は画面（localStorage）で、サーバは知らない（UC1）。
- 可視の document 集合は必須キーワード引数で受け、SQL の中で強制する（空集合は SQL 非発行 = fail-closed）。
- 数（本数・割合・確信度）を出さない（AK7）。内部 ID（stable_key・主張の UUID・手順の番地）を出さない。
  D層の台帳に結ばない（AK-O2）。LLM を呼ばない（学習者の経路は LLM 0 回）。

FastAPI / LLM を import しない。DB を読む関数はセッションを受け取り SELECT だけを出す。
"""

from __future__ import annotations

import json
import logging
from typing import Any, Iterable, Mapping

from sqlalchemy import text as sa_text

from core.attack_patterns import derive, projection, readings_store, resolve, schema, store, vocab

logger = logging.getLogger(__name__)

#: 学習者向けの出所ラベル（筋の区画の見出しの下に添える）。
STORYLINE_LABEL = "教員が確認した攻略の読み取りだけを並べています。"
#: 攻略の型のカードに凍結版が無いため、筋の行に名前を出さなかった（名前は出さない）。
FACT_STRATEGY_CARD_NOT_FROZEN = "攻略の型の名前は、そのカードを教員が確認するまで表示しません。"
#: 凍結版の無いカード（AK-O1）。
FACT_STRATEGY_NOT_FROZEN = "この攻略の型のカードは、教員がまだ確認していないため表示できません。"
#: 学習者向けカードの「現れる論文」が無い（コースの教材の中に閉じて言う = AK5）。
FACT_NO_LEARNER_PAPERS = "このコースの教材の中では、この攻略の型の確定した読み取りを持つ論文はまだありません。"
FACT_NO_LEARNER_METHODS = "この攻略の型から開ける手法のカードはまだありません。"
FACT_NO_LEARNER_ALTERNATIVES = "同じ妨げを主に扱う別の攻略の型のカードで、開けるものはまだありません。"

#: 予想の選択肢を出す最小の数（1 つだけなら選ぶ意味が無い）。
PREDICT_MIN_OPTIONS = 2

#: 学習者向けのカードの DTO に残すキー（これ以外は落とす。``entry_id`` / ``frozen`` / ``origin`` /
#: ``papers_hidden`` / ``intent`` は教員向け）。
LEARNER_CARD_KEYS: frozenset[str] = frozenset({
    "available", "card_key", "card_ref", "name", "status_label", "version_no",
    "obstacles", "any_obstacle", "any_obstacle_name", "concession", "concession_name", "concession_meaning", "concession_varies",
    "concession_text",
    "general_form", "move_line", "pays_line", "tell_line", "fails_when",
    "methods", "methods_facts", "alternatives", "alternatives_facts",
    "papers", "papers_facts", "facts",
})

#: 筋の行から学習者に出さない、読み取りの行由来の事実文（攻略の型の有無を推測させない）。
_HIDDEN_ROW_FACTS: frozenset[str] = frozenset({schema.FACT_STRATEGY_UNDECIDED, schema.FACT_CARD_UNAVAILABLE})

_FROZEN_STRATEGY_SQL = """
    SELECT e.id::text AS id, e.candidate_key, e.latest_version_no, v.content
      FROM library_entries e
      JOIN library_entry_versions v
        ON v.entry_id = e.id AND v.version_no = e.latest_version_no
     WHERE e.entry_type = :entry_type
       AND e.status = 'active'
       AND e.review_status <> 'dismissed'
       AND e.latest_version_no > 0
"""


def _as_dict(value: Any) -> dict:
    if isinstance(value, dict):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
        except ValueError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _uuid_set(values: Iterable[Any] | None) -> set[str]:
    return {d for d in (readings_store._uuid(x) for x in values or ()) if d}  # noqa: SLF001 — 正規化の正本


# ---------------------------------------------------------------------------
# 凍結版のカード（SELECT のみ）
# ---------------------------------------------------------------------------


def frozen_strategy_row(raw: Any) -> dict | None:
    """凍結版の 1 行 → カードの行（``store.card_row`` と同じ形 + ``version_no``）。形が違えば ``None``。

    名前・本文はすべて凍結版の content から取る（下書きを学習者に出さない）。
    """
    data = dict(raw)
    content = _as_dict(data.get("content"))
    version_no = int(data.get("latest_version_no") or 0)
    if version_no <= 0:
        return None
    row = store.card_row({
        "id": data.get("id"),
        "name": content.get("name"),
        "summary": content.get("summary"),
        "body": content.get("body"),
        "review_status": content.get("review_status") or "confirmed",
        "latest_version_no": version_no,
        "candidate_key": data.get("candidate_key") or content.get("candidate_key"),
    })
    if row is None:
        return None
    row["version_no"] = version_no
    return row


def load_frozen_strategy_cards(session: Any) -> dict[str, dict]:
    """``{card_key: row}``（凍結版を持つ攻略の型のカードだけ）。凍結版の無いカードは入らない。"""
    rows = session.execute(sa_text(_FROZEN_STRATEGY_SQL), {"entry_type": vocab.ENTRY_TYPE}).mappings().fetchall()
    cards: dict[str, dict] = {}
    for raw in rows:
        row = frozen_strategy_row(raw)
        if row is not None and row["card_key"] not in cards:
            cards[row["card_key"]] = row
    return cards


_CONCESSION_KINDS_SQL = """
    SELECT e.id::text AS id, e.body
      FROM library_entries e
     WHERE e.entry_type = :entry_type
       AND e.status = 'active'
       AND e.review_status <> 'dismissed'
"""


def concession_kinds_from_rows(rows: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """``{entry_id: 手放すものの型のキー}``（純関数）。本文からは手放すものの型のキーだけを取り、語彙外は落とす。

    攻略の型の名前・本文は取らない（学習者に出してよいのは固定の語彙の名前だけ）。
    """
    out: dict[str, str] = {}
    for raw in rows or []:
        data = dict(raw)
        card = _as_dict(data.get("body")).get("attack_card")
        concession = str((card or {}).get("concession") or "") if isinstance(card, dict) else ""
        if data.get("id") and vocab.concession_row(concession) is not None:
            out[str(data["id"])] = concession
    return out


def load_concession_kinds_by_entry(session: Any) -> dict[str, str]:
    """攻略の型のカード（凍結前を含む）の手放すものの型のキーだけを読む（SELECT のみ）。"""
    rows = session.execute(sa_text(_CONCESSION_KINDS_SQL), {"entry_type": vocab.ENTRY_TYPE}).mappings().fetchall()
    return concession_kinds_from_rows(rows)


def _load_frozen_method_cards(session: Any) -> dict[str, dict]:
    from core.method_cards import store as mc_store

    try:
        return mc_store.load_frozen_cards(session) or {}
    except Exception:  # noqa: BLE001 — 手法のカードが読めなくても筋は返す（AK11）
        logger.debug("attack_patterns learner: frozen method cards unavailable", exc_info=True)
        return {}


def _strategy_ref(row: Mapping[str, Any] | None) -> dict | None:
    """学習者向けの攻略の型の参照 ``{card_key, name, concession_name}``（凍結版の行だけを渡す）。"""
    ref = resolve.strategy_ref(row) if row else None
    if ref is None:
        return None
    return {"card_key": ref["card_key"], "name": ref["name"], "concession_name": ref["concession_name"],
            "concession_text": ref.get("concession_text") or ref["concession_name"]}


# ---------------------------------------------------------------------------
# 論文の筋（学習者向け）
# ---------------------------------------------------------------------------


def unavailable_storyline(fact: str = schema.FACT_NO_CONFIRMED_READINGS) -> dict:
    return {"available": False, "storyline": [], "facts": [fact]}


def predict_options(rows: Iterable[Mapping[str, Any]]) -> list[dict]:
    """筋に出る、凍結版のある攻略の型の名前とキー（名前順・重複なし）。正解・正誤の欄は作らない。"""
    seen: dict[str, dict] = {}
    for row in rows or []:
        ref = row.get("strategy") if isinstance(row, Mapping) else None
        if isinstance(ref, Mapping) and ref.get("card_key") and ref["card_key"] not in seen:
            seen[ref["card_key"]] = {"card_key": ref["card_key"], "name": str(ref.get("name") or "")}
    return sorted(seen.values(), key=lambda o: (o["name"], o["card_key"]))


def _step_methods(
    steps: Iterable[Mapping[str, Any]],
    ref_index: Mapping[str, Any],
    method_cards: Mapping[str, dict],
    step_readings: Mapping[str, Mapping[str, Any]],
    step_links: Mapping[str, Mapping[str, Any]],
) -> list[dict]:
    """使った手順 → 凍結版のある手法のカードの参照（確定の読み取り・確定の結び付けだけ・重複なし）。"""
    from core.method_cards import resolve as mc_resolve
    from core.theory_modules.builder import analysis_family_for_operation

    if not method_cards:
        return []
    index = ref_index.get("steps") or {}
    out: list[dict] = []
    for step in steps or []:
        hit = index.get(str(step.get("stable_key") or "")) or {}
        operation = str(hit.get("operation") or "")
        step_ref = str(hit.get("step_ref") or "")
        reading = step_readings.get(step_ref)
        link = step_links.get(step_ref)
        reading = reading if isinstance(reading, Mapping) and reading.get("status") == "confirmed" else None
        link = link if isinstance(link, Mapping) and link.get("status") == "confirmed" else None
        try:
            ref = mc_resolve.learner_card_ref_for_step(
                operation, analysis_family_for_operation(operation), reading, link, frozen=method_cards
            )
        except Exception:  # noqa: BLE001
            ref = None
        if ref and not any(r["card_key"] == ref.get("card_key") for r in out):
            out.append({k: ref.get(k) for k in ("card_key", "level", "name", "mark")})
    return out


def learner_row(
    dto: Mapping[str, Any],
    ref_index: Mapping[str, Any],
    *,
    method_cards: Mapping[str, dict],
    step_readings: Mapping[str, Mapping[str, Any]],
    step_links: Mapping[str, Mapping[str, Any]],
) -> dict:
    """``derive.reading_dto``（凍結版のカードだけを渡して作ったもの）→ 学習者向けの筋の 1 行。"""
    ordered = bool(dto.get("stage_key"))
    facts = [f for f in dto.get("facts") or [] if f not in _HIDDEN_ROW_FACTS]
    if not ordered:
        facts.append(schema.FACT_ORDER_UNDECIDED)
    out: dict[str, Any] = {
        "ordered": ordered,
        "stage_label": str(dto.get("stage_label") or ""),
        "obstacle_kind": str(dto.get("obstacle_kind") or vocab.OTHER),
        "obstacle_name": str(dto.get("obstacle_name") or ""),
        "obstacle_tell": str(dto.get("obstacle_tell") or ""),
        # 学習者向けの面は従来の形のまま（同じ文の 1 行化は教員の面の表示 — 妨げ・手放したものの両方に戻す）。
        "obstacle_claims": [
            {"text": c.get("text") or ""}
            for c in list(dto.get("obstacle_claims") or []) + list(dto.get("shared_claims") or []) if c.get("text")
        ],
        "concession_kind": str(dto.get("concession_kind") or ""),
        "concession_name": str(dto.get("concession_name") or ""),
        "concession_claims": [
            {"text": c.get("text") or ""}
            for c in list(dto.get("concession_claims") or []) + list(dto.get("shared_claims") or []) if c.get("text")
        ],
        "methods": _step_methods(dto.get("steps") or [], ref_index, method_cards, step_readings, step_links),
        "facts": facts,
    }
    strategy = dto.get("strategy")
    if isinstance(strategy, Mapping) and strategy.get("card_key"):
        out["strategy"] = {
            "card_key": strategy["card_key"],
            "name": str(strategy.get("name") or ""),
            "concession_name": str(strategy.get("concession_name") or ""),
        }
    return out


def build_learner_storyline(
    rows: list[Mapping[str, Any]],
    ref_index: Mapping[str, Any],
    *,
    strategy_cards: Mapping[str, dict],
    method_cards: Mapping[str, dict] | None = None,
    step_readings: Mapping[str, Mapping[str, Any]] | None = None,
    step_links: Mapping[str, Mapping[str, Any]] | None = None,
    with_predict: bool = True,
    concession_by_entry: Mapping[str, str] | None = None,
) -> dict:
    """確定した読み取りの行 → 学習者向けの筋の DTO（純関数）。``strategy_cards`` は凍結版のカードだけ。

    ``concession_by_entry``（任意）は ``{entry_id: 手放すものの型のキー}``（凍結前を含むカード）。カードが未凍結で
    攻略の型の名前を出さない行でも、教員が確定した読み取りの実効の手放すものの型（語彙の名前 = サーバの固定の表）
    だけはここから引く。
    """
    confirmed = [r for r in rows or [] if str(r.get("status") or "") == readings_store.STATUS_CONFIRMED]
    if not confirmed:
        return unavailable_storyline()
    dtos = [
        derive.reading_dto(r, ref_index, strategy_cards=strategy_cards, entry_names={},
                           step_readings={}, step_links={}, concession_by_entry=concession_by_entry)
        for r in confirmed
    ]
    ordered = sorted([d for d in dtos if d.get("stage_key")], key=lambda d: d.get("_order") or (0, 0))
    unordered = [d for d in dtos if not d.get("stage_key")]
    items = [
        learner_row(d, ref_index, method_cards=method_cards or {}, step_readings=step_readings or {},
                    step_links=step_links or {})
        for d in ordered + unordered
    ]
    facts: list[str] = []
    if unordered:
        facts.append(schema.FACT_ORDER_UNDECIDED)
    # 教員が攻略の型を付けたが、そのカードに凍結版が無い行（名前は出さず、出さないことだけを言う）。
    hidden_strategy = any(
        d.get("strategy") is None and schema.FACT_CARD_UNAVAILABLE in (d.get("facts") or []) for d in dtos
    )
    if hidden_strategy:
        facts.append(FACT_STRATEGY_CARD_NOT_FROZEN)
    if with_predict:
        options = predict_options(items)
        if len(options) >= PREDICT_MIN_OPTIONS:
            for item in items:
                item["predict_options"] = [dict(o) for o in options]
    return {"available": True, "storyline": items, "facts": facts, "label": STORYLINE_LABEL}


def learner_storyline(
    session: Any,
    document_id: Any,
    *,
    allowed_document_ids: Iterable[Any],
    with_predict: bool = True,
) -> dict:
    """教材 1 本の学習者向けの筋（確定した読み取りだけ・凍結版のカードだけ）。

    ``allowed_document_ids`` は必須キーワード引数（呼び出し側が解決した閲覧できる教材の集合）。教材がその中に
    無い・集合が空なら SQL を出さず ``available:false``（fail-closed）。
    """
    did = readings_store._uuid(document_id)  # noqa: SLF001
    allowed = _uuid_set(allowed_document_ids)
    if did is None or not allowed or did not in allowed:
        return unavailable_storyline()
    rows = readings_store.load_document_readings(session, did, statuses=(readings_store.STATUS_CONFIRMED,))
    if not rows:
        return unavailable_storyline()
    ref_index = derive.load_ref_index(session, did, rows)
    try:
        strategy_cards = load_frozen_strategy_cards(session)
    except Exception:  # noqa: BLE001 — カードが読めなければ名前を出さずに筋だけ返す（AK11）
        logger.warning("attack_patterns learner: frozen strategy cards unavailable", exc_info=True)
        strategy_cards = {}
    try:
        concession_by_entry = load_concession_kinds_by_entry(session)
    except Exception:  # noqa: BLE001 — 読めなければ手放すものはカード由来を補わない（AK11）
        logger.debug("attack_patterns learner: concession kinds unavailable", exc_info=True)
        concession_by_entry = {}
    method_cards = _load_frozen_method_cards(session)
    step_readings: Mapping[str, Mapping[str, Any]] = {}
    step_links: Mapping[str, Mapping[str, Any]] = {}
    if method_cards:
        from core.method_cards import named_links, readings

        try:
            step_readings = readings.load_step_readings(session, did) or {}
        except Exception:  # noqa: BLE001
            logger.debug("attack_patterns learner: step readings unavailable", exc_info=True)
        try:
            step_links = named_links.load_step_links(session, did) or {}
        except Exception:  # noqa: BLE001
            logger.debug("attack_patterns learner: step links unavailable", exc_info=True)
    dto = build_learner_storyline(
        rows, ref_index, strategy_cards=strategy_cards, method_cards=method_cards,
        step_readings=step_readings, step_links=step_links, with_predict=with_predict,
        concession_by_entry=concession_by_entry,
    )
    if dto.get("available"):
        dto["document_id"] = did
    return dto


def documents_with_storyline(session: Any, *, document_ids: Iterable[Any]) -> set[str]:
    """渡した教材のうち、確定した読み取りを持つものの ID（開幕の印）。空なら SQL を出さない。"""
    return readings_store.confirmed_document_ids(session, document_ids=document_ids)


# ---------------------------------------------------------------------------
# 攻略の型のカード（学習者向け）
# ---------------------------------------------------------------------------


def unavailable_card(card_key: Any, fact: str = FACT_STRATEGY_NOT_FROZEN) -> dict:
    return {"available": False, "card_key": str(card_key or ""), "card_ref": None, "facts": [fact]}


def build_learner_card(
    strategy_cards: Mapping[str, dict],
    method_cards: Mapping[str, dict],
    card_key: Any,
    *,
    papers: list[dict] | None = None,
) -> dict:
    """学習者向けのカードの DTO（凍結版だけ・許可したキーだけ）。``strategy_cards`` / ``method_cards`` は凍結版。

    ``papers`` は呼び出し側がコースの教材の中に閉じて作った ``[{document_id, title}]``（``None`` は読めなかった）。
    """
    key = str(card_key or "").strip()
    if not vocab.is_strategy_key(key):
        return unavailable_card(key, schema.FACT_CARD_KEY_UNKNOWN)
    row = strategy_cards.get(key)
    if row is None:
        return unavailable_card(key)
    try:
        dto = projection.build_card_dto(strategy_cards, method_cards, key)
    except Exception:  # noqa: BLE001 — 組み立ての失敗は画面を止めない（AK11）
        logger.warning("attack_patterns learner: card dto failed for %s", key, exc_info=True)
        return unavailable_card(key, schema.FACT_CARD_UNAVAILABLE)
    if not dto.get("available"):
        return unavailable_card(key)
    dto["card_ref"] = _strategy_ref(row)
    dto["status_label"] = schema.STATUS_LABEL_CONFIRMED
    dto["version_no"] = int(row.get("version_no") or row.get("latest_version_no") or 0)
    methods: list[dict] = []
    for ref in dto.get("methods") or []:
        mkey = str(ref.get("card_key") or "")
        if mkey not in method_cards:
            continue
        name = str((method_cards.get(mkey) or {}).get("name") or ref.get("name") or "")
        methods.append({"card_key": mkey, "level": ref.get("level"), "name": name, "mark": ref.get("mark")})
    dto["methods"] = methods
    dto["methods_facts"] = [] if methods else [FACT_NO_LEARNER_METHODS]
    alternatives: list[dict] = []
    for ref in dto.get("alternatives") or []:
        if ref.get("card_key") not in strategy_cards:
            continue
        alternatives.append({
            "card_key": ref["card_key"],
            "name": str(ref.get("name") or ""),
            "concession_name": str(ref.get("concession_name") or ""),
            "concession_text": str(ref.get("concession_text") or ref.get("concession_name") or ""),
            "shared_obstacles": [
                {"key": o.get("key"), "name": o.get("name")} for o in ref.get("shared_obstacles") or []
            ],
        })
    dto["alternatives"] = alternatives
    dto["alternatives_facts"] = [] if (alternatives or dto.get("any_obstacle")) else [FACT_NO_LEARNER_ALTERNATIVES]
    if papers is None:
        dto["papers"] = []
        dto["papers_facts"] = []
    else:
        dto["papers"] = [{"document_id": p["document_id"], "title": p["title"]} for p in papers if p.get("title")]
        dto["papers_facts"] = [] if dto["papers"] else [FACT_NO_LEARNER_PAPERS]
    return {k: v for k, v in dto.items() if k in LEARNER_CARD_KEYS}


def learner_card_papers(
    session: Any,
    strategy_row: Mapping[str, Any],
    *,
    allowed_document_ids: Iterable[Any],
) -> list[dict]:
    """カードの「現れる論文」（``allowed_document_ids`` = コースの教材の中で、確定した読み取りを持つ教材の題・題名順）。"""
    allowed = _uuid_set(allowed_document_ids)
    entry_id = strategy_row.get("entry_id")
    if not allowed or not entry_id:
        return []
    rows = readings_store.load_confirmed_readings(
        session, visible_document_ids=allowed, strategy_entry_id=entry_id
    )
    docs = sorted({str(r.get("document_id") or "") for r in rows if r.get("document_id")} & allowed)
    titles = derive.load_document_titles(session, docs) if docs else {}
    return sorted(
        [{"document_id": d, "title": titles[d]} for d in docs if titles.get(d)],
        key=lambda p: (p["title"], p["document_id"]),
    )


# ---------------------------------------------------------------------------
# 手法のカードの学習者 DTO への欄（``serves_strategies``）
# ---------------------------------------------------------------------------


def serves_strategies_for_learner(
    method_cards: Mapping[str, dict],
    strategy_cards: Mapping[str, dict],
    card_key: Any,
) -> list[dict]:
    """手法のカード → 仕える攻略の型（凍結版のある攻略の型だけ）``[{card_key, name, concession_name}]``。"""
    out: list[dict] = []
    for ref in resolve.strategies_for_method(card_key, method_cards, strategy_cards):
        if ref.get("card_key") in strategy_cards:
            out.append({"card_key": ref["card_key"], "name": ref["name"], "concession_name": ref["concession_name"],
                        "concession_text": ref.get("concession_text") or ref["concession_name"]})
    return out


__all__ = [
    "FACT_NO_LEARNER_ALTERNATIVES",
    "FACT_NO_LEARNER_METHODS",
    "FACT_NO_LEARNER_PAPERS",
    "FACT_STRATEGY_CARD_NOT_FROZEN",
    "FACT_STRATEGY_NOT_FROZEN",
    "LEARNER_CARD_KEYS",
    "PREDICT_MIN_OPTIONS",
    "STORYLINE_LABEL",
    "build_learner_card",
    "build_learner_storyline",
    "concession_kinds_from_rows",
    "load_concession_kinds_by_entry",
    "documents_with_storyline",
    "frozen_strategy_row",
    "learner_card_papers",
    "learner_row",
    "learner_storyline",
    "load_frozen_strategy_cards",
    "predict_options",
    "serves_strategies_for_learner",
    "unavailable_card",
    "unavailable_storyline",
]
