"""D層スキーマ語彙と認識的地位台帳のデータモデル (D1-1)。

「合意の強さ」と「検証の強さ」をデータ構造のレベルで混同不可能にする。
検証は単一ブール値にせず **スコープの配列** で持つ（構想の心臓部）:
「この前提は◯◯の条件・領域・精度・系で検証されている」を 1 件ずつ記帳し、
スコープ 0 件（空欄）を正常状態（=発見）として表現できるようにする。

語彙の正本はこのモジュール。theory_review_events.entity_type の D層拡張語彙
（LEDGER_REVIEW_ENTITY_TYPES）もここで管理する（テーブル側に CHECK 制約はない）。

不変条項（§0, 抜粋）:
  - `directly_verified` は人間の記帳専用。ledger_builder（非LLM バックフィル）や
    LLM 候補経路からは絶対に設定しない。
  - `directly_verified` への昇格はスコープが 1 件以上あるときのみ許可
    （全称検証の構造的禁止, D1-3 の API 層で 422）。
  - LLM スコープ候補（ScopeCandidate）は scope_candidates 列に status='candidate'
    で保持し、教員確定まで verification_scopes 本体に入らない。
  - load_score / confidence の生数値は API/UI に出さない。段階ラベル
    （load_level_label / count range）へ変換して返す。
"""

from __future__ import annotations

import uuid
from enum import Enum

from pydantic import BaseModel, Field

from core import privacy
from core import schema as core_schema

SCHEMA_VERSION = "doubt-layer/v1"

# ---------------------------------------------------------------------------
# 語彙 Enum
# ---------------------------------------------------------------------------


class TargetType(str, Enum):
    """台帳の対象種別。"""

    CLAIM = "claim"
    ASSUMPTION = "assumption"
    EQUATION = "equation"
    COMPONENT = "component"


class VerificationStatus(str, Enum):
    """検証の強さ（合意の強さとは独立の軸）。

    directly_verified は人間の記帳のみで到達できる（自動昇格禁止）。
    「原文に書いてある」≠「検証されている」なので、evidence 付き source_backed
    claim でも indirectly_supported 止まり（ledger_builder）。
    """

    DIRECTLY_VERIFIED = "directly_verified"
    INDIRECTLY_SUPPORTED = "indirectly_supported"
    UNTESTED = "untested"
    REFUTED = "refuted"
    UNKNOWN = "unknown"


# 人間の記帳でのみ設定できる状態（自動処理・LLM 候補経路からの設定は禁止）
HUMAN_ONLY_VERIFICATION_STATUSES = (VerificationStatus.DIRECTLY_VERIFIED,)


class AssumptionOrigin(str, Enum):
    """暗黙前提候補の出所（D2-2 / D3-5 / D1-5 / 手動）。"""

    MINED_GAP = "mined_gap"          # 経路A: 導出の隙間の反転
    MINED_CORPUS = "mined_corpus"    # 経路B: コーパス横断の監査
    NAIVE_AGGREGATE = "naive_aggregate"  # 部品6: 素朴な問いの集約から
    MANUAL = "manual"                # 教員の直接明示化


class AssumptionStatus(str, Enum):
    """前提の確定状態。candidate → confirmed / dismissed は人間のみが遷移させる。"""

    CANDIDATE = "candidate"
    CONFIRMED = "confirmed"
    OPERATIONALIZED = "operationalized"
    DISMISSED = "dismissed"  # P4: 削除せず保持


class ChallengeType(str, Enum):
    """疑義の型（D3-1）。疑義カードの主語は常に型（人格対立にしない, §8-3）。"""

    SCOPE_EXTRAPOLATION = "scope_extrapolation"    # 検証スコープ外への外挿
    UNTESTED_IN_DOMAIN = "untested_in_domain"      # この領域では未検証
    DEFINITIONAL = "definitional"                  # 定義の曖昧さ・循環
    HIDDEN_LEMMA = "hidden_lemma"                  # 暗黙の補題に依存


# 疑義の**向き**（X-6 / Pollock の undercut。migration 083・
# knowledge_transfer_design.md §8）。型（ChallengeType）が「何を疑うか」なのに対し、
# mode は「主張そのものへ向けるのか、主張と根拠のつながりへ向けるのか」を表す。
# 既定は direct（既存行の意味 = DB の DEFAULT と一致）。日本語ラベルの正本は
# core/label_vocab.py::CHALLENGE_MODE_LABELS。
CHALLENGE_MODES = ("direct", "undercut")


