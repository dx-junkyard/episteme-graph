"""W層 core の語彙・dataclass の正本（設計書 §2）。

`ElementRef` は全要素型を1つの多態参照で扱うための抽象。要素には2つの **スコープ** がある:

- ``scope='document'`` : ある1論文から抽出された具体的な出現（インスタンス）。
  ``element_type ∈ {figure, theory_component, theory_claim, equation, evidence, derivation}``、
  anchor = ``document_id``（evidence / derivation は設計書 §16 で追加）。
- ``scope='domain'``   : 複数論文にまたがって再利用したい抽象（共通部品）。1論文に紐づけない。
  ``element_type ∈ {shared_part}``、anchor = ``domain_key``。共通部品の実体は L層 ``library_entries``。

このモジュールは DB にも FastAPI にも依存しない純粋な語彙定義に留める。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# ── スコープ ─────────────────────────────────────────────────────────────
SCOPE_DOCUMENT = "document"
SCOPE_DOMAIN = "domain"
SCOPES = (SCOPE_DOCUMENT, SCOPE_DOMAIN)

# ── 要素型（設計書 §2）────────────────────────────────────────────────────
ELEMENT_FIGURE = "figure"
ELEMENT_THEORY_COMPONENT = "theory_component"
ELEMENT_THEORY_CLAIM = "theory_claim"
ELEMENT_EQUATION = "equation"
ELEMENT_SHARED_PART = "shared_part"
# 設計書 §16（evidence / derivation の第一級要素化）。equation と同じく独立テーブルを
# 持たず、run の ``stage_outputs`` （evidence_registry / derivation_chain artifact）で
# 存在確認する document-scoped 要素。
ELEMENT_EVIDENCE = "evidence"
ELEMENT_DERIVATION = "derivation"
# 概念レジストリ（Phase 3 / concept_registry_design.md §4.7）。記号（symbol_registry →
# knowledge_symbols）を共通部品（概念）へ結ぶための instance 型。v1 では
# **同一性リンクの source としてだけ**使う（W層モーダルの対象化は非スコープ）。
ELEMENT_SYMBOL = "symbol"
# 理論モジュール層 Phase 1（theory_module_layer_design.md §13.8・migration 086）。保存行
# ``knowledge_theory_modules``（live ビュー）の行 UUID を指す instance 型。記号と同じく
# **同一性リンクの source としてだけ**使い、``refs.resolve`` にも対話セッションにも足さない
# （W層の経路に渡すと既存の ``unknown element_type`` で 422 = fail-closed）。
ELEMENT_THEORY_MODULE = "theory_module"
# 手法のカード Phase 3（method_cards_design.md §22.2・migration 106）。式の手順
# （``knowledge_derivation_steps`` の live 行の UUID）を「名前のある手法」のカードへ結ぶ instance 型。
# **同一性リンクの instance 型としてだけ**使い、W層 ElementRef の要素型（``ELEMENT_TYPES``）にも
# ``refs.resolve`` にも対話セッションにも足さない（``ElementRef`` は ``validate()`` を通さずに直接組む —
# ``create_candidate`` は scope と ``IDENTITY_LINKABLE_ELEMENT_TYPES`` だけを検査する）。
ELEMENT_DERIVATION_STEP = "derivation_step"

DOCUMENT_ELEMENT_TYPES = (
    ELEMENT_FIGURE,
    ELEMENT_THEORY_COMPONENT,
    ELEMENT_THEORY_CLAIM,
    ELEMENT_EQUATION,
    ELEMENT_EVIDENCE,
    ELEMENT_DERIVATION,
    ELEMENT_SYMBOL,
    ELEMENT_THEORY_MODULE,
)
DOMAIN_ELEMENT_TYPES = (ELEMENT_SHARED_PART,)
ELEMENT_TYPES = DOCUMENT_ELEMENT_TYPES + DOMAIN_ELEMENT_TYPES

# ``document_id`` をクエリ/引数で渡さないと解決できない要素型（独立テーブルを持たず
# artifact 内 ID で一意化するもの）。equation の既存要件（設計書 §2）と同じ扱いを
# evidence / derivation にも適用する（§16）。
DOCUMENT_ID_REQUIRED_ELEMENT_TYPES = (
    ELEMENT_EQUATION,
    ELEMENT_EVIDENCE,
    ELEMENT_DERIVATION,
    ELEMENT_SYMBOL,
)

# W層の対話セッション（``deliberation_sessions.element_type`` の CHECK。migration
# 049 / 064 / 075）が受け入れる要素型。``symbol`` は概念レジストリが同一性リンクの
# source として足した型で、**W層モーダルの対象ではない**（concept_registry_design.md
# §4.7 の非スコープ）。DB の CHECK で 500 になる前に route 層が 422 に倒すための集合。
DIALOGUE_SESSION_ELEMENT_TYPES = (
    ELEMENT_FIGURE,
    ELEMENT_THEORY_COMPONENT,
    ELEMENT_THEORY_CLAIM,
    ELEMENT_EQUATION,
    ELEMENT_EVIDENCE,
    ELEMENT_DERIVATION,
    ELEMENT_SHARED_PART,
)

# ── 共通部品化（同一性リンク / 標準化判定）の対象要素型（設計書 §5.5 / §16）─────────
# instance ↔ shared_part の同一性リンクは「共通部品として再利用しうる出現」のみが
# source になる。evidence（原文の引用そのもの）と derivation（この論文の導出手順）は
# v1 では対象外 — 共通化の単位ではないため（§16 の「できないこと」）。
# migration 048 の ``element_identity_links.instance_element_type`` CHECK と同じ集合で
# なければならない（DB とコードの二重管理を避けるためここがコード側の正本）。
IDENTITY_LINKABLE_ELEMENT_TYPES = (
    ELEMENT_FIGURE,
    ELEMENT_THEORY_COMPONENT,
    ELEMENT_THEORY_CLAIM,
    ELEMENT_EQUATION,
    # 概念レジストリ Phase 3（migration 082 が CHECK に 'symbol' を足す）。記号 →
    # 概念の参照は確定済みの同一性リンクとして持ち、``SymbolRecord`` 自体は不変（KR1）。
    ELEMENT_SYMBOL,
    # 理論モジュール層 Phase 1（migration 086 が CHECK に 'theory_module' を足す）。構造の
    # 指紋の一致から作る候補の instance 側（§13.8）。
    ELEMENT_THEORY_MODULE,
    # 手法のカード Phase 3（migration 106 が CHECK に 'derivation_step' を足す）。式の手順 →
    # 名前のある手法のカード（method_cards_design.md §22.2）。
    ELEMENT_DERIVATION_STEP,
)

# ── 同一性リンク状態語彙（Phase W-β。知識ネットワークビジョン §4 KN-3 / W層設計 §5.5）───────
# instance（scope='document'）↔ shared_part（library_entries）の同一性リンクは常に
# candidate 始まりで、人間の確定（confirmed）/ 却下（rejected）でのみ状態が変わる。
# LLM が自動で confirmed/rejected を書き込む経路は作らない（KN-3）。
IDENTITY_LINK_STATUS_CANDIDATE = "candidate"
IDENTITY_LINK_STATUS_CONFIRMED = "confirmed"
IDENTITY_LINK_STATUS_REJECTED = "rejected"
# IK-0953（migration 093）: 確定を教員が取り消した（confirmed からのみ・理由必須・行は残す）。
IDENTITY_LINK_STATUS_REVOKED = "revoked"
IDENTITY_LINK_STATUSES = (
    IDENTITY_LINK_STATUS_CANDIDATE,
    IDENTITY_LINK_STATUS_CONFIRMED,
    IDENTITY_LINK_STATUS_REJECTED,
    IDENTITY_LINK_STATUS_REVOKED,
)
# decide() が受理する遷移先（candidate からのみ辿り着く終端状態。P4: 行削除しない）。
IDENTITY_LINK_DECIDABLE_STATUSES = (
    IDENTITY_LINK_STATUS_CONFIRMED,
    IDENTITY_LINK_STATUS_REJECTED,
)

# ── 候補注釈の kind 語彙（Phase 2。設計書 §5/§6）─────────────────────────────
# meaning/decomposition = 意味づけ・内訳補正、positioning_note = D層起動、
# interpretation = C層解釈バージョン、identity/standardization = W-α で追加（§5.5）。
ANNOTATION_KIND_MEANING = "meaning"
ANNOTATION_KIND_DECOMPOSITION = "decomposition"
ANNOTATION_KIND_POSITIONING_NOTE = "positioning_note"
ANNOTATION_KIND_INTERPRETATION = "interpretation"
ANNOTATION_KIND_IDENTITY = "identity"
ANNOTATION_KIND_STANDARDIZATION = "standardization"
ANNOTATION_KINDS = (
    ANNOTATION_KIND_MEANING,
    ANNOTATION_KIND_DECOMPOSITION,
    ANNOTATION_KIND_POSITIONING_NOTE,
    ANNOTATION_KIND_INTERPRETATION,
    ANNOTATION_KIND_IDENTITY,
    ANNOTATION_KIND_STANDARDIZATION,
)

# ── 候補注釈の状態語彙（W2: AI 出力は常に candidate / W4: 行削除しない）───────────
ANNOTATION_STATUS_CANDIDATE = "candidate"
ANNOTATION_STATUS_COMMITTED = "committed"
ANNOTATION_STATUS_DISMISSED = "dismissed"
ANNOTATION_STATUSES = (
    ANNOTATION_STATUS_CANDIDATE,
    ANNOTATION_STATUS_COMMITTED,
    ANNOTATION_STATUS_DISMISSED,
)
# set_annotation_status() が受理する遷移先（candidate からのみ辿り着く終端状態）。
ANNOTATION_DECIDABLE_STATUSES = (ANNOTATION_STATUS_COMMITTED, ANNOTATION_STATUS_DISMISSED)

# v1 でコミット未対応の kind（オーケストレータ判断・§15 未決1）。commit は 422
# 「この種別のコミットは未対応（後続フェーズ）」を返し、dismiss のみ許可する。
# positioning_note は D層起動（challenge/verification proposal 起動）が本層のスコープ外
# のため未対応のまま。standardization は Phase S（migration 050・library_entries の
# standardization_status 列 + core.deliberation.annotations._commit_standardization）で
# 対応済みになったため、ここから外した（2026-07）。
ANNOTATION_KINDS_COMMIT_UNSUPPORTED = (
    ANNOTATION_KIND_POSITIONING_NOTE,
)

# ── 要素中心コンテキストビュー（Element Context Lens, Issue #498）語彙 ──────────────
# 設計書 docs/features/element_context_lens_design.md §5。``core/deliberation/context_lens.py``
# の投影結果（focus/upper/lower）が使う根拠状態の正本語彙。
#
# - CONTEXT_STATUS_SOURCE_BACKED: A層 artifact の明示リンク（PDF 原文から決定論的に
#   辿れる関係）。
# - CONTEXT_STATUS_CANDIDATE: AI（inferred_* フィールド・vision・suggested_mode 等）が
#   提案した未確定の関係。source-backed と自動表示しない（設計書 §2.2）。
# - CONTEXT_STATUS_CONFIRMED: 教員が確定した関係（committed な element_annotations・
#   confirmed な identity link・reviewed な図解析等）。
# - CONTEXT_ROLE_STATUS_UNIDENTIFIED: focus.contextual_role 専用の第4状態。上位構造が
#   一件も無いときに使う（「上位構造との関係は未同定」。推測で穴埋めしない・設計書 §2.2）。
CONTEXT_STATUS_SOURCE_BACKED = "source_backed"
CONTEXT_STATUS_CANDIDATE = "candidate"
CONTEXT_STATUS_CONFIRMED = "confirmed"
CONTEXT_ROLE_STATUS_UNIDENTIFIED = "unidentified"

# ITEM["relation_status"] が取り得る3値（focus.contextual_role_status はこれに
# CONTEXT_ROLE_STATUS_UNIDENTIFIED を加えた4値を取る）。
CONTEXT_RELATION_STATUSES = (
    CONTEXT_STATUS_SOURCE_BACKED,
    CONTEXT_STATUS_CANDIDATE,
    CONTEXT_STATUS_CONFIRMED,
)


class ElementResolutionError(Exception):
    """ElementRef の解決に失敗した（要素型が不正 / スコープ不一致 / 要素が存在しない）。

    API 層はこれを 404 / 422 にマッピングする（core は HTTP を知らない）。
    """

    def __init__(self, message: str, *, kind: str = "not_found") -> None:
        super().__init__(message)
        self.kind = kind  # 'invalid' | 'not_found'


def scope_for_element_type(element_type: str) -> str:
    """要素型からスコープを一意に導出する（要素型とスコープは1対多だが逆は一意）。"""
    if element_type in DOCUMENT_ELEMENT_TYPES:
        return SCOPE_DOCUMENT
    if element_type in DOMAIN_ELEMENT_TYPES:
        return SCOPE_DOMAIN
    raise ElementResolutionError(
        f"unknown element_type: {element_type!r}", kind="invalid"
    )


@dataclass
class ElementRef:
    """要素への多態参照（設計書 §2）。

    - ``scope='document'`` のとき ``document_id`` が非空・``domain_key`` は None。
    - ``scope='domain'``   のとき ``domain_key`` が非空・``document_id`` は None。

    ``element_id`` の実体は要素型ごとに異なる（設計書 §2 / §16 の表）:
    figure=document_figures.id / theory_component=theory_components.id(UUID) /
    theory_claim=theory_claims.id(UUID) / equation=equations.json の equation_id /
    evidence=evidence_registry の evidence_id / derivation=derivation_chain の
    derivation_id / shared_part=library_entries.id。
    """

    scope: str
    element_type: str
    element_id: str
    document_id: str | None = None
    domain_key: str | None = None
    # resolver が補助的に載せる出所情報（course_id・chunk_id・run_id 等）。API 応答の
    # デバッグ/リンク生成に使う。中身は要素型依存で緩く保持する（情報を落とさない・W4）。
    provenance: dict[str, Any] = field(default_factory=dict)

    def validate(self) -> None:
        if self.element_type not in ELEMENT_TYPES:
            raise ElementResolutionError(
                f"unknown element_type: {self.element_type!r}", kind="invalid"
            )
        expected_scope = scope_for_element_type(self.element_type)
        if self.scope != expected_scope:
            raise ElementResolutionError(
                f"element_type {self.element_type!r} requires scope "
                f"{expected_scope!r}, got {self.scope!r}",
                kind="invalid",
            )
        if not str(self.element_id or "").strip():
            raise ElementResolutionError("element_id is empty", kind="invalid")
        if self.scope == SCOPE_DOCUMENT and not str(self.document_id or "").strip():
            raise ElementResolutionError(
                "document-scoped ElementRef requires document_id", kind="not_found"
            )
        if self.scope == SCOPE_DOMAIN and not str(self.domain_key or "").strip():
            raise ElementResolutionError(
                "domain-scoped ElementRef requires domain_key", kind="not_found"
            )

    def to_dict(self) -> dict[str, Any]:
        return {
            "scope": self.scope,
            "element_type": self.element_type,
            "element_id": self.element_id,
            "document_id": self.document_id,
            "domain_key": self.domain_key,
            "provenance": dict(self.provenance),
        }
