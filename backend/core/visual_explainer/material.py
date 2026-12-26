"""論文の図解 — 素材表の組み立て（担当 B・非 LLM・決定論）。

設計: ``docs/features/paper_visual_explainer_design.md`` §5。

採用 run の成果と live 行から素材表を組む。成果の読み出しは
``persistence.document_run_artifacts(document_id, policy="adopted")`` だけを使い、自前 SQL で
``stage_outputs`` を読まない。主張は ``theory_claims_live``（基表を読まない — KO5）。

持ち手（AI に使わせる唯一の参照。表に無い持ち手は validator が捨てる — LU3 と同じ歯止め）:

- ``B…`` 骨格（目的・主結論・中心の問い・論理ブロック）— ``paper_skeleton``
- ``T…`` 中心の問い・中心命題・支持構造（区分名つき）— ``thesis_reconstruction``
- ``E…`` 式（LaTeX・印字番号・意味の要約・復元由来の印）— ``equation_semantics``
- ``Y…`` 記号（名前・意味）— ``symbol_registry``
- ``M…`` 式のまとまり（受け取る記号 → 定める記号）— 理論モジュールの読み時導出
- ``S…`` 節の見出しと本文の抜粋 — ``document_structure``
- ``C…`` 主張（本文・種別）— ``theory_claims_live``

素材表（``table``）は AI に見せる面で、内部 ID（``tex_b12`` / ``eq_…`` / ``claim_span_…``）を
入れない。検査用の索引（``handles`` / ``sections`` / ``equations`` / 連結テキスト）は validator・
verify だけが読み、プロンプトにも DTO にも出さない。

上限はコード定数（env で緩めない）。切り詰めたら ``coverage`` に事実を残す
（``src/episteme_graph/agents/coverage_report.py`` の形）。
"""

from __future__ import annotations

import logging
import re
from typing import Any, Iterable, Mapping

from core.display_projection import INTERNAL_ID_TOKEN_RE
from core.text_excerpt import excerpt as cut_excerpt
from core.text_excerpt import split_sentences
from core.text_hygiene import sanitize_source_text_for_prompt, scrub_internal_placeholders

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# 上限（コード定数）
# ---------------------------------------------------------------------------

MAX_SKELETON_BLOCKS = 12
MAX_THESIS_ITEMS = 24
MAX_EQUATIONS = 40
MAX_SYMBOLS = 40
MAX_MODULES = 10
MAX_SECTIONS = 16
MAX_CLAIMS = 40
#: 最初の見出しより前にある本文（要旨・見出しなしで始まる導入）を束ねる節。構造化の節ではないので ID は索引の中だけ（IK-1473）。
PREAMBLE_SECTION_ID = "_preamble"
PREAMBLE_SECTION_TITLE = "冒頭（最初の見出しより前の本文）"
#: 上の節に入れるブロックの種別（題・著者・参考文献・見出しは入れない。種別の無いブロックは本文とみなす）。
_PREAMBLE_BLOCK_TYPES = frozenset({
    "", "body_paragraph", "equation_block", "figure_caption", "table_caption", "list_item", "unknown",
})
#: プロンプトに載せる節本文の抜粋（節ごと）。検査用の全文は別に保持する。
SECTION_EXCERPT_MAX_CHARS = 1500
#: 全節の抜粋の合計。節の少ない論文（見出しの無い論文は節 1 つ）では、使わない分を長い節に回す（IK-1465）。
SECTION_EXCERPT_TOTAL_MAX_CHARS = MAX_SECTIONS * SECTION_EXCERPT_MAX_CHARS
#: 抜粋で文を飛ばした跡。またいだ引用は原文と一致しない（プロンプトで禁じる）。
EXCERPT_GAP = "…"
#: 節の書き出し・結びに割り当てる割合（残りは 数値を含む文 → 書き出しの続き の順に使う）。
_EXCERPT_LEAD_RATIO = 0.4
_EXCERPT_TAIL_RATIO = 0.15
#: 図に写せる数値を持つ文（小数・3 桁以上の数・冪・百分率）。年だけの文は数えない。
_NUMERIC_SENTENCE_RE = re.compile(r"\d\.\d|\d\s*\^|\d\s*\\?%|(?<!\d)(?!(?:1[89]|20)\d\d(?!\d))\d{3,}")
#: プロンプトに載せる式の LaTeX（検査用の全文は別に保持する）。
EQUATION_LATEX_MAX_CHARS = 700
TEXT_MAX_CHARS = 400
CLAIM_TEXT_MAX_CHARS = 300

DEFAULT_LANGUAGE = "ja"
LANGUAGES = ("ja", "en")