class ChallengeStatus(str, Enum):
    OPEN = "open"
    ANSWERED = "answered"
    WITHDRAWN = "withdrawn"              # P4: 行削除ではなく状態遷移
    LED_TO_VERIFICATION = "led_to_verification"  # 検証提案へ昇格済み


class ProposalStatus(str, Enum):
    """検証提案（D3-2）の状態。"""

    PROPOSED = "proposed"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    WITHDRAWN = "withdrawn"


class CounterfactualRegion(str, Enum):
    """反実仮想の伝播 3 区分（D3-3）。

    判定不能は崩壊側に倒さず indeterminate で保持する（情報を落とさない）。
    """

    COLLAPSED = "collapsed"
    SURVIVING = "surviving"
    INDETERMINATE = "indeterminate"


# theory_review_events.entity_type の D層拡張語彙。値の正本は core/schema.py の
# AUDIT_ENTITY_TYPES カタログ（全層横断の唯一の正本）。既存語彙: component / claim /
# explanation / endorsement / citation / tension / structure_anchor /
# atlas_skeleton / atlas_binding など。
LEDGER_REVIEW_ENTITY_TYPES = (
    core_schema.AUDIT_ENTITY_LEDGER,
    core_schema.AUDIT_ENTITY_ASSUMPTION,
    core_schema.AUDIT_ENTITY_CHALLENGE,
    core_schema.AUDIT_ENTITY_VERIFICATION_PROPOSAL,
    core_schema.AUDIT_ENTITY_COUNTERFACTUAL_SESSION,
)

# 負荷度の段階ラベル（D2-1）。生数値は DB のみに保持し、API/UI はこの語彙で返す。
LOAD_LEVELS = ("low", "medium", "high", "highest")
LOAD_LEVEL_LABELS = {
    "low": "低",
    "medium": "中",
    "high": "高",
    "highest": "最高位",
}

# 学習者シグナルの件数レンジ表示（D1-5, k-匿名 k=3: 3 未満は非表示なのでレンジ最小は 3-5）
# 実体は core/privacy.py の共通 k-匿名ゲート（提案8）。この名前 (NAIVE_SIGNAL_K_ANONYMITY)
# は core/doubt/naive_signal.py が import しているため後方互換のため残す。
NAIVE_SIGNAL_K_ANONYMITY = privacy.K_ANONYMITY


def count_range_label(count: int) -> str:
    """つまずき件数を段階レンジに変換する（生数値を出さない）。

    k-匿名の閾値未満（n < 3）は呼び出し側で行ごと除外すること。
    """
    return privacy.count_range_gated(count, below_label="", k=NAIVE_SIGNAL_K_ANONYMITY)


# ---------------------------------------------------------------------------
# Pydantic モデル
# ---------------------------------------------------------------------------


class VerificationScope(BaseModel):
    """検証スコープ 1 件 = 「どの条件・領域・精度・系で検証されているか」の記帳。

    condition / domain / precision / system のうち 1 つ以上 + evidence_ids（根拠）
    + reason（理由）が必須（D1-3 の API 層で強制）。帰属（recorded_by）必須。
    """

    scope_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    condition: str = ""   # 例: 「低エネルギー極限で」
    domain: str = ""      # 例: 「電磁相互作用の領域で」
    precision: str = ""   # 例: 「一次摂動の精度で」
    system: str = ""      # 例: 「水素原子系で」
    evidence_ids: list[str] = Field(default_factory=list)
    recorded_by: str = ""  # user_id（帰属必須・匿名記帳なし）
    reason: str = ""
    recorded_at: str = ""

    def has_axis(self) -> bool:
        """4 軸のうち 1 つ以上が埋まっているか。"""
        return bool(
            (self.condition or "").strip()
            or (self.domain or "").strip()
            or (self.precision or "").strip()
            or (self.system or "").strip()
        )


