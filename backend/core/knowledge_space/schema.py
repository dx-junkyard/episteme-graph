"""知識の空間 — 語彙・参照・定数の正本（``docs/features/knowledge_space_design.md`` §3 / §4 / §5）。

- 種類・関係・濃さの段・出所・凡例の文はここが正本（KS5）。画面は DTO の ``legend`` を描くだけ。
- 既存の語彙表にあるもの（ライブラリの種別の日本語名）は ``core.library.schema`` から引く。
- 分野の濃さの段の境目はここの定数（画面と DTO に出さない — KS4）。

FastAPI / sqlalchemy / LLM を import しない純データ。
"""

from __future__ import annotations

import re
from typing import Any

# ---------------------------------------------------------------------------
# 点の種類と上下の段（§3.1・KS7）
# ---------------------------------------------------------------------------

TYPE_PAPER = "paper"
TYPE_FIELD = "field"
TYPE_STRATEGY = "strategy"
TYPE_METHOD = "method"
TYPE_EQUATION = "equation"
TYPE_PART = "part"

TYPES: tuple[str, ...] = (TYPE_FIELD, TYPE_STRATEGY, TYPE_METHOD, TYPE_EQUATION, TYPE_PART, TYPE_PAPER)

#: 上下の段（0 = 下・4 = 上）。画面はこれを高さに写す。
LEVELS: dict[str, int] = {
    TYPE_PAPER: 0,
    TYPE_METHOD: 2,
    TYPE_EQUATION: 2,
    TYPE_PART: 2,
    TYPE_STRATEGY: 3,
    TYPE_FIELD: 4,
}

#: 種類の名前（ライブラリの種別に無い呼び名だけをここに置く。part はライブラリの種別の日本語名）。
TYPE_LABELS: dict[str, str] = {
    TYPE_FIELD: "分野",
    TYPE_STRATEGY: "攻略の型",
    TYPE_METHOD: "手法",
    TYPE_EQUATION: "式の形",
    TYPE_PART: "そのほかの部品",
    TYPE_PAPER: "論文",
}

SUB_REGION = "region"
SUB_CONCEPT = "concept"
SUB_FAMILY = "family"
SUB_KIND = "kind"
SUB_NAMED = "named"

#: 同じ種類の中の段の呼び名（``type_label`` に括弧で添える）。
SUB_LABELS: dict[tuple[str, str], str] = {
    (TYPE_FIELD, SUB_REGION): "領域",
    (TYPE_FIELD, SUB_CONCEPT): "概念",
    (TYPE_METHOD, SUB_FAMILY): "族",
    (TYPE_METHOD, SUB_KIND): "型",
    (TYPE_METHOD, SUB_NAMED): "名前のある手法",
}


def type_label(node_type: str, sub: str = "", entry_type: str = "") -> str:
    """点の種類の日本語名（sub を反映。part はライブラリの種別の日本語名）。"""
    if node_type == TYPE_PART and entry_type:
        from core.library.schema import entry_type_label

        return entry_type_label(entry_type)
    base = TYPE_LABELS.get(node_type, "")
    sub_label = SUB_LABELS.get((node_type, sub))
    return f"{base}（{sub_label}）" if sub_label else base


# ---------------------------------------------------------------------------
# 参照（§3.1）
# ---------------------------------------------------------------------------

REF_PAPER = "paper"
REF_FIELD = "field"
REF_ENTRY = "entry"

REF_MAX_CHARS = 400
_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


def paper_ref(document_id: Any) -> str:
    return f"{REF_PAPER}:{str(document_id or '').strip().lower()}"


def entry_ref(entry_id: Any) -> str:
    return f"{REF_ENTRY}:{str(entry_id or '').strip().lower()}"


def field_ref(domain_key: Any, node_id: Any) -> str:
    return f"{REF_FIELD}:{str(domain_key or '').strip()}:{str(node_id or '').strip()}"


