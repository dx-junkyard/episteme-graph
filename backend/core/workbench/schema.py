"""作業台（Workbench）の語彙・日本語ラベル・上限定数（FastAPI / DB / LLM 非 import の純データ）。

正本: ``docs/features/workbench_design.md`` §4（データ）・§3（WB1〜WB8）。
DDL の正本は ``backend/db/102_workbench.sql``（CHECK の語彙とここが一致することを
``tests/test_workbench_migration.py`` が固定する）。
"""

from __future__ import annotations

from typing import Any, Mapping

# ---------------------------------------------------------------------------
# 枠
# ---------------------------------------------------------------------------

SCOPE_ALL_VISIBLE = "all_visible"
SCOPE_SELECTED = "selected"
SCOPE_MODES: tuple[str, ...] = (SCOPE_ALL_VISIBLE, SCOPE_SELECTED)

FRAME_STATUS_ACTIVE = "active"
FRAME_STATUS_ARCHIVED = "archived"
FRAME_STATUSES: tuple[str, ...] = (FRAME_STATUS_ACTIVE, FRAME_STATUS_ARCHIVED)

FRAME_ORIGIN_SELF = "self"
FRAME_ORIGIN_AI_RIVAL = "ai_rival"
FRAME_ORIGINS: tuple[str, ...] = (FRAME_ORIGIN_SELF, FRAME_ORIGIN_AI_RIVAL)

# ---------------------------------------------------------------------------
# ノード
# ---------------------------------------------------------------------------

NODE_KIND_AXIS = "axis"
NODE_KIND_REGION = "region"
NODE_KIND_CONCEPT = "concept"
NODE_KINDS: tuple[str, ...] = (NODE_KIND_AXIS, NODE_KIND_REGION, NODE_KIND_CONCEPT)
#: 論文を置けるノードの種類（軸は論文を受けない — §6 の 3）。
PLACEABLE_NODE_KINDS: tuple[str, ...] = (NODE_KIND_REGION, NODE_KIND_CONCEPT)

NODE_STATUS_ACTIVE = "active"
NODE_STATUS_RETIRED = "retired"
NODE_STATUSES: tuple[str, ...] = (NODE_STATUS_ACTIVE, NODE_STATUS_RETIRED)

# ---------------------------------------------------------------------------
# 置き方
# ---------------------------------------------------------------------------

PLACEMENT_SOURCE_SELF = "self"
PLACEMENT_SOURCE_VECTOR = "vector"
PLACEMENT_SOURCES: tuple[str, ...] = (PLACEMENT_SOURCE_SELF, PLACEMENT_SOURCE_VECTOR)

PLACEMENT_STATUS_PROPOSED = "proposed"
PLACEMENT_STATUS_CONFIRMED = "confirmed"
PLACEMENT_STATUS_REJECTED = "rejected"
PLACEMENT_STATUSES: tuple[str, ...] = (
    PLACEMENT_STATUS_PROPOSED,
    PLACEMENT_STATUS_CONFIRMED,
    PLACEMENT_STATUS_REJECTED,
)

NEARNESS_NEAR = "near"
NEARNESS_MID = "mid"
NEARNESS_VALUES: tuple[str, ...] = (NEARNESS_NEAR, NEARNESS_MID)

#: 軸を持たないノードのまとまりを表す置き方の ``axis_key``（migration 104）。
#: 論文 × 軸 で 1 行の置き方を持つ（2 軸の枠で論文を両方の軸に置く — S2-F5）。
#: 軸の外のノード（祖先に軸が無い領域・概念）は 1 つのまとまりとしてこの値に集める。
NO_AXIS_KEY = "00000000-0000-0000-0000-000000000000"