class ScopeCandidate(BaseModel):
    """LLM が提案する検証スコープ **候補**（D1-4）。

    status は candidate / dismissed のみ。「確定」は候補の値を教員帰属で
    VerificationScope に転記する行為であり、候補行自体は昇格しない
    （確定なしに verification_scopes 本体へ入らない、が構造的に守られる）。
    候補は必ず逐語 evidence_quote・reason・confidence を持つ（P5）。
    """

    candidate_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    condition: str = ""
    domain: str = ""
    precision: str = ""
    system: str = ""
    evidence_quote: str = ""   # 出典からの逐語引用（P5, validator で強制）
    reason: str = ""
    confidence: float = 0.0
    status: str = "candidate"  # candidate | dismissed（P4: dismissed も保持）
    detector_version: str = SCHEMA_VERSION
    created_at: str = ""


class EpistemicLedgerRecord(BaseModel):
    """認識的地位台帳の 1 行（UNIQUE(target_id, target_type)）。

    consensus_explicit（明示的合意 = C層承認集計の参照値）と
    consensus_behavioral（行動上の合意 = コーパス内依存頻度）は
    verification_status / verification_scopes（検証の強さ）とは**別の軸**として
    別フィールドで持つ。表示も別々の行で行う（D1-4）。
    """

    id: str = ""
    target_id: str
    target_type: TargetType
    document_id: str = ""
    course_id: str = ""
    verification_status: VerificationStatus = VerificationStatus.UNKNOWN
    verification_scopes: list[VerificationScope] = Field(default_factory=list)
    scope_candidates: list[ScopeCandidate] = Field(default_factory=list)
    consensus_explicit: dict = Field(default_factory=dict)
    consensus_behavioral: int = 0
    # 生数値。API/UI へは load_level（段階ラベル）のみ出す。
    load_score: float | None = None
    load_computed_at: str = ""
    created_at: str = ""
    updated_at: str = ""

    def has_scopes(self) -> bool:
        return len(self.verification_scopes) > 0


class AssumptionRecord(BaseModel):
    """暗黙前提ノード（assumption_nodes, migration 030）。"""

    id: str = ""
    statement: str
    origin: AssumptionOrigin = AssumptionOrigin.MINED_GAP
    status: AssumptionStatus = AssumptionStatus.CANDIDATE
    cluster_key: str = ""
    created_from: dict = Field(default_factory=dict)
    evidence_quote: str = ""
    reason: str = ""
    confidence: float = 0.0
    course_id: str = ""
    document_ids: list[str] = Field(default_factory=list)
    confirmed_by: str = ""
    operationalized_by: str = ""
    created_at: str = ""
    updated_at: str = ""


class ChallengeRecord(BaseModel):
    """疑義（challenges, migration 031）。帰属必須・匿名不可。"""

    id: str = ""
    target_id: str
    target_type: str  # assumption | claim
    challenger_id: str
    challenge_type: ChallengeType
    reason: str  # 本人の言葉。空は 422（API 層で強制 + NOT NULL/CHECK）
    status: ChallengeStatus = ChallengeStatus.OPEN
    course_id: str = ""
    created_at: str = ""
    updated_at: str = ""


class VerificationProposalRecord(BaseModel):
    """検証提案（verification_proposals, migration 032）。"""

    id: str = ""
    challenge_id: str
    proposal: str  # どの実験・どの計算で検証可能か
    proposer_id: str
    status: ProposalStatus = ProposalStatus.PROPOSED
    created_at: str = ""


class CounterfactualResult(BaseModel):
    """反実仮想の伝播計算結果（D3-3）。

    「外した後に何が再構築できるか」は**計算しない**（そこが人間の創造の場所）。
    このモデルは崩れる領域・生き残る領域・判定不能領域の 3 区分のみを表す。
    """

    toggled_assumption_ids: list[str] = Field(default_factory=list)
    collapsed_node_ids: list[str] = Field(default_factory=list)
    surviving_node_ids: list[str] = Field(default_factory=list)
    indeterminate_node_ids: list[str] = Field(default_factory=list)
    graph_snapshot_key: str = ""


# ---------------------------------------------------------------------------
# 段階ラベル変換（数値非表示の原則）
# ---------------------------------------------------------------------------


def load_level_for_score(score: float | None, p50: float, p90: float, p99: float) -> str:
    """load_score 生値 → 段階ラベル。閾値はコーパス内パーセンタイル。

    生値そのものは API レスポンスに含めないこと（DX-1 の契約テスト対象）。
    """
    if score is None:
        return ""
    if score >= p99 and p99 > 0:
        return "highest"
    if score >= p90 and p90 > 0:
        return "high"
    if score >= p50 and p50 > 0:
        return "medium"
    return "low"