def parse_ref(ref: Any) -> tuple[str, tuple[str, ...]] | None:
    """参照 → ``(kind, parts)``。形が違えば ``None``（route は 404 に写す）。

    ``paper:{uuid}`` → ``("paper", (uuid,))`` / ``entry:{uuid}`` → ``("entry", (uuid,))`` /
    ``field:{domain_key}:{node_id}`` → ``("field", (domain_key, node_id))``（node_id 側のコロンは保つ）。
    """
    text = str(ref or "").strip()
    if not text or len(text) > REF_MAX_CHARS:
        return None
    kind, sep, rest = text.partition(":")
    if not sep or not rest:
        return None
    if kind in (REF_PAPER, REF_ENTRY):
        return (kind, (rest.lower(),)) if _UUID_RE.match(rest) else None
    if kind == REF_FIELD:
        domain_key, sep2, node_id = rest.partition(":")
        if not sep2 or not domain_key.strip() or not node_id.strip():
            return None
        return kind, (domain_key.strip(), node_id.strip())
    return None


# ---------------------------------------------------------------------------
# 関係（§3.2）
# ---------------------------------------------------------------------------

REL_PLACED = "placed"
REL_APPEARS = "appears"
REL_SERVES = "serves"
REL_FAMILY = "family"
REL_CONTAINS = "contains"

#: まとまりの順（§4.1）。
REL_ORDER: tuple[str, ...] = (REL_PLACED, REL_APPEARS, REL_SERVES, REL_FAMILY, REL_CONTAINS)

DIR_OUT = "out"  # 中心が線の a 側
DIR_IN = "in"  # 中心が線の b 側

#: 関係の名前（向きごと）。``out`` = a から見た b、``in`` = b から見た a。
REL_LABELS: dict[str, dict[str, str]] = {
    REL_PLACED: {DIR_OUT: "ここに位置づく論文", DIR_IN: "この論文が位置づく分野"},
    REL_APPEARS: {DIR_OUT: "現れる論文", DIR_IN: "この論文に現れる部品"},
    REL_SERVES: {DIR_OUT: "この攻略を実現する手法", DIR_IN: "この手法が仕える攻略の型"},
    REL_FAMILY: {DIR_OUT: "下の段（型・名前のある手法）", DIR_IN: "上の段"},
    REL_CONTAINS: {DIR_OUT: "含む概念", DIR_IN: "含まれる領域"},
}


#: 論文から見た「現れる部品」は種類ごとのまとまりに分ける（攻略の型・手法・式の形・そのほか）。
#: 1 つのまとまりに全部を入れると、図では大半が束 1 つに隠れ、分野・手法へたどる入口が見えなくなる。
APPEARS_IN_SPLIT_ORDER: tuple[str, ...] = (TYPE_STRATEGY, TYPE_METHOD, TYPE_EQUATION, TYPE_PART)
APPEARS_IN_SPLIT_LABELS: dict[str, str] = {
    TYPE_STRATEGY: "この論文の攻略の型",
    TYPE_METHOD: "この論文の手法",
    TYPE_EQUATION: "この論文に現れる式の形",
    TYPE_PART: "この論文に現れるそのほかの部品",
}


def split_for(rel: str, direction: str, node_type: str) -> str:
    """まとまりを種類で分けるときの種類（分けない関係は空文字）。"""
    if rel == REL_APPEARS and direction == DIR_IN and node_type in APPEARS_IN_SPLIT_LABELS:
        return node_type
    return ""


def group_key(rel: str, direction: str, split: str = "") -> str:
    return f"{rel}:{direction}:{split}" if split else f"{rel}:{direction}"


def group_label(rel: str, direction: str, split: str = "") -> str:
    if split:
        return APPEARS_IN_SPLIT_LABELS[split]
    return REL_LABELS[rel][direction]


def group_sort_key(rel: str, direction: str, split: str = "") -> tuple[int, int, int]:
    index = REL_ORDER.index(rel) if rel in REL_ORDER else len(REL_ORDER)
    order = APPEARS_IN_SPLIT_ORDER.index(split) if split in APPEARS_IN_SPLIT_ORDER else 0
    return index, 0 if direction == DIR_IN else 1, order


# ---------------------------------------------------------------------------
# 線の状態の文（§3.2・KS6）
# ---------------------------------------------------------------------------

STATUS_LABEL_CONFIRMED = "確定"
STATUS_LABEL_CANDIDATE = "候補（未確認）"
STATUS_LABEL_INFERRED = "AI による推定（未確認）"
STATUS_LABEL_AI_DRAFT = "AI の原案（未確認）"
STATUS_LABEL_DEFINITION = "定義による"