SKIPPED_NO_SOURCE_MATERIAL = "no_source_material"

HANDLE_PREFIXES: tuple[str, ...] = ("B", "T", "E", "Y", "M", "S", "C")
HANDLE_RE = re.compile(r"^[BTEYMSC][1-9][0-9]*$")

#: 主張の種別（粗い分類）。見積もりを結果として書かせないため（§2.3）に素材へ添える。
CLAIM_KIND_RESULT = "結果"
CLAIM_KIND_ESTIMATE = "見積もり"
CLAIM_KIND_ASSUMPTION = "仮定"
CLAIM_KIND_DEFINITION = "定義"
CLAIM_KIND_OTHER = "その他"

_RESULT_TYPES = frozenset({"result", "main_result", "derivation_result", "conclusion", "result_claim"})
_ASSUMPTION_TYPES = frozenset({"assumption", "approximation", "limitation", "uncertainty", "setup"})
_DEFINITION_TYPES = frozenset({
    "definition", "observable_definition", "equation_definition", "definition_claim",
})
#: 見積もり・予測を示す語（主張の本文に現れたら「見積もり」に寄せる）。分野に依らない語だけ。
_ESTIMATE_RE = re.compile(
    r"\b(?:forecast|forecasts|future|expected|expect|prospect|projected|will be able|could|would)\b"
    r"|見積|予測|見込",
    re.IGNORECASE,
)
#: 主張の階層のうち、図の素材に向かないもの（先行研究・背景・メタ）は後回しにする。
_CLAIM_TIER_ORDER = {"paper_core": 0, "paper_supporting": 1, "background": 2, "prior_work": 3, "meta": 4}

_THESIS_SECTION_ORDER = (
    "derivation_core",
    "direct_supports",
    "assumptions",
    "uncertainty_sources",
    "diagnostic_consequences",
    "correction_sources",
    "future_requirements",
)

_WS_RE = re.compile(r"\s+")


# ---------------------------------------------------------------------------
# 小道具
# ---------------------------------------------------------------------------


def normalize_ws(text: Any) -> str:
    """空白の畳み込み（逐語照合の正規化。語形・記号・大文字小文字は触らない）。"""
    return _WS_RE.sub(" ", str(text or "")).strip()


def _clean(value: Any, limit: int = TEXT_MAX_CHARS) -> str:
    """プロンプトに載せる文字列（制御文字・内部参照・内部 ID を除く）。

    上限を超えるときは文・語の境目で切って「…」を付ける（``$…$`` の途中では切らない — IK-1465）。
    """
    if value is None:
        return ""
    text = sanitize_source_text_for_prompt(str(value))
    text = scrub_internal_placeholders(text)
    text = INTERNAL_ID_TOKEN_RE.sub("", text)
    # 内部 ID を除いた跡の「[] 」や連続空白を詰める。
    text = re.sub(r"\[\s*\]", "", text)
    text = normalize_ws(text)
    if len(text) <= limit:
        return text
    # 上限より長い数式で始まる文は、数式を保って切れる位置が無い。そのときだけ数式の中の語の境目で切る。
    return cut_excerpt(text, limit - 1, keep_dollar_math=True) or cut_excerpt(text, limit - 1)


def _excerpt_budgets(lengths: list[int]) -> list[int]:
    """節ごとの抜粋の上限。各節に :data:`SECTION_EXCERPT_MAX_CHARS` を保証し、余りを長い節へ等分に回す。"""
    budgets = [SECTION_EXCERPT_MAX_CHARS] * len(lengths)
    spare = SECTION_EXCERPT_TOTAL_MAX_CHARS - sum(min(n, SECTION_EXCERPT_MAX_CHARS) for n in lengths)
    hungry = [i for i, n in enumerate(lengths) if n > SECTION_EXCERPT_MAX_CHARS]
    while spare > 0 and hungry:
        share = spare // len(hungry)
        if share <= 0:
            break
        for i in list(hungry):
            extra = min(share, lengths[i] - budgets[i])
            budgets[i] += extra
            spare -= extra
            if budgets[i] >= lengths[i]:
                hungry.remove(i)
    return budgets


def _excerpt_sentences(blocks: Iterable[str]) -> list[str]:
    """節のブロックを文に分ける（``$…$`` の途中では分けない）。"""
    out: list[str] = []
    for block in blocks:
        pending = ""
        for sentence in split_sentences(_clean(block, 10**6)):
            pending = f"{pending} {sentence}" if pending else sentence
            if pending.count("$") % 2 == 0:
                out.append(pending)
                pending = ""
        if pending:
            out.append(pending)
    return out