def scope_coverage_level(scope_count: int) -> str:
    """検証スコープ被覆の段階（Assumption Atlas の x 軸, D2-3）。"""
    if scope_count <= 0:
        return "none"      # 空欄 = 塗りなし・点線輪郭の点
    if scope_count == 1:
        return "single"
    if scope_count <= 3:
        return "several"
    return "broad"


COVERAGE_LEVELS = ("none", "single", "several", "broad")

# ---------------------------------------------------------------------------
# 教員画面（frontend/public/js/doubt-atlas.js）とミラーする語彙表
#
# doubt-atlas.js は D層 API が段階ラベルを返さない箇所（軸の目盛り・状態バッジ）を
# 自前の表で描いている。サーバ側の**正本をここに置き**、
# `backend/tests/test_doubt_vocab_mirror.py` が JS ⇄ Python の完全一致を固定する。
# 文言は現行のフロント表示の**逐語**（この節の新設でサーバ挙動は変わらない）。
# 注意: 以下のうちサーバコードから参照されない表は、フロント（doubt-atlas.js）
# だけが消費する canon 宣言である。「未使用定数」として削除しないこと —
# 削除すると test_doubt_vocab_mirror.py が落ちる。
# ---------------------------------------------------------------------------

#: :func:`scope_coverage_level` の段階（検証スコープの記帳の広さ）。
COVERAGE_LABELS = {
    "none": "記帳なし",
    "single": "1件",
    "several": "少数",
    "broad": "広い",
}

#: :class:`ChallengeStatus`（疑義の状態）。P4: withdrawn は行削除でなく状態遷移。
CHALLENGE_STATUS_LABELS = {
    "open": "未対応",
    "answered": "対応済み",
    "withdrawn": "取り下げ済み",
    "led_to_verification": "検証提案へ昇格済み",
}

#: :class:`ProposalStatus`（検証提案の状態）。
PROPOSAL_STATUS_LABELS = {
    "proposed": "検証に着手可能",
    "in_progress": "検証に着手済み",
    "completed": "完了",
    "withdrawn": "取り下げ済み",
}


# ---------------------------------------------------------------------------
# SL層 — 賭け金の台帳（Stakes Ledger, migration 067）
#
# 正本ドキュメント: docs/features/stakes_ledger_design.md §1（SL1〜SL10）/ §3.2。
#
# SL-1 反証条件レジストリ: verification_scopes（どこで確かめられたか）の**双対の別列**
# として falsification_conditions（何が起これば覆るか）を持つ。既存列の意味は変えない
# （SL10）。reachability（到達可能性）は人間専用語彙（SL3） — builder / worker からの
# 書き込みを構造的に禁止する（HUMAN_ONLY_VERIFICATION_STATUSES と同型の分離）。
# ---------------------------------------------------------------------------

# 反証条件の Duhem 区別 + 人間専用の「定式化できない」記帳。
# not_formulable は LLM 候補には出力させない（人間専用, SL2）。
FALSIFICATION_KINDS = ("observation_value", "auxiliary_hypothesis", "not_formulable")

# 到達可能性区分（SL3: 人間専用語彙）。既定 unassessed。
# 第 25 周 第 11 波（IK-1148）: by_document = 本文・文献の読み直しで確かめられる（観測ではない
# 確かめ方。定義の疑義から作った検証提案向け）。migration 097 が CHECK を同じ語彙に揃える。
REACHABILITY_LEVELS = ("reachable", "next_generation", "by_document", "unreachable", "unassessed")

# 人間専用フィールド（LLM 候補に含めさせない・混入は validator が剥ぐ）。
HUMAN_ONLY_FALSIFICATION_FIELDS = ("reachability",)

FALSIFICATION_KIND_LABELS = {
    "observation_value": "観測値そのもの",
    "auxiliary_hypothesis": "較正・装置などの補助仮説",
    "not_formulable": "反証条件を定式化できないという記帳",
}

REACHABILITY_LABELS = {
    "reachable": "現在の観測で検証可能",
    "next_generation": "次世代の装置・観測なら可能",
    "by_document": "本文・文献の読み直しで確かめられる",
    "unreachable": "現状では困難",
    "unassessed": "未評価",
}

