"""論文の図解 — 機械検査 V1〜V9（担当 B）。

設計: ``docs/features/paper_visual_explainer_design.md`` §7.1。

落ちた図は**その図だけ**捨て、理由を残す（warning-only の集め方 — 1 枚の失敗で他の図を巻き込まない）。

| # | 検査 | 落ちたとき |
|---|---|---|
| V1 | 型・役割・欄の語彙と上限（``schema``） | 図を捨てる |
| V2 | 持ち手が素材表に在る | 無い持ち手を外す。glance / premises 以外で出所が 0 なら捨てる |
| V3 | 小数と 3 桁以上の数が、出所の式の LaTeX か節の本文に逐語で在る | 図を捨てる |
| V4 | 出所の式が復元由来だけなら数値と式を載せない | range は捨てる・lanes の式を外す・印を付ける |
| V5 | 逐語引用が節の本文に在る | 引用を外す |
| V6 | かぎ括弧の中身が原文に在る | かぎ括弧だけ外す（文は残す） |
| V7 | 数式の制御綴りが出所の式・節に在る（組版の語は許可） | 図を捨てる |
| V8 | 内部 ID の形・禁止語が無い | 図を捨てる |
| V9 | 原稿に LaTeX・markdown が無く上限内 | 原稿だけ空にする |
| G | 一般的な説明（``general_note``）に数字・``$``・バックスラッシュが無く上限内 | 説明だけ空にする |

構成（v2・契約 §1）: ``section`` が欠けた・語彙外なら型から既定を当て（:func:`schema.default_section`）、
section の順（stage → term → question → mechanism → result → limits → summary）で安定ソートして
``order`` を振り直す。glance と premises は各 1 枚まで（超過分は理由つきで外す）。
絵の型の枚数は :func:`count_picture_plates` で数える（作り直しの判定は builder）。v3 の対象の像 14 種も
絵の型に数える。scene は 1 本に 1 枚まで（舞台の図）。舞台（stage）の区画では scene の代わりに
:data:`schema.STAGE_ALTERNATIVE_PLATE_TYPES`（nested_zoom・structure_web・apparatus・curved_space）を使ってよく、
これらは scene の 1 枚の数に入らない（scene と並んでも外さない）。
構成の規則のうち枚数で検査できるもの（同じ絵の型は 2 枚まで・mix_separate は 1 枚まで・文の箱は 2 枚まで・
stage が scene 以外の絵の型か）は :func:`composition_issues` が数え、builder が作り直しの理由に回す
（作り直しても残る違反では図を落とさない）。

内部 ID の語彙は ``core.display_projection`` の正本を import する（再定義しない）。
FastAPI / LLM を import しない。
"""

from __future__ import annotations

import copy
import re
import unicodedata
from typing import Any, Iterable, Mapping

from core.display_projection import INTERNAL_ID_TOKEN_RE, contains_pipeline_policy_token
from core.visual_explainer import schema
from core.visual_explainer.material import normalize_ws

# ---------------------------------------------------------------------------
# 語彙（禁止語）
# ---------------------------------------------------------------------------

#: PV10: 図・原稿で検証の状態を語らない。「確かめる」「検証」自体は禁止しない（方法の説明に要る）。
VERIFICATION_STATE_TERMS: tuple[str, ...] = (
    "確かめられた",
    "確かめられている",
    "確かめられていない",
    "検証済",
    "検証された",
    "検証されている",
    "検証されていない",
    "未検証",
    "検証記録",
    "立証された",
    "実証された",
    "証明された",
    "unverified",
    "has been verified",
    "was verified",
    "not verified",
    "untested",
)

#: SL1 の閉世界語彙で禁止される言い回し（正本は stakes ledger のガードレールと同じ並び）。
CLOSED_WORLD_DENYLIST: tuple[str, ...] = ("この分野では未検証", "誰も検証していない", "世界初", "未踏")


def _escalation_terms() -> tuple[str, ...]:
    """D層の煽り語彙（正本は discuss_opening の ``FORBIDDEN_PHRASES``）。読めなければ同じ並びに縮退。"""
    try:
        from episteme_graph.agents.discuss_opening.schema import FORBIDDEN_PHRASES

        return tuple(FORBIDDEN_PHRASES)
    except Exception:  # pragma: no cover - src/ が無い環境
        return ("疑え", "ノーベル賞", "危険地帯", "要注意ゾーン", "崩壊させよ")


def forbidden_terms() -> tuple[str, ...]:
    return VERIFICATION_STATE_TERMS + CLOSED_WORLD_DENYLIST + _escalation_terms()


#: 記号ではない組版の制御綴り（V7 の許可リスト）。正本は A層 equation_semantics の
#: ``_LATEX_NON_SYMBOL_TOKENS``（``theory_modules.schema._latex_token_sets`` 経由）。足りない
#: 関係記号・大きさの語だけをここで足す。
_EXTRA_TYPOGRAPHIC = frozenset({
    "lesssim", "gtrsim", "le", "ge", "ne", "ll", "gg", "lt", "gt", "displaystyle", "textstyle",
    "big", "Big", "bigg", "Bigg", "bigl", "bigr", "Bigl", "Bigr", "biggl", "biggr",
    "textit", "mathsf", "mathtt", "rm", "bf", "it", "prime", "ast", "star", "circ",
    "cdotp", "colon", "mid", "in", "notin", "subset", "subseteq", "cup", "cap", "forall", "exists",
    "longrightarrow", "mapsto", "Leftrightarrow", "leftrightarrow", "uparrow", "downarrow",
    "widehat", "widetilde", "overrightarrow", "dagger", "emptyset",
    "quad", "qquad", "mathrm", "operatorname", "frac", "dfrac", "tfrac", "binom", "boldsymbol", "bm",
    "lbrace", "rbrace", "vert", "Vert",
})


def typographic_control_words() -> frozenset[str]:
    try:
        from core.theory_modules.schema import _latex_token_sets

        non_symbol, _greek = _latex_token_sets()
    except Exception:  # pragma: no cover
        non_symbol = frozenset()
    return frozenset(non_symbol) | _EXTRA_TYPOGRAPHIC


# ---------------------------------------------------------------------------
# 理由（教員に見せる日本語の事実文・数値なし）
# ---------------------------------------------------------------------------

REASON_V1 = "図の型・欄の形が決まりに合いませんでした。"
REASON_V2 = "出所に挙げた項目が素材表に見つかりませんでした。"
REASON_V3 = "素材の式と本文に書かれていない数値が図に含まれていました。"
REASON_V4 = "数値の範囲の図が、復元由来の式だけを出所にしていました。"
REASON_V7 = "素材の式に現れない記号が図の数式に含まれていました。"
REASON_V8_ID = "内部の識別子が図の文字に含まれていました。"
REASON_V8_TERM = "検証の状態や煽りの言い回しが図の文字に含まれていました。"
REASON_LIMIT = "図の枚数の上限を超えたため外しました。"
REASON_DUPLICATE_GLANCE = "一望の図（glance）が重なっていたため外しました。"
REASON_DUPLICATE_PREMISES = "前提の図（premises）が重なっていたため外しました。"
REASON_DUPLICATE_SCENE = "舞台の図（scene）は 1 本に 1 枚だけのため、2 枚目以降を外しました。"
REASON_V8_BACKSTAGE = "解析・検査の事情や仕様の欄名が図の文字に含まれていました。"

#: 出所が 0 でもよい型（一望と前提は論文全体についての図）。
SOURCELESS_TYPES = frozenset({schema.PLATE_TYPE_GLANCE, schema.PLATE_TYPE_PREMISES})

# ---------------------------------------------------------------------------
# 文字列の走査
# ---------------------------------------------------------------------------


