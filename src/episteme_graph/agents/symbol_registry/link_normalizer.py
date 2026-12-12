"""EquationLinkNormalizer (issue #432).

Inter-equation links (``input_equation_ids`` / ``output_equation_ids``) in the
equation registry must be *derived from structural cues*, never copied verbatim
from paper-specific LLM guesses. This deterministic, domain-agnostic normalizer
rebuilds the link graph from three structural signals and records, for every
resolved link, the provenance kind(s) that justify it:

  - ``derivation_step``   — an upstream-declared input/output link that still
                            resolves to a real registry equation is preserved.
  - ``shared_symbol``     — equation D *defines* a symbol that equation U *uses*
                            (read from the document SymbolRegistry), so D → U.
  - ``textual_reference`` — equation U's text references equation R's label
                            (e.g. "Eq. (3)"), so R → U.

Dangling links (ids that do not resolve to a registry equation) and self-loops
are dropped. Every result/relation equation that ends up with no input link is
given an explicit ``link_status`` justification derived purely from structural
signals (``axiomatic`` when it introduces symbols with no resolvable upstream,
``external_reference`` when its text cites an external source, otherwise
``unresolved``). No field- or paper-specific vocabulary is used.

2026-12-05 改訂（実論文 27 本の点検で、手順の入力に無関係な式が付く欠陥が
ほぼ全論文に出たことへの是正）。``shared_symbol`` は「記号の字面が同じ」だけで
結んでいたため、別物の同名記号・共通の定義の束・下流の式が入力に付いていた。
構造の手掛かりだけで次のように絞る（分野の語は使わない）:

1. **文書の順**: 定義する式は使う式より文書の順で前にあるもの、または同じ
   ブロック（同じ段落・式のまとまり — 「…, where X = …」）にあるものだけ。順は
   ``source_location.block_id`` の番号（文書内で同じ形の番号を持つ式が過半の
   ときだけ使う）と、同じブロック内では候補の ``span_start`` で決める。順が
   取れない式は ``shared_symbol`` で結ばない。
2. **直前の定義 1 つ**: 同じ記号を定義する式が複数あるときは、使う式から見て
   直前の定義だけを採る（再定義・別物の同名記号）。
3. **値の設定は定義に使わない**: 右辺が数値（の並び）だけの式（``x = 5``）は、
   同じ字面の一般の記号の定義として結ばない。
4. **共有の基礎**: 1〜3 のあとで ``SHARED_FOUNDATION_MIN_CONSUMERS`` 本以上の式に
   入力として付く定義は、その式にほかの入力があるときは導出の入力にしない
   （基礎しか上流に無い式では唯一の入力なので残す）。外した事実は捨てずに
   ``semantics.withheld_input_links`` に理由 ``shared_foundation`` で残す。

上流の宣言（``derivation_step``）は変えないが、宣言どうしが互いを入力にする
2 本の循環は 1 本を落とす（記号の定義の向きと合う方、決まらなければ文書の順で
前 → 後の方を残す）。落とした宣言は ``withheld_input_links`` に理由
``declared_cycle`` で残し、もう一度掛けても同じ結果になるよう次回の入力に戻す。

**冪等**: すでに正規化された式（``link_status`` か ``link_provenance`` を持つ）は、
出所に ``derivation_step`` を持つ入力だけを上流の宣言として扱う。
``shared_symbol`` / ``textual_reference`` だけの入力は捨てて計算し直す。
正規化された式の ``output_equation_ids`` は相手側の入力から作られた写しなので、
宣言としては読まない。``link_provenance`` も ``link_status`` も無い古い成果は
従来どおり入力・出力の両方を宣言として扱う。
"""
from __future__ import annotations

import re

from episteme_graph.agents.equation_semantics.schema import (
    ALLOWED_NO_INPUT_LINK_STATUSES,
    EquationSemanticsResult,
)
from .builder import normalize_symbol

# Domain-neutral reference patterns. They capture an *equation number* token
# (numeric / appendix style) that follows an equation-reference cue word or a
# bare parenthesised number. A captured token is only accepted as a link when it
# maps to a *different* registry equation, which keeps false positives low.
_EQ_REFERENCE_RE = re.compile(
    r"(?:eq(?:s|n|ns)?\.?|equations?|relation)\s*\(?\s*"
    r"([A-Za-z]?\.?\d+(?:\.\d+)*[A-Za-z]?)\s*\)?",
    re.IGNORECASE,
)
_PAREN_NUMBER_RE = re.compile(r"\(\s*([A-Za-z]?\d+(?:\.\d+)*[A-Za-z]?)\s*\)")

