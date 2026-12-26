"""購読条件 → arXiv 検索 → 候補への注釈（読み時導出）。

設計正本: ``docs/features/paper_discovery_design.md`` §4.2 / §3 の4層のじょうご。

このモジュールの責務:

1. 購読条件（カテゴリ / キーフレーズ / 著者）から arXiv の ``search_query`` を
   決定論的に組み立てる。
2. arXiv API の結果に「取り込み済み / 見送り済み / 新規」の状態と「なぜ候補か」
   （一致したキーフレーズ）を**読み時導出で**注釈する。候補は保存しない（PD5）。

不変条項:

- **候補テーブルを持たない**（PD5）。取り込み済み判定は ``documents.source_url``
  から、見送り判定は ``paper_discovery_dismissals`` から毎回導出する。
- **数値スコア・類似度を DTO に入れない**（PD4）。「なぜ候補か」は一致した
  概念名の列挙であって点数ではない。並び順は arXiv の新着順そのもの。
- **閉世界の正直さ**（PD6）: 返す DTO には検索条件（``query``）と
  :data:`CLOSED_WORLD_NOTE` を必ず同梱し、「この分野の論文は他にない」と
  読める形にしない。条件が空なら API を呼ばず、空一覧を「該当なし」と偽らない。
- FastAPI 非 import・``core.llm`` 非 import。
"""

from __future__ import annotations

import logging
import re
from typing import Any, Optional

from sqlalchemy import text as sa_text

from core.paper_discovery import arxiv_client, metadata_cache, store
from core.paper_discovery import ingest_queue as _ingest_queue
from episteme_graph.agents.alias_matching import text_mentions_alias
from core.paper_discovery.schema import (
    normalize_arxiv_id,
    normalize_authors,
    normalize_categories,
    normalize_keyphrases,
)

logger = logging.getLogger(__name__)

#: 候補一覧に必ず添える事実文（PD6）。一覧の上に常時表示する。
CLOSED_WORLD_NOTE = "この一覧は検索条件に一致した範囲のみを示します。"

#: 1回の検索で取得する既定件数。
DEFAULT_MAX_RESULTS = 50

#: 検索の網の広さの事実文（``result["total_note"]``・paper_radar_design.md §28・IK-1392）。
#: arXiv が返す該当件数（``totalResults``）は画面に数字では出さず、並べた候補が一致した論文の
#: すべてか・一部か・ごく一部か、の 3 段の事実文にする（PD4 / PR2 — 件数そのものは読む人の
#: 判断の材料にならず、「網が広すぎる」ことだけが要る）。
TOTAL_NOTE_ALL = "条件に一致した論文はすべて一覧に並べています。"
TOTAL_NOTE_PART = "条件に一致した論文のうち、取得した一部を並べています。"
TOTAL_NOTE_VERY_BROAD = (
    "条件に一致する論文がとても多く、並べているのはそのごく一部です。"
    "キーフレーズを足すか外すかして網を絞ると、近い論文が並びやすくなります。"
)
#: 「とても多い」の下限（arXiv の該当件数）。env にしない・値を変えるときは §28 に実測を足す
#: （実測: 主題の語 1 つで数百〜数千件、上位の一般語を含む OR で十万件を超えた）。
TOTAL_VERY_BROAD_MIN = 10000


def total_scope_note(total: Any, shown: Any) -> str:
    """該当件数を段階の事実文にする（純関数・§28）。候補ゼロでは空（言うことが無い）。"""
    try:
        total_value = int(total or 0)
        shown_value = int(shown or 0)
    except (TypeError, ValueError):
        return ""
    if total_value <= 0 or shown_value <= 0:
        return ""
    if total_value <= shown_value:
        return TOTAL_NOTE_ALL
    if total_value >= TOTAL_VERY_BROAD_MIN:
        return TOTAL_NOTE_VERY_BROAD
    return TOTAL_NOTE_PART


# ---------------------------------------------------------------------------
# クエリ組み立て
# ---------------------------------------------------------------------------


def _group(terms: list[str]) -> str:
    """OR 結合した項を括弧でくくる（空なら空文字）。"""
    cleaned = [t for t in terms if t]
    if not cleaned:
        return ""
    return "(" + " OR ".join(cleaned) + ")"