def iter_strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for v in value.values():
            yield from iter_strings(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from iter_strings(v)


def _map_strings(value: Any, fn) -> Any:
    if isinstance(value, str):
        return fn(value)
    if isinstance(value, Mapping):
        return {k: _map_strings(v, fn) for k, v in value.items()}
    if isinstance(value, list):
        return [_map_strings(v, fn) for v in value]
    return value


def plate_visible_strings(plate: Mapping[str, Any]) -> list[str]:
    """図の可視テキスト（題・仕様の文字・説明文・原稿・注記）。"""
    out: list[str] = []
    for key in ("title", "caption", "narration", "general_note"):
        text = plate.get(key)
        if isinstance(text, str) and text.strip():
            out.append(text)
    if schema.is_freeform_type(plate.get("plate_type")):
        # 自由描画: マークアップではなく、図の中の文字と「描かれているもの」の説明だけを可視テキストとする。
        from core.visual_explainer.freeform import svg_texts

        spec = plate.get("spec") if isinstance(plate.get("spec"), Mapping) else {}
        out.extend(s for s in [str(spec.get("alt") or "")] + svg_texts(spec.get("svg")) if s.strip())
    else:
        out.extend(s for s in iter_strings(plate.get("spec")) if s.strip())
    out.extend(s for s in iter_strings(plate.get("notes")) if s.strip())
    out.extend(s for s in overlay_texts(plate.get("overlay")) if s.strip())
    return out


def overlay_texts(overlay: Any) -> list[str]:
    """札（overlay・v4）の可視の文字（label と line。target は部品キー・tag は語彙なので見ない）。"""
    if not isinstance(overlay, Mapping):
        return []
    out: list[str] = []
    for item in overlay.get("items") or []:
        if isinstance(item, Mapping):
            out.extend(t for t in (item.get("label"), item.get("line")) if isinstance(t, str))
    return out


def plate_visible_text(plate: Mapping[str, Any]) -> str:
    return "\n".join(plate_visible_strings(plate))


# ---------------------------------------------------------------------------
# 数値（V3）
# ---------------------------------------------------------------------------

_NUMBER_RE = re.compile(r"(?<![0-9.])(?:[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)?)")
_COUNT_RE = re.compile(r"(?:[0-9]+|[一二三四五六七八九十]+)\s*(?:本|個|枚|つ)")


def _normalize_number(token: str) -> str:
    text = token.replace(",", "")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    text = text.lstrip("0") or "0"
    if text.startswith("."):
        text = "0" + text
    return text


def _nfkc(text: str) -> str:
    return unicodedata.normalize("NFKC", text or "").replace("−", "-")


def number_tokens(text: str) -> list[str]:
    """文字列の数のトークン（正規化済み。符号は落とす）。"""
    return [_normalize_number(m.group(0)) for m in _NUMBER_RE.finditer(_nfkc(text))]


def needs_number_check(token: str) -> bool:
    """V3 の対象: 小数と 3 桁以上の整数（20 以下の整数は数え上げとして外す）。"""
    if "." in token:
        return True
    return len(token) >= 3


def _format_number(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""
    if number.is_integer():
        return str(int(number))
    return _normalize_number(repr(number))


def spec_number_claims(plate_type: str, spec: Mapping[str, Any]) -> list[str]:
    """仕様の数値欄のうち、論文の数値として照合するもの（軸の両端・目盛は描画の都合なので外す）。

    ``fraction_bars`` の ``value`` は素材の値なので照合する（``value_text`` は文字の欄として照合される）。
    """
    if plate_type == schema.PLATE_TYPE_FRACTION_BARS:
        bars = [b for b in (spec.get("bars") or []) if isinstance(b, Mapping)]
        return [t for t in (_format_number(b.get("value")) for b in bars) if t]
    if plate_type != schema.PLATE_TYPE_RANGE:
        return []
    values: list[Any] = []
    box = spec.get("box") if isinstance(spec.get("box"), Mapping) else {}
    values.extend(box.get("x") or [])
    values.extend(box.get("y") or [])
    reference = spec.get("reference") if isinstance(spec.get("reference"), Mapping) else {}
    values.extend(v for v in (reference.get("x"), reference.get("y")) if v is not None)
    for item in spec.get("excluded") or []:
        if isinstance(item, Mapping):
            values.append(item.get("value"))
    return [t for t in (_format_number(v) for v in values) if t]


# ---------------------------------------------------------------------------
# 逐語（V5・V6）
# ---------------------------------------------------------------------------


def _ws(text: Any) -> str:
    return normalize_ws(_nfkc(str(text or "")))


def quote_in_original(quote: Any, material: Mapping[str, Any]) -> bool:
    """逐語引用が原文（節の本文・式の LaTeX・主張の逐語根拠）に在るか（空白の違いは正規化）。"""
    q = _ws(quote)
    if not q:
        return False
    return q in _ws(material.get("original_text"))


def section_of_quote(quote: Any, material: Mapping[str, Any]) -> str:
    """引用が在る節（最初に見つかった節。無ければ ""）。"""
    q = _ws(quote)
    if not q:
        return ""
    for sid, section in (material.get("sections") or {}).items():
        if q in _ws(section.get("full_text")):
            return sid
    return ""


_BRACKET_RE = re.compile(r"「([^「」]*)」")


def unbracket_unquoted(text: str, haystack_norm: str) -> str:
    """V6: かぎ括弧の中身が原文に逐語で無ければ、かぎ括弧だけ外す（文は残す）。"""

    def _replace(match: "re.Match[str]") -> str:
        inner = match.group(1)
        if inner.strip() and _ws(inner) in haystack_norm:
            return match.group(0)
        return inner

    return _BRACKET_RE.sub(_replace, text)


# ---------------------------------------------------------------------------
# 数式（V7）
# ---------------------------------------------------------------------------

_CONTROL_WORD_RE = re.compile(r"\\([A-Za-z]+)")
_MATH_SPAN_RE = re.compile(r"\$([^$]+)\$")
_LATEX_FIELD_NAMES = frozenset({"latex", "symbol"})


def plate_math_strings(plate: Mapping[str, Any]) -> list[str]:
    """図の数式（``$…$`` の中身と、``latex`` / ``symbol`` の欄）。"""
    out: list[str] = []

    def _walk(value: Any, key: str = "") -> None:
        if isinstance(value, str):
            if key in _LATEX_FIELD_NAMES:
                out.append(value)
            out.extend(m.group(1) for m in _MATH_SPAN_RE.finditer(value))
        elif isinstance(value, Mapping):
            for k, v in value.items():
                _walk(v, str(k))
        elif isinstance(value, list):
            for v in value:
                _walk(v, key)

    for key in ("title", "caption", "narration", "general_note", "notes", "spec"):
        _walk(plate.get(key), key)
    for text in overlay_texts(plate.get("overlay")):
        _walk(text)
    return out


def control_words(text: str) -> set[str]:
    return {m.group(1) for m in _CONTROL_WORD_RE.finditer(text or "")}


# ---------------------------------------------------------------------------
# 原稿（V9）
# ---------------------------------------------------------------------------

_NARRATION_LATEX_RE = re.compile(r"\$|\\[A-Za-z]+|\^\{|_\{")
_NARRATION_MARKDOWN_RE = re.compile(r"\*\*|`|^\s*#|^\s*[-*]\s|\[[^\]]*\]\([^)]*\)", re.MULTILINE)


def narration_ok(text: Any) -> bool:
    value = str(text or "")
    if not value.strip():
        return True
    if len(value) > schema.NARRATION_MAX_CHARS:
        return False
    if _NARRATION_LATEX_RE.search(value) or _NARRATION_MARKDOWN_RE.search(value):
        return False
    return True


# ---------------------------------------------------------------------------
# 一般的な説明（general_note）と構成（section）
# ---------------------------------------------------------------------------

#: 一般的な説明に入れてはならない文字（数字は半角・全角・漢数字以外のアラビア数字、``$``・バックスラッシュ）。
_GENERAL_NOTE_BANNED_RE = re.compile(r"[0-9０-９$＄\\＼]")


def general_note_ok(text: Any) -> bool:
    """一般的な説明に数字（半角・全角のアラビア数字）・``$``・バックスラッシュが無く上限内か。"""
    value = str(text or "")
    if not value.strip():
        return True
    if len(value) > schema.GENERAL_NOTE_MAX_CHARS:
        return False
    return not _GENERAL_NOTE_BANNED_RE.search(value)


def normalize_section(section: Any, plate_type: Any) -> str:
    value = str(section or "").strip()
    if value in schema.PLATE_SECTIONS:
        return value
    return schema.default_section(str(plate_type or ""))


_SECTION_RANK = {name: i for i, name in enumerate(schema.PLATE_SECTIONS)}
#: 枚数の上限で外すとき最後まで残す節（構成の骨）。
_KEEP_ON_LIMIT = frozenset({"stage", "limits", "summary"})


#: 解析・検査の事情を述べる言い回し（notes の行を捨てる用途だけ。「素材」が論文の主題の語でありうるので、
#: 語そのものではなく固定の句に一致するときだけ）。
BACKSTAGE_NOTE_PHRASES: tuple[str, ...] = ("素材では", "素材に", "素材の式", "素材表", "素材の本文", "素材の節")
#: 図・仕様の欄名のうち、文字に現れたら欄名の混入とみなすもの（英小文字の識別子）。
#: 2 字以下の名前（``x`` / ``y``）は記号と区別できないので外す。英語で生成する図では、英単語と
#: 重なる 1 語の欄名（``conditions`` など）は外し、``_`` を含む欄名だけを見る（普通の英文の誤検出を防ぐ）。
_FIELD_NAME_RE_CACHE: dict[str, "re.Pattern[str]"] = {}


def _field_name_pattern(language: str) -> "re.Pattern[str]":
    key = "en" if language == "en" else "ja"
    if key not in _FIELD_NAME_RE_CACHE:
        names = schema.iter_field_names() | {"spec", schema.SPEC_KEY}
        names = {n for n in names if len(n) > 2 and re.fullmatch(r"[a-z][a-z0-9_]*", n)}
        if key == "en":
            names = {n for n in names if "_" in n}
        else:
            # 対象の像の型（v3）だけが持つ 1 語の欄名（core / box / wave / path / mass / region …）は、論文の語として
            # 日本語の図にも現れるので見ない（設計書 §19）。それ以前からある欄名と ``_`` を含む欄名は従来どおり見る。
            older: set[str] = {"spec", schema.SPEC_KEY}
            for plate_type, model in schema.SPEC_MODELS.items():
                if plate_type not in schema.OBJECT_IMAGE_PLATE_TYPES:
                    older |= schema.iter_field_names(model)
            for model in (schema.PlateDraft, schema.PlateDraftLLM, schema.PlatesLLMOutput, schema.ReviewLLMOutput):
                older |= {n for n in model.model_fields}
            names = {n for n in names if "_" in n or n in older}
        alternation = "|".join(sorted((re.escape(n) for n in names), key=len, reverse=True))
        _FIELD_NAME_RE_CACHE[key] = re.compile(rf"(?<![A-Za-z0-9_])(?:{alternation})(?![A-Za-z0-9_])")
    return _FIELD_NAME_RE_CACHE[key]


def has_backstage_text(text: Any, *, language: str = "ja", note: bool = False) -> bool:
    """学習者向けでない文字を含むか。``$…$`` の中は数式なので見ない。

    仕様の欄名（完全一致）はどの欄でも見る。解析の事情の言い回し（:data:`BACKSTAGE_NOTE_PHRASES`）は
    ``note=True``（notes の行）のときだけ見る。
    """
    value = _MATH_SPAN_RE.sub(" ", str(text or ""))
    if note and any(phrase in value for phrase in BACKSTAGE_NOTE_PHRASES):
        return True
    return bool(_field_name_pattern(language).search(value))


def _literal_field_names() -> frozenset[str]:
    """仕様のうち閉じた語彙（Literal）の欄の名前（値は描画の指定で、文字として見せない）。"""
    import typing

    names: set[str] = set()
    seen: set[type] = set()
    stack = list(schema.SPEC_MODELS.values())
    while stack:
        model = stack.pop()
        if model in seen:
            continue
        seen.add(model)
        for name, info in model.model_fields.items():
            if typing.get_origin(info.annotation) is typing.Literal:
                names.add(name)
            stack.extend(schema._nested_models(info.annotation))
    return frozenset(names)


_LITERAL_FIELDS = _literal_field_names()


def _backstage_strings(plate: Mapping[str, Any]) -> Iterable[str]:
    """notes 以外の可視テキスト（latex / symbol の欄は数式、Literal の欄は描画の指定なので見ない）。"""
    for key in ("title", "caption", "narration", "general_note"):
        text = plate.get(key)
        if isinstance(text, str):
            yield text

    def _walk(value: Any, field: str = "") -> Iterable[str]:
        if isinstance(value, str):
            if field not in _LATEX_FIELD_NAMES and field not in _LITERAL_FIELDS:
                yield value
        elif isinstance(value, Mapping):
            for k, v in value.items():
                yield from _walk(v, str(k))
        elif isinstance(value, list):
            for v in value:
                yield from _walk(v, field)

    yield from _walk(plate.get("spec"))
    yield from overlay_texts(plate.get("overlay"))


def count_text_box_plates(plates: Iterable[Mapping[str, Any]]) -> int:
    """文の箱の型（glance・premises・chain・lanes・comparison）の枚数（range は数えない）。"""
    boxes = set(schema.TEXT_PLATE_TYPES) - {schema.PLATE_TYPE_RANGE}
    return sum(1 for p in plates or [] if str(p.get("plate_type") or "") in boxes)


def count_picture_plates(plates: Iterable[Mapping[str, Any]]) -> int:
    """絵の型（:data:`schema.PICTURE_PLATE_TYPES`）の図の枚数。"""
    return sum(1 for p in plates or [] if schema.is_picture_type(p.get("plate_type")))


#: 構成の検査（契約 pv_v3 D・pv_v4 §3〜§4）の理由の語。builder が作り直し（修復）の理由に回す。違反が
#: 作り直しても残る図は落とさず通す（ここは図を落とさない — 数えるだけ）。
COMPOSITION_SAME_TYPE = "same_picture_type_over"
COMPOSITION_MIX_SEPARATE = "mix_separate_over"
COMPOSITION_TEXT_BOXES = "text_boxes_over"
COMPOSITION_STAGE = "stage_not_object_image"
COMPOSITION_GLANCE_WITH_PINS = "glance_with_pins"
COMPOSITION_MIX_IN_QUESTION_RESULT = "mix_separate_in_question_or_result"
COMPOSITION_PEAKS_INDISTINCT = "peaks_indistinct"
COMPOSITION_DECAY_EMPTY_PARTS = "particle_decay_empty_parts"
COMPOSITION_ELIMINATION = "elimination_over"
COMPOSITION_SCALE_LAYERS = "scale_layers_over"
COMPOSITION_PEAKS_AGREEMENT = "peaks_agreement_mismatch"
COMPOSITION_MODEL_KNOBS = "model_knobs_over"
COMPOSITION_MODEL_KNOBS_IN_QUESTION = "model_knobs_in_question_or_result"
COMPOSITION_SUMMARY_WITHOUT_PINS = "summary_without_pins"
COMPOSITION_LIMITS_WITHOUT_SCOPE = "limits_without_scope"
COMPOSITION_POSITION_WORDS = "narration_position_words"
COMPOSITION_MISSING_OVERLAY_WORDS = "narration_mentions_missing_overlay"
COMPOSITION_SUMMARY_MISSING = "summary_missing"
COMPOSITION_SAME_TYPE_WITH_OVERLAY = "same_picture_type_with_overlay_over"
COMPOSITION_FIELD_MAP = "field_map_over"
COMPOSITION_PINS_DUPLICATE_TARGET = "pins_duplicate_target"
COMPOSITION_MESH_FLAT = "mesh_scales_flat"
COMPOSITION_COMPARISON_INDISTINCT = "comparison_indistinct"
COMPOSITION_ABBREVIATION_REPEATED = "abbreviation_repeated"
COMPOSITION_RESULT_LABEL_UNDEFINED = "result_label_undefined"
COMPOSITION_QUESTION_FORK_MISSING = "question_fork_missing"
COMPOSITION_SCOPE_COVERS_ALL = "scope_covers_all"
COMPOSITION_STAGE_MOTIVATION = "stage_motivation_missing"
COMPOSITION_QUESTION_FORK_OVER = "question_fork_over"
COMPOSITION_OVERLAY_NARRATION_META = "overlay_narration_meta"
COMPOSITION_OVERLAY_TEXT_LONG = "overlay_text_too_long"
COMPOSITION_PINS_ON_SIBLINGS = "pins_on_siblings"
COMPOSITION_ELIMINATION_LABEL_LONG = "elimination_label_too_long"
COMPOSITION_MODEL_KNOBS_TOO_MANY = "model_knobs_too_many_knobs"
COMPOSITION_STOCK_PHRASE = "stock_phrase_repeated"
COMPOSITION_KEY_TERM_UNDEFINED = "key_term_undefined"
COMPOSITION_RESULT_LACKS_KEY_TERMS = "result_lacks_key_terms"
COMPOSITION_RESULT_MEANING_MISSING = "result_meaning_missing"
COMPOSITION_NEAR_DUPLICATE = "near_duplicate_picture"
COMPOSITION_SINGLE_PICTURE_OVER = "single_picture_type_over"
COMPOSITION_PINS_MISSING_TAG = "pins_missing_tag"
COMPOSITION_RELATION_CONFLICT = "relation_narration_conflict"
COMPOSITION_QUESTION_SHOWS_ANSWER = "question_shows_answer"
COMPOSITION_KANJI_DECIMAL = "kanji_decimal_in_narration"
COMPOSITION_ISSUES: tuple[str, ...] = (
    COMPOSITION_SAME_TYPE,
    COMPOSITION_MIX_SEPARATE,
    COMPOSITION_TEXT_BOXES,
    COMPOSITION_STAGE,
    COMPOSITION_GLANCE_WITH_PINS,
    COMPOSITION_MIX_IN_QUESTION_RESULT,
    COMPOSITION_PEAKS_INDISTINCT,
    COMPOSITION_DECAY_EMPTY_PARTS,
    COMPOSITION_ELIMINATION,
    COMPOSITION_SCALE_LAYERS,
    COMPOSITION_PEAKS_AGREEMENT,
    COMPOSITION_MODEL_KNOBS,
    COMPOSITION_MODEL_KNOBS_IN_QUESTION,
    COMPOSITION_SUMMARY_WITHOUT_PINS,
    COMPOSITION_LIMITS_WITHOUT_SCOPE,
    COMPOSITION_POSITION_WORDS,
    COMPOSITION_MISSING_OVERLAY_WORDS,
    COMPOSITION_SUMMARY_MISSING,
    COMPOSITION_SAME_TYPE_WITH_OVERLAY,
    COMPOSITION_FIELD_MAP,
    COMPOSITION_PINS_DUPLICATE_TARGET,
    COMPOSITION_MESH_FLAT,
    COMPOSITION_COMPARISON_INDISTINCT,
    COMPOSITION_ABBREVIATION_REPEATED,
    COMPOSITION_RESULT_LABEL_UNDEFINED,
    COMPOSITION_SCOPE_COVERS_ALL,
    COMPOSITION_STAGE_MOTIVATION,
    COMPOSITION_QUESTION_FORK_OVER,
    COMPOSITION_OVERLAY_NARRATION_META,
    COMPOSITION_OVERLAY_TEXT_LONG,
    COMPOSITION_PINS_ON_SIBLINGS,
    COMPOSITION_ELIMINATION_LABEL_LONG,
    COMPOSITION_MODEL_KNOBS_TOO_MANY,
    COMPOSITION_STOCK_PHRASE,
    COMPOSITION_KEY_TERM_UNDEFINED,
    COMPOSITION_RESULT_LACKS_KEY_TERMS,
    COMPOSITION_RESULT_MEANING_MISSING,
    COMPOSITION_NEAR_DUPLICATE,
    COMPOSITION_SINGLE_PICTURE_OVER,
    COMPOSITION_PINS_MISSING_TAG,
    COMPOSITION_RELATION_CONFLICT,
    COMPOSITION_QUESTION_SHOWS_ANSWER,
    COMPOSITION_KANJI_DECIMAL,
)

#: relation と原稿・題・説明文の語の食い違い（12 周目: 絵と字幕が逆を言う結果の図）。relation → 食い違う言い方。
#: 否定形（「食い違わない」「ずれない」）は肯定の語に当たらないよう、肯定の語は終止・連体の形で持つ。
RELATION_CONFLICT_WORDS: dict[str, tuple[str, ...]] = {
    "narrower": ("狭まらな", "限定的", "ほぼ変わらな", "大きくは"),
    "slightly_narrower": ("大きく狭ま", "はっきり狭ま", "大幅"),
    "agrees": ("大きく狭ま", "はっきり狭ま", "大幅", "食い違う", "食い違って", "ずれる", "ずれて", "外れる", "外れて"),
    "shifted_higher": ("小さい側", "小さい方へ", "食い違わな", "両立", "整合", "一致"),
    "shifted_lower": ("大きい側", "大きい方へ", "食い違わな", "両立", "整合", "一致"),
    "shifted": ("食い違わな", "両立", "整合", "一致"),
    "smaller": ("狭まらな", "限定的", "ほぼ変わらな", "大きくは"),
    "slightly_smaller": ("大きく狭ま", "はっきり狭ま", "大幅"),
}
_SHIFTED_LOWER_RE = re.compile(r"大きい[^。、]{0,6}へずれ")
#: 原稿の漢数字の小数（「〇点六」「一点五」）。字幕にそのまま出るので算用数字で書かせる。
_KANJI_DECIMAL_RE = re.compile(r"[〇零一二三四五六七八九十]+点[〇零一二三四五六七八九]")
#: 問いの図に描いてはいけない「答え」の関係（結果の値・結論）。
_ANSWER_RELATIONS = frozenset(
    {"agrees", "shifted_higher", "shifted_lower", "narrower", "slightly_narrower", "wider", "shifted", "smaller",
     "slightly_smaller", "larger"}
)


def _plate_relations(plate: Mapping[str, Any]) -> list[str]:
    spec = plate.get("spec") if isinstance(plate.get("spec"), Mapping) else {}
    if plate.get("plate_type") == schema.PLATE_TYPE_PROJECTION_SHADOW:
        # 影の山のずれの向きは peaks の shifted_higher / shifted_lower と同じ言葉で検査する（問いの図の答えにもなる）。
        if spec.get("shift") != "shifted":
            return []
        return ["shifted_higher" if spec.get("shift_direction") == "higher" else "shifted_lower"]
    field = {"peaks": "peaks", "plane_regions": "regions"}.get(str(plate.get("plate_type") or ""))
    if not field:
        return []
    return [str(x.get("relation") or "unrelated") for x in spec.get(field) or [] if isinstance(x, Mapping)]


#: 文の中の「ずれる」言い方（否定形は除く）と「重なる・合う」言い方。山ごとの突き合わせに使う（13 周目）。
_SHIFT_SAY_RE = re.compile(r"(?:ずれ|外れ)(?!な|ず|ません)")
_AGREE_SAY_RE = re.compile(r"ずれない|ずれず|ずれません|合う|合って|重なる|重なり|重なっ|抑えられ|一致|両立")
_UP_SAY_RE = re.compile(r"大きい(?:側|方)")
_DOWN_SAY_RE = re.compile(r"小さい(?:側|方)")
_LABEL_SPLIT_RE = re.compile(r"[のでをがはと、・\s（）()「」]")


def _item_keys(label: str) -> list[str]:
    """山・領域のラベルから、文の中で探す語（ラベルの中心と、その先頭の語）。"""
    core = _label_core(label)
    keys = [core] if core else []
    head = next((w for w in _LABEL_SPLIT_RE.split(core) if len(w) >= 2), "")
    if head and head not in keys:
        keys.append(head)
    return keys


def _sentences(text: str) -> list[str]:
    return [p.strip() for p in _SENTENCE_SPLIT_RE.split(str(text or "")) if p.strip()]


def per_item_relation_conflicts(plate: Mapping[str, Any]) -> list[str]:
    """山・領域ごとに、その山のラベル（か主な語）が出てくる文と relation を突き合わせた食い違い。

    - その山のラベルが出る文に「ずれ／外れ」（否定形を除く）があるのに relation が baseline / agrees
    - 「ずれない／合う／重なる／抑えられる」があるのに relation が shifted_*（領域は shifted）
    - 「大きい側／大きい方」なのに shifted_lower、「小さい側／小さい方」なのに shifted_higher
    文は原稿・題・説明文。ほかの山のラベルが自分のラベルを含むとき（「Mpc」と「Mpc/h」）は、長い方を先に
    取り除いてから探す。返すのは「『ラベル』: 語」の形の短い文（作り直しの理由と機械の指摘で名指しする）。
    """
    spec = plate.get("spec") if isinstance(plate.get("spec"), Mapping) else {}
    field = {"peaks": "peaks", "plane_regions": "regions"}.get(str(plate.get("plate_type") or ""))
    if not field:
        return []
    items = [x for x in spec.get(field) or [] if isinstance(x, Mapping)]
    if len(items) < 2 or all(str(x.get("relation") or "unrelated") == "unrelated" for x in items):
        return []
    keyed = [(x, _item_keys(str(x.get("label") or ""))) for x in items]
    all_keys = sorted({k for _x, ks in keyed for k in ks}, key=len, reverse=True)
    text_sentences = []
    for key in ("title", "caption", "narration"):
        text_sentences.extend(_sentences(str(plate.get(key) or "")))
    found: list[str] = []
    for sentence in text_sentences:
        for item, keys in keyed:
            longer = [k for k in all_keys if k not in keys and any(mine in k for mine in keys)]
            masked = sentence
            for k in longer:
                masked = masked.replace(k, " ")
            if not any(k and k in masked for k in keys):
                continue
            rel = str(item.get("relation") or "unrelated")
            if rel == "unrelated":
                continue
            label = str(item.get("label") or "")
            words: list[str] = []
            if rel in ("baseline", "agrees"):
                m = _SHIFT_SAY_RE.search(masked)
                if m:
                    words.append(m.group(0))
            if rel.startswith("shifted"):
                m = _AGREE_SAY_RE.search(masked)
                if m:
                    words.append(m.group(0))
            if rel == "shifted_lower":
                m = _UP_SAY_RE.search(masked)
                if m:
                    words.append(m.group(0))
            if rel == "shifted_higher":
                m = _DOWN_SAY_RE.search(masked)
                if m:
                    words.append(m.group(0))
            for word in words:
                text = f"「{label}」: {word}"
                if text not in found:
                    found.append(text)
    return found


def relation_conflicts(plates: Iterable[Mapping[str, Any]]) -> list[str]:
    """relation と原稿・題・説明文の語が食い違う言い方（語を名指しするために返す）。

    図全体の言い方の検査に加え、山・領域ごとの文の突き合わせ（:func:`per_item_relation_conflicts`）の結果も返す。
    """
    found: list[str] = []
    for plate in plates or []:
        if not isinstance(plate, Mapping):
            continue
        for item in per_item_relation_conflicts(plate):
            if item not in found:
                found.append(item)
        relations = set(_plate_relations(plate)) - {"unrelated", "baseline"}
        if not relations:
            continue
        text = "".join(str(plate.get(k) or "") for k in ("narration", "title", "caption"))
        for rel in sorted(relations):
            for word in RELATION_CONFLICT_WORDS.get(rel, ()):
                if word in text and word not in found:
                    found.append(word)
            if rel == "shifted_lower":
                m = _SHIFTED_LOWER_RE.search(text)
                if m and m.group(0) not in found and not any(w in m.group(0) for w in found):
                    found.append(m.group(0))
    return found


def _question_shows_answer(plate: Mapping[str, Any]) -> bool:
    if plate.get("section") != "question":
        return False
    if set(_plate_relations(plate)) & _ANSWER_RELATIONS:
        return True
    spec = plate.get("spec") if isinstance(plate.get("spec"), Mapping) else {}
    return plate.get("plate_type") == schema.PLATE_TYPE_QUESTION_FORK and spec.get("outcome") in (
        "narrows", "supports_one"
    )

#: 結果の図の原稿の最後の文に要る、評価の語（だから何が良くなった／何がまだ決まらない — 11 周目）。
RESULT_MEANING_WORDS: tuple[str, ...] = (
    "できる", "できない", "できま", "できず", "決まる", "決まら", "決ま", "残る", "残ら", "抑え", "変わらない", "変わら",
    "課題", "安心", "良くな", "改善", "まだ", "確かめられ", "分かっ", "わかっ", "見分けられ",
    "分かり", "わかり", "分かる", "わかる", "ようにな",
)
#: 「だから」「これで」などで受けた可能の言い切り（「候補から外せます」「過去へたどれる」）。受ける語が無い文では、
#: 「調べます」「比べます」のような手順の文と形で区別できないので数えない（IK-1472）。
_RESULT_CONCLUSION_RE = re.compile(
    r"^(?:だから|これで|これにより|このため|そのため|つまり|したがって).*[えけげせてねべめれ](?:る|ます|ません|ない)"
)
#: 1 本 1 枚までの絵の型のうち、ここで数える型（11 周目: 濃淡と点の 2 枚組・観測者中心の球の使い回し）。
SINGLE_PICTURE_TYPES: tuple[str, ...] = ("scatter_pair", "sky_shells", "peaks")
#: 札なしの同じ型の 2 枚の図で、ラベルの文字がこの割合以上同じなら使い回しとみなす。
NEAR_DUPLICATE_RATIO = 0.7
#: 札の文の近さ（正規化した文字列の類似度）。この値以上なら同じ札とみなして 2 枚目以降を落とす。
OVERLAY_SIMILAR_RATIO = 0.8
#: pins の 3 つの tag の日本語（作り直しの理由で名指しする）。
PIN_TAG_NAMES: dict[str, str] = {"question": "問い", "method": "やり方", "finding": "分かったこと"}
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[。！？!?])")


def _last_sentence(text: str) -> str:
    parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(str(text or "")) if p.strip()]
    return parts[-1] if parts else ""


