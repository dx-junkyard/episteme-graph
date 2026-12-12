"""グラフ対話レビュー — グラフ全体対話の grounding 構築 + 1ターン実行。

正本: docs/features/graph_dialogue_review_design.md §5。

- **要素単位の対話（dialogue.py）とは別の疑似要素型** ``document_graph`` を使う
  （migration 075 で ``deliberation_sessions.element_type`` CHECK にのみ追加。
  ``ElementRef`` / ``ELEMENT_TYPES`` には**加えない** — overview / context /
  annotations / identity の解決対象にしない）。
- grounding は最新の ``theory_component_graphs`` 行からの**非LLM・決定論**投影
  （main 層バックボーン + 関係 + 式の詳細層の規模 + レビュー状況 + validation +
  narrative）。グラフ未構築（ノード0）は :class:`GraphNotAvailableError`。
- 1ターン = 1 LLM コール（W6 継承）。失敗時は degraded 固定文 + 注釈なしで返す
  （``run_with_repair`` 不使用）。**候補注釈は生成しない**（GR: 全体対話は見取り図の
  検討に限定し、確定につながる操作は要素単位に降りてから行う）。
- コスト上限は W層の CostGate（``dialogue.check_and_count_llm_call``）に**相乗り**する
  （GR5。専用の env 上限を作らない）。U層 feature は ``deliberation:graph_chat`` で
  分離し、M層 scene は ``deliberation`` を共用する（``llm_policy.scene_for_feature``
  の ``deliberation:`` prefix マッチ）。
- confidence 等の生数値を LLM に述べさせない・レスポンスにも含めない（GR3/W8）。

本モジュールは FastAPI にも ``routes``/``services`` にも依存しない（開発ルール2）。
"""

from __future__ import annotations

import re
import logging
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel
from sqlalchemy import text as sa_text

from core.label_vocab import AI_READING_LABEL
from core.llm import generate_conversation_turn
from core.llm_worker.chat_turn import (
    MATH_DELIMITER_INSTRUCTION,
    SPOKEN_CONTRACT,
    build_turn_messages,
    spoken_variant,
    structured_turn,
)
from core.postgres import get_session
from core.text_hygiene import UNTRUSTED_SOURCE_NOTICE, strip_control_sequences
from core.deliberation import dialogue

logger = logging.getLogger(__name__)

# migration 075 の CHECK 語彙（ELEMENT_TYPES には加えない — モジュール docstring 参照）。
ELEMENT_DOCUMENT_GRAPH = "document_graph"

_FEATURE_GRAPH_CHAT = "deliberation:graph_chat"

_DEGRADED_REPLY = (
    "AI 応答を生成できませんでした。グラフの各ノードの詳細と根拠は画面右のペインを参照してください。"
)

# grounding のプロンプト肥大化を避ける上限（コスト上限ではないため env にしない）。
_MAX_MAIN_NODE_LINES = 40
_MAX_EDGE_LINES = 60
_MAX_UNREVIEWED_LINES = 30
_MAX_VALIDATION_LINES = 10

# この論文の式（2026-12-11・§19・IK-1400）。主グラフの段の箱だけを渡していたため、同じ画面の
# 構成図・「論文の順」に出ている式を AI が「グラフには現れていません」と答えた。式の層を
# 論文の事実の区画に載せる。予算はコード定数（env で緩めない）。
_MAX_EQUATION_LINES = 30
# 12-11 追記（実機の応答で確認）: 式を 90 字で切ると、修正フリードマン方程式や Z_C の右辺が材料に載らず、
# AI が「一覧では式の先頭しか示されておらず、右辺の全体は読めません」と答えた。式 1 本を 240 字まで載せ、
# 区画の上限をそのぶん広げる（行数の上限は変えない）。
_MAX_EQUATION_BLOCK_CHARS = 8000
_MAX_QUERY_EQUATION_LINES = 12
_EQUATION_LATEX_CHARS = 240
_EQUATION_MEANING_CHARS = 90
_EQUATION_SECTION_CHARS = 40
_EQUATIONS_HEADER = "[この論文の式（論文の本文にある式。章・式・何を定める式か）]"
#: 予算で載せきれなかった式があるときの 1 行（数は書かない・「論文に無い」と言わせない）。
EQUATIONS_OMITTED_LINE = (
    "- ほかにも式があります（この一覧には載せていません。ここに無い式も論文に無いとは限りません）。"
)

# 数式の表記（2026-09-10・§15）: 画面と読み上げの両方が `$…$` 前提のため
# `\(…\)` を使わせない（生 LaTeX が画面・音声に漏れる事故の再発防止）。読み上げ契約
# （response_mode="spoken" のときだけヘッダ末尾に足す。text 経路の LLM 入力・スキーマは
# 一字も変えない。1ターン=1 LLM コール = GR5/W6）とともに、正本は
# core/llm_worker/chat_turn.py（要素対話と共有する表記契約）。
_MATH_DELIMITER_INSTRUCTION = MATH_DELIMITER_INSTRUCTION
_SPOKEN_CONTRACT = SPOKEN_CONTRACT