# 独立支持経路の段階（SL4: 数値非公開・3値の事実文のみ）。
SUPPORT_LINE_LEVELS = ("none", "single", "several")

#: 支持線の段階バッジ（SL4: 経路数・最小カットのサイズは出さない）。
#: 事実文（``core/doubt/support_paths.py`` の FACT_LINE_*）とは別の短いバッジ語彙。
SUPPORT_LEVEL_BADGE_LABELS = {
    "none": "支持記録なし",
    "single": "単一の支持線",
    "several": "複数の支持線",
}

#: 反実仮想「観測を仮に倒す」の Duhem 区別（aspect = value | systematics,
#: ``api/routes/doubt.py::_OBSERVATION_ASPECTS``）。:data:`FALSIFICATION_KIND_LABELS`
#: とキー語彙は違うが、教員に見せる日本語は**同じ区別**を指すため文言を揃える。
FALSIFICATION_ASPECT_LABELS = {
    "value": "観測値そのもの",
    "systematics": "較正・装置などの補助仮説",
}


class FalsificationCondition(BaseModel):
    """反証条件 1 件 = 「何が観測・測定されたら覆るか」の記帳（SL-1）。

    確定（記帳）は人間専用。LLM 候補（:class:`FalsificationCandidate`）から
    このモデルへの変換は教員の確定操作でのみ発生する（候補行自体は昇格しない）。
    実 JSONB と完全一致させる（§2-9 の乖離を踏襲しない）。
    """

    condition_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    statement: str = ""
    kind: str = ""  # observation_value | auxiliary_hypothesis | not_formulable
    reachability: str = "unassessed"  # 人間専用語彙（SL3）。既定 unassessed。
    evidence_ids: list[str] = Field(default_factory=list)
    evidence_quote: str = ""
    recorded_by: str = ""  # user_id（帰属必須・空にしない — SL3）
    reason: str = ""
    recorded_at: str = ""
    from_candidate_id: str = ""  # 候補確定由来のとき


class FalsificationCandidate(BaseModel):
    """LLM が提案する反証条件 **候補**（SL-1）。

    status は候補管理の3値（candidate / confirmed / dismissed）。確定
    （confirmed）は候補行自体を昇格させるのではなく、教員帰属で
    :class:`FalsificationCondition` を新規発行し、候補行は confirmed のまま保持する
    （scope_candidates の確定 API と同じ「行は保持・別行を発行」パターン）。
    reachability を**持たない** — LLM 出力に含まれていたら validator が剥いで warning。
    """

    candidate_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    statement: str = ""
    kind: str = ""  # observation_value | auxiliary_hypothesis（not_formulable は人間専用）
    evidence_quote: str = ""   # 出典からの逐語引用（P5, validator で強制）
    reason: str = ""
    confidence: float = 0.0
    status: str = "candidate"  # candidate | confirmed | dismissed（P4: 保持）
    detector_version: str = SCHEMA_VERSION
    created_at: str = ""


# ---------------------------------------------------------------------------
# 知識の転用層 Phase 4 — 根拠の線（Evidence Lines, migration 083）
#
# 正本ドキュメント: docs/features/knowledge_transfer_design.md §8（X-5 / SEPIO の
# 最小語彙）。不変条項は同 §2（KT2 確定は人間 / KT5 情報を落とさない /
# KT7 数値を見せない）。
#
# verification_scopes（どの条件・領域・精度・系で確かめられたか）と
# falsification_conditions（何が起これば覆るか）に続く**第3の軸**として、
# 「どの経路で支えられているか」を 1 件ずつ記帳する。
#
#   - **人間の記帳専用**（SL3 と同型の分離）。ledger_builder（非LLM バックフィル）・
#     falsification / scope の LLM worker からは絶対に書き込まない。
#     ガードレール（test_doubt_citation_vocab_guardrails.py）がソース検査で固定する。
#   - ``core/doubt/support_paths.py`` が計算する独立支持経路（導出物）は**記帳しない**
#     （PN-2: 導出できるものを保存物に混ぜない。支持線は読み時に導出し続ける）。
#   - 学習者向けの台帳投影は事実文 1 行に畳み、``recorded_by`` と ID 群を出さない
#     （KT7・``api/routes/doubt.py::learner_ledger_line``）。
# ---------------------------------------------------------------------------