#: 長い句の「語のすべて」照合で語として数えない機能語（:func:`keyphrase_content_words`）。
#: 検索語の語彙ではなく英語の機能語の一般表（domain-independent）。
_PHRASE_FUNCTION_WORDS = frozenset(
    "a an the of and or in on at to for from by with into via as".split()
)
#: 語のすべての照合に倒す句の最小の内容語数（radar 設計書 §26・IK-1225）。
RELAXED_PHRASE_MIN_CONTENT_WORDS = 3


def keyphrase_content_words(text: Any) -> list[str]:
    """句の内容語（機能語を除いた語・表示形のまま・出現順）。"""
    return [
        w for w in re.split(r"\s+", str(text or "").replace('"', "").strip())
        if w and w.casefold() not in _PHRASE_FUNCTION_WORDS
    ]


def _is_distinctive_word(word: str, index: int) -> bool:
    """句の中で主題を担う語の手がかり（ハイフン・数字・語中の大文字・2 語目以降の大文字）。"""
    if "-" in word or any(ch.isdigit() for ch in word):
        return True
    if any(ch.isupper() for ch in word[1:]):
        return True
    return index > 0 and word[:1].isupper()


def keyphrase_matches_all_words(text: Any) -> bool:
    """長い句を「語のすべて」でも照合するか（純関数・radar 設計書 §26・IK-1225）。

    arXiv の ``all:"…"`` は句の完全一致で、``Horndeski theory of gravity`` のような
    言い回しの句は同じ主題の論文（``Horndeski gravity`` / ``Horndeski theories``）に
    1 件も当たらない（T2 所見 7）。内容語が :data:`RELAXED_PHRASE_MIN_CONTENT_WORDS` 語以上で、
    ``of`` を挟む複合語か、主題を担う語（ハイフン語・数字・語中や 2 語目以降の大文字 —
    ``N-body`` / ``Horndeski``）を含む句だけ、完全一致に加えて「内容語のすべてを含む」も
    照合の対象にする。内容語がすべて小文字の一般語の句（``Linear perturbation theory``）は
    完全一致のまま（語のすべてに倒すと網が一般語に広がる）。
    """
    raw = str(text or "").replace('"', "").strip()
    words = keyphrase_content_words(raw)
    if len(words) < RELAXED_PHRASE_MIN_CONTENT_WORDS:
        return False
    if re.search(r"\bof\b", raw, flags=re.IGNORECASE):
        return True
    return any(_is_distinctive_word(w, i) for i, w in enumerate(words))


def keyphrase_query_term(text: Any) -> str:
    """1 つのキーフレーズの arXiv 検索項（完全一致 + 長い句は内容語の AND・§26）。

    検索項と画面の一致チップ（:func:`matched_keyphrases`）は同じ規則で決める
    （:func:`keyphrase_matches_all_words`）。各語は引用符で囲む（``N-body`` の
    ハイフンを演算子に読ませない）。
    """
    phrase = str(text or "").replace('"', "").strip()
    exact = 'all:"{}"'.format(phrase)
    if not keyphrase_matches_all_words(phrase):
        return exact
    words = " AND ".join('all:"{}"'.format(w) for w in keyphrase_content_words(phrase))
    return "({} OR ({}))".format(exact, words)


def build_search_query(
    categories: Any = None,
    keyphrases: Any = None,
    followed_authors: Any = None,
) -> str:
    """購読条件から arXiv の ``search_query`` 文字列を組み立てる。

    - カテゴリ: ``(cat:astro-ph.CO OR cat:astro-ph.GA)``（第1層 = 網 / 再現率）
    - キーフレーズ: ``(all:"dark energy" OR all:"w0waCDM")``（第2層 = 絞り / 精度）。
      ``enabled=False`` のフレーズは**使わない**（外した状態は保存されているが
      検索には効かせない）。
    - 著者: ``(au:"Doe, J")``（補助シグナル。土台にはしない — 設計書 §3）

    非空のグループ同士は ``AND`` で結合する。条件が1つも無ければ空文字を返す
    （呼び出し側は API を呼ばない — PD6）。

    キーフレーズは文字列でも ``{"text", "enabled"}`` の辞書でも受ける。
    """
    category_terms = [f"cat:{c}" for c in normalize_categories(categories)]
    phrase_terms = [
        keyphrase_query_term(p["text"])
        for p in normalize_keyphrases(keyphrases)
        if p.get("enabled", True)
    ]
    author_terms = [
        'au:"{}"'.format(a.replace('"', "")) for a in normalize_authors(followed_authors)
    ]

    groups = [
        _group(category_terms),
        _group(phrase_terms),
        _group(author_terms),
    ]
    return " AND ".join(g for g in groups if g)


