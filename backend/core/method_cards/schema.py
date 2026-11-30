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
#: 下絵の文字の欄（数式を含むときは長めを許す）。
SKETCH_LABEL_MAX = 18
SKETCH_LABEL_MATH_MAX = 40
REQUIRES_MAX_ITEMS = 5
REQUIRES_ITEM_MAX = 30

#: カードの出所（``card.origin``）。§6.1。
ORIGIN_BUNDLED = "bundled"
ORIGIN_TEACHER = "teacher"
ORIGIN_AI_DRAFT = "ai_draft"
ORIGINS: tuple[str, ...] = (ORIGIN_BUNDLED, ORIGIN_TEACHER, ORIGIN_AI_DRAFT)

#: 下絵の閉じた型（見本の ``sketch_contract.json`` の型名と一致させる — テストで固定）。
#: 欄と選択肢の契約・描画は第 2 波（``method-card-sketch.js``）。ここでは型名だけを閉じる。
SKETCH_TYPES: frozenset[str] = frozenset({
    "absorb_coeff", "approx_window", "area_integral", "cancel_pair", "combine_blocks",
    "compare_bars", "curve_root", "fix_knob", "grid_march", "intersect_lines",
    "interval_domain", "ladder_orders", "limit_arrow", "points_fit", "points_mean",
    "principle_branch", "relabel_axes", "replace_shape", "ruler_rescale", "sieve_conditions",
    "slot_insert", "split_parts", "steps_chain", "stretch_circle", "sum_two_curves",
    "tangent_slope", "terms_drop", "transform_pair", "two_forms", "two_views",
})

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
    """カード用の下絵（閉じた型 + 短い文字の欄 + 選択肢）。"""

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
        return self


def validate_card_name(level: str, name: str) -> str:
    """カードの見出し（``library_entries.name``）の検査。"""
    limit = NAME_MAX.get(level)
    if limit is None:
        raise ValueError(f"level が不正: {level}")
    return _check_text(name, field="name", limit=limit)


def validate_method_card_body(body: Any) -> dict:
    """``body.method_card`` を検査して正規化した dict を返す（例外は ``ValueError``）。"""
    model = MethodCardBody.model_validate(body)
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


def status_label_for(review_status: Any) -> str:
    return STATUS_LABELS.get(str(review_status or "").strip(), STATUS_LABEL_CANDIDATE)


__all__ = [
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
