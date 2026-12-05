"""手法のカード — 「まだ分からない」の痕跡と k-匿名の集約（Phase 4・§9.1・MC-O2）。

設計: ``docs/features/method_cards_design.md`` §9.1（カードを直す回路）/ §15（MC-O2 = k-匿名の集約として
教員に見せる。個人は出さない・評価に使わない・制度指標カタログで定義を公開する・本人のわたしの記録に出る）。

- 痕跡は ``interest_traces`` の kind ``card_unclear``（露出宣言の正本は ``core/trace_registry.py``）。
  payload はカードのキー・版・段だけ（自由記述なし）。書き込みは ``services.record_interest_trace`` の
  唯一入口を route が呼ぶ（TR1）。本モジュールは payload の組み立て・重複の確認・取り消し（status 遷移）・
  集約だけを持つ。
- **取り消しは ``status='dismissed'`` 遷移**（行を消さない = MC9 / CR8 と同型）。本人の行だけ。
- 集約はカード × 版の単位で ``COUNT(DISTINCT user_id)``。``core/privacy.py`` の k 未満は返さない・件数は
  レンジだけ。取り消し済みは数えない。user_id・時刻・個人の行は返さない（MC7）。
- G層ルール ``method_card.unclear_pending`` も同じ集約を読む（正本を 1 つにする）。

FastAPI / LLM を import しない。セッションは呼び出し側が管理する（commit / rollback / close を行わない）。
"""

from __future__ import annotations

import logging
import uuid
from typing import Any, Mapping

from sqlalchemy import text as sa_text

from core import privacy
from core.method_cards import vocab

logger = logging.getLogger(__name__)

#: 痕跡の kind（``core/trace_registry.py`` に宣言）。
TRACE_KIND_CARD_UNCLEAR = "card_unclear"
#: 有効な状態と取り消し後の状態（行を消さない）。
STATUS_OPEN = "open"
STATUS_DISMISSED = "dismissed"

#: 記録した後に画面へ返す事実文（押した後に何が起きるか）。
FACT_UNCLEAR_RECORDED = (
    "「まだ分からない」を記録しました。あなたの名前は教員に見えません。"
    "このカードについて同じ声が一定数を超えると、人数のレンジだけが教員に届き、カードを直す材料になります。"
)
#: 教員ロールが押したとき（痕跡にしない — §9.1）。
FACT_UNCLEAR_TEACHER_NOT_RECORDED = (
    "教員の「まだ分からない」は記録しません。カードはナレッジライブラリで直せます。"
)
#: 取り消したとき。
FACT_UNCLEAR_WITHDRAWN = "「まだ分からない」を取り消しました。集約には数えません。"

#: 集約の事実文（件数を書かない）。
FACT_INSIGHTS_EMPTY = (
    "いま教員に見せられる「まだ分からない」の集約はありません"
    "（声が無いのか、人数が最小集計単位に満たないのかは区別しません）。"
)
FACT_INSIGHT_NEWER_FROZEN = "この声は前の版に対するもので、そのあと新しい版が凍結されています。"
FACT_INSIGHT_CURRENT = "この声はいま学習者に届いている版に対するものです。"


def _uuid(value: Any) -> str | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return str(uuid.UUID(text))
    except (ValueError, AttributeError, TypeError):
        return None


def build_payload(card_key: str, version_no: int, level: str) -> dict:
    """痕跡の payload（カードのキー・版・段だけ。自由記述を持たない）。"""
    return {
        "card_key": str(card_key or ""),
        "version_no": int(version_no or 0),
        "level": str(level or ""),
    }


def open_trace_for(session: Any, user_id: Any, course_id: str, card_key: str, version_no: int) -> str | None:
    """本人がこのコースで同じカード・同じ版に付けた有効な「まだ分からない」（あればその id）。"""
    uid = _uuid(user_id)
    if uid is None or not str(card_key or "").strip():
        return None
    row = session.execute(
        sa_text(
            "SELECT id::text AS id FROM interest_traces "
            "WHERE user_id = CAST(:uid AS uuid) AND course_id = :cid "
            "AND kind = 'card_unclear' AND status = 'open' "
            "AND payload->>'card_key' = :card_key "
            "AND COALESCE(payload->>'version_no', '') = :version_no "
            "ORDER BY created_at DESC LIMIT 1"
        ),
        {"uid": uid, "cid": str(course_id or ""), "card_key": str(card_key),
         "version_no": str(int(version_no or 0))},
    ).mappings().fetchone()
    return str(row["id"]) if row else None


