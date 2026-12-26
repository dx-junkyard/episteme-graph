"""論文の図解 — 生成 + 照合 + 保存の唯一の入口（担当 B）。

設計: ``docs/features/paper_visual_explainer_design.md`` §6・§7。

流れ: 素材（非 LLM）→ 素材が無ければ AI を呼ばず ``skipped`` → 生成 1 コール
（``core/llm_worker/single_shot.structured_call``・U層 ``admin:visual_explainer``・モデルは引数 >
M層の scene ``visual_explainer``）→ 機械検査（``validator.validate_plates``）→ 通った図が 0 枚、
絵の型が :data:`schema.MIN_PICTURE_PLATES` 枚に満たない、または文の箱の型が
:data:`schema.MAX_TEXT_BOX_PLATES` 枚を超える、または構成の規則（``validator.composition_issues`` — 同じ絵の型は
2 枚まで・mix_separate は 1 枚まで・stage が scene 以外の絵の型か）に違反するなら、理由を添えて 1 回だけ
作り直し（作り直しは合計 1 回。絵の型の最少までの枚数 → 文の箱の超過の少なさ → 構成の違反の少なさ、の順で
劣らなければ作り直した版を採る。構成の違反が残っても図は落とさない）→ それでも 0 枚なら保存せず ``failed`` → 独立照合 1 コール → 指摘が付いたら、指摘と前回の図を
添えて 1 回だけ作り直し → もう 1 回照合し、指摘の付いた図の枚数が少ない方の版を採る（同数なら後の版。
作り直した版が検査で 0 枚・照合が行われない・絵の型が減って最少を割る、のいずれかなら前の版）→
見送り済みと同じ型・題を外す → ``store.save_candidates``。1 回の操作で AI は最大 5 コール
（生成・作り直し・照合・指摘による作り直し・再照合）。

- LLM 関数は**このモジュールの属性**（``generate_text_with_structured_output``）で、テストは
  ``patch("core.visual_explainer.builder.generate_text_with_structured_output")`` で差し替える。
  照合にも同じ関数を渡す。
- 回数の上限（CostGate）はルート側が消費する。ここでは数えない。
- LLM の例外は外に出さず ``failed``。監査はルート側（保存した行 ID を受け取って記帳する）。
- 後からパイプラインのステージを足す場合も、この関数を通す。
"""

from __future__ import annotations

import logging
from typing import Any, Mapping

from pydantic import BaseModel

from core.llm import generate_text_with_structured_output
from core.llm_usage import usage_context
from core.llm_worker.single_shot import structured_call
from core.postgres import get_session
from core.visual_explainer import concepts as concepts_mod
from core.visual_explainer import prompt, schema, store
from core.visual_explainer.material import build_material
from core.visual_explainer import validator as validator_mod
from core.visual_explainer.validator import (
    composition_issues,
    count_picture_plates,
    count_text_box_plates,
    drop_excess_same_type,
    drop_excess_single_use,
    trim_overlay_lines,
    missing_pin_tags,
    relation_conflicts,
    undefined_key_terms,
    undefined_result_labels,
    validate_plates,
    has_backstage_text,
    forbidden_terms,
)
from core.display_projection import INTERNAL_ID_TOKEN_RE, contains_pipeline_policy_token
from core.visual_explainer.verify import run_verification

logger = logging.getLogger(__name__)

FEATURE_GENERATE = "admin:visual_explainer"
CREATED_BY = "visual_explainer"

STATUS_SAVED = "saved"
STATUS_SKIPPED = "skipped"
STATUS_FAILED = "failed"

NOTICE_SAVED = (
    "図解の候補を保存しました。照合の指摘が付かなかった図は「AI による図解（未確認）」の表示つきで"
    "学習者に出ます。出したくない図は見送ってください。"
)
NOTICE_SAVED_WITHOUT_VERIFICATION = "図解の候補を保存しました。照合は行われていないため、承認するまで学習者には出ません。"
NOTICE_SKIPPED_NO_MATERIAL = "この論文には、図解の素材になる解析結果（論文の骨格・中心命題）がありません。"
NOTICE_MATERIAL_FAILED = "解析結果を読み出せなかったため、図解を作れませんでした。"
NOTICE_LLM_FAILED = "AI の呼び出しが失敗したため、図解を作れませんでした。"
NOTICE_ALL_DROPPED = "作った図がすべて機械検査で落ちたため、保存していません。"
NOTICE_SAVE_FAILED = "図解の候補を保存できませんでした。"
NOTICE_NOTHING_SAVED = "見送り済みの図と重なったため、新しい候補はありません。"