def status_label(rel: str, sure: bool) -> str:
    if rel in (REL_FAMILY, REL_CONTAINS):
        return STATUS_LABEL_DEFINITION
    if rel == REL_SERVES:
        return STATUS_LABEL_AI_DRAFT
    if sure:
        return STATUS_LABEL_CONFIRMED
    if rel == REL_PLACED:
        return STATUS_LABEL_INFERRED
    return STATUS_LABEL_CANDIDATE


# ---------------------------------------------------------------------------
# 線に添える文の出所（第 1 周 B3・KS6）
# ---------------------------------------------------------------------------

#: 論文の本文に逐語で含まれる文（「」で示してよい）。
NOTE_KIND_PAPER = "paper_text"
#: 解析（AI）が論文から書いた要約・言い換え（論文の文として「」で示さない）。
NOTE_KIND_ANALYSIS = "analysis_summary"
#: 添える文が無い（名前の繰り返しでしかない文は落とす）。
NOTE_KIND_NONE = "none"

NOTE_KINDS: tuple[str, ...] = (NOTE_KIND_PAPER, NOTE_KIND_ANALYSIS, NOTE_KIND_NONE)

NOTE_KIND_LABELS: dict[str, str] = {
    NOTE_KIND_PAPER: "論文の文",
    NOTE_KIND_ANALYSIS: "解析の要約",
    NOTE_KIND_NONE: "なし",
}

#: 攻略の読み取りの文の役（``notes[].role_label``）。
NOTE_ROLE_OBSTACLE = "何に阻まれたか"
NOTE_ROLE_CONCESSION = "何を手放したか"
#: 妨げと手放したものに同じ文が結ばれているとき（1 行にまとめる — 第 2 周 X2。担当 Y の既存の画面と同じ言い方）。
NOTE_ROLE_BOTH = "何に阻まれたか・何を手放したか（同じ文）"
#: 妨げと手放したものの主張が、同じ段落の逐語に当たったとき（主張は別でも、見せる段落は 1 つ）。
NOTE_ROLE_BOTH_PARAGRAPH = "何に阻まれたか・何を手放したか（同じ段落）"
#: 手放すものの型が「何も手放さない」なのに手放した文が結ばれているとき、その文の役の名前（「何を手放したか」と言わない）。
NOTE_ROLE_CONCESSION_UNDER_NOTHING = "手放した文として結ばれた文（手放すものの型は「何も手放さない」）"
NOTE_ROLE_BOTH_UNDER_NOTHING = "何に阻まれたか（手放した文としても同じ文が結ばれています。手放すものの型は「何も手放さない」）"

_NOTE_TAIL_RE = re.compile(r"[\s.。．!！?？]+$")


def note_identity(text: Any) -> str:
    """注記の同一性の鍵（NFKC → 空白の正規化 → casefold → 末尾の句点を落とす）。重複を畳むためだけに使う。"""
    import unicodedata

    value = " ".join(unicodedata.normalize("NFKC", str(text or "")).split()).casefold()
    return _NOTE_TAIL_RE.sub("", value)

#: 主張の由来のうち、本文の文そのもの（``theory_claims.origin``）。2026-12-04 第 2 周（X1）から、札「論文の文」の
#: 判定には使わない（由来が span でも解析が書き直した文がある）。逐語の出典（``knowledge_evidence``）が
#: 取れたときだけ「論文の文」。参照は互換のために残す。
PAPER_TEXT_CLAIM_ORIGINS: frozenset[str] = frozenset({"span", "claim_object"})

#: 注記の無い行（中心が部品・相手が論文）に添える事実文（第 2 周 X6）。
FACT_ROW_NO_PAPER_TEXT = "この行には論文の文が付いていません。"


#: 逐語が主張の文そのものでなく、その文を含む段落のとき（攻略の型の層の ``pick_source_quote`` の scope）。
NOTE_SCOPE_SENTENCE = "sentence"
NOTE_SCOPE_PARAGRAPH = "paragraph"
NOTE_KIND_PAPER_PARAGRAPH_LABEL = "論文の文（その文を含む段落）"