# 対話の契約（ガードレールが原文 grep する固定文言を含む）:
# - 留保はラベルで（§15。文ごとの仮説文体は廃止）・グラフに現れる関係のみ・
#   承認判断の非代行（GR1）・数値 confidence 禁止。
_INSTRUCTION_HEADER = (
    "あなたは教員による理論構造レビューを補助する検討パートナーです。"
    "以下は1本の論文からパイプラインが構築した理論操作グラフの事実の一覧です。"
    "この一覧に現れているノード・関係・裏付け状態だけを根拠に答え、"
    "グラフに現れていない関係・根拠を作らないでください（無い場合は「グラフには現れていません」と述べる）。"
    # 概要をつかむための画面（2026-09-22 オーナー指摘・§18）。細部の網羅ではなく
    # 見取り図を返す — 長い列挙は教員が求めたときだけ。
    "この画面の目的は、グラフの全体像をおおづかみに掴むことです。"
    "結論を先に、全体で5文程度の短さに収め、要素の列挙は求められたときだけにしてください。"
    "文ごとに「〜の可能性があります」のような留保を繰り返さず、簡潔な断定調で書いてください。"
    "不確かさは返答全体に付く「" + AI_READING_LABEL + "」のラベルで示されます。"
    # ラベルは画面のチップが引き受ける表示専用の留保。本文に書かれると画面で二重に出て、
    # 読み上げもラベルから始まる（受け取り側でも chat_turn.strip_stance_prefix が落とす）。
    "このラベルは画面が自動で表示します。返答本文にラベルを書かないでください。"
    # 論文の事実と処理の記録を混ぜない（§18）。材料自体を2区画に分けたうえで、既定で
    # 使うのは論文側だけだと宣言する。網羅性の但し書きは画面のラベルが引き受ける。
    "一覧は2つの区画に分かれています。「この論文の理論構成」「構成どうしの関係」"
    "「グラフの読み方」は論文についての事実で、「解析・レビューの記録」はこのシステムが"
    "この論文を処理したときの状態です。既定では前者だけを使って答えてください。"
    "後者（未レビューの有無・検証記録・展開していない層・省略した範囲）は、教員がその点を"
    "尋ねたときだけ述べ、聞かれていない応答に但し書きとして添えないでください"
    "（画面がラベルで示します）。"
    + _MATH_DELIMITER_INSTRUCTION +
    "承認・却下の判断は教員が行います。「承認すべき」「却下すべき」のような指示・推奨はせず、"
    "裏付けの状態と考えられる論点を事実として示すに留めてください。"
    "数値の確信度・スコアを述べないでください。"
    # 式の層（§19・IK-1400）: 構成図・論文の順に出ている式を「グラフに無い」と言わせない。
    "「この論文の式」も論文についての事実で、式について尋ねられたらこの区画を使ってください。"
    "材料に無い式について尋ねられたら「渡された材料には見当たりません」と述べ、"
    "論文に無いとは言わないでください。"
    # 信頼境界（正本: docs/architecture/trust_boundary_pdf_input.md）: grounding の
    # ノード label / claim 本文 / 逐語引用は PDF 由来の untrusted 入力。
    + UNTRUSTED_SOURCE_NOTICE
)

_BACKING_LABELS: dict[str, str] = {
    "source_backed": "原文裏付けあり",
    "partially_source_backed": "部分的な裏付け",
    "inferred": "推定（裏付けなし）",
    "review_required": "要確認",
}

_REVIEW_LABELS: dict[str, str] = {
    "source_backed": "原文裏付けあり",
    "teacher_approved": "承認済み",
    "teacher_reviewed": "承認済み",
    "endorsed": "承認済み",
    "teacher_review_required": "未レビュー",
    "review_required": "要確認",
    "needs_revision": "要修正",
    "rejected": "却下",
}

# 「承認済み」とみなす review_status（未レビュー抽出の否定側）。
APPROVED_REVIEW_STATUSES = ("teacher_approved", "teacher_reviewed", "endorsed")


class GraphNotAvailableError(Exception):
    """対象 document にグラフ（ノード1件以上）が存在しない。呼び出し側が 422 にマッピングする。"""


# ---------------------------------------------------------------------------
# DB 読み出し（最新グラフ）
# ---------------------------------------------------------------------------


# 「人間の判断」とみなす review_status（stored graph の焼き込み値より live 値を優先
# する対象。routes 層の同名タプルと同語彙 — core は routes を import しないため
# ここに持つ。導出語彙 source_backed / review_required は含めない）。
HUMAN_REVIEW_DECISION_STATUSES = (
    "teacher_approved", "teacher_reviewed", "endorsed", "rejected", "needs_revision",
)


def _live_review_status_map(document_id: str) -> dict[str, str]:
    """document の theory_components の live review_status（component_id → status）。"""
    session = get_session()
    try:
        rows = session.execute(
            sa_text(
                """
                SELECT id::text, review_status
                FROM theory_components_live
                WHERE source_scope->>'document_id' = :document_id
                """
            ),
            {"document_id": document_id},
        ).fetchall()
    finally:
        session.close()
    return {str(r[0]): str(r[1] or "") for r in rows}


def merge_live_review_statuses(graph: dict[str, Any], status_by_id: dict[str, str]) -> dict[str, Any]:
    """stored graph のノード review_status に教員判断の live 値を合成する（純粋関数）。

    stored graph の review_status はパイプライン構築時の焼き込み値のため、承認/却下が
    grounding（未レビュー一覧）に反映されない欠陥があった（2026-08-29 レビュー是正）。
    live 値が :data:`HUMAN_REVIEW_DECISION_STATUSES` のときだけ上書きし、導出値は保つ。
    """
    if not status_by_id or not isinstance(graph.get("nodes"), list):
        return graph
    merged = dict(graph)
    merged_nodes: list[Any] = []
    for node in graph["nodes"]:
        if isinstance(node, dict):
            live = status_by_id.get(_node_id(node), "")
            if live in HUMAN_REVIEW_DECISION_STATUSES and node.get("review_status") != live:
                node = dict(node)
                node["review_status"] = live
        merged_nodes.append(node)
    merged["nodes"] = merged_nodes
    return merged