# ---------------------------------------------------------------------------
# 取り込み済み判定（documents.source_url からの読み時導出）
# ---------------------------------------------------------------------------


def ingested_arxiv_ids(session) -> set[str]:
    """``documents.source_url`` から導出した「取り込み済み」arXiv ID の集合。

    URL 経由で取り込まれた document のみ判定できる（手動アップロードされた同一
    論文は判定できない — 設計書 §8 の非スコープ。UI は事実として注記する、PD6）。
    """
    rows = session.execute(
        sa_text(
            """
            SELECT source_url
              FROM documents
             WHERE source_url IS NOT NULL
               AND source_url <> ''
            """
        )
    ).fetchall()
    out: set[str] = set()
    for row in rows:
        arxiv_id = normalize_arxiv_id(row[0])
        if arxiv_id:
            out.add(arxiv_id)
    return out


# 「取り込み済み」判定の正本は ingest_queue に置く（取り込みの弁 = API と worker も同じ判定を
# 使う — IK-0796。worker は arxiv_client を import するこのモジュールを読めない（PD1））。
# 候補一覧・レーダーは従来どおり ``search.visible_ingested_documents`` で呼べる（再エクスポート）。
visible_ingested_documents = _ingest_queue.visible_ingested_documents


def matched_keyphrases(entry_payload: dict, keyphrases: list[dict]) -> list[str]:
    """候補のタイトル + 要旨に現れた（enabled な）キーフレーズを返す。

    「なぜ候補か」を1行で示すための材料（ブラックボックスのおすすめにしない）。
    **一致度の数値は返さない**（PD4）。照合は語境界付きの正本
    ``episteme_graph.agents.alias_matching.text_mentions_alias`` に寄せる（radar 設計書
    §21 A'・``rule-enforced-per-surface`` の是正）: 3 文字以下の語は大小区別の単語完全
    一致（``P`` / ``B`` が ``Power`` や ``bias`` の中に当たらない）、それより長い語は
    大小無視の語境界付き一致。ハイフンと空白の連なりは同じ区切りとみなす
    （``large-scale structure`` は ``Large Scale Structure`` にも当たる — arXiv の
    ``all:`` の照合と画面のチップを食い違わせない。§20 A）。
    """
    haystack = _match_form(
        " ".join(
            [
                str(entry_payload.get("title") or ""),
                str(entry_payload.get("summary") or ""),
            ]
        )
    )
    if not haystack.strip():
        return []
    hits: list[str] = []
    for phrase in keyphrases or ():
        if not phrase.get("enabled", True):
            continue
        text = str(phrase.get("text") or "").strip()
        if not text:
            continue
        if text_mentions_alias(haystack, _match_form(text)):
            hits.append(text)
        elif keyphrase_matches_all_words(text) and all(
            text_mentions_alias(haystack, _match_form(word))
            for word in keyphrase_content_words(text)
        ):
            # 検索項と同じ規則（§26）: 長い句は内容語のすべてで当たっても一致とする。
            hits.append(text)
    return hits


def _match_form(text: str) -> str:
    """一致チップの照合形（ハイフンと空白の連なりを 1 つの空白に。大小は保つ —
    短い語の大小区別は ``alias_matching`` の規約）。"""
    return re.sub(r"[\s\-]+", " ", str(text or "")).strip()


# ---------------------------------------------------------------------------
# 検索の実行
# ---------------------------------------------------------------------------