# --- 当てはまりの判定（設計書 §6・§11.10 の実測で決めたコード定数。env で緩めない）---
#: 範囲の論文がこの本数以上あれば、ノードごとに「範囲の論文の中で相対的にどれだけ近いか」
#: （ノードごとの cosine の平均と標準偏差で標準化した値）で判定する。未満なら絶対の閾値だけ。
#: 実測（§11.10）: 日本語の短いノード文 × 英語の論文重心では cosine が 0.42〜0.58 に集まり、
#: 絶対の閾値（0.36 / 0.30）では 35 本中 35 本が「かなり近い」に張り付いた。
FIT_RELATIVE_MIN_DOCUMENTS = 6
#: 相対の判定で「置ける」とする最小の標準化値（範囲の平均より標準偏差の半分だけ近い）。
FIT_RELATIVE_PLACE_Z = 0.5
#: 相対の判定で、軸の中の最良と次点の差がこれ未満なら「決めきれない」としてその軸ではみ出す
#: （どのノードにも特に近くない論文を最良のノードへ押し込まない — 第 2 周 N4・§11.11 の実測）。
FIT_RELATIVE_MARGIN_Z = 0.15
#: 最良から z がこれ以内のノードのうち、本人が書いた語（名前・説明）が論文の題・要点に現れるものが
#: 1 つだけなら、それを決め手にする（§11.12 の実測で決めた）。
FIT_TERM_TIEBREAK_Z = 0.35
#: 相対の判定で「かなり近い」とする標準化値。
FIT_RELATIVE_NEAR_Z = 1.0

#: 判定の規則の版（規則を変えたら上げる）。記録に刻み、前回と違えば差の事実文で言う（第 3 周 M1）。
FIT_RULE_VERSION = "z-margin-terms-1"

FIT_METHOD_RELATIVE = "relative"
FIT_METHOD_ABSOLUTE = "absolute"

#: 本人の置き方の操作（``PUT /frames/{id}/placements/{document_id}`` の ``action``）。
#: - ``place``   … 本人がノードに置く（source=self / confirmed / node あり）
#: - ``confirm`` … 自動で置かれた位置をそのまま自分の判断にする（source=self / confirmed）
#: - ``overflow``… 本人がはみ出しとする（source=self / confirmed / node なし）
#: - ``reject``  … 自動の位置を退ける（source=self / rejected / node なし = はみ出し扱い）
#: - ``release`` … 本人の判断を外し、自動の計算に戻す（source=vector / proposed / node なし）
PLACEMENT_ACTION_PLACE = "place"
PLACEMENT_ACTION_CONFIRM = "confirm"
PLACEMENT_ACTION_OVERFLOW = "overflow"
PLACEMENT_ACTION_REJECT = "reject"
PLACEMENT_ACTION_RELEASE = "release"
PLACEMENT_ACTIONS: tuple[str, ...] = (
    PLACEMENT_ACTION_PLACE,
    PLACEMENT_ACTION_CONFIRM,
    PLACEMENT_ACTION_OVERFLOW,
    PLACEMENT_ACTION_REJECT,
    PLACEMENT_ACTION_RELEASE,
)

# ---------------------------------------------------------------------------
# 部品
# ---------------------------------------------------------------------------

PART_LAYER_TERM = "term"
PART_LAYER_EQUATION = "equation"
PART_LAYER_PROCEDURE = "procedure"
PART_LAYER_ASSUMPTION = "assumption"
PART_LAYER_VERIFICATION = "verification"
PART_LAYERS: tuple[str, ...] = (
    PART_LAYER_TERM,
    PART_LAYER_EQUATION,
    PART_LAYER_PROCEDURE,
    PART_LAYER_ASSUMPTION,
    PART_LAYER_VERIFICATION,
)

#: 攻略の読み（攻略の型のライブラリ Phase 3・attack_pattern_library_design.md §11・migration 110）。
#: 本人が論文を選び、妨げの型・攻略の型・手放したものを自分で置く。共通ライブラリの部品ではないので
#: ``PART_LAYER_TO_ENTRY_TYPE`` に載せない（共有の対象外）。``PART_LAYERS`` は共通ライブラリの層の 5 語のまま。
PART_LAYER_ATTACK_READING = "attack_reading"
#: 部品として保存できる種別のすべて（DB の CHECK の正本・migration 102 + 110）。
PART_LAYERS_ALL: tuple[str, ...] = PART_LAYERS + (PART_LAYER_ATTACK_READING,)