REASON_DISMISSED_DUPLICATE = "見送り済みの図と同じ型・同じ題でした。"

#: 本体の図の LLM 呼び出しの上限（生成・作り直し・照合・指摘による作り直し・再照合）。
MAX_LLM_CALLS_PER_OPERATION = 5
#: 特有の概念の図（§21）の LLM 呼び出しの上限: 概念を選ぶ 1 + 概念ごとに描く（描き直しを含め 2）+ 照合 1。
def max_concept_llm_calls(max_concepts: int) -> int:
    n = max(0, int(max_concepts or 0))
    return 0 if n == 0 else 1 + n * concepts_mod.MAX_LLM_CALLS_PER_CONCEPT + 1


def findings_plate_count(findings: list[dict]) -> int:
    """指摘の付いた図の枚数（全体に掛かる指摘 = plate_order が None は 1 枚と数える）。"""
    keys = set()
    for finding in findings or []:
        order = finding.get("plate_order") if isinstance(finding, dict) else None
        keys.add(order if isinstance(order, int) else "*")
    return len(keys)


def _result(status: str, notice: str, *, saved_ids=None, dropped=None, verification_ran=False) -> dict:
    return {
        "status": status,
        "saved_ids": list(saved_ids or []),
        "dropped": [
            {"title": str(d.get("title") or ""), "reason": str(d.get("reason") or "")}
            for d in (dropped or [])
        ],
        "notice": notice,
        "verification_ran": bool(verification_ran),
    }


def _max_plates() -> int:
    try:
        from core.config import get_settings

        value = int(getattr(get_settings(), "visual_explainer_max_plates", schema.DEFAULT_MAX_PLATES))
        return value if value > 0 else schema.DEFAULT_MAX_PLATES
    except Exception:  # noqa: BLE001
        return schema.DEFAULT_MAX_PLATES


def _max_concepts() -> int:
    try:
        from core.config import get_settings

        value = int(
            getattr(get_settings(), "visual_explainer_max_concept_plates", schema.DEFAULT_MAX_CONCEPT_PLATES)
        )
        return max(0, value)
    except Exception:  # noqa: BLE001
        return schema.DEFAULT_MAX_CONCEPT_PLATES


def _add_concept_plates(
    passed: list[dict],
    findings: list[dict],
    *,
    material: dict,
    dismissed: set,
    doc_id: str,
    user_id: str,
    model: str | None,
) -> tuple[list[dict], list[dict], list[dict]]:
    """本体の図に「この論文ならではの概念」の図（AI が自由に描く SVG）を足す。

    戻り値は ``(図, 指摘, 落とした理由)``。特有の概念の図は本体とは別の 1 コールで照合し、照合が行われたかを
    図ごとの ``flags.verified_separately`` に持たせる（照合が行われなかった図は学習者に出ない）。
    失敗しても本体の図はそのまま返す。
    """
    try:
        concept_plates, concept_dropped = concepts_mod.build_concept_plates(
            material,
            existing_plates=passed,
            max_concepts=_max_concepts(),
            document_id=doc_id,
            user_id=user_id,
            model=model,
            structured_fn=generate_text_with_structured_output,
            dismissed=dismissed,
        )
    except Exception:  # noqa: BLE001 — 特有の概念の図の失敗で本体の図の保存を止めない
        logger.warning("visual explainer: concept plates failed document=%s", doc_id, exc_info=True)
        return passed, findings, []
    if not concept_plates:
        return passed, findings, concept_dropped
    merged, moved, concept_orders = concepts_mod.merge_concept_plates(passed, findings, concept_plates)
    drawn = [p for p in merged if p.get("order") in concept_orders]
    c_findings, c_ran = run_verification(
        drawn,
        material,
        document_id=doc_id,
        user_id=user_id,
        model=model,
        structured_fn=generate_text_with_structured_output,
    )
    first = min(concept_orders)
    for finding in c_findings:
        if not isinstance(finding.get("plate_order"), int):
            finding["plate_order"] = first
    for plate in drawn:
        plate["flags"] = {**(plate.get("flags") or {}), "verified_separately": bool(c_ran)}
    return merged, moved + c_findings, concept_dropped