def note_kind_label(kind: str, scope: str = "") -> str:
    if kind == NOTE_KIND_PAPER and scope == NOTE_SCOPE_PARAGRAPH:
        return NOTE_KIND_PAPER_PARAGRAPH_LABEL
    return NOTE_KIND_LABELS.get(kind, NOTE_KIND_LABELS[NOTE_KIND_NONE])


# ---------------------------------------------------------------------------
# 線ごとの文脈の事実（第 1 周 B5 / B11・item の ``context_facts``）
# ---------------------------------------------------------------------------

#: 位置づけの観点（訳語は ``core.landscape.schema.perspective_label`` が正本）。
CONTEXT_PERSPECTIVE = "観点: {names}"
#: この論文の攻略の読み取りの手放すもの（カードの値と違えばカードの値も添える）。
CONTEXT_CONCESSION_HERE = "この論文で手放すもの: {name}"
CONTEXT_CONCESSION_HERE_DIFFERS = "この論文で手放すもの: {name}（攻略の型のカードでは: {card}）"

#: 対話の材料で、通ってきた場所に添える関係の名前。
TRAIL_RELATION = "通ってきた場所"
TRAIL_LIMIT = 8

#: 対話の材料: 候補が通ってきた論文に現れるか（索引から決定論で 1 語 — 第 2 周 X4）。
TRAIL_PAPER_APPEARS = "通ってきた論文『{title}』に現れる"
TRAIL_PAPER_APPEARS_CANDIDATE = "通ってきた論文『{title}』に現れる（候補を含む）"
TRAIL_PAPER_ABSENT = "通ってきた論文『{title}』には現れない"
#: 対話の材料: 中心か出発点の論文と同じ分野に位置づく論文（2 つ先）。
SAME_FIELD_RELATION = "『{paper}』と同じ分野『{field}』に位置づく論文"
SAME_FIELD_PAPER_LIMIT = 8

# ---------------------------------------------------------------------------
# 論文から論文へ着いたときの重なり（第 2 周 X7・neighborhood の ``from``）
# ---------------------------------------------------------------------------

SHARED_FACT = "来た元の論文『{origin}』と、1 つ先で重なるもの:"
SHARED_FACT_CANDIDATE = "来た元の論文『{origin}』と、1 つ先で重なるもの（候補を含む）:"
SHARED_FACT_NONE = "来た元の論文『{origin}』と、1 つ先で重なるものはありません。"
SHARED_LIMIT = 12


# ---------------------------------------------------------------------------
# 出所（KS6）
# ---------------------------------------------------------------------------

PROVENANCE_FROZEN_MAP = "frozen_map"
PROVENANCE_CONFIRMED = "teacher_confirmed"
PROVENANCE_AI_DRAFT = "ai_draft"
PROVENANCE_PAPER = "paper"

PROVENANCE_LABELS: dict[str, str] = {
    PROVENANCE_FROZEN_MAP: "教員が凍結した地図",
    PROVENANCE_CONFIRMED: "教員確認済み",
    PROVENANCE_AI_DRAFT: "AI の原案（未確認）",
    PROVENANCE_PAPER: "取り込み済みの論文",
}

# ---------------------------------------------------------------------------
# 濃さの段（§3.3・KS4）
# ---------------------------------------------------------------------------

FILL_LABELS: tuple[str, ...] = (
    "論文との結びつきはまだ無い",
    "候補の結びつきがある",
    "論文 1 本に現れる",
    "別の論文 2 本以上に現れる",
)

#: 分野の濃さの境目（位置づく論文の本数。画面・DTO に出さない）。
FIELD_FILL_THIN_MAX = 1  # 1 本 → 薄い（1）
FIELD_FILL_MID_MAX = 3  # 2〜3 本 → 中（2）・4 本以上 → 厚い（3）


def entry_fill(confirmed_papers: int, candidate_papers: int) -> int:
    if confirmed_papers >= 2:
        return 3
    if confirmed_papers == 1:
        return 2
    return 1 if candidate_papers > 0 else 0


def field_fill(papers: int) -> int:
    if papers <= 0:
        return 0
    if papers <= FIELD_FILL_THIN_MAX:
        return 1
    if papers <= FIELD_FILL_MID_MAX:
        return 2
    return 3


PAPER_FILL = 3

# ---------------------------------------------------------------------------
# 事実文・付記（閉世界 — KS6）
# ---------------------------------------------------------------------------