def load_latest_graph(document_id: str) -> dict[str, Any]:
    """最新の theory_component_graphs 行を返す（無ければ空 dict）。

    ノードの review_status には live の教員判断を合成する
    （:func:`merge_live_review_statuses`。取得失敗は焼き込み値のまま fail-soft）。
    """
    if not str(document_id or "").strip():
        return {}
    # 読み出しの正本（辺は同じ工程の重複を畳み、DB 側で流しながら読む — IK-1207）。
    from core.component_graph_read import load_latest_component_graph

    session = get_session()
    try:
        graph = load_latest_component_graph(document_id, session)
    finally:
        session.close()
    if not graph:
        return {}
    if not isinstance(graph, dict):
        return {}
    try:
        graph = merge_live_review_statuses(graph, _live_review_status_map(document_id))
    except Exception:  # noqa: BLE001 — 合成は best-effort（grounding 自体を止めない）
        logger.warning(
            "graph dialogue: live review status merge failed for document %s",
            document_id, exc_info=True,
        )
    return graph


# ---------------------------------------------------------------------------
# grounding 構築（純粋関数 — fake graph dict でテスト可能）
# ---------------------------------------------------------------------------


def _safe_int(value: Any) -> int:
    """display_order 等の防御的 int 変換（非数値は 0 — 500 にしない）。"""
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _node_id(node: dict[str, Any]) -> str:
    return str(node.get("component_id") or node.get("id") or "").strip()


def _mask_internal_ids(text: str) -> str:
    """表示文字列に混ざった内部 ID を事実文へ置き換える（PL7。第 15 周 product seq146）。"""
    from core.theory_modules.schema import mask_internal_ids_readable

    return mask_internal_ids_readable(text)


def _stage_label(node: dict[str, Any]) -> str:
    """main ノードの英語の stage 名（#308）を日本語の段名にする（IK-0546）。

    grounding に英語の段名を渡すと、日本語の応答に英語の段名がそのまま混ざる。
    graph_json は非改変（読み時に訳すだけ）。main 以外のラベルはそのまま返す。
    """
    label = str(node.get("label") or "").strip()
    if _node_layer(node) != "main":
        return label
    from core.element_vocab import theory_stage_display_label

    return theory_stage_display_label(label)


def _node_label(node: dict[str, Any]) -> str:
    for key in ("display_label", "label", "name"):
        raw = str(node.get(key) or "")
        if key in ("display_label", "label") and _node_layer(node) == "main":
            from core.element_vocab import theory_stage_display_label

            raw = theory_stage_display_label(raw)
        value = _mask_internal_ids(raw)
        if value and value != "（本文を特定できない要素）":
            return value
    return "（本文を特定できない要素）"


def _node_layer(node: dict[str, Any]) -> str:
    return str(node.get("graph_layer") or "main").strip().lower()


def _backing_label(value: Any) -> str:
    key = str(value or "").strip().lower()
    return _BACKING_LABELS.get(key, key or "不明")


def _review_label(value: Any) -> str:
    key = str(value or "").strip()
    return _REVIEW_LABELS.get(key, key or "未レビュー")


def build_graph_grounding(graph: dict[str, Any]) -> dict[str, Any]:
    """グラフ dict から grounding 素材を組み立てる（非LLM・決定論）。

    ノードが1件も無ければ :class:`GraphNotAvailableError`。
    """
    nodes = [n for n in (graph.get("nodes") or []) if isinstance(n, dict) and _node_id(n)]
    if not nodes:
        raise GraphNotAvailableError("この教材にはまだ理論操作グラフが構築されていません。")
    edges = [e for e in (graph.get("edges") or []) if isinstance(e, dict)]

    main_nodes = sorted(
        (n for n in nodes if _node_layer(n) == "main"),
        key=lambda n: (_safe_int(n.get("display_order")), _node_label(n)),
    )
    detail_nodes = [n for n in nodes if _node_layer(n) == "equation_detail"]
    debug_nodes = [n for n in nodes if _node_layer(n) == "debug"]

    label_by_id = {_node_id(n): _node_label(n) for n in nodes}
    main_ids = {_node_id(n) for n in main_nodes}

    unreviewed = [
        n for n in nodes
        if _node_layer(n) != "debug"
        and str(n.get("review_status") or "") not in APPROVED_REVIEW_STATUSES
        and str(n.get("review_status") or "") not in ("rejected",)
    ]

    return {
        "main_nodes": main_nodes,
        "detail_node_count": len(detail_nodes),
        "debug_node_count": len(debug_nodes),
        "edges": edges,
        "main_ids": main_ids,
        "label_by_id": label_by_id,
        "unreviewed_nodes": unreviewed,
        "validation_results": [
            v for v in (graph.get("validation_results") or []) if isinstance(v, dict)
        ],
        "narrative": graph.get("narrative") if isinstance(graph.get("narrative"), dict) else {},
    }


