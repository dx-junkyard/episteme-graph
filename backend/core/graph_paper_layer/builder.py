"""グラフの論文層 — 読み時射影の本体（純関数）。

設計: ``docs/features/graph_paper_layer_design.md`` §3（DTO 契約）/ §3.1（結び付け
規則）/ §3.2（被覆）。

``build_paper_layer`` は **DB にも LLM にも触れない**。入力は
``routes/theory_components.py`` が組み立てた graph payload（``reference_index`` 付き）と
``document_analysis_runs.stage_outputs["_artifacts"]``、それに小さな DB 行の list
（``document_figures`` / ``element_explanations``）だけで、出力は §3 の dict である。

不変条項の実装上の要点:

- PL1/PL8: 入力 dict を**書き換えない**（全て新しい dict を組む）。artifact の欠落は
  例外にせず、その部品を空にして ``facts`` に事実文を1行足す。
- PL3: 章への結び付けは実所在のみ（式の ``source_location.section_id`` → evidence の
  ``source.section_id`` → claim の ``section_id`` → ``block_id`` → 未特定）。
  名寄せ・類似度・見出し推定はしない。
- PL4/PL7: ``confidence`` 等の生数値と内部 ID を DTO の表示面に出さない。
"""

from __future__ import annotations

import re

from typing import Any, Iterable

from core.label_vocab import SUPPORT_SECTION_LABELS

from core.graph_paper_layer.schema import (
    DSL_POLARITY_LABELS,
    EQUATION_ROLE_LINKED,
    EQUATION_ROLE_NODE_KEYS,
    EXPLANATION_ELEMENT_CLAIM,
    EXPLANATION_ELEMENT_COMPONENT,
    EXPLANATION_ELEMENT_EQUATION,
    EXPLANATION_ELEMENT_TYPES,
    EXPLANATION_STATUS_PRIORITY,
    MISSING_ARTIFACT_FACTS,
    NODE_CLAIM_ID_KEYS,
    NODE_COMPONENT_REF_KEYS,
    NODE_COMPONENT_REF_LIST_KEYS,
    NODE_MEMBER_ID_KEYS,
    SYMBOL_ROLE_NODE_KEYS,
    TEXT_SNIPPET_MAX,
    CENTRAL_THESIS_FULL_MAX,
    UNBOUND_CLAIM_SUPPORT_STATUS,
    FACT_NO_GRAPH,
    equation_body,
    equation_display_label,
    figure_display_label,
    normalize_figure_join_key,
    thesis_ref_for,
    truncate_snippet,
)

_SUPPORT_SECTION_LABELS = SUPPORT_SECTION_LABELS


# ---------------------------------------------------------------------------
# 小さなユーティリティ
# ---------------------------------------------------------------------------