FACT_ENTRY_NO_EXAMPLE = "このコーパスの中では例がありません。"
FACT_FIELD_NO_PAPER = "このコーパスの中では、ここに位置づく論文がありません。"
#: 0 件のときの事実文と、別名の登録への案内（設計書 §13.6 Q2 (a)。日本語の言葉から英語の名前の部品へ届く道は、
#: いまは概念レジストリの別名だけ。人の操作で橋を架ける — AI は使わない）。
FACT_SEARCH_NONE = (
    "語の重なる部品が見つかりませんでした。英語の名前など、別の呼び名でも探してみてください。"
    "見つかった部品に、ナレッジライブラリの「別名・隠しラベル」でこの言葉を登録すると、次からこの言葉で届きます。"
)
FACT_FIELD_RETIRED = "この分野の地図は使用を終えています（読むことはできます）。"
UNTITLED_PAPER = "（題のない論文）"

EXTRA_DOMAIN = "分野: {name}"
EXTRA_REGION = "領域: {name}"
EXTRA_CONCESSION = "手放すもの: {name}"
EXTRA_CONCESSION_VARIES = "手放すもの: 論文によって変わる"
EXTRA_OBSTACLES = "扱う妨げ: {names}"

# ---------------------------------------------------------------------------
# 上限（§4.1 / §4.2）
# ---------------------------------------------------------------------------

GROUP_LIMIT = 40
PREVIEW_LIMIT = 3
SEARCH_LIMIT = 8
QUERY_MAX_CHARS = 200
NOTE_MAX_CHARS = 160
#: 対話の材料に渡す注記の上限（画面は切っても材料は切らない — 第 2 周 X4）。
TALK_NOTE_MAX_CHARS = 400
#: 検索の結果に添える在りか（分野の点 — 第 2 周 X5）。
SEARCH_WHERE_SEP = " ／ "
LINE_MAX_CHARS = 160

#: 名前の先頭の段の印（``[T1] ``）。表示から外す。
TIER_PREFIX_RE = re.compile(r"^\s*\[T\d+\]\s*")


def display_name(name: Any) -> str:
    return TIER_PREFIX_RE.sub("", str(name or "")).strip()


def clip(text: Any, limit: int) -> str:
    value = " ".join(str(text or "").split())
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


# ---------------------------------------------------------------------------
# 対話の操作の語彙（音声対話の設計書 ``knowledge_space_voice_design.md`` §4・KV2 / KV3）
# ---------------------------------------------------------------------------

OP_SPREAD = "spread"
OP_UNFOCUS = "unfocus"
OP_BACK = "back"
OP_OPEN_TARGET = "open_target"
OP_COMPARE = "compare"
OP_CLOSE = "close"

#: 操作の閉じた語彙（並びは候補の並び）。AI は操作を作らない — サーバが候補を作り、AI は持ち手で選ぶ。
ACTION_OPS: tuple[str, ...] = (OP_SPREAD, OP_UNFOCUS, OP_BACK, OP_OPEN_TARGET, OP_COMPARE, OP_CLOSE)

#: 会話が消える操作（空間が閉じる）。画面のボタンか「はい」を受けてから実行する（KV3）。
CONFIRM_OPS: frozenset[str] = frozenset({OP_COMPARE, OP_CLOSE})

#: 操作の表示名の型（サーバが名前を埋める。JS に表を持たせない — KS5）。
ACTION_LABELS: dict[str, str] = {
    OP_SPREAD: "『{group}』を図で広げる",
    OP_UNFOCUS: "まとめた表示に戻る",
    OP_BACK: "一つ前の『{name}』へ戻る",
    OP_COMPARE: "『{name}』と並べて比べる",
    OP_CLOSE: "知識の空間を閉じる",
}

#: ``open_target`` の表示名（中心の ``open.kind`` ごと。kind の無い・知らない中心には候補を出さない）。
OPEN_TARGET_LABELS: dict[str, str] = {
    "graph_review": "『{name}』のグラフレビューを開く",
    "method_card": "『{name}』のカードを開く",
    "strategy_card": "『{name}』のカードを開く",
}
# ライブラリのエントリと分野は、画面が案内の文を出すだけで開かない（v1）。開けないものを操作の候補にしない。