def _first_sentence(text: Any, limit: int) -> str:
    value = _mask_internal_ids(strip_control_sequences(str(text or ""))).strip()
    if not value:
        return ""
    head, sep, _rest = value.partition("。")
    sentence = head + sep if sep else value
    if len(sentence) > limit:
        sentence = sentence[: limit - 1].rstrip()
        # 数式の途中で切ったときは開いた ``$`` から後ろを落とす（生の TeX を残さない）。
        if sentence.count("$") % 2:
            sentence = sentence[: sentence.rfind("$")].rstrip()
        sentence += "…"
    return sentence


def _cut(text: Any, limit: int) -> str:
    value = _mask_internal_ids(strip_control_sequences(str(text or ""))).strip()
    return value if len(value) <= limit else value[: limit - 1].rstrip() + "…"


def _equation_head(display_label: str, latex: str) -> str:
    """式の見出し（印字番号があれば ``式 (12)`` + 本文、無ければ本文だけ）。内部 ID は使わない。"""
    from core.graph_paper_layer.schema import equation_latex_snippet

    # 式の読み手はネスト形（source_extraction.latex）を読む。平たい {"latex": …} を渡すと空が返り、
    # 表示ラベルの短い頭出し（40 字ほど）に落ちて、AI が「式の先頭しか示されていません」と答えた（12-11 実機）。
    snippet = (
        equation_latex_snippet({"source_extraction": {"latex": latex}}, _EQUATION_LATEX_CHARS) if latex else ""
    )
    label = str(display_label or "").strip()
    if label.startswith("式 ("):
        return f"{label} {snippet}".strip()
    if snippet:
        return snippet
    # 本文の無い行（論文層の被覆の行）は表示ラベル（``番号なし: $…$…``）の本文部分を使う。
    _, sep, rest = label.partition("番号なし: ")
    return (rest if sep else label).strip()


def build_equation_digest(
    paper_layer: dict[str, Any] | None,
    theory_modules: dict[str, Any] | None = None,
    *,
    query: str = "",
) -> dict[str, Any]:
    """この論文の式を grounding 用に選ぶ（純関数・非LLM・決定論。§19・IK-1400）。

    ``query``（そのターンの教員の問い）を渡すと、問いの語（英数字の語・漢字やカタカナの連なり）が
    式の説明・章名・式の本文に現れる式を先に選ぶ（§19.6・IK-1401。式の多い論文で、問われた式が
    予算の外に落ちて「材料に見当たりません」と答えた — 面積の固有値の式）。語の一致だけで決め、
    埋め込みも LLM も使わない。問いに当たる式に使う枠は ``_MAX_QUERY_EQUATION_LINES`` まで。

    式の読み手は新しく書かない — 論文層 DTO（``equations`` 表と ``coverage.unbound_equations``。
    表示ラベルは ``equation_display_label`` 済み）と理論モジュール DTO（外へ出す式・結果の式）を
    読むだけ。予算に入りきらないときは優先度で選ぶ: ①理論モジュールの外へ出す式・結果の式
    ②印字番号のある式 ③章の代表（章ごとの最初の式）④説明のある式 ⑤そのほか。
    表示は論文の章の順。戻り値は ``{"items": [...], "omitted": bool}``（数は持たない）。
    """
    layer = paper_layer if isinstance(paper_layer, dict) else {}
    paper = layer.get("paper") if isinstance(layer.get("paper"), dict) else {}
    section_order: dict[str, int] = {}
    section_title: dict[str, str] = {}
    for position, section in enumerate(paper.get("sections") or []):
        if isinstance(section, dict) and section.get("section_id"):
            sid = str(section["section_id"])
            section_order.setdefault(sid, position)
            section_title.setdefault(sid, str(section.get("title") or ""))

    # 理論モジュール: 外へ出す式・結果の式と、式ごとの説明（説明由来の要約だけ）。
    priority_ids: set[str] = set()
    module_summaries: dict[str, str] = {}
    modules_dto = theory_modules if isinstance(theory_modules, dict) else {}
    for module in modules_dto.get("modules") or []:
        if not isinstance(module, dict):
            continue
        for key in ("outputs", "to_sink"):
            for ref in module.get(key) or []:
                if isinstance(ref, dict) and ref.get("equation_id"):
                    priority_ids.add(str(ref["equation_id"]))
        for member in module.get("member_equations") or []:
            if (
                isinstance(member, dict) and member.get("equation_id")
                and member.get("summary_source") == "explanation" and member.get("summary")
            ):
                module_summaries.setdefault(str(member["equation_id"]), str(member["summary"]))
    for sink in modules_dto.get("sinks") or []:
        if isinstance(sink, dict):
            for ref in sink.get("output_equations") or []:
                if isinstance(ref, dict) and ref.get("equation_id"):
                    priority_ids.add(str(ref["equation_id"]))

    query_terms = _query_terms(query)
    query_text = str(query or "").casefold()
    candidates: list[dict[str, Any]] = []
    seen: set[str] = set()
    table = layer.get("equations") if isinstance(layer.get("equations"), dict) else {}
    unbound = ((layer.get("coverage") or {}).get("unbound_equations") or []) if isinstance(
        layer.get("coverage"), dict
    ) else []
    for raw in list(table.values()) + list(unbound):
        if not isinstance(raw, dict):
            continue
        equation_id = str(raw.get("equation_id") or "")
        if not equation_id or equation_id in seen:
            continue
        seen.add(equation_id)
        head = _equation_head(str(raw.get("display_label") or ""), str(raw.get("latex") or ""))
        if not head:
            continue
        explanation = raw.get("explanation") if isinstance(raw.get("explanation"), dict) else {}
        meaning = _first_sentence(explanation.get("body"), _EQUATION_MEANING_CHARS)
        meaning_source = "approved" if str(explanation.get("status") or "") == "approved" else "ai"
        if not meaning and equation_id in module_summaries:
            meaning = _first_sentence(module_summaries[equation_id], _EQUATION_MEANING_CHARS)
            meaning_source = "ai"
        section_id = str(raw.get("section_id") or "")
        source_label = str(raw.get("source_label") or "").strip()
        haystack = " ".join((
            str(raw.get("latex") or ""), str(explanation.get("body") or ""),
            module_summaries.get(equation_id, ""), section_title.get(section_id, ""),
        )).casefold()
        # IK-1442: 原稿のラベル名で問われた式（「式 (simp) は…」）。ラベルが問いの語と一致したら
        # 最優先で材料に入れ、どのラベルの式かを行に添える（ラベルは部分一致でなく語の完全一致）。
        label_hit = _label_named_in_query(source_label, query_text)
        candidates.append({
            "_match": sum(1 for term in query_terms if term in haystack) + (100 if label_hit else 0),
            "equation_id": equation_id,  # 選択の内部キー。テキストには出さない。
            "source_label": source_label if label_hit else "",
            "head": head,
            "meaning": meaning,
            "meaning_source": meaning_source if meaning else "",
            "section": _cut(section_title.get(section_id, ""), _EQUATION_SECTION_CHARS),
            "needs_math_review": bool(raw.get("needs_math_review")),
            "numbered": str(raw.get("display_label") or "").startswith("式 ("),
            "_order": (section_order.get(section_id, len(section_order)), len(candidates)),
        })

    first_of_section: set[str] = set()
    taken_sections: set[Any] = set()
    for item in sorted(candidates, key=lambda c: c["_order"]):
        key = item["_order"][0]
        if key not in taken_sections:
            taken_sections.add(key)
            first_of_section.add(item["equation_id"])

    def _tier(item: dict[str, Any]) -> int:
        if item["equation_id"] in priority_ids:
            return 0
        if item["numbered"]:
            return 1
        if item["equation_id"] in first_of_section:
            return 2
        if item["meaning"]:
            return 3
        return 4

    ranked = sorted(candidates, key=lambda c: (_tier(c), c["_order"]))
    if query_terms:
        matched = sorted(
            (c for c in candidates if c["_match"]), key=lambda c: (-c["_match"], _tier(c), c["_order"])
        )[:_MAX_QUERY_EQUATION_LINES]
        matched_ids = {c["equation_id"] for c in matched}
        ranked = matched + [c for c in ranked if c["equation_id"] not in matched_ids]
    chosen: list[dict[str, Any]] = []
    used = 0
    for item in ranked:
        if len(chosen) >= _MAX_EQUATION_LINES:
            break
        cost = len(_equation_line(item)) + 1
        if used + cost > _MAX_EQUATION_BLOCK_CHARS:
            continue
        chosen.append(item)
        used += cost
    chosen.sort(key=lambda c: c["_order"])
    return {"items": chosen, "omitted": len(chosen) < len(candidates)}