# External citation cues (domain-neutral): bracketed numeric citations or
# reference/citation words. Used only to justify a no-input equation.
_EXTERNAL_CITATION_RE = re.compile(
    r"\[\s*\d+(?:\s*[,–\-]\s*\d+)*\s*\]|\bref\.?\b|\breference|\bcit|\bet al",
    re.IGNORECASE,
)

# block_id の形: 英字の接頭辞（``_`` 区切り可）＋ ``_`` 区切りの番号列
# （例: ``tex_b30`` → (30,) / ``blk_003_0012`` → (3, 12)）。uuid のように
# 番号の列にならないものは順の手掛かりにしない。
_BLOCK_ORDER_RE = re.compile(r"^([A-Za-z]+(?:_[A-Za-z]+)*_?)(\d+(?:_\d+)*)$")

#: 共有の基礎とみなす「その定義が shared_symbol で入力に付く式の数」の下限。
#: 理論モジュール層の ``SHARED_FOUNDATION_MIN_CONSUMERS``（4。消費する step の数・
#: 入次数を問わない）と同じ考え方で、同じ値にそろえる。A層は backend を import
#: しないので値を写して持つ（一致は backend のテストではなく本ファイルの記述で示す）。
#: 数えるのは文書の順と直前の定義で絞ったあとの shared_symbol の候補だけ。
SHARED_FOUNDATION_MIN_CONSUMERS = 4

#: 文書の順を使う条件: 順の取れる式が文書の式の過半であること。
_ORDER_MIN_COVERAGE = 0.5

WITHHELD_SHARED_FOUNDATION = "shared_foundation"
WITHHELD_DECLARED_CYCLE = "declared_cycle"
WITHHELD_REASONS = (WITHHELD_SHARED_FOUNDATION, WITHHELD_DECLARED_CYCLE)


def _norm_label(label: str | None) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "", str(label or "")).lower()


# 値の設定（右辺が数値・数値の並び・単位だけの式。``x = 5`` / ``y = \\{0.1, 0.3\\}`` /
# ``z = 0.99 \\pm 0.01``）を見分けるための除去と判定。書式だけで決め、分野の語は使わない。
_VALUE_NOISE_RE = re.compile(
    r"\\(?:mathrm|rm|text|textrm|mathit|operatorname)\s*\{[^{}]*\}"
    r"|\\(?:,|;|:|!|quad|qquad|left|right|pm|mp|times|cdot|sim|approx|simeq|"
    r"lesssim|gtrsim|leq|geq|le|ge|ldots|cdots|dots|%)"
    r"|[\s~{}$]|\\\{|\\\}"
)
_VALUE_BODY_RE = re.compile(r"^[0-9.,;:+\-−^_()\[\]<>=/*%]*$")
_VALUE_OPERATOR_RE = re.compile(
    r"[+\-−*/<>]|\\(?:frac|dfrac|tfrac|int|sum|prod|partial|nabla|sqrt|exp|log|ln)(?![A-Za-z])"
)


def _is_value_setting(record) -> bool:
    """式が「記号 = 数値（の並び）」の値の設定か。

    最後の ``=`` / ``\\equiv`` より後ろから単位の文字列・空白・区切りの命令を
    除いたあとに数字だけが残り、左辺（と途中に挟まる辺）が演算を含まない式。
    値の設定は一般の式の導出の入力ではない（同じ字面の記号を一般の定義から
    取り違える原因になる）ので、shared_symbol の定義側に使わない。上流が宣言した
    入力としては残る。
    """
    src = getattr(record, "source_extraction", None)
    text = str(getattr(src, "latex", None) or getattr(src, "raw_text", "") or "")
    # ``x = 1, \\qquad y = 2`` のように節が並ぶ式は、全部の節が値の設定のときだけ。
    clauses = [c for c in re.split(r"\\q?quad(?![A-Za-z])|\\\\|;", text) if c.strip(" ,.~")]
    if len(clauses) > 1:
        return all(_is_value_clause(c) for c in clauses)
    return _is_value_clause(text)