#: 根拠の線の種別。日本語ラベルの正本は core/label_vocab.py::EVIDENCE_LINE_KIND_LABELS。
EVIDENCE_LINE_KINDS = (
    "observation",          # 観測・測定に支えられている
    "derivation",           # 理論の導出に支えられている
    "external_reference",   # このコーパスの外の文献に支えられている
    "consistency",          # 他の確立した結果との整合に支えられている
    "external_verification",  # このコーパスの外で道具を実行して得た結果に支えられている
)

#: 外部検証（``external_verification``）の線だけが持つ ``external_ref`` のキー。
#: sim-sandbox 第 2 周（2026-11-06）: probe-agent の Experiment や学習者自身の numpy の実行など、
#: コーパスの外での実行結果は scope の ``evidence_quote`` にしか書けず、論文の引用
#: （``external_reference``）と見分けが付かなかった。種別と構造化した参照で区別する（案 1）。
#: 線は引き続き**人間の記帳専用**（道具の結果を自動で線にする橋は作らない）。
EXTERNAL_REF_KEYS = ("tool", "run_ref", "url", "conditions", "result_summary", "executed_at")
#: ``external_verification`` の線で空にできないキー（``url`` / ``executed_at`` は任意）。
EXTERNAL_REF_REQUIRED_KEYS = ("tool", "run_ref", "conditions", "result_summary")

#: IK-1185: 学習者向けの外部検証の文。条件（``conditions``）は出さず、結果の要約の先頭 1 文（最大
#: :data:`LEARNER_EXTERNAL_RESULT_MAX_CHARS` 字）だけを道具の名と並べる。sim-sandbox E-0017 で、条件と要約の全文を
#: 並べた一行が数百字になり、出典カードと Copilot の一行を占めた。教員の台帳には全文が残る。
LEARNER_EXTERNAL_RESULT_MAX_CHARS = 120
LEARNER_EXTERNAL_VERIFICATION_SENTENCE = "研究室の外の実行による確認があります（{tool}: {result}）。"
LEARNER_EXTERNAL_VERIFICATION_SENTENCE_TOOL_ONLY = "研究室の外の実行による確認があります（{tool}）。"
_SENTENCE_FINAL = "。．.!?！？"


def learner_external_result_head(result_summary: object) -> str:
    """結果の要約の先頭 1 文（文末記号を外し、最大 ``LEARNER_EXTERNAL_RESULT_MAX_CHARS`` 字。超えたら「…」）。

    切り詰めは ``core.text_excerpt`` の唯一の実装（CP5）を使う。安全に切れなければ空文字。
    """
    from core.text_excerpt import excerpt, first_sentence

    head = first_sentence(result_summary).rstrip(_SENTENCE_FINAL).strip()
    if not head:
        return ""
    if len(head) <= LEARNER_EXTERNAL_RESULT_MAX_CHARS:
        return head
    # excerpt は切った位置の後ろに「…」を足すので、1 字残して切る（「…」込みで最大字数）
    return excerpt(head, LEARNER_EXTERNAL_RESULT_MAX_CHARS - 1)


def learner_external_verification_sentence(tool: object, result_summary: object) -> str:
    """学習者向けの外部検証の 1 文（IK-1185）。道具が無ければ空文字。"""
    tool_text = str(tool or "").strip()
    if not tool_text:
        return ""
    head = learner_external_result_head(result_summary)
    if not head:
        return LEARNER_EXTERNAL_VERIFICATION_SENTENCE_TOOL_ONLY.format(tool=tool_text)
    return LEARNER_EXTERNAL_VERIFICATION_SENTENCE.format(tool=tool_text, result=head)

#: 人間の記帳でのみ書き換えてよい台帳フィールド（HUMAN_ONLY_VERIFICATION_STATUSES /
#: HUMAN_ONLY_FALSIFICATION_FIELDS と同じ立場の宣言）。
HUMAN_ONLY_LEDGER_FIELDS = ("evidence_lines",)