PART_STATUS_DRAFT = "draft"
PART_STATUS_ACTIVE = "active"
PART_STATUS_RETIRED = "retired"
PART_STATUSES: tuple[str, ...] = (PART_STATUS_DRAFT, PART_STATUS_ACTIVE, PART_STATUS_RETIRED)

#: 部品の ``interface`` が持つ欄（どれも文字列の配列）。
PART_INTERFACE_KEYS: tuple[str, ...] = ("inputs", "assumptions", "outputs", "not_applicable")

#: 共通ライブラリに出すときの layer → entry_type の写像（§5 ``POST /parts/{id}/share``）。
#: ``equation`` は共通ライブラリの式の層（migration 101 の ``entry_type='equation'``）に出す
#: （2026-11-26 是正 S2-F7。以前は ``theory`` に置いていて、式どうしの同一性を確かめる行が生まれなかった）。
PART_LAYER_TO_ENTRY_TYPE: dict[str, str] = {
    PART_LAYER_TERM: "concept",
    PART_LAYER_EQUATION: "equation",
    PART_LAYER_PROCEDURE: "method",
    PART_LAYER_ASSUMPTION: "assumption",
    PART_LAYER_VERIFICATION: "observable",
}

INSTANCE_ELEMENT_TYPES: tuple[str, ...] = (
    "equation",
    "theory_claim",
    "theory_component",
    "theory_module",
    "passage",
)

# ---------------------------------------------------------------------------
# AI の指摘（書き込みは後続の AI 実装。store までは語彙を持つ）
# ---------------------------------------------------------------------------

CHALLENGE_KIND_COUNTEREXAMPLE = "counterexample"
CHALLENGE_KINDS: tuple[str, ...] = (CHALLENGE_KIND_COUNTEREXAMPLE,)

CHALLENGE_STATUS_OPEN = "open"
CHALLENGE_STATUS_ADDRESSED = "addressed"
CHALLENGE_STATUS_DISMISSED = "dismissed"
CHALLENGE_STATUSES: tuple[str, ...] = (
    CHALLENGE_STATUS_OPEN,
    CHALLENGE_STATUS_ADDRESSED,
    CHALLENGE_STATUS_DISMISSED,
)
#: 本人が応じるときに選べる状態（open へ戻す操作は作らない）。
CHALLENGE_RESPONSE_STATUSES: tuple[str, ...] = (
    CHALLENGE_STATUS_ADDRESSED,
    CHALLENGE_STATUS_DISMISSED,
)

#: 反例役の指摘の細かい種別（§7）。DB の ``kind`` 列は ``counterexample`` だけを許す
#: （migration 102 の CHECK）ので、細かい種別は**列を足さず** ``statement`` の頭に
#: 日本語ラベル ``〔…〕`` を付けて持つ。読み手は :func:`split_counterexample_kind` で戻す。
COUNTEREXAMPLE_DOES_NOT_FIT = "does_not_fit"
COUNTEREXAMPLE_STRADDLES = "straddles"
COUNTEREXAMPLE_AXIS_CANNOT_DISTINGUISH = "axis_cannot_distinguish"
COUNTEREXAMPLE_MISSING_REGION = "missing_region"
COUNTEREXAMPLE_KINDS: tuple[str, ...] = (
    COUNTEREXAMPLE_DOES_NOT_FIT,
    COUNTEREXAMPLE_STRADDLES,
    COUNTEREXAMPLE_AXIS_CANNOT_DISTINGUISH,
    COUNTEREXAMPLE_MISSING_REGION,
)
#: 論文を指さなければ成り立たない種別（document が無い項目は落とす）。
COUNTEREXAMPLE_KINDS_REQUIRING_DOCUMENT: tuple[str, ...] = (
    COUNTEREXAMPLE_DOES_NOT_FIT,
    COUNTEREXAMPLE_STRADDLES,
)
WORKBENCH_COUNTEREXAMPLE_KIND_LABELS: dict[str, str] = {
    COUNTEREXAMPLE_DOES_NOT_FIT: "どこにも収まらない",
    COUNTEREXAMPLE_STRADDLES: "2 つの領域にまたがる",
    COUNTEREXAMPLE_AXIS_CANNOT_DISTINGUISH: "この軸では区別できない",
    COUNTEREXAMPLE_MISSING_REGION: "対応する領域が無い",
}


