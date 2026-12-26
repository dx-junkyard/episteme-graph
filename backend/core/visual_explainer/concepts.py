"""論文の図解 — 「この論文ならではの概念」の図（AI が自由に描く SVG）。

設計: ``docs/features/paper_visual_explainer_design.md`` §21（PV3 の改訂 — 2026-12-13 オーナー裁定）。

本体の図（``builder`` の生成 1 コール）は閉じた部品のままで、型に無い概念は近い型で代用される。
ここでは、その論文に特有の概念を素材表から選び（1 コール）、概念ごとに AI が SVG を描く（概念 1 つにつき
1 コール・サニタイザで落ちたときだけ理由を添えて 1 回描き直す）。

守ること:

- **特有の概念は逐語の根拠を持つ**。概念ごとに節の本文からの逐語引用を 1 つ以上求め、原文に無い引用しか
  持たない概念は落とす（概念を創作させない）。
- **SVG は ``freeform.clean_svg`` を通ったものだけ**（``schema.FreeformSpec`` が保存の前にもう一度通す）。
- 図の中の文字・題・説明文・読み上げ原稿には本体の図と同じ機械検査を当てる（内部 ID・禁止語・解析の事情の語・
  数値は挙げた節に在るものだけ・かぎ括弧は逐語引用だけ）。落とすのは図単位。
- LLM 関数は呼び出し側（``builder``）が渡す（テストの差し替え口を builder の 1 箇所に保つ）。
- 例外は外に出さない。失敗は「特有の概念の図なし」で、本体の図の保存を止めない。
"""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Mapping

from pydantic import BaseModel, ConfigDict, Field

from core.display_projection import INTERNAL_ID_TOKEN_RE, contains_pipeline_policy_token
from core.llm_usage import usage_context
from core.llm_worker.single_shot import structured_call
from core.text_excerpt import excerpt as cut_excerpt
from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE
from core.visual_explainer import schema
from core.visual_explainer.freeform import (
    FREEFORM_ALT_MAX_CHARS,
    FREEFORM_SVG_MAX_BYTES,
    SvgRejected,
    clean_svg,
    svg_texts,
)
from core.visual_explainer.material import prompt_table
from core.visual_explainer import validator as v

logger = logging.getLogger(__name__)

FEATURE_CONCEPT = "admin:visual_explainer_concept"

#: 概念を選ぶ 1 コール + 概念ごとに描く 1 コール + 描き直し 1 回。
MAX_LLM_CALLS_PER_CONCEPT = 2

REASON_NO_QUOTE = "この概念を述べる論文の文（逐語引用）が確認できませんでした。"
REASON_SVG = "描いた図が保存できる形ではありませんでした。"
REASON_TEXT = "図か説明に、学習者向けでない文字が含まれていました。"
REASON_NUMBER = "図か説明に、挙げた節に無い数値が含まれていました。"
REASON_SHAPE = "概念の名前か説明が欠けていました。"
REASON_DUPLICATE = "ほかの図と同じ題でした。"

SELECT_INTRO = (
    "論文の解析結果（素材表）から、**この論文に特有の重要な概念**を選び、JSON（concepts の配列）で返してください。"
)
SELECT_RULES: tuple[str, ...] = (
    "選ぶのは、この論文が新しく導入した・独自に定義した・この論文の議論の要になっている概念です。"
    "教科書に載っている一般的な概念だけの項目は選ばないでください。",
    "最大 {max_concepts} 個。重要な順に並べ、無理に数を埋めないでください（無ければ空の配列）。",
    "概念ごとに、その概念を述べている節の本文からの逐語引用（evidence_quotes）を 1 つ以上付けてください。"
    "引用は素材の節の本文（S）から一字一句そのまま写し、文を省いた跡「…」をまたがないでください。要約（B・T）の文は引用にできません。",
    "name は概念の名前を短く（{name_chars} 字以内）。論文の語をそのまま使い、新しい呼び名を作らないでください。",
    "explanation は、その概念が何で、この論文の中でなぜ要になるのかを、分野に初めてふれる学部生に向けて 2〜4 文で書いてください。",
    "narration は読み上げ原稿です。聞き手向けに 4〜6 文、1 文は短く、記号は読みで書き、LaTeX と markdown を書かないでください。",
    "visual_idea は、その概念を 1 枚の絵にするなら何をどう描くかを 2〜3 文で書いてください（形・配置・動きの向き）。"
    "絵で伝わる具体的な像を選び、箱と矢印だけの図にしないでください。",
    "数値は、引用した節に書かれているものだけを使ってください。かぎ括弧「」は逐語引用にだけ使ってください。",
    "検証された・確かめられたといった、確からしさの評価は書かないでください。",
    "既に作ってある図（下の一覧）と同じ題にしないでください。同じ内容の繰り返しではなく、この論文ならではの概念に絞ってください。",
    "{language_rule}",
)

