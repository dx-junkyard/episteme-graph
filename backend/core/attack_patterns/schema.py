"""攻略の型のライブラリ — カードの欄の形・字数の上限・事実文の正本（§5.2）。

設計: ``docs/features/attack_pattern_library_design.md`` §5（カード）/ §8（読み時に導くもの）。

- カードの本文は ``library_entries.body.attack_card``。キーは ``strategy:{slug}``。
- ``obstacles`` は妨げの型のキーの列（0〜2 個・``other`` は置かない・空 = どの妨げにも使われる）。
- ``concession`` は手放すものの型のキー（ちょうど 1 つ・§3）。``concession_varies`` は真偽（§18.8）。
- ``concession == "nothing"`` のカードの ``pays_line`` は「何も手放さない」を含む（§5.2）。
- 一般の説明に内部 ID（``core.display_projection.INTERNAL_ID_TOKEN_RE``）・数値の断定（``3%`` 等）を書かない。
- ``intent``（伝えたい要点・起こしてはいけない誤解）は**画面に出さない**欄（``projection.HIDDEN_KEYS``）。

FastAPI / sqlalchemy / LLM を import しない。
"""

from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from core import display_projection as _dp
from core.attack_patterns import vocab

#: カードの文の欄 → 上限の字数（原案の書き手への指示 ``WRITER_BRIEF.md`` の上限に余白を足した値）。
TEXT_LIMITS: dict[str, int] = {
    "move_line": 60,
    "pays_line": 80,
    "tell_line": 70,
    "fails_when": 100,
}
NAME_MAX = 16
OBSTACLES_MAX = 2
#: ``nothing`` のカードの ``pays_line`` が含む語（§5.2）。
NOTHING_PHRASE = "何も手放さない"

ORIGIN_BUNDLED = "bundled"
ORIGIN_TEACHER = "teacher"
ORIGINS: tuple[str, ...] = (ORIGIN_BUNDLED, ORIGIN_TEACHER)

_NUMERIC_ASSERTION_RE = re.compile(r"\d+(\.\d+)?\s*[%％]")


def _check_text(value: Any, *, field: str, limit: int | None = None, required: bool = True) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise ValueError(f"{field} が空です")
    if limit is not None and len(text) > limit:
        raise ValueError(f"{field} が長すぎます（上限 {limit} 字）")
    if _dp.INTERNAL_ID_TOKEN_RE.search(text):
        raise ValueError(f"{field} に内部 ID の形の語があります")
    if _NUMERIC_ASSERTION_RE.search(text):
        raise ValueError(f"{field} に数値の断定があります")
    return text


class GeneralForm(BaseModel):
    """一般の形（任意・手法のカードと同じ形）。"""

    model_config = ConfigDict(extra="forbid")

    before: str = ""
    after: str = ""
    step_label: str = ""

    @model_validator(mode="after")
    def _non_empty(self) -> "GeneralForm":
        if not (self.before.strip() or self.after.strip()):
            raise ValueError("general_form は before か after のどちらかが要ります")
        return self


class Intent(BaseModel):
    """伝えたい要点・起こしてはいけない誤解（画面に出さない）。"""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    must: list[str] = Field(default_factory=list)
    not_: list[str] = Field(default_factory=list, alias="not")


class AttackCardBody(BaseModel):
    """``library_entries.body.attack_card`` の形（§5.2）。"""

    model_config = ConfigDict(extra="forbid")

    key: str
    obstacles: list[str] = Field(default_factory=list)
    concession: str
    concession_varies: bool
    move_line: str
    pays_line: str
    tell_line: str
    fails_when: str
    general_form: GeneralForm | None = None
    origin: str = ORIGIN_BUNDLED
    intent: Intent | None = None

    @model_validator(mode="after")
    def _check(self) -> "AttackCardBody":
        if vocab.parse_strategy_key(self.key) is None:
            raise ValueError(f"key は strategy:{{slug}} の形にしてください: {self.key}")
        if len(self.obstacles) > OBSTACLES_MAX:
            raise ValueError("obstacles は 2 つまでです")
        seen: list[str] = []
        for key in self.obstacles:
            k = str(key or "").strip()
            if vocab.obstacle_row(k) is None or k == vocab.OTHER:
                raise ValueError(f"obstacles が語彙に無い: {k}")
            if k in seen:
                raise ValueError(f"obstacles が重複: {k}")
            seen.append(k)
        self.obstacles = seen
        if vocab.concession_row(self.concession) is None:
            raise ValueError(f"concession が語彙に無い: {self.concession}")
        for field, limit in TEXT_LIMITS.items():
            setattr(self, field, _check_text(getattr(self, field), field=field, limit=limit))
        if self.concession == vocab.CONCESSION_NOTHING and NOTHING_PHRASE not in self.pays_line:
            raise ValueError("concession が nothing のカードの pays_line は「何も手放さない」を含めてください")
        if self.origin not in ORIGINS:
            raise ValueError(f"origin が語彙に無い: {self.origin}")
        return self


