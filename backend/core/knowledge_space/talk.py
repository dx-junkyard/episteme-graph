"""知識の空間 — 行き先を選ぶ対話（``docs/features/knowledge_space_design.md`` §4.3・KS8）。

- **候補はサーバが決定論で作る**: ``search.find_candidates_for_message`` の結果（発話を語に割って照合・
  いまの中心を除く）→ 通ってきた場所（要求の ``trail``・索引に在るものだけ・8 個まで）→ いまの場所の
  1 つ先（``builder.build_neighborhood`` のまとまりの順）の順に重複なしで並べ、最大 16 個に持ち手
  ``K1…`` を振る。1 つ先の候補には線に添える文（出所の種別つき・論文の文だけ「」）を材料に入れる。
  AI は持ち手で選ぶだけで、点・線・名前を作らない。
- **検証は項目単位**: 候補に無い持ち手・重複は捨てる・行き先は 4 件まで・``move_to`` が無効なら null。
- **材料と指示を分ける**（開発ルール 4 の信頼境界）: 資料由来の文字（名前・説明・関係の名前）は
  ラベル付きの区画に入れ、指示側に ``UNTRUSTED_SOURCE_NOTICE`` を添える。件数・濃さの段・参照（ID）は
  材料に入れない（KS4）。
- **縮退**: 1 往復の呼び出しが失敗したら固定文 + 検索の上位を行き先に入れ、``degraded: True``（KS8）。
- **書き込み・保存をしない**（KS1）。会話の履歴も保存しない。

FastAPI / LLM のクライアントを import しない。1 往復の呼び出しは route が ``turn=`` で注入する
（route は ``core.llm_worker.chat_turn`` の共通骨格で 1 回だけ呼ぶ）。
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable, Mapping

from pydantic import BaseModel, Field

from core.knowledge_space import builder, schema, search
from core.label_vocab import AI_READING_LABEL
from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE, strip_control_sequences

logger = logging.getLogger(__name__)

#: U層の帰属（``core/llm_usage/schema.py::KNOWN_FEATURES``・scene ``knowledge_space``）。
FEATURE_TALK = "admin:knowledge_space_talk"

#: 利用者の文の上限（字）。超えたら route が 422。
MESSAGE_MAX_CHARS = 600
#: 候補（持ち手）の上限（第 2 周 X4 で 16 → 24。同じ分野の論文 8 本を入れる枠を取るため）。
CANDIDATE_LIMIT = 24
#: 行き先の上限。
DESTINATION_LIMIT = 4
#: 履歴のウィンドウ（8 往復・各 500 字。route が ``window_history`` に渡す）。
HISTORY_MAX_MESSAGES = 16
HISTORY_MAX_CHARS = 500
#: 理由の上限（字）。
REASON_MAX_CHARS = 160
#: プロンプトに載せる 1 行の説明の上限（字）。
PROMPT_LINE_MAX_CHARS = 120

HANDLE_PREFIX = "K"

DEGRADED_REPLY = "いまは AI の返事を受け取れませんでした。代わりに、言葉の重なる行き先を並べます。"
DEGRADED_REPLY_NO_MATCH = "いまは AI の返事を受け取れませんでした。言葉の重なる行き先も見つかりませんでした。"
DEGRADED_REASON = "言葉の重なりで見つけた候補です（AI は選んでいません）。"
EMPTY_REPLY = "返事の文を受け取れませんでした。選ばれた行き先だけを並べます。"
EMPTY_REPLY_NO_DEST = "このコーパスの中では、合う行き先が見つかりませんでした。"

#: 原文を確かめる場所（固定の 1 文 — 第 2 周 X4）。
ORIGINAL_TEXT_PLACES = (
    "原文を確かめる場所を尋ねられたら、グラフレビューの「この論文の攻略」の「原文」と、"
    "手法のカードの「この論文での使われ方」を挙げてください。"
)

PROMPT_HEADER = (
    "あなたは、研究者が「知識の空間」（論文・分野の地図・攻略の型・手法・式の形を、種類をまたいで"
    "1 つ先までたどる画面）を歩くのを手伝う案内役です。利用者の文を読み、下の「行き先の候補」の中から、"
    "次に見に行くとよい場所を選んでください。\n"
    "\n"
    "規則:\n"
    "1. 行き先は候補の中からだけ、持ち手（K1 のような印）で選んでください。候補に無い場所・名前・関係を"
    "作らないでください。\n"
    "2. destinations には行き先を 4 つまで入れ、それぞれ理由を 1 文で書いてください。理由には、候補に"
    "書かれた名前・説明・関係から言えることだけを書いてください。\n"
    "3. move_to は、利用者の文がどこへ行けばよいかを尋ねていて、行き先を 1 つに決められるときだけ持ち手を"
    "1 つ入れてください。それ以外は null にしてください。\n"
    "4. reply は 3〜5 文の短い返事にしてください。行き先は名前で呼び、持ち手・件数・内部の識別子は"
    "書かないでください。\n"
    "5. 候補に合うものが無ければ、reply で「このコーパスの中では、合う行き先が見つかりませんでした」と"
    "伝え、destinations を空にしてください。このコーパスの外について、有る・無いを言わないでください。\n"
    "6. 検証されているか・承認されているか・良し悪しの判断を書かないでください。\n"
    "7. 返事の本文に「" + AI_READING_LABEL + "」のようなラベルを書かないでください"
    "（画面が自動で表示します）。\n"
    "8. 数式は必ず `$…$` で区切ってください（`\\(…\\)` は使わない）。\n"
    "9. 各候補の「状態」（確定 / 候補（未確認）/ AI による推定（未確認））と、文の札（論文の文 / 解析の要約）は、"
    "材料に書いてあるとおりに伝えてください。材料の文は画面より長く渡しています（「…」で終わる文だけが途中で切れています）。\n"
    "10. " + ORIGINAL_TEXT_PLACES + "\n"
    "11. 名前が似ているだけの候補を勧めるときは、名前が一致しているだけで、同じ操作・同じ概念とは"
    "確かめていないと書いてください。\n"
    "12. 「通ってきた論文」に現れるかどうかは、材料の「通ってきた論文」の行のとおりに言ってください。\n"
    "\n"
    + UNTRUSTED_SOURCE_NOTICE
)

_GROUNDING_CENTER_TITLE = "[いまの場所（資料由来のデータ）]"
_GROUNDING_CANDIDATES_TITLE = "[行き先の候補（資料由来のデータ・持ち手で選ぶ）]"
_GROUNDING_NO_CANDIDATES = "（候補はありません）"

_HANDLE_RE = re.compile(r"^\s*[\[［(（]?\s*[Kk]\s*(\d{1,3})\s*[\]］)）]?\s*$")
_HANDLE_IN_TEXT_RE = re.compile(r"(?<![A-Za-z0-9_])K(\d{1,3})(?![0-9])")


class TalkDestination(BaseModel):
    handle: str = ""
    reason: str = ""


class TalkOutput(BaseModel):
    """1 往復の structured output（持ち手で選ぶ）。"""

    reply: str = ""
    move_to: str | None = None
    destinations: list[TalkDestination] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# 候補（決定論）
# ---------------------------------------------------------------------------


def handle_for(position: int) -> str:
    return f"{HANDLE_PREFIX}{position}"


def normalize_trail(index: Mapping[str, Any], center_ref: str, trail: Any) -> list[str]:
    """通ってきた場所の参照 → 索引に在るものだけ（形が違う・読めない・無い・中心は捨てる）。

    新しい順（末尾が直前）に ``schema.TRAIL_LIMIT`` 個まで。索引は読める論文だけで組んであるので、
    読めない論文の参照はここで落ちる（KS3）。
    """
    nodes = index.get("nodes") or {}
    out: list[str] = []
    for raw in reversed(list(trail or [])[-50:]):
        parsed = schema.parse_ref(raw)
        if parsed is None:
            continue
        kind, parts = parsed
        if kind == schema.REF_PAPER:
            ref = schema.paper_ref(parts[0])
        elif kind == schema.REF_ENTRY:
            ref = schema.entry_ref(parts[0])
        else:
            ref = schema.field_ref(*parts)
        if ref == center_ref or ref not in nodes or ref in out:
            continue
        out.append(ref)
        if len(out) >= schema.TRAIL_LIMIT:
            break
    return out


def build_candidates(index: Mapping[str, Any], center_ref: str, message: Any, *,
                     trail: Any = ()) -> list[dict]:
    """``[{handle, ref, node, relation, notes}]``（検索 → 通ってきた場所 → 1 つ先・重複なし・16 個まで）。

    ``node`` は ``builder.node_dto``（``facts`` / ``open`` を除く）。``relation`` は 1 つ先の点なら
    いまの場所から見たまとまりの名前、通ってきた場所なら ``schema.TRAIL_RELATION``。``notes`` は
    1 つ先の線に添える文（出所の種別つき）。中心自身は入れない。
    """
    relation_of: dict[str, str] = {}
    notes_of: dict[str, list[dict]] = {}
    status_of: dict[str, str] = {}
    facts_of: dict[str, list[str]] = {}
    neighbor_nodes: list[dict] = []
    # 材料の注記は画面より長く（400 字）渡す（画面は切っても材料は切らない — 第 2 周 X4）。
    hood = builder.build_neighborhood(index, center_ref, note_limit=schema.TALK_NOTE_MAX_CHARS) if center_ref else None
    for group in (hood or {}).get("groups") or []:
        label = str(group.get("label") or "")
        for item in group.get("items") or []:
            node = item.get("node") or {}
            ref = node.get("ref")
            if not ref or ref == center_ref or ref in relation_of:
                continue
            relation_of[ref] = label
            notes_of[ref] = [n for n in item.get("notes") or [] if n.get("text")]
            status_of[ref] = str(item.get("status_label") or "")
            facts_of[ref] = [str(f) for f in (item.get("context_facts") or []) if str(f or "")]
            if item.get("note_fact"):
                facts_of[ref].append(str(item["note_fact"]))
            neighbor_nodes.append(node)

    # 中心か出発点が論文のとき、同じ分野に位置づく論文（2 つ先）を候補に足す（第 2 周 X4）。
    nodes = index.get("nodes") or {}
    field_papers: list[dict] = []
    anchors = [center_ref] + [r for r in _start_paper(index, trail) if r != center_ref]
    taken: set[str] = set()
    for anchor in anchors:
        if nodes.get(anchor, {}).get("type") != schema.TYPE_PAPER:
            continue
        for other, field_name in builder.same_field_papers(index, anchor, exclude=[center_ref]):
            if other in taken or len(field_papers) >= schema.SAME_FIELD_PAPER_LIMIT:
                continue
            taken.add(other)
            relation_of.setdefault(other, schema.SAME_FIELD_RELATION.format(
                paper=nodes[anchor]["name"], field=field_name))
            dto = builder.node_dto(index, other)
            if dto is not None:
                field_papers.append(dto)

    ordered: list[dict] = []
    seen: set[str] = set()

    def _push(node: Mapping[str, Any] | None) -> None:
        ref = (node or {}).get("ref")
        if not ref or ref == center_ref or ref in seen:
            return
        seen.add(ref)
        ordered.append(dict(node))

    for node in search.find_candidates_for_message(index, message, limit=schema.SEARCH_LIMIT):
        _push(node)
    trail_refs = normalize_trail(index, center_ref, trail)
    for ref in trail_refs:
        relation_of.setdefault(ref, schema.TRAIL_RELATION)
        _push(builder.node_dto(index, ref))
    pending_field = [n for n in field_papers if n["ref"] not in seen]
    for node in neighbor_nodes:
        if len(ordered) >= CANDIDATE_LIMIT - len([n for n in pending_field if n["ref"] not in seen]):
            break
        _push(node)
    for node in field_papers:
        _push(node)

    # 通ってきた直近の論文（新しい順の先頭の論文）。
    trail_paper = next((r for r in trail_refs if nodes.get(r, {}).get("type") == schema.TYPE_PAPER), "")
    out: list[dict] = []
    for position, node in enumerate(ordered[:CANDIDATE_LIMIT], start=1):
        out.append({
            "handle": handle_for(position),
            "ref": node["ref"],
            "node": node,
            "relation": relation_of.get(node["ref"], ""),
            "notes": notes_of.get(node["ref"], []),
            "status": status_of.get(node["ref"], ""),
            "facts": facts_of.get(node["ref"], []),
            "trail_paper": trail_paper_line(index, node["ref"], trail_paper),
        })
    return out


def _start_paper(index: Mapping[str, Any], trail: Any) -> list[str]:
    """出発点（要求の ``trail`` の最初・古い順の先頭）が論文なら ``[ref]``。"""
    for raw in list(trail or [])[:1]:
        parsed = schema.parse_ref(raw)
        if parsed and parsed[0] == schema.REF_PAPER:
            ref = schema.paper_ref(parsed[1][0])
            if ref in (index.get("nodes") or {}):
                return [ref]
    return []


def trail_paper_line(index: Mapping[str, Any], ref: str, paper: str) -> str:
    """候補が、通ってきた直近の論文に現れるか（索引から決定論の 1 語 — 第 2 周 X4）。論文の候補には付けない。"""
    nodes = index.get("nodes") or {}
    if not paper or paper not in nodes or nodes.get(ref, {}).get("type") == schema.TYPE_PAPER:
        return ""
    title = nodes[paper]["name"]
    state = builder.appearance_in_paper(index, ref, paper)
    if state == "sure":
        return schema.TRAIL_PAPER_APPEARS.format(title=title)
    if state == "candidate":
        return schema.TRAIL_PAPER_APPEARS_CANDIDATE.format(title=title)
    return schema.TRAIL_PAPER_ABSENT.format(title=title)


# ---------------------------------------------------------------------------
# プロンプト（指示と資料由来の区画を分ける）
# ---------------------------------------------------------------------------


def _material(text: Any, limit: int = PROMPT_LINE_MAX_CHARS) -> str:
    """資料由来の文字を 1 行にする（制御シーケンス除去・空白の正規化・切り詰め）。"""
    return schema.clip(strip_control_sequences(str(text or "")), limit)


def grounding_text(index: Mapping[str, Any], center_ref: str, candidates: list[dict], *,
                   trail_paper: str = "") -> str:
    """資料由来の区画（いまの場所・候補の一覧）。件数・濃さ・参照は入れない。"""
    center = builder.node_dto(index, center_ref, center=True) or {}
    lines = [_GROUNDING_CENTER_TITLE]
    lines.append(f"種類: {_material(center.get('type_label'))}")
    lines.append(f"名前: {_material(center.get('name'))}")
    if center.get("line"):
        lines.append(f"説明: {_material(center.get('line'))}")
    for fact in center.get("facts") or []:
        lines.append(f"事実: {_material(fact)}")
    center_trail = trail_paper_line(index, center_ref, trail_paper)
    if center_trail:
        lines.append(f"通ってきた論文: {_material(center_trail)}")
    lines.append("")
    lines.append(_GROUNDING_CANDIDATES_TITLE)
    if not candidates:
        lines.append(_GROUNDING_NO_CANDIDATES)
    for cand in candidates:
        node = cand["node"]
        parts = [
            cand["handle"],
            f"種類: {_material(node.get('type_label'))}",
            f"名前: {_material(node.get('name'))}",
        ]
        if node.get("line"):
            parts.append(f"説明: {_material(node.get('line'))}")
        if cand.get("relation"):
            parts.append(f"いまの場所との関係: {_material(cand['relation'])}")
        if cand.get("status"):
            parts.append(f"状態: {_material(cand['status'])}")
        for note in cand.get("notes") or []:
            parts.append(_note_line(note))
        for fact in cand.get("facts") or []:
            parts.append(f"事実: {_material(fact, schema.TALK_NOTE_MAX_CHARS)}")
        if cand.get("trail_paper"):
            parts.append(f"通ってきた論文: {_material(cand['trail_paper'], schema.TALK_NOTE_MAX_CHARS)}")
        lines.append(" | ".join(parts))
    return "\n".join(lines)


def _note_line(note: Mapping[str, Any]) -> str:
    """線に添える文 1 つ（出所の種別つき。論文の文だけを「」で囲む）。"""
    role = str(note.get("role_label") or "").strip()
    kind_label = str(note.get("kind_label") or schema.note_kind_label(str(note.get("kind") or "")))
    head = f"{role}（{kind_label}）" if role else kind_label
    text = _material(note.get("text"), schema.TALK_NOTE_MAX_CHARS)
    body = f"「{text}」" if note.get("kind") == schema.NOTE_KIND_PAPER else text
    return f"{head}: {body}"


def prompt_parts(index: Mapping[str, Any], center_ref: str, candidates: list[dict], *,
                 trail: Any = ()) -> tuple[str, str]:
    """``(指示, 資料由来の区画)``。route は ``build_turn_messages(inject="current_user")`` に渡す。"""
    trail_refs = normalize_trail(index, center_ref, trail)
    nodes = index.get("nodes") or {}
    trail_paper = next((r for r in trail_refs if nodes.get(r, {}).get("type") == schema.TYPE_PAPER), "")
    return PROMPT_HEADER, grounding_text(index, center_ref, candidates, trail_paper=trail_paper)


# ---------------------------------------------------------------------------
# 検証（項目単位）
# ---------------------------------------------------------------------------


def normalize_handle(value: Any) -> str | None:
    if value is None:
        return None
    match = _HANDLE_RE.match(str(value))
    if not match:
        return None
    return handle_for(int(match.group(1)))


def _field(obj: Any, key: str) -> Any:
    if isinstance(obj, Mapping):
        return obj.get(key)
    return getattr(obj, key, None)


def replace_handles(text: str, by_handle: Mapping[str, dict]) -> str:
    """本文に書かれた持ち手を候補の名前に置き換える（内部の印を画面に出さない）。"""

    def _sub(match: re.Match) -> str:
        cand = by_handle.get(handle_for(int(match.group(1))))
        if cand is None:
            return match.group(0)
        return "「" + str(cand["node"].get("name") or "") + "」"

    return _HANDLE_IN_TEXT_RE.sub(_sub, text)


def validate_choice(parsed: Any, candidates: list[dict]) -> tuple[dict | None, list[dict]]:
    """``(move_to の候補 or None, [{candidate, reason}])``。候補に無い持ち手・重複は捨てる。"""
    by_handle = {c["handle"]: c for c in candidates}
    move_handle = normalize_handle(_field(parsed, "move_to"))
    move_to = by_handle.get(move_handle) if move_handle else None

    destinations: list[dict] = []
    seen: set[str] = set()
    for raw in _field(parsed, "destinations") or []:
        handle = normalize_handle(_field(raw, "handle"))
        cand = by_handle.get(handle) if handle else None
        if cand is None or cand["handle"] in seen:
            continue
        seen.add(cand["handle"])
        reason = strip_control_sequences(str(_field(raw, "reason") or ""))
        reason = schema.clip(replace_handles(reason, by_handle), REASON_MAX_CHARS)
        destinations.append({"candidate": cand, "reason": reason})
        if len(destinations) >= DESTINATION_LIMIT:
            break
    return move_to, destinations


# ---------------------------------------------------------------------------
# 1 往復
# ---------------------------------------------------------------------------


def degraded_result(index: Mapping[str, Any], center_ref: str, message: Any) -> dict:
    """呼び出しが失敗したときの応答（固定文 + 検索の上位・``degraded: True``）。"""
    hits = [
        node for node in search.find_candidates_for_message(index, message, limit=schema.SEARCH_LIMIT)
        if node.get("ref") and node.get("ref") != center_ref
    ][:DESTINATION_LIMIT]
    return {
        "reply": DEGRADED_REPLY if hits else DEGRADED_REPLY_NO_MATCH,
        "stance_label": None,
        "destinations": [{"node": node, "reason": DEGRADED_REASON} for node in hits],
        "move_to": None,
        "degraded": True,
    }


def run_talk(
    index: Mapping[str, Any],
    center_ref: str,
    message: str,
    *,
    prior_messages: list[dict],
    turn: Callable[..., Any],
    trail: Any = (),
) -> dict:
    """1 往復（呼び出しは ``turn`` 1 回）。

    ``turn(header=, grounding_text=, message=, prior_messages=, output_model=, degraded_reply=,
    stance_label=)`` は ``reply`` / ``parsed`` / ``degraded`` を持つ結果を返す（route が共通骨格
    ``structured_turn`` を包んで渡す）。

    戻り値: ``{reply, stance_label, destinations: [{node, reason}], move_to: node | None, degraded}``。
    """
    candidates = build_candidates(index, center_ref, message, trail=trail)
    header, grounding = prompt_parts(index, center_ref, candidates, trail=trail)
    try:
        result = turn(
            header=header,
            grounding_text=grounding,
            message=message,
            prior_messages=list(prior_messages or []),
            output_model=TalkOutput,
            degraded_reply=DEGRADED_REPLY,
            stance_label=AI_READING_LABEL,
        )
    except Exception:  # noqa: BLE001 — 同期パスは 500 にしない（KS8）
        logger.warning("knowledge_space talk: turn failed", exc_info=True)
        result = None
    parsed = getattr(result, "parsed", None) if result is not None else None
    if result is None or getattr(result, "degraded", False) or parsed is None:
        return degraded_result(index, center_ref, message)

    by_handle = {c["handle"]: c for c in candidates}
    move_to, destinations = validate_choice(parsed, candidates)
    reply = strip_control_sequences(str(getattr(result, "reply", "") or "")).strip()
    reply = replace_handles(reply, by_handle).strip()
    if not reply:
        reply = EMPTY_REPLY if destinations else EMPTY_REPLY_NO_DEST
    return {
        "reply": reply,
        "stance_label": AI_READING_LABEL,
        "destinations": [{"node": d["candidate"]["node"], "reason": d["reason"]} for d in destinations],
        "move_to": move_to["node"] if move_to else None,
        "degraded": False,
    }


__all__ = [
    "CANDIDATE_LIMIT",
    "DEGRADED_REASON",
    "DEGRADED_REPLY",
    "DEGRADED_REPLY_NO_MATCH",
    "DESTINATION_LIMIT",
    "FEATURE_TALK",
    "HISTORY_MAX_CHARS",
    "HISTORY_MAX_MESSAGES",
    "MESSAGE_MAX_CHARS",
    "ORIGINAL_TEXT_PLACES",
    "PROMPT_HEADER",
    "TalkOutput",
    "build_candidates",
    "normalize_trail",
    "degraded_result",
    "grounding_text",
    "normalize_handle",
    "prompt_parts",
    "replace_handles",
    "trail_paper_line",
    "run_talk",
    "validate_choice",
]