def withdraw(session: Any, user_id: Any, trace_id: Any) -> bool:
    """本人の「まだ分からない」を ``dismissed`` へ遷移させる（行を消さない）。他人・不在は ``False``。"""
    uid = _uuid(user_id)
    tid = _uuid(trace_id)
    if uid is None or tid is None:
        return False
    row = session.execute(
        sa_text(
            "UPDATE interest_traces SET status = 'dismissed' "
            "WHERE id = CAST(:tid AS uuid) AND user_id = CAST(:uid AS uuid) "
            "AND kind = 'card_unclear' AND status = 'open' RETURNING id"
        ),
        {"tid": tid, "uid": uid},
    ).fetchone()
    return row is not None


def aggregate_unclear(session: Any) -> list[dict]:
    """カード × 版の k-匿名集約（k 未満は返さない・件数はレンジだけ・取り消し済みは数えない）。

    戻り値: ``[{card_key, version_no, level, count_range}]``（カードのキー・版の順）。user_id・時刻は返さない。
    """
    rows = session.execute(
        sa_text(
            "SELECT COALESCE(payload->>'card_key', '') AS card_key, "
            "COALESCE(payload->>'version_no', '0') AS version_no, "
            "COALESCE(MAX(payload->>'level'), '') AS level, "
            "COUNT(DISTINCT user_id) AS learners "
            "FROM interest_traces "
            "WHERE kind = 'card_unclear' AND status = 'open' "
            "GROUP BY 1, 2 ORDER BY 1, 2"
        )
    ).mappings().fetchall()
    out: list[dict] = []
    for row in rows:
        learners = int(row.get("learners") or 0)
        if not privacy.meets_k_anonymity(learners):
            continue
        card_key = str(row.get("card_key") or "")
        if vocab.parse_card_key(card_key) is None:
            continue
        try:
            version_no = int(str(row.get("version_no") or "0"))
        except ValueError:
            version_no = 0
        out.append({
            "card_key": card_key,
            "version_no": version_no,
            "level": str(row.get("level") or ""),
            "count_range": privacy.bucket_count_range(learners),
        })
    return out


def insights_dto(rows: list[Mapping[str, Any]], cards: Mapping[str, dict]) -> dict:
    """教員向けの集約の DTO（``cards`` は ``store.load_cards`` — 教員向け・候補を含む）。

    ``{items: [{card_key, card_ref, name, version_no, count_range, newer_version_frozen, fact}], facts}``。
    ``newer_version_frozen`` は声の版より新しい凍結版があるか（直した後も声が続くかを版ごとに見る — §9.1）。
    """
    from core.method_cards import projection

    items: list[dict] = []
    for row in rows or []:
        card_key = str(row.get("card_key") or "")
        card = cards.get(card_key) or {}
        ref = projection._ref_for_card_key(card_key, cards)  # noqa: SLF001 — 参照は resolve 経由
        latest = int(card.get("latest_version_no") or 0)
        version_no = int(row.get("version_no") or 0)
        newer = latest > version_no
        items.append({
            "card_key": card_key,
            "card_ref": ref,
            "name": str(card.get("name") or (ref or {}).get("name") or ""),
            "version_no": version_no,
            "count_range": str(row.get("count_range") or ""),
            "newer_version_frozen": newer,
            "fact": FACT_INSIGHT_NEWER_FROZEN if newer else FACT_INSIGHT_CURRENT,
        })
    return {"items": items, "facts": [] if items else [FACT_INSIGHTS_EMPTY]}


def pending_rows(rows: list[Mapping[str, Any]], latest_versions: Mapping[str, int]) -> list[dict]:
    """G層ルール用: 集約に出た行のうち、その版以降に凍結が無いもの（カードごとに最新の版の行 1 つ）。"""
    best: dict[str, dict] = {}
    for row in rows or []:
        card_key = str(row.get("card_key") or "")
        version_no = int(row.get("version_no") or 0)
        latest = int(latest_versions.get(card_key) or 0)
        if latest > version_no:
            continue
        current = best.get(card_key)
        if current is None or version_no > int(current.get("version_no") or 0):
            best[card_key] = dict(row)
    return [best[k] for k in sorted(best)]


__all__ = [
    "FACT_INSIGHTS_EMPTY",
    "FACT_INSIGHT_CURRENT",
    "FACT_INSIGHT_NEWER_FROZEN",
    "FACT_UNCLEAR_RECORDED",
    "FACT_UNCLEAR_TEACHER_NOT_RECORDED",
    "FACT_UNCLEAR_WITHDRAWN",
    "STATUS_DISMISSED",
    "STATUS_OPEN",
    "TRACE_KIND_CARD_UNCLEAR",
    "aggregate_unclear",
    "build_payload",
    "insights_dto",
    "open_trace_for",
    "pending_rows",
    "withdraw",
]