class _Drafts(list):
    """生成の図の列（list）に、結論の 1 文と鍵の用語を添えたもの（無ければ空）。"""

    core_message: str = ""
    key_terms: list[str] = []


def _core_of(drafts: Any) -> tuple[str, list[str]]:
    core = str(getattr(drafts, "core_message", "") or "").strip()[: schema.CORE_MESSAGE_MAX_CHARS]
    terms = [
        str(t).strip()[: schema.SHORT_TEXT_MAX_CHARS]
        for t in (getattr(drafts, "key_terms", None) or [])
        if isinstance(t, str) and str(t).strip()
    ][: schema.KEY_TERMS_MAX]
    return core, terms


#: 1 枚目の図の notes に残す「結論: …／鍵の用語: …」の行の頭（作り直しの入力から外すときの見分けにも使う）。
_CORE_NOTE_PREFIXES: tuple[str, ...] = ("結論: ", "鍵の用語: ")


def _without_core_note(plates: list[dict]) -> list[dict]:
    """:func:`_attach_core_note` が足した行を外した写し。

    付けたまま作り直しに渡すと、AI が notes に写し、結論が変わったときに古い行が新しい行と並んで残る（IK-1506）。
    """
    return [
        {**p, "notes": [n for n in p.get("notes") or [] if not str(n).startswith(_CORE_NOTE_PREFIXES)]}
        for p in plates
    ]


def _attach_core_note(plates: list[dict], core: str, terms: list[str]) -> None:
    """結論の 1 文と鍵の用語を、1 枚目の図の notes に「結論: …／鍵の用語: …」として残す。

    notes は学習者にも見えるので、内部 ID・検証の状態・煽りの語・仕様の欄名を含むときは残さない。notes の上限
    （4 行）に空きが無ければ残さない。
    """
    if not plates or not (core or terms):
        return
    parts = []
    if core:
        parts.append(f"結論: {core}")
    if terms:
        parts.append("鍵の用語: " + "・".join(terms))
    note = "／".join(parts)[: schema.LINE_TEXT_MAX_CHARS]
    if (
        INTERNAL_ID_TOKEN_RE.search(note)
        or contains_pipeline_policy_token(note)
        or any(term.casefold() in note.casefold() for term in forbidden_terms())
        or has_backstage_text(note, note=True)
    ):
        return
    notes = list(plates[0].get("notes") or [])
    if len(notes) >= 4:
        return
    plates[0]["notes"] = notes + [note]


def _plates_of(response: Any) -> list[dict] | None:
    """構造化出力（pydantic か dict）から ``plates`` の列を取り出す。取れなければ None。

    結論の 1 文（``core_message``）と鍵の用語（``key_terms``）は、返す列の属性に添える。
    """
    if response is None:
        return None
    if isinstance(response, BaseModel):
        data = response.model_dump()
    elif isinstance(response, dict):
        data = response
    else:
        return None
    plates = data.get("plates")
    if not isinstance(plates, list):
        return None
    out = _Drafts(p.model_dump() if isinstance(p, BaseModel) else p for p in plates)
    out.core_message = str(data.get("core_message") or "")
    terms = data.get("key_terms")
    out.key_terms = [str(t) for t in terms] if isinstance(terms, list) else []
    return out


def _generate(messages: Any, model: str | None) -> list[dict] | None:
    response = structured_call(
        messages,
        schema.PlatesLLMWire,
        structured_fn=generate_text_with_structured_output,
        model=model,
        degraded=None,
        log_label="visual explainer generate",
    )
    return _plates_of(response)


def _previous_findings(rows: list[dict]) -> list[dict]:
    out: list[dict] = []
    for row in rows:
        if row.get("status") not in ("candidate", "approved"):
            continue
        evidence = row.get("evidence") if isinstance(row.get("evidence"), dict) else {}
        for finding in evidence.get("review_findings") or []:
            if isinstance(finding, dict):
                out.append(finding)
    return out