_QUERY_TERM_RE = re.compile(r"[A-Za-z][A-Za-z0-9]+|[\u4e00-\u9fff\u30a0-\u30ff]{2,}")
#: 問いの語として数えない語（どの式にも当たる・式を選ぶ手がかりにならない）。
_QUERY_STOP_TERMS = frozenset({"この", "論文", "グラフ", "どこ", "ここ", "説明", "the", "of", "in", "is", "and"})


def _label_named_in_query(source_label: str, query_text: str) -> bool:
    """原稿のラベル（``4dZBF``・``eq:simp``）が問いの中に語として現れるか（IK-1442）。

    問いの語の切り出し（英字で始まる語）に頼ると、数字で始まるラベル ``4dZBF`` が ``dZBF`` に
    なって一致しなかった。ラベルそのもの（と ``eq:`` などの接頭辞を外した形）を、前後が英数字で
    ない位置で探す。1 文字のラベルは当てない。
    """
    label = str(source_label or "").strip().casefold()
    if not label or not query_text:
        return False
    for form in {label, label.rsplit(":", 1)[-1]}:
        if len(form) < 2:
            continue
        if re.search(r"(?<![a-z0-9_])" + re.escape(form) + r"(?![a-z0-9_])", query_text):
            return True
    return False


def _query_terms(query: str) -> list[str]:
    """問いから照合に使う語を取り出す（英数字の語・漢字やカタカナの 2 字以上の連なり。重複なし）。"""
    terms: list[str] = []
    for raw in _QUERY_TERM_RE.findall(str(query or "")):
        term = raw.casefold()
        if term in _QUERY_STOP_TERMS or term in terms:
            continue
        terms.append(term)
    return terms[:24]


def _equation_line(item: dict[str, Any]) -> str:
    line = f"- {item['head']}"
    if item.get("source_label"):
        line += f"（原稿でのラベル: {item['source_label']}）"
    if item.get("section"):
        line += f"（章: {item['section']}）"
    if item.get("meaning"):
        prefix = "説明" if item.get("meaning_source") == "approved" else "説明（AI・未確認）"
        line += f"：{prefix}: {item['meaning']}"
    if item.get("needs_math_review"):
        line += "（式の読み取りは要確認）"
    return line