class EvidenceLine(BaseModel):
    """根拠の線 1 件 = 「この主張はどの経路で支えられているか」の記帳（P4-5）。

    ``line_kind`` は :data:`EVIDENCE_LINE_KINDS` の語彙、``reason`` は非空、
    ``evidence_ids`` / ``claim_ids`` / ``equation_ids`` の**いずれか 1 つ以上**が
    非空であることを API 層が強制する（帰属 ``recorded_by`` も必須）。
    外部検証（``external_verification``）の線だけは ``external_ref``
    （:data:`EXTERNAL_REF_KEYS`）が根拠の代わりになり、ID 群は空でもよい。
    それ以外の種別では ``external_ref`` は空 ``{}``。
    行削除はせず、訂正は PATCH（SL-1 の反証条件と同じ作法）。
    実 JSONB と完全一致させる（confidence を持たない = 数値を出す口を作らない）。
    """

    line_id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    line_kind: str = ""  # observation | derivation | external_reference | consistency | external_verification
    evidence_ids: list[str] = Field(default_factory=list)
    claim_ids: list[str] = Field(default_factory=list)
    equation_ids: list[str] = Field(default_factory=list)
    recorded_by: str = ""  # user_id（帰属必須・匿名記帳なし）
    reason: str = ""
    recorded_at: str = ""
    # 外部検証の線だけが持つ実行の参照（tool / run_ref / url / conditions / result_summary /
    # executed_at）。他の種別では空。
    external_ref: dict[str, str] = Field(default_factory=dict)

    def has_support(self) -> bool:
        """根拠 ID が 1 つ以上あるか（3 系統のいずれか。外部検証は external_ref でもよい）。"""
        if self.line_kind == "external_verification" and self.external_ref:
            return True
        return bool(self.evidence_ids or self.claim_ids or self.equation_ids)


# ---------------------------------------------------------------------------
# IK-0932（第 25 周 第 3 波・2026-10-23）: 学習者の地図の札に添える「記帳された条件」の 1 行。
#
# 検証は単一ブールにしない（D層の構想の心臓部）。教員がスコープ付きで直接検証を記帳しても、
# 学習者の地図が状態だけを出すと「無条件に確かめられた」と読める。札の状態が
# 直接検証・間接的な支持・反証のときだけ、記帳された成立条件と領域を 1 行で添える。
# 根拠の逐語・記帳者（地位勾配 §8-3）・精度・系・数値は出さない（P7 / SL4）。
# ---------------------------------------------------------------------------

#: 条件の 1 行を添える検証状態（記帳の中身が「どこで確かめたか」を主張する状態だけ）。
LEARNER_SCOPE_LINE_STATUSES = ("directly_verified", "indirectly_supported", "refuted")

#: 学習者向けの 1 行の頭（数値なし。閉世界: 記帳の事実であって分野の事実ではない）。
#: IK-1059 残り（第 9 波）: 学習者の語（``label_vocab.ATLAS_LEARNER_WORDING``）に揃えて「記録」。
LEARNER_SCOPE_LINE_PREFIX = "記録された条件: "

#: 1 行に並べる条件の上限（それ以上は「ほかにも条件の記帳があります」— 件数は言わない）。
_LEARNER_SCOPE_LINE_MAX = 2
LEARNER_SCOPE_LINE_MORE = "（ほかにも条件の記録があります）"


def learner_scope_line(status: str, scopes: list) -> str:
    """学習者の地図の札に添える条件の 1 行（該当しなければ空文字）。純関数。"""
    if str(status or "") not in LEARNER_SCOPE_LINE_STATUSES:
        return ""
    from core.text_excerpt import excerpt
    from core.text_hygiene import strip_control_sequences

    parts: list[str] = []
    usable = 0
    for scope in scopes or []:
        if not isinstance(scope, dict):
            continue
        axes: list[str] = []
        for key, name in (("condition", "成立条件"), ("domain", "領域")):
            value = strip_control_sequences(str(scope.get(key) or "")).strip()
            if value:
                axes.append(f"{name}「{excerpt(value, 60) or value[:60]}」")
        if not axes:
            continue
        usable += 1
        if len(parts) < _LEARNER_SCOPE_LINE_MAX:
            parts.append("・".join(axes))
    if not parts:
        return ""
    line = LEARNER_SCOPE_LINE_PREFIX + "／".join(parts)
    if usable > len(parts):
        line += LEARNER_SCOPE_LINE_MORE
    return line