def _result_meaning_missing(plate: Mapping[str, Any]) -> bool:
    if plate.get("section") != "result":
        return False
    narration = str(plate.get("narration") or "")
    if not narration.strip():
        return False
    last = _last_sentence(narration)
    return not any(w in last for w in RESULT_MEANING_WORDS) and not _RESULT_CONCLUSION_RE.search(last)


def _spec_label_set(plate: Mapping[str, Any]) -> set[str]:
    return {_ws(t) for t in _backstage_spec_strings(plate.get("spec")) if _ws(t)}


def _backstage_spec_strings(spec: Any) -> list[str]:
    """仕様の文字の欄（閉じた語彙の欄と数式の欄は除く）。"""
    out: list[str] = []

    def _walk(value: Any, field: str = "") -> None:
        if isinstance(value, str):
            if field not in _LATEX_FIELD_NAMES and field not in _LITERAL_FIELDS:
                out.append(value)
        elif isinstance(value, Mapping):
            for k, v in value.items():
                _walk(v, str(k))
        elif isinstance(value, list):
            for v in value:
                _walk(v, field)

    _walk(spec)
    return out


def _is_fork_answer_pair(a: Mapping[str, Any], b: Mapping[str, Any]) -> bool:
    """分かれ道の絵を、舞台か問いで出し、結果で ``outcome`` を変えて答えとして出し直した組
    （``prompt.RULE_QUESTION_FORK`` が認める再掲。候補のラベルは同じであるべきなので使い回しに数えない — IK-1472）。"""
    if a.get("plate_type") != schema.PLATE_TYPE_QUESTION_FORK or b.get("plate_type") != a.get("plate_type"):
        return False
    results = [p for p in (a, b) if p.get("section") == "result"]
    asked = [p for p in (a, b) if p.get("section") in ("stage", "question")]
    if len(results) != 1 or len(asked) != 1:
        return False
    outcomes = [p["spec"].get("outcome") if isinstance(p.get("spec"), Mapping) else None for p in (a, b)]
    return outcomes[0] != outcomes[1]