def _section_excerpt(blocks: Iterable[str], limit: int) -> tuple[str, bool]:
    """節の本文の抜粋（文の単位・原文の順）。戻り値は（抜粋, 省いた文があるか）。

    先頭から字数で切ると、文が途中で終わり、後ろにある結果の数値が 1 つも素材に載らない（IK-1465）。
    書き出し → 結び → 数値を含む文（節の全体から均等に）→ 書き出しの続き の順に、上限まで文を選ぶ。
    """
    sentences = _excerpt_sentences(blocks)
    whole = " ".join(sentences)
    if len(whole) <= limit:
        return whole, False
    # 1 文の費用は、飛ばした跡の分まで先に見込む（続きの文なら余る）。
    cost = [len(s) + len(EXCERPT_GAP) + 2 for s in sentences]
    usable = limit - len(EXCERPT_GAP) - 1
    chosen: set[int] = set()
    used = 0

    def take(indexes: Iterable[int], budget: float, *, contiguous: bool) -> None:
        """``budget`` 字までを足す。``contiguous`` は入らない文に出会ったら止める。"""
        nonlocal used
        ceiling = min(usable, used + budget)
        for i in indexes:
            if i in chosen:
                continue
            if used + cost[i] > ceiling:
                if contiguous:
                    break
                continue
            chosen.add(i)
            used += cost[i]

    order = range(len(sentences))
    take(order, usable * _EXCERPT_LEAD_RATIO, contiguous=True)
    take(reversed(order), usable * _EXCERPT_TAIL_RATIO, contiguous=True)
    numeric = [i for i in order if i not in chosen and _NUMERIC_SENTENCE_RE.search(sentences[i])]
    room = max(1, usable - used)
    stride = max(1, -(-sum(cost[i] for i in numeric) // room))
    for offset in range(stride):
        take(numeric[offset::stride], usable, contiguous=False)
    take(order, usable, contiguous=True)
    if not chosen:
        # 1 文だけで上限を超える（文の区切りの無い本文）。語の境目で切る。
        return cut_excerpt(whole, limit, keep_dollar_math=True), True
    parts: list[str] = []
    previous = -1
    for i in sorted(chosen):
        if i != previous + 1:
            parts.append(EXCERPT_GAP)
        parts.append(sentences[i])
        previous = i
    if previous != len(sentences) - 1:
        parts.append(EXCERPT_GAP)
    return " ".join(parts), True


def _raw(value: Any) -> str:
    """検査用の原文（制御文字だけ除く。内部 ID も残す — 照合は原文に対して行う）。"""
    if value is None:
        return ""
    return sanitize_source_text_for_prompt(str(value))


def _dicts(value: Any) -> list[dict]:
    return [v for v in value if isinstance(v, dict)] if isinstance(value, list) else []


def _strs(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(v).strip() for v in value if isinstance(v, (str, int)) and str(v).strip()]


def _mapping(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _is_preamble_block(block: Mapping[str, Any]) -> bool:
    """節に属さないブロックのうち、本文として素材に載せるもの（表紙・後付けの印の付いたものは除く）。"""
    raw = _mapping(block.get("raw"))
    if raw.get("front_matter") or raw.get("back_matter"):
        return False
    return str(block.get("block_type") or "") in _PREAMBLE_BLOCK_TYPES


def _coverage(population: int, processed: int, *, unit: str, reason: str) -> dict:
    try:
        from episteme_graph.agents.coverage_report import build_coverage_report
    except Exception:  # pragma: no cover - src/ が無い環境では同じ形を自前で組む
        pop = max(int(population), 0)
        done = min(max(int(processed), 0), pop)
        return {
            "population": pop,
            "processed": done,
            "truncated": pop - done,
            "reasons": [reason] if pop - done else [],
            "unit": unit,
        }
    return build_coverage_report(
        population=population, processed=processed, reasons=[reason], unit=unit
    )


def is_reconstructed_equation(record: Any) -> bool:
    """式が復元由来か（``must_not_treat_as_source_extracted`` 系の印・SB10 と同じ判定）。"""
    rec = _mapping(record)
    if rec.get("reconstructed") is True:
        return True
    policy = _mapping(rec.get("confidence_policy"))
    if policy.get("must_not_treat_as_source_extracted"):
        return True
    extraction = _mapping(rec.get("source_extraction"))
    reconstruction = _mapping(rec.get("reconstruction"))
    if not str(extraction.get("latex") or "").strip() and str(reconstruction.get("latex") or "").strip():
        return True
    return False


def equation_latex(record: Any) -> str:
    """式の LaTeX（原文抽出 → 無ければ復元）。"""
    rec = _mapping(record)
    extraction = _mapping(rec.get("source_extraction"))
    latex = str(extraction.get("latex") or "").strip()
    if latex:
        return latex
    reconstruction = _mapping(rec.get("reconstruction"))
    return str(reconstruction.get("latex") or rec.get("latex") or "").strip()


def _printed_label(record: Any) -> str:
    """式の印字番号（無ければ ""）。判定の正本は ``theory_modules.schema.has_printed_label``。"""
    try:
        from core.theory_modules.schema import has_printed_label
    except Exception:  # pragma: no cover
        return ""
    rec = _mapping(record)
    if not has_printed_label(rec):
        return ""
    return str(rec.get("label") or "").strip().strip("()").strip()


def classify_claim_kind(claim_type: Any, text: Any = "") -> str:
    """主張の粗い種別（結果・見積もり・仮定・定義・その他）。"""
    ctype = str(claim_type or "").strip()
    if ctype in _ASSUMPTION_TYPES:
        return CLAIM_KIND_ASSUMPTION
    if ctype in _DEFINITION_TYPES:
        return CLAIM_KIND_DEFINITION
    if _ESTIMATE_RE.search(str(text or "")):
        return CLAIM_KIND_ESTIMATE
    if ctype in _RESULT_TYPES:
        return CLAIM_KIND_RESULT
    return CLAIM_KIND_OTHER


# ---------------------------------------------------------------------------
# 本体（純関数）
# ---------------------------------------------------------------------------


def build_material_from_parts(
    *,
    document_id: str,
    artifacts: Mapping[str, Any] | None,
    claims: Iterable[Mapping[str, Any]] | None = None,
    modules: Iterable[Mapping[str, Any]] | None = None,
    language: str | None = None,
    source_fingerprint: str = "",
) -> dict:
    """素材表を組む（純関数・入力を mutate しない）。

    ``modules`` は理論モジュール DTO の ``modules``（読み時導出済み）。導出できないときは空。
    戻り値のキーはモジュール docstring と :func:`build_material` を参照。
    """
    arts = _mapping(artifacts)
    lang = str(language or "").strip().lower()
    if lang not in LANGUAGES:
        lang = DEFAULT_LANGUAGE

    structure = _mapping(arts.get("document_structure"))
    sections_raw = sorted(
        _dicts(structure.get("sections")),
        key=lambda s: (s.get("order") if isinstance(s.get("order"), int) else 10**6),
    )
    blocks = sorted(
        _dicts(structure.get("blocks")),
        key=lambda b: (b.get("order") if isinstance(b.get("order"), int) else 10**6),
    )
    block_section: dict[str, str] = {}
    section_full: dict[str, list[str]] = {}
    #: 抜粋に使うブロック（表紙・後付けを除く。検査用の全文 ``section_full`` には残す）。
    section_body: dict[str, list[str]] = {}
    before_first_section = True
    for block in blocks:
        bid = str(block.get("block_id") or "")
        sid = str(block.get("section_id") or "")
        if sid:
            before_first_section = False
        elif before_first_section and _is_preamble_block(block):
            sid = PREAMBLE_SECTION_ID
        if bid and sid:
            block_section[bid] = sid
        text = _raw(block.get("text"))
        if sid and text.strip():
            section_full.setdefault(sid, []).append(text)
            raw_meta = _mapping(block.get("raw"))
            if not (raw_meta.get("front_matter") or raw_meta.get("back_matter")):
                section_body.setdefault(sid, []).append(text)

    sections: dict[str, dict] = {}
    if PREAMBLE_SECTION_ID in section_full:
        sections[PREAMBLE_SECTION_ID] = {
            "title": PREAMBLE_SECTION_TITLE,
            "full_text": "\n".join(section_full[PREAMBLE_SECTION_ID]),
        }
    for section in sections_raw:
        sid = str(section.get("section_id") or "")
        if not sid:
            continue
        sections[sid] = {
            "title": _clean(section.get("title"), 160),
            "full_text": "\n".join(section_full.get(sid, [])),
        }

    # --- 式 ---------------------------------------------------------------
    eq_payload = _mapping(arts.get("equation_semantics"))
    eq_records = _dicts(eq_payload.get("equations")) or _dicts(eq_payload.get("records"))
    equations: dict[str, dict] = {}
    for rec in eq_records:
        eid = str(rec.get("equation_id") or "")
        if not eid or eid in equations:
            continue
        location = _mapping(_mapping(rec.get("source_extraction")).get("source_location"))
        sid = str(location.get("section_id") or "") or block_section.get(str(location.get("block_id") or ""), "")
        equations[eid] = {
            "latex": equation_latex(rec),
            "label": _printed_label(rec),
            "reconstructed": is_reconstructed_equation(rec),
            "section_id": sid,
            "record": rec,
        }

    handles: dict[str, dict] = {}
    table: dict[str, list[dict]] = {p: [] for p in HANDLE_PREFIXES}
    coverage: dict[str, dict] = {}
    eq_handle: dict[str, str] = {}

    def _register(prefix: str, prompt_item: dict, *, section_ids: Iterable[str] = (), equation_ids: Iterable[str] = (), kind: str) -> str:
        handle = f"{prefix}{len(table[prefix]) + 1}"
        item = {"handle": handle, **prompt_item}
        table[prefix].append(item)
        handles[handle] = {
            "kind": kind,
            "section_ids": [s for s in dict.fromkeys(section_ids) if s in sections],
            "equation_ids": [e for e in dict.fromkeys(equation_ids) if e in equations],
        }
        return handle

    def _sections_of_blocks(block_ids: Iterable[str]) -> list[str]:
        return [block_section[b] for b in block_ids if b in block_section]

    # 式（E）は他の持ち手から参照されるので先に振る。素材に載せる順は論文の出現順。
    # 上限を超えるときは原文抽出の式を先に残す（復元由来は数値・式の根拠にならない — V4）。
    eq_items = list(equations.items())
    kept = sorted(eq_items, key=lambda kv: 1 if kv[1]["reconstructed"] else 0)[:MAX_EQUATIONS]
    kept_ids = {eid for eid, _ in kept}
    for eid, eq in [(e, q) for e, q in eq_items if e in kept_ids]:
        rec = eq["record"]
        semantics = _mapping(rec.get("semantics"))
        section_title = sections.get(eq["section_id"], {}).get("title", "")
        prompt_item = {
            "label": f"式 ({eq['label']})" if eq["label"] else "",
            "latex": eq["latex"][:EQUATION_LATEX_MAX_CHARS],
            "summary": _clean(semantics.get("summary"), 300),
            "section": section_title,
            "reconstructed": bool(eq["reconstructed"]),
        }
        eq_handle[eid] = _register("E", prompt_item, section_ids=[eq["section_id"]], equation_ids=[eid], kind="equation")
    coverage["equations"] = _coverage(len(eq_items), min(len(eq_items), MAX_EQUATIONS), unit="equation", reason="max_equations")

    # --- 骨格（B）---------------------------------------------------------
    skeleton = _mapping(arts.get("paper_skeleton"))
    for key, kind_label in (("paper_goal", "目的"), ("headline_claim", "主結論")):
        entry = _mapping(skeleton.get(key))
        text = _clean(entry.get("text"))
        if text:
            _register(
                "B",
                {"kind": kind_label, "text": text},
                section_ids=_sections_of_blocks(_strs(entry.get("evidence_block_ids"))),
                kind="skeleton",
            )
    question = _clean(skeleton.get("central_question") if isinstance(skeleton.get("central_question"), str) else _mapping(skeleton.get("central_question")).get("text"))
    if question:
        _register("B", {"kind": "中心の問い", "text": question}, kind="skeleton")
    logical = _dicts(skeleton.get("logical_blocks"))
    for block in logical[:MAX_SKELETON_BLOCKS]:
        label = _clean(block.get("label"), 120)
        summary = _clean(block.get("summary"))
        if not (label or summary):
            continue
        _register(
            "B",
            {"kind": "論理ブロック", "label": label, "text": summary},
            section_ids=list(_strs(block.get("section_ids")))
            + _sections_of_blocks(_strs(block.get("evidence_block_ids"))),
            kind="skeleton",
        )
    coverage["skeleton_blocks"] = _coverage(len(logical), min(len(logical), MAX_SKELETON_BLOCKS), unit="logical_block", reason="max_skeleton_blocks")
    has_skeleton = bool(table["B"])

    # --- 中心命題と支持構造（T）------------------------------------------
    thesis = _mapping(arts.get("thesis_reconstruction"))
    try:
        from core.label_vocab import SUPPORT_SECTION_LABELS
    except Exception:  # pragma: no cover
        SUPPORT_SECTION_LABELS = {}
    t_question = _clean(thesis.get("central_question") if isinstance(thesis.get("central_question"), str) else _mapping(thesis.get("central_question")).get("text"))
    if t_question:
        _register("T", {"part": "中心の問い", "text": t_question}, kind="thesis")
    central = _mapping(thesis.get("central_thesis"))
    if _clean(central.get("text")):
        _register(
            "T",
            {
                "part": "中心命題",
                "text": _clean(central.get("text")),
                "equations": [eq_handle[e] for e in _strs(central.get("equation_ids")) if e in eq_handle],
            },
            section_ids=_sections_of_blocks(_strs(central.get("evidence_block_ids"))),
            equation_ids=_strs(central.get("equation_ids")),
            kind="thesis",
        )
    has_thesis = bool(table["T"])
    support = _mapping(thesis.get("support_structure"))
    support_items: list[tuple[str, dict]] = []
    section_keys = [k for k in _THESIS_SECTION_ORDER if k in support] + sorted(
        k for k in support if k not in _THESIS_SECTION_ORDER
    )
    for key in section_keys:
        for item in _dicts(support.get(key)):
            support_items.append((key, item))
    for key, item in support_items[:MAX_THESIS_ITEMS]:
        text = _clean(item.get("text"))
        if not text:
            continue
        _register(
            "T",
            {
                "part": SUPPORT_SECTION_LABELS.get(key, "支持構造"),
                "text": text,
                "equations": [eq_handle[e] for e in _strs(item.get("equation_ids")) if e in eq_handle],
            },
            section_ids=_sections_of_blocks(_strs(item.get("evidence_block_ids"))),
            equation_ids=_strs(item.get("equation_ids")),
            kind="thesis",
        )
    coverage["thesis_items"] = _coverage(len(support_items), min(len(support_items), MAX_THESIS_ITEMS), unit="support_item", reason="max_thesis_items")

    # --- 記号（Y）---------------------------------------------------------
    symbol_records = _dicts(_mapping(arts.get("symbol_registry")).get("records"))
    # 定義のある記号を先に（使われるだけの記号は図の素材として弱い）。
    symbol_records = sorted(
        symbol_records,
        key=lambda r: (0 if str(r.get("definition_status") or "") == "defined" else 1),
    )
    usable_symbols = [
        r for r in symbol_records
        if str(r.get("canonical_symbol") or "").strip() and not INTERNAL_ID_TOKEN_RE.search(str(r.get("canonical_symbol")))
    ]
    for rec in usable_symbols[:MAX_SYMBOLS]:
        defining = _strs(rec.get("defining_equation_ids"))
        meaning = ""
        for text in _strs(rec.get("definition_evidence_texts")):
            meaning = _clean(text, 200)
            if meaning:
                break
        _register(
            "Y",
            {
                "symbol": str(rec.get("canonical_symbol")).strip()[:80],
                "meaning": meaning,
                "defined_in": [eq_handle[e] for e in defining if e in eq_handle],
            },
            equation_ids=defining,
            section_ids=[equations[e]["section_id"] for e in defining if e in equations],
            kind="symbol",
        )
    coverage["symbols"] = _coverage(len(usable_symbols), min(len(usable_symbols), MAX_SYMBOLS), unit="symbol", reason="max_symbols")

    # --- 式のまとまり（M）--------------------------------------------------
    module_list = [m for m in (modules or []) if isinstance(m, Mapping)]
    outer = [m for m in module_list if str(m.get("level") or "outer") == "outer"] or module_list
    for module in outer[:MAX_MODULES]:
        eq_ids: list[str] = []
        for key in ("member_equations", "inputs", "outputs", "to_sink"):
            for item in module.get(key) or []:
                if isinstance(item, Mapping) and str(item.get("equation_id") or "") in equations:
                    eq_ids.append(str(item.get("equation_id")))
        eq_ids = list(dict.fromkeys(eq_ids))
        _register(
            "M",
            {
                "label": _clean(module.get("label"), 160),
                "subtitle": _clean(module.get("subtitle"), 160),
                "receives": [str(s)[:60] for s in (module.get("input_symbols") or []) if isinstance(s, str)],
                "defines": [str(s)[:60] for s in (module.get("output_symbols") or []) if isinstance(s, str)],
                "equations": [eq_handle[e] for e in eq_ids if e in eq_handle],
            },
            equation_ids=eq_ids,
            section_ids=[equations[e]["section_id"] for e in eq_ids],
            kind="module",
        )
    coverage["modules"] = _coverage(len(outer), min(len(outer), MAX_MODULES), unit="module", reason="max_modules")

    # --- 節（S）-----------------------------------------------------------
    section_ids = [sid for sid in sections if sections[sid]["full_text"].strip() or sections[sid]["title"]]
    section_handle: dict[str, str] = {}
    shown_sections = section_ids[:MAX_SECTIONS]
    bodies = [section_body.get(sid) or section_full.get(sid, []) for sid in shown_sections]
    budgets = _excerpt_budgets([sum(len(t) + 1 for t in body) for body in bodies])
    for sid, body, budget in zip(shown_sections, bodies, budgets):
        section = sections[sid]
        excerpt, excerpt_cut = _section_excerpt(body, budget)
        section_handle[sid] = _register(
            "S",
            {
                "title": section["title"],
                "excerpt": excerpt,
                "excerpt_truncated": excerpt_cut,
                "equations": [eq_handle[e] for e, eq in equations.items() if eq["section_id"] == sid and e in eq_handle],
            },
            section_ids=[sid],
            # 節の中の式は節の本文（式のブロックを含む）として照合に効く。式を名指しした出所
            # （復元の印・印字番号）には数えない — 節を挙げただけで「復元由来の式に拠る」にしない。
            equation_ids=[],
            kind="section",
        )
    coverage["sections"] = _coverage(len(section_ids), min(len(section_ids), MAX_SECTIONS), unit="section", reason="max_sections")

    # --- 主張（C）---------------------------------------------------------
    claim_rows = [dict(c) for c in (claims or []) if isinstance(c, Mapping)]
    # 式から機械的に組んだ文は本文の主張ではないので素材にしない。
    paper_claims = [c for c in claim_rows if str(c.get("origin") or "") != "equation_synthesis" and str(c.get("text") or "").strip()]
    paper_claims = sorted(
        paper_claims,
        key=lambda c: _CLAIM_TIER_ORDER.get(str(c.get("claim_tier") or ""), 1),
    )
    for claim in paper_claims[:MAX_CLAIMS]:
        bid = str(claim.get("block_id") or "")
        sid = block_section.get(bid, "")
        _register(
            "C",
            {
                "kind": classify_claim_kind(claim.get("claim_type"), claim.get("text")),
                "text": _clean(claim.get("text"), CLAIM_TEXT_MAX_CHARS),
                "section": sections.get(sid, {}).get("title", ""),
            },
            section_ids=[sid] if sid else [],
            kind="claim",
        )
    coverage["claims"] = _coverage(len(paper_claims), min(len(paper_claims), MAX_CLAIMS), unit="claim", reason="max_claims")

    # --- 検査用の連結 -------------------------------------------------------
    equation_latex_text = "\n".join(eq["latex"] for eq in equations.values() if eq["latex"])
    section_text = "\n".join(s["full_text"] for s in sections.values() if s["full_text"])
    claim_evidence = "\n".join(
        _raw(c.get("evidence_text")) for c in claim_rows if str(c.get("evidence_text") or "").strip()
    )
    # 逐語引用・かぎ括弧の照合先（原文由来だけ。骨格・中心命題は AI の要約なので入れない — §2.3）。
    original_text = "\n".join(t for t in (section_text, equation_latex_text, claim_evidence) if t)

    has_material = has_skeleton or has_thesis
    all_reconstructed = bool(equations) and all(eq["reconstructed"] for eq in equations.values())

    # 索引の式は record を持ち回らない（検査に要る項目だけ）。
    equations_index = {
        eid: {k: v for k, v in eq.items() if k != "record"} for eid, eq in equations.items()
    }
    for eid, h in eq_handle.items():
        equations_index[eid]["handle"] = h

    return {
        "document_id": str(document_id or ""),
        "language": lang,
        "source_fingerprint": str(source_fingerprint or ""),
        "has_material": has_material,
        "skipped_reason": None if has_material else SKIPPED_NO_SOURCE_MATERIAL,
        "all_equations_reconstructed": all_reconstructed,
        "table": {p: items for p, items in table.items() if items},
        "handles": handles,
        "sections": sections,
        "equations": equations_index,
        "equation_latex_text": equation_latex_text,
        "section_text": section_text,
        "original_text": original_text,
        "coverage": coverage,
    }


def prompt_table(material: Mapping[str, Any]) -> dict:
    """プロンプトに載せる素材表（持ち手つき・内部 ID なし）。"""
    return dict(_mapping(material).get("table") or {})


# ---------------------------------------------------------------------------
# DB を読む入口
# ---------------------------------------------------------------------------


def _load_claims(session: Any, document_id: str) -> list[dict]:
    from sqlalchemy import text as sa_text

    rows = session.execute(
        sa_text(
            """
            SELECT claim_type, claim_tier, origin, text, evidence_text,
                   source_scope->>'block_id' AS block_id
            FROM theory_claims_live
            WHERE document_id = CAST(:document_id AS uuid)
            ORDER BY created_at, id
            """
        ),
        {"document_id": str(document_id)},
    ).fetchall()
    out: list[dict] = []
    for row in rows:
        mapping = getattr(row, "_mapping", None)
        out.append(dict(mapping) if mapping is not None else dict(zip(
            ("claim_type", "claim_tier", "origin", "text", "evidence_text", "block_id"), row
        )))
    return out


def _load_language(session: Any, document_id: str) -> str:
    """採用 run の ``options.language``（無ければ ja）。run の選択は成果の読み出しと同じ正本。"""
    from sqlalchemy import text as sa_text

    from core.document_pipeline.persistence import resolve_artifact_runs

    resolved = resolve_artifact_runs(session, [str(document_id)], policy="adopted", stages=())
    run_id = str(_mapping(resolved.get(str(document_id))).get("run_id") or "")
    if not run_id:
        return DEFAULT_LANGUAGE
    row = session.execute(
        sa_text("SELECT options FROM document_analysis_runs WHERE id = CAST(:run_id AS uuid)"),
        {"run_id": run_id},
    ).fetchone()
    options = row[0] if row else None
    if isinstance(options, str):
        import json

        try:
            options = json.loads(options)
        except ValueError:
            options = {}
    return str(_mapping(options).get("language") or DEFAULT_LANGUAGE)


def _load_modules(document_id: str, artifacts: Mapping[str, Any]) -> list[dict]:
    from core.document_pipeline.persistence import equation_stable_key_map, load_stored_component_graph_json
    from core.theory_modules.builder import build_theory_modules

    graph = load_stored_component_graph_json(document_id) or {}
    keys = equation_stable_key_map(document_id, artifacts.get("equation_semantics"))
    dto = build_theory_modules(
        document_id=document_id, artifacts=dict(artifacts), graph_json=graph, equation_stable_keys=keys
    )
    if not isinstance(dto, dict) or not dto.get("available"):
        return []
    return [m for m in dto.get("modules") or [] if isinstance(m, dict)]


def build_material(session: Any, document_id: str, *, artifacts: Mapping[str, Any] | None = None) -> dict:
    """素材表を返す（非 LLM・決定論）。

    ``artifacts`` を渡すとその解析結果を使う（解析パイプラインの末尾のステージが、まだ採用されていない
    実行中の run の結果を渡す）。省略時は採用 run の結果を読む。

    骨格も中心命題も無ければ ``has_material=False`` / ``skipped_reason="no_source_material"``
    （呼び出し側は AI を呼ばない）。理論モジュールの導出・主張の読み出しが失敗しても、その素材
    だけが空になる。
    """
    from core.discuss.authoring import compute_source_fingerprint
    from core.document_pipeline.persistence import document_run_artifacts

    doc_id = str(document_id or "")
    if artifacts is None:
        artifacts = document_run_artifacts(doc_id, policy="adopted", session=session) or {}
    try:
        language = _load_language(session, doc_id)
    except Exception:  # noqa: BLE001 — 言語が読めなければ既定（ja）
        logger.debug("visual_explainer material: language unavailable for %s", doc_id, exc_info=True)
        _rollback(session)
        language = DEFAULT_LANGUAGE
    try:
        claims = _load_claims(session, doc_id)
    except Exception:  # noqa: BLE001 — 主張だけ空にする
        logger.debug("visual_explainer material: claims unavailable for %s", doc_id, exc_info=True)
        _rollback(session)
        claims = []
    try:
        modules = _load_modules(doc_id, artifacts)
    except Exception:  # noqa: BLE001 — 式のまとまりだけ空にする
        logger.debug("visual_explainer material: theory modules unavailable for %s", doc_id, exc_info=True)
        modules = []
    return build_material_from_parts(
        document_id=doc_id,
        artifacts=artifacts,
        claims=claims,
        modules=modules,
        language=language,
        source_fingerprint=compute_source_fingerprint(artifacts),
    )


def _rollback(session: Any) -> None:
    try:
        session.rollback()
    except Exception:  # noqa: BLE001
        pass


__all__ = [
    "CLAIM_KIND_ASSUMPTION",
    "CLAIM_KIND_DEFINITION",
    "CLAIM_KIND_ESTIMATE",
    "CLAIM_KIND_OTHER",
    "CLAIM_KIND_RESULT",
    "HANDLE_RE",
    "SKIPPED_NO_SOURCE_MATERIAL",
    "build_material",
    "build_material_from_parts",
    "classify_claim_kind",
    "equation_latex",
    "is_reconstructed_equation",
    "normalize_ws",
    "prompt_table",
]