def _dicts(value: Any) -> list[dict]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _mapping(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _id_list(container: Any, key: str) -> list[str]:
    values = _mapping(container).get(key)
    if not isinstance(values, list):
        return []
    return [str(v) for v in values if str(v or "").strip()]


def _int_or(value: Any, default: int) -> int:
    """並び順・階層の整数化（PL8 fail-soft）。

    ``level`` / ``order`` / ``display_order`` は LLM 由来 artifact と、過去に保存された
    ``graph_json`` から読む値なので、``"1.1"`` や ``"second"`` のような非整数が
    紛れ込みうる。``_dicts`` / ``_mapping`` / ``str(... or "")`` と同じ防御水準に揃え、
    1件の異常値で論文層まるごとが ``available: false`` に落ちないようにする
    （情報を落とさない = 既定値で並べて表示は続ける）。
    """
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _node_id(node: dict) -> str:
    return str(node.get("id") or node.get("component_id") or "").strip()


def _dedup(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for value in values:
        if value and value not in seen:
            seen.add(value)
            out.append(value)
    return out


def _label_sort_key(label: str) -> tuple:
    """印字番号の自然順（``2`` < ``10``、``3.2`` < ``3.10``）。番号なしは末尾。"""
    text = str(label or "").strip()
    if not text:
        return (1, ())
    parts: list[tuple[int, Any]] = []
    for chunk in text.replace("-", ".").split("."):
        if chunk.isdigit():
            parts.append((0, int(chunk)))
        else:
            parts.append((1, chunk))
    return (0, tuple(parts))


# ---------------------------------------------------------------------------
# artifact の索引化
# ---------------------------------------------------------------------------


UNTITLED_FRONT_SECTION_LABEL = "冒頭（見出しなし）"

_TEMPLATE_TITLE_RE = re.compile(
    r"draft version|typeset using|preprint typeset|accepted for publication|arxiv:\s*\d", re.IGNORECASE
)
_MATH_CHARS_RE = re.compile(r"[()/=^_\\,<>+*|]")
HEADING_TITLE_MAX_CHARS = 120


def is_heading_like_title(title: str) -> bool:
    """構造化が見出しと判定した文字列が、章の見出しとして読めるか（決定論・分野中立）。

    式（空白を含まず演算記号を含む）・1〜2 文字・テンプレート文（「Draft version…Typeset using
    LATEX」）・改行を含む長文は見出しにしない。判定できないものは見出しとして残す（慎重側）。
    """
    value = str(title or "").strip()
    if len(value) <= 2:
        return False
    if _TEMPLATE_TITLE_RE.search(value):
        return False
    if " " not in value and _MATH_CHARS_RE.search(value):
        return False
    if "\n" in value and len(value) > 40:
        return False
    if _looks_like_table_header(value):
        return False
    return len(value) <= HEADING_TITLE_MAX_CHARS


#: 表の列名に現れる語（「No. of」「Events」の型。分野中立の列見出し語だけ）。
_TABLE_COLUMN_WORD_RE = re.compile(r"\bno\.\s*of\b|^#\s*of\b", re.IGNORECASE)


def _looks_like_table_header(value: str) -> bool:
    """表の見出し行（列名の並び）か（第 15 周 te-02 seq18「Case Cut No. of Events」）。

    改行で区切られた 3 行以上がすべて短い（列名の並び）か、「No. of」型の列語を含み
    改行を含むものを表の見出しとみなす。判定できないものは見出しとして残す（慎重側）。
    """
    lines = [line.strip() for line in value.splitlines() if line.strip()]
    if len(lines) >= 3 and all(len(line) <= 15 for line in lines):
        return True
    return len(lines) >= 2 and bool(_TABLE_COLUMN_WORD_RE.search(" ".join(lines)))


def _reattach_orphan_parents(sections: list[dict], source_sections: list[dict]) -> None:
    """一覧に無い親（畳んだ節・構造に無い ID）を指す ``parent_section_id`` を直す。

    畳んだ節が親なら畳み先へ、一覧に無い ID なら直近の上位（level が小さい直前の節）へ、
    それも無ければ ``None``（第 15 周 te-02 seq18: 2.2 節の親が一覧に無い sec_9）。
    """
    emitted = {section["section_id"] for section in sections}
    folded_into: dict[str, str] = {}
    for section in sections:
        for folded in section.get("folded_section_ids") or []:
            folded_into[folded] = section["section_id"]
    for idx, section in enumerate(sections):
        parent = section.get("parent_section_id")
        if not parent or parent in emitted:
            continue
        if parent in folded_into and folded_into[parent] != section["section_id"]:
            section["parent_section_id"] = folded_into[parent]
            continue
        level = _int_or(section.get("level"), 1)
        section["parent_section_id"] = next(
            (
                prev["section_id"]
                for prev in reversed(sections[:idx])
                if _int_or(prev.get("level"), 1) < level
            ),
            None,
        )


class _PaperIndex:
    """artifact 群を「読むための索引」に決定論的に畳む（保存しない）。"""

    def __init__(self, artifacts: dict, figure_rows: list[dict], explanation_rows: list[dict]):
        self.artifacts = _mapping(artifacts)

        structure = _mapping(self.artifacts.get("document_structure"))
        self.metadata = _mapping(structure.get("metadata"))
        # 頁を持たない取り込み（TeX 経路は ``metadata.pages == 0`` で、章は一律 p.1 になる）では
        # 頁を出さない（誤った頁を見せない・IK-1296）。頁数の記録が無い旧 artifact は従来どおり。
        pages_known = not (
            "pages" in self.metadata and _int_or(self.metadata.get("pages"), 0) <= 0
        )
        self.pages_known = pages_known
        self.sections: list[dict] = []
        self.sections_by_id: dict[str, dict] = {}
        for order_fallback, section in enumerate(_dicts(structure.get("sections"))):
            section_id = str(section.get("section_id") or "").strip()
            if not section_id or section_id in self.sections_by_id:
                continue
            entry = {
                "section_id": section_id,
                "title": str(section.get("title") or ""),
                "level": _int_or(section.get("level") or 1, 1),
                "order": _int_or(section.get("order"), order_fallback),
                "page_start": section.get("page_start") if pages_known else None,
                "page_end": section.get("page_end") if pages_known else None,
                "parent_section_id": str(section.get("parent_section_id") or "") or None,
            }
            self.sections.append(entry)
            self.sections_by_id[section_id] = entry
        self.sections.sort(key=lambda s: (s["order"], s["section_id"]))
        self.section_rank = {s["section_id"]: idx for idx, s in enumerate(self.sections)}

        self.block_section: dict[str, str] = {}
        for block in _dicts(structure.get("blocks")):
            block_id = str(block.get("block_id") or "").strip()
            section_id = str(block.get("section_id") or "").strip()
            if block_id and section_id:
                self.block_section.setdefault(block_id, section_id)

        # 式（ネスト形のみ受理。§6 非スコープ: フラット形 export は受けない）。
        self.equations: dict[str, dict] = {}
        for record in _dicts(_mapping(self.artifacts.get("equation_semantics")).get("equations")):
            equation_id = str(record.get("equation_id") or "").strip()
            if equation_id:
                self.equations.setdefault(equation_id, record)

        self.evidence: dict[str, dict] = {}
        for record in _dicts(_mapping(self.artifacts.get("evidence_registry")).get("records")):
            evidence_id = str(record.get("evidence_id") or "").strip()
            if evidence_id:
                self.evidence.setdefault(evidence_id, record)

        self.claim_objects: dict[str, dict] = {}
        for record in _dicts(_mapping(self.artifacts.get("claim_object_builder")).get("claims")):
            claim_id = str(record.get("claim_id") or "").strip()
            if claim_id:
                self.claim_objects.setdefault(claim_id, record)

        self.symbols: dict[str, dict] = {}
        for record in _dicts(_mapping(self.artifacts.get("symbol_registry")).get("records")):
            keys = [str(record.get("canonical_symbol") or "")]
            keys.extend(str(v) for v in (record.get("notation_variants") or []) if v)
            for key in keys:
                if key.strip():
                    self.symbols.setdefault(key.strip(), record)
                    self.symbols.setdefault(key.strip().casefold(), record)

        self.derivations: dict[str, dict] = {}
        self.step_to_derivation: dict[str, str] = {}
        for chain in _dicts(_mapping(self.artifacts.get("derivation_chain")).get("chains")):
            derivation_id = str(chain.get("derivation_id") or "").strip()
            if not derivation_id:
                continue
            self.derivations.setdefault(derivation_id, chain)
            for step in _dicts(chain.get("steps")):
                step_id = str(step.get("step_id") or "").strip()
                if step_id:
                    self.step_to_derivation.setdefault(step_id, derivation_id)
                    # ``step_001`` はチェーン内でしか一意でないので、グラフと
                    # ``knowledge_derivation_steps.agent_step_id`` は
                    # ``{derivation_id}:{step_id}`` の合成 ID でも指す。両方を索引する
                    # （規則の正本は
                    # core/knowledge_objects/stable_key.py::derivation_step_agent_id）。
                    self.step_to_derivation.setdefault(
                        f"{derivation_id}:{step_id}", derivation_id
                    )

        figure_stage = _mapping(self.artifacts.get("figure_table_semantics"))
        self.figures = [r for r in _dicts(figure_stage.get("figures")) if str(r.get("figure_id") or "").strip()]
        self.tables = [r for r in _dicts(figure_stage.get("tables")) if str(r.get("table_id") or "").strip()]

        # document_figures 行（figure_key の表記ゆれを吸収して join する）。
        self.figure_rows_by_key: dict[str, dict] = {}
        for row in _dicts(figure_rows):
            key = normalize_figure_join_key(row.get("figure_key"))
            if key:
                self.figure_rows_by_key.setdefault(key, row)

        self.skeleton = _mapping(self.artifacts.get("paper_skeleton"))
        self.thesis = _mapping(self.artifacts.get("thesis_reconstruction"))
        # P0-9: DSL 層（``dsl_linking`` artifact）。16〜22 ノードで論文の骨格を最もよく
        # 表すのに、これまで読み手がどこにも居なかった層（調査A F-12）。保存はしない。
        self.dsl = _mapping(self.artifacts.get("dsl_linking"))

        self.components: dict[str, dict] = {}
        for record in _dicts(_mapping(self.artifacts.get("component_assembly")).get("components")):
            component_id = str(record.get("component_id") or "").strip()
            if component_id:
                self.components.setdefault(component_id, record)

        # contextual 説明（approved 優先）。element_type ごとに分けて索引する
        # （component の説明が無い論文でも、claim / 式の説明でノードの「論文側の顔」を
        # 埋められるようにするため。行に element_type が無い古い呼び出しは
        # theory_component として扱う = 後方互換）。
        self.explanations: dict[str, dict] = {}
        self.claim_explanations: dict[str, dict] = {}
        self.equation_explanations: dict[str, dict] = {}
        buckets = {
            EXPLANATION_ELEMENT_COMPONENT: self.explanations,
            EXPLANATION_ELEMENT_CLAIM: self.claim_explanations,
            EXPLANATION_ELEMENT_EQUATION: self.equation_explanations,
        }
        for row in _dicts(explanation_rows):
            element_id = str(row.get("element_id") or "").strip()
            body = str(row.get("body") or "")
            status = str(row.get("status") or "")
            element_type = str(
                row.get("element_type") or EXPLANATION_ELEMENT_COMPONENT
            ).strip()
            bucket = buckets.get(element_type)
            if bucket is None or not element_id or not body:
                continue
            current = bucket.get(element_id)
            if current is None or _explanation_rank(status) < _explanation_rank(current["status"]):
                bucket[element_id] = {"body": body, "status": status}

        # thesis 上の役割: claim agent ID → [{thesis_ref, section_label, text}]
        self.thesis_roles: dict[str, list[dict]] = {}
        self.central_thesis_claim_ids: list[str] = []
        for entry in self._thesis_entries():
            for claim_id in entry["claim_ids"]:
                bucket = self.thesis_roles.setdefault(claim_id, [])
                if not any(e["thesis_ref"] == entry["ref"]["thesis_ref"] for e in bucket):
                    bucket.append(entry["ref"])

    # -- thesis ------------------------------------------------------------

    def _thesis_entries(self) -> list[dict]:
        """``persistence._thesis_ref_nodes`` と同じ規約で thesis ノードを平坦化する。"""
        if not self.thesis:
            return []
        entries: list[dict] = []
        central = _mapping(self.thesis.get("central_thesis"))
        central_claim_ids = _id_list(central, "claim_ids")
        self.central_thesis_claim_ids = central_claim_ids
        entries.append({
            "claim_ids": central_claim_ids,
            "ref": {
                "thesis_ref": thesis_ref_for(None, None),
                "section_label": "",
                "text": truncate_snippet(central.get("text")),
            },
        })
        support = _mapping(self.thesis.get("support_structure"))
        for section, items in support.items():
            for idx, item in enumerate(_dicts(items)):
                entries.append({
                    "claim_ids": _id_list(item, "claim_ids"),
                    "ref": {
                        "thesis_ref": thesis_ref_for(str(section), idx),
                        "section_label": _SUPPORT_SECTION_LABELS.get(str(section), str(section)),
                        "text": truncate_snippet(item.get("text")),
                    },
                })
        return entries

    # -- 章の解決（PL3） ----------------------------------------------------

    def resolve_section(self, direct_section_id: Any, block_id: Any) -> str:
        """実所在から章を決める。直接 → block_id → 未特定（空文字）。"""
        direct = str(direct_section_id or "").strip()
        if direct:
            return direct
        block = str(block_id or "").strip()
        if block:
            return self.block_section.get(block, "")
        return ""

    def section_entry(self, section_id: str) -> dict:
        known = self.sections_by_id.get(section_id)
        if known:
            return {
                "section_id": known["section_id"],
                "title": known["title"],
                "page_start": known["page_start"],
            }
        # document_structure が無い / 未知の章 ID。捏造せず ID だけ返す。
        return {"section_id": section_id, "title": "", "page_start": None}

    def section_sort_key(self, section_id: str) -> tuple:
        return (self.section_rank.get(section_id, len(self.sections)), section_id)

    # -- 要素の章 -----------------------------------------------------------

    def equation_section(self, equation_id: str) -> str:
        body = equation_body(self.equations.get(equation_id))
        return self.resolve_section(body["section_id"], body["block_id"])

    def evidence_section(self, evidence_id: str) -> str:
        source = _mapping(_mapping(self.evidence.get(evidence_id)).get("source"))
        return self.resolve_section(source.get("section_id"), source.get("block_id"))

    def claim_section(self, agent_id: str) -> str:
        record = self.claim_objects.get(agent_id)
        if not record:
            return ""
        direct = self.resolve_section(record.get("section_id"), None)
        if direct:
            return direct
        for evidence_id in _id_list(record, "source_evidence_ids"):
            section_id = self.evidence_section(evidence_id)
            if section_id:
                return section_id
        return ""


def _explanation_rank(status: str) -> int:
    try:
        return EXPLANATION_STATUS_PRIORITY.index(str(status or ""))
    except ValueError:
        return len(EXPLANATION_STATUS_PRIORITY)


# ---------------------------------------------------------------------------
# ノードの「論文側の顔」
# ---------------------------------------------------------------------------


def _node_own_refs(node: dict) -> dict:
    """1ノードが直接持つ論文への指し先（役割つき）。"""
    equations: list[tuple[str, str]] = []
    seen_equations: set[str] = set()
    for role, key in EQUATION_ROLE_NODE_KEYS:
        for equation_id in _id_list(node, key):
            if equation_id in seen_equations:
                continue
            seen_equations.add(equation_id)
            equations.append((equation_id, role))
    claims: list[str] = []
    for key in NODE_CLAIM_ID_KEYS:
        claims.extend(_id_list(node, key))
    symbols: list[tuple[str, str]] = []
    seen_symbols: set[str] = set()
    for role, key in SYMBOL_ROLE_NODE_KEYS:
        for symbol in _id_list(node, key):
            if symbol in seen_symbols:
                continue
            seen_symbols.add(symbol)
            symbols.append((symbol, role))
    return {
        "equations": equations,
        "claims": _dedup(claims),
        "evidence": _dedup(_id_list(node, "linked_evidence_ids")),
        "derivations": _dedup(_id_list(node, "linked_derivation_ids")),
        "symbols": symbols,
    }


def _merge_refs(refs: list[dict]) -> dict:
    """main ノード = 自身 ∪ member detail ノードの指し先（重複除去・先勝ち）。"""
    equations: list[tuple[str, str]] = []
    seen_equations: set[str] = set()
    symbols: list[tuple[str, str]] = []
    seen_symbols: set[str] = set()
    claims: list[str] = []
    evidence: list[str] = []
    derivations: list[str] = []
    for ref in refs:
        for equation_id, role in ref["equations"]:
            if equation_id in seen_equations:
                continue
            seen_equations.add(equation_id)
            equations.append((equation_id, role))
        for symbol, role in ref["symbols"]:
            if symbol in seen_symbols:
                continue
            seen_symbols.add(symbol)
            symbols.append((symbol, role))
        claims.extend(ref["claims"])
        evidence.extend(ref["evidence"])
        derivations.extend(ref["derivations"])
    return {
        "equations": equations,
        "claims": _dedup(claims),
        "evidence": _dedup(evidence),
        "derivations": _dedup(derivations),
        "symbols": symbols,
    }


def _component_ref_candidates(node: dict) -> list[str]:
    candidates: list[str] = []
    for key in NODE_COMPONENT_REF_KEYS:
        value = str(node.get(key) or "").strip()
        if value:
            candidates.append(value)
    for key in NODE_COMPONENT_REF_LIST_KEYS:
        candidates.extend(_id_list(node, key))
    return _dedup(candidates)


def _equation_items(index: _PaperIndex, refs: dict) -> list[dict]:
    items: list[dict] = []
    for equation_id, role in refs["equations"]:
        record = index.equations.get(equation_id)
        body = equation_body(record)
        section_id = index.resolve_section(body["section_id"], body["block_id"])
        items.append({
            "equation_id": equation_id,
            "display_label": equation_display_label(record) if record else "番号なし",
            # 原稿での式のラベル（印字番号か TeX の \\label キー）。表示ラベルには使わない（IK-0858）。
            # 教員が「式 (simp)」のようにラベル名で問うたとき、対話の材料から式を引くために持つ（IK-1442）。
            "source_label": str((record or {}).get("label") or "").strip().strip("()").strip(),
            "latex": body["latex"],
            "plain_text": body["plain_text"],
            "role": role if role in {r for r, _ in EQUATION_ROLE_NODE_KEYS} else EQUATION_ROLE_LINKED,
            "section_id": section_id,
            "page": body["page"] if index.pages_known else None,
            "needs_math_review": body["needs_math_review"],
            # 二層説明（contextual）。式に付いた説明行があれば添える（additive）。
            "explanation": _copy_explanation(index.equation_explanations.get(equation_id)),
        })
    items.sort(key=lambda item: (
        index.section_sort_key(item["section_id"]),
        _label_sort_key(_equation_label(index, item["equation_id"])),
        item["equation_id"],
    ))
    return items


def _equation_label(index: _PaperIndex, equation_id: str) -> str:
    record = index.equations.get(equation_id)
    return str(_mapping(record).get("label") or "")


def _claim_items(index: _PaperIndex, reference_claims: dict, refs: dict) -> list[dict]:
    items: list[dict] = []
    for agent_id in refs["claims"]:
        entry = _mapping(reference_claims.get(agent_id))
        record = index.claim_objects.get(agent_id)
        text = str(entry.get("text") or "")
        if not text and record:
            text = str(record.get("text") or record.get("normalized_text") or "")
        is_atomic = entry.get("is_atomic")
        if is_atomic is None and record is not None:
            is_atomic = record.get("is_atomic")
        items.append({
            "agent_id": agent_id,
            "claim_id": str(entry.get("claim_id") or ""),
            "text": truncate_snippet(text),
            "review_status": str(entry.get("review_status") or ""),
            "resolution": str(entry.get("resolution") or ""),
            "section_id": index.claim_section(agent_id),
            "is_atomic": bool(is_atomic),
            # 二層説明（contextual）。claim に付いた説明行があれば添える（additive）。
            "explanation": _copy_explanation(index.claim_explanations.get(agent_id)),
        })
    return items


def _copy_explanation(entry: dict | None) -> dict | None:
    return dict(entry) if isinstance(entry, dict) else None


def _fallback_element_explanation(
    index: _PaperIndex, refs: dict
) -> tuple[dict | None, dict | None]:
    """component に説明が無いノードの「この論文での説明」を claim / 式から採る。

    順序は claim（refs の並び）→ 式（同）で決定論。見つからなければ ``(None, None)``。
    """
    for agent_id in refs["claims"]:
        entry = index.claim_explanations.get(agent_id)
        if entry:
            return dict(entry), {
                "element_type": EXPLANATION_ELEMENT_CLAIM,
                "element_id": agent_id,
            }
    for equation_id, _role in refs["equations"]:
        entry = index.equation_explanations.get(equation_id)
        if entry:
            return dict(entry), {
                "element_type": EXPLANATION_ELEMENT_EQUATION,
                "element_id": equation_id,
            }
    return None, None


def _evidence_items(index: _PaperIndex, reference_evidence: dict, refs: dict) -> list[dict]:
    items: list[dict] = []
    for evidence_id in refs["evidence"]:
        record = index.evidence.get(evidence_id)
        fallback = _mapping(reference_evidence.get(evidence_id))
        source = _mapping(_mapping(record).get("source"))
        block_id = str(source.get("block_id") or fallback.get("block_id") or "")
        text = str(_mapping(record).get("evidence_text") or fallback.get("text") or "")
        items.append({
            "evidence_id": evidence_id,
            "text": truncate_snippet(text),
            "section_id": index.resolve_section(source.get("section_id"), block_id),
            "page": source.get("page") if index.pages_known else None,
            "block_id": block_id,
            "role": str(_mapping(record).get("evidence_role") or ""),
        })
    return items


def _figure_items(index: _PaperIndex, claim_ids: set[str]) -> tuple[list[dict], list[dict]]:
    figures: list[dict] = []
    for record in index.figures:
        linked = set(_id_list(record, "linked_claim_ids"))
        shared = sorted(linked & claim_ids)
        if not shared:
            continue
        figure_id = str(record.get("figure_id") or "")
        row = index.figure_rows_by_key.get(normalize_figure_join_key(figure_id))
        location = _mapping(record.get("source_location"))
        figures.append({
            "figure_id": figure_id,
            "db_id": str(_mapping(row).get("id") or "") or None,
            "display_label": figure_display_label(
                figure_id,
                figure_label=_mapping(row).get("figure_label"),
                caption=record.get("caption"),
                kind="figure",
            ),
            "caption": truncate_snippet(record.get("caption")),
            "page": (location.get("page") if location.get("page") is not None else _mapping(row).get("page")) if index.pages_known else None,
            "via_claim_ids": shared,
        })
    tables: list[dict] = []
    for record in index.tables:
        linked = set(_id_list(record, "linked_claim_ids"))
        shared = sorted(linked & claim_ids)
        if not shared:
            continue
        table_id = str(record.get("table_id") or "")
        location = _mapping(record.get("source_location"))
        tables.append({
            "table_id": table_id,
            "display_label": figure_display_label(table_id, caption=record.get("caption"), kind="table"),
            "caption": truncate_snippet(record.get("caption")),
            "page": location.get("page") if index.pages_known else None,
            "via_claim_ids": shared,
        })
    return figures, tables


def _symbol_items(index: _PaperIndex, refs: dict) -> list[dict]:
    items: list[dict] = []
    for symbol, role in refs["symbols"]:
        record = index.symbols.get(symbol) or index.symbols.get(symbol.casefold())
        quotes = _mapping(record).get("definition_evidence_texts")
        definition_quote = ""
        if isinstance(quotes, list) and quotes:
            definition_quote = truncate_snippet(quotes[0])
        labels: list[str] = []
        for equation_id in _id_list(record, "defining_equation_ids"):
            equation = index.equations.get(equation_id)
            if equation is not None:
                labels.append(equation_display_label(equation))
        items.append({
            "symbol": symbol,
            "kind": str(_mapping(record).get("kind") or ""),
            "role": role,
            "definition_quote": definition_quote,
            "defining_equation_labels": _dedup(labels),
        })
    return items


def _derivation_items(index: _PaperIndex, refs: dict, chains: dict[str, dict]) -> list[dict]:
    """ノードが指す導出チェーンの見出し（``derivation_id`` / ``operation`` / ``chain_type``）。

    手順（steps）はチェーンごとに 1 回だけ ``chains``（DTO の ``derivation_chains``）に
    書き、ノードには載せない（IK-1207）。以前はノードごとにチェーン全体の手順を複製して
    いたため、同じチェーンに属する詳細ノードが数百あると応答が数十メガバイトになった。
    """
    items: list[dict] = []
    seen: set[str] = set()
    for ref_id in refs["derivations"]:
        derivation_id = ref_id if ref_id in index.derivations else index.step_to_derivation.get(ref_id, "")
        if not derivation_id or derivation_id in seen:
            continue
        seen.add(derivation_id)
        chain = index.derivations.get(derivation_id)
        if chain is None:
            continue
        if derivation_id not in chains:
            chains[derivation_id] = _derivation_chain_entry(index, derivation_id, chain)
        items.append({
            "derivation_id": derivation_id,
            "operation": str(chain.get("operation") or ""),
            "chain_type": str(chain.get("chain_type") or ""),
        })
    return items


def _derivation_chain_entry(index: _PaperIndex, derivation_id: str, chain: dict) -> dict:
    steps: list[dict] = []
    for step in _dicts(chain.get("steps")):
        steps.append({
            "step_id": str(step.get("step_id") or ""),
            "operation": str(step.get("operation") or ""),
            "input_labels": _equation_labels(index, _id_list(step, "input_equation_ids")),
            "output_labels": _equation_labels(index, _id_list(step, "output_equation_ids")),
            # PL4: step の reason は非LLM の決定論的な理由文なので残す
            # （claim / evidence / figure の LLM reason は載せない）。
            "reason": str(step.get("reason") or ""),
        })
    return {
        "derivation_id": derivation_id,
        "operation": str(chain.get("operation") or ""),
        "chain_type": str(chain.get("chain_type") or ""),
        "steps": steps,
    }


def _equation_labels(index: _PaperIndex, equation_ids: list[str]) -> list[str]:
    labels: list[str] = []
    for equation_id in equation_ids:
        record = index.equations.get(equation_id)
        if record is not None:
            labels.append(equation_display_label(record))
    return _dedup(labels)


# ---------------------------------------------------------------------------
# 本体
# ---------------------------------------------------------------------------


def build_paper_layer(
    graph: dict,
    artifacts: dict,
    *,
    figure_rows: list[dict] | None = None,
    explanation_rows: list[dict] | None = None,
    extra_facts: list[str] | None = None,
) -> dict:
    """論文層 DTO（設計 §3）を組み立てる。入力は一切 mutate しない。

    ``extra_facts`` は呼び出し側（route）が知っている状況の事実文を ``facts`` の
    先頭に足すためのもの（例: 保存済みグラフが無く読み時組み立てにフォールバック
    した = 設計 §5.2）。重複は落とすだけで、他の挙動は変えない。
    """
    graph_payload = _mapping(graph)
    nodes = [n for n in _dicts(graph_payload.get("nodes")) if _node_id(n)]
    index = _PaperIndex(_mapping(artifacts), _dicts(figure_rows), _dicts(explanation_rows))

    facts: list[str] = []

    def _add_fact(value: Any) -> None:
        text = str(value or "").strip()
        if text and text not in facts:
            facts.append(text)

    for fact in extra_facts or []:
        _add_fact(fact)
    for stage, collection_key, fact in MISSING_ARTIFACT_FACTS:
        stage_payload = _mapping(index.artifacts.get(stage))
        collection = stage_payload.get(collection_key)
        present = bool(collection) if not isinstance(collection, dict) else bool(collection.get("text"))
        if not present:
            _add_fact(fact)

    document_id = str(graph_payload.get("document_id") or "")
    graph_updated_at = str(graph_payload.get("graph_updated_at") or "") or None
    narrative = _mapping(graph_payload.get("narrative"))
    node_narratives = _mapping(narrative.get("node_narratives"))
    edge_narratives = _mapping(narrative.get("edge_narratives"))
    reference_index = _mapping(graph_payload.get("reference_index"))
    reference_claims = _mapping(reference_index.get("claims"))
    reference_evidence = _mapping(reference_index.get("evidence"))

    if not nodes:
        facts.insert(0, FACT_NO_GRAPH)
        return {
            "document_id": document_id,
            "available": False,
            "facts": facts,
            "graph_updated_at": graph_updated_at,
            "paper": _empty_paper(index),
            "nodes": {},
            "derivation_chains": {},
            "equations": {},
            "edges": {},
            "coverage": {
                "unbound_sections": [],
                "unbound_equations": [],
                "unbound_figures": [],
                "unbound_claims": [],
                "unbound_backbone": [],
            },
            "narrative": {"graph_summary": str(narrative.get("graph_summary") or "")},
        }

    nodes_by_id = {_node_id(node): node for node in nodes}
    own_refs = {node_id: _node_own_refs(node) for node_id, node in nodes_by_id.items()}

    node_dtos: dict[str, dict] = {}
    section_nodes: dict[str, list[str]] = {}
    bound_equation_ids: set[str] = set()
    bound_claim_ids: set[str] = set()

    derivation_chains: dict[str, dict] = {}
    # 式の本体（LaTeX・平文・説明）は式ごとに 1 回だけトップの ``equations`` 表に置き、ノードは
    # ``{equation_id, role}`` の参照だけを持つ（IK-1252: 式の多い論文でノード数 × 式の数の複製になり
    # 論文層の応答が十数 MB になっていた）。
    equation_table: dict[str, dict] = {}
    for node in sorted(nodes, key=lambda n: (_int_or(n.get("display_order"), 0), _node_id(n))):
        node_id = _node_id(node)
        graph_layer = str(node.get("graph_layer") or "main")
        member_ids = _dedup(
            member_id
            for key in NODE_MEMBER_ID_KEYS
            for member_id in _id_list(node, key)
            if member_id in nodes_by_id and member_id != node_id
        )
        refs = _merge_refs([own_refs[node_id]] + [own_refs[m] for m in member_ids])

        equations = _equation_items(index, refs)
        claims = _claim_items(index, reference_claims, refs)
        evidence = _evidence_items(index, reference_evidence, refs)
        claim_id_set = {c["agent_id"] for c in claims}
        figures, tables = _figure_items(index, claim_id_set)
        symbols = _symbol_items(index, refs)
        derivations = _derivation_items(index, refs, derivation_chains)

        bound_equation_ids.update(item["equation_id"] for item in equations)
        for item in equations:
            if item["equation_id"] not in equation_table:
                equation_table[item["equation_id"]] = {k: v for k, v in item.items() if k != "role"}
        bound_claim_ids.update(claim_id_set)

        section_ids = _dedup(
            [item["section_id"] for item in equations if item["section_id"]]
            + [item["section_id"] for item in evidence if item["section_id"]]
            + [item["section_id"] for item in claims if item["section_id"]]
        )
        section_ids.sort(key=index.section_sort_key)
        for section_id in section_ids:
            section_nodes.setdefault(section_id, []).append(node_id)

        thesis_roles: list[dict] = []
        seen_refs: set[str] = set()
        for agent_id in refs["claims"]:
            for role in index.thesis_roles.get(agent_id, []):
                if role["thesis_ref"] in seen_refs:
                    continue
                seen_refs.add(role["thesis_ref"])
                thesis_roles.append(dict(role))

        component = None
        explanation = None
        explanation_element: dict | None = None
        candidates = _component_ref_candidates(node)
        for member_id in member_ids:
            candidates.extend(_component_ref_candidates(nodes_by_id[member_id]))
        for candidate in _dedup(candidates):
            if component is None and candidate in index.components:
                record = index.components[candidate]
                component = {
                    "summary": str(record.get("summary") or ""),
                    "teaching_takeaway": str(record.get("teaching_takeaway") or ""),
                    "role_in_thesis": str(record.get("role_in_thesis") or ""),
                }
            if explanation is None and candidate in index.explanations:
                explanation = dict(index.explanations[candidate])
                explanation_element = {
                    "element_type": EXPLANATION_ELEMENT_COMPONENT,
                    "element_id": candidate,
                }
            if component is not None and explanation is not None:
                break
        if explanation is None:
            # component に説明が無い論文でも、このノードが指す claim / 式に説明が
            # 付いていれば「この論文での説明」は成立する（実データでは説明行の多くが
            # claim / 式に付く）。どの要素の説明かは ``explanation_element`` で明示し、
            # 出所を隠さない。
            explanation, explanation_element = _fallback_element_explanation(index, refs)

        node_dtos[node_id] = {
            "node_id": node_id,
            "graph_layer": graph_layer,
            "label": str(node.get("label") or ""),
            "narrative_role": str(_mapping(node_narratives.get(node_id)).get("narrative_role") or ""),
            "component": component,
            "explanation": explanation,
            "explanation_element": explanation_element,
            "thesis_roles": thesis_roles,
            "sections": [index.section_entry(section_id) for section_id in section_ids],
            "equations": [
                {"equation_id": item["equation_id"], "role": item["role"]} for item in equations
            ],
            "claims": claims,
            "evidence": evidence,
            "figures": figures,
            "tables": tables,
            "symbols": symbols,
            "derivations": derivations,
            "unlocated": not section_ids,
        }

    edges = _build_edges(graph_payload, index, edge_narratives)
    # P0-9: 「論文側の ID → グラフノード」の逆引き（支持構造・DSL の結び付けに使う）。
    lookups = _graph_node_lookups(node_dtos)
    paper = _build_paper(index, section_nodes, bound_claim_ids, reference_claims, node_dtos, lookups)
    coverage = _build_coverage(
        index,
        section_nodes,
        bound_equation_ids,
        bound_claim_ids,
        reference_claims,
        paper["backbone"],
    )

    return {
        "document_id": document_id,
        "available": True,
        "facts": facts,
        "graph_updated_at": graph_updated_at,
        "paper": paper,
        "nodes": node_dtos,
        # ノードの ``derivations[].derivation_id`` が指す導出チェーンの手順（チェーンごとに 1 回）。
        "derivation_chains": derivation_chains,
        # ノードの ``equations[].equation_id`` が指す式の本体（式ごとに 1 回・IK-1252）。
        "equations": equation_table,
        "edges": edges,
        "coverage": coverage,
        "narrative": {"graph_summary": str(narrative.get("graph_summary") or "")},
    }


def _build_edges(graph_payload: dict, index: _PaperIndex, edge_narratives: dict) -> dict:
    edges: dict[str, dict] = {}
    for edge in _dicts(graph_payload.get("edges")):
        source = str(edge.get("source_component_id") or edge.get("from") or "").strip()
        target = str(edge.get("target_component_id") or edge.get("to") or "").strip()
        edge_id = str(edge.get("edge_id") or edge.get("id") or "").strip()
        if not edge_id:
            if not source or not target:
                continue
            edge_id = f"{source}->{target}"
        equation_ids = _id_list(edge, "evidence_equation_ids")
        if not equation_ids:
            equation_ids = _id_list(edge.get("evidence"), "evidence_equation_ids")
        labels = _equation_labels(index, equation_ids)
        transition_text = str(_mapping(edge_narratives.get(edge_id)).get("transition_text") or "")
        if not transition_text and not labels:
            continue
        edges[edge_id] = {"transition_text": transition_text, "equation_labels": labels}
    return edges


def _empty_paper(index: _PaperIndex) -> dict:
    return {
        "title": str(index.metadata.get("title") or ""),
        "goal": None,
        "central_question": None,
        "central_thesis": None,
        "sections": [],
        "backbone": [],
        # P0-9: グラフが無くても DTO の形は保つ（フロントが分岐を増やさずに済む）。
        "support_structure": [],
        "dsl": {"nodes": [], "edges": []},
    }


# ---------------------------------------------------------------------------
# 文章層・DSL 層（P0-9）
#
# 調査 A の F-14 / F-12: 「理解可能な記述はすでに生成されているのに、保存される単位の
# 側で捨てられている」。ここで足すのは**読み時射影だけ**で、保存も LLM 呼び出しもない。
# 結び付けは既存の対応（claim → グラフノード / thesis_ref → グラフノード）を使い、
# 名寄せ・類似度・推定はしない（PL3）。
# ---------------------------------------------------------------------------


def _graph_node_lookups(node_dtos: dict[str, dict]) -> dict[str, dict[str, list[str]]]:
    """射影済みノード DTO から「論文側の ID → グラフノード ID」の逆引きを作る。

    値は node_id の昇順（``sorted(node_dtos)`` を走査するため、各リストは自然に
    ソート済みになる）。ここで作る対応は既に ``node_dtos`` に入っているものの裏返し
    なので、新しい推定は一切していない。
    """
    by_thesis_ref: dict[str, list[str]] = {}
    by_claim: dict[str, list[str]] = {}
    by_equation: dict[str, list[str]] = {}
    for node_id in sorted(node_dtos):
        dto = node_dtos[node_id]
        for role in dto.get("thesis_roles") or []:
            ref = str(_mapping(role).get("thesis_ref") or "")
            if ref:
                by_thesis_ref.setdefault(ref, []).append(node_id)
        for item in dto.get("claims") or []:
            agent_id = str(_mapping(item).get("agent_id") or "")
            if agent_id:
                by_claim.setdefault(agent_id, []).append(node_id)
        for item in dto.get("equations") or []:
            equation_id = str(_mapping(item).get("equation_id") or "")
            if equation_id:
                by_equation.setdefault(equation_id, []).append(node_id)
    return {"thesis_ref": by_thesis_ref, "claim": by_claim, "equation": by_equation}


def _build_support_structure(
    index: _PaperIndex,
    reference_claims: dict,
    lookups: dict[str, dict[str, list[str]]],
) -> list[dict]:
    """中心命題の支持構造（thesis_reconstruction の ``support_structure``）を射影する。

    節キー（``direct_supports`` / ``assumptions`` …）の表示名は
    ``core/label_vocab.py::SUPPORT_SECTION_LABELS`` からのみ引く（新しい訳語表を
    作らない）。エントリの ``reason`` / ``confidence`` は載せない（PL4）。
    """
    support = _mapping(index.thesis.get("support_structure"))
    sections: list[dict] = []
    for section_key, items in support.items():
        key = str(section_key)
        entries: list[dict] = []
        for idx, item in enumerate(_dicts(items)):
            ref = thesis_ref_for(key, idx)
            agent_claim_ids = _id_list(item, "claim_ids")
            claim_ids = _dedup(
                str(_mapping(reference_claims.get(agent_id)).get("claim_id") or "")
                for agent_id in agent_claim_ids
            )
            claim_ids = [value for value in claim_ids if value]
            equation_labels = _equation_labels(index, _id_list(item, "equation_ids"))
            node_ids = list(lookups["thesis_ref"].get(ref, []))
            text = truncate_snippet(item.get("text"))
            if not (text or claim_ids or equation_labels or node_ids):
                continue
            entries.append({
                "thesis_ref": ref,
                "text": text,
                "support_type": str(item.get("support_type") or ""),
                "claim_ids": claim_ids,
                "equation_labels": equation_labels,
                "node_ids": node_ids,
            })
        if not entries:
            continue
        sections.append({
            "section_key": key,
            "section_label": _SUPPORT_SECTION_LABELS.get(key, key),
            "entries": entries,
        })
    return sections


def _dsl_section(index: _PaperIndex, claim_ids: list[str], equation_ids: list[str]) -> str:
    """DSL ノードの章。claim → 式の順に**実所在だけ**を見る（PL3）。"""
    for claim_id in claim_ids:
        section_id = index.claim_section(claim_id)
        if section_id:
            return section_id
    for equation_id in equation_ids:
        section_id = index.equation_section(equation_id)
        if section_id:
            return section_id
    return ""


def _build_dsl(index: _PaperIndex, lookups: dict[str, dict[str, list[str]]]) -> dict:
    """DSL 層（``dsl_linking`` artifact）を論文の順に射影する。

    ``node_id``（``n_001`` 等）は内部 ID なので**表示ラベルには使わない**（PL7）。
    DTO には識別キーとして残すが、本文が空のノードは丸ごと落とす（ID しか出せない
    ノードを画面に出さないため）。辺は両端が残ったものだけを保つ。
    """
    nodes: list[dict] = []
    kept: set[str] = set()
    for order, record in enumerate(_dicts(index.dsl.get("nodes"))):
        node_id = str(record.get("node_id") or "").strip()
        if not node_id or node_id in kept:
            continue
        node_value = truncate_snippet(record.get("node_value")).strip()
        if not node_value:
            continue
        refs = _mapping(record.get("source_refs"))
        claim_ids = _id_list(refs, "claim_ids")
        equation_ids = _id_list(refs, "equation_ids")
        section_id = _dsl_section(index, claim_ids, equation_ids)
        node_ids = _dedup(
            [node for claim_id in claim_ids for node in lookups["claim"].get(claim_id, [])]
            + [node for equation_id in equation_ids for node in lookups["equation"].get(equation_id, [])]
        )
        kept.add(node_id)
        nodes.append({
            "node_id": node_id,
            "node_type": str(record.get("node_type") or ""),
            "node_value": node_value,
            "source_kind": str(record.get("source_kind") or ""),
            "is_thesis_anchor": bool(record.get("is_thesis_anchor", False)),
            "section_id": section_id,
            "node_ids": sorted(node_ids),
            "_order": order,
        })
    # 論文の順（章 → agent の出力順）。章が引けないノードは末尾へ寄せる。
    nodes.sort(key=lambda item: (index.section_sort_key(item["section_id"]), item["_order"]))
    for item in nodes:
        item.pop("_order", None)

    edges: list[dict] = []
    seen: set[tuple[str, str, str, str]] = set()
    for record in _dicts(index.dsl.get("edges")):
        source = str(record.get("from_node_id") or "").strip()
        target = str(record.get("to_node_id") or "").strip()
        if source not in kept or target not in kept:
            continue
        predicate = str(record.get("core_predicate") or "").strip()
        domain_verb = str(record.get("domain_verb") or "").strip()
        key = (source, target, predicate, domain_verb)
        if key in seen:
            continue
        seen.add(key)
        polarity = str(record.get("polarity") or "").strip()
        edges.append({
            "from_node_id": source,
            "to_node_id": target,
            "core_predicate": predicate,
            "domain_verb": domain_verb,
            "polarity": polarity,
            # 記号のままでは読めないので表示語も添える（未知の値は語を付けない）。
            "polarity_label": DSL_POLARITY_LABELS.get(polarity, ""),
        })
    return {"nodes": nodes, "edges": edges}


def _build_unbound_backbone(backbone: list[dict]) -> list[dict]:
    """フレーム（理論操作グラフ）に掛かっていない論理ブロック（P0-9）。

    論文Bのように成果が第6・7章にあるのにフレームが第3章しか覆っていない場合、
    「骨格はあるがノードが無い章」を被覆として正直に出す（設計 §3.2 と同じ立場で、
    失敗ではなく信号。件数は出さない = PL4）。ラベルの無いブロックは内部 ID に
    なってしまうので出さない（PL7）。
    """
    out: list[dict] = []
    for block in _dicts(backbone):
        if block.get("node_ids"):
            continue
        label = str(block.get("label") or "").strip()
        if not label:
            continue
        out.append({"label": label, "block_type": str(block.get("block_type") or "")})
    return out


def _build_paper(
    index: _PaperIndex,
    section_nodes: dict[str, list[str]],
    bound_claim_ids: set[str],
    reference_claims: dict,
    node_dtos: dict[str, dict],
    lookups: dict[str, dict[str, list[str]]],
) -> dict:
    goal = str(_mapping(index.skeleton.get("paper_goal")).get("text") or "") or None
    central_question = (
        str(index.thesis.get("central_question") or "").strip()
        or str(_mapping(index.skeleton.get("central_question")).get("text") or "").strip()
        or None
    )

    central_thesis = None
    central = _mapping(index.thesis.get("central_thesis"))
    if central.get("text") or index.central_thesis_claim_ids:
        claim_uuids = _dedup(
            str(_mapping(reference_claims.get(agent_id)).get("claim_id") or "")
            for agent_id in index.central_thesis_claim_ids
        )
        node_ids = sorted(
            node_id
            for node_id, dto in node_dtos.items()
            if any(role["thesis_ref"] == "central_thesis" for role in dto["thesis_roles"])
        )
        central_thesis = {
            "text": truncate_snippet(central.get("text")),
            # 中心命題は論文でいちばん大事な 1〜2 文なので、要点の帯と詳細には切らずに出す（IK-1445。
            # 200 字の丸めでは「…Bekenstein」のように結論の手前で切れた）。衛生と裸の TeX の囲みは同じ関数。
            "full_text": truncate_snippet(central.get("text"), CENTRAL_THESIS_FULL_MAX),
            "claim_ids": [uuid for uuid in claim_uuids if uuid],
            "node_ids": node_ids,
        }

    # 章ごとの要素配置（論文順）。載せるのは**所在の分かった要素だけ**（PL3）。
    equations_by_section: dict[str, list[dict]] = {}
    for equation_id, record in index.equations.items():
        section_id = index.equation_section(equation_id)
        if not section_id:
            continue
        equations_by_section.setdefault(section_id, []).append({
            "equation_id": equation_id,
            "display_label": equation_display_label(record),
            "node_ids": sorted(
                node_id
                for node_id, dto in node_dtos.items()
                if any(item["equation_id"] == equation_id for item in dto["equations"])
            ),
            "_label": str(record.get("label") or ""),
        })
    for items in equations_by_section.values():
        items.sort(key=lambda item: (_label_sort_key(item["_label"]), item["equation_id"]))
        for item in items:
            item.pop("_label", None)

    figures_by_section: dict[str, list[dict]] = {}
    tables_by_section: dict[str, list[dict]] = {}
    for record in index.figures:
        figure_id = str(record.get("figure_id") or "")
        location = _mapping(record.get("source_location"))
        section_id = index.resolve_section(location.get("section_id"), location.get("caption_block_id"))
        if not section_id:
            continue
        row = index.figure_rows_by_key.get(normalize_figure_join_key(figure_id))
        figures_by_section.setdefault(section_id, []).append({
            "figure_id": figure_id,
            "display_label": figure_display_label(
                figure_id,
                figure_label=_mapping(row).get("figure_label"),
                caption=record.get("caption"),
                kind="figure",
            ),
            "node_ids": sorted(
                node_id
                for node_id, dto in node_dtos.items()
                if any(item["figure_id"] == figure_id for item in dto["figures"])
            ),
        })
    for record in index.tables:
        table_id = str(record.get("table_id") or "")
        location = _mapping(record.get("source_location"))
        section_id = index.resolve_section(location.get("section_id"), location.get("caption_block_id"))
        if not section_id:
            continue
        tables_by_section.setdefault(section_id, []).append({
            "table_id": table_id,
            "display_label": figure_display_label(table_id, caption=record.get("caption"), kind="table"),
            "node_ids": sorted(
                node_id
                for node_id, dto in node_dtos.items()
                if any(item["table_id"] == table_id for item in dto["tables"])
            ),
        })

    claims_by_section: dict[str, list[dict]] = {}
    for agent_id, record in index.claim_objects.items():
        bound = agent_id in bound_claim_ids
        atomic_backed = bool(record.get("is_atomic")) and str(
            record.get("support_status") or ""
        ) == UNBOUND_CLAIM_SUPPORT_STATUS
        if not bound and not atomic_backed:
            continue
        section_id = index.claim_section(agent_id)
        if not section_id:
            continue
        entry = _mapping(reference_claims.get(agent_id))
        text = str(entry.get("text") or record.get("text") or record.get("normalized_text") or "")
        claims_by_section.setdefault(section_id, []).append({
            "claim_id": str(entry.get("claim_id") or ""),
            "agent_id": agent_id,
            "text": truncate_snippet(text),
            "node_ids": sorted(
                node_id
                for node_id, dto in node_dtos.items()
                if any(item["agent_id"] == agent_id for item in dto["claims"])
            ),
        })
    for section_id, items in claims_by_section.items():
        items.sort(key=lambda item: item["agent_id"])
        # 同じ文の主張（親の主張と、同文のまま残った子・言い直しの無い atomic）は章の一覧で 1 行に畳む。
        # 行は消さない — 表示の一覧だけ。DB の行に結ばれたものを代表にし、吊られるノードは合わせる
        # （LQG 周回 S3: 同じ主張が 4 回並んだ）。
        merged: dict[str, dict] = {}
        for item in items:
            key = " ".join(str(item["text"]).split()).casefold()
            if not key:
                merged[f"\0{item['agent_id']}"] = item
                continue
            kept = merged.get(key)
            if kept is None:
                merged[key] = item
                continue
            if not kept["claim_id"] and item["claim_id"]:
                item["node_ids"] = sorted(set(item["node_ids"]) | set(kept["node_ids"]))
                merged[key] = item
            else:
                kept["node_ids"] = sorted(set(kept["node_ids"]) | set(item["node_ids"]))
        claims_by_section[section_id] = list(merged.values())

    sections: list[dict] = []
    for section in index.sections:
        section_id = section["section_id"]
        if sections and not is_heading_like_title(section["title"]):
            # 見出しの誤認（式・1 語・テンプレート文）は章として立てず、直前の章へ中身を
            # 畳む（情報を落とさない・A層非改変。第 14 周 brain-te03 seq10）。
            host = sections[-1]
            host["node_ids"] = _dedup(host["node_ids"] + section_nodes.get(section_id, []))
            host["equations"] = host["equations"] + equations_by_section.get(section_id, [])
            host["figures"] = host["figures"] + figures_by_section.get(section_id, [])
            host["tables"] = host["tables"] + tables_by_section.get(section_id, [])
            host["claims"] = host["claims"] + claims_by_section.get(section_id, [])
            host.setdefault("folded_section_ids", []).append(section_id)
            continue
        title = section["title"] if is_heading_like_title(section["title"]) else UNTITLED_FRONT_SECTION_LABEL
        sections.append({
            "section_id": section_id,
            "title": title,
            "level": section["level"],
            "order": section["order"],
            "page_start": section["page_start"],
            "page_end": section["page_end"],
            "parent_section_id": section["parent_section_id"],
            "node_ids": _dedup(section_nodes.get(section_id, [])),
            "equations": equations_by_section.get(section_id, []),
            "figures": figures_by_section.get(section_id, []),
            "tables": tables_by_section.get(section_id, []),
            "claims": claims_by_section.get(section_id, []),
        })

    _reattach_orphan_parents(sections, index.sections)

    backbone: list[dict] = []
    for block in _dicts(index.skeleton.get("logical_blocks")):
        section_ids = _id_list(block, "section_ids")
        node_ids = _dedup(
            node_id
            for section_id in section_ids
            for node_id in section_nodes.get(section_id, [])
        )
        backbone.append({
            "block_type": str(block.get("block_type") or ""),
            "label": str(block.get("label") or ""),
            "summary": str(block.get("summary") or ""),
            "section_ids": section_ids,
            "node_ids": node_ids,
        })

    return {
        "title": str(index.metadata.get("title") or ""),
        "goal": goal,
        "central_question": central_question,
        "central_thesis": central_thesis,
        "sections": sections,
        "backbone": backbone,
        # P0-9: 文章層（中心命題の支持構造）と DSL 層。どちらも読み時射影で保存しない。
        "support_structure": _build_support_structure(index, reference_claims, lookups),
        "dsl": _build_dsl(index, lookups),
    }


def _build_coverage(
    index: _PaperIndex,
    section_nodes: dict[str, list[str]],
    bound_equation_ids: set[str],
    bound_claim_ids: set[str],
    reference_claims: dict,
    backbone: list[dict] | None = None,
) -> dict:
    unbound_sections = [
        {"section_id": section["section_id"], "title": section["title"]}
        for section in index.sections
        if not section_nodes.get(section["section_id"])
    ]

    unbound_equations: list[dict] = []
    for equation_id, record in index.equations.items():
        if equation_id in bound_equation_ids:
            continue
        unbound_equations.append({
            "equation_id": equation_id,
            "display_label": equation_display_label(record),
            "section_id": index.equation_section(equation_id),
            "_label": str(record.get("label") or ""),
        })
    unbound_equations.sort(key=lambda item: (
        index.section_sort_key(item["section_id"]),
        _label_sort_key(item["_label"]),
        item["equation_id"],
    ))
    for item in unbound_equations:
        item.pop("_label", None)

    unbound_figures: list[dict] = []
    for record in index.figures:
        if set(_id_list(record, "linked_claim_ids")) & bound_claim_ids:
            continue
        figure_id = str(record.get("figure_id") or "")
        row = index.figure_rows_by_key.get(normalize_figure_join_key(figure_id))
        unbound_figures.append({
            "figure_id": figure_id,
            "display_label": figure_display_label(
                figure_id,
                figure_label=_mapping(row).get("figure_label"),
                caption=record.get("caption"),
                kind="figure",
            ),
        })

    unbound_claims: list[dict] = []
    for agent_id, record in index.claim_objects.items():
        if agent_id in bound_claim_ids:
            continue
        if not record.get("is_atomic"):
            continue
        if str(record.get("support_status") or "") != UNBOUND_CLAIM_SUPPORT_STATUS:
            continue
        entry = _mapping(reference_claims.get(agent_id))
        text = str(entry.get("text") or record.get("text") or record.get("normalized_text") or "")
        unbound_claims.append({
            "agent_id": agent_id,
            "claim_id": str(entry.get("claim_id") or ""),
            "text": truncate_snippet(text, TEXT_SNIPPET_MAX),
            "section_id": index.claim_section(agent_id),
        })
    unbound_claims.sort(key=lambda item: (index.section_sort_key(item["section_id"]), item["agent_id"]))

    return {
        "unbound_sections": unbound_sections,
        "unbound_equations": unbound_equations,
        "unbound_figures": unbound_figures,
        "unbound_claims": unbound_claims,
        # P0-9: 骨格（論理ブロック）のうちノードが1つも掛かっていないもの。
        "unbound_backbone": _build_unbound_backbone(backbone or []),
    }