def run_search(
    session,
    domain_key: str,
    *,
    categories: Any = None,
    keyphrases: Any = None,
    followed_authors: Any = None,
    start: int = 0,
    max_results: int = DEFAULT_MAX_RESULTS,
    arxiv_blocked_note: str = "",
) -> dict:
    """購読条件で arXiv を検索し、注釈付きの候補一覧を返す。

    ``categories`` / ``keyphrases`` / ``followed_authors`` を渡した場合は保存済みの
    購読条件より優先する（保存せずに条件を試せる — 購読の書き換えは教員の明示
    保存だけ、PD3）。副作用は ``last_checked_at`` の更新と、arXiv が返した
    メタデータ（外部事実）の写しの記録（migration 085）だけで、**候補は保存しない**
    （PD5。写しが CC3 と同型の明示例外である理由は ``paper_radar_design.md`` §14）。

    Args:
        arxiv_blocked_note: arXiv からアクセスを制限されていると**呼ぶ前から分かって
            いる**ときの事実文（正本は ``radar.NOTE_ARXIV_BLOCKED``。文言を受け取るのは
            ``search`` が ``radar`` を import しないため）。非空なら arXiv を呼ばず、
            ``candidates=[]`` / ``arxiv_blocked=True`` / この文を前置した
            ``closed_world_note`` を返し、``last_checked_at`` も更新しない
            （**探していないのに「確かめた」と記録しない** — 設計書 §14.7）。

    Returns:
        ``{"domain_key", "query", "total", "start", "candidates", "closed_world_note",
        "arxiv_blocked"}``。``candidates`` の各要素は :meth:`ArxivEntry.to_dict` に
        ``status``（``new`` / ``ingested`` / ``dismissed``）と ``matched_keyphrases``
        を足したもの。条件が空なら arXiv を呼ばず ``query=""`` / ``candidates=[]``
        を返す（PD6）。``arxiv_blocked`` は**常に付く**（制限されていないことも明示する）。

    Raises:
        arxiv_client.ArxivApiError: arXiv API への到達・応答・パースの失敗。
            呼び出し側が事実文で degrade する（空一覧を「該当なし」と偽らない）。
    """
    key = str(domain_key or "").strip()
    subscription: Optional[dict] = store.get_subscription(session, key) if key else None

    effective_categories = normalize_categories(
        categories if categories is not None else (subscription or {}).get("arxiv_categories")
    )
    effective_keyphrases = normalize_keyphrases(
        keyphrases if keyphrases is not None else (subscription or {}).get("keyphrases")
    )
    effective_authors = normalize_authors(
        followed_authors
        if followed_authors is not None
        else (subscription or {}).get("followed_authors")
    )

    query = build_search_query(
        effective_categories, effective_keyphrases, effective_authors
    )

    blocked_note = " ".join(str(arxiv_blocked_note or "").split())
    result: dict = {
        "domain_key": key,
        "query": query,
        "total": 0,
        "start": max(0, int(start or 0)),
        "candidates": [],
        "closed_world_note": CLOSED_WORLD_NOTE,
        "arxiv_blocked": bool(blocked_note),
    }
    if blocked_note:
        # 制限されていると分かっている間は arXiv を呼ばない（呼んでも同じ結果で、
        # ブロックの窓を人の操作で延ばすだけ — §14.7）。空一覧は「該当なし」ではなく
        # 「探していない」なので、その事実を候補一覧の上に必ず出す。
        result["note"] = blocked_note
        result["closed_world_note"] = blocked_note + CLOSED_WORLD_NOTE
        return result
    if not query:
        # 条件ゼロで arXiv を呼ばない（分野と無関係な全件が返るため — PD6）。
        return result

    total, entries = arxiv_client.search(
        query, start=result["start"], max_results=max_results
    )
    # 引けたメタデータ（外部事実）の写しを残す（migration 085 / 設計書 §14）。
    metadata_cache.remember(session, entries)

    ingested = ingested_arxiv_ids(session)
    dismissed = store.dismissed_ids(session, key) if key else set()

    candidates: list[dict] = []
    for entry in entries:
        payload = entry.to_dict()
        arxiv_id = payload.get("arxiv_id") or ""
        if arxiv_id in ingested:
            status = "ingested"
        elif arxiv_id in dismissed:
            status = "dismissed"
        else:
            status = "new"
        payload["status"] = status
        payload["matched_keyphrases"] = matched_keyphrases(payload, effective_keyphrases)
        candidates.append(payload)

    if key:
        # コーパス回遊層「地図の端 — 外の輪」（corpus_roaming_design.md §6.2）が読む
        # 集約1ビットを同時に上書きする。保存するのは「新規候補が1件以上あったか」
        # だけで、候補そのものは保存しない（PD5）。
        store.touch_last_checked(
            session,
            key,
            found_new=any(c.get("status") == "new" for c in candidates),
        )

    result["total"] = int(total or 0)
    result["candidates"] = candidates
    note = total_scope_note(result["total"], len(candidates))
    if note:
        result["total_note"] = note
    return result