def near_duplicate_pairs(plates: Iterable[Mapping[str, Any]]) -> list[tuple[int, int]]:
    """札なしの 2 枚の図が同じ型で、ラベルの文字の 7 割以上が同じ組（並びの添字の組）。
    問い → 結果の分かれ道の再掲（:func:`_is_fork_answer_pair`）は除く。"""
    items = [p for p in plates or [] if isinstance(p, Mapping)]
    out: list[tuple[int, int]] = []
    for i, a in enumerate(items):
        if not schema.is_picture_type(a.get("plate_type")) or schema.overlay_is_active(a.get("overlay")):
            continue
        la = _spec_label_set(a)
        for j in range(i + 1, len(items)):
            b = items[j]
            if b.get("plate_type") != a.get("plate_type") or schema.overlay_is_active(b.get("overlay")):
                continue
            if _is_fork_answer_pair(a, b):
                continue
            lb = _spec_label_set(b)
            if la and lb and len(la & lb) / max(len(la), len(lb)) >= NEAR_DUPLICATE_RATIO:
                out.append((i, j))
    return out


def missing_pin_tags(plates: Iterable[Mapping[str, Any]]) -> list[str]:
    """pins の図に無い tag の日本語（問い・やり方・分かったこと）。"""
    missing: list[str] = []
    for p in plates or []:
        overlay = p.get("overlay") if isinstance(p, Mapping) else None
        if not schema.overlay_is_active(overlay) or overlay.get("kind") != schema.OVERLAY_KIND_PINS:
            continue
        tags = {str(i.get("tag") or "") for i in overlay.get("items") or [] if isinstance(i, Mapping)}
        for tag, name in PIN_TAG_NAMES.items():
            if tag not in tags and name not in missing:
                missing.append(name)
    return missing

#: 1 本に 1 回までにする決まり文句（10 周目: 毎回同じ言い回しで、前の図に同じ部品が無いのに使われた）。
STOCK_PHRASES: tuple[str, ...] = ("さっきの絵",)


def _plate_label_strings(plate: Mapping[str, Any]) -> list[str]:
    """図の題と仕様の文字（ラベル）。原稿・説明文は含めない。"""
    out = [str(plate.get("title") or "")]
    out.extend(iter_strings(plate.get("spec")))
    return out


def undefined_key_terms(plates: Iterable[Mapping[str, Any]], key_terms: Iterable[str] | None) -> list[str]:
    """鍵の用語のうち、ことば（term）の区画の図の題かラベルに現れないもの（語を名指しするために返す）。"""
    terms = [str(t).strip() for t in key_terms or [] if isinstance(t, str) and str(t).strip()]
    if not terms:
        return []
    items = [p for p in plates or [] if isinstance(p, Mapping)]
    haystack = _ws("\n".join(t for p in items if p.get("section") == "term" for t in _plate_label_strings(p)))
    return [t for t in terms if _ws(_label_core(t) or t) not in haystack]


def _result_lacks_key_terms(items: list[Mapping[str, Any]], key_terms: Iterable[str] | None) -> bool:
    terms = [_ws(_label_core(t) or t) for t in key_terms or [] if isinstance(t, str) and str(t).strip()]
    results = [p for p in items if p.get("section") == "result"]
    if not terms or not results:
        return False
    narration = _ws("\n".join(str(p.get("narration") or "") for p in results))
    return not any(t and t in narration for t in terms)

#: 舞台の原稿に動機（理由・目的）があるかを見る語。1 つも無ければ作り直しの理由（9 周目の評価）。
MOTIVATION_WORDS: tuple[str, ...] = (
    "ため", "ので", "すれば", "できる", "できま", "決まる", "決まら", "決め", "見分け", "確かめ",
    "分かれば", "わかれば", "分かると", "わかると",
)


def _stage_lacks_motivation(plate: Mapping[str, Any]) -> bool:
    """舞台の原稿（空でない）に、理由・目的の語が 1 つも無い。"""
    if plate.get("section") != "stage":
        return False
    narration = str(plate.get("narration") or "")
    return bool(narration.strip()) and not any(w in narration for w in MOTIVATION_WORDS)


def _overlay_narration_meta(plate: Mapping[str, Any]) -> bool:
    """札付きの図の原稿が「札」「ピン」を 2 回以上言う（絵の説明をしている）。"""
    if not schema.overlay_is_active(plate.get("overlay")):
        return False
    narration = str(plate.get("narration") or "")
    return overlay_word_count(narration) >= 2


def _overlay_text_long(plate: Mapping[str, Any]) -> bool:
    overlay = plate.get("overlay")
    if not schema.overlay_is_active(overlay):
        return False
    for item in overlay.get("items") or []:
        if not isinstance(item, Mapping):
            continue
        if len(str(item.get("label") or "")) > schema.OVERLAY_LABEL_DISPLAY_MAX:
            return True
        if len(str(item.get("line") or "")) > schema.OVERLAY_LINE_DISPLAY_MAX:
            return True
    return False


def _pins_on_siblings(plate: Mapping[str, Any]) -> bool:
    """pins の札 3 本が、同じ型の兄弟部品（peaks/0・peaks/1… のように同じ形のキー）にだけ刺さる。"""
    overlay = plate.get("overlay")
    if not schema.overlay_is_active(overlay) or overlay.get("kind") != schema.OVERLAY_KIND_PINS:
        return False
    from core.visual_explainer.targets import key_shape

    targets = [str(i.get("target") or "") for i in overlay.get("items") or [] if isinstance(i, Mapping)]
    targets = [t for t in targets if t]
    return len(targets) >= 3 and len({key_shape(t) for t in targets}) == 1