def graph_grounding_to_text(grounding: dict[str, Any]) -> str:
    """grounding dict を LLM prompt 用のテキストへ整形する（純粋関数・テスト容易）。

    **2区画に分ける**（2026-09-22 オーナー指摘・§18）。以前は1つの平らな一覧に
    「論文の理論構成」と「このシステムが論文を処理したときの記録」（レビュー状態・検証記録・
    展開しなかった層・省略）を混ぜて渡していたため、論文の概要を尋ねた応答の末尾に処理側の
    状態が但し書きとして混入していた。**混ざる材料を渡さないのが先で、プロンプトの禁止は
    その後**という順序で直す。

    - ``[この論文の理論構成]`` / ``[構成どうしの関係]`` / ``[グラフの読み方…]``:
      論文についての事実。**原文の裏付け**はその事実の確からしさを限定するものなので、
      各行に付けたまま残す（推定を確定として語らせないため = GR1）。
    - ``[解析・レビューの記録 …]``: 人とシステムの作業の状態。**尋ねられたときだけ**使う
      区画であることを見出しに明示する。数（ノード数・残り件数）は書かない（GR3。
      「式詳細は多数ありますが」の出所だった）。
    """
    lines: list[str] = []
    label_by_id: dict[str, str] = grounding.get("label_by_id") or {}
    main_ids: set = grounding.get("main_ids") or set()
    #: 処理側（人・システムの作業の記録）。論文の事実とは別区画にまとめて最後に置く。
    process_lines: list[str] = []

    main_nodes = grounding.get("main_nodes") or []
    lines.append("[この論文の理論構成]")
    for node in main_nodes[:_MAX_MAIN_NODE_LINES]:
        description = _mask_internal_ids(str(node.get("description") or ""))
        head = _node_label(node)
        if description:
            # display_label は「段: 説明の先頭（途中切れ）」の形のことがあり、説明を併記すると
            # 同じ文が二重に並ぶ（第 14 周 mailbox seq89/91）。説明があるときは短い label を使う。
            short = _stage_label(node)
            _, _, tail = head.partition(": ")
            if short and tail and description.startswith(tail.rstrip(".…").strip()[:40]):
                head = short
        line = f"- {head}"
        if description:
            line += f"：{description}"
        # レビュー状態はここに書かない（処理側の区画へ）。原文の裏付けだけを残す。
        line += f"（原文の裏付け: {_backing_label(node.get('source_backing_status'))}）"
        lines.append(line)
    # 同じ説明文（= 同じ主張文）を根拠に持つ主ノードは、別々の段に見えても根拠が同じで
    # あることを事実として書く（第 15 周 product seq146/150。graph_json は非改変）。
    by_description: dict[str, list[str]] = {}
    for node in main_nodes[:_MAX_MAIN_NODE_LINES]:
        description = _mask_internal_ids(str(node.get("description") or ""))
        if description:
            by_description.setdefault(description, []).append(
                (_stage_label(node) or _node_label(node)).strip()
            )
    for heads in by_description.values():
        unique_heads = list(dict.fromkeys(h for h in heads if h))
        if len(unique_heads) >= 2:
            lines.append(
                "- " + "」と「".join(unique_heads).join(("「", "」"))
                + "は、同じ主張文を根拠に持ちます。"
            )
    if len(main_nodes) > _MAX_MAIN_NODE_LINES:
        process_lines.append("- 理論構成の一部は、この一覧では省略しています。")

    edges = grounding.get("edges") or []
    main_edges = [
        e for e in edges
        if str(e.get("source_component_id") or e.get("from") or "") in main_ids
        and str(e.get("target_component_id") or e.get("to") or "") in main_ids
    ]
    if main_edges:
        lines.append("[構成どうしの関係]")
        pairs = {
            (
                str(e.get("source_component_id") or e.get("from") or ""),
                str(e.get("target_component_id") or e.get("to") or ""),
            )
            for e in main_edges
        }
        emitted_undirected: set[frozenset] = set()
        for edge in main_edges[:_MAX_EDGE_LINES]:
            src = str(edge.get("source_component_id") or edge.get("from") or "")
            dst = str(edge.get("target_component_id") or edge.get("to") or "")
            relation = str(edge.get("edge_type") or edge.get("relation") or "").strip()
            if src != dst and (dst, src) in pairs:
                # 双方向の辺は「どちらがどちらを前提にするか」が読めない。一方向の関係として
                # 渡さず、向きが確定していない関係として1行にまとめる（graph_json は非改変）。
                key = frozenset((src, dst))
                if key in emitted_undirected:
                    continue
                emitted_undirected.add(key)
                lines.append(
                    f"- {label_by_id.get(src, src)} ↔ {label_by_id.get(dst, dst)}"
                    "（向きが確定していない関係。どちらが前提かはグラフからは読めません）"
                )
                continue
            lines.append(
                f"- {label_by_id.get(src, src)} →({relation}) {label_by_id.get(dst, dst)}"
                f"（原文の裏付け: {_backing_label(edge.get('source_backing_status'))}）"
            )
        if len(main_edges) > _MAX_EDGE_LINES:
            process_lines.append("- 関係の一部は、この一覧では省略しています。")

    # この論文の式（§19・IK-1400）: 論文の事実の区画。数は書かない。
    digest = grounding.get("equations") if isinstance(grounding.get("equations"), dict) else {}
    equation_items = [i for i in (digest.get("items") or []) if isinstance(i, dict)]
    if equation_items:
        lines.append(_EQUATIONS_HEADER)
        lines.extend(_equation_line(item) for item in equation_items)
        if digest.get("omitted"):
            lines.append(EQUATIONS_OMITTED_LINE)

    narrative = grounding.get("narrative") or {}
    # NarrativeAnnotator の永続キーは graph_summary（persistence.py の _narrative_payload）。
    # summary は防御的フォールバック（2026-08-29 レビュー是正 — 旧キー名は本番で常に空だった）。
    summary = str(narrative.get("graph_summary") or narrative.get("summary") or "").strip()
    if summary:
        lines.append(f"[グラフの読み方（AI提案・未確認）] {summary}")

    # --- ここから処理側（論文の事実ではない） ---------------------------------
    if int(grounding.get("detail_node_count") or 0):
        process_lines.append("- 式単位のステップ（式の詳細層）は、この一覧に展開していません。")
    if int(grounding.get("debug_node_count") or 0):
        process_lines.append("- 裏付けのない推定だけの層（debug）は、この一覧から除いています。")

    # 未レビューは**論文区画に出ている構成（主グラフ）と同じ母集合**だけ名前で挙げる。
    # 式の詳細層まで名前で並べると、論文の事実3行に対して処理側が数十行になり、材料の量が
    # そのまま「未レビューのノードや式詳細は多数ありますが」の混入圧になっていた（§18）。
    unreviewed = grounding.get("unreviewed_nodes") or []
    unreviewed_main = [n for n in unreviewed if _node_id(n) in main_ids]
    unreviewed_detail = [n for n in unreviewed if _node_id(n) not in main_ids]
    if unreviewed_main:
        process_lines.append("- まだ教員が確認していない構成:")
        for node in unreviewed_main[:_MAX_UNREVIEWED_LINES]:
            reasons = [str(r) for r in (node.get("review_reasons") or []) if str(r or "").strip()]
            reason_text = f"（理由: {'、'.join(reasons)}）" if reasons else ""
            process_lines.append(f"  - {_node_label(node)}{reason_text}")
        if len(unreviewed_main) > _MAX_UNREVIEWED_LINES:
            process_lines.append("  - （ほかにもあります）")
    if unreviewed:
        process_lines.append(
            "- ここに挙がっていない構成は、教員が確認済みか却下済みです。"
            if unreviewed_main
            else "- 理論構成はすべて教員が確認済みか却下済みです。"
        )
    if unreviewed_detail:
        process_lines.append("- 式の詳細層にも、まだ確認していないステップがあります。")

    validations = grounding.get("validation_results") or []
    if validations:
        process_lines.append("- 構築時の検証記録:")
        for item in validations[:_MAX_VALIDATION_LINES]:
            severity = str(item.get("severity") or item.get("level") or "").strip()
            message = str(item.get("message") or item.get("detail") or "").strip()
            if not message:
                continue
            process_lines.append(f"  - ({severity or 'info'}) {message}")

    if process_lines:
        lines.append(
            "[解析・レビューの記録（論文の内容ではなく、このシステムが論文を処理したときの"
            "状態です。教員がこの点を尋ねたときだけ使ってください）]"
        )
        lines.extend(process_lines)

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# セッション（deliberation_sessions への相乗り。ElementRef は使わない）
# ---------------------------------------------------------------------------