def validate_card_name(name: Any) -> str:
    return _check_text(name, field="name", limit=NAME_MAX)


def validate_attack_card_body(body: Any) -> dict:
    """``body.attack_card`` を検査して正規化した dict を返す（例外は ``ValueError``）。"""
    model = AttackCardBody.model_validate(body)
    return model.model_dump(mode="json", by_alias=True, exclude_none=True)


# ---------------------------------------------------------------------------
# 出所ラベル・事実文（固定文。件数を書かない = AK7）
# ---------------------------------------------------------------------------

STATUS_LABEL_CANDIDATE = "同梱予定の原案（未確認）"
STATUS_LABEL_CONFIRMED = "教員が確認"
STATUS_LABELS: dict[str, str] = {
    "candidate": STATUS_LABEL_CANDIDATE,
    "confirmed": STATUS_LABEL_CONFIRMED,
}

#: 手法からの逆引きの出所ラベル（§8・completion-defined-by-proxy の歯止め）。
REVERSE_LOOKUP_LABEL = "手法からの逆引き（論文の文との対応は未確認）"

FACT_CARD_UNAVAILABLE = "この攻略の型のカードはまだ取り込まれていません。"
FACT_CARD_KEY_UNKNOWN = "この形のキーの攻略の型のカードはありません。"
#: 攻略の表で、その妨げを主に扱うカードが 1 枚も無い行（Phase 1・現れる論文は Phase 2 の読み取りから出す）。
FACT_NO_CARD_FOR_OBSTACLE = "この妨げを主に扱う攻略の型のカードは、まだライブラリにありません。"
FACT_NO_CARDS = "攻略の型のカードはまだ取り込まれていません。"
FACT_NO_METHODS = "この攻略の型を実現する手法のカードはまだ結ばれていません。"
FACT_NO_ALTERNATIVES = "同じ妨げを主に扱う別の攻略の型のカードはまだありません。"
FACT_ANY_OBSTACLE = "この攻略の型は特定の妨げに限らず使われます。"
FACT_REVERSE_EMPTY = "この教材の式の手順から引ける手法のカードに、攻略の型が結ばれていません。"
FACT_REVERSE_NO_STEPS = "この教材には、手法のカードへ送れる式の手順の解析結果がありません。"
FACT_REVERSE_UNAVAILABLE = "手法からの逆引きを読み込めませんでした。"
FACT_READINGS_NOT_YET = "この論文の攻略の読み取りはまだありません。"


# --- Phase 2: 攻略の読み取り（§7・§8）---------------------------------------

#: 読み取りの状態の出所ラベル。
READING_STATUS_LABELS: dict[str, str] = {
    "candidate": "AI の読み取り（未確認）",
    "confirmed": "教員が確認",
    "dismissed": "見送り",
    "superseded": "置き換わった読み取り",
}
READING_ORIGIN_LABELS: dict[str, str] = {
    "ai_reading": "AI の読み取り",
    "teacher": "教員が作成",
}