def _is_value_clause(text: str) -> bool:
    parts = re.split(r"=|\\equiv", text)
    if len(parts) < 2:
        return False
    rhs = _VALUE_NOISE_RE.sub("", parts[-1])
    if not (rhs and any(ch.isdigit() for ch in rhs) and _VALUE_BODY_RE.match(rhs)):
        return False
    # 左辺と、``x = y = 3`` のように間に挟まる辺が記号だけなら値の設定。
    # 演算を含めば（``A + B = 0``）値の設定ではなく式。
    return all(
        not _VALUE_OPERATOR_RE.search(_VALUE_NOISE_RE.sub("", side))
        for side in parts[:-1]
    )


class EquationLinkNormalizer:
    """Rebuild equation links from structural cues and record their provenance."""

    #: 共有の基礎の閾値（既定はモジュール定数。0 以下で基礎の扱いを止める — 測定用）。
    foundation_min_consumers: int = SHARED_FOUNDATION_MIN_CONSUMERS

    def normalize(
        self,
        equations: EquationSemanticsResult,
        symbol_registry=None,
    ) -> dict:
        """Mutate ``equations`` in place; return a summary dict.

        Summary keys: ``link_count``, ``provenance_counts`` (per kind),
        ``dangling_dropped``, ``link_status_counts``, ``withheld_counts``
        (per reason), ``shared_symbol_skipped`` (per reason),
        ``document_order_available``.
        """
        records = list(getattr(equations, "equations", []) or [])
        registry_ids = {
            str(getattr(r, "equation_id", "") or "") for r in records
        }
        registry_ids.discard("")
        by_id = {str(getattr(r, "equation_id", "") or ""): r for r in records}

        label_to_id = self._label_index(records)
        define_map, use_map = self._symbol_maps(records, symbol_registry, registry_ids)
        order = self._document_order(equations, records)

        # edges[(src, dst)] -> set of provenance kinds (src is input of dst).
        edges: dict[tuple[str, str], set[str]] = {}
        withheld: dict[str, dict[str, set[str]]] = {}
        dangling_dropped = 0
        skipped: dict[str, int] = {}

        def _valid(src: str, dst: str) -> bool:
            return bool(src and dst and src != dst
                        and src in registry_ids and dst in registry_ids)

        def _add_edge(src: str, dst: str, kind: str) -> None:
            if _valid(src, dst):
                edges.setdefault((src, dst), set()).add(kind)

        def _withhold(src: str, dst: str, reason: str) -> None:
            if _valid(src, dst):
                withheld.setdefault(dst, {}).setdefault(src, set()).add(reason)

        def _skip(reason: str, n: int = 1) -> None:
            skipped[reason] = skipped.get(reason, 0) + n

        # 1. derivation_step: upstream-declared links that still resolve.
        declared: set[tuple[str, str]] = set()
        for r in records:
            eq_id = str(getattr(r, "equation_id", "") or "")
            sem = getattr(r, "semantics", None)
            if sem is None:
                continue
            provenance = dict(getattr(sem, "link_provenance", None) or {})
            already_normalized = bool(
                provenance or str(getattr(sem, "link_status", "") or "")
            )
            for src in list(sem.input_equation_ids or []):
                src = str(src)
                if already_normalized:
                    kinds = provenance.get(src)
                    # 出所の記録が無い入力は、正規化の後に足されたもの = 宣言として残す。
                    if kinds is not None and "derivation_step" not in kinds:
                        continue
                if src in registry_ids:
                    if _valid(src, eq_id):
                        declared.add((src, eq_id))
                elif src and src != eq_id:
                    dangling_dropped += 1
            # 前回の正規化で循環として外した宣言は、次回も同じ判断をするため戻す。
            for src, reasons in (getattr(sem, "withheld_input_links", None) or {}).items():
                if WITHHELD_DECLARED_CYCLE in (reasons or []) and _valid(str(src), eq_id):
                    declared.add((str(src), eq_id))
            if already_normalized:
                continue
            for dst in list(sem.output_equation_ids or []):
                dst = str(dst)
                if dst in registry_ids:
                    if _valid(eq_id, dst):
                        declared.add((eq_id, dst))
                elif dst and dst != eq_id:
                    dangling_dropped += 1

        # 宣言どうしの 2 本循環は 1 本を落とす（落とした事実は残す）。
        for src, dst in sorted(declared):
            if (dst, src) not in declared or src > dst:
                continue
            keep = self._cycle_keep(src, dst, define_map, use_map, order)
            if keep is None:
                continue
            drop = (keep[1], keep[0])
            declared.discard(drop)
            _withhold(drop[0], drop[1], WITHHELD_DECLARED_CYCLE)
        for src, dst in declared:
            _add_edge(src, dst, "derivation_step")

        # 2. shared_symbol: nearest preceding definer → user, then withhold
        #    definitions that feed many equations (the shared foundation).
        value_settings = {
            eq_id for eq_id, rec in by_id.items() if eq_id and _is_value_setting(rec)
        }
        candidates: dict[tuple[str, str], set[str]] = {}
        for canonical, users in use_map.items():
            definers = define_map.get(canonical) or set()
            if value_settings and definers & value_settings:
                _skip("value_setting_definer", len(definers & value_settings))
                definers = definers - value_settings
            if not definers:
                continue
            for u in users:
                if order.get(u) is None:
                    _skip("no_document_order")
                    continue
                preceding = [
                    d for d in definers
                    if d != u and order.get(d) is not None
                    and (
                        self._precedes(order[d], order[u])
                        # 同じブロック（同じ段落・式のまとまり）の中の定義は、使う式の
                        # 後ろにあっても採る（「…, where X = …」の形）。
                        or order[d][0] == order[u][0]
                    )
                ]
                later = len([d for d in definers if d != u]) - len(preceding)
                if later:
                    _skip("definer_not_preceding", later)
                if not preceding:
                    continue
                nearest = self._nearest(preceding, order)
                if len(preceding) > len(nearest):
                    _skip("earlier_definition_superseded", len(preceding) - len(nearest))
                for d in nearest:
                    candidates.setdefault((d, u), set()).add(canonical)

        consumers: dict[str, set[str]] = {}
        for d, u in candidates:
            consumers.setdefault(d, set()).add(u)
        limit = int(self.foundation_min_consumers or 0)
        foundation = {
            d for d, users in consumers.items()
            if limit > 0 and len(users) >= limit
        }
        # 共有の基礎は、その式にほかの入力（宣言・基礎でない定義）があるときだけ外す。
        # 基礎しか上流に無い式では、それが唯一の入力なので残す（孤立させない）。
        has_other_input: set[str] = {dst for (_, dst) in edges}
        for d, u in candidates:
            if d not in foundation:
                has_other_input.add(u)
        for d, u in sorted(candidates):
            if d in foundation and (d, u) not in edges and u in has_other_input:
                _withhold(d, u, WITHHELD_SHARED_FOUNDATION)
                continue
            _add_edge(d, u, "shared_symbol")

        # 3. textual_reference: equation that cites another equation's label.
        for r in records:
            eq_id = str(getattr(r, "equation_id", "") or "")
            for ref_label in self._referenced_labels(r):
                target = label_to_id.get(ref_label)
                if target and target != eq_id:
                    _add_edge(target, eq_id, "textual_reference")

        # A withheld link that is still an input for another reason is not withheld.
        for (src, dst) in list(edges):
            entry = withheld.get(dst)
            if entry and src in entry:
                entry.pop(src, None)

        # Apply edges back onto the records.
        inputs: dict[str, dict[str, list[str]]] = {}
        outputs: dict[str, set[str]] = {}
        for (src, dst), kinds in edges.items():
            inputs.setdefault(dst, {})[src] = sorted(kinds)
            outputs.setdefault(src, set()).add(dst)

        provenance_counts: dict[str, int] = {}
        withheld_counts: dict[str, int] = {}
        link_count = 0
        for r in records:
            eq_id = str(getattr(r, "equation_id", "") or "")
            sem = getattr(r, "semantics", None)
            if sem is None:
                continue
            in_links = inputs.get(eq_id, {})
            sem.input_equation_ids = sorted(in_links.keys())
            sem.output_equation_ids = sorted(outputs.get(eq_id, set()))
            sem.link_provenance = {k: list(v) for k, v in in_links.items()}
            sem.withheld_input_links = {
                src: sorted(reasons)
                for src, reasons in sorted((withheld.get(eq_id) or {}).items())
                if reasons
            }
            for reasons in sem.withheld_input_links.values():
                for reason in reasons:
                    withheld_counts[reason] = withheld_counts.get(reason, 0) + 1
            link_count += len(in_links)
            for kinds in in_links.values():
                for kind in kinds:
                    provenance_counts[kind] = provenance_counts.get(kind, 0) + 1
            sem.link_status = self._link_status(r, define_map, use_map, registry_ids)

        link_status_counts: dict[str, int] = {}
        for r in records:
            sem = getattr(r, "semantics", None)
            if sem is None:
                continue
            link_status_counts[sem.link_status] = (
                link_status_counts.get(sem.link_status, 0) + 1
            )

        return {
            "link_count": link_count,
            "provenance_counts": provenance_counts,
            "dangling_dropped": dangling_dropped,
            "link_status_counts": link_status_counts,
            "withheld_counts": withheld_counts,
            "shared_symbol_skipped": skipped,
            "document_order_available": any(v is not None for v in order.values()),
        }

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _document_order(equations, records) -> dict[str, tuple | None]:
        """equation_id → (block number tuple, span_start | None) or None.

        順は ``source_location.block_id`` の番号から取る。同じ接頭辞・同じ桁数の
        番号を持つ式が文書の式の過半のときだけ使い、それ以外の形の式は順なし
        （None）。同じブロックの中の順は候補の ``span_start``（無ければ None）。
        """
        spans: dict[str, int] = {}
        for cand in getattr(equations, "equation_candidates", None) or []:
            cid = str(getattr(cand, "candidate_id", "") or "")
            loc = getattr(cand, "source_location", None) or {}
            span = loc.get("span_start") if isinstance(loc, dict) else None
            if cid and isinstance(span, int) and not isinstance(span, bool):
                spans[cid] = span

        parsed: dict[str, tuple[tuple[str, int], tuple[int, ...]]] = {}
        for r in records:
            eq_id = str(getattr(r, "equation_id", "") or "")
            src = getattr(r, "source_extraction", None)
            loc = getattr(src, "source_location", None) or {}
            block_id = str(loc.get("block_id") or "") if isinstance(loc, dict) else ""
            m = _BLOCK_ORDER_RE.match(block_id)
            if not eq_id or not m:
                continue
            nums = tuple(int(x) for x in m.group(2).split("_"))
            parsed[eq_id] = ((m.group(1), len(nums)), nums)

        order: dict[str, tuple | None] = {
            str(getattr(r, "equation_id", "") or ""): None for r in records
        }
        order.pop("", None)
        if not parsed or not order:
            return order
        shape_counts: dict[tuple[str, int], int] = {}
        for shape, _ in parsed.values():
            shape_counts[shape] = shape_counts.get(shape, 0) + 1
        shape, count = max(shape_counts.items(), key=lambda kv: (kv[1], kv[0]))
        if count <= len(order) * _ORDER_MIN_COVERAGE:
            return order
        for r in records:
            eq_id = str(getattr(r, "equation_id", "") or "")
            entry = parsed.get(eq_id)
            if not entry or entry[0] != shape:
                continue
            span = None
            for trace in getattr(r, "candidate_trace_ids", None) or []:
                if str(trace) in spans:
                    span = spans[str(trace)]
                    break
            order[eq_id] = (entry[1], span)
        return order

    @staticmethod
    def _precedes(a: tuple, b: tuple) -> bool:
        """a が b より文書の順で前か（同じブロックで位置が不明なら前とは言わない）。"""
        if a[0] != b[0]:
            return a[0] < b[0]
        if a[1] is None or b[1] is None:
            return False
        return a[1] < b[1]

    @classmethod
    def _nearest(cls, preceding: list[str], order: dict) -> list[str]:
        """直前の定義（同じ位置に並ぶものは全部）。"""
        best: list[str] = []
        for d in preceding:
            if not best:
                best = [d]
                continue
            head = best[0]
            if cls._precedes(order[head], order[d]):
                best = [d]
            elif not cls._precedes(order[d], order[head]):
                best.append(d)
        return sorted(best)

    @classmethod
    def _cycle_keep(cls, a: str, b: str, define_map, use_map, order):
        """宣言の 2 本循環 a⇄b で残す向き (src, dst)。決まらなければ None。"""
        def supported(src: str, dst: str) -> bool:
            return any(
                src in definers and dst in (use_map.get(sym) or set())
                for sym, definers in define_map.items()
            )

        ab, ba = supported(a, b), supported(b, a)
        if ab != ba:
            return (a, b) if ab else (b, a)
        oa, ob = order.get(a), order.get(b)
        if oa is not None and ob is not None:
            if cls._precedes(oa, ob):
                return (a, b)
            if cls._precedes(ob, oa):
                return (b, a)
        return None

    @staticmethod
    def _label_index(records) -> dict[str, str]:
        """normalized label → equation_id (first writer wins)."""
        index: dict[str, str] = {}
        for r in records:
            key = _norm_label(getattr(r, "label", None))
            eq_id = str(getattr(r, "equation_id", "") or "")
            if key and eq_id and key not in index:
                index[key] = eq_id
        return index

    @staticmethod
    def _symbol_maps(records, symbol_registry, registry_ids):
        """Build canonical-symbol → {defining ids}, {using ids}.

        Prefer the SymbolRegistry (already canonicalised). Fall back to the
        equations' own defined/used symbols so the normalizer also works when no
        registry is supplied.
        """
        define_map: dict[str, set[str]] = {}
        use_map: dict[str, set[str]] = {}

        sym_records = list(getattr(symbol_registry, "records", []) or [])
        if sym_records:
            for sym in sym_records:
                canonical = normalize_symbol(
                    str(getattr(sym, "canonical_symbol", "") or "")
                )
                if not canonical:
                    continue
                for d in getattr(sym, "defining_equation_ids", []) or []:
                    if str(d) in registry_ids:
                        define_map.setdefault(canonical, set()).add(str(d))
                for u in getattr(sym, "used_in_equation_ids", []) or []:
                    if str(u) in registry_ids:
                        use_map.setdefault(canonical, set()).add(str(u))
            return define_map, use_map

        # Fallback: derive from equation semantics directly.
        for r in records:
            eq_id = str(getattr(r, "equation_id", "") or "")
            sem = getattr(r, "semantics", None)
            if sem is None or eq_id not in registry_ids:
                continue
            for ds in getattr(sem, "defined_symbols", []) or []:
                raw = str(getattr(ds, "symbol", "") or "")
                status = str(getattr(ds, "definition_status", "") or "")
                canonical = normalize_symbol(raw)
                if not canonical:
                    continue
                if status in ("defined", "redefined"):
                    define_map.setdefault(canonical, set()).add(eq_id)
                else:
                    use_map.setdefault(canonical, set()).add(eq_id)
            for raw in getattr(sem, "used_symbols", []) or []:
                canonical = normalize_symbol(str(raw or ""))
                if canonical:
                    use_map.setdefault(canonical, set()).add(eq_id)
        return define_map, use_map

    @staticmethod
    def _equation_text(record) -> str:
        sem = getattr(record, "semantics", None)
        src = getattr(record, "source_extraction", None)
        parts = [
            str(getattr(record, "label", "") or ""),
            str(getattr(src, "raw_text", "") or "") if src else "",
            str(getattr(src, "plain_text", "") or "") if src else "",
            str(getattr(sem, "summary", "") or "") if sem else "",
            str(getattr(sem, "reason", "") or "") if sem else "",
        ]
        return " ".join(p for p in parts if p)

    @classmethod
    def _referenced_labels(cls, record) -> set[str]:
        text = cls._equation_text(record)
        if not text:
            return set()
        self_label = _norm_label(getattr(record, "label", None))
        found: set[str] = set()
        for match in _EQ_REFERENCE_RE.finditer(text):
            key = _norm_label(match.group(1))
            if key and key != self_label:
                found.add(key)
        for match in _PAREN_NUMBER_RE.finditer(text):
            key = _norm_label(match.group(1))
            if key and key != self_label:
                found.add(key)
        return found

    @classmethod
    def _link_status(cls, record, define_map, use_map, registry_ids) -> str:
        sem = getattr(record, "semantics", None)
        if sem is None:
            return "unresolved"
        if sem.input_equation_ids:
            return "derived"
        # No input links — derive an explicit justification from structural cues.
        if _EXTERNAL_CITATION_RE.search(cls._equation_text(record)):
            return "external_reference"
        eq_id = str(getattr(record, "equation_id", "") or "")
        defines_symbol = any(
            eq_id in definers for definers in define_map.values()
        )
        # ``axiomatic`` = it introduces symbols but uses nothing defined upstream
        # (there is genuinely no in-document equation to link from). Because we
        # are already in the no-input branch, no shared symbol produced an edge,
        # so this reduces to: it defines at least one symbol.
        if defines_symbol:
            return "axiomatic"
        return "unresolved"


def normalize_equation_links(
    equations: EquationSemanticsResult,
    symbol_registry=None,
) -> dict:
    """Module-level convenience wrapper around :class:`EquationLinkNormalizer`."""
    return EquationLinkNormalizer().normalize(equations, symbol_registry)


__all__ = [
    "EquationLinkNormalizer",
    "normalize_equation_links",
    "ALLOWED_NO_INPUT_LINK_STATUSES",
    "SHARED_FOUNDATION_MIN_CONSUMERS",
    "WITHHELD_REASONS",
]