DRAW_INTRO = (
    "次の概念を 1 枚の絵にしてください。出力は JSON（svg と alt）です。"
    "svg は完結した SVG 文書（<svg …>…</svg>）、alt は絵に描いたものの文字による説明（1〜2 文）です。"
)
DRAW_RULES: tuple[str, ...] = (
    "viewBox は \"0 0 960 540\"。root の <svg> に xmlns=\"http://www.w3.org/2000/svg\" と viewBox を必ず付けてください。",
    "絵として美しく仕上げてください: 背景の面を必ず敷き（全面の rect。単色かグラデーション）、色は 3〜4 色に絞り、"
    "linearGradient / radialGradient・不透明度・滑らかな path（曲線）を使って奥行きと光を出してください。"
    "余白を広く取り、主役の形を大きく中央寄りに置いてください。",
    "箱と矢印だけのフローチャートにしないでください。概念の像（形・重なり・流れ・変化）そのものを描いてください。",
    "使える要素は svg / g / path / rect / circle / ellipse / line / polyline / polygon / text / tspan / defs / marker / "
    "title / desc / linearGradient / radialGradient / stop / clipPath / use だけです。"
    "style 要素・filter・image・foreignObject・script・animate・外部への参照（http の URL・外部ファイル）は使えません。"
    "色や線は属性（fill・stroke・opacity など）で指定してください。",
    "図の中の文字（text）は 8 個まで。1 つは 16 字以内、font-size は 20 以上、font-family は sans-serif。"
    "文字が形や枠・ほかの文字と重ならず、viewBox からはみ出さない位置に置いてください。"
    "背景と文字の明るさの差を十分に取ってください。",
    "図の中の文字は、概念の名前と説明に出てくる語だけにしてください。数値・式・LaTeX・英字の内部名は書かないでください。"
    "記号が要るときは Unicode の文字で書いてください。",
    "題・説明文は図の外に別に表示されます。図の中に長い文や題を書かないでください。",
    "{language_rule}",
)
DRAW_REPAIR = (
    "前の SVG は次の理由で保存できませんでした: {reason}\n"
    "理由を直して、同じ JSON の形（svg と alt）でもう一度描いてください。"
)

_FORBID = ConfigDict(extra="forbid")


class ConceptPick(BaseModel):
    model_config = _FORBID

    name: str
    explanation: str
    narration: str
    visual_idea: str
    evidence_quotes: list[str] = Field(default_factory=list)
    source_handles: list[str] = Field(default_factory=list)


class ConceptPicksOutput(BaseModel):
    model_config = _FORBID

    concepts: list[ConceptPick] = Field(default_factory=list)


class ConceptDrawing(BaseModel):
    model_config = _FORBID

    svg: str
    alt: str


def _language_rule(language: str) -> str:
    if language == "en":
        return "Write every text (name, explanation, narration, labels in the picture, alt) in English."
    return "文字はすべて日本語で書いてください（論文の固有の語は原語のままでかまいません）。"


def _data_block(title: str, payload: Any) -> str:
    return (
        f"# {title}\n"
        + UNTRUSTED_SOURCE_NOTICE
        + "\n```json\n"
        + json.dumps(payload, ensure_ascii=False, indent=1)
        + "\n```"
    )