_SESSION_COLUMNS_SQL = """
    id::text, scope, element_type, element_id, document_id::text AS document_id, domain_key,
    title, messages, created_by::text, created_at, updated_at
"""


def _session_row_to_dict(row: Any) -> dict[str, Any]:
    return {
        "id": str(row[0]),
        "scope": row[1] or "",
        "element_type": row[2] or "",
        "element_id": row[3] or "",
        "document_id": row[4],
        "domain_key": row[5],
        "title": row[6] or "",
        "messages": row[7] if isinstance(row[7], list) else [],
        "created_by": row[8],
        "created_at": row[9].isoformat() if row[9] else "",
        "updated_at": row[10].isoformat() if row[10] else "",
    }


def find_latest_graph_session(document_id: str, created_by: str | None) -> dict[str, Any] | None:
    """本人 × document の最新グラフ対話セッションを返す（get-or-create の get 側）。"""
    session = get_session()
    try:
        row = session.execute(
            sa_text(
                f"""
                SELECT {_SESSION_COLUMNS_SQL}
                FROM deliberation_sessions
                WHERE element_type = :element_type
                  AND element_id = :element_id
                  AND created_by = CAST(:created_by AS uuid)
                ORDER BY updated_at DESC
                LIMIT 1
                """
            ),
            {
                "element_type": ELEMENT_DOCUMENT_GRAPH,
                "element_id": document_id,
                "created_by": created_by,
            },
        ).fetchone()
    finally:
        session.close()
    return _session_row_to_dict(row) if row else None


def create_graph_session(document_id: str, *, title: str = "", created_by: str | None = None) -> dict[str, Any]:
    """グラフ全体対話のセッションを1件作成する（scope は document 固定）。"""
    session = get_session()
    try:
        row = session.execute(
            sa_text(
                f"""
                INSERT INTO deliberation_sessions
                    (scope, element_type, element_id, document_id, domain_key, title, created_by)
                VALUES
                    ('document', :element_type, :element_id,
                     CAST(NULLIF(:document_id, '') AS uuid), NULL,
                     :title, CAST(:created_by AS uuid))
                RETURNING {_SESSION_COLUMNS_SQL}
                """
            ),
            {
                "element_type": ELEMENT_DOCUMENT_GRAPH,
                "element_id": document_id,
                "document_id": document_id,
                "title": title or "",
                "created_by": created_by,
            },
        ).fetchone()
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
    return _session_row_to_dict(row)


