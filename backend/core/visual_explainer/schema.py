"""論文の図解（Paper Visual Explainer, PV層）— 語彙・上限・図の仕様のスキーマの正本。

設計: ``docs/features/paper_visual_explainer_design.md``（PV1〜PV10・§4 図の型・§8 保存）。

このモジュールは FastAPI / sqlalchemy / LLM を import しない（pydantic と標準ライブラリだけ）。
ここで定義するモデルは、LLM の構造化出力のスキーマと、保存形（``element_explanations.evidence``
の ``spec``）の検証の両方に使う。未知キーは禁止（``extra="forbid"``）。

**文字の欄**は「文 + ``$…$`` の数式」を許す ``str``。レンダラ（``frontend/public/js/paper-plates.js``）は
文を ``textContent``、``$…$`` の中を KaTeX で描く（PV3: AI に SVG・HTML を書かせない）。
``latex`` という名前の欄だけは ``$`` で囲まない LaTeX そのもの。

保存形（``element_explanations`` の 1 行 = 図 1 枚。``element_type='document'`` / ``element_id`` =
document の ID / ``kind='contextual'`` / ``role='visual_plate'``）:

- ``body`` 列 = 説明文（caption）
- ``evidence`` 列（dict）のキー:

  - ``plate_type``: :data:`PLATE_TYPES` の 1 語
  - ``order``: 並びの順（0 始まりの int。``section`` の順 stage → term → question → mechanism →
    result → limits → summary で安定ソートして振り直す）
  - ``title``: 図の題（主張文・:data:`TITLE_MAX_CHARS` 字以内）
  - ``spec``: 型ごとの仕様（:func:`validate_spec` を通した dict）
  - ``narration``: 読み上げ原稿（聞き手向けの平文・:data:`NARRATION_MAX_CHARS` 字以内。空 = 原稿なし）
  - ``section``: 構成の中の役割（:data:`PLATE_SECTIONS` の 1 語。v1 の行は欠落）
  - ``general_note``: 論文に書かれていない一般的な説明（:data:`GENERAL_NOTE_MAX_CHARS` 字以内・空可）
  - ``overlay``: 絵に重ねる札（:class:`PlateOverlay` の dict。v3 以前の行は欠落 = none）
  - ``sources``: :class:`PlateSource` の dict の列（:data:`SOURCES_MAX_PER_PLATE` 件まで）
  - ``notes``: 図に添える注記（str の列）
  - ``flags``: ``{reconstructed: bool, counts_need_check: bool, verification_ran: bool}``
    （復元由来の式に拠る / 数え上げを原文で確かめてほしい / 独立照合が行われた）
  - ``review_findings``: :class:`ReviewFinding` の dict の列（独立照合の指摘・候補。図には反映しない）
  - ``source_fingerprint``: 素材の指紋（鮮度の判定用・表示しない）
  - ``language``: 生成言語（``ja`` / ``en``）

DTO では仕様を 1 つのキー :data:`SPEC_KEY`（``plate_spec``）にまとめる。このキーは
``core/display_projection.py::VERBATIM_KEYS`` に入っており、学習者向けの射影が LaTeX の添字
（``x_{step_1}``）や論文の数値を書き換えない。その代わり、同じ語彙の検査を保存の前に 1 回通す
（validator V8）。仕様のキー名に射影の禁止キーを使わないことは
``backend/tests/test_visual_explainer_schema.py`` が固定する。
"""

from __future__ import annotations

import re
import types
from typing import Any, Literal, Union, get_args, get_origin

from pydantic import BaseModel, ConfigDict, Field, create_model, model_validator, field_validator

from core.display_projection import FORBIDDEN_KEYS_LEARNER, FORBIDDEN_KEYS_TEACHER

# ---------------------------------------------------------------------------
# 語彙
# ---------------------------------------------------------------------------

PLATE_TYPE_GLANCE = "glance"
PLATE_TYPE_CHAIN = "chain"
PLATE_TYPE_LANES = "lanes"
PLATE_TYPE_COMPARISON = "comparison"
PLATE_TYPE_RANGE = "range"
PLATE_TYPE_PREMISES = "premises"
#: 図の型の語彙 :data:`PLATE_TYPES`（文の箱の 6 型 + 絵の型の 32 種）は仕様モデルの後で定義する。

#: 役割（色と結び付く唯一の語彙。分野の語を入れない）。日本語ラベルの正本は
#: ``core/label_vocab.py::PLATE_ROLE_LABELS``。
PLATE_ROLES: tuple[str, ...] = ("target", "nuisance", "observable", "neutral")

#: 独立照合の指摘の種類（§7.3）。日本語ラベルの正本は
#: ``core/label_vocab.py::PLATE_FINDING_KIND_LABELS``。
#: ``general_error`` = 一般的な説明（``general_note``）の誤り・論文の使い方との食い違い・論文に無い話題。
#: ``clarity`` = 伝わり方の注文（2026-11-22 に追加）。論文との食い違いではないので、学習者への表示の可否には使わない
#: （``projection.project_plates_for_learner``・:data:`DISPLAY_BLOCKING_FINDING_KINDS`）。
FINDING_KINDS: tuple[str, ...] = ("error", "overstatement", "unsupported", "omission", "general_error", "clarity")
#: 論文との食い違いを言う種類（1 つでも付いた候補は学習者に出さない — PV-O1）。
DISPLAY_BLOCKING_FINDING_KINDS: tuple[str, ...] = ("error", "overstatement", "unsupported", "omission", "general_error")

#: DTO で図の仕様を載せるキー（``display_projection.VERBATIM_KEYS`` の 1 語）。
SPEC_KEY = "plate_spec"

#: element_explanations の role（正本は ``core/element_explanations.py::ROLE_VISUAL_PLATE``）。
ROLE = "visual_plate"

# ---------------------------------------------------------------------------
# 上限（コード定数。env で緩めない。枚数の上限だけは config の
# ``visual_explainer_max_plates`` が運用値）
# ---------------------------------------------------------------------------

TITLE_MAX_CHARS = 40
#: 特有の概念の図（自由描画）の題。題は論文の概念の名前で、原語と式を含むので主張文の題より長い（IK-1465）。
CONCEPT_TITLE_MAX_CHARS = 80
GLANCE_FIELD_MAX_CHARS = 120
CAPTION_MAX_CHARS = 400
NARRATION_MAX_CHARS = 600
#: 短い欄（タグ・名前・セルの見出し・操作名・条件の見出しなど）。
SHORT_TEXT_MAX_CHARS = 40
#: 一行の欄（節点の一行・注記・条件の本文・読み取り値・前提の一行など）。
LINE_TEXT_MAX_CHARS = 160
#: 前置きの文（premises の lede）。
LEDE_MAX_CHARS = 400
CHAIN_NODES_MIN, CHAIN_NODES_MAX = 3, 6
LANES_MIN, LANES_MAX = 1, 3
PREMISES_MIN, PREMISES_MAX = 2, 6
SOURCES_MAX_PER_PLATE = 4
RANGE_AXES_MIN, RANGE_AXES_MAX = 1, 2
#: 既定の枚数上限（運用値の正本は ``core/config.py::visual_explainer_max_plates``）。
DEFAULT_MAX_PLATES = 9

# ---------------------------------------------------------------------------
# 型
# ---------------------------------------------------------------------------

PlateType = Literal[
    "glance",
    "chain",
    "lanes",
    "comparison",
    "range",
    "premises",
    "scene",
    "peaks",
    "plane_regions",
    "elimination",
    "scatter_pair",
    "dist_shape",
    "curve_window",
    "fraction_bars",
    "inflow",
    "rescaled_ruler",
    "mix_separate",
    "scale_layers",
    "curved_space",
    "expanding_grid",
    "structure_web",
    "sightline_distortion",
    "point_tuples",
    "nested_zoom",
    "sky_shells",
    "clump_anatomy",
    "worldlines",
    "particle_decay",
    "collision_event",
    "apparatus",
    "landscape_surface",
    "projection_shadow",
    "mesh_scales",
    "fluid_response",
    "structure_growth",
    "field_map",
    "model_knobs",
    "question_fork",
]
PlateRole = Literal["target", "nuisance", "observable", "neutral"]
FindingKind = Literal["error", "overstatement", "unsupported", "omission", "general_error", "clarity"]

_FORBID = ConfigDict(extra="forbid")


class _Model(BaseModel):
    model_config = _FORBID


# --- glance -----------------------------------------------------------------


class GlanceSpec(_Model):
    """問い・やり方・分かったこと（3 区画の文）。"""

    question: str = Field(min_length=1, max_length=GLANCE_FIELD_MAX_CHARS)
    approach: str = Field(min_length=1, max_length=GLANCE_FIELD_MAX_CHARS)
    finding: str = Field(min_length=1, max_length=GLANCE_FIELD_MAX_CHARS)


# --- chain ------------------------------------------------------------------


class ChainNode(_Model):
    role: PlateRole
    #: 節点の小見出し（「知りたい」「測れる」など）。
    tag: str = Field(max_length=SHORT_TEXT_MAX_CHARS)
    name: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    line: str = Field(max_length=LINE_TEXT_MAX_CHARS)


class ChainSpec(_Model):
    """入口から出口までの流れと、途中に挟まるもの（節点 3〜6 個）。"""

    nodes: list[ChainNode] = Field(min_length=CHAIN_NODES_MIN, max_length=CHAIN_NODES_MAX)


# --- lanes ------------------------------------------------------------------


class LaneTile(_Model):
    text: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole


class LaneCell(_Model):
    label: str = Field(max_length=SHORT_TEXT_MAX_CHARS)
    tiles: list[LaneTile] = Field(min_length=1, max_length=8)


class LaneResult(_Model):
    text: str = Field(min_length=1, max_length=LINE_TEXT_MAX_CHARS)
    note: str = Field(default="", max_length=LINE_TEXT_MAX_CHARS)


class Lane(_Model):
    name: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    note: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    cells: list[LaneCell] = Field(min_length=1, max_length=6)
    #: セル間の操作名。長さ = ``len(cells) - 1``。
    steps: list[str] = Field(default_factory=list)
    result: LaneResult

    @model_validator(mode="after")
    def _steps_between_cells(self) -> "Lane":
        if len(self.steps) != len(self.cells) - 1:
            raise ValueError("steps must have len(cells) - 1 items")
        for step in self.steps:
            if not isinstance(step, str) or not step.strip() or len(step) > SHORT_TEXT_MAX_CHARS:
                raise ValueError("each step must be a short non-empty text")
        return self