def _elimination_label_long(plate: Mapping[str, Any]) -> bool:
    if plate.get("plate_type") != schema.PLATE_TYPE_ELIMINATION or not isinstance(plate.get("spec"), Mapping):
        return False
    return any(
        len(str(t.get("label") or "")) > schema.ELIMINATION_TOKEN_LABEL_MAX
        for t in plate["spec"].get("tokens") or []
        if isinstance(t, Mapping)
    )


def _model_knobs_too_many(plate: Mapping[str, Any]) -> bool:
    if plate.get("plate_type") != schema.PLATE_TYPE_MODEL_KNOBS or not isinstance(plate.get("spec"), Mapping):
        return False
    return any(
        len(m.get("knobs") or []) > schema.MODEL_KNOBS_DISPLAY_MAX
        for m in plate["spec"].get("machines") or []
        if isinstance(m, Mapping)
    )


def trim_overlay_lines(plates: list[dict]) -> list[dict]:
    """作り直しても残った長すぎる札の line（:data:`schema.OVERLAY_LINE_DISPLAY_MAX` 字超）を空にする（label は残す）。

    文節の途中で切らない（切ると意味の違う文になる）。入力の dict を書き換え、同じ list を返す。
    """
    for plate in plates or []:
        overlay = plate.get("overlay")
        if not schema.overlay_is_active(overlay):
            continue
        for item in overlay.get("items") or []:
            if isinstance(item, dict) and len(str(item.get("line") or "")) > schema.OVERLAY_LINE_DISPLAY_MAX:
                item["line"] = ""
    return plates

#: 結果（result）の図の主なラベル（中心の量）の欄。型 → 見る欄（list の欄は各要素の label）。
RESULT_MAIN_LABEL_FIELDS: dict[str, tuple[str, ...]] = {
    "peaks": ("axis_label",),
    "plane_regions": ("x_label", "y_label"),
    "fraction_bars": ("bars",),
    "curve_window": ("y_label",),
    "dist_shape": ("axis_label",),
    "mesh_scales": ("strength_label",),
    "projection_shadow": ("kept_label",),
}
_PAREN_RE = re.compile(r"[（(][^）)]*[）)]")


def _label_core(text: Any) -> str:
    """ラベルの中心の語（括弧書きと数式と前後の空白を外したもの）。"""
    value = _MATH_SPAN_RE.sub(" ", str(text or ""))
    value = _PAREN_RE.sub(" ", value)
    return normalize_ws(_nfkc(value)).strip()


def _result_main_labels(plate: Mapping[str, Any]) -> list[str]:
    spec = plate.get("spec") if isinstance(plate.get("spec"), Mapping) else {}
    out: list[str] = []
    for field in RESULT_MAIN_LABEL_FIELDS.get(str(plate.get("plate_type") or ""), ()):
        value = spec.get(field)
        if isinstance(value, list):
            out.extend(str(v.get("label") or "") for v in value if isinstance(v, Mapping))
        elif isinstance(value, str):
            out.append(value)
    return [c for c in (_label_core(v) for v in out) if c]


def undefined_result_labels(plates: Iterable[Mapping[str, Any]]) -> list[str]:
    """結果（result）の図の主なラベルの語のうち、それより前の図（ラベル・原稿・題・説明文）に現れないもの。

    「中心の量は、前のことばの図で絵つきで 1 回定義する」（8 周目の評価）の機械検査。並びは入力の順（validator が
    section の順に並べた後の順）で見る。
    """
    items = [p for p in plates or [] if isinstance(p, Mapping)]
    missing: list[str] = []
    for i, plate in enumerate(items):
        if plate.get("section") != "result":
            continue
        earlier = _ws("\n".join(t for p in items[:i] for t in plate_visible_strings(p)))
        for label in _result_main_labels(plate):
            if _ws(label) not in earlier and label not in missing:
                missing.append(label)
    return missing


def _scope_covers_all(plate: Mapping[str, Any]) -> bool:
    overlay = plate.get("overlay")
    if not schema.overlay_is_active(overlay) or overlay.get("kind") != schema.OVERLAY_KIND_SCOPE:
        return False
    from core.visual_explainer.targets import target_keys

    keys = set(target_keys(str(plate.get("plate_type") or ""), plate.get("spec")))
    covered = {
        str(i.get("target") or "")
        for i in overlay.get("items") or []
        if isinstance(i, Mapping) and i.get("tag") == "covered" and i.get("target")
    }
    return len(keys) >= 2 and keys <= covered

#: 英大文字を 2 字以上含む英数字の語（略語・記号・型番）。原稿で同じ語が 3 回以上なら作り直しの理由。
_ABBREVIATION_RE = re.compile(r"(?<![A-Za-z0-9])(?=(?:[A-Za-z0-9]*[A-Z]){2})[A-Za-z0-9]+(?![A-Za-z0-9])")
ABBREVIATION_REPEAT_LIMIT = 3


def repeated_abbreviations(plates: Iterable[Mapping[str, Any]]) -> list[str]:
    """1 本の原稿全体で 3 回以上読み上げられる略語（英大文字 2 字以上を含む語）。"""
    counts: dict[str, int] = {}
    for p in plates:
        for match in _ABBREVIATION_RE.finditer(str(p.get("narration") or "")):
            counts[match.group(0)] = counts.get(match.group(0), 0) + 1
    return sorted(w for w, n in counts.items() if n >= ABBREVIATION_REPEAT_LIMIT)


def _pins_duplicate_target(overlay: Any) -> bool:
    if not schema.overlay_is_active(overlay) or overlay.get("kind") != schema.OVERLAY_KIND_PINS:
        return False
    targets = [str(i.get("target") or "") for i in overlay.get("items") or [] if isinstance(i, Mapping)]
    targets = [t for t in targets if t]
    return len(targets) != len(set(targets))


def _mesh_flat(spec: Any) -> bool:
    bars = [b for b in (spec or {}).get("bars") or [] if isinstance(b, Mapping)] if isinstance(spec, Mapping) else []
    return len(bars) >= 2 and len({b.get("level") for b in bars}) == 1


def _comparison_indistinct(plate_type: str, spec: Any) -> bool:
    """比べる図（2 台・2 行・2 枚・2 通り）で、比べる 2 つの描き分けの欄が全部同じ。"""
    if not isinstance(spec, Mapping):
        return False

    def _rows(field: str) -> list[Mapping[str, Any]]:
        return [r for r in spec.get(field) or [] if isinstance(r, Mapping)]

    if plate_type == schema.PLATE_TYPE_STRUCTURE_GROWTH:
        rows = _rows("variants")
        return len(rows) >= 2 and len({r.get("growth") for r in rows}) == 1
    if plate_type == schema.PLATE_TYPE_INFLOW:
        rows = _rows("panels")
        return len(rows) >= 2 and len({(r.get("pattern"), r.get("strength")) for r in rows}) == 1
    if plate_type == schema.PLATE_TYPE_MODEL_KNOBS:
        rows = _rows("machines")
        shapes = {
            tuple(str(k.get("state")) for k in r.get("knobs") or [] if isinstance(k, Mapping)) for r in rows
        }
        return len(rows) >= 2 and len(shapes) == 1
    if plate_type == schema.PLATE_TYPE_PARTICLE_DECAY:
        rows = _rows("channels")

        def _sig(channel: Mapping[str, Any]) -> tuple:
            parent = channel.get("parent") if isinstance(channel.get("parent"), Mapping) else {}
            products = [p for p in channel.get("products") or [] if isinstance(p, Mapping)]
            return (
                str(parent.get("label") or ""),
                tuple(parent.get("parts") or []),
                tuple((str(p.get("label") or ""), p.get("kind")) for p in products),
            )

        return len(rows) >= 2 and len({_sig(r) for r in rows}) == 1
    return False

#: 原稿で部品を位置で指す言い回し（絵の並べ方は描画側が決めるので、字幕の「左／右」と絵の上下がずれる — pv_eval8）。
POSITION_WORDS: tuple[str, ...] = (
    "左の", "右の", "左側", "右側", "上の図", "下の図", "上の段", "下の段", "上段", "下段", "手前の", "奥の",
)
#: 札（overlay）を指す言い回し。札が無い図の原稿に残っていたら作り直しの理由にする。
OVERLAY_WORDS: tuple[str, ...] = ("札", "ピン")
# 「札」は漢字の語の一部（名札・値札・入札・札束）には当てない（IK-1508。「札付き」は数える。「各札」は
# 「名札」と字面で見分けられないので数えない — 別の語に当てて作り直しを頼むより見逃す側に倒す）。
# 「ピン」はカタカナの語の一部（スピン・スピンネットワーク・ピント・タイピング）には当てない。
# 素の部分一致だと、スピンを扱う論文の原稿が毎回この検査に掛かった（LQG の周回・図解の作り直し）。
_OVERLAY_WORD_RE = re.compile(
    r"(?<![\u4e00-\u9fff\u3005])札(?:(?=付)|(?![\u4e00-\u9fff\u3005]))"
    r"|(?<![\u30a1-\u30fa\u30fc])ピン(?![\u30a1-\u30fa\u30fc])"
)


def overlay_word_count(text: Any) -> int:
    """原稿が札（overlay）を指す語を言う回数（カタカナの語の中の「ピン」・漢字の語の中の「札」は数えない）。"""
    return len(_OVERLAY_WORD_RE.findall(str(text or "")))

#: 原稿・説明文・題で「重なる・両立する」を言う語（peaks の絵と原稿の一致の検査）。
AGREEMENT_WORDS: tuple[str, ...] = ("両立", "整合", "一致", "矛盾しない")


def _peaks_say_agreement_but_apart(plate: Mapping[str, Any]) -> bool:
    """peaks の原稿・説明文・題が両立・整合・一致を言うのに、山の position が互いに全部異なる（重ならない）。"""
    spec = plate.get("spec")
    if not isinstance(spec, Mapping):
        return False
    peaks = [p for p in spec.get("peaks") or [] if isinstance(p, Mapping)]
    if len(peaks) < 2:
        return False
    positions = [p.get("position") for p in peaks]
    if len(set(positions)) != len(positions):
        return False
    text = "".join(str(plate.get(k) or "") for k in ("narration", "caption", "title"))
    return any(word in text for word in AGREEMENT_WORDS)


def _peaks_indistinct(spec: Any) -> bool:
    """peaks の山が 2 つ以上あり、全部が同じ位置・幅・高さで、比べる基準（reference_label）も空。"""
    if not isinstance(spec, Mapping) or str(spec.get("reference_label") or "").strip():
        return False
    peaks = [p for p in spec.get("peaks") or [] if isinstance(p, Mapping)]
    if len(peaks) < 2:
        return False
    shapes = {(p.get("position"), p.get("width"), p.get("height")) for p in peaks}
    return len(shapes) == 1


def _decay_parts_all_empty(spec: Any) -> bool:
    if not isinstance(spec, Mapping):
        return False
    channels = [c for c in spec.get("channels") or [] if isinstance(c, Mapping)]
    if not channels:
        return False
    for channel in channels:
        parent = channel.get("parent") if isinstance(channel.get("parent"), Mapping) else {}
        if [p for p in parent.get("parts") or [] if isinstance(p, str) and p.strip()]:
            return False
    return True