# ---------------------------------------------------------------------------
# 1ターン実行（W6: 1応答=1 LLM コール・注釈なし）
# ---------------------------------------------------------------------------


class _GraphTurnOutput(BaseModel):
    reply: str = ""


#: 読み上げモードの structured output（``spoken`` を**同じ1コール**で受け取る）。
#: text 経路のスキーマ（``_GraphTurnOutput``）は変えない — 既存プロンプト・
#: スキーマをバイト単位で維持するため別クラスにする（§15）。生成器
#: （``chat_turn.spoken_variant``）にクラス名と docstring をそのまま渡すことで、
#: 構造化出力の JSON schema（title / description を含む）も従来と同一になる。
_GraphTurnOutputSpoken = spoken_variant(
    _GraphTurnOutput,
    name="_GraphTurnOutputSpoken",
    doc=(
        "読み上げモードの structured output（``spoken`` を**同じ1コール**で受け取る）。\n\n"
        "    text 経路のスキーマ（``_GraphTurnOutput``）は変えない — 既存プロンプト・\n"
        "    スキーマをバイト単位で維持するため別クラスにする（§15）。\n    "
    ),
)


@dataclass
class GraphTurnResult:
    reply: str
    degraded: bool = False
    #: 読み上げ用テキスト（``response_mode="spoken"`` のときのみ。text 経路は None）。
    spoken: str | None = None
    #: 返答全体に付く留保ラベル（§15）。保存しない — route が表示用に素通しする。
    stance_label: str | None = None


def build_llm_messages(
    prior_messages: list[dict[str, str]],
    user_content: str,
    grounding_text: str,
    response_mode: str = "text",
) -> list[dict[str, str]]:
    """会話履歴 + 新規発話から LLM 送信用メッセージ列を組み立てる。

    grounding_text は**最初の user メッセージにのみ**注入する（dialogue.py と同じ規約）。
    ``response_mode="spoken"`` のときだけ読み上げ契約を足す（text 経路は従来と同一）。

    組み立ての実体は共通骨格 ``chat_turn.build_turn_messages``（要素対話と共有）。
    本関数は既存の呼び出し口（引数の並び・response_mode 語彙）を保つ薄いラッパー。
    """
    return build_turn_messages(
        prior_messages,
        user_content,
        header=_INSTRUCTION_HEADER,
        grounding_text=grounding_text,
        inject="first_user",
        spoken=response_mode == "spoken",
        spoken_contract=_SPOKEN_CONTRACT,
    )


def _scrub_reply(text: str) -> str:
    """応答本文の衛生（信頼境界 TB4）。

    grounding には PDF 由来の逐語引用・claim 本文が載るため、応答（その転写を含む）は
    表示・読み上げの前に制御シーケンスを除去する。共通骨格
    （``chat_turn.structured_turn``）へ渡す hygiene 関数をここで**明示**しておくことで、
    骨格側の既定に依存せず「この系統は必ず除去を通す」ことがモジュール内で読める
    （ガードレール: tests/test_pdf_trust_boundary_guardrails.py の TestDisplayHygiene）。
    """
    return strip_control_sequences(text)


def run_graph_turn(
    document_id: str,
    *,
    prior_messages: list[dict[str, str]],
    user_content: str,
    grounding_text: str,
    model: str | None = None,
    user_id: str | None = None,
    response_mode: str = "text",
) -> GraphTurnResult:
    """グラフ全体対話の1ターンを実行する。

    候補注釈は生成しない（structured output は reply（+ 読み上げ時の spoken）のみ）。
    LLM 失敗は degraded 固定文で返す（同期パスを重くしない・W6）。

    ``response_mode="spoken"`` でも **LLM コールは1回のまま**で、同じ structured
    output の ``spoken`` フィールドを使う（GR5 のコスト相乗りを崩さない）。
    """
    spoken_mode = response_mode == "spoken"
    llm_messages = build_llm_messages(
        prior_messages, user_content, grounding_text, response_mode=response_mode,
    )
    # 1コール + 縮退の制御フローは共通骨格（``chat_turn.structured_turn``）。モデル解決は
    # usage_context の内側で行う（user 別ポリシーが user_id を見るため）ので callable で渡す。
    turn = structured_turn(
        llm_messages,
        _GraphTurnOutputSpoken if spoken_mode else _GraphTurnOutput,
        feature=_FEATURE_GRAPH_CHAT,
        degraded_reply=_DEGRADED_REPLY,
        model=model or (lambda: dialogue.resolve_turn_model(_FEATURE_GRAPH_CHAT)),
        user_id=user_id,
        document_id=document_id,
        spoken=spoken_mode,
        spoken_resolver=dialogue.resolve_spoken_text,
        stance_label=AI_READING_LABEL,
        hygiene=_scrub_reply,
        call=generate_conversation_turn,
        log_label=f"graph dialogue document {document_id}",
    )
    return GraphTurnResult(
        reply=turn.reply,
        degraded=turn.degraded,
        spoken=turn.spoken,
        stance_label=turn.stance_label,
    )


__all__ = [
    "APPROVED_REVIEW_STATUSES",
    "ELEMENT_DOCUMENT_GRAPH",
    "GraphNotAvailableError",
    "GraphTurnResult",
    "EQUATIONS_OMITTED_LINE",
    "build_equation_digest",
    "build_graph_grounding",
    "build_llm_messages",
    "create_graph_session",
    "find_latest_graph_session",
    "graph_grounding_to_text",
    "load_latest_graph",
    "run_graph_turn",
]