def _dismissed_keys(rows: list[dict]) -> set[tuple[str, str]]:
    keys: set[tuple[str, str]] = set()
    for row in rows:
        if row.get("status") != "dismissed":
            continue
        evidence = row.get("evidence") if isinstance(row.get("evidence"), dict) else {}
        keys.add((str(evidence.get("plate_type") or ""), store.normalize_title(evidence.get("title"))))
    return keys


def _without_dismissed(
    plates: list[dict], dismissed: set[tuple[str, str]]
) -> tuple[list[dict], list[dict]]:
    kept: list[dict] = []
    removed: list[dict] = []
    for plate in plates:
        key = (str(plate.get("plate_type") or ""), store.normalize_title(plate.get("title")))
        if key in dismissed:
            removed.append({"title": plate.get("title"), "check": "dismissed", "reason": REASON_DISMISSED_DUPLICATE})
        else:
            kept.append(plate)
    for i, plate in enumerate(kept):
        plate["order"] = i
    return kept, removed


def learner_displayable_count(plates: list[dict], findings: list[dict] | None) -> int:
    """学習者に出せる図の枚数（論文との食い違いの指摘 = clarity 以外が付いていない図の数）。

    全体に掛かる指摘（plate_order が None）は、保存のときと同じく最初の図に付くものとして数える
    （``store.save_candidates``）。
    """
    orders = [p.get("order") for p in plates if isinstance(p.get("order"), int)]
    first = min(orders) if orders else None
    blocked: set = set()
    for finding in findings or []:
        if not isinstance(finding, dict) or finding.get("kind") not in schema.DISPLAY_BLOCKING_FINDING_KINDS:
            continue
        order = finding.get("plate_order")
        blocked.add(order if isinstance(order, int) else first)
    return sum(1 for p in plates if p.get("order") not in blocked)


def _shape_rank(plates: list[dict], findings: list[dict] | None = None) -> tuple[int, ...]:
    """作り直しの版の比べ方。

    照合の指摘（``findings``）を渡したときは、学習者に出せる図の枚数（:func:`learner_displayable_count`）を
    最優先の項にする（13 周目: 照合の指摘が収まらず、作り直すたびに出せる図が減った）。
    続けて、絵の型の枚数（最少までは多いほど良い）→ 文の箱の型の超過（少ないほど良い）→ 構成の規則の違反の種類
    （少ないほど良い・:func:`validator.composition_issues`）。
    """
    pictures = min(count_picture_plates(plates), schema.MIN_PICTURE_PLATES)
    over = max(0, count_text_box_plates(plates) - schema.MAX_TEXT_BOX_PLATES)
    shape = (pictures, -over, -len(composition_issues(plates)))
    if findings is None:
        return shape
    return (learner_displayable_count(plates, findings),) + shape


def _check(drafts: Any, material: dict, max_plates: int, dismissed: set) -> tuple[list[dict], list[dict]]:
    passed, dropped = validate_plates(drafts, material, max_plates=max_plates)
    passed, removed = _without_dismissed(passed, dismissed)
    return passed, dropped + removed


#: 機械検出の指摘（relation と原稿の食い違い）の文の頭。前の版の機械の指摘を見分けて入れ替えるのに使う。
MACHINE_FINDING_PREFIX = "絵（relation）と原稿が逆のことを言っています: "
MACHINE_FINDING_SUGGESTION = (
    "原稿を正とし、relation を原稿に合わせて付け直してください。基準（baseline）は本当の値・入力した値・比べる相手の側、"
    "ずれる・狭まるのは原稿でそう言っている側です。"
)


def with_machine_findings(plates: list[dict], findings: list[dict] | None) -> list[dict]:
    """作り直しのあとも relation と原稿が食い違っている図に、機械検出の指摘（kind = clarity）を足す。

    種別を clarity にしているのは、文字の突き合わせが誤検出を出すため（14 周目の実測:「ずれが小さくなる」を「ずれる」と読み、
    正しい結果の図を止めた）。機械の指摘は作り直しの材料と教員への表示に使い、学習者への表示を止めるかどうかは
    独立照合（絵と原稿が逆なら error）に任せる。

    照合が見逃しても、論文との食い違いの指摘として学習者に出さない（教員の画面には出る・use_findings の作り直しにも
    渡る）。対象は ``validator.relation_conflicts``（peaks / plane_regions の relation と projection_shadow の向き）。
    前の版の機械の指摘は入れ替える（同じ指摘を重ねない）。照合を実行したかどうか（verification_ran）とは独立で、
    照合が行われなかった図はそもそも学習者に出ない。
    """
    kept = [
        f for f in findings or []
        if not (isinstance(f, dict) and str(f.get("quoted_text") or "").startswith(MACHINE_FINDING_PREFIX))
    ]
    for plate in plates or []:
        words = relation_conflicts([plate])
        order = plate.get("order")
        if not words or not isinstance(order, int):
            continue
        kept.append(
            {
                "kind": "clarity",
                "plate_order": order,
                "quoted_text": (MACHINE_FINDING_PREFIX + "、".join(words))[: schema.LEDE_MAX_CHARS],
                "source_quote": "",
                "suggestion": MACHINE_FINDING_SUGGESTION,
            }
        )
    return kept