def composition_issues(
    plates: Iterable[Mapping[str, Any]], *, key_terms: Iterable[str] | None = None
) -> list[str]:
    """枚数・欄で検査できる構成の規則の違反（:data:`COMPOSITION_ISSUES` の語の列・この順）。

    - 同じ絵の型が :data:`schema.MAX_SAME_PICTURE_TYPE` 枚を超える（札 overlay の付いた図は数えない —
      限界・まとめが舞台の絵を写すため）
    - mix_separate が :data:`schema.MAX_MIX_SEPARATE_PLATES` 枚を超える（同じく札付きは数えない）
    - 文の箱の型が :data:`schema.MAX_TEXT_BOX_PLATES` 枚を超える（range は数えない）
    - 舞台（stage）の図があるのに、そのどれもが scene 以外の絵の型でない
      （stage の図が 1 枚も無いときは、ここでは見ない）
    - 札 pins のまとめがあるのに glance もある
    - mix_separate が問い（question）か結果（result）の区画にある
    - peaks の全部の山が同じ位置・幅・高さで、比べる基準も空
    - particle_decay の全チャンネルで親の parts が空（素材に構成要素の名前が無いこともあるので、作り直しの
      理由に回すだけで落とさない）
    - elimination・scale_layers が各 1 枚を超える（札付きは数えない）
    - peaks の原稿・説明文・題が「両立・整合・一致・矛盾しない」と言うのに、山の position が互いに全部異なる
    - model_knobs が 1 枚を超える（札付きも数える）・問い（question）か結果（result）にある
    - まとめ（summary）が絵の型なのに札 pins が無い・限界（limits）が絵の型なのに札 scope が無い
    - 原稿が部品を位置の言葉（左の・右側・上の図…）で指す
    - 札の無い図の原稿が「札」「ピン」と言う
    - まとめ（summary）の図が 1 枚も無い
    - 同じ絵の型が札付きも含めて 3 枚を超える・field_map が 1 枚を超える（札付きは別）
    - pins の target が重複する・mesh_scales の棒の level が全部同じ
    - 比べる図（structure_growth の 2 行・inflow の 2 枚・model_knobs の 2 台・particle_decay の 2 通り）の描き分けが全部同じ
    - 原稿で同じ略語（英大文字 2 字以上を含む語）を 3 回以上読み上げる
    - 結果の図の主なラベルの語が、それより前の図に現れない（:func:`undefined_result_labels`）
    - 限界の図の covered が絵の全部の部品
    - 舞台の原稿に理由・目的の語が 1 つも無い・question_fork が札付きも含めて 2 枚を超える
    - 札付きの図の原稿が「札」「ピン」を 2 回以上言う・札の文字が長すぎる（label 16 字・line 28 字）
    - pins の 3 本が同じ型の兄弟部品にだけ刺さる
    - elimination の tokens のラベルが 10 字を超える・model_knobs のつまみが 1 台 4 個を超える
    - 原稿に「さっきの絵」が 2 回以上
    - ``key_terms``（生成が決めた鍵の用語）を渡したとき: その語が term の図の題かラベルに無い・結果の図の原稿に
      鍵の用語が 1 つも無い
    - 結果の図の原稿の最後の文に評価の語（できる・決まらない・残る・課題・安心 など）が無い
    - 札なしの同じ型の 2 枚のラベルが 7 割以上同じ（使い回し）・scatter_pair / sky_shells が札なしで 2 枚以上
    - pins の図に問い・やり方・分かったことのどれかが無い
    - peaks / plane_regions の relation と原稿・題・説明文の語が食い違う（:func:`relation_conflicts`）
    - 問いの図が答え（基準以外の relation・outcome が narrows / supports_one の分かれ道）を描く
    - 原稿に漢数字の小数（「〇点六」）がある
    - peaks が札なしで 2 枚以上
    """
    items = [p for p in plates or [] if isinstance(p, Mapping)]
    issues: list[str] = []
    counts: dict[str, int] = {}
    for p in items:
        ptype = str(p.get("plate_type") or "")
        if schema.is_picture_type(ptype) and not schema.overlay_is_active(p.get("overlay")):
            counts[ptype] = counts.get(ptype, 0) + 1
    if any(n > schema.MAX_SAME_PICTURE_TYPE for n in counts.values()):
        issues.append(COMPOSITION_SAME_TYPE)
    if counts.get(schema.PLATE_TYPE_MIX_SEPARATE, 0) > schema.MAX_MIX_SEPARATE_PLATES:
        issues.append(COMPOSITION_MIX_SEPARATE)
    if count_text_box_plates(items) > schema.MAX_TEXT_BOX_PLATES:
        issues.append(COMPOSITION_TEXT_BOXES)
    stage_types = [str(p.get("plate_type") or "") for p in items if p.get("section") == "stage"]
    if stage_types and not any(
        schema.is_picture_type(t) and t != schema.PLATE_TYPE_SCENE for t in stage_types
    ):
        issues.append(COMPOSITION_STAGE)
    has_pins = any(
        schema.overlay_is_active(p.get("overlay")) and p["overlay"].get("kind") == schema.OVERLAY_KIND_PINS
        for p in items
    )
    if has_pins and any(p.get("plate_type") == schema.PLATE_TYPE_GLANCE for p in items):
        issues.append(COMPOSITION_GLANCE_WITH_PINS)
    if any(
        p.get("plate_type") == schema.PLATE_TYPE_MIX_SEPARATE and p.get("section") in ("question", "result")
        for p in items
    ):
        issues.append(COMPOSITION_MIX_IN_QUESTION_RESULT)
    if any(p.get("plate_type") == schema.PLATE_TYPE_PEAKS and _peaks_indistinct(p.get("spec")) for p in items):
        issues.append(COMPOSITION_PEAKS_INDISTINCT)
    if any(
        p.get("plate_type") == schema.PLATE_TYPE_PARTICLE_DECAY and _decay_parts_all_empty(p.get("spec"))
        for p in items
    ):
        issues.append(COMPOSITION_DECAY_EMPTY_PARTS)
    if counts.get(schema.PLATE_TYPE_ELIMINATION, 0) > schema.MAX_ELIMINATION_PLATES:
        issues.append(COMPOSITION_ELIMINATION)
    if counts.get(schema.PLATE_TYPE_SCALE_LAYERS, 0) > schema.MAX_SCALE_LAYERS_PLATES:
        issues.append(COMPOSITION_SCALE_LAYERS)
    if any(p.get("plate_type") == schema.PLATE_TYPE_PEAKS and _peaks_say_agreement_but_apart(p) for p in items):
        issues.append(COMPOSITION_PEAKS_AGREEMENT)
    knobs = [p for p in items if p.get("plate_type") == schema.PLATE_TYPE_MODEL_KNOBS]
    if len(knobs) > schema.MAX_MODEL_KNOBS_PLATES:  # 札の付いた図も数える
        issues.append(COMPOSITION_MODEL_KNOBS)
    if any(p.get("section") in ("question", "result") for p in knobs):
        issues.append(COMPOSITION_MODEL_KNOBS_IN_QUESTION)
    if _picture_without_overlay(items, "summary", schema.OVERLAY_KIND_PINS):
        issues.append(COMPOSITION_SUMMARY_WITHOUT_PINS)
    if _picture_without_overlay(items, "limits", schema.OVERLAY_KIND_SCOPE):
        issues.append(COMPOSITION_LIMITS_WITHOUT_SCOPE)
    if any(any(w in str(p.get("narration") or "") for w in POSITION_WORDS) for p in items):
        issues.append(COMPOSITION_POSITION_WORDS)
    if any(
        not schema.overlay_is_active(p.get("overlay")) and overlay_word_count(p.get("narration")) > 0
        for p in items
    ):
        issues.append(COMPOSITION_MISSING_OVERLAY_WORDS)
    if items and not any(p.get("section") == "summary" for p in items):
        issues.append(COMPOSITION_SUMMARY_MISSING)
    all_counts: dict[str, int] = {}
    for p in items:
        ptype = str(p.get("plate_type") or "")
        if schema.is_picture_type(ptype):
            all_counts[ptype] = all_counts.get(ptype, 0) + 1
    if any(n > schema.MAX_SAME_TYPE_WITH_OVERLAY for n in all_counts.values()):
        issues.append(COMPOSITION_SAME_TYPE_WITH_OVERLAY)
    if counts.get(schema.PLATE_TYPE_FIELD_MAP, 0) > schema.MAX_FIELD_MAP_PLATES:
        issues.append(COMPOSITION_FIELD_MAP)
    if any(_pins_duplicate_target(p.get("overlay")) for p in items):
        issues.append(COMPOSITION_PINS_DUPLICATE_TARGET)
    if any(p.get("plate_type") == schema.PLATE_TYPE_MESH_SCALES and _mesh_flat(p.get("spec")) for p in items):
        issues.append(COMPOSITION_MESH_FLAT)
    if any(_comparison_indistinct(str(p.get("plate_type") or ""), p.get("spec")) for p in items):
        issues.append(COMPOSITION_COMPARISON_INDISTINCT)
    if repeated_abbreviations(items):
        issues.append(COMPOSITION_ABBREVIATION_REPEATED)
    if undefined_result_labels(items):
        issues.append(COMPOSITION_RESULT_LABEL_UNDEFINED)
    if any(_scope_covers_all(p) for p in items):
        issues.append(COMPOSITION_SCOPE_COVERS_ALL)
    if any(_stage_lacks_motivation(p) for p in items):
        issues.append(COMPOSITION_STAGE_MOTIVATION)
    if all_counts.get(schema.PLATE_TYPE_QUESTION_FORK, 0) > schema.MAX_QUESTION_FORK_PLATES:
        issues.append(COMPOSITION_QUESTION_FORK_OVER)
    if any(_overlay_narration_meta(p) for p in items):
        issues.append(COMPOSITION_OVERLAY_NARRATION_META)
    if any(_overlay_text_long(p) for p in items):
        issues.append(COMPOSITION_OVERLAY_TEXT_LONG)
    if any(_pins_on_siblings(p) for p in items):
        issues.append(COMPOSITION_PINS_ON_SIBLINGS)
    if any(_elimination_label_long(p) for p in items):
        issues.append(COMPOSITION_ELIMINATION_LABEL_LONG)
    if any(_model_knobs_too_many(p) for p in items):
        issues.append(COMPOSITION_MODEL_KNOBS_TOO_MANY)
    narrations = "\n".join(str(p.get("narration") or "") for p in items)
    if any(narrations.count(phrase) >= 2 for phrase in STOCK_PHRASES):
        issues.append(COMPOSITION_STOCK_PHRASE)
    if undefined_key_terms(items, key_terms):
        issues.append(COMPOSITION_KEY_TERM_UNDEFINED)
    if _result_lacks_key_terms(items, key_terms):
        issues.append(COMPOSITION_RESULT_LACKS_KEY_TERMS)
    if any(_result_meaning_missing(p) for p in items):
        issues.append(COMPOSITION_RESULT_MEANING_MISSING)
    if near_duplicate_pairs(items):
        issues.append(COMPOSITION_NEAR_DUPLICATE)
    if any(counts.get(t, 0) > 1 for t in SINGLE_PICTURE_TYPES):
        issues.append(COMPOSITION_SINGLE_PICTURE_OVER)
    if missing_pin_tags(items):
        issues.append(COMPOSITION_PINS_MISSING_TAG)
    if relation_conflicts(items):
        issues.append(COMPOSITION_RELATION_CONFLICT)
    if any(_question_shows_answer(p) for p in items):
        issues.append(COMPOSITION_QUESTION_SHOWS_ANSWER)
    if any(_KANJI_DECIMAL_RE.search(str(p.get("narration") or "")) for p in items):
        issues.append(COMPOSITION_KANJI_DECIMAL)
    return issues