def format_counterexample_statement(kind: str, statement: str) -> str:
    """細かい種別を ``〔ラベル〕`` として statement の頭に付ける（保存の形）。"""
    label = WORKBENCH_COUNTEREXAMPLE_KIND_LABELS.get(kind, "")
    body = str(statement or "").strip()
    return f"〔{label}〕{body}" if label else body


def split_counterexample_kind(statement: str) -> tuple[str | None, str]:
    """保存された statement から ``(細かい種別 | None, 本文)`` を取り出す。"""
    text = str(statement or "")
    for kind, label in WORKBENCH_COUNTEREXAMPLE_KIND_LABELS.items():
        prefix = f"〔{label}〕"
        if text.startswith(prefix):
            return kind, text[len(prefix):]
    return None, text

# ---------------------------------------------------------------------------
# 日本語ラベル（画面は値を素通しで描く）
# ---------------------------------------------------------------------------

WORKBENCH_NODE_KIND_LABELS: dict[str, str] = {
    NODE_KIND_AXIS: "軸",
    NODE_KIND_REGION: "領域",
    NODE_KIND_CONCEPT: "概念",
}

WORKBENCH_PLACEMENT_SOURCE_LABELS: dict[str, str] = {
    PLACEMENT_SOURCE_SELF: "あなたが置いた",
    PLACEMENT_SOURCE_VECTOR: "ベクトルによる自動の配置",
}

WORKBENCH_NEARNESS_LABELS: dict[str, str] = {
    NEARNESS_NEAR: "かなり近い（自動）",
    NEARNESS_MID: "近い可能性（自動）",
}

WORKBENCH_FIT_METHOD_LABELS: dict[str, str] = {
    FIT_METHOD_RELATIVE: "範囲の論文の中で、ほかの論文よりそのノードに近い論文だけを置いています",
    FIT_METHOD_ABSOLUTE: "範囲の論文が少ないので、近さの目安だけで置いています",
}

WORKBENCH_PART_LAYER_LABELS: dict[str, str] = {
    PART_LAYER_TERM: "語",
    PART_LAYER_EQUATION: "式",
    PART_LAYER_PROCEDURE: "手続き",
    PART_LAYER_ASSUMPTION: "前提",
    PART_LAYER_VERIFICATION: "確かめ方",
    PART_LAYER_ATTACK_READING: "攻略の読み",
}

WORKBENCH_CHALLENGE_STATUS_LABELS: dict[str, str] = {
    CHALLENGE_STATUS_OPEN: "未対応",
    CHALLENGE_STATUS_ADDRESSED: "直した",
    CHALLENGE_STATUS_DISMISSED: "見送った",
}

# ---------------------------------------------------------------------------
# 上限（コード定数。env で緩めない）
# ---------------------------------------------------------------------------

MAX_TITLE_CHARS = 200
MAX_QUESTION_CHARS = 2000
MAX_LABEL_CHARS = 200
MAX_DESCRIPTION_CHARS = 2000
MAX_NOTE_CHARS = 2000
MAX_STATEMENT_CHARS = 4000
MAX_QUOTE_CHARS = 2000
MAX_INTERFACE_ITEMS = 30
MAX_INTERFACE_ITEM_CHARS = 300
MAX_SCOPE_DOCUMENTS = 500
#: 1 枠に置けるノードの上限（退いたノードも数える — 行を消さないため）。
MAX_NODES_PER_FRAME = 200
#: 1 回の当てはまり計算で埋め込むノード数の上限（1 バッチ）。
MAX_NODES_PER_EMBED_BATCH = 100
#: 埋め込みに渡すノードのテキストの上限文字数（題 + 説明）。
MAX_NODE_EMBED_TEXT_CHARS = 2000
#: AI に渡す素材表の論文数の上限（超えたら、はみ出し → まだ置かれていない → 置けた、の順に残す）。
MAX_MATERIAL_DOCUMENTS = 30
#: 素材表の 1 項目（題・中心の問い・中心命題）の上限文字数。
MAX_MATERIAL_TEXT_CHARS = 600
#: AI に渡す枠のノード数の上限（生きたノードだけ・並び順）。
MAX_MATERIAL_NODES = 60
#: 反例役の 1 回の呼び出しで受け取る指摘の上限。
MAX_CHALLENGES_PER_CALL = 6
#: 対立する枠のノード数の上限。
MAX_RIVAL_NODES = 12
#: 逐語の根拠として受け付ける引用の最短文字数（空白を詰めた後）。
MIN_EVIDENCE_QUOTE_CHARS = 2