#: 照合の指摘による作り直しで失ってはならない区画（前の版にあって新しい版に無ければ前の版を残す）。
KEEP_SECTIONS_ON_REVISION: tuple[str, ...] = ("question", "limits", "summary")


def _revise_with_findings(
    content: str,
    passed: list[dict],
    dropped: list[dict],
    findings: list[dict],
    *,
    core: str,
    key_terms: list[str],
    material: dict,
    max_plates: int,
    dismissed: set,
    doc_id: str,
    user_id: str,
    model: str | None,
) -> tuple[list[dict], list[dict], list[dict]]:
    """照合の指摘を添えて 1 回だけ作り直し、もう 1 回照合して、指摘の付いた図が少ない方の版を返す。

    戻り値は ``(図, 落とした理由, 指摘)``。作り直しの失敗・検査で 0 枚・再照合が行われない・
    絵の型が最少を割る（前の版が満たしていたのに）のいずれかなら前の版をそのまま返す。
    """
    messages = [
        {"role": "user", "content": content},
        {"role": "user", "content": prompt.build_revision_prompt(
            _without_core_note(passed), findings, core_message=core, key_terms=key_terms
        )},
    ]
    with usage_context(FEATURE_GENERATE, user_id=user_id or None, document_id=doc_id or None):
        try:
            revised = _generate(messages, model)
        except Exception:  # noqa: BLE001
            logger.warning("visual explainer: revision failed document=%s", doc_id, exc_info=True)
            revised = None
    if revised is None:
        return passed, dropped, findings
    r_passed, r_dropped = _check(revised, material, max_plates, dismissed)
    r_passed, r_excess = drop_excess_single_use(r_passed)
    r_passed, r_excess_same = drop_excess_same_type(r_passed)
    trim_overlay_lines(r_passed)
    r_core, r_terms = _core_of(revised)
    if not (r_core or r_terms):
        r_core, r_terms = core, key_terms
    _attach_core_note(r_passed, r_core, r_terms)
    r_dropped = r_dropped + r_excess + r_excess_same
    if not r_passed:
        return passed, dropped, findings
    floor = min(schema.MIN_PICTURE_PLATES, count_picture_plates(passed))
    if count_picture_plates(r_passed) < floor:
        return passed, dropped, findings
    # 構成の骨（問い・限界・まとめ）を作り直しで失うなら前の版を残す（11 周目: 指摘で限界の図が外れた）。
    before = {p.get("section") for p in passed}
    after = {p.get("section") for p in r_passed}
    if any(sec in before and sec not in after for sec in KEEP_SECTIONS_ON_REVISION):
        return passed, dropped, findings
    r_findings, r_ran = run_verification(
        r_passed,
        material,
        document_id=doc_id,
        user_id=user_id,
        model=model,
        structured_fn=generate_text_with_structured_output,
    )
    if not r_ran:
        return passed, dropped, findings
    r_findings = with_machine_findings(r_passed, r_findings)
    # 学習者に出せる図の枚数が減るなら前の版（収束の保険）。増えるなら新しい版。
    shown_before = learner_displayable_count(passed, findings)
    shown_after = learner_displayable_count(r_passed, r_findings)
    if shown_after < shown_before:
        return passed, dropped, findings
    if shown_after > shown_before:
        return r_passed, r_dropped, r_findings
    if findings_plate_count(r_findings) <= findings_plate_count(findings):
        return r_passed, r_dropped, r_findings
    return passed, dropped, findings


