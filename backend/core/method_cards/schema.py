"""手法のカード — カードの欄の形・字数の上限・出所ラベル・事実文の正本（§6.1 / §20.2）。

設計: ``docs/features/method_cards_design.md`` §6（カードの中身）/ §19.6（足した欄）/ §20.2。

- 字数の上限は見本の ``docs/features/samples/method_cards/tools/build.py`` と同じ値（テストで固定）。
- 一般の説明に内部 ID（``core.display_projection.INTERNAL_ID_TOKEN_RE``）・数値の断定（``3%`` 等）を書かない。
- ``intent``（伝えたい要点・起こしてはいけない誤解）は**画面に出さない**欄。保存はするが DTO には載せない
  （``projection.py`` が落とす・テストで固定）。
- 絵の部品（``picture``）は図解の検査（``core/visual_explainer/schema.py``）を通す。下絵（``sketch``）は
  閉じた型の名前と短い文字の欄だけを持つ（描くのは決まった部品 = MC2）。

FastAPI / sqlalchemy / LLM を import しない。
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core import display_projection as _dp
from core.method_cards import sketch_contract as _sketch_contract
from core.method_cards import vocab

# ---------------------------------------------------------------------------
# 字数の上限（見本の build.py と同じ）
# ---------------------------------------------------------------------------

#: カードの文の欄 → 上限の字数。
TEXT_LIMITS: dict[str, int] = {
    "one_line": 70,
    "contrast_line": 70,
    "keeps": 70,
    "loses": 70,
    "use_when": 110,
    "breaks_when": 110,
}
#: 段 → 名前の上限の字数。
NAME_MAX: dict[str, int] = {"family": 12, "kind": 16, "named": 30}
GLOSSARY_MAX_ITEMS = 3
GLOSSARY_TERM_MAX = 14
GLOSSARY_GLOSS_MAX = 44
#: 下絵の文字の欄（数式を含むときは長めを許す）。正本は ``sketch_contract``。
SKETCH_LABEL_MAX = _sketch_contract.SKETCH_LABEL_MAX
SKETCH_LABEL_MATH_MAX = _sketch_contract.SKETCH_LABEL_MATH_MAX
REQUIRES_MAX_ITEMS = 5
REQUIRES_ITEM_MAX = 30

#: カードの出所（``card.origin``）。§6.1。
ORIGIN_BUNDLED = "bundled"
ORIGIN_TEACHER = "teacher"
ORIGIN_AI_DRAFT = "ai_draft"
ORIGINS: tuple[str, ...] = (ORIGIN_BUNDLED, ORIGIN_TEACHER, ORIGIN_AI_DRAFT)

#: 下絵の閉じた型（契約の正本 ``core/method_cards/sketch_contract.json`` から導く — SK1。
#: 描画 ``method-card-sketch.js`` の型の一覧との一致はテストで固定）。
SKETCH_TYPES: frozenset[str] = frozenset(_sketch_contract.sketch_type_names())

_NUMERIC_ASSERTION_RE = re.compile(r"\d+(\.\d+)?\s*[%％]")


def _check_text(value: str, *, field: str, limit: int | None = None, required: bool = True) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise ValueError(f"{field} が空です")
    if limit is not None and len(text) > limit:
        raise ValueError(f"{field} が長すぎます（上限 {limit} 字）")
    if _dp.INTERNAL_ID_TOKEN_RE.search(text):
        raise ValueError(f"{field} に内部 ID の形の語があります")
    return text


class GeneralForm(BaseModel):
    """一般の形（LaTeX。記号は一般的な文字）。"""

    model_config = ConfigDict(extra="forbid")

    before: str = ""
    after: str = ""
    step_label: str = ""

    @model_validator(mode="after")
    def _non_empty(self) -> "GeneralForm":
        if not (self.before.strip() or self.after.strip()):
            raise ValueError("general_form は before か after のどちらかが要ります")
        return self


class Sketch(BaseModel):
    """カード用の下絵（閉じた型 + 短い文字の欄 + 選択肢）。

    保存の前に契約（``sketch_contract.sketch_problems``）で検査する（SK4）: 型に無い欄・欄の種類の違い・
    選択肢の語彙外の値は ``ValueError``。読み時には検査しない（既存の行を読めなくしない）。
    """

    model_config = ConfigDict(extra="forbid")

    type: str
    labels: dict[str, Any] = Field(default_factory=dict)
    options: dict[str, Any] = Field(default_factory=dict)

    @field_validator("type")
    @classmethod
    def _known_type(cls, value: str) -> str:
        if value not in SKETCH_TYPES:
            raise ValueError(f"下絵の型が語彙に無い: {value}")
        return value

    @field_validator("labels")
    @classmethod
    def _short_labels(cls, value: dict) -> dict:
        for slot, raw in (value or {}).items():
            for item in raw if isinstance(raw, list) else [raw]:
                if not isinstance(item, str):
                    continue
                limit = SKETCH_LABEL_MATH_MAX if "$" in item else SKETCH_LABEL_MAX
                if len(item) > limit:
                    raise ValueError(f"下絵の文字が長すぎます（{slot}）")
                if _dp.INTERNAL_ID_TOKEN_RE.search(item):
                    raise ValueError(f"下絵に内部 ID の形の語があります（{slot}）")
        return value

    @model_validator(mode="after")
    def _follows_contract(self) -> "Sketch":
        problems = _sketch_contract.sketch_problems(self.type, self.labels, self.options)
        if problems:
            raise ValueError("下絵が契約に合いません: " + " / ".join(problems))
        return self


class Picture(BaseModel):
    """絵の部品集の型と欄（保存の前に図解の検査を通す）。"""

    model_config = ConfigDict(extra="forbid")

    plate_type: str
    spec: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _validate_with_visual_explainer(self) -> "Picture":
        from core.visual_explainer import schema as ve

        if not ve.is_picture_type(self.plate_type):
            raise ValueError(f"絵の型ではない: {self.plate_type}")
        if self.plate_type in ve.COSMIC_PLATE_TYPES or self.plate_type in ve.PARTICLE_PLATE_TYPES:
            raise ValueError(f"対象を選ぶ絵の型は族・型のカードに使えない: {self.plate_type}")
        spec = ve.normalize_spec(self.plate_type, self.spec)
        ve.validate_spec(self.plate_type, spec)
        self.spec = spec
        return self


class CardFields(BaseModel):
    """カードの欄（§6.1）。"""

    model_config = ConfigDict(extra="forbid")

    one_line: str
    contrast_line: str
    keeps: str
    loses: str
    use_when: str
    breaks_when: str
    general_form: GeneralForm | None = None
    sketch: Sketch | None = None
    picture: Picture | None = None
    origin: str = ORIGIN_BUNDLED

    @model_validator(mode="after")
    def _check(self) -> "CardFields":
        for field, limit in TEXT_LIMITS.items():
            text = _check_text(getattr(self, field), field=field, limit=limit)
            if _NUMERIC_ASSERTION_RE.search(text):
                raise ValueError(f"{field} に数値の断定があります")
            setattr(self, field, text)
        if self.origin not in ORIGINS:
            raise ValueError(f"origin が語彙に無い: {self.origin}")
        if self.sketch is not None and self.picture is not None:
            raise ValueError("下絵と絵の部品の両方があります（どちらか 1 つ）")
        return self


class GlossaryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    term: str
    gloss: str

    @model_validator(mode="after")
    def _check(self) -> "GlossaryItem":
        self.term = _check_text(self.term, field="glossary.term", limit=GLOSSARY_TERM_MAX)
        self.gloss = _check_text(self.gloss, field="glossary.gloss", limit=GLOSSARY_GLOSS_MAX)
        return self


class Intent(BaseModel):
    """伝えたい要点・起こしてはいけない誤解（画面に出さない）。"""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    must: list[str] = Field(default_factory=list)
    not_: list[str] = Field(default_factory=list, alias="not")


#: 仕える攻略の型の上限（§6 の ``serves``・攻略の型のライブラリ ``attack_pattern_library_design.md``）。
SERVES_MAX_ITEMS = 2


def _check_attack_fields(concession: str | None, serves: list[str] | None, *, level: str) -> tuple[str | None, list[str] | None]:
    """手法のカードの欄 ``concession`` / ``serves``（攻略の型のライブラリ §6）の検査。

    ``concession`` は手放すものの型のキー（任意）。``serves`` は ``strategy:{slug}`` の列（0〜2・族のカードには付けない）。
    空の ``serves`` は ``None`` に倒す（同梱 JSON に空の欄を書かない）。語彙の正本は ``core.attack_patterns.vocab``。
    """
    from core.attack_patterns import vocab as ak_vocab

    value = str(concession or "").strip() or None
    if value is not None and ak_vocab.concession_row(value) is None:
        raise ValueError(f"concession が語彙に無い: {value}")
    items: list[str] = []
    for raw in serves or []:
        key = str(raw or "").strip()
        if not ak_vocab.is_strategy_key(key):
            raise ValueError(f"serves は strategy:{{slug}} の形にしてください: {key}")
        if key not in items:
            items.append(key)
    if len(items) > SERVES_MAX_ITEMS:
        raise ValueError("serves は 2 つまでです")
    if items and level == vocab.LEVEL_FAMILY:
        raise ValueError("族のカードには serves を付けません")
    return value, (items or None)


class MethodCardBody(BaseModel):
    """``library_entries.body.method_card`` の形（§20.1）。"""

    model_config = ConfigDict(extra="forbid")

    key: str
    level: str
    family: str
    parent: str
    card: CardFields
    glossary: list[GlossaryItem] = Field(default_factory=list)
    requires: list[str] = Field(default_factory=list)
    #: 手放すものの型・仕える攻略の型（攻略の型のライブラリ §6。どちらも任意）。
    concession: str | None = None
    serves: list[str] | None = None
    intent: Intent | None = None

    @model_validator(mode="after")
    def _check(self) -> "MethodCardBody":
        from core.theory_modules.schema import ICON_FAMILIES, icon_group_for_family

        families = {fam for fam, _verb in ICON_FAMILIES}
        parsed = vocab.parse_card_key(self.key)
        if parsed is None or parsed[0] != self.level:
            raise ValueError(f"key と level が合いません: {self.key}")
        if self.family not in families:
            raise ValueError(f"family が語彙に無い: {self.family}")
        if self.level == vocab.LEVEL_FAMILY:
            if parsed[1] != self.family:
                raise ValueError("族のカードの key と family が合いません")
            expected_parent = "group:" + str(icon_group_for_family(self.family) or "other")
        else:
            row = vocab.kind_row(parsed[1])
            if row is None or row[1] != self.family:
                raise ValueError(f"型が語彙に無いか族が違います: {self.key}")
            expected_parent = vocab.card_key_for_family(self.family)
        if self.parent != expected_parent:
            raise ValueError(f"parent が違います（期待: {expected_parent}）")
        if len(self.glossary) > GLOSSARY_MAX_ITEMS:
            raise ValueError("glossary は 3 つまでです")
        if len(self.requires) > REQUIRES_MAX_ITEMS:
            raise ValueError("requires が多すぎます")
        self.requires = [
            _check_text(item, field="requires", limit=REQUIRES_ITEM_MAX) for item in self.requires
        ]
        self.concession, self.serves = _check_attack_fields(self.concession, self.serves, level=self.level)
        return self


# ---------------------------------------------------------------------------
# 名前のある手法（Phase 3・§22.1）
# ---------------------------------------------------------------------------

#: 別名の上限（``library_entries.aliases`` に入れる。body には入れない）。
ALIASES_MAX_ITEMS = 5
ALIAS_MAX = 60
#: 比較の相手の上限と、1 行の上限の字数（``contrast_line`` と同じ）。
COMPARE_WITH_MAX_ITEMS = 3
COMPARE_LINE_MAX = TEXT_LIMITS["contrast_line"]


class NamedPicture(Picture):
    """名前のある手法の絵（族・型と違い、対象を選ぶ絵の型も使ってよい — 名前のある手法は分野の語を持てる）。"""

    @model_validator(mode="after")
    def _validate_with_visual_explainer(self) -> "NamedPicture":  # type: ignore[override]
        from core.visual_explainer import schema as ve

        if not ve.is_picture_type(self.plate_type):
            raise ValueError(f"絵の型ではない: {self.plate_type}")
        spec = ve.normalize_spec(self.plate_type, self.spec)
        ve.validate_spec(self.plate_type, spec)
        self.spec = spec
        return self


class NamedCardFields(CardFields):
    picture: NamedPicture | None = None  # type: ignore[assignment]


class CompareWith(BaseModel):
    """比較の相手（カードのキーと、任意の 1 行）。"""

    model_config = ConfigDict(extra="forbid")

    key: str
    line: str = ""

    @model_validator(mode="after")
    def _check(self) -> "CompareWith":
        if vocab.parse_card_key(self.key) is None:
            raise ValueError(f"compare_with の key の形が違います: {self.key}")
        self.line = _check_text(self.line, field="compare_with.line", limit=COMPARE_LINE_MAX, required=False)
        return self


class NamedMethodCardBody(BaseModel):
    """名前のある手法の ``library_entries.body.method_card`` の形（§22.1）。

    親は同じ族の型（``kind:{族}.{型}``）。型を置かない族（構成・診断など）と、どの型にも入らない手法は
    族のカード（``family:{族}``）を親にする（§22.9 実装記録 — 同梱の原案 4 枚がこの形）。
    ``origin`` は AI の原案だけが持つ（``ai_draft``。同梱の原案は持たない）。
    """

    model_config = ConfigDict(extra="forbid")

    key: str
    level: str
    family: str
    parent: str
    card: NamedCardFields
    glossary: list[GlossaryItem] = Field(default_factory=list)
    requires: list[str] = Field(default_factory=list)
    compare_with: list[CompareWith] = Field(default_factory=list)
    origin: str | None = None
    #: 手放すものの型・仕える攻略の型（攻略の型のライブラリ §6。無い ``serves`` は親の型から読み時に引き継ぐ）。
    concession: str | None = None
    serves: list[str] | None = None
    intent: Intent | None = None

    @model_validator(mode="after")
    def _check(self) -> "NamedMethodCardBody":
        from core.theory_modules.schema import ICON_FAMILIES

        families = {fam for fam, _verb in ICON_FAMILIES}
        parsed = vocab.parse_card_key(self.key)
        if parsed is None or parsed[0] != vocab.LEVEL_NAMED or self.level != vocab.LEVEL_NAMED:
            raise ValueError(f"key と level が合いません: {self.key}")
        if self.family not in families:
            raise ValueError(f"family が語彙に無い: {self.family}")
        if not named_parent_is_valid(self.parent, self.family):
            raise ValueError(f"parent は同じ族の型か族のカードにしてください: {self.parent}")
        if self.origin is not None and self.origin not in ORIGINS:
            raise ValueError(f"origin が語彙に無い: {self.origin}")
        if len(self.glossary) > GLOSSARY_MAX_ITEMS:
            raise ValueError("glossary は 3 つまでです")
        if len(self.requires) > REQUIRES_MAX_ITEMS:
            raise ValueError("requires が多すぎます")
        if len(self.compare_with) > COMPARE_WITH_MAX_ITEMS:
            raise ValueError("compare_with が多すぎます")
        if any(item.key == self.key for item in self.compare_with):
            raise ValueError("compare_with に自分自身があります")
        self.requires = [
            _check_text(item, field="requires", limit=REQUIRES_ITEM_MAX) for item in self.requires
        ]
        self.concession, self.serves = _check_attack_fields(self.concession, self.serves, level=self.level)
        return self


def named_parent_is_valid(parent: Any, family: Any) -> bool:
    """名前のある手法の親が「同じ族の型」か「同じ族のカード」か。"""
    parsed = vocab.parse_card_key(parent)
    fam = str(family or "").strip()
    if parsed is None:
        return False
    level, rest = parsed
    if level == vocab.LEVEL_KIND:
        row = vocab.kind_row(rest)
        return row is not None and row[1] == fam
    if level == vocab.LEVEL_FAMILY:
        return rest == fam
    return False


def validate_aliases(aliases: Any) -> list[str]:
    """別名の検査（5 つまで・空白と重複は落とす・長すぎる・内部 ID の形は ``ValueError``）。"""
    out: list[str] = []
    for raw in aliases if isinstance(aliases, list) else []:
        text = _check_text(str(raw or ""), field="aliases", limit=ALIAS_MAX, required=False)
        if text and text not in out:
            out.append(text)
    if len(out) > ALIASES_MAX_ITEMS:
        raise ValueError("aliases は 5 つまでです")
    return out


def validate_card_name(level: str, name: str) -> str:
    """カードの見出し（``library_entries.name``）の検査。"""
    limit = NAME_MAX.get(level)
    if limit is None:
        raise ValueError(f"level が不正: {level}")
    return _check_text(name, field="name", limit=limit)


def validate_method_card_body(body: Any) -> dict:
    """``body.method_card`` を検査して正規化した dict を返す（例外は ``ValueError``）。

    段が ``named`` なら名前のある手法の形（§22.1）、それ以外は族・型の形（§20.1）で検査する。
    """
    level = str((body or {}).get("level") or "") if isinstance(body, dict) else ""
    model_cls = NamedMethodCardBody if level == vocab.LEVEL_NAMED else MethodCardBody
    model = model_cls.model_validate(body)
    return model.model_dump(mode="json", by_alias=True, exclude_none=True)


# ---------------------------------------------------------------------------
# 出所ラベル・事実文（固定文）
# ---------------------------------------------------------------------------

#: ``library_entries.review_status`` → 出所ラベル（MC5）。同梱カードは候補で入るので未確認と示す。
STATUS_LABEL_CANDIDATE = "同梱予定の原案（未確認）"
STATUS_LABEL_CONFIRMED = "教員が確認"
STATUS_LABELS: dict[str, str] = {
    "candidate": STATUS_LABEL_CANDIDATE,
    "confirmed": STATUS_LABEL_CONFIRMED,
}
#: AI の原案（名前のある手法・``body.method_card.origin = "ai_draft"``）の候補の出所ラベル（§22.1）。
STATUS_LABEL_AI_DRAFT = "AI の原案（未確認）"

FACT_CARD_UNAVAILABLE = "このカードはまだ取り込まれていません。"
FACT_CARD_KEY_UNKNOWN = "この種類の手法のカードはありません。"
FACT_STEP_NOT_FOUND = "この手順の解析結果が見つからないため、論文での使われ方を表示できません。"
FACT_NO_EQUATIONS = "この手順に結ばれた式の解析結果がありません。"
FACT_NO_EVIDENCE = "この手順の原文の根拠が見つかりません。"
FACT_OTHER_OPERATION = "この操作は種類を特定できていません。"

#: §6.4 の逐語根拠の上限。
STEP_EVIDENCE_MAX = 2
#: 逐語根拠 1 件の上限の字数（長い段落は先頭を出す）。
STEP_EVIDENCE_CHARS = 400


def status_label_for(review_status: Any, origin: Any = None) -> str:
    """出所ラベル。候補かつ AI の原案（``origin='ai_draft'``）は「AI の原案（未確認）」（§22.1）。"""
    status = str(review_status or "").strip()
    if status != "confirmed" and str(origin or "").strip() == ORIGIN_AI_DRAFT:
        return STATUS_LABEL_AI_DRAFT
    return STATUS_LABELS.get(status, STATUS_LABEL_CANDIDATE)


# ---------------------------------------------------------------------------
# 名前のある手法の結び付け（Phase 3・§22.2 / §22.4）
# ---------------------------------------------------------------------------

#: 結び付け（同一性リンク）の状態のラベル（MC5）。
LINK_STATUS_LABEL_CANDIDATE = "名前の結び付け（未確認）"
LINK_STATUS_LABEL_CONFIRMED = "教員が確定"
LINK_STATUS_LABELS: dict[str, str] = {
    "candidate": LINK_STATUS_LABEL_CANDIDATE,
    "confirmed": LINK_STATUS_LABEL_CONFIRMED,
}
#: 結び付けの出所（``mapping_justification``）のラベル。
LINK_ORIGIN_LABELS: dict[str, str] = {
    "manual_curation": "教員が結んだ",
    "llm_candidate": "AI の原案",
}

FACT_NAMED_LINK_CANDIDATE = "この名前の結び付けは AI の原案で、まだ確認されていません。"
FACT_NAMES_DRAFT_EXISTING = "この手順を既存の名前のある手法に結ぶ候補を作りました。確定するまで学生には出ません。"
FACT_NAMES_DRAFT_NEW = "名前のある手法のカードの原案と、この手順への結び付けの候補を作りました。確定するまで学生には出ません。"
FACT_NAMES_DRAFT_NONE = "この手順は名前のある手法ではない、と AI は読みました。何も保存していません。"
FACT_NAMES_ALREADY_LINKED = "この手順にはすでに名前のある手法が結ばれています（候補か確定）。AI は呼んでいません。"
FACT_NAMES_LINK_DISMISSED = "この手順とこの手法の組は以前に見送られています。作り直していません。"
FACT_NAMES_LLM_FAILED = "名前のある手法の原案の作成に失敗しました。何も保存していません。時間をおいて再度お試しください。"
FACT_NAMES_DROPPED = "AI の出力が検査を通らなかったため、何も保存していません。"
FACT_NAMES_SAVE_FAILED = "原案の保存に失敗しました。何も保存していません。"
FACT_NAMES_FIELDS_DROPPED = "原案の一部の欄が検査を通らなかったため、空にして保存しました。"
FACT_NAMES_ENTRY_DISMISSED = "同じ名前の手法のカードは以前に見送られています。作り直していません。"
FACT_NAMES_STEP_NOT_TARGET = "この手順は名前のある手法の原案の対象ではありません（入力と出力の式を両方持つ式の手順だけが対象です）。"
FACT_NAMED_NO_APPEARANCES = "この手法が確定して結ばれている論文はまだありません。"

#: 名前のある手法の原案の材料の上限（その族の一覧）。
NAMED_CATALOG_MAX = 80


# ---------------------------------------------------------------------------
# 型の読み取り（Phase 2・§21・migration 105 ``method_step_kinds``）
# ---------------------------------------------------------------------------

#: 読み取りの状態（DDL の CHECK と一致させる — テストで固定）。
READING_CANDIDATE = "candidate"
READING_CONFIRMED = "confirmed"
READING_DISMISSED = "dismissed"
READING_SUPERSEDED = "superseded"
READING_STATUSES: tuple[str, ...] = (
    READING_CANDIDATE, READING_CONFIRMED, READING_DISMISSED, READING_SUPERSEDED,
)
#: 生きている行（手順 1 つにつき 1 つ・部分一意索引）。
READING_LIVE_STATUSES: tuple[str, ...] = (READING_CANDIDATE, READING_CONFIRMED)
#: 行のある手順は再提案しない（候補・確定・見送り。superseded は教員の付け替えの旧行）。
READING_BLOCKING_STATUSES: tuple[str, ...] = (READING_CANDIDATE, READING_CONFIRMED, READING_DISMISSED)

READING_ORIGIN_AI = "ai"
READING_ORIGIN_TEACHER = "teacher"
READING_ORIGINS: tuple[str, ...] = (READING_ORIGIN_AI, READING_ORIGIN_TEACHER)

#: PATCH の操作。
READING_ACTION_APPROVE = "approve"
READING_ACTION_DISMISS = "dismiss"
READING_ACTIONS: tuple[str, ...] = (READING_ACTION_APPROVE, READING_ACTION_DISMISS)

#: 型を決めなかった（族の読み直しだけ）を表す AI の出力の語。保存では ``kind_key=""``。
KIND_UNSPECIFIED = "unspecified"

#: 読み取りの出所・状態のラベル（MC5。未確認を確定に見せない）。
READING_STATUS_LABEL_CANDIDATE = "AI の読み取り（未確認）"
READING_STATUS_LABEL_CONFIRMED = "教員が確定"
READING_STATUS_LABELS: dict[str, str] = {
    READING_CANDIDATE: READING_STATUS_LABEL_CANDIDATE,
    READING_CONFIRMED: READING_STATUS_LABEL_CONFIRMED,
}
READING_ORIGIN_LABELS: dict[str, str] = {
    READING_ORIGIN_AI: "AI の読み取り",
    READING_ORIGIN_TEACHER: "教員が選んだ型",
}

#: 読み取りの事実文（画面にそのまま出す。件数を書かない = MC7）。
FACT_KINDS_SAVED = "手順の型の読み取りを保存しました。確定するまで構成図の族は変わりません。"
FACT_KINDS_NOTHING_NEW = "新しく保存した読み取りはありません。"
FACT_KINDS_NO_TARGET = "型を読み取る対象の手順がありません（語だけで型が決まる手順と、読み取り済みの手順は対象にしません）。"
FACT_KINDS_LLM_FAILED = "型の読み取りに失敗しました。何も保存していません。時間をおいて再度お試しください。"
FACT_KINDS_SAVE_FAILED = "読み取りの保存に失敗しました。何も保存していません。"
FACT_KINDS_ALL_DROPPED = "読み取りの結果がすべて検査で落ちたため、何も保存していません。"
FACT_KINDS_TRUNCATED = "手順が多いため、一部の手順は今回読み取っていません。もう一度実行すると続きを読み取ります。"
FACT_KINDS_UNSPECIFIED = "一部の手順は型を決められませんでした。族のカードへ送ります。"
FACT_READING_CANDIDATE = "この型は AI の読み取りで、まだ確認されていません。"
#: ``{label}`` = 解析が付けた族の日本語名。
FACT_READING_FAMILY_DIFFERS = "解析ではこの手順を「{label}」の操作として扱っています。"

#: 1 コールに入れる手順の束の大きさと、1 操作のコールの上限（§21.3）。
KIND_BUNDLE_SIZE = 20
KIND_MAX_CALLS_PER_OPERATION = 4
#: 材料の上限（1 手順あたり）。
KIND_EVIDENCE_MAX = 3
KIND_EVIDENCE_CHARS = 400
KIND_SUMMARY_CHARS = 400
KIND_ASSUMPTIONS_MAX = 3
KIND_LATEX_CHARS = 300
#: 逐語の根拠の最短の字数（空白を詰めた後）。
KIND_QUOTE_MIN_CHARS = 4

#: 取りこぼしの理由コード（``coverage_report`` の ``reasons``）。
KIND_REASON_CALL_LIMIT = "operation_call_limit"
KIND_REASON_VALIDATION = "validation_dropped"
KIND_REASON_UNSPECIFIED = "kind_unspecified"
KIND_REASON_NOT_RETURNED = "not_returned"


def reading_status_label(status: Any) -> str:
    return READING_STATUS_LABELS.get(str(status or "").strip(), READING_STATUS_LABEL_CANDIDATE)


def reading_origin_label(origin: Any) -> str:
    return READING_ORIGIN_LABELS.get(str(origin or "").strip(), READING_ORIGIN_LABELS[READING_ORIGIN_AI])


__all__ = [
    "SERVES_MAX_ITEMS",
    "ALIASES_MAX_ITEMS",
    "COMPARE_WITH_MAX_ITEMS",
    "LINK_ORIGIN_LABELS",
    "LINK_STATUS_LABELS",
    "NamedMethodCardBody",
    "STATUS_LABEL_AI_DRAFT",
    "named_parent_is_valid",
    "validate_aliases",
    "FACT_KINDS_ALL_DROPPED",
    "FACT_KINDS_LLM_FAILED",
    "FACT_KINDS_NOTHING_NEW",
    "FACT_KINDS_NO_TARGET",
    "FACT_KINDS_SAVED",
    "FACT_KINDS_SAVE_FAILED",
    "FACT_KINDS_TRUNCATED",
    "FACT_KINDS_UNSPECIFIED",
    "FACT_READING_CANDIDATE",
    "FACT_READING_FAMILY_DIFFERS",
    "KIND_BUNDLE_SIZE",
    "KIND_MAX_CALLS_PER_OPERATION",
    "KIND_UNSPECIFIED",
    "READING_ACTIONS",
    "READING_LIVE_STATUSES",
    "READING_ORIGINS",
    "READING_STATUSES",
    "reading_origin_label",
    "reading_status_label",
    "CardFields",
    "FACT_CARD_KEY_UNKNOWN",
    "FACT_CARD_UNAVAILABLE",
    "FACT_NO_EQUATIONS",
    "FACT_NO_EVIDENCE",
    "FACT_OTHER_OPERATION",
    "FACT_STEP_NOT_FOUND",
    "GLOSSARY_GLOSS_MAX",
    "GLOSSARY_MAX_ITEMS",
    "GLOSSARY_TERM_MAX",
    "MethodCardBody",
    "NAME_MAX",
    "ORIGINS",
    "SKETCH_TYPES",
    "STATUS_LABELS",
    "STEP_EVIDENCE_MAX",
    "TEXT_LIMITS",
    "status_label_for",
    "validate_card_name",
    "validate_method_card_body",
]