# ---------------------------------------------------------------------------
# 事実文
# ---------------------------------------------------------------------------

FACT_EMBEDDING_LIMIT = (
    "本日の当てはまり計算の上限に達したため、ノードの埋め込みを作れませんでした。"
    "今回の記録は、あなたが置いた論文だけを数えています。"
)
FACT_EMBEDDING_FAILED = (
    "ノードの埋め込みを作れませんでした。"
    "今回の記録は、あなたが置いた論文だけを数えています。"
)
FACT_NO_PLACEABLE_NODES = (
    "領域か概念のノードがまだ無いため、自動では置けません。"
    "今回の記録は、あなたが置いた論文だけを数えています。"
)
FACT_NO_DOCUMENTS = "範囲に読める論文がありません。"
FACT_UNMEASURED_DOCUMENTS = "解析が済んでいない論文は、自動の配置の対象にしていません。"
FACT_STALE_FIT = "直近の当てはまりは、いまの枠より前の版で計算したものです。"
FACT_FIT_FEW_DOCUMENTS = (
    "範囲の測れた論文が少ないため、ほかの論文との比べ方は使わず、近さの目安だけで置きました。"
    "論文が増えると、どのノードにも特に近くない論文ははみ出しとして出るようになります。"
)

FACT_ELEMENT_NOT_FOUND = (
    "この論文の中に、その式（理論モジュール）は見つかりませんでした。一覧から選ぶか、"
    "番号が分からないときは種別を「本文の一節」にしてメモに書いてください。"
)
FACT_NO_PAPER_ELEMENTS = (
    "この論文からは、まだ式も理論モジュールも取り出されていません（解析が済んでいないか、式の少ない論文です）。"
)
FACT_DIFF_RULE_CHANGED = (
    "前回の記録とは置き方を決める規則が変わっています（システムの更新）。枠も範囲も変えていなくても、置き場所が動くことがあります。"
)
FACT_DIFF_SCOPE_CHANGED = (
    "前回の記録から範囲の論文が変わりました。置き方は範囲の論文の中での相対の近さで決めるので、"
    "ほかの論文の置き場所も動くことがあります。"
)
FACT_SCOPE_ADDITIONS = "この枠を作った後に読めるようになった論文があります。範囲に足すと、次の計算から対象になります。"
FACT_NO_SAVED_MODULES = (
    "この論文は、理論モジュールの保存がまだです（式は選べます）。"
    "理論モジュールは解析の段で保存されると、ここから選べるようになります。"
)
FACT_PAPER_ELEMENTS_TRUNCATED = "式・モジュールが多いため、一覧は先頭の一部だけです。"
FACT_SUMMARY_SOURCE = (
    "中心の問い・中心命題は、解析が論文から取り出した要約です（論文の原文そのものではありません）。"
    "AI の指摘の根拠の引用は、この要約から一字一句取られています。"
)