def build_and_store_plates(
    document_id: str,
    *,
    user_id: str,
    use_findings: bool = False,
    model: str | None = None,
    include_concepts: bool = True,
    artifacts: Mapping[str, Any] | None = None,
) -> dict:
    """図の候補を作って保存する。

    戻り値は ``{"status": "saved"|"skipped"|"failed", "saved_ids": [...],
    "dropped": [{"title", "reason"}], "notice": str, "verification_ran": bool}``
    （件数は数値で返さない — 教員に見せる文は事実文）。
    ``use_findings`` = いまの候補・承認済みの図に添えた照合の指摘を、前回の指摘として生成に加える。
    ``artifacts`` = 素材にする解析結果（省略時は採用 run。解析パイプラインの末尾のステージが実行中の run の
    結果を渡す）。
    ``include_concepts`` = 「この論文ならではの概念」の図（AI が自由に描く SVG）を足す（上限は設定
    ``visual_explainer_max_concept_plates``・0 なら足さない）。
    """
    doc_id = str(document_id or "")
    session = get_session()
    try:
        try:
            # 解析結果を渡されたときだけ引数で渡す（省略時は採用 run を読む従来の呼び出しのまま）。
            material = (
                build_material(session, doc_id)
                if artifacts is None
                else build_material(session, doc_id, artifacts=artifacts)
            )
        except Exception:  # noqa: BLE001
            logger.warning("visual explainer: material failed document=%s", doc_id, exc_info=True)
            return _result(STATUS_FAILED, NOTICE_MATERIAL_FAILED)
        if not material.get("has_material"):
            return _result(STATUS_SKIPPED, NOTICE_SKIPPED_NO_MATERIAL)

        try:
            existing = store.list_plates(session, doc_id)
        except Exception:  # noqa: BLE001 — 既存行が読めなくても作る（見送りの除外は store 側でも掛かる）
            logger.debug("visual explainer: existing plates unavailable document=%s", doc_id, exc_info=True)
            _rollback(session)
            existing = []
        dismissed = _dismissed_keys(existing)
        previous = _previous_findings(existing) if use_findings else []
        # 素材と既存行の読み取りはここまで。LLM の呼び出し（分単位）の間、読み取りの
        # トランザクションを開いたままにしない。
        _rollback(session)
        max_plates = _max_plates()
        content = prompt.build_generation_prompt(material, max_plates=max_plates, previous_findings=previous)

        with usage_context(FEATURE_GENERATE, user_id=user_id or None, document_id=doc_id or None):
            try:
                drafts = _generate(content, model)
            except Exception:  # noqa: BLE001
                logger.warning("visual explainer: generation failed document=%s", doc_id, exc_info=True)
                drafts = None
            if drafts is None:
                return _result(STATUS_FAILED, NOTICE_LLM_FAILED)
            passed, dropped = validate_plates(drafts, material, max_plates=max_plates)
            passed, removed = _without_dismissed(passed, dismissed)
            dropped = dropped + removed
            core, key_terms = _core_of(drafts)
            too_few = count_picture_plates(passed) < schema.MIN_PICTURE_PLATES
            too_many_boxes = count_text_box_plates(passed) > schema.MAX_TEXT_BOX_PLATES
            # 構成の規則の違反（文の箱の超過は上の too_many_boxes が言うので重ねない）。作り直しても残るなら
            # 図は落とさずそのまま通す。
            issues = [
                i
                for i in composition_issues(passed, key_terms=key_terms)
                if i != validator_mod.COMPOSITION_TEXT_BOXES
            ]
            if not passed or too_few or too_many_boxes or issues:
                repair_text = (
                    prompt.build_repair_prompt(
                        dropped, previous=drafts, core_message=core, key_terms=key_terms
                    )
                    if not passed
                    else prompt.build_too_few_pictures_prompt(
                        schema.MIN_PICTURE_PLATES,
                        too_few=too_few,
                        too_many_text_boxes=too_many_boxes,
                        composition=issues,
                        undefined_labels=undefined_result_labels(passed),
                        undefined_key_terms=undefined_key_terms(passed, key_terms),
                        missing_pins=missing_pin_tags(passed),
                        relation_words=relation_conflicts(passed),
                        previous=drafts,
                        dropped=[d for d in dropped if d.get("check") != "dismissed"],
                        core_message=core,
                        key_terms=key_terms,
                    )
                )
                messages = [
                    {"role": "user", "content": content},
                    {"role": "user", "content": repair_text},
                ]
                try:
                    repaired = _generate(messages, model)
                except Exception:  # noqa: BLE001
                    logger.warning("visual explainer: repair failed document=%s", doc_id, exc_info=True)
                    repaired = None
                if repaired is not None:
                    r_passed, r_dropped = _check(repaired, material, max_plates, dismissed)
                    # 作り直した版が前の版より絵の型を減らすなら前の版を残す（0 枚の版は必ず置き換える）。
                    if r_passed and (not passed or _shape_rank(r_passed) >= _shape_rank(passed)):
                        passed, dropped = r_passed, r_dropped
                        r_core, r_terms = _core_of(repaired)
                        if r_core or r_terms:
                            core, key_terms = r_core, r_terms
                    elif not passed:
                        dropped = r_dropped
            if not passed:
                notice = NOTICE_NOTHING_SAVED if dropped and all(
                    d.get("check") == "dismissed" for d in dropped
                ) else NOTICE_ALL_DROPPED
                return _result(STATUS_FAILED, notice, dropped=dropped)

        # 作り直しのあとでも残った「1 本に 1 枚」の型の 2 枚目以降は落とす（照合の前 — 指摘の図番号をずらさない）。
        passed, excess = drop_excess_single_use(passed)
        passed, excess_same = drop_excess_same_type(passed)
        trim_overlay_lines(passed)
        _attach_core_note(passed, core, key_terms)
        dropped = dropped + excess + excess_same

        findings, ran = run_verification(
            passed,
            material,
            document_id=doc_id,
            user_id=user_id,
            model=model,
            structured_fn=generate_text_with_structured_output,
        )
        # 作り直しのあとも残った relation と原稿の食い違いは、機械検出の指摘（error）として足す（13 周目）。
        findings = with_machine_findings(passed, findings)
        if ran and findings:
            passed, dropped, findings = _revise_with_findings(
                content,
                passed,
                dropped,
                findings,
                core=core,
                key_terms=key_terms,
                material=material,
                max_plates=max_plates,
                dismissed=dismissed,
                doc_id=doc_id,
                user_id=user_id,
                model=model,
            )

        # 「この論文ならではの概念」の図（AI が自由に描く SVG・§21）。本体の図が決まったあとで足す。
        if include_concepts:
            passed, findings, concept_dropped = _add_concept_plates(
                passed,
                findings,
                material=material,
                dismissed=dismissed,
                doc_id=doc_id,
                user_id=user_id,
                model=model,
            )
            dropped = dropped + concept_dropped

        try:
            saved_ids = store.save_candidates(
                session,
                doc_id,
                passed,
                created_by=CREATED_BY,
                source_fingerprint=str(material.get("source_fingerprint") or ""),
                language=str(material.get("language") or "ja"),
                review_findings=findings,
                verification_ran=ran,
            )
            session.commit()
        except Exception:  # noqa: BLE001
            logger.warning("visual explainer: save failed document=%s", doc_id, exc_info=True)
            _rollback(session)
            return _result(STATUS_FAILED, NOTICE_SAVE_FAILED, dropped=dropped, verification_ran=ran)
        if not saved_ids:
            return _result(STATUS_FAILED, NOTICE_NOTHING_SAVED, dropped=dropped, verification_ran=ran)
        return _result(
            STATUS_SAVED,
            NOTICE_SAVED if ran else NOTICE_SAVED_WITHOUT_VERIFICATION,
            saved_ids=saved_ids,
            dropped=dropped,
            verification_ran=ran,
        )
    finally:
        session.close()


def _rollback(session: Any) -> None:
    try:
        session.rollback()
    except Exception:  # noqa: BLE001
        pass


__all__ = [
    "CREATED_BY",
    "MAX_LLM_CALLS_PER_OPERATION",
    "max_concept_llm_calls",
    "findings_plate_count",
    "learner_displayable_count",
    "with_machine_findings",
    "MACHINE_FINDING_PREFIX",
    "FEATURE_GENERATE",
    "STATUS_FAILED",
    "STATUS_SAVED",
    "STATUS_SKIPPED",
    "build_and_store_plates",
]