def _picture_without_overlay(items: list[Mapping[str, Any]], section: str, kind: str) -> bool:
    """その区画の図が絵の型なのに、どれにも ``kind`` の札が無い（文の箱で代えた区画は見ない）。"""
    plates = [p for p in items if p.get("section") == section]
    pictures = [p for p in plates if schema.is_picture_type(p.get("plate_type"))]
    if not pictures:
        return False
    return not any(
        schema.overlay_is_active(p.get("overlay")) and p["overlay"].get("kind") == kind for p in pictures
    )


REASON_SINGLE_USE_OVER = "この型（{plate_type}）は 1 本に 1 枚だけのため、作り直しても残った 2 枚目以降を外しました。"


REASON_SAME_TYPE_OVER = "同じ絵の型（{plate_type}）は札の付いた図も含めて 1 本に 3 枚までのため、作り直しても残った 4 枚目以降を外しました。"


REASON_QUESTION_FORK_OVER = "分かれ道の図（question_fork）は札付きも含めて 1 本に 2 枚までのため、作り直しても残った 3 枚目以降を外しました。"


def drop_excess_same_type(plates: list[dict]) -> tuple[list[dict], list[dict]]:
    """作り直しのあとでも残った、同じ絵の型の :data:`schema.MAX_SAME_TYPE_WITH_OVERLAY` 枚を超える分（札付きも数える）を落とす。

    外すのは並びの後ろからではなく、構成の骨（限界・まとめ）を残すため本編（それ以外の区画）の後ろの図から。
    ``order`` を振り直す（入力の dict を書き換える）。
    """
    plates = list(plates or [])
    by_type: dict[str, list[int]] = {}
    for i, plate in enumerate(plates):
        ptype = str(plate.get("plate_type") or "")
        if schema.is_picture_type(ptype):
            by_type.setdefault(ptype, []).append(i)
    remove: set[int] = set()
    for ptype, idxs in by_type.items():
        limit = (
            schema.MAX_QUESTION_FORK_PLATES
            if ptype == schema.PLATE_TYPE_QUESTION_FORK
            else schema.MAX_SAME_TYPE_WITH_OVERLAY
        )
        over = len(idxs) - limit
        if over <= 0:
            continue
        body = [i for i in idxs if plates[i].get("section") not in ("stage", "limits", "summary")]
        order = list(reversed(body)) + [i for i in reversed(idxs) if i not in body]
        remove.update(order[:over])
    kept = [p for i, p in enumerate(plates) if i not in remove]
    dropped = [
        _drop(
            plates[i].get("title"),
            "limit",
            (
                REASON_QUESTION_FORK_OVER
                if plates[i].get("plate_type") == schema.PLATE_TYPE_QUESTION_FORK
                else REASON_SAME_TYPE_OVER.format(plate_type=plates[i].get("plate_type"))
            ),
        )
        for i in sorted(remove)
    ]
    for i, plate in enumerate(kept):
        plate["order"] = i
    return kept, dropped


def drop_excess_single_use(plates: list[dict]) -> tuple[list[dict], list[dict]]:
    """作り直しのあとでも残った :data:`schema.SINGLE_USE_PLATE_TYPES` の 2 枚目以降を落とす（札の付いた図は数えない。
    ただし :data:`schema.SINGLE_USE_COUNTS_OVERLAY` の型は札付きも数える）。

    ``(残した図, 落とした理由)`` を返す。残した図の ``order`` を振り直す（入力の dict を書き換える）。
    """
    kept: list[dict] = []
    dropped: list[dict] = []
    seen: set[str] = set()
    for plate in plates or []:
        ptype = str(plate.get("plate_type") or "")
        counts_here = ptype in schema.SINGLE_USE_COUNTS_OVERLAY or not schema.overlay_is_active(plate.get("overlay"))
        if ptype in schema.SINGLE_USE_PLATE_TYPES and counts_here:
            if ptype in seen:
                dropped.append(_drop(plate.get("title"), "limit", REASON_SINGLE_USE_OVER.format(plate_type=ptype)))
                continue
            seen.add(ptype)
        kept.append(plate)
    for i, plate in enumerate(kept):
        plate["order"] = i
    return kept, dropped


# ---------------------------------------------------------------------------
# 出所の解決
# ---------------------------------------------------------------------------


def _normalize_handle(value: Any) -> str:
    return str(value or "").strip().upper()


def _resolve_sources(
    handles: list[str], quotes: list[tuple[str, str]], material: Mapping[str, Any]
) -> tuple[list[dict], list[str], list[str]]:
    """``(sources, section_ids, equation_ids)``。quotes は ``(quote, section_id)``。"""
    index = material.get("handles") or {}
    sections = material.get("sections") or {}
    equations = material.get("equations") or {}
    section_ids: list[str] = []
    equation_ids: list[str] = []
    direct_sections: list[str] = []
    for handle in handles:
        entry = index.get(handle) or {}
        for sid in entry.get("section_ids") or []:
            if sid not in section_ids:
                section_ids.append(sid)
            if entry.get("kind") == "section" and sid not in direct_sections:
                direct_sections.append(sid)
        for eid in entry.get("equation_ids") or []:
            if eid not in equation_ids:
                equation_ids.append(eid)
    quote_sections = [sid for _q, sid in quotes if sid]
    for sid in quote_sections:
        if sid not in section_ids:
            section_ids.append(sid)
    for eid in equation_ids:
        sid = str((equations.get(eid) or {}).get("section_id") or "")
        if sid and sid not in section_ids:
            section_ids.append(sid)

    # 表示する節の優先: 引用のある節 → 名指しの節 → 式の在る節 → そのほか。
    eq_sections = [str((equations.get(e) or {}).get("section_id") or "") for e in equation_ids]
    ranked: list[str] = []
    for group in (quote_sections, direct_sections, eq_sections, section_ids):
        for sid in group:
            if sid and sid in sections and sid not in ranked:
                ranked.append(sid)
    shown = ranked[: schema.SOURCES_MAX_PER_PLATE]

    sources: list[dict] = []
    for sid in shown:
        labels = [
            str(equations[e]["label"])
            for e in equation_ids
            if e in equations and equations[e].get("section_id") == sid and equations[e].get("label")
        ]
        quote = next((q for q, qs in quotes if qs == sid), "")
        sources.append(
            schema.PlateSource(
                section_title=str(sections[sid].get("title") or "")[: schema.LINE_TEXT_MAX_CHARS],
                equation_labels=list(dict.fromkeys(labels))[:12],
                evidence_quote=quote[: schema.LEDE_MAX_CHARS],
            ).model_dump()
        )
    # 節の分からない式でも印字番号があれば出所に残す。
    unplaced = [
        str(equations[e]["label"])
        for e in equation_ids
        if e in equations and not equations[e].get("section_id") and equations[e].get("label")
    ]
    if unplaced and len(sources) < schema.SOURCES_MAX_PER_PLATE:
        sources.append(
            schema.PlateSource(equation_labels=list(dict.fromkeys(unplaced))[:12]).model_dump()
        )
    return sources, section_ids, equation_ids


def _haystacks(
    section_ids: list[str], equation_ids: list[str], material: Mapping[str, Any], *, whole: bool
) -> tuple[str, str]:
    """``(数値の照合先, 記号の照合先)``。復元由来の式の LaTeX は数値の照合先に入れない（V4）。"""
    sections = material.get("sections") or {}
    equations = material.get("equations") or {}
    if whole:
        section_ids = list(sections)
        equation_ids = list(equations)
    else:
        # 挙げた節に在る式も照合先に入れる（節を挙げることはその節の式を挙げることを含む）。
        equation_ids = list(equation_ids) + [
            e for e, eq in equations.items() if eq.get("section_id") in section_ids and e not in equation_ids
        ]
    section_text = "\n".join(str((sections.get(s) or {}).get("full_text") or "") for s in section_ids)
    source_latex = "\n".join(
        str(equations[e].get("latex") or "")
        for e in equation_ids
        if e in equations and not equations[e].get("reconstructed")
    )
    all_latex = "\n".join(str(equations[e].get("latex") or "") for e in equation_ids if e in equations)
    return section_text + "\n" + source_latex, section_text + "\n" + all_latex


# ---------------------------------------------------------------------------
# 本体
# ---------------------------------------------------------------------------


def _as_dict(draft: Any) -> dict | None:
    if hasattr(draft, "model_dump"):
        try:
            return draft.model_dump()
        except Exception:  # noqa: BLE001
            return None
    return copy.deepcopy(dict(draft)) if isinstance(draft, Mapping) else None


#: 札の文のうち意味を担う文字（漢字・カタカナ・英数字）。ひらがな（助詞・活用）は言い回しの差とみなす。
_CONTENT_CHAR_RE = re.compile(r"[^\W_\u3041-\u309f]")


def _similar_to_any(text: str, seen: set[str]) -> bool:
    """正規化した文字列が、既に出た札の文と :data:`OVERLAY_SIMILAR_RATIO` 以上似ていて、意味を担う文字が同じか。

    扱った範囲と扱っていない範囲の札は 1 字だけ違う対句になりやすい（「1 乗で効く型」「2 乗で効く型」）。割合だけで
    見ると、その 1 字が違いの中身なのに同じ札として落ちる（IK-1507）。
    """
    import difflib

    norm = re.sub(r"[\s、。・,.]", "", text or "")
    if not norm:
        return False
    for other in seen:
        o = re.sub(r"[\s、。・,.]", "", other or "")
        if _CONTENT_CHAR_RE.findall(norm) != _CONTENT_CHAR_RE.findall(o):
            continue
        if o and difflib.SequenceMatcher(None, norm, o).ratio() >= OVERLAY_SIMILAR_RATIO:
            return True
    return False


def normalize_overlay(plate_type: str, spec: Mapping[str, Any], overlay: Any) -> dict:
    """札（overlay・v4）を契約どおりに整える（入力を mutate しない）。

    - 絵の型でない図・kind が none・語彙外の kind は ``{"kind": "none", "items": []}``。
    - kind に合わない tag の項目を落とす。pins の tag は各 1 つまで（先勝ち）。
    - target がその図の部品キー（``targets.enumerate_targets``）に無いとき: covered の札は落とす（扱った部品を
      指せない札は意味を持たない）。pins の札と outside の札は落とさず target を空にして札だけ残す
      （6 周目: LLM の target が部品キーと合わず、まとめの札が全部落ちた）。
    - 残った項目が 0 件なら kind を none にする。scope は covered が 0 件でも outside が残れば scope のまま
      （全体が通常の濃さで、扱っていない範囲の札だけが出る）。
    """
    from core.visual_explainer.targets import target_keys

    none = {"kind": schema.OVERLAY_KIND_NONE, "items": []}
    if not isinstance(overlay, Mapping) or not schema.is_picture_type(plate_type):
        return none
    kind = str(overlay.get("kind") or "")
    allowed_tags = schema.OVERLAY_TAGS_BY_KIND.get(kind)
    if not allowed_tags:
        return none
    keys = set(target_keys(plate_type, spec))
    items: list[dict] = []
    seen_tags: set[str] = set()
    seen_labels: set[str] = set()
    seen_lines: set[str] = set()
    for item in overlay.get("items") or []:
        if not isinstance(item, Mapping):
            continue
        tag = str(item.get("tag") or "")
        target = str(item.get("target") or "").strip()
        if tag not in allowed_tags:
            continue
        if target and target not in keys:
            if tag == "covered":
                continue
            target = ""
        if tag == "covered" and not target:
            continue
        if kind == schema.OVERLAY_KIND_PINS:
            if tag in seen_tags:
                continue
            seen_tags.add(tag)
        label_key = _ws(item.get("label"))
        if label_key in seen_labels:
            continue  # 同じ label の札の 2 枚目は落とす
        line_key = _ws(item.get("line"))
        if line_key and line_key in seen_lines:
            continue  # 同じ line（説明文）の札の 2 枚目も落とす
        if _similar_to_any(label_key, seen_labels) or (line_key and _similar_to_any(line_key, seen_lines)):
            continue  # 言い回しだけが違う文の札も同じ札とみなす
        seen_labels.add(label_key)
        if line_key:
            seen_lines.add(line_key)
        items.append({**dict(item), "target": target})
    items = items[: schema.OVERLAY_ITEMS_MAX]
    if not items:
        return none
    return {"kind": kind, "items": items}