class TallyTerm(_Model):
    #: 数え上げの数（論文の数を文字のまま。「8」）。
    amount: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    unit: str = Field(max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole


class Tally(_Model):
    terms: list[TallyTerm] = Field(min_length=2, max_length=6)
    #: 項のあいだの演算子（「−」「＝」）。長さ = ``len(terms) - 1``。
    operators: list[str]

    @model_validator(mode="after")
    def _operators_between_terms(self) -> "Tally":
        if len(self.operators) != len(self.terms) - 1:
            raise ValueError("operators must have len(terms) - 1 items")
        return self


class Formula(_Model):
    label: str = Field(max_length=SHORT_TEXT_MAX_CHARS)
    #: ``$`` で囲まない LaTeX。
    latex: str = Field(min_length=1, max_length=LINE_TEXT_MAX_CHARS)
    #: その式が成り立つ条件（必須・§4）。
    conditions: str = Field(min_length=1, max_length=LINE_TEXT_MAX_CHARS)


class LanesSpec(_Model):
    """使うもの → 決まるもの → 残るもの → 得られる関係、の段取り（レーン 1〜3 本）。"""

    lanes: list[Lane] = Field(min_length=LANES_MIN, max_length=LANES_MAX)
    carry_notes: list[str] = Field(default_factory=list, max_length=LANES_MAX)
    tally: Tally | None = None
    formula: Formula | None = None

    @model_validator(mode="after")
    def _carry_notes_are_lines(self) -> "LanesSpec":
        for note in self.carry_notes:
            if not isinstance(note, str) or len(note) > LINE_TEXT_MAX_CHARS:
                raise ValueError("carry note too long")
        return self


# --- comparison -------------------------------------------------------------


class ColumnGroup(_Model):
    label: str = Field(max_length=SHORT_TEXT_MAX_CHARS)
    span: int = Field(ge=1)


class ComparisonColumn(_Model):
    #: 列見出しの量（``$`` で囲まない LaTeX）。
    latex: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    #: 鍵になる列（下線の印）。
    key: bool = False


class ComparisonCell(_Model):
    kind: Literal["fixed", "free", "text"]
    #: fixed = 決まった値 / free = 空でよい（``free_label`` で描く）/ text = 文。
    text: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


class ComparisonRow(_Model):
    name: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    note: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    cells: list[ComparisonCell]


class ComparisonSpec(_Model):
    """場合ごとに何が決まっていて何が動くか（列 = 量・行 = 場合）。"""

    column_groups: list[ColumnGroup] = Field(default_factory=list)
    columns: list[ComparisonColumn] = Field(min_length=1, max_length=12)
    rows: list[ComparisonRow] = Field(min_length=1, max_length=8)
    #: free のセルに描く語（「ずれうる」）。
    free_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    #: 鍵になる列の注記。
    key_note: str = Field(default="", max_length=LINE_TEXT_MAX_CHARS)

    @model_validator(mode="after")
    def _shape(self) -> "ComparisonSpec":
        n_cols = len(self.columns)
        for row in self.rows:
            if len(row.cells) != n_cols:
                raise ValueError("each row must have one cell per column")
        if self.column_groups and sum(g.span for g in self.column_groups) != n_cols:
            raise ValueError("column group spans must cover the columns")
        return self


# --- range ------------------------------------------------------------------


class RangeAxis(_Model):
    #: 軸の量（``$`` で囲まない LaTeX）。
    symbol: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    low: float
    high: float
    ticks: list[float] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def _ordered(self) -> "RangeAxis":
        if not self.low < self.high:
            raise ValueError("axis low must be below high")
        for t in self.ticks:
            if t < self.low or t > self.high:
                raise ValueError("tick outside the axis")
        return self


class RangeBox(_Model):
    x: list[float] = Field(min_length=2, max_length=2)
    y: list[float] | None = Field(default=None, min_length=2, max_length=2)


class RangeReference(_Model):
    x: float
    y: float | None = None
    label: str = Field(max_length=LINE_TEXT_MAX_CHARS)


class RangeExcluded(_Model):
    axis: Literal["x", "y"]
    value: float
    label: str = Field(max_length=LINE_TEXT_MAX_CHARS)


class RangeCondition(_Model):
    term: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    text: str = Field(min_length=1, max_length=LINE_TEXT_MAX_CHARS)


class RangeSpec(_Model):
    """数値の範囲（軸 1〜2 本・範囲の箱・基準点・範囲の外・読み取り値・条件（必須））。"""

    axes: list[RangeAxis] = Field(min_length=RANGE_AXES_MIN, max_length=RANGE_AXES_MAX)
    box: RangeBox
    box_label: str = Field(default="", max_length=LINE_TEXT_MAX_CHARS)
    reference: RangeReference | None = None
    excluded: list[RangeExcluded] = Field(default_factory=list, max_length=4)
    readout: list[str] = Field(default_factory=list, max_length=4)
    #: その範囲が成り立つ条件（1 件以上必須・§4）。
    conditions: list[RangeCondition] = Field(min_length=1, max_length=6)
    #: 形についての注記（箱は両端だけを描いている、など）。
    shape_note: str = Field(default="", max_length=LINE_TEXT_MAX_CHARS)

    @model_validator(mode="after")
    def _consistent(self) -> "RangeSpec":
        two_axes = len(self.axes) == 2
        if two_axes != (self.box.y is not None):
            raise ValueError("box.y must be given exactly when there are two axes")
        if self.box.x[0] > self.box.x[1] or (self.box.y and self.box.y[0] > self.box.y[1]):
            raise ValueError("box bounds must be ordered")
        if self.reference is not None and two_axes != (self.reference.y is not None):
            raise ValueError("reference.y must be given exactly when there are two axes")
        for item in self.excluded:
            if item.axis == "y" and not two_axes:
                raise ValueError("excluded on y needs two axes")
        for line in self.readout:
            if not isinstance(line, str) or len(line) > LINE_TEXT_MAX_CHARS:
                raise ValueError("readout line too long")
        return self


# --- premises ---------------------------------------------------------------


class PremiseItem(_Model):
    title: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    line: str = Field(min_length=1, max_length=LINE_TEXT_MAX_CHARS)


class PremisesSpec(_Model):
    """結果が拠っている仮定（項目 2〜6 個と前置きの文）。"""

    lede: str = Field(default="", max_length=LEDE_MAX_CHARS)
    items: list[PremiseItem] = Field(min_length=PREMISES_MIN, max_length=PREMISES_MAX)


# ---------------------------------------------------------------------------
# 絵の型（v2・12 種）— 量を形（長さ・面積・太さ・位置）で描く模式図
# ---------------------------------------------------------------------------
#
# 各モデルの docstring の 1 行目は「何を伝える型か」で、生成プロンプトの型の一覧はここから機械的に
# 並べる（``prompt.picture_type_catalog``。二重に書かない）。語彙は分野に依らない形の語だけ。
# 軸に数値の目盛りは描かない（数値は ``fraction_bars`` の ``value`` だけで、素材の値）。


def _check_short_texts(values: list[str], *, max_chars: int = SHORT_TEXT_MAX_CHARS) -> None:
    for text in values:
        if not isinstance(text, str) or not text.strip() or len(text) > max_chars:
            raise ValueError("each item must be a non-empty text within the limit")


#: scene のアイコンの語と、それが表すもの（分野の語を入れない）。プロンプトは ``SceneItem.icon`` の
#: description から機械的に拾う（二重に書かない）。renderer の絵と同じ語彙。
SCENE_ICON_MEANINGS: dict[str, str] = {
    "instrument": "測る道具・装置",
    "sample": "測る対象・試料",
    "map": "位置を並べた地図・配置",
    "histogram": "数の分布・度数",
    "number": "まとめた 1 つの数",
    "model": "理論・模型",
    "simulation": "計算機の上の再現",
    "question": "問い・まだ分からないこと",
    "cluster": "集まり・塊",
    "curve": "曲線・量どうしの関係",
    "table": "数の表・データ",
    "balance": "比べる・つり合い",
}
SceneIcon = Literal[
    "instrument", "sample", "map", "histogram", "number", "model", "simulation", "question",
    "cluster", "curve", "table", "balance",
]


class SceneItem(_Model):
    icon: SceneIcon = Field(
        description="内容に合う絵を選ぶ。" + " / ".join(f"{k} = {v}" for k, v in SCENE_ICON_MEANINGS.items())
    )
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    line: str = Field(default="", max_length=LINE_TEXT_MAX_CHARS)


class SceneSpec(_Model):
    """何を観測し、何を数にするかの舞台（観測の対象から数になるまでを左から右へ 3〜5 個の絵でつなぐ）。"""

    items: list[SceneItem] = Field(min_length=3, max_length=5)


#: peaks の山の、基準（reference_label の線、無ければ baseline の山か 1 つ目の山）に対する関係（12 周目）。
#: unrelated 以外なら描画が relation から位置と幅を決め、:func:`normalize_spec` が position / width を矛盾しない値に直す。
PEAK_RELATIONS: tuple[str, ...] = (
    "baseline", "agrees", "shifted_higher", "shifted_lower", "narrower", "slightly_narrower", "wider", "unrelated",
)
#: plane_regions の領域の、基準の領域に対する関係。
REGION_RELATIONS: tuple[str, ...] = ("baseline", "agrees", "shifted", "smaller", "slightly_smaller", "larger", "unrelated")


class PeakShape(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole
    width: Literal["narrow", "medium", "wide"]
    height: Literal["low", "medium", "high"]
    position: Literal["left", "center", "right"]
    #: 基準に対する関係（絵と言葉を同じ欄から作る）。baseline = 比べる基準の山 / agrees = 基準と重なる /
    #: shifted_higher・shifted_lower = 軸の大きい側・小さい側へずれる / narrower = 同じ位置で幅がはっきり狭い /
    #: slightly_narrower = 幅がわずかに狭い / wider = 幅が広い / unrelated = position・width をそのまま使う。
    relation: Literal[
        "baseline", "agrees", "shifted_higher", "shifted_lower", "narrower", "slightly_narrower", "wider", "unrelated"
    ] = "unrelated"


class PeaksSpec(_Model):
    """分布の山を 1〜3 個並べ、位置・幅・高さ（と面積）の違いを比べる。"""

    axis_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    peaks: list[PeakShape] = Field(min_length=1, max_length=3)
    #: 山ごとの面積を相対の長さの棒で添える。
    area_bars: bool = False
    area_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    #: 比べる基準の値の縦線の名前（空 = 縦線なし）。
    reference_label: str = Field(
        default="", max_length=SHORT_TEXT_MAX_CHARS, description="比べる基準の値（入力した値など）の縦線。空なら描かない"
    )
    reference_position: Literal["left", "center", "right"] = "center"


class PlaneRegion(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole
    kind: Literal["ellipse", "band"]
    tilt: Literal["up", "down", "flat"]
    place: Literal["center", "upper_right", "lower_right", "upper_left", "lower_left"]
    size: Literal["small", "medium", "large"]
    style: Literal["solid", "dashed"]
    #: 基準の領域に対する関係（baseline / agrees = 同じ場所で重なる / shifted = 別の場所へずれる /
    #: smaller = はっきり小さい / slightly_smaller = わずかに小さい / larger = 大きい / unrelated = 欄をそのまま使う）。
    relation: Literal["baseline", "agrees", "shifted", "smaller", "slightly_smaller", "larger", "unrelated"] = "unrelated"


class PlaneRegionsSpec(_Model):
    """2 つの量の平面で、許される領域どうしの重なり・ずれ・交わりを見せる。"""

    x_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    y_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    regions: list[PlaneRegion] = Field(min_length=1, max_length=3)
    #: 平面の中央に置く印の名前（空 = 印なし）。
    marker_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    overlap_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


class EliminationToken(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole
    fate: Literal["kept", "eliminated"]


class EliminationSpec(_Model):
    """分からない量が式の組み合わせで消え、関係だけが残る様子（消える量は取り消し線・残る量は太枠）。"""

    tokens: list[EliminationToken] = Field(min_length=2, max_length=6)
    steps: list[str] = Field(min_length=1, max_length=3)
    result_label: str = Field(min_length=1, max_length=LINE_TEXT_MAX_CHARS)

    @model_validator(mode="after")
    def _kept_and_steps(self) -> "EliminationSpec":
        if not any(t.fate == "kept" for t in self.tokens):
            raise ValueError("at least one token must be kept")
        _check_short_texts(self.steps)
        return self


class ScatterField(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    texture: Literal["smooth", "clumpy"]


class ScatterSample(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    sampling: Literal["proportional", "amplified", "threshold"]


class ScatterPairSpec(_Model):
    """なめらかな場（左）と、そこから選ばれて見える点（右）を 2 枚並べる。"""

    left: ScatterField
    right: ScatterSample
    link_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


class DistShape(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole
    skew: Literal["none", "right", "left"]
    tail: Literal["normal", "heavy", "light"]


class DistShapeSpec(_Model):
    """分布の形（左右の非対称・裾の重さ）を、左右対称の基準と比べて見せる。"""

    axis_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    shapes: list[DistShape] = Field(min_length=1, max_length=2)
    #: 左右対称の基準の山を点線で重ねる。
    reference: bool = False
    reference_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


class CurveFeature(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole
    part: Literal["shape", "position", "amplitude"]


class CurveWindowSpec(_Model):
    """曲線のどの性質（形・位置・高さ）を読むかを、曲線の上に印で示す。"""

    x_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    y_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    curve: Literal["peak", "decline", "wiggles"]
    features: list[CurveFeature] = Field(min_length=1, max_length=3)
    #: 形だけ変えた曲線を点線で重ねる（shape_changed）。
    variant: Literal["none", "shape_changed"] = "none"
    variant_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    readout_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


#: fraction_bars の value_text の上限（数値の表記だけ。説明は label か conditions へ — pv_eval8）。
FRACTION_VALUE_TEXT_MAX_CHARS = 12


class FractionBar(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    #: 割合（0〜100）。素材に書かれた値だけ。
    value: float = Field(ge=0, le=100)
    #: 素材の表記そのまま（「85%」）。12 字を超えたら :func:`normalize_spec` が先頭の数値表記だけにする。
    value_text: str = Field(min_length=1, max_length=FRACTION_VALUE_TEXT_MAX_CHARS)
    role: PlateRole


class FractionBarsSpec(_Model):
    """それぞれ別の量の割合を、棒ごとに 0〜100% の長さで並べる（積み上げない）。"""

    bars: list[FractionBar] = Field(min_length=1, max_length=5)
    #: その割合が成り立つ条件（1 件以上必須）。
    conditions: list[str] = Field(min_length=1, max_length=4)

    @model_validator(mode="after")
    def _conditions_are_lines(self) -> "FractionBarsSpec":
        _check_short_texts(self.conditions, max_chars=LINE_TEXT_MAX_CHARS)
        return self


class InflowPanel(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    pattern: Literal["isotropic", "one_direction", "along_line"]
    strength: Literal["weak", "strong"]
    center_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    effect_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


class InflowSpec(_Model):
    """中心へ流れ込む量と向きの偏りを、矢印の太さと向きで見せる（1〜2 枚を並べて比べる）。"""

    panels: list[InflowPanel] = Field(min_length=1, max_length=2)


class Ruler(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole
    state: Literal["fixed", "varies"]


class RescaledRulerSpec(_Model):
    """同じ幅を 2 つの単位で測ると、片方だけが別の量と結び付いて伸び縮みする様子。"""

    rulers: list[Ruler] = Field(min_length=2, max_length=2)
    link_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    span_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)


class MixSource(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole


class MixOutput(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole
    kind: Literal["separated", "remainder"]


class MixSeparateSpec(_Model):
    """複数の効果が 1 つの観測量に混ざり、手続で分けられる（分けた後に残るものも示す）。"""

    sources: list[MixSource] = Field(min_length=2, max_length=3)
    mixed_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    separator_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    outputs: list[MixOutput] = Field(min_length=1, max_length=3)


class ScaleLayersSpec(_Model):
    """大きなスケールのゆるやかな波と、その上に乗る小さな構造（と、小さい側が大きい側へ及ぼす影響）。"""

    large_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    small_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    small: Literal["eddies", "clumps"]
    #: 見ている窓（観測できる範囲）を枠で示す。
    window: bool = False
    window_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    effect: Literal["none", "small_to_large"] = "none"
    effect_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


# ---------------------------------------------------------------------------
# 絵の型（v3・16 種 + v4・3 種）— 対象そのものの像（空間・構造・粒子・装置）
# ---------------------------------------------------------------------------
#
# 契約: 対象の像が描ける型を、山・帯・箱の模式図より先に使う。描画は
# ``frontend/public/js/paper-plates-space.js``（A の 11 種）と ``paper-plates-matter.js``（B の 5 種）。
# 語彙は形の語だけ（分野名を入れない）。``weight`` は表示投影の禁止キーなので重さの欄は ``mass``。

Side3 = Literal["left", "center", "right"]


class CurvedBody(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole
    #: 重さ（くぼみの深さ）。``weight`` は表示投影の禁止キーなので ``mass`` と呼ぶ。
    mass: Literal["light", "heavy"]
    place: Side3


class CurvedSpaceSpec(_Model):
    """重さが空間の面をくぼませ、その上を通る道筋が曲がる様子（遠近法の格子の面。面全体の曲がりも描ける）。"""

    surface_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    #: 面の形（v4）。wells = 物体ごとのくぼみ（既定・bodies 1〜2）/ bowl = 縁が立ち上がるお椀 /
    #: saddle = 鞍の形 / expanding_sheet = 遠くほど広がる面（wells 以外は面全体の形で、bodies は 0〜2）。
    shape: Literal["wells", "bowl", "saddle", "expanding_sheet"] = "wells"
    bodies: list[CurvedBody] = Field(
        default_factory=list, max_length=2, description="省略できるのは shape が wells 以外のときだけ。wells では 1〜2 個を必ず入れる"
    )
    #: mutual_orbit = 2 つの物体が互いのまわりを回る（bodies が 2 のとき。それ以外は :func:`normalize_spec` が orbit に直す）。
    path: Literal["none", "bent_ray", "orbit", "infall", "straight", "mutual_orbit"]
    path_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    #: 左に平らな格子（道筋はまっすぐ）を並べて比べる。
    compare_flat: bool = False
    flat_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)

    @model_validator(mode="after")
    def _bodies_for_shape(self) -> "CurvedSpaceSpec":
        if self.shape == "wells" and not self.bodies:
            raise ValueError("wells needs one or two bodies")
        if self.path == "mutual_orbit" and len(self.bodies) != 2:
            raise ValueError("mutual_orbit needs two bodies")
        return self


class GridStage(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)


class ExpandingGridSpec(_Model):
    """同じ格子と点が段階ごとに引き伸ばされる様子（空間が広がる・光の波も伸びる）。"""

    stages: list[GridStage] = Field(min_length=2, max_length=3)
    objects_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    wave: bool = False
    wave_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    pace: Literal["steady", "speeding_up", "slowing"]


class StructureWebSpec(_Model):
    """立方体の箱の中の網の目の構造（節・糸・空洞）と、それを見る人の視線。"""

    node_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    filament_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    void_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    highlight: Literal["nodes", "filaments", "voids", "none"]
    observer: bool = False
    observer_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    box_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


class SightlineDistortionSpec(_Model):
    """見る人から見た奥行き方向だけ位置がずれて見える様子（左に実際の配置・右に見かけの配置）。"""

    observer_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    real_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    seen_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    #: squashed = 大きな集まりが視線方向につぶれる / stretched = 小さな塊が視線方向に伸びる。
    effect: Literal["squashed", "stretched", "both"]
    motion_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    squashed_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    stretched_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


class PointTuple(_Model):
    size: Literal[2, 3, 4]
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole
    #: v4。size 4 のときだけ意味を持つ: split_pairs = 2 個組 2 つに色分けした辺 / diagonals = 対角線を強調
    #: （size 4 でなければ :func:`normalize_spec` が plain に直す）。
    style: Literal["plain", "split_pairs", "diagonals"] = "plain"


class PointTuplesSpec(_Model):
    """空間に散らばる点のうち、2 個組・3 個組・4 個組を線で結んで見せる。"""

    points_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    tuples: list[PointTuple] = Field(min_length=1, max_length=3)
    note_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    #: v4。見る人の目と視線方向の矢印を足す。
    sightline: bool = False
    sightline_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


#: nested_zoom の段の絵の語と、それが表すもの（形の語。プロンプトは description から拾う）。
ZOOM_IMAGE_MEANINGS: dict[str, str] = {
    "web": "網の目の構造",
    "cluster": "たくさんの塊の集まり",
    "spiral": "渦を巻く円盤",
    "clump": "1 つの塊",
    "star_system": "中心のまわりを回る小さな天体の組",
    "lattice": "粒が規則正しく並んだ格子",
    "atom": "中心の核と、そのまわりの雲",
    "nucleus": "粒の詰まった核",
    "composite_particle": "中に構成要素をもつ粒子",
    "point_particle": "大きさをもたない点の粒子",
    "survey_volume": "観測で見渡す空間の範囲",
    "instrument": "装置",
}
ZoomImage = Literal[
    "web", "cluster", "spiral", "clump", "star_system", "lattice", "atom", "nucleus",
    "composite_particle", "point_particle", "survey_volume", "instrument",
]


class ZoomLevel(_Model):
    image: ZoomImage = Field(
        description="その大きさの段に合う絵を選ぶ。" + " / ".join(f"{k} = {v}" for k, v in ZOOM_IMAGE_MEANINGS.items())
    )
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)


class NestedZoomSpec(_Model):
    """大きなものから小さなものへ円の中の一部を拡大していき、いま話している大きさを示す。"""

    levels: list[ZoomLevel] = Field(min_length=3, max_length=5)
    #: いま話している段（0 始まりの levels の添字。範囲外は :func:`normalize_spec` が 0 に丸める）。
    focus: int = 0

    @model_validator(mode="after")
    def _focus_in_range(self) -> "NestedZoomSpec":
        if not 0 <= self.focus < len(self.levels):
            self.focus = 0
        return self


class SkyShell(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole


class SkyShellsSpec(_Model):
    """中心に見る人、そのまわりに距離ごとの殻（遠いほど昔）。くさび形の切り口に点の分布。"""

    observer_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    shells: list[SkyShell] = Field(min_length=1, max_length=3)
    depth_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    wedge: bool = False
    wedge_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


class ClumpAnatomySpec(_Model):
    """1 つの塊の断面（中心・中の粒の動き・まわりから流れ込むもの）。"""

    clump_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    core_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    members_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    surround_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    motion: Literal["random", "infall", "both", "none"]
    motion_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


class WorldlineBody(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole


class WorldlinesSpec(_Model):
    """縦が時間・横が空間の図で、物体の軌跡が背景の上で近づき・やりとりする様子。"""

    time_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    space_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    background: Literal["flat", "curved", "expanding"]
    bodies: list[WorldlineBody] = Field(min_length=1, max_length=2)
    exchange: Literal["none", "wave", "contact"]
    exchange_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    background_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    #: v4。左に平らな背景でまっすぐな軌跡、右に指定の背景を並べる。
    compare_flat: bool = False
    flat_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


class DecayParent(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole
    #: 中の構成要素（0〜3 個）。
    parts: list[str] = Field(default_factory=list, max_length=3)

    @model_validator(mode="after")
    def _parts_are_short(self) -> "DecayParent":
        _check_short_texts(self.parts)
        return self


class DecayProduct(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole
    #: track = まっすぐ飛ぶ線 / composite = 中に構成要素のある球 / invisible = 点線（検出されない）。
    kind: Literal["track", "composite", "invisible"]


class DecayChannel(_Model):
    parent: DecayParent
    products: list[DecayProduct] = Field(min_length=2, max_length=4)
    #: 途中の仲立ち（波線）。空 = 描かない。
    via_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


class ParticleDecaySpec(_Model):
    """中に構成要素をもつ親の粒子がいくつかの粒子に変わる様子（1〜2 通りを上下に並べて比べる）。"""

    channels: list[DecayChannel] = Field(min_length=1, max_length=2)
    compare_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


class DetectorLayer(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)


class CollisionTrack(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole
    kind: Literal["straight", "curved", "jet", "shower", "invisible"]


class CollisionEventSpec(_Model):
    """輪切りの検出器の中心で衝突が起き、粒子の跡が放射状に出る様子。"""

    center_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    layers: list[DetectorLayer] = Field(default_factory=list, max_length=3)
    tracks: list[CollisionTrack] = Field(min_length=2, max_length=5)
    #: 中心から少し離れた点から出る 2 本の跡（途中で崩壊した印）。
    displaced: bool = False
    displaced_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


#: apparatus の部位の語と、それが表すもの（形の語。プロンプトは description から拾う）。
APPARATUS_PART_MEANINGS: dict[str, str] = {
    "source": "見る・ぶつける対象（空・ビーム）",
    "collector": "集める部分（鏡・磁石の輪・腕）",
    "path": "光や粒子の通り道",
    "sensor": "検出する部分",
    "output": "出てくる記録（スペクトル・跡・数）",
}
ApparatusPart = Literal["source", "collector", "path", "sensor", "output"]


class ApparatusCallout(_Model):
    part: ApparatusPart = Field(
        description="名前を付ける部位（同じ部位は 1 回まで）。"
        + " / ".join(f"{k} = {v}" for k, v in APPARATUS_PART_MEANINGS.items())
    )
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    line: str = Field(default="", max_length=LINE_TEXT_MAX_CHARS)


class ApparatusSpec(_Model):
    """実験・観測の装置の立体的な絵（形を選び、決まった部位に名前を付ける）。"""

    form: Literal[
        "survey_telescope", "ring_accelerator", "layered_detector", "interferometer", "sensor_tank", "space_probe"
    ]
    #: 部位の名札（2〜4 個・同じ part は 1 回まで。重複は :func:`normalize_spec` が後勝ちで落とす）。
    callouts: list[ApparatusCallout] = Field(min_length=2, max_length=4)
    caption_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)

    @model_validator(mode="after")
    def _unique_parts(self) -> "ApparatusSpec":
        parts = [c.part for c in self.callouts]
        if len(parts) != len(set(parts)):
            raise ValueError("each apparatus part may be named once")
        return self


class LandscapeSurfaceSpec(_Model):
    """立体的な起伏の面（谷・二つの谷・輪の谷・坂・丘）と、その上の玉。"""

    shape: Literal["valley", "double_well", "ring_valley", "slope", "hill"]
    surface_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    ball_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    motion: Literal["rest", "roll", "oscillate"]
    height_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    position_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


class ProjectionShadowSpec(_Model):
    """2 つの量の平面にある領域を片方の軸へ押しつぶすと、影の山の位置がずれる様子。"""

    kept_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    hidden_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    region: Literal["banana", "wedge", "ellipse"]
    true_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    shadow_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    shift: Literal["none", "shifted"]
    shift_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    #: 影の山の頂上が本当の値のどちら側にずれるか（shift が shifted のときだけ意味を持つ）。higher = kept 軸の大きい側
    #: （右）/ lower = 小さい側（左・既定）。原稿の「大きい側へずれる」と絵を同じ欄から作る（12 周目）。
    shift_direction: Literal["higher", "lower"] = "lower"


class MeshBar(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole
    level: Literal["low", "medium", "high"]


class MeshScalesSpec(_Model):
    """同じ点の分布を粗い網目と細かい網目で数えた 2 枚（柱の高さ = 升目の数）と、大きさごとの強さの棒。"""

    points_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    coarse_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    fine_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    strength_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    bars: list[MeshBar] = Field(min_length=2, max_length=4)


class FluidPanel(_Model):
    #: push_back = 押すと押し返す / wave_travel = 波が伝わる / rubbing = こすれて遅れる。
    kind: Literal["push_back", "wave_travel", "rubbing"]
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    line: str = Field(default="", max_length=LINE_TEXT_MAX_CHARS)
    role: PlateRole


class FluidResponseSpec(_Model):
    """流れるものの性質を 1〜3 コマで見せる（押すと押し返す・波が伝わる・こすれて遅れる）。"""

    panels: list[FluidPanel] = Field(min_length=1, max_length=3)
    medium_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


class Knob(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole
    #: free = 自由に回る / fixed_by_theory = 理論で留め金をされる / absorbs_data = 入力の流れを吸い込む。
    state: Literal["free", "fixed_by_theory", "absorbs_data"]


class ModelMachine(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    knobs: list[Knob] = Field(min_length=1, max_length=6)


class ModelKnobsSpec(_Model):
    """理論の模型を 1 台の機械として描き、データに合わせて回す量を「つまみ」として並べる（1〜2 台を比べる）。"""

    machines: list[ModelMachine] = Field(min_length=1, max_length=2)
    input_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    output_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    compare_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


class GrowthVariant(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    role: PlateRole
    growth: Literal["slow", "standard", "fast"]


class StructureGrowthSpec(_Model):
    """同じ箱を 2〜3 の時点で並べ、ほぼ一様な点が寄り集まって網と塊に育つ様子（条件の違う 1〜2 行を比べる）。"""

    stages: list[GridStage] = Field(min_length=2, max_length=3)
    variants: list[GrowthVariant] = Field(min_length=1, max_length=2)
    time_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    box_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


class FieldMapSpec(_Model):
    """場所ごとに 1 つの値をもつ「場」を色の濃淡と高さの起伏で描き、その坂を感じて動く粒を置く。"""

    field_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    pattern: Literal["smooth_hill", "valley", "ripples", "gradient"]
    probe: Literal["none", "rolls_downhill", "rides_ripples"]
    probe_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    value_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    #: v5。points = 値の高い所ほど密に点（天体・粒）を面と地図の上に散らす。
    markers: Literal["none", "points"] = "none"
    markers_label: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)


class ForkCandidate(_Model):
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    line: str = Field(default="", max_length=LINE_TEXT_MAX_CHARS)
    role: PlateRole


class QuestionForkSpec(_Model):
    """1 つの観測事実から答えの候補へ分かれる道を描き、この論文の測定をどの道かを確かめる明かりとして置く（より大きな問い）。"""

    fact_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    fact_line: str = Field(default="", max_length=LINE_TEXT_MAX_CHARS)
    candidates: list[ForkCandidate] = Field(min_length=2, max_length=3)
    probe_label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    #: undecided = どの道も霧の先 / narrows = 一部の道が閉じかける / supports_one = supported の道が照らされる /
    #: consistent_with_all = どの道も同じ明るさで開いたまま。
    outcome: Literal["undecided", "narrows", "supports_one", "consistent_with_all"]
    #: 照らされる道（0 始まり。outcome が supports_one のときだけ意味を持ち、それ以外と範囲外は :func:`normalize_spec` が 0 に）。
    supported: int = 0


PLATE_TYPE_CURVED_SPACE = "curved_space"
PLATE_TYPE_EXPANDING_GRID = "expanding_grid"
PLATE_TYPE_STRUCTURE_WEB = "structure_web"
PLATE_TYPE_SIGHTLINE_DISTORTION = "sightline_distortion"
PLATE_TYPE_POINT_TUPLES = "point_tuples"
PLATE_TYPE_NESTED_ZOOM = "nested_zoom"
PLATE_TYPE_SKY_SHELLS = "sky_shells"
PLATE_TYPE_CLUMP_ANATOMY = "clump_anatomy"
PLATE_TYPE_WORLDLINES = "worldlines"
PLATE_TYPE_PARTICLE_DECAY = "particle_decay"
PLATE_TYPE_COLLISION_EVENT = "collision_event"
PLATE_TYPE_APPARATUS = "apparatus"
PLATE_TYPE_LANDSCAPE_SURFACE = "landscape_surface"
PLATE_TYPE_PROJECTION_SHADOW = "projection_shadow"
PLATE_TYPE_MESH_SCALES = "mesh_scales"
PLATE_TYPE_FLUID_RESPONSE = "fluid_response"
PLATE_TYPE_STRUCTURE_GROWTH = "structure_growth"
PLATE_TYPE_FIELD_MAP = "field_map"
PLATE_TYPE_MODEL_KNOBS = "model_knobs"
PLATE_TYPE_QUESTION_FORK = "question_fork"

#: 空間・宇宙の像（renderer は ``paper-plates-space.js``）。
SPACE_PLATE_TYPES: tuple[str, ...] = (
    PLATE_TYPE_CURVED_SPACE,
    PLATE_TYPE_EXPANDING_GRID,
    PLATE_TYPE_STRUCTURE_WEB,
    PLATE_TYPE_SIGHTLINE_DISTORTION,
    PLATE_TYPE_POINT_TUPLES,
    PLATE_TYPE_NESTED_ZOOM,
    PLATE_TYPE_SKY_SHELLS,
    PLATE_TYPE_CLUMP_ANATOMY,
    PLATE_TYPE_WORLDLINES,
    PLATE_TYPE_MESH_SCALES,
    PLATE_TYPE_FLUID_RESPONSE,
    PLATE_TYPE_STRUCTURE_GROWTH,
    PLATE_TYPE_FIELD_MAP,
    PLATE_TYPE_QUESTION_FORK,
)
#: 粒子・装置・立体の面の像（renderer は ``paper-plates-matter.js``）。
MATTER_PLATE_TYPES: tuple[str, ...] = (
    PLATE_TYPE_PARTICLE_DECAY,
    PLATE_TYPE_COLLISION_EVENT,
    PLATE_TYPE_APPARATUS,
    PLATE_TYPE_LANDSCAPE_SURFACE,
    PLATE_TYPE_PROJECTION_SHADOW,
    PLATE_TYPE_MODEL_KNOBS,
)
#: 対象そのものの像の型（v3・16 種 + v4・3 種）。山・帯・箱の模式図より先に選ぶ。
OBJECT_IMAGE_PLATE_TYPES: tuple[str, ...] = SPACE_PLATE_TYPES + MATTER_PLATE_TYPES
#: 星空の窓（暗い背景）に銀河・天体の点を描く型。宇宙の天体の話にだけ使う（見本 pv_gallery/v3_space で確認）。
COSMIC_PLATE_TYPES: tuple[str, ...] = (
    PLATE_TYPE_STRUCTURE_WEB,
    PLATE_TYPE_STRUCTURE_GROWTH,
    PLATE_TYPE_SIGHTLINE_DISTORTION,
    PLATE_TYPE_SKY_SHELLS,
    PLATE_TYPE_POINT_TUPLES,
    PLATE_TYPE_MESH_SCALES,
    PLATE_TYPE_EXPANDING_GRID,
    PLATE_TYPE_CLUMP_ANATOMY,
)
#: 粒子（球・飛跡）を描く型。素粒子・原子核など粒子の話にだけ使う。
PARTICLE_PLATE_TYPES: tuple[str, ...] = (PLATE_TYPE_PARTICLE_DECAY, PLATE_TYPE_COLLISION_EVENT)

#: 絵の型ごとに「画面に実際に描かれるもの」（1 文）。生成プロンプトの型の一覧に、docstring の目的と並べて
#: 出す（6 周目: 粒子の論文の舞台に天体の塊の絵が選ばれた — 描かれる像の種類を型の説明に書く）。
PICTURE_DRAWN_CONTENT: dict[str, str] = {
    "scene": "左から右へ矢印でつないだ小さなアイコン（装置・試料・地図・表・数など）。対象を問わない。",
    "peaks": "白い地に、横軸の上の山の形の曲線（と面積の棒・基準の縦線）。対象を問わない。",
    "plane_regions": "2 本の軸の平面に、楕円や帯の領域。対象を問わない。",
    "elimination": "量の札が並び、消える札に取り消し線、残る札は太枠。対象を問わない。",
    "scatter_pair": "左になめらかな濃淡の場、右にそこから選ばれた点。対象を問わない。",
    "dist_shape": "横軸の上の分布の山と、左右対称の基準の山（点線）。対象を問わない。",
    "curve_window": "1 本の曲線と、読みどころの印。対象を問わない。",
    "fraction_bars": "0〜100% の横棒が別々に並ぶ。対象を問わない。",
    "inflow": "中心へ向かう太さの違う矢印。対象を問わない。",
    "rescaled_ruler": "同じ幅を測る 2 本の物差し。対象を問わない。",
    "mix_separate": "複数の流れが 1 本の管に合流し、仕切りで分かれる。対象を問わない。",
    "scale_layers": "大きなゆるやかな波と、その上の小さな渦や塊。対象を問わない。",
    "curved_space": "遠近法の白い格子の面が球の重さでくぼむ（お椀・鞍・広がる面も選べる）と、その上の道筋。重さと曲がりの話なら対象を問わない。",
    "expanding_grid": "星空の窓（暗い背景）の格子に銀河の点が貼り付き、段階ごとに引き伸ばされる。宇宙の天体の話にだけ使う。",
    "structure_web": "星空の窓（暗い背景）の立方体の中の、銀河の点がつくる網の目（節・糸・空洞）と観測者の目。宇宙の天体の話にだけ使う。",
    "sightline_distortion": "星空の窓（暗い背景）の 2 枚に銀河の点の集まりと観測者の目。宇宙の天体の話にだけ使う。",
    "point_tuples": "星空の窓（暗い背景）の箱に散らばる銀河の点と、それを結ぶ 2・3・4 個組の線。宇宙の天体の話にだけ使う。",
    "nested_zoom": "円の中の一部を次の円に拡大していく列（網・塊・渦の円盤・格子・原子・原子核・中身のある粒子・点の粒子・装置などの絵を選ぶ）。対象を問わない。",
    "sky_shells": "星空（暗い背景）の中心の観測者と、距離ごとの殻・くさび形の切り口の銀河の点。宇宙の天体の話にだけ使う。",
    "clump_anatomy": "暗い宇宙の窓の中の、半透明の雲とその中を動き回る銀河の点・外から落ちる糸。天体の塊にだけ使う。",
    "worldlines": "縦が時間の、積み重ねた格子の板を貫く 2 本の軌跡と、そのあいだの波線。対象を問わない。",
    "mesh_scales": "星空の窓（暗い背景）の銀河の点を、粗い升目と細かい升目で数えた柱と、大きさごとの強さの棒。宇宙の天体の話にだけ使う。",
    "fluid_response": "白い地の透明な箱に詰まった粒と、押す板・波・こすれる層。流れるもののたとえなら対象を問わない。",
    "structure_growth": "星空の窓（暗い背景）の立方体を時点ごとに並べ、銀河の点が網と塊に育つ。宇宙の天体の話にだけ使う。",
    "field_map": "青い濃淡と高さの起伏の面（丘・谷・さざ波・坂）と、その上を動く粒、横に同じ値の色の地図（markers を points にすると値の高い所ほど点が密になる）。対象を問わない。",
    "question_fork": "手前の観測事実から、答えの候補へ分かれる立体の道と道標。この論文の測定がどの道かを照らす明かり。対象を問わない。",
    "particle_decay": "中に構成要素の小球をもつ親の粒子の球から、飛跡・中身のある球・点線（見えない粒子）が出る。粒子の話にだけ使う。",
    "collision_event": "輪切りの検出器の層の中心から放射状に出る粒子の跡。粒子の衝突の話にだけ使う。",
    "apparatus": "望遠鏡・加速器の輪・層状の検出器・干渉計・検出槽・探査機の立体の外形と部位の名札。装置の話にだけ使う。",
    "landscape_surface": "立体の起伏の面（谷・二つの谷・輪の谷・坂・丘）と、その上の玉。対象を問わない。",
    "projection_shadow": "2 つの量の平面の上の山の形の領域と、手前の軸に落とした影の山。対象を問わない。",
    "model_knobs": "計器盤の箱（機械）につまみが並び、左からデータの流れが入って右へ推定が出る（ほとんど文字の札の画面になる）。理論の模型の調整の話にだけ使う。",
}

#: stage（何の話か）の区画で scene の代わりに使う型の代表（プロンプトで名指しする順）。stage の 1 枚は
#: 対象の像（:data:`OBJECT_IMAGE_PLATE_TYPES`）にし、scene はそれで描けないときだけ（契約 pv_v3 D）。
STAGE_ALTERNATIVE_PLATE_TYPES: tuple[str, ...] = (
    PLATE_TYPE_QUESTION_FORK,
    PLATE_TYPE_NESTED_ZOOM,
    PLATE_TYPE_STRUCTURE_WEB,
    PLATE_TYPE_APPARATUS,
    PLATE_TYPE_CURVED_SPACE,
)
#: 1 本の中で同じ絵の型を使ってよい枚数の上限（3 枚以上は使わない。validator が作り直しの理由に回す）。
MAX_SAME_PICTURE_TYPE = 2
#: 同じ絵の型を札の付いた図も含めて 1 本に使ってよい枚数（v5。舞台・限界・まとめ + 本編で 4 回、を防ぐ）。
#: 超過は作り直しの理由、残れば 4 枚目以降を外す。
MAX_SAME_TYPE_WITH_OVERLAY = 3
#: question_fork を 1 本に使ってよい枚数（舞台か問いの 1 枚 + 結果の区画での再掲 1 枚。札付きも数える）。
MAX_QUESTION_FORK_PLATES = 2
#: 札（overlay）の文字の長さ（描画で「…」に切れない長さ。schema の上限とは別に、作り直しの理由と後始末に使う）。
OVERLAY_LABEL_DISPLAY_MAX = 16
OVERLAY_LINE_DISPLAY_MAX = 28
#: elimination の tokens のラベルの長さ（天秤のおもりの中で読める長さ）。
ELIMINATION_TOKEN_LABEL_MAX = 10
#: model_knobs の 1 台あたりのつまみの数（schema は 6 まで受け、超えたら作り直しの理由）。
MODEL_KNOBS_DISPLAY_MAX = 4
#: field_map を 1 本に使ってよい枚数（札の付いた図は別）。
MAX_FIELD_MAP_PLATES = 1
#: mix_separate を 1 本に使ってよい枚数の上限。
MAX_MIX_SEPARATE_PLATES = 1
#: elimination（✕で消える図）・scale_layers（大きな波の上の小さな構造）を 1 本に使ってよい枚数の上限（初学者役の評価 pv_eval7）。
MAX_ELIMINATION_PLATES = 1
MAX_SCALE_LAYERS_PLATES = 1
#: model_knobs を 1 本に使ってよい枚数の上限（札の付いた図も含めて数える。6 周目の生成で使いすぎ、
#: 初学者役の評価 pv_eval8 で「文字を読むだけの画面」の主因と指摘された）。
MAX_MODEL_KNOBS_PLATES = 1
#: 作り直しても超過が残ったとき、2 枚目以降を落とす型（落とすのはこの型の、札の付いていない 2 枚目以降だけ）。
SINGLE_USE_PLATE_TYPES: tuple[str, ...] = (
    "mix_separate", "elimination", "scale_layers", "model_knobs", "scatter_pair", "sky_shells", "peaks",
)
#: そのうち、札の付いた図も数える型（model_knobs は限界・まとめに写しても 1 本 1 枚）。
SINGLE_USE_COUNTS_OVERLAY: tuple[str, ...] = ("model_knobs",)


_LEADING_VALUE_RE = re.compile(r"^\s*(?:約|およそ|~|〜)?\s*[0-9０-９][0-9０-９.,．，]*\s*(?:%|％|パーセント)?")


def _leading_value_text(text: str, value: Any) -> str:
    """value_text の先頭の数値表記（「約85%」）。取れなければ value を「85%」の形にする。"""
    match = _LEADING_VALUE_RE.match(text or "")
    if match and match.group(0).strip():
        return match.group(0).strip()[:FRACTION_VALUE_TEXT_MAX_CHARS]
    try:
        number = float(value)
    except (TypeError, ValueError):
        return (text or "")[:FRACTION_VALUE_TEXT_MAX_CHARS]
    return (f"{int(number)}%" if number.is_integer() else f"{number:g}%")[:FRACTION_VALUE_TEXT_MAX_CHARS]


_POSITIONS = ("left", "center", "right")
_WIDTHS = ("narrow", "medium", "wide")
_SIZES = ("small", "medium", "large")
_PLACES = ("center", "upper_right", "lower_right", "upper_left", "lower_left")


def _step(order: tuple[str, ...], value: Any, delta: int) -> str:
    idx = order.index(value) if value in order else 1
    return order[max(0, min(len(order) - 1, idx + delta))]


def _normalize_peak_relations(spec: dict) -> dict:
    """peaks の relation に合わせて position / width を直す（入力を mutate しない）。

    基準: relation が baseline の山 → それが無く reference_label があれば基準線（reference_position）→
    無ければ 1 つ目の山。基準の側が端で動かせないときは基準の側を内側へ寄せる。
    """
    out = dict(spec)
    peaks = [dict(p) if isinstance(p, dict) else p for p in out["peaks"]]
    out["peaks"] = peaks
    dicts = [p for p in peaks if isinstance(p, dict)]
    for p in dicts:
        if p.get("relation") not in PEAK_RELATIONS:
            p["relation"] = "unrelated"
    if not any(p["relation"] not in ("unrelated", "baseline") for p in dicts):
        return out
    base = next((p for p in dicts if p["relation"] == "baseline"), None)
    use_line = base is None and bool(str(out.get("reference_label") or "").strip())
    if base is None and not use_line and dicts:
        base = dicts[0]

    def _base_pos() -> str:
        return str(out.get("reference_position") or "center") if use_line else str(base.get("position") or "center")

    def _set_base_pos(value: str) -> None:
        if use_line:
            out["reference_position"] = value
        else:
            base["position"] = value

    # ずらす山を先に決める（基準を内側へ寄せることがあるので、重ねる山はその後で基準に合わせる）。
    _order = {"shifted_higher": 0, "shifted_lower": 0, "agrees": 2}
    shifted_first = sorted(dicts, key=lambda q: _order.get(q["relation"], 1))
    for p in shifted_first:
        if p is base:
            continue
        rel = p["relation"]
        if rel in ("unrelated", "baseline"):
            continue
        if rel == "shifted_higher":
            if _base_pos() == "right":
                _set_base_pos("center")
            p["position"] = _step(_POSITIONS, _base_pos(), 1)
            continue
        if rel == "shifted_lower":
            if _base_pos() == "left":
                _set_base_pos("center")
            p["position"] = _step(_POSITIONS, _base_pos(), -1)
            continue
        p["position"] = _base_pos()
        if use_line or base is None:
            continue
        bw = base.get("width") if base.get("width") in _WIDTHS else "medium"
        if rel == "agrees":
            p["width"] = bw
        elif rel == "narrower":
            if bw == "narrow":
                base["width"] = bw = "wide"
            p["width"] = "narrow"
        elif rel == "slightly_narrower":
            if bw == "narrow":
                base["width"] = bw = "medium"
            p["width"] = _step(_WIDTHS, bw, -1)
        elif rel == "wider":
            if bw == "wide":
                base["width"] = bw = "medium"
            p["width"] = _step(_WIDTHS, bw, 1)
    return out


def _normalize_region_relations(spec: dict) -> dict:
    """plane_regions の relation に合わせて place / size を直す（入力を mutate しない）。"""
    out = dict(spec)
    regions = [dict(r) if isinstance(r, dict) else r for r in out["regions"]]
    out["regions"] = regions
    dicts = [r for r in regions if isinstance(r, dict)]
    for r in dicts:
        if r.get("relation") not in REGION_RELATIONS:
            r["relation"] = "unrelated"
    if not any(r["relation"] not in ("unrelated", "baseline") for r in dicts):
        return out
    base = next((r for r in dicts if r["relation"] == "baseline"), dicts[0] if dicts else None)
    if base is None:
        return out
    bplace = base.get("place") if base.get("place") in _PLACES else "center"
    bsize = base.get("size") if base.get("size") in _SIZES else "medium"
    for r in dicts:
        if r is base or r["relation"] in ("unrelated", "baseline"):
            continue
        rel = r["relation"]
        if rel == "shifted":
            if r.get("place") == bplace or r.get("place") not in _PLACES:
                r["place"] = "upper_right" if bplace != "upper_right" else "lower_left"
            continue
        r["place"] = bplace
        if rel == "agrees":
            r["size"] = bsize
        elif rel == "smaller":
            if bsize == "small":
                base["size"] = bsize = "large"
            r["size"] = "small"
        elif rel == "slightly_smaller":
            if bsize == "small":
                base["size"] = bsize = "medium"
            r["size"] = _step(_SIZES, bsize, -1)
        elif rel == "larger":
            if bsize == "large":
                base["size"] = bsize = "medium"
            r["size"] = _step(_SIZES, bsize, 1)
    return out


def normalize_spec(plate_type: str, spec: Any) -> Any:
    """契約の但し書きを仕様に当てる（入力を mutate しない。仕様以外の値はそのまま返す）。

    - ``nested_zoom.focus`` が levels の範囲外（整数でない値を含む）なら 0。
    - ``apparatus.callouts`` の同じ part は後勝ちで残す（先に出た方を落とす・残りの順は保つ）。
    - ``fraction_bars`` の value_text が 12 字を超えたら先頭の数値表記だけにする（説明の混入を V1 で落とさない）。
    - v4 で足した欄（curved_space の shape・compare_flat、worldlines の compare_flat、point_tuples の style・
      sightline）が欠けた旧仕様には既定を補う。curved_space の mutual_orbit は bodies が 2 でなければ orbit に、
      point_tuples の split_pairs / diagonals は size が 4 でなければ plain に直す。
    """
    if not isinstance(spec, dict):
        return spec
    if plate_type == PLATE_TYPE_PEAKS and isinstance(spec.get("peaks"), list):
        return _normalize_peak_relations(spec)
    if plate_type == PLATE_TYPE_PLANE_REGIONS and isinstance(spec.get("regions"), list):
        return _normalize_region_relations(spec)
    if plate_type == PLATE_TYPE_FRACTION_BARS and isinstance(spec.get("bars"), list):
        out = dict(spec)
        bars = []
        for bar in out["bars"]:
            if isinstance(bar, dict) and isinstance(bar.get("value_text"), str) and (
                len(bar["value_text"]) > FRACTION_VALUE_TEXT_MAX_CHARS
            ):
                bar = dict(bar)
                bar["value_text"] = _leading_value_text(bar["value_text"], bar.get("value"))
            bars.append(bar)
        out["bars"] = bars
        return out
    if plate_type == PLATE_TYPE_CURVED_SPACE:
        out = dict(spec)
        out.setdefault("shape", "wells")
        out.setdefault("compare_flat", False)
        out.setdefault("flat_label", "")
        out.setdefault("path_label", "")
        bodies = out.get("bodies") if isinstance(out.get("bodies"), list) else []
        if out.get("path") == "mutual_orbit" and len(bodies) != 2:
            out["path"] = "orbit"
        return out
    if plate_type == PLATE_TYPE_WORLDLINES:
        out = dict(spec)
        out.setdefault("compare_flat", False)
        out.setdefault("flat_label", "")
        return out
    if plate_type == PLATE_TYPE_POINT_TUPLES:
        out = dict(spec)
        out.setdefault("sightline", False)
        out.setdefault("sightline_label", "")
        if isinstance(out.get("tuples"), list):
            tuples = []
            for item in out["tuples"]:
                if isinstance(item, dict):
                    item = dict(item)
                    item.setdefault("style", "plain")
                    if item.get("size") != 4 and item.get("style") != "plain":
                        item["style"] = "plain"
                tuples.append(item)
            out["tuples"] = tuples
        return out
    if plate_type == PLATE_TYPE_PROJECTION_SHADOW:
        out = dict(spec)
        if out.get("shift_direction") not in ("higher", "lower"):
            out["shift_direction"] = "lower"
        return out
    if plate_type == PLATE_TYPE_FIELD_MAP:
        out = dict(spec)
        out.setdefault("markers", "none")
        out.setdefault("markers_label", "")
        return out
    if plate_type == PLATE_TYPE_QUESTION_FORK:
        out = dict(spec)
        candidates = out.get("candidates") if isinstance(out.get("candidates"), list) else []
        supported = out.get("supported")
        if (
            out.get("outcome") != "supports_one"
            or isinstance(supported, bool)
            or not isinstance(supported, int)
            or not 0 <= supported < len(candidates)
        ):
            out["supported"] = 0
        return out
    if plate_type == PLATE_TYPE_NESTED_ZOOM:
        out = dict(spec)
        levels = out.get("levels") if isinstance(out.get("levels"), list) else []
        focus = out.get("focus")
        if isinstance(focus, bool) or not isinstance(focus, int) or not 0 <= focus < len(levels):
            out["focus"] = 0
        return out
    if plate_type == PLATE_TYPE_APPARATUS and isinstance(spec.get("callouts"), list):
        out = dict(spec)
        callouts = list(out["callouts"])
        last: dict[Any, int] = {}
        for i, item in enumerate(callouts):
            if isinstance(item, dict):
                last[item.get("part")] = i
        out["callouts"] = [
            item for i, item in enumerate(callouts) if not isinstance(item, dict) or last.get(item.get("part")) == i
        ]
        return out
    return spec


PLATE_TYPE_SCENE = "scene"
PLATE_TYPE_PEAKS = "peaks"
PLATE_TYPE_PLANE_REGIONS = "plane_regions"
PLATE_TYPE_ELIMINATION = "elimination"
PLATE_TYPE_SCATTER_PAIR = "scatter_pair"
PLATE_TYPE_DIST_SHAPE = "dist_shape"
PLATE_TYPE_CURVE_WINDOW = "curve_window"
PLATE_TYPE_FRACTION_BARS = "fraction_bars"
PLATE_TYPE_INFLOW = "inflow"
PLATE_TYPE_RESCALED_RULER = "rescaled_ruler"
PLATE_TYPE_MIX_SEPARATE = "mix_separate"
PLATE_TYPE_SCALE_LAYERS = "scale_layers"

#: 絵の型（v2 の量を形で描く模式図 12 種 + v3・v4 の対象の像 19 種）。並びは型の一覧を出すときの順。
PICTURE_PLATE_TYPES: tuple[str, ...] = (
    PLATE_TYPE_SCENE,
    PLATE_TYPE_PEAKS,
    PLATE_TYPE_PLANE_REGIONS,
    PLATE_TYPE_ELIMINATION,
    PLATE_TYPE_SCATTER_PAIR,
    PLATE_TYPE_DIST_SHAPE,
    PLATE_TYPE_CURVE_WINDOW,
    PLATE_TYPE_FRACTION_BARS,
    PLATE_TYPE_INFLOW,
    PLATE_TYPE_RESCALED_RULER,
    PLATE_TYPE_MIX_SEPARATE,
    PLATE_TYPE_SCALE_LAYERS,
) + OBJECT_IMAGE_PLATE_TYPES
#: 文の箱の型（v1 の 6 型）。
TEXT_PLATE_TYPES: tuple[str, ...] = (
    PLATE_TYPE_GLANCE,
    PLATE_TYPE_CHAIN,
    PLATE_TYPE_LANES,
    PLATE_TYPE_COMPARISON,
    PLATE_TYPE_RANGE,
    PLATE_TYPE_PREMISES,
)
PLATE_TYPES = TEXT_PLATE_TYPES + PICTURE_PLATE_TYPES

#: 1 本の図解に要る絵の型の最少枚数（下回ると作り直しに回す）。
MIN_PICTURE_PLATES = 2
#: 文の箱の型（glance / premises / chain / lanes / comparison）の上限（v4: 1 本に 1 枚まで。限界とまとめは
#: 絵 + overlay で描く）。
MAX_TEXT_BOX_PLATES = 1
#: 絵の型の最少枚数（生成プロンプトの規則の目安）。
PROMPT_MIN_PICTURE_PLATES = 4

# --- 構成の役割（section） ---------------------------------------------------

PLATE_SECTIONS: tuple[str, ...] = ("stage", "term", "question", "mechanism", "result", "limits", "summary")
PlateSection = Literal["stage", "term", "question", "mechanism", "result", "limits", "summary"]


def default_section(plate_type: str) -> str:
    """section が欠けた・語彙外のときに型から当てる既定。"""
    if plate_type == PLATE_TYPE_GLANCE:
        return "summary"
    if plate_type == PLATE_TYPE_PREMISES:
        return "limits"
    if plate_type == PLATE_TYPE_SCENE:
        return "stage"
    return "mechanism"


#: 一般的な説明（論文に書かれていない用語の平易な説明・背景）の上限。
GENERAL_NOTE_MAX_CHARS = 200


SPEC_MODELS: dict[str, type[BaseModel]] = {
    PLATE_TYPE_GLANCE: GlanceSpec,
    PLATE_TYPE_CHAIN: ChainSpec,
    PLATE_TYPE_LANES: LanesSpec,
    PLATE_TYPE_COMPARISON: ComparisonSpec,
    PLATE_TYPE_RANGE: RangeSpec,
    PLATE_TYPE_PREMISES: PremisesSpec,
    PLATE_TYPE_SCENE: SceneSpec,
    PLATE_TYPE_PEAKS: PeaksSpec,
    PLATE_TYPE_PLANE_REGIONS: PlaneRegionsSpec,
    PLATE_TYPE_ELIMINATION: EliminationSpec,
    PLATE_TYPE_SCATTER_PAIR: ScatterPairSpec,
    PLATE_TYPE_DIST_SHAPE: DistShapeSpec,
    PLATE_TYPE_CURVE_WINDOW: CurveWindowSpec,
    PLATE_TYPE_FRACTION_BARS: FractionBarsSpec,
    PLATE_TYPE_INFLOW: InflowSpec,
    PLATE_TYPE_RESCALED_RULER: RescaledRulerSpec,
    PLATE_TYPE_MIX_SEPARATE: MixSeparateSpec,
    PLATE_TYPE_SCALE_LAYERS: ScaleLayersSpec,
    PLATE_TYPE_CURVED_SPACE: CurvedSpaceSpec,
    PLATE_TYPE_EXPANDING_GRID: ExpandingGridSpec,
    PLATE_TYPE_STRUCTURE_WEB: StructureWebSpec,
    PLATE_TYPE_SIGHTLINE_DISTORTION: SightlineDistortionSpec,
    PLATE_TYPE_POINT_TUPLES: PointTuplesSpec,
    PLATE_TYPE_NESTED_ZOOM: NestedZoomSpec,
    PLATE_TYPE_SKY_SHELLS: SkyShellsSpec,
    PLATE_TYPE_CLUMP_ANATOMY: ClumpAnatomySpec,
    PLATE_TYPE_WORLDLINES: WorldlinesSpec,
    PLATE_TYPE_PARTICLE_DECAY: ParticleDecaySpec,
    PLATE_TYPE_COLLISION_EVENT: CollisionEventSpec,
    PLATE_TYPE_APPARATUS: ApparatusSpec,
    PLATE_TYPE_LANDSCAPE_SURFACE: LandscapeSurfaceSpec,
    PLATE_TYPE_PROJECTION_SHADOW: ProjectionShadowSpec,
    PLATE_TYPE_MESH_SCALES: MeshScalesSpec,
    PLATE_TYPE_FLUID_RESPONSE: FluidResponseSpec,
    PLATE_TYPE_STRUCTURE_GROWTH: StructureGrowthSpec,
    PLATE_TYPE_FIELD_MAP: FieldMapSpec,
    PLATE_TYPE_MODEL_KNOBS: ModelKnobsSpec,
    PLATE_TYPE_QUESTION_FORK: QuestionForkSpec,
}


def is_picture_type(plate_type: Any) -> bool:
    return str(plate_type or "") in PICTURE_PLATE_TYPES


# --- AI が自由に描いた図（「特有の概念」の図・§21） -------------------------------
#
# 型の一覧（:data:`PLATE_TYPES`）と生成の 1 コールの出力（wire）には入れない: 本体の生成は閉じた部品の
# ままで、自由描画は ``core/visual_explainer/concepts.py`` だけが作る。保存・投影・描画はこの型を受ける。

PLATE_TYPE_FREEFORM = "freeform"
FREEFORM_PLATE_TYPES: tuple[str, ...] = (PLATE_TYPE_FREEFORM,)
#: 保存できる型（閉じた部品の型 + 自由描画）。
STORED_PLATE_TYPES: tuple[str, ...] = PLATE_TYPES + FREEFORM_PLATE_TYPES

#: 「この論文ならではの概念」の区画。本体の生成の語彙（:data:`PLATE_SECTIONS`）には入れない。
CONCEPT_SECTION = "concept"
#: 保存・投影が受ける区画（本体の 7 区画 + 特有の概念）。
STORED_PLATE_SECTIONS: tuple[str, ...] = PLATE_SECTIONS + (CONCEPT_SECTION,)
#: 特有の概念の図を並びのどこに入れるか（この区画までの図の後ろ）。
CONCEPT_AFTER_SECTIONS: tuple[str, ...] = ("stage", "term")
#: 1 本の図解に入れる特有の概念の図の上限の既定。
DEFAULT_MAX_CONCEPT_PLATES = 3


def is_freeform_type(plate_type: Any) -> bool:
    return str(plate_type or "") in FREEFORM_PLATE_TYPES


class FreeformSpec(_Model):
    """AI が描いた SVG 1 枚。``svg`` は保存の前に必ずサニタイザを通る（通らなければ検証失敗）。"""

    svg: str = Field(min_length=1)
    #: 図に描かれているもの（文字だけの説明。読み上げ・照合・代替テキストに使う）。
    alt: str = Field(default="", max_length=200)

    @field_validator("svg")
    @classmethod
    def _sanitize(cls, value: str) -> str:
        from core.visual_explainer.freeform import SvgRejected, clean_svg

        try:
            return clean_svg(value)
        except SvgRejected as exc:
            raise ValueError(exc.reason) from exc


STORED_SPEC_MODELS: dict[str, type[BaseModel]] = {**SPEC_MODELS, PLATE_TYPE_FREEFORM: FreeformSpec}


def validate_spec(plate_type: str, spec_dict: Any) -> BaseModel:
    """型ごとのモデルで仕様を検証して返す。

    語彙外の型は ``ValueError``。仕様の検証失敗は pydantic の ``ValidationError``
    （``ValueError`` の部分型）を送出する。
    """
    model = STORED_SPEC_MODELS.get(str(plate_type or ""))
    if model is None:
        raise ValueError(f"unknown plate_type: {plate_type!r}")
    if not isinstance(spec_dict, dict):
        raise ValueError("spec must be an object")
    return model.model_validate(spec_dict)


# ---------------------------------------------------------------------------
# 図 1 枚・出所・照合の指摘
# ---------------------------------------------------------------------------


class PlateSource(_Model):
    """図の出所（表示用。内部 ID を持たない — PV5）。"""

    section_title: str = Field(default="", max_length=LINE_TEXT_MAX_CHARS)
    #: 式の印字番号（「12」「2.7」）。
    equation_labels: list[str] = Field(default_factory=list, max_length=12)
    #: 節の本文からの逐語引用（V5 を通ったもの。無ければ空）。
    evidence_quote: str = Field(default="", max_length=LEDE_MAX_CHARS)


# ---------------------------------------------------------------------------
# 絵に重ねる札（overlay・v4）— 限界とまとめを絵にする
# ---------------------------------------------------------------------------

OVERLAY_KIND_NONE = "none"
OVERLAY_KIND_SCOPE = "scope"
OVERLAY_KIND_PINS = "pins"
OVERLAY_KINDS: tuple[str, ...] = (OVERLAY_KIND_NONE, OVERLAY_KIND_SCOPE, OVERLAY_KIND_PINS)
#: 札の種類（日本語ラベルの正本は ``core/label_vocab.py::PLATE_OVERLAY_TAG_LABELS``）。
OVERLAY_TAGS: tuple[str, ...] = ("covered", "outside", "question", "method", "finding")
#: kind ごとに使える tag。pins の tag は各 1 つまで。
OVERLAY_TAGS_BY_KIND: dict[str, tuple[str, ...]] = {
    OVERLAY_KIND_SCOPE: ("covered", "outside"),
    OVERLAY_KIND_PINS: ("question", "method", "finding"),
}
OVERLAY_ITEMS_MAX = 4
#: DTO で札を載せるキー（``display_projection.VERBATIM_KEYS`` の 1 語。ラベルの LaTeX を射影で壊さない）。
OVERLAY_KEY = "overlay"
OverlayKind = Literal["none", "scope", "pins"]
OverlayTag = Literal["covered", "outside", "question", "method", "finding"]


class OverlayItem(_Model):
    #: その図の部品キー（``targets.enumerate_targets`` のキー。空 = 部品に結ばない）。
    target: str = Field(default="", max_length=SHORT_TEXT_MAX_CHARS)
    tag: OverlayTag
    label: str = Field(min_length=1, max_length=SHORT_TEXT_MAX_CHARS)
    line: str = Field(default="", max_length=LINE_TEXT_MAX_CHARS)


class PlateOverlay(_Model):
    """絵に重ねる札。scope = 限界の図（扱った範囲 covered と扱っていない範囲 outside）/ pins = まとめの図
    （問い question・やり方 method・分かったこと finding を部品に刺す）。絵の型の図でだけ有効。"""

    kind: OverlayKind = "none"
    items: list[OverlayItem] = Field(default_factory=list, max_length=OVERLAY_ITEMS_MAX)


def overlay_is_active(overlay: Any) -> bool:
    return isinstance(overlay, dict) and overlay.get("kind") in (OVERLAY_KIND_SCOPE, OVERLAY_KIND_PINS) and bool(
        overlay.get("items")
    )


class _PlateDraftBase(_Model):
    plate_type: PlateType
    title: str = Field(min_length=1, max_length=TITLE_MAX_CHARS)
    #: 型ごとの仕様（:func:`validate_spec` で別に検証する）。
    spec: dict
    #: 説明文（保存時は ``body`` 列）。glance は空でよい。
    caption: str = Field(default="", max_length=CAPTION_MAX_CHARS)
    narration: str = Field(default="", max_length=NARRATION_MAX_CHARS)
    notes: list[str] = Field(default_factory=list, max_length=4)
    #: 構成の中の役割（:data:`PLATE_SECTIONS` の 1 語。欠落・語彙外は validator が型から既定を当てる）。
    section: str = ""
    #: 論文に書かれていない一般的な説明（用語の平易な説明・背景）。数値・年代・人名・式を入れない。
    general_note: str = ""
    #: 絵に重ねる札（v4。旧行は欠落 = none）。
    overlay: PlateOverlay = Field(default_factory=PlateOverlay)


class PlateDraft(_PlateDraftBase):
    """検査を通したあとの図 1 枚（保存の直前の形）。自由描画（freeform）もこの形で保存する。"""

    plate_type: str
    #: 上限は型による（:meth:`_title_length`）。
    title: str = Field(min_length=1, max_length=CONCEPT_TITLE_MAX_CHARS)
    sources: list[PlateSource] = Field(default_factory=list, max_length=SOURCES_MAX_PER_PLATE)


    @field_validator("plate_type")
    @classmethod
    def _stored_type(cls, value: str) -> str:
        if value not in STORED_PLATE_TYPES:
            raise ValueError(f"unknown plate_type: {value!r}")
        return value

    @model_validator(mode="after")
    def _title_length(self) -> "PlateDraft":
        if not is_freeform_type(self.plate_type) and len(self.title) > TITLE_MAX_CHARS:
            raise ValueError(f"title is longer than {TITLE_MAX_CHARS} characters")
        return self


class PlateDraftLLM(_PlateDraftBase):
    """LLM の構造化出力の図 1 枚。出所は素材表の持ち手（``S1`` / ``E3`` …）と逐語引用で受ける。

    表に無い持ち手は validator が捨てる（V2）。持ち手を節の見出し・式の印字番号へ解決するのは
    validator / builder の責務。
    """

    source_handles: list[str] = Field(default_factory=list, max_length=12)
    evidence_quotes: list[str] = Field(default_factory=list, max_length=SOURCES_MAX_PER_PLATE)


#: 1 本で伝える結論の鍵の用語の上限（10 周目: 新しい専門語が 1 本 5〜8 語出て結論が書けなかった）。
KEY_TERMS_MAX = 3
CORE_MESSAGE_MAX_CHARS = LINE_TEXT_MAX_CHARS


class PlatesLLMOutput(_Model):
    """生成の 1 コールの構造化出力。

    ``core_message`` = この論文の結論を初学者に 1 文で言うなら何か / ``key_terms`` = その 1 文に出る鍵の用語
    （最大 :data:`KEY_TERMS_MAX`）。どちらも図の evidence には保存せず、builder が 1 枚目の図の notes に
    「結論: …／鍵の用語: …」として残す程度に使う（構成の検査の材料）。
    """

    core_message: str = ""
    key_terms: list[str] = Field(default_factory=list)
    plates: list[PlateDraftLLM] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# LLM に渡す出力スキーマ（wire）
# ---------------------------------------------------------------------------
#
# 構造化出力の strict モードは「閉じたオブジェクト」しか受けない。``spec: dict``（自由な dict）は
# 400 で拒否されるので、LLM には型ごとの仕様の和（anyOf）を持つ wire モデルを渡す。wire モデルは
# 上の仕様モデルから**機械的に導き**（二重定義しない）、長さ・個数の制約と validator を外す:
# 制約は提供元ごとに受け付ける範囲が違い、越えた出力は :func:`validate_spec` が理由つきで落として
# 作り直しに回す（wire で弾くと理由を返せない）。


def _relaxed_annotation(annotation: Any, cache: dict) -> Any:
    origin = get_origin(annotation)
    if origin is None:
        if isinstance(annotation, type) and issubclass(annotation, BaseModel):
            return relaxed_model(annotation, cache)
        return annotation
    args = tuple(_relaxed_annotation(a, cache) for a in get_args(annotation))
    if origin in (Union, types.UnionType):
        return Union[args]  # type: ignore[return-value]
    if origin is Literal:
        return annotation
    if origin is list:
        return list[args[0]]  # type: ignore[valid-type]
    return annotation


def relaxed_model(model: type[BaseModel], cache: dict | None = None) -> type[BaseModel]:
    """``model`` と同じ形で、長さ・個数の制約と validator を持たないモデルを作る（LLM 用）。"""
    cache = {} if cache is None else cache
    if model in cache:
        return cache[model]
    fields: dict[str, Any] = {}
    for name, info in model.model_fields.items():
        annotation = _relaxed_annotation(info.annotation, cache)
        if info.default_factory is not None:
            fields[name] = (annotation, Field(default_factory=info.default_factory))
        elif info.is_required():
            fields[name] = (annotation, ...)
        else:
            fields[name] = (annotation, info.default)
    built = create_model(model.__name__ + "Wire", __config__=_FORBID, __doc__=model.__doc__, **fields)
    cache[model] = built
    return built


def _build_wire_models() -> tuple[type[BaseModel], type[BaseModel]]:
    cache: dict = {}
    spec_union = Union[tuple(relaxed_model(m, cache) for m in SPEC_MODELS.values())]  # type: ignore[valid-type]
    draft = create_model(
        "PlateDraftLLMWire",
        __config__=_FORBID,
        plate_type=(PlateType, ...),
        title=(str, ...),
        spec=(spec_union, ...),
        caption=(str, ""),
        narration=(str, ""),
        notes=(list[str], Field(default_factory=list)),
        section=(PlateSection, ...),
        general_note=(str, ""),
        # strict な構造化出力では全欄必須になる（SDK が required に揃える）。pydantic 側は既定の none を持つ。
        overlay=(relaxed_model(PlateOverlay, cache), Field(default_factory=relaxed_model(PlateOverlay, cache))),
        source_handles=(list[str], Field(default_factory=list)),
        evidence_quotes=(list[str], Field(default_factory=list)),
    )
    plates = create_model(
        "PlatesLLMWire",
        __config__=_FORBID,
        core_message=(str, ""),
        key_terms=(list[str], Field(default_factory=list)),
        plates=(list[draft], Field(default_factory=list)),
    )
    return plates, draft


class ReviewFinding(_Model):
    """独立照合の指摘（候補。図には自動で反映しない — PV1）。"""

    kind: FindingKind
    #: 対象の図の ``order``（全体に掛かる指摘は None）。
    plate_order: int | None = None
    #: 図の文言（指摘の対象）。
    quoted_text: str = Field(default="", max_length=LEDE_MAX_CHARS)
    #: 素材の逐語引用（V5 と同じ検査を通らない指摘は捨てる）。
    source_quote: str = Field(default="", max_length=LEDE_MAX_CHARS)
    #: 直すならどう書くか。
    suggestion: str = Field(default="", max_length=LEDE_MAX_CHARS)


class ReviewLLMOutput(_Model):
    """照合の 1 コールの構造化出力。"""

    findings: list[ReviewFinding] = Field(default_factory=list)


#: 生成の 1 コールで LLM に渡す出力スキーマ（受け取った後は dict に直して :class:`PlatesLLMOutput`
#: と同じ形で検査に回す）。
PlatesLLMWire, PlateDraftLLMWire = _build_wire_models()
#: 照合の 1 コールで LLM に渡す出力スキーマ。
ReviewLLMWire = relaxed_model(ReviewLLMOutput)


#: 図の行の evidence に置くキー（保存形の正本・上の docstring と一致させる）。
EVIDENCE_KEYS: tuple[str, ...] = (
    "plate_type",
    "order",
    "title",
    "spec",
    "narration",
    "section",
    "general_note",
    "overlay",
    "sources",
    "notes",
    "flags",
    "review_findings",
    "source_fingerprint",
    "language",
)

#: 仕様・図・指摘のどのフィールド名にも使ってはならない名前（表示投影の禁止キー）。
#: ``plate_spec`` は射影の文字列書き換えを素通しにするが、禁止キーの遮断は効くので、
#: ここに当たる名前の欄は学習者の画面から値ごと消える。テストで全モデルを走査して固定する。
SPEC_FORBIDDEN_KEY_NAMES: frozenset[str] = frozenset(FORBIDDEN_KEYS_LEARNER) | frozenset(
    FORBIDDEN_KEYS_TEACHER
)


def iter_field_names(model: type[BaseModel] | None = None) -> set[str]:
    """モデル（既定は全仕様 + 図 + 指摘）の入れ子を含むフィールド名の集合。"""
    roots: list[type[BaseModel]] = (
        [model]
        if model is not None
        else [*SPEC_MODELS.values(), PlateDraft, PlateDraftLLM, PlatesLLMOutput, ReviewLLMOutput]
    )
    seen: set[type] = set()
    names: set[str] = set()

    def _walk(m: type[BaseModel]) -> None:
        if m in seen:
            return
        seen.add(m)
        for name, info in m.model_fields.items():
            names.add(name)
            for sub in _nested_models(info.annotation):
                _walk(sub)

    for root in roots:
        _walk(root)
    return names


def _nested_models(annotation: Any) -> list[type[BaseModel]]:
    out: list[type[BaseModel]] = []
    stack = [annotation]
    while stack:
        current = stack.pop()
        if isinstance(current, type) and issubclass(current, BaseModel):
            out.append(current)
            continue
        stack.extend(getattr(current, "__args__", ()) or ())
    return out


#: ``evidence.flags`` のキー。
FLAG_KEYS: tuple[str, ...] = ("reconstructed", "counts_need_check", "verification_ran")


__all__ = [
    "CAPTION_MAX_CHARS",
    "CHAIN_NODES_MAX",
    "CHAIN_NODES_MIN",
    "ChainNode",
    "ChainSpec",
    "ComparisonCell",
    "ComparisonColumn",
    "ComparisonRow",
    "ComparisonSpec",
    "ColumnGroup",
    "DEFAULT_MAX_PLATES",
    "EVIDENCE_KEYS",
    "FINDING_KINDS",
    "DISPLAY_BLOCKING_FINDING_KINDS",
    "FLAG_KEYS",
    "Formula",
    "GLANCE_FIELD_MAX_CHARS",
    "GlanceSpec",
    "LANES_MAX",
    "LANES_MIN",
    "LEDE_MAX_CHARS",
    "LINE_TEXT_MAX_CHARS",
    "Lane",
    "LaneCell",
    "LaneResult",
    "LaneTile",
    "LanesSpec",
    "NARRATION_MAX_CHARS",
    "PLATE_ROLES",
    "PLATE_TYPES",
    "PLATE_TYPE_FREEFORM",
    "FREEFORM_PLATE_TYPES",
    "STORED_PLATE_TYPES",
    "STORED_PLATE_SECTIONS",
    "STORED_SPEC_MODELS",
    "CONCEPT_SECTION",
    "CONCEPT_AFTER_SECTIONS",
    "DEFAULT_MAX_CONCEPT_PLATES",
    "FreeformSpec",
    "is_freeform_type",
    "PICTURE_PLATE_TYPES",
    "TEXT_PLATE_TYPES",
    "PLATE_SECTIONS",
    "GENERAL_NOTE_MAX_CHARS",
    "MIN_PICTURE_PLATES",
    "MAX_TEXT_BOX_PLATES",
    "PROMPT_MIN_PICTURE_PLATES",
    "SCENE_ICON_MEANINGS",
    "ZOOM_IMAGE_MEANINGS",
    "APPARATUS_PART_MEANINGS",
    "OBJECT_IMAGE_PLATE_TYPES",
    "SPACE_PLATE_TYPES",
    "MATTER_PLATE_TYPES",
    "STAGE_ALTERNATIVE_PLATE_TYPES",
    "MAX_SAME_PICTURE_TYPE",
    "MAX_MIX_SEPARATE_PLATES",
    "MAX_MODEL_KNOBS_PLATES",
    "MAX_SAME_TYPE_WITH_OVERLAY",
    "MAX_FIELD_MAP_PLATES",
    "MAX_QUESTION_FORK_PLATES",
    "PEAK_RELATIONS",
    "REGION_RELATIONS",
    "KEY_TERMS_MAX",
    "CORE_MESSAGE_MAX_CHARS",
    "OVERLAY_LABEL_DISPLAY_MAX",
    "OVERLAY_LINE_DISPLAY_MAX",
    "ELIMINATION_TOKEN_LABEL_MAX",
    "MODEL_KNOBS_DISPLAY_MAX",
    "SINGLE_USE_PLATE_TYPES",
    "SINGLE_USE_COUNTS_OVERLAY",
    "FRACTION_VALUE_TEXT_MAX_CHARS",
    "COSMIC_PLATE_TYPES",
    "PARTICLE_PLATE_TYPES",
    "PICTURE_DRAWN_CONTENT",
    "MAX_ELIMINATION_PLATES",
    "MAX_SCALE_LAYERS_PLATES",
    "OVERLAY_KEY",
    "OVERLAY_KINDS",
    "OVERLAY_TAGS",
    "OVERLAY_TAGS_BY_KIND",
    "OverlayItem",
    "PlateOverlay",
    "overlay_is_active",
    "normalize_spec",
    "default_section",
    "is_picture_type",
    "PREMISES_MAX",
    "PREMISES_MIN",
    "PlateDraft",
    "PlateDraftLLM",
    "PlateSource",
    "PlatesLLMOutput",
    "PlatesLLMWire",
    "PlateDraftLLMWire",
    "ReviewLLMWire",
    "relaxed_model",
    "PremiseItem",
    "PremisesSpec",
    "ROLE",
    "RangeAxis",
    "RangeBox",
    "RangeCondition",
    "RangeExcluded",
    "RangeReference",
    "RangeSpec",
    "ReviewFinding",
    "ReviewLLMOutput",
    "SHORT_TEXT_MAX_CHARS",
    "SOURCES_MAX_PER_PLATE",
    "SPEC_FORBIDDEN_KEY_NAMES",
    "SPEC_KEY",
    "SPEC_MODELS",
    "TITLE_MAX_CHARS",
    "CONCEPT_TITLE_MAX_CHARS",
    "Tally",
    "TallyTerm",
    "iter_field_names",
    "validate_spec",
]