#: ``open_target`` のうち、空間が閉じる開き方（グラフレビューへ移る）。会話が消えるので確かめてから（KV3）。
#: カードは空間の上に出るだけなので、すぐ実行する。
OPEN_TARGET_CONFIRM_KINDS: frozenset[str] = frozenset({"graph_review"})
OPEN_TARGET_CONFIRM_TEXT = "空間を閉じて、『{name}』のグラフレビューを開きます。この会話は残りません。よろしいですか。"

#: 確かめの文の型（会話が消える操作だけ）。
ACTION_CONFIRM_TEXTS: dict[str, str] = {
    OP_COMPARE: "空間を閉じて、『{name}』との比較を開きます。よろしいですか。",
    OP_CLOSE: "知識の空間を閉じます。この会話は残りません。よろしいですか。",
}

#: ``compare`` の相手の上限（新しい順）。
COMPARE_CANDIDATE_LIMIT = 3

#: 1 つ先を図に出す点の数（画面 ``knowledge-space.js`` の ``CAP1`` と同じ値。まとまりごとの枠を割る規則も画面と同じ）。
#: 一致はテストが固定する（``test_knowledge_space_actions.py``）。
RING_CAP = 12
#: 画面の「図で広げる」ボタンが出るまとまりの下限（項目がこれより多いとき）。
SPREAD_BUTTON_MIN_ITEMS = 2

ACTION_HANDLE_PREFIX = "A"

# ---------------------------------------------------------------------------
# 発話の読み分け（音声対話の設計書 §5.1）
# ---------------------------------------------------------------------------

TURN_OPERATE = "operate"
TURN_GUIDE = "guide"
TURN_THINK = "think"

TURN_KINDS: tuple[str, ...] = (TURN_OPERATE, TURN_GUIDE, TURN_THINK)

#: 表示名（既定の ``guide`` は何も表示しない = 空）。
TURN_KIND_LABELS: dict[str, str] = {
    TURN_OPERATE: "操作",
    TURN_GUIDE: "",
    TURN_THINK: "壁打ち",
}


def turn_kind_label(kind: str) -> str:
    return TURN_KIND_LABELS.get(kind, "")


#: 壁打ちの言い直しを本文の途中から取り出したとき、元の位置に残す事実文（鏡の在処だけを言う）。
MIRROR_MOVED_NOTE = "（言い直しは、この返事の「言い直し」の枠に示しています。）"

#: 読み上げ用の文に、行き先を出したときに添える 1 文（いくつ出したかは言わない）。
SPOKEN_DESTINATIONS_NOTE = "行き先を画面に出しました。"


# ---------------------------------------------------------------------------
# 凡例（§4.1・KS5）
# ---------------------------------------------------------------------------

LEGEND_LINES: dict[str, str] = {
    "sure": "実線: 人が確かめた・定義による",
    "unsure": "点線: AI の原案・推定（未確認）",
    "stacked": "縁が二重: 押すと下の段の点が出る",
    # 点の縁と線は別のことを言う（第 2 周 X9）。読み取りを確定しても、カードが原案なら点の縁は点線のまま。
    "node": "点の縁 = その部品そのもの（カード・地図・論文）が確かめられているか",
    "edge": "線 = いまの中心との結び付きが確かめられているか",
}

LEGEND_AXIS: tuple[str, ...] = (
    "上: 分野・攻略の型（広い）",
    "中: 部品（手法・式の形）",
    "下: 論文（具体例）",
    "左右と奥行きに意味はありません",
)

LEGEND_TITLES: dict[str, str] = {
    "types": "形 = 種類",
    "fills": "濃さ = このコーパスでの現れ方",
    "lines": "線と縁",
    "axis": "上下の意味",
}


def legend() -> dict:
    return {
        "types": [{"type": t, "label": TYPE_LABELS[t]} for t in TYPES],
        "subs": [
            {"type": t, "sub": s, "label": type_label(t, s)} for (t, s) in SUB_LABELS
        ],
        "fills": list(FILL_LABELS),
        "lines": dict(LEGEND_LINES),
        "axis": list(LEGEND_AXIS),
        "titles": dict(LEGEND_TITLES),
    }


__all__ = [name for name in dir() if not name.startswith("_") and name not in ("annotations", "re", "Any")]