def build_selection_prompt(material: Mapping[str, Any], *, max_concepts: int, existing_titles: list[str]) -> str:
    language = str(material.get("language") or "ja")
    rules = [
        r.format(max_concepts=int(max_concepts), name_chars=schema.TITLE_MAX_CHARS, language_rule=_language_rule(language)) for r in SELECT_RULES
    ]
    parts = [
        SELECT_INTRO,
        "# 規則\n" + "\n".join(f"- {r}" for r in rules),
        "# 概念 1 つの形\n"
        "{name: 文字, explanation: 文字, narration: 文字, visual_idea: 文字, "
        "evidence_quotes: [節の本文からの逐語引用, …], source_handles: [素材表の持ち手（S1・E3 など）, …]}",
        "# 既に作ってある図の題\n" + ("\n".join(f"- {t}" for t in existing_titles) or "（なし）"),
        _data_block("素材表（持ち手つき）", prompt_table(material)),
    ]
    return "\n\n".join(parts)


def build_drawing_prompt(concept: Mapping[str, Any], *, language: str) -> str:
    rules = [r.format(language_rule=_language_rule(language)) for r in DRAW_RULES]
    payload = {
        "name": str(concept.get("name") or ""),
        "explanation": str(concept.get("explanation") or ""),
        "visual_idea": str(concept.get("visual_idea") or ""),
    }
    return "\n\n".join(
        [
            DRAW_INTRO,
            "# 規則\n" + "\n".join(f"- {r}" for r in rules),
            _data_block("描く概念", payload),
        ]
    )


def _as_dict(response: Any) -> dict | None:
    if isinstance(response, BaseModel):
        return response.model_dump()
    if isinstance(response, dict):
        return response
    return None


def _drop(title: Any, check: str, reason: str) -> dict:
    return {"title": str(title or ""), "check": check, "reason": reason}


def _text_problem(strings: list[str], language: str) -> bool:
    """内部 ID・運用の語・禁止語を含むか。

    閉じた部品の図に掛ける「仕様の欄名の完全一致」（``validator.has_backstage_text``）は**掛けない**。
    概念の図には欄が無く、概念の名前は論文の語を併記する（例「ラプラス項（Laplace term）」）ので、
    ``term`` / ``state`` のような欄名と同じ英単語が当たって正しい図を落とした（実物のやり直しで 6 枚）。
    """
    del language  # 言語に依る検査は無い（引数は呼び出し側の形をそろえるために残す）
    for text in strings:
        if INTERNAL_ID_TOKEN_RE.search(text) or contains_pipeline_policy_token(text):
            return True
    lowered = [t.casefold() for t in strings]
    return any(term.casefold() in t for term in v.forbidden_terms() for t in lowered)


def concept_title(name: Any) -> str:
    """概念の名前を図の題にする。上限を超えるときだけ、語と ``$…$`` の途中を避けて切る（IK-1465）。"""
    return cut_excerpt(name, schema.CONCEPT_TITLE_MAX_CHARS - 1, keep_dollar_math=True)