FACT_OBSTACLE_NOT_STATED = "論文は妨げを文で述べていません（読み手の読み）。"
FACT_STRATEGY_UNDECIDED = "型は未定です。"
FACT_REFS_REPLACED = "元の文は解析のやり直しで置き換わりました。"
FACT_ORDER_UNDECIDED = "順は決められません。"
FACT_NO_CONFIRMED_READINGS = "この論文の確定した攻略の読み取りはまだありません。"
FACT_NO_PAPERS = "このコーパスの中では、この攻略の型の確定した読み取りを持つ論文はまだありません。"
FACT_NO_EXAMPLE_FOR_OBSTACLE = "このコーパスの中では例がありません。"
#: 開けない論文の確定した読み取りがあること（題・数は出さない）。段の**最後**に置く（開ける論文の行を先に — Y3）。
FACT_HIDDEN_PAPERS = "あなたが開けない論文にも、確定した読み取りがあります（題は出しません）。"
FACT_ABOUT_NOT_SPLIT = "対象は分かれていません。"
FACT_COMPARE_EMPTY = "このコーパスの中では、この条件に当たる確定した読み取りはまだありません。"
FACT_CONCESSION_FROM_CARD = "手放すものは攻略の型のカードのものです。"

# --- 教員・研究者の面の「候補（未確認）」の段（ks_loop 第 1 周 B5 / IK-1320）-------------------------
# 学習者向けの経路では使わない（AK-O1 = 学習者に届くのは確定だけ。ガードレールで固定）。
#: 確定の段と分けて並べる候補の段の見出し（出所の文を兼ねる）。
CANDIDATE_SECTION_LABEL = "候補（未確認）— AI の読み取りで、教員がまだ確かめていません"
#: 確定の段の見出し（候補の段と並べるときに区別する）。
CONFIRMED_SECTION_LABEL = "確定した読み取り"
FACT_NO_CONFIRMED_EXAMPLE_FOR_OBSTACLE = "このコーパスの中では、確定した例はまだありません（候補はあります）。"
FACT_NO_CONFIRMED_PAPERS_WITH_CANDIDATES = (
    "このコーパスの中では、この攻略の型の確定した読み取りを持つ論文はまだありません（候補はあります）。"
)
FACT_COMPARE_CONFIRMED_EMPTY = (
    "このコーパスの中では、この条件に当たる確定した読み取りはまだありません（候補はあります）。"
)
#: 2 本の論文の比較: どちらの論文の話かを題で言う（「この論文」と言わない）。
FACT_NO_CONFIRMED_READINGS_FOR_TEMPLATE = "「{title}」の確定した攻略の読み取りはまだありません。"
FACT_NO_CANDIDATE_READINGS_FOR_TEMPLATE = "「{title}」には、確定していない攻略の読み取りもありません。"
#: 題が引けないときの呼び名（A / B の札と同じ）。
PAPER_FALLBACK_NAMES: dict[str, str] = {"a": "論文 A", "b": "論文 B"}
#: 原文の逐語の範囲の言い方（主張の文は解析の書き換えのことがあるので、論文の文と分けて出す）。
SOURCE_QUOTE_LABELS: dict[str, str] = {
    "sentence": "原文（その文）",
    "paragraph": "原文（その文を含む段落）",
}
#: 段落の原文を当の文の前後で切ったときの省略の印（Y6）。
QUOTE_ELLIPSIS = "…"