def _drop(title: Any, check: str, reason: str) -> dict:
    return {"title": str(title or "")[: schema.TITLE_MAX_CHARS * 2], "check": check, "reason": reason}


def _check_one(raw: dict, material: Mapping[str, Any]) -> tuple[dict | None, dict | None]:
    """1 枚を検査する。``(通った図, 落とした理由)`` のどちらか一方を返す。"""
    title = raw.get("title")

    # V9（V1 より先: 原稿の長さ超過で図ごと落とさない）
    if not narration_ok(raw.get("narration")):
        raw["narration"] = ""
    # G（V1 より先: 一般的な説明の誤りで図ごと落とさない — 説明だけ空にする）
    if not isinstance(raw.get("general_note"), str) or not general_note_ok(raw.get("general_note")):
        raw["general_note"] = ""
    raw["general_note"] = raw["general_note"].strip()
    raw["section"] = normalize_section(raw.get("section"), raw.get("plate_type"))
    # 契約の但し書き（nested_zoom の focus の丸め・apparatus の部位の重複は後勝ち）を V1 の前に当てる。
    raw["spec"] = schema.normalize_spec(str(raw.get("plate_type") or ""), raw.get("spec"))

    # V1
    try:
        draft = schema.PlateDraftLLM.model_validate(raw)
        schema.validate_spec(draft.plate_type, draft.spec)
    except Exception:  # noqa: BLE001 — pydantic の ValidationError を含む
        return None, _drop(title, "V1", REASON_V1)
    plate = draft.model_dump()

    # 学習者向けでない文字（解析の事情・仕様の欄名）: notes は該当行だけ捨て、ほかの欄は図ごと落とす。
    language = str(material.get("language") or "ja")
    plate["notes"] = [n for n in plate["notes"] if not has_backstage_text(n, language=language, note=True)]
    if any(has_backstage_text(t, language=language) for t in _backstage_strings(plate)):
        return None, _drop(title, "V8", REASON_V8_BACKSTAGE)

    # V8
    visible = plate_visible_strings(plate)
    for text in visible:
        if INTERNAL_ID_TOKEN_RE.search(text) or contains_pipeline_policy_token(text):
            return None, _drop(title, "V8", REASON_V8_ID)
    lowered = [t.casefold() for t in visible]
    for term in forbidden_terms():
        if any(term.casefold() in t for t in lowered):
            return None, _drop(title, "V8", REASON_V8_TERM)

    # V2
    index = material.get("handles") or {}
    handles = [h for h in dict.fromkeys(_normalize_handle(h) for h in plate["source_handles"]) if h in index]
    # V5
    quotes: list[tuple[str, str]] = []
    for quote in plate["evidence_quotes"]:
        if quote_in_original(quote, material):
            quotes.append((str(quote).strip(), section_of_quote(quote, material)))
    quotes = [(q, s) for q, s in quotes if s]  # 節の本文に在る引用だけ（式・主張の根拠文だけに在るものは外す）
    has_sources = bool(handles) or bool(quotes)
    if not has_sources and draft.plate_type not in SOURCELESS_TYPES:
        return None, _drop(title, "V2", REASON_V2)

    sources, section_ids, equation_ids = _resolve_sources(handles, quotes, material)
    equations = material.get("equations") or {}
    cited = [equations[e] for e in equation_ids if e in equations]
    any_reconstructed = any(eq.get("reconstructed") for eq in cited)
    only_reconstructed = bool(cited) and all(eq.get("reconstructed") for eq in cited)

    # V4
    spec = dict(plate["spec"])
    if only_reconstructed:
        if draft.plate_type == schema.PLATE_TYPE_RANGE:
            return None, _drop(title, "V4", REASON_V4)
        if draft.plate_type == schema.PLATE_TYPE_LANES and spec.get("formula") is not None:
            spec["formula"] = None
    plate["spec"] = spec

    number_haystack, math_haystack = _haystacks(
        section_ids, equation_ids, material, whole=not has_sources
    )

    # V7
    allowed = typographic_control_words()
    available = control_words(math_haystack)
    for text in plate_math_strings(plate):
        missing = control_words(text) - allowed - available
        if missing:
            return None, _drop(title, "V7", REASON_V7)

    # V3
    known = set(number_tokens(number_haystack))
    claimed = [t for text in plate_visible_strings(plate) for t in number_tokens(text)]
    claimed += spec_number_claims(draft.plate_type, spec)
    if any(needs_number_check(t) and t not in known for t in claimed):
        return None, _drop(title, "V3", REASON_V3)

    # V6
    original_norm = _ws(material.get("original_text"))
    fix = lambda s: unbracket_unquoted(s, original_norm)  # noqa: E731
    plate["title"] = fix(plate["title"])
    plate["caption"] = fix(plate["caption"])
    plate["narration"] = fix(plate["narration"])
    plate["notes"] = [fix(n) for n in plate["notes"]]
    plate["general_note"] = fix(plate["general_note"])
    plate["spec"] = _map_strings(plate["spec"], fix)
    if isinstance(plate.get("overlay"), Mapping):
        plate["overlay"] = {
            **plate["overlay"],
            "items": [
                {**item, "label": fix(item.get("label") or ""), "line": fix(item.get("line") or "")}
                for item in plate["overlay"].get("items") or []
                if isinstance(item, Mapping)
            ],
        }
    # 札（overlay）は仕様が決まったあとで整える（部品キーは仕様から導く）。
    plate["overlay"] = normalize_overlay(draft.plate_type, plate["spec"], plate.get("overlay"))

    # 直したあとの仕様をもう一度通す（V4・V6 で形が崩れていないこと）。
    try:
        schema.validate_spec(draft.plate_type, plate["spec"])
        final = schema.PlateDraft.model_validate(
            {
                "plate_type": draft.plate_type,
                "title": plate["title"],
                "spec": plate["spec"],
                "caption": plate["caption"],
                "narration": plate["narration"],
                "notes": plate["notes"],
                "section": plate["section"],
                "general_note": plate["general_note"],
                "overlay": plate["overlay"],
                "sources": sources,
            }
        )
    except Exception:  # noqa: BLE001
        return None, _drop(title, "V1", REASON_V1)

    counts = bool(_COUNT_RE.search(plate_visible_text(plate))) or bool(plate["spec"].get("tally"))
    out = final.model_dump()
    out["flags"] = {
        "reconstructed": bool(any_reconstructed),
        "counts_need_check": counts,
        "verification_ran": False,
    }
    return out, None


def validate_plates(
    drafts: list[Any], material: Mapping[str, Any], *, max_plates: int | None = None
) -> tuple[list[dict], list[dict]]:
    """``(通った図, 落とした理由)`` を返す（純関数・入力を mutate しない）。

    通った図は保存形: ``schema.PlateDraft`` のキー（持ち手は ``sources`` に解決済み）+
    ``order``（0 始まりに振り直し・glance が先頭）+ ``flags``（``reconstructed`` /
    ``counts_need_check`` / ``verification_ran``=False）。
    落とした理由は ``{"title", "check": "V1".."V9"|"limit", "reason"}``（数値なしの事実文）。
    通った図は ``section`` の順に安定ソートし（glance / premises は各 1 枚まで）、``order`` を振り直す。
    絵の型の枚数は :func:`count_picture_plates` で数える。
    """
    limit = int(max_plates) if max_plates else schema.DEFAULT_MAX_PLATES
    passed: list[dict] = []
    dropped: list[dict] = []
    for draft in drafts or []:
        raw = _as_dict(draft)
        if raw is None:
            dropped.append(_drop("", "V1", REASON_V1))
            continue
        try:
            plate, reason = _check_one(raw, material)
        except Exception:  # noqa: BLE001 — 1 枚の検査の失敗で他の図を巻き込まない
            plate, reason = None, _drop(raw.get("title"), "V1", REASON_V1)
        if plate is not None:
            passed.append(plate)
        elif reason is not None:
            dropped.append(reason)

    kept: list[dict] = []
    seen_single: set[str] = set()
    single_reasons = {
        schema.PLATE_TYPE_GLANCE: REASON_DUPLICATE_GLANCE,
        schema.PLATE_TYPE_PREMISES: REASON_DUPLICATE_PREMISES,
        schema.PLATE_TYPE_SCENE: REASON_DUPLICATE_SCENE,
    }
    for plate in passed:
        ptype = plate["plate_type"]
        if ptype in single_reasons:
            if ptype in seen_single:
                dropped.append(_drop(plate["title"], "limit", single_reasons[ptype]))
                continue
            seen_single.add(ptype)
        kept.append(plate)
    ordered = sorted(kept, key=lambda p: _SECTION_RANK.get(p.get("section"), len(_SECTION_RANK)))
    # 上限を超えたら、構成の骨（舞台・限界・まとめ）を残し、間の節の後ろから外す。
    while len(ordered) > max(limit, 0):
        idx = next(
            (i for i in range(len(ordered) - 1, -1, -1) if ordered[i].get("section") not in _KEEP_ON_LIMIT),
            len(ordered) - 1,
        )
        extra = ordered.pop(idx)
        dropped.append(_drop(extra["title"], "limit", REASON_LIMIT))
    for i, plate in enumerate(ordered):
        plate["order"] = i
    return ordered, dropped


__all__ = [
    "CLOSED_WORLD_DENYLIST",
    "VERIFICATION_STATE_TERMS",
    "control_words",
    "count_picture_plates",
    "count_text_box_plates",
    "composition_issues",
    "normalize_overlay",
    "drop_excess_single_use",
    "drop_excess_same_type",
    "repeated_abbreviations",
    "undefined_result_labels",
    "undefined_key_terms",
    "missing_pin_tags",
    "relation_conflicts",
    "per_item_relation_conflicts",
    "near_duplicate_pairs",
    "trim_overlay_lines",
    "overlay_texts",
    "COMPOSITION_ISSUES",
    "has_backstage_text",
    "general_note_ok",
    "normalize_section",
    "forbidden_terms",
    "narration_ok",
    "number_tokens",
    "plate_visible_strings",
    "plate_visible_text",
    "quote_in_original",
    "section_of_quote",
    "unbracket_unquoted",
    "validate_plates",
]