def check_concept(
    concept: Mapping[str, Any], drawing: Mapping[str, Any], material: Mapping[str, Any]
) -> tuple[dict | None, dict | None]:
    """概念 1 つを保存形の図にする。``(図, 落とした理由)`` のどちらか一方を返す（純関数）。"""
    language = str(material.get("language") or "ja")
    title = concept_title(concept.get("name"))
    caption = str(concept.get("explanation") or "").strip()[: schema.CAPTION_MAX_CHARS]
    if not title or not caption:
        return None, _drop(title, "concept", REASON_SHAPE)
    narration = str(concept.get("narration") or "").strip()
    if not v.narration_ok(narration):
        narration = ""

    # 逐語の根拠（節の本文に在る引用だけ）。
    quotes: list[tuple[str, str]] = []
    for quote in concept.get("evidence_quotes") or []:
        if isinstance(quote, str) and v.quote_in_original(quote, material):
            sid = v.section_of_quote(quote, material)
            if sid:
                quotes.append((quote.strip(), sid))
    if not quotes:
        return None, _drop(title, "concept", REASON_NO_QUOTE)
    index = material.get("handles") or {}
    handles = [
        h
        for h in dict.fromkeys(v._normalize_handle(h) for h in concept.get("source_handles") or [])  # noqa: SLF001
        if h in index
    ]
    sources, section_ids, equation_ids = v._resolve_sources(  # noqa: SLF001
        handles, quotes[: schema.SOURCES_MAX_PER_PLATE], material
    )

    try:
        svg = clean_svg(drawing.get("svg"))
    except SvgRejected:
        return None, _drop(title, "concept", REASON_SVG)
    except Exception:  # noqa: BLE001
        return None, _drop(title, "concept", REASON_SVG)
    alt = " ".join(str(drawing.get("alt") or "").split())[:FREEFORM_ALT_MAX_CHARS]

    original_norm = v._ws(material.get("original_text"))  # noqa: SLF001
    fix = lambda s: v.unbracket_unquoted(s, original_norm)  # noqa: E731
    title, caption, narration, alt = fix(title), fix(caption), fix(narration), fix(alt)

    plate = {
        "plate_type": schema.PLATE_TYPE_FREEFORM,
        "title": title,
        "spec": {"svg": svg, "alt": alt},
        "caption": caption,
        "narration": narration,
        "notes": [],
        "section": schema.CONCEPT_SECTION,
        "general_note": "",
        "overlay": schema.PlateOverlay().model_dump(),
        "sources": sources,
    }
    visible = v.plate_visible_strings(plate)
    if _text_problem(visible, language):
        return None, _drop(title, "concept", REASON_TEXT)
    number_haystack, _math = v._haystacks(section_ids, equation_ids, material, whole=False)  # noqa: SLF001
    known = set(v.number_tokens(number_haystack))
    claimed = [t for text in visible for t in v.number_tokens(text)]
    if any(v.needs_number_check(t) and t not in known for t in claimed):
        return None, _drop(title, "concept", REASON_NUMBER)

    try:
        final = schema.PlateDraft.model_validate(plate)
        schema.validate_spec(final.plate_type, final.spec)
    except Exception:  # noqa: BLE001
        return None, _drop(title, "concept", REASON_SVG)
    out = final.model_dump()
    equations = material.get("equations") or {}
    out["flags"] = {
        "reconstructed": any((equations.get(e) or {}).get("reconstructed") for e in equation_ids),
        "counts_need_check": False,
    }
    return out, None


def _draw(
    concept: Mapping[str, Any],
    *,
    language: str,
    model: str | None,
    structured_fn: Callable[..., Any],
) -> dict | None:
    """概念 1 つを描く。サニタイザで落ちたら理由を添えて 1 回だけ描き直す。描けなければ None。"""
    content = build_drawing_prompt(concept, language=language)
    messages: Any = content
    for attempt in range(MAX_LLM_CALLS_PER_CONCEPT):
        try:
            drawing = _as_dict(
                structured_call(
                    messages,
                    ConceptDrawing,
                    structured_fn=structured_fn,
                    model=model,
                    degraded=None,
                    log_label="visual explainer concept draw",
                )
            )
        except Exception:  # noqa: BLE001
            logger.warning("visual explainer concept: drawing failed", exc_info=True)
            return None
        if drawing is None:
            return None
        try:
            clean_svg(drawing.get("svg"))
            return drawing
        except SvgRejected as exc:
            reason = exc.reason
        except Exception:  # noqa: BLE001
            reason = REASON_SVG
        if attempt + 1 >= MAX_LLM_CALLS_PER_CONCEPT:
            return drawing  # check_concept が理由つきで落とす
        messages = [
            {"role": "user", "content": content},
            {"role": "user", "content": DRAW_REPAIR.format(reason=reason)},
        ]
    return None