# --- ks_loop 第 2 周（担当 Y・IK-1340〜1346）---------------------------------------------------
#: 妨げと手放したものに同じ文が結ばれた読み取りの、その文の役割の名前（Y8。空間の側と同じ文言）。
SAME_SENTENCE_ROLE_LABEL = "妨げであり手放したものでもある文"
#: 手放すものの型が「何も手放さない」なのに文が結ばれている読み取り（Y8。文は消さない・「手放した」と言わない）。
FACT_NOTHING_WITH_CLAIMS = "手放すものの型は「何も手放さない」ですが、この読み取りには次の文が結ばれています（型と文が食い違っています）。"
#: 確定の理由（監査の記録から読む・教員の面だけ — Y7）。
CONFIRM_REASON_LABEL = "確定の理由"
#: 2 本の論文の比較の「攻略」（Y1・Y5）。確定と候補を段で切らず、行の中で左右それぞれの確かさを言う。
COMPARE_ATTACKS_LABEL = (
    "攻略の読み取りで比べています。行ごとに、それぞれの論文の読み取りが確定か候補（未確認）かを示します。"
)
COMPARE_GROUP_LABELS: dict[str, str] = {
    "same_strategy": "同じ攻略の型",
    "same_obstacle": "同じ妨げに別の攻略",
    "a_only": "A だけ",
    "b_only": "B だけ",
}
#: 行の確かさ（数は出さない）。
COMPARE_SURE_LABELS: dict[str, str] = {
    "confirmed": "両方とも確定",
    "includes_candidate": "候補（未確認）を含む",
}
#: 片側の 1 項目の確かさ（読み取りの status が confirmed か、それ以外か。表にせず 2 語で持つ —
#: 同じキーの別の表（記号の概念の「確定済み」）と宛先が違うため）。
COMPARE_ENTRY_CONFIRMED_LABEL = "確定"
COMPARE_ENTRY_CANDIDATE_LABEL = "候補（未確認）"
FACT_NO_READINGS_FOR_TEMPLATE = "「{title}」には、攻略の読み取りがまだありません。"
FACT_COMPARE_NOTHING_SHARED = "この 2 本の読み取りの中では、同じ攻略の型も、同じ妨げへの別の攻略もありません。"
FACT_COMPARE_UNDECIDED_STRATEGY = "型が未定の読み取りは「同じ攻略の型」に数えていません。"

#: 手で作るときの選択肢（材料）を上限で切り詰めた（数は出さない）。
FACT_MATERIAL_TRUNCATED = "材料が多いため、一部の主張・手順は選択肢に入れていません。"

FACT_READINGS_SAVED = "攻略の読み取りの候補を保存しました。確かめてから確定してください。"
FACT_READINGS_NOTHING_NEW = "新しく保存する攻略の読み取りはありませんでした（同じ読み取りがすでにあるか、見送られています）。"
FACT_READINGS_NO_MATERIAL = "この教材には、攻略を読み取る材料（主張・式の手順の解析結果）がありません。"
FACT_READINGS_LLM_FAILED = "攻略の読み取りを作れませんでした。時間をおいてもう一度お試しください。"
FACT_READINGS_ALL_DROPPED = "AI の読み取りは、どれも材料の文で根拠を示せていなかったため、保存しませんでした。"
FACT_READINGS_SAVE_FAILED = "攻略の読み取りを保存できませんでした。"
FACT_READINGS_TRUNCATED = "材料が多いため、一部の主張・手順は読み取りの材料に入れていません。"
FACT_READINGS_COERCED = "語彙に無い妨げの型は「その他」として保存しました。"
FACT_READINGS_SUPERSEDED = "今回の読み取りに現れなかった前の候補は、置き換わった読み取りとして残しました。"


def reading_status_label(status: Any) -> str:
    return READING_STATUS_LABELS.get(str(status or "").strip(), "")


def reading_origin_label(origin: Any) -> str:
    return READING_ORIGIN_LABELS.get(str(origin or "").strip(), "")


def source_quote_label(scope: Any) -> str:
    return SOURCE_QUOTE_LABELS.get(str(scope or "").strip(), "")


def status_label_for(review_status: Any) -> str:
    return STATUS_LABELS.get(str(review_status or "").strip(), STATUS_LABEL_CANDIDATE)


__all__ = [
    "AttackCardBody",
    "FACT_ANY_OBSTACLE",
    "FACT_MATERIAL_TRUNCATED",
    "FACT_CARD_KEY_UNKNOWN",
    "FACT_CARD_UNAVAILABLE",
    "FACT_NO_ALTERNATIVES",
    "FACT_NO_CARDS",
    "FACT_NO_CARD_FOR_OBSTACLE",
    "FACT_NO_METHODS",
    "FACT_READINGS_NOT_YET",
    "FACT_REVERSE_EMPTY",
    "FACT_REVERSE_NO_STEPS",
    "FACT_REVERSE_UNAVAILABLE",
    "NAME_MAX",
    "NOTHING_PHRASE",
    "OBSTACLES_MAX",
    "ORIGINS",
    "REVERSE_LOOKUP_LABEL",
    "STATUS_LABELS",
    "TEXT_LIMITS",
    "status_label_for",
    "validate_attack_card_body",
    "validate_card_name",
]