# --- AI の 2 つの役割（§7） ---
FACT_MATERIAL_TRUNCATED = (
    "範囲の論文が多いため、はみ出した論文を優先して一部の論文だけを AI に渡しました。"
)
FACT_MATERIAL_TITLE_ONLY = "中心命題がまだ取り出されていない論文は、題だけを AI に渡しました。"
FACT_NO_NODES_FOR_CHALLENGE = "反例を探すには、枠に生きたノードが 1 つ以上必要です。"
FACT_CHALLENGE_FAILED = (
    "AI の呼び出しに失敗したため、反例を探せませんでした。指摘が無かったという意味ではありません。"
)
FACT_CHALLENGE_NONE = "AI は、渡した論文の中から根拠つきの反例を挙げませんでした。"
FACT_CHALLENGE_ALL_DROPPED = (
    "AI は指摘を返しましたが、どれも渡した資料から一字一句の根拠を引用できていなかったため、"
    "すべて落としました。指摘が無かったという意味ではありません。"
)
FACT_CHALLENGE_SOME_DROPPED = (
    "渡した資料から一字一句の根拠を引用できていない指摘、または範囲に無い論文を指す指摘は落としました。"
)
FACT_RIVAL_FAILED = (
    "AI の呼び出しに失敗したため、対立する枠を作れませんでした。"
)
FACT_RIVAL_NO_NODES = (
    "AI が返した枠に、論文を置ける領域・概念のノードが残らなかったため、保存しませんでした。"
)
FACT_RIVAL_SOME_NODES_DROPPED = (
    "AI が返したノードのうち、あなたの枠と同じ名前のもの・重複・語彙外のものは落としました。"
)
FACT_RIVAL_READ_ONLY = (
    "これは AI が作った対立する枠です。ノードや置き方は変えられません（しまうことはできます）。"
    "取り入れたい切り方は、あなたの枠に自分で書いてください。"
)
# --- 攻略の読み（attack_pattern_library_design.md §11）---
FACT_ATTACK_READING_DOCUMENT = "攻略の読みには、あなたが読める論文を 1 本選んでください。"
FACT_ATTACK_READING_LAYER_FIXED = "攻略の読みと、ほかの種別の部品とのあいだで種別は変えられません。"
FACT_ATTACK_READING_NOT_SHAREABLE = "攻略の読みは共通ライブラリの部品ではないため、候補には出せません。"
FACT_ATTACK_READING_NOT_ATTACK = "この部品は攻略の読みではありません。"
FACT_ATTACK_READING_TEACHER_HIDDEN = "この論文は、いまは読めないため、教員が確認した読み取りと並べられません。"
FACT_ATTACK_NO_FROZEN_STRATEGIES = (
    "選べる攻略の型のカードは、教員が確認したものだけです。まだありません。攻略の型の名前は自由に書けます。"
)
ATTACK_COMPARE_LABEL = "あなたの読みと、教員が確認した読み取りを並べています。採点はしません。"
MAX_ATTACK_NOTE_CHARS = 2000


def normalize_attack_reading(value: Any) -> dict[str, str]:
    """攻略の読みの本文を揃える（語彙外の妨げは ``other``・語彙外の手放すものは空・上限で切る）。

    ``strategy_key`` は攻略の型のカードのキーの形のときだけ残し、それ以外の文字列は自由記述の名前
    （``strategy_name``）に回す。``document_id`` は UUID の形のときだけ（読めるかの検査は store）。
    """
    import uuid as _uuid

    from core.attack_patterns import vocab as attack_vocab

    data = value if isinstance(value, Mapping) else {}
    try:
        document_id = str(_uuid.UUID(str(data.get("document_id") or "").strip()))
    except (ValueError, AttributeError, TypeError):
        document_id = ""
    obstacle = str(data.get("obstacle_kind") or "").strip()
    if attack_vocab.obstacle_row(obstacle) is None:
        obstacle = attack_vocab.OTHER
    concession = str(data.get("concession_kind") or "").strip()
    if attack_vocab.concession_row(concession) is None:
        concession = ""
    raw_key = str(data.get("strategy_key") or "").strip()
    strategy_key = raw_key if attack_vocab.is_strategy_key(raw_key) else ""
    strategy_name = str(data.get("strategy_name") or "").strip()
    if not strategy_name and raw_key and not strategy_key:
        strategy_name = raw_key
    return {
        "document_id": document_id,
        "obstacle_kind": obstacle,
        "strategy_key": strategy_key,
        "strategy_name": strategy_name[:MAX_LABEL_CHARS],
        "concession_kind": concession,
        "note": str(data.get("note") or "").strip()[:MAX_ATTACK_NOTE_CHARS],
    }


#: 対立する枠の question に、AI の説明（どこで切り方が違うか）を添えるときの区切り。
RIVAL_RATIONALE_SEPARATOR = "\n\n（AI による切り方の違いの説明）"