def build_concept_plates(
    material: Mapping[str, Any],
    *,
    existing_plates: list[dict],
    max_concepts: int,
    document_id: str,
    user_id: str,
    model: str | None,
    structured_fn: Callable[..., Any],
    dismissed: set[tuple[str, str]] | None = None,
) -> tuple[list[dict], list[dict]]:
    """``(特有の概念の図, 落とした理由)``。``max_concepts <= 0`` なら AI を呼ばず空を返す。"""
    limit = int(max_concepts or 0)
    if limit <= 0 or not material.get("has_material"):
        return [], []
    from core.visual_explainer.store import normalize_title

    language = str(material.get("language") or "ja")
    existing_titles = [str(p.get("title") or "") for p in existing_plates or [] if p.get("title")]
    taken = {normalize_title(t) for t in existing_titles}
    blocked = {title for ptype, title in (dismissed or set()) if ptype == schema.PLATE_TYPE_FREEFORM}
    plates: list[dict] = []
    dropped: list[dict] = []
    with usage_context(FEATURE_CONCEPT, user_id=user_id or None, document_id=document_id or None):
        try:
            picked = _as_dict(
                structured_call(
                    build_selection_prompt(material, max_concepts=limit, existing_titles=existing_titles),
                    ConceptPicksOutput,
                    structured_fn=structured_fn,
                    model=model,
                    degraded=None,
                    log_label="visual explainer concept select",
                )
            )
        except Exception:  # noqa: BLE001
            logger.warning("visual explainer concept: selection failed document=%s", document_id, exc_info=True)
            return [], []
        concepts = [c for c in ((picked or {}).get("concepts") or []) if isinstance(c, dict)][:limit]
        for concept in concepts:
            key = normalize_title(concept_title(concept.get("name")))
            if not key:
                dropped.append(_drop(concept.get("name"), "concept", REASON_SHAPE))
                continue
            if key in taken or key in blocked:
                dropped.append(_drop(concept.get("name"), "concept", REASON_DUPLICATE))
                continue
            # 逐語の根拠が無い概念は描く前に落とす（描画の 1 コールを使わない）。
            if not any(
                isinstance(q, str) and v.quote_in_original(q, material) and v.section_of_quote(q, material)
                for q in concept.get("evidence_quotes") or []
            ):
                dropped.append(_drop(concept.get("name"), "concept", REASON_NO_QUOTE))
                continue
            drawing = _draw(concept, language=language, model=model, structured_fn=structured_fn)
            if drawing is None:
                dropped.append(_drop(concept.get("name"), "concept", REASON_SVG))
                continue
            plate, reason = check_concept(concept, drawing, material)
            if plate is None:
                if reason is not None:
                    dropped.append(reason)
                continue
            taken.add(key)
            plates.append(plate)
    return plates, dropped


def merge_concept_plates(
    plates: list[dict], findings: list[dict], concept_plates: list[dict]
) -> tuple[list[dict], list[dict], list[int]]:
    """特有の概念の図を並びに差し込み、``order`` を振り直す。

    差し込む位置は :data:`schema.CONCEPT_AFTER_SECTIONS` の最後の図の後ろ（無ければ 1 枚目の後ろ）。
    戻り値は ``(並べ直した図, plate_order を付け替えた指摘, 特有の概念の図の order の列)``。入力は mutate しない。
    """
    if not concept_plates:
        return list(plates), list(findings or []), []
    main = [dict(p) for p in plates]
    index = 0
    for i, plate in enumerate(main):
        if plate.get("section") in schema.CONCEPT_AFTER_SECTIONS:
            index = i + 1
    if index == 0 and main:
        index = 1
    merged = main[:index] + [dict(p) for p in concept_plates] + main[index:]
    remap: dict[int, int] = {}
    concept_orders: list[int] = []
    for new_order, plate in enumerate(merged):
        if index <= new_order < index + len(concept_plates):
            concept_orders.append(new_order)
            plate["order"] = new_order
            continue
        old = plate.get("order")
        if isinstance(old, int):
            remap[old] = new_order
        plate["order"] = new_order
    # 全体に掛かる指摘（plate_order なし）は本体の最初の図に付ける（保存のときに概念の図へ流れないように）。
    first_main = next((p["order"] for p in merged if p["order"] not in concept_orders), None)
    moved: list[dict] = []
    for finding in findings or []:
        if not isinstance(finding, dict):
            continue
        order = finding.get("plate_order")
        if isinstance(order, int):
            if order not in remap:
                continue
            moved.append({**finding, "plate_order": remap[order]})
        else:
            moved.append({**finding, "plate_order": first_main})
    return merged, moved, concept_orders


__all__ = [
    "FEATURE_CONCEPT",
    "MAX_LLM_CALLS_PER_CONCEPT",
    "FREEFORM_SVG_MAX_BYTES",
    "build_concept_plates",
    "build_drawing_prompt",
    "build_selection_prompt",
    "check_concept",
    "merge_concept_plates",
]
