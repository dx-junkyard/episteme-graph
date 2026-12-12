"""2 本の論文の部品を並べて比べる — 純関数の本体（paper_pair_compare_design.md §5）。

入力は loaders が読んだ「片側」（:class:`Side`）2 つと共通ライブラリのリンク行。SQL を書かない・
FastAPI / LLM / sqlalchemy を import しない・入力を変えない・例外を外に出さない（呼び出し側の
:func:`compare_sides` が縮退を受ける）。

規則の要点:
- **式の形**: 段つきの骨格（``core/library/equation_skeleton``）で、A の式ごとに最も強い段の一致を
  1 つ選ぶ（骨格 → 記号と添字の塊 → 符号と並びを無視 → 部分式）。自明な式と一般形の式は除く。
- **記号**: 照合キーは ``theory_modules.schema.symbol_match_key``。同じ記号のときは、定める式の形が
  同じか・両方に定義の文があるか、で 3 段に言い分け、断定しない（PC5）。1 文字で定義の文の無い
  記号は汎用として畳む。
- **手続き**: 外枠の理論モジュールどうしを、同じ形の式を含むか・同じ記号（汎用を除く）を定めるかで
  組にする。工程の型（動詞）だけの一致は共有に数えない（PC6）。
- 数値（一致度・件数）は DTO に入れない（PC4）。並べ替えには使う。
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Any, Iterable

from core.library import equation_skeleton as es
from core.library import schema as lib_schema
from core.theory_modules.schema import clean_symbol_name, symbol_match_key

from . import schema

_WHOLE_TIERS: tuple[str, ...] = (
    lib_schema.MATCH_TIER_SKELETON,
    lib_schema.MATCH_TIER_SYMBOL_UNIT,
    lib_schema.MATCH_TIER_SIGN_INSENSITIVE,
)
_TIER_RANK = {tier: rank for rank, tier in enumerate(lib_schema.EQUATION_MATCH_TIERS)}
_ELLIPSIS = "…"


@dataclass
class Side:
    """比べる片側（loaders が組み立てる）。

    - ``equations``: ``identity_candidates._equation_row`` の dict に ``display_label`` /
      ``section_title`` / ``defined_all``（定める記号の名前の並び）/ ``used_all`` / ``reconstructed`` を足したもの。
    - ``symbols``: ``{"symbol", "keys", "definition", "defining_equation_ids"}``。
    - ``modules``: 外枠の理論モジュール DTO（``build_theory_modules`` の ``modules`` のうち outer）。
      導出できなければ ``None``。
    """

    document_id: str
    title: str
    equations: list[dict] = field(default_factory=list)
    symbols: list[dict] = field(default_factory=list)
    modules: list[dict] | None = None


# ---------------------------------------------------------------------------
# 小さな道具
# ---------------------------------------------------------------------------


#: 添字の位置の ``\\ell`` は ``l`` と同じ字（``h_{\\ell}`` と ``h_l``・``j_{\\ell}`` と ``j_l`` — IK-1420）。
#: 照合キーの正本 ``symbol_match_key`` は ``ell`` を残す（基底の ``\\ell`` = 長さの記号と区別する所もあるため）
#: ので、比較では添字の中（``_`` の後）だけを畳む。別の添字の字（``j_l`` と ``j_f``）は別の量なので畳まない。
_INDEX_ELL_RE = re.compile(r"(?<=[_,])ell(?![a-z])")


def compare_symbol_key(name: Any) -> str:
    """比較で使う記号の照合キー（``symbol_match_key`` + 添字の ``\\ell`` を ``l`` に畳む）。"""
    key = symbol_match_key(name)
    if not key or "ell" not in key:
        return key
    return _INDEX_ELL_RE.sub("l", key)


def is_generic_symbol_key(key: str) -> bool:
    return 0 < len(key or "") <= schema.GENERIC_SYMBOL_KEY_MAX_LEN


_BARE_GREEK_KEYS = frozenset(name.lower() for name in es.GREEK)


def is_specific_symbol_key(key: str) -> bool:
    """1 つでも手続きの共有の根拠にしてよい記号か（汎用でなく、裸のギリシャ文字名でもない）。"""
    return bool(key) and not is_generic_symbol_key(key) and key not in _BARE_GREEK_KEYS


def _subexpressions(eq: dict) -> list:
    subs = eq.get("subs")
    if subs is None:
        try:
            subs = es.subexpressions(eq.get("latex"), eq.get("plain_text"))
        except Exception:  # noqa: BLE001
            subs = []
    return subs or []


def _equation_ref(eq: dict) -> dict:
    return {
        "equation_id": eq.get("equation_id") or "",
        "display_label": eq.get("display_label") or "",
        "latex": eq.get("latex") or "",
        "section_title": eq.get("section_title") or "",
        "section_id": eq.get("section_id") or "",
        "reconstructed": bool(eq.get("reconstructed")),
        **_reconstructed_marks(eq),
    }


def _reconstructed_marks(eq: dict) -> dict:
    """復元した式の印と文（正本は ``label_vocab`` — 画面に日本語を持たせない）。復元でなければ空。"""
    if not eq.get("reconstructed"):
        return {}
    from core.label_vocab import RECONSTRUCTED_EQUATION_MARK, RECONSTRUCTED_EQUATION_NOTE

    return {"reconstructed_mark": RECONSTRUCTED_EQUATION_MARK, "reconstructed_note": RECONSTRUCTED_EQUATION_NOTE}


def _symbol_rows(corr: dict) -> list[dict]:
    rows = []
    for row in (corr.get("symbols") or []) + (corr.get("indices") or []):
        a, b = str(row.get("a") or ""), str(row.get("b") or "")
        if not a and not b:
            continue
        rows.append({"a": a, "b": b, "same": a == b})
        if len(rows) >= schema.SYMBOL_MAP_MAX_ROWS:
            break
    return rows


# ---------------------------------------------------------------------------
# 式の形
# ---------------------------------------------------------------------------


def _eligible_whole(eq: dict, tier: str) -> Any:
    if eq.get("generic_whole"):
        return None
    result = (eq.get("tiers") or {}).get(tier)
    if result is None or not getattr(result, "digest", "") or not es.is_substantial(result):
        return None
    return result


def match_equations(a_eqs: list[dict], b_eqs: list[dict]) -> list[dict]:
    """A の式ごとの最も強い一致（``[{"a", "b": [式], "tier", "ra", "rb": [結果], "sub_a", "sub_b"}]``）。"""
    whole_index: dict[str, dict[str, list[tuple[dict, Any]]]] = {t: {} for t in _WHOLE_TIERS}
    for eq in b_eqs:
        for tier in _WHOLE_TIERS:
            result = _eligible_whole(eq, tier)
            if result is not None:
                whole_index[tier].setdefault(result.digest, []).append((eq, result))
    sub_index: dict[str, list[tuple[dict, Any]]] | None = None

    matches: list[dict] = []
    for eq in a_eqs:
        found = None
        for tier in _WHOLE_TIERS:
            result = _eligible_whole(eq, tier)
            if result is None:
                continue
            partners = [
                (other, r) for other, r in whole_index[tier].get(result.digest, [])
                if r.skeleton == result.skeleton
            ]
            if partners:
                found = {"a": eq, "tier": tier, "ra": result, "partners": partners, "sub_a": ""}
                break
        if found is None:
            if sub_index is None:
                sub_index = {}
                for other in b_eqs:
                    for sub in _subexpressions(other):
                        sub_index.setdefault(sub.result.digest, []).append((other, sub))
            for sub in _subexpressions(eq):
                partners = [
                    (other, osub) for other, osub in sub_index.get(sub.result.digest, [])
                    if osub.result.skeleton == sub.result.skeleton
                ]
                if partners:
                    found = {
                        "a": eq,
                        "tier": lib_schema.MATCH_TIER_SUBEXPRESSION,
                        "ra": sub.result,
                        "sub_a": sub.text,
                        "partners": partners,
                    }
                    break
        if found is not None:
            matches.append(found)
    return matches


def _pair_item(match: dict, *, linked_entries: dict) -> dict:
    eq_a = match["a"]
    tier = match["tier"]
    partners_out = []
    best_tier = tier
    for other, other_result in match["partners"][: schema.PARTNERS_PER_ITEM_MAX]:
        if tier == lib_schema.MATCH_TIER_SUBEXPRESSION:
            rb = other_result.result
            sub_b = other_result.text
        else:
            rb = other_result
            sub_b = ""
        corr = es.symbol_correspondence(match["ra"], rb)
        pair_tier = tier
        if tier == lib_schema.MATCH_TIER_SKELETON and corr.get("matched") and not corr.get("renamed"):
            if corr.get("numbers_match"):
                pair_tier = lib_schema.MATCH_TIER_EXACT_FORM
        if _TIER_RANK.get(pair_tier, 99) < _TIER_RANK.get(best_tier, 99):
            best_tier = pair_tier
        partner = _equation_ref(other)
        partner["symbol_map"] = _symbol_rows(corr)
        partner["numbers_match"] = bool(corr.get("numbers_match"))
        if sub_b:
            partner["subexpression"] = sub_b
        shared_entry = _shared_entry(linked_entries, eq_a, other)
        if shared_entry:
            partner["library_entry"] = shared_entry
        partners_out.append(partner)
    item = {
        "match_tier": best_tier,
        "match_tier_label": lib_schema.EQUATION_MATCH_TIER_LABELS.get(best_tier, ""),
        "match_reason": _tier_reason(best_tier),
        "a": _equation_ref(eq_a),
        "b": partners_out,
    }
    if match.get("sub_a"):
        item["a"]["subexpression"] = match["sub_a"]
    return item


def _tier_reason(tier: str) -> str:
    # 共通ライブラリの理由文は「別の論文の式と、…」で始まる。ここでは相手が画面に見えているので
    # 主語を「2 つの式は」に置き換える（言い方の正本は EQUATION_MATCH_TIER_REASONS のまま）。
    text = lib_schema.EQUATION_MATCH_TIER_REASONS.get(tier, "")
    return text.replace("別の論文の式と、", "2 つの式は、", 1)


def _shared_entry(linked_entries: dict, eq_a: dict, eq_b: dict) -> dict | None:
    a_entries = linked_entries.get(("equation", eq_a.get("document_id"), eq_a.get("equation_id"))) or {}
    b_entries = linked_entries.get(("equation", eq_b.get("document_id"), eq_b.get("equation_id"))) or {}
    for entry_id, entry in a_entries.items():
        if entry_id in b_entries:
            return {
                "entry_id": entry_id,
                "name": entry.get("name") or "",
                "status_label": lib_schema.review_status_label(entry.get("review_status") or ""),
            }
    return None


def compare_equations(side_a: Side, side_b: Side, *, linked_entries: dict) -> tuple[dict, list[tuple[str, str]]]:
    """式の区画と、一致した式の組 ``[(A の式 ID, B の式 ID)]``（手続きの根拠に使う）。"""
    matches = match_equations(side_a.equations, side_b.equations)
    matches.sort(key=lambda m: (_TIER_RANK.get(m["tier"], 99), _order_of(side_a.equations, m["a"])))
    pairs: list[tuple[str, str]] = []
    matched_a: set[str] = set()
    matched_b: set[str] = set()
    for m in matches:
        matched_a.add(m["a"]["equation_id"])
        for other, _ in m["partners"]:
            matched_b.add(other["equation_id"])
            pairs.append((m["a"]["equation_id"], other["equation_id"]))
    both = [_pair_item(m, linked_entries=linked_entries) for m in matches[: schema.BOTH_EQUATIONS_MAX_ITEMS]]
    both.sort(key=lambda item: _TIER_RANK.get(item["match_tier"], 99))
    a_only = [_equation_ref(eq) for eq in side_a.equations if eq["equation_id"] not in matched_a]
    b_only = [_equation_ref(eq) for eq in side_b.equations if eq["equation_id"] not in matched_b]
    section = {
        "both": both,
        "both_truncated": len(matches) > schema.BOTH_EQUATIONS_MAX_ITEMS,
        "a_only": a_only[: schema.ONE_SIDE_MAX_ITEMS],
        "a_only_truncated": len(a_only) > schema.ONE_SIDE_MAX_ITEMS,
        "b_only": b_only[: schema.ONE_SIDE_MAX_ITEMS],
        "b_only_truncated": len(b_only) > schema.ONE_SIDE_MAX_ITEMS,
        "facts": [] if both else [schema.FACT_NO_SHARED_EQUATIONS],
    }
    return section, pairs


def _order_of(items: list[dict], item: dict) -> int:
    for idx, other in enumerate(items):
        if other is item:
            return idx
    return len(items)


# ---------------------------------------------------------------------------
# 記号
# ---------------------------------------------------------------------------


_FONT_WORDS = frozenset({
    "mathcal", "mathrm", "rm", "mathbf", "bf", "boldsymbol", "bm", "mathit", "it", "text", "textrm",
    "mathsf", "mathtt", "mathscr", "mathfrak", "mathbb", "operatorname", "cal",
})
_COMMAND_WORD_RE = re.compile(r"\\([A-Za-z]+)")


def case_signature(name: str) -> str:
    """大文字小文字を区別する記号の署名（書体の命令を外した英字の並び）。

    照合キーの正本 ``symbol_match_key`` は大文字小文字を畳む（``T`` と ``t``・``\\mathcal{S}`` と ``s`` が
    同じキーになる）。2 本の論文で同じ記号と言うには、キーに加えてこの署名も一致させる（§5.3 の実測）。
    """
    # ``\\ell`` は ``l`` の字形（照合キー側の添字の畳み方と揃える — IK-1420。基底の区別はキーが持つ）。
    text = re.sub(r"\\ell(?![A-Za-z])", "l", str(name or ""))
    text = _COMMAND_WORD_RE.sub(lambda m: "" if m.group(1) in _FONT_WORDS else m.group(1), text)
    return "".join(ch for ch in text if ch.isalpha())


_STOPWORDS = frozenset("""
a an and are as at be by can each for from in into is it its of on or that the their them these they this to
we where which while with which our here there given defined defines define denote denotes denoted introduces
introduce introducing equation equations term terms
""".split())
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z\-]{2,}")
_FORMULA_RE = re.compile(r"=|\\equiv|\\coloneqq|\\propto")


def _content_words(text: str) -> set[str]:
    plain = re.sub(r"\$[^$]*\$|\\[A-Za-z]+", " ", str(text or ""))
    out = set()
    for word in _WORD_RE.findall(plain):
        w = word.lower().strip("-")
        if w in _STOPWORDS:
            continue
        out.add(w[:-1] if len(w) > 4 and w.endswith("s") else w)
    return out


def informative_definition(text: str) -> str:
    """定義の文として読めるものだけを返す（``while the rest are:`` のような断片は空）。"""
    value = " ".join(str(text or "").split())
    if not value:
        return ""
    if _FORMULA_RE.search(value):
        return value
    tail = value.rstrip().lower()
    if tail.endswith((":", ",", ";")) or re.search(r"\b(?:as|are|is|by|of|the)$", tail):
        return ""
    if len(_content_words(value)) < schema.DEFINITION_MIN_CONTENT_WORDS:
        return ""
    return value


def definitions_conflict(a: str, b: str) -> bool:
    """2 つの定義の文が食い違う材料があるか（どちらも散文で主な語が十分あり、まったく重ならない）。"""
    if _FORMULA_RE.search(a or "") or _FORMULA_RE.search(b or ""):
        return False
    wa, wb = _content_words(a), _content_words(b)
    if len(wa) < schema.CONFLICT_MIN_CONTENT_WORDS or len(wb) < schema.CONFLICT_MIN_CONTENT_WORDS:
        return False
    return not (wa & wb)


def display_symbol(name: str, variants: Iterable[Any] = ()) -> str:
    """描画用の記号（波括弧つきの書き方を優先・無ければ ``^[n]`` / ``_ij`` を波括弧で包む）。"""
    for value in variants or []:
        text = clean_symbol_name(value) if isinstance(value, str) else ""
        if text and "{" in text:  # 同じ記号の行の書き方（knowledge_symbols.notation_variants）
            return text
    if "{" in name:
        return name
    out = re.sub(r"\^\[([^\]]*)\]", r"^{[\1]}", name)
    out = re.sub(r"\^\(([^)]*)\)", r"^{(\1)}", out)
    out = re.sub(r"_([A-Za-z0-9]{2,})(?![A-Za-z0-9{])", r"_{\1}", out)
    return out


def symbol_entry(raw_symbol: Any, variants: Iterable[Any] = (), definitions: Iterable[Any] = (),
                 defining_equation_ids: Iterable[Any] = ()) -> dict | None:
    """記号の行を比較用の形にする（表示に向かない記号名は ``None``）。"""
    name = clean_symbol_name(raw_symbol)
    if not name:
        return None
    keys = []
    for value in [name, *list(variants or [])]:
        key = compare_symbol_key(clean_symbol_name(value) if isinstance(value, str) else "")
        if key and key not in keys:
            keys.append(key)
    if not keys:
        return None
    definition = ""
    for text in definitions or []:
        value = informative_definition(text)
        if value:
            definition = value
            break
    return {
        "symbol": display_symbol(name, variants),
        "signature": case_signature(name),
        "keys": keys,
        "definition": definition,  # 判定は全文で行い、表示（_symbol_out）で切る
        "defining_equation_ids": [str(x) for x in (defining_equation_ids or []) if str(x or "").strip()],
    }


def _definition_forms(sym: dict, eqs_by_id: dict[str, dict]) -> set[str]:
    out: set[str] = set()
    for eq_id in sym.get("defining_equation_ids") or []:
        eq = eqs_by_id.get(eq_id)
        if eq is None:
            continue
        for tier in _WHOLE_TIERS:
            result = (eq.get("tiers") or {}).get(tier)
            if result is not None and getattr(result, "digest", ""):
                out.add(f"{tier}|{result.digest}")
    return out


def _definition_inputs(sym: dict, eqs_by_id: dict[str, dict]) -> set[str]:
    """定める式の右辺が使う記号（自分自身・汎用の記号を除く照合キー）。"""
    own = set(sym.get("keys") or [])
    out: set[str] = set()
    for eq_id in sym.get("defining_equation_ids") or []:
        for raw in (eqs_by_id.get(eq_id) or {}).get("used_all") or []:
            key = compare_symbol_key(clean_symbol_name(raw))
            if key and key not in own and is_specific_symbol_key(key):
                out.add(key)
    return out


def compare_symbols(side_a: Side, side_b: Side) -> dict:
    a_eqs = {eq["equation_id"]: eq for eq in side_a.equations}
    b_eqs = {eq["equation_id"]: eq for eq in side_b.equations}
    b_index: dict[str, list[dict]] = {}
    for sym in side_b.symbols:
        for key in sym["keys"]:
            b_index.setdefault(key, []).append(sym)
    matched_b: set[int] = set()
    both: list[tuple[int, str, dict]] = []
    generic: list[dict] = []
    a_only: list[dict] = []
    for sym in side_a.symbols:
        partner = next(
            (
                other
                for k in sym["keys"]
                for other in b_index.get(k, [])
                if other.get("signature", "") == sym.get("signature", "")
            ),
            None,
        )
        if partner is None:
            if not is_generic_symbol_key(sym["keys"][0]) or sym["definition"]:
                a_only.append(_symbol_out(sym))
            continue
        matched_b.add(id(partner))
        if is_generic_symbol_key(sym["keys"][0]) and not sym["definition"] and not partner["definition"]:
            generic.append({"symbol": sym["symbol"]})
            continue
        if _definition_forms(sym, a_eqs) & _definition_forms(partner, b_eqs):
            relation = schema.SYMBOL_SAME_DEFINITION_FORM
        elif _definition_inputs(sym, a_eqs) & _definition_inputs(partner, b_eqs):
            relation = schema.SYMBOL_SAME_DEFINITION_INPUTS
        elif sym["definition"] and partner["definition"]:
            # 言い回しが違うだけでは別物と言わない。食い違う材料（散文どうしで主な語が重ならない）がある
            # ときだけ「別の意味の可能性」（§5.3・IK-1272）。
            # 添字つきの具体的な記号（Π^[n]_ij）は偶然に同じ字になりにくいので、語が重ならないだけでは
            # 別の意味と言わない（実測: 同じ基底の説明が「構成要素」と「演算子の全体」で語が重ならない）。
            relation = (
                schema.SYMBOL_DEFINITIONS_DIFFER
                if not is_specific_symbol_key(sym["keys"][0])
                and definitions_conflict(sym["definition"], partner["definition"])
                else schema.SYMBOL_DEFINITIONS_WORDED_DIFFERENTLY
            )
        else:
            relation = schema.SYMBOL_UNCOMPARABLE
        both.append((
            schema.SYMBOL_RELATIONS.index(relation),
            sym["symbol"],
            {
                "relation": relation,
                "relation_label": schema.SYMBOL_RELATION_LABELS[relation],
                "a": _symbol_out(sym),
                "b": _symbol_out(partner),
            },
        ))
    b_only = [
        _symbol_out(sym) for sym in side_b.symbols
        if id(sym) not in matched_b and (not is_generic_symbol_key(sym["keys"][0]) or sym["definition"])
    ]
    both.sort(key=lambda row: (row[0], row[1]))
    both_items = [row[2] for row in both]
    facts = [] if both_items else [schema.FACT_NO_SHARED_SYMBOLS]
    if generic:
        facts.append(schema.FACT_GENERIC_SYMBOLS)
    return {
        "both": both_items[: schema.BOTH_SYMBOLS_MAX_ITEMS],
        "both_truncated": len(both_items) > schema.BOTH_SYMBOLS_MAX_ITEMS,
        "generic": generic[: schema.GENERIC_SYMBOLS_MAX_ITEMS],
        "a_only": a_only[: schema.ONE_SIDE_MAX_ITEMS],
        "a_only_truncated": len(a_only) > schema.ONE_SIDE_MAX_ITEMS,
        "b_only": b_only[: schema.ONE_SIDE_MAX_ITEMS],
        "b_only_truncated": len(b_only) > schema.ONE_SIDE_MAX_ITEMS,
        "facts": facts,
    }


_TEX_ENV_RE = re.compile(r"\\(?:begin|end)\{[^}]*\}")
_TEX_CMD_RE = re.compile(r"\\[A-Za-z]+")
_PROSE_WORD_RE = re.compile(r"[A-Za-z]{3,}")


def _has_prose_words(text: str) -> bool:
    """式に散文が混ざっているか（環境名と TeX の命令を除いて 3 文字以上の語が 2 つ以上）。"""
    bare = _TEX_CMD_RE.sub(" ", _TEX_ENV_RE.sub(" ", text))
    return len(_PROSE_WORD_RE.findall(bare)) >= 2


def _display_definition(text: str) -> tuple[str, str]:
    """``(画面に出す定義の文, 事実文)``（Y9・IK-1346）。

    - 定義の文そのものが式（``\\begin{aligned}`` などの環境・TeX の命令ばかり）なら、生の TeX を出さず事実文だけ。
      文字数で切ると環境が壊れて描けない（「この式は描画できませんでした」）ため。
    - 散文なら、裸の TeX を ``$…$`` で区切ってから、語と ``$…$`` の境目で切る（数式の途中で切らない）。
    """
    from core.latex_display import delimit_bare_tex
    from core.text_excerpt import excerpt, looks_like_tex_math

    body = str(text or "").strip()
    if not body:
        return "", ""
    if looks_like_tex_math(body) and not _has_prose_words(body):
        return "", schema.FACT_DEFINITION_IS_EQUATION
    try:
        delimited = delimit_bare_tex(body)
    except Exception:  # noqa: BLE001 — 区切れなければ元の文のまま
        delimited = body
    clipped = excerpt(delimited, schema.DEFINITION_MAX_CHARS, keep_dollar_math=True)
    if not clipped:
        return "", schema.FACT_DEFINITION_IS_EQUATION
    return clipped, ""


def _symbol_out(sym: dict) -> dict:
    eq_ids = sym.get("defining_equation_ids") or []
    definition, definition_note = _display_definition(sym.get("definition") or "")
    if definition_note and not eq_ids:
        definition_note = schema.FACT_DEFINITION_IS_EQUATION_NO_LINK
    return {
        "symbol": sym["symbol"],
        # 定義の文の地の文に裸で書かれた TeX を ``$…$`` で区切る（画面の EGMath が描ける形・IK-1299）。
        # 判定（食い違い・族）は区切る前の全文で行い、ここは表示だけ。定義が式なら文は空で事実文（Y9）。
        "definition": definition,
        "definition_note": definition_note,
        # 族の記号（``b_i``）の定義の文を補ったときの族の記号（空なら自分の定義の文）
        "definition_via": sym.get("definition_via") or "",
        # 論文の順で開く先（定める式。無ければ空 = 入口を出さない）
        "equation_id": eq_ids[0] if eq_ids else "",
    }


# ---------------------------------------------------------------------------
# 手続き（外枠の理論モジュール）
# ---------------------------------------------------------------------------


def _module_equations(module: dict) -> set[str]:
    out: set[str] = set()
    for key in ("member_equations", "outputs"):
        for row in module.get(key) or []:
            if isinstance(row, dict) and row.get("equation_id"):
                out.add(str(row["equation_id"]))
    return out


def _module_defined_symbols(module: dict, eqs_by_id: dict[str, dict]) -> dict[str, str]:
    """``{照合キー: 表示名}``（定める記号。汎用の記号を除く）。"""
    out: dict[str, str] = {}

    def add(raw: Any) -> None:
        if not isinstance(raw, str) or raw.strip() == _ELLIPSIS:
            return
        name = clean_symbol_name(raw)
        key = compare_symbol_key(name)
        if key and not is_generic_symbol_key(key):
            out.setdefault(key, name)

    for raw in module.get("output_symbols") or []:
        add(raw)
    # 定める記号は「外へ出す式」の定義記号だけを足す（成員の式すべてを足すと、計量の摂動のような
    # 論文全体の道具立てで手続きが総当たりに組になる — §5.4 の実測）。
    # 共有の基礎（そのモジュールが受け取る共通の式 — 構成図の母線）が定める記号も足す。Π^[n] 基底のような
    # 「論文の道具」は、実測では個々のモジュールの出力ではなく共有の基礎に現れた（§5.4）。
    for key in ("outputs", "foundation"):
        for row in module.get(key) or []:
            eq_id = str((row or {}).get("equation_id") or "") if isinstance(row, dict) else ""
            for raw in (eqs_by_id.get(eq_id) or {}).get("defined_all") or []:
                add(raw)
    return out


def _module_out(module: dict) -> dict:
    first_eq = ""
    for row in module.get("outputs") or module.get("member_equations") or []:
        if isinstance(row, dict) and row.get("equation_id"):
            first_eq = str(row["equation_id"])
            break
    verbs = [str(v) for v in (module.get("process_verbs") or []) if str(v or "").strip()]
    return {
        "module_key": module.get("module_key") or "",
        "label": module.get("theory_object") or module.get("label") or "",
        "summary": module.get("headline") or "",
        "process_label": "・".join(verbs),
        "equation_id": first_eq,
    }


def compare_procedures(side_a: Side, side_b: Side, *, equation_pairs: list[tuple[str, str]]) -> dict:
    a_eqs = {eq["equation_id"]: eq for eq in side_a.equations}
    b_eqs = {eq["equation_id"]: eq for eq in side_b.equations}
    a_labels = {eq["equation_id"]: eq.get("display_label") or "" for eq in side_a.equations}
    b_labels = {eq["equation_id"]: eq.get("display_label") or "" for eq in side_b.equations}
    a_mods = side_a.modules or []
    b_mods = side_b.modules or []
    a_info = [(m, _module_equations(m), _module_defined_symbols(m, a_eqs)) for m in a_mods]
    b_info = [(m, _module_equations(m), _module_defined_symbols(m, b_eqs)) for m in b_mods]
    pairs_found: list[tuple[int, int, int, dict]] = []
    paired_a: set[int] = set()
    paired_b: set[int] = set()
    for ia, (ma, a_set, a_syms) in enumerate(a_info):
        for ib, (mb, b_set, b_syms) in enumerate(b_info):
            eq_basis = [(x, y) for x, y in equation_pairs if x in a_set and y in b_set]
            # 裸のギリシャ文字（θ・η・δ・Φ）の一致は、別の量に同じ字を当てていることが多いので
            # 根拠にしない（§5.4 の実測: EFT × Horndeski が η・θ だけで総当たりに組になった）。
            sym_keys = sorted(k for k in set(a_syms) & set(b_syms) if is_specific_symbol_key(k))
            if not eq_basis and not sym_keys:
                continue  # PC6: 工程の型だけの一致は共有に数えない
            basis: list[dict] = []
            if eq_basis:
                basis.append({
                    "kind": schema.BASIS_EQUATION,
                    "text": schema.BASIS_EQUATION_TEXT,
                    "equations": [
                        {"a": a_labels.get(x, ""), "b": b_labels.get(y, "")}
                        for x, y in eq_basis[: schema.BASIS_ITEMS_MAX]
                    ],
                })
            if sym_keys:
                basis.append({
                    "kind": schema.BASIS_SYMBOL,
                    "text": schema.BASIS_SYMBOL_TEXT,
                    "symbols": [a_syms[k] for k in sym_keys[: schema.BASIS_ITEMS_MAX]],
                })
            shared_verbs = [
                v for v in (ma.get("process_verbs") or []) if v in set(mb.get("process_verbs") or [])
            ]
            pairs_found.append((
                0 if eq_basis else 1,
                -(len(eq_basis) * 4 + len(sym_keys)),
                ia,
                {
                    "a": _module_out(ma),
                    "b": _module_out(mb),
                    "basis": basis,
                    "shared_operations": shared_verbs,
                },
            ))
            paired_a.add(ia)
            paired_b.add(ib)
    pairs_found.sort(key=lambda row: (row[0], row[1], row[2]))
    # 1 つのモジュールが相手側の多くのモジュールと組になるときは、根拠の強い順に上限まで（総当たりを並べない）。
    per_a: dict[str, int] = {}
    per_b: dict[str, int] = {}
    both = []
    for row in pairs_found:
        item = row[3]
        kb = item["b"]["module_key"] or item["b"]["label"]
        ka = item["a"]["module_key"] or item["a"]["label"]
        if per_a.get(ka, 0) >= schema.PARTNERS_PER_ITEM_MAX or per_b.get(kb, 0) >= schema.PARTNERS_PER_ITEM_MAX:
            continue
        per_a[ka] = per_a.get(ka, 0) + 1
        per_b[kb] = per_b.get(kb, 0) + 1
        both.append(item)
    a_only = [_module_out(m) for i, (m, _, _) in enumerate(a_info) if i not in paired_a]
    b_only = [_module_out(m) for i, (m, _, _) in enumerate(b_info) if i not in paired_b]
    facts: list[str] = []
    for side in (side_a, side_b):
        if side.modules is None:
            facts.append(schema.FACT_NO_PROCEDURES_TEMPLATE.format(title=side.title or "この論文"))
    if not both and side_a.modules is not None and side_b.modules is not None:
        facts.append(schema.FACT_NO_SHARED_PROCEDURES)
    return {
        "both": both[: schema.BOTH_PROCEDURES_MAX_ITEMS],
        "both_truncated": len(both) > schema.BOTH_PROCEDURES_MAX_ITEMS,
        "a_only": a_only[: schema.ONE_SIDE_MAX_ITEMS],
        "a_only_truncated": len(a_only) > schema.ONE_SIDE_MAX_ITEMS,
        "b_only": b_only[: schema.ONE_SIDE_MAX_ITEMS],
        "b_only_truncated": len(b_only) > schema.ONE_SIDE_MAX_ITEMS,
        "facts": facts,
    }


# ---------------------------------------------------------------------------
# 共通ライブラリ（確定済み → 候補）
# ---------------------------------------------------------------------------


def linked_entries_index(link_rows: list[dict]) -> dict:
    """``{(要素の型, document_id, 要素の ID): {entry_id: entry}}``。"""
    out: dict = {}
    for row in link_rows or []:
        key = (row.get("element_type"), row.get("document_id"), row.get("element_id"))
        out.setdefault(key, {})[row.get("entry_id")] = row
    return out


def compare_library(side_a: Side, side_b: Side, link_rows: list[dict], *, element_labels: dict) -> dict:
    """両方の論文がリンクしている共通部品（確定済み → 候補）。"""
    by_entry: dict[str, dict] = {}
    for row in link_rows or []:
        entry = by_entry.setdefault(row["entry_id"], {"row": row, "a": [], "b": [], "a_ok": False, "b_ok": False})
        side = "a" if row.get("document_id") == side_a.document_id else "b" if row.get("document_id") == side_b.document_id else ""
        if not side:
            continue
        label = element_labels.get((row.get("element_type"), row.get("document_id"), row.get("element_id"))) or ""
        if label and label not in entry[side]:
            entry[side].append(label)
        if row.get("link_status") == "confirmed":
            entry[f"{side}_ok"] = True
    confirmed: list[dict] = []
    candidate: list[dict] = []
    hidden_proximity = False
    for entry_id, entry in by_entry.items():
        sides_present = {
            r.get("document_id") for r in link_rows if r.get("entry_id") == entry_id
        }
        if side_a.document_id not in sides_present or side_b.document_id not in sides_present:
            continue
        row = entry["row"]
        entry_links = [
            {"mapping_justification": r.get("link_justification")}
            for r in link_rows if r.get("entry_id") == entry_id
        ]
        if lib_schema.is_proximity_only_candidate(row, entry_links):
            hidden_proximity = True  # CL4: 本文の近さだけの候補は既定で出さない（ライブラリの一覧と同じ）
            continue
        if not entry["a"] and not entry["b"]:
            continue
        item = {
            "entry_id": entry_id,
            "name": row.get("name") or "",
            "entry_type_label": lib_schema.entry_type_label(row.get("entry_type") or ""),
            "justification_label": lib_schema.justification_label(row.get("mapping_justification") or ""),
            "a_items": entry["a"][: schema.BASIS_ITEMS_MAX],
            "b_items": entry["b"][: schema.BASIS_ITEMS_MAX],
        }
        if row.get("review_status") == "confirmed" and entry["a_ok"] and entry["b_ok"]:
            confirmed.append(item)
        else:
            candidate.append(item)
    confirmed.sort(key=lambda x: x["name"])
    candidate.sort(key=lambda x: x["name"])
    return {
        "confirmed_label": schema.LIBRARY_CONFIRMED_LABEL,
        "candidate_label": schema.LIBRARY_CANDIDATE_LABEL,
        "confirmed": confirmed,
        "candidate": candidate,
        "facts": [lib_schema.PROXIMITY_ONLY_HIDDEN_FACT] if hidden_proximity else [],
    }


# ---------------------------------------------------------------------------
# 語（概念）の重なり（§9・IK-1420）
# ---------------------------------------------------------------------------


def _domain_label(name: str, domain_key: str) -> str:
    try:
        from core.atlas_state import learner_domain_label

        return learner_domain_label(name, domain_key)
    except Exception:  # noqa: BLE001
        return name if name and name != domain_key else ""


def _placement_side(rows: list[dict]) -> dict:
    from core.landscape import schema as ls_schema

    perspectives: list[str] = []
    provenance: list[str] = []
    for row in rows:
        label = ls_schema.perspective_label(row.get("perspective") or "")
        if label and label not in perspectives:
            perspectives.append(label)
        prov = ls_schema.provenance_label(row.get("status") or "")
        if prov not in provenance:
            provenance.append(prov)
    return {"perspective_labels": perspectives, "provenance_labels": provenance}


def compare_concepts(side_a: Side, side_b: Side, placements: list[dict] | None, atlas: dict | None) -> dict:
    """両方の論文が分野の地図の同じ場所（現行版へ読み替えたノード）に置かれている組（読み時導出・数なし）。

    既存の配置の記録を並べるだけで、新しい判定はしない（PC1・LLM 0 回）。出所（教員確認済み / AI の推定）を
    行ごとに添える。式・記号の一致とは別の事実として区画を分ける。
    """
    placements = placements or []
    atlas = atlas or {}
    facts: list[str] = [schema.FACT_CONCEPTS_ABOUT]
    by_side: dict[str, dict[tuple[str, str], list[dict]]] = {side_a.document_id: {}, side_b.document_id: {}}
    placed = {side_a.document_id: False, side_b.document_id: False}
    unmapped = False
    for row in placements:
        doc = row.get("document_id")
        if doc not in by_side:
            continue
        placed[doc] = True
        node = row.get("current_node_id")
        if not node:
            unmapped = True
            continue
        by_side[doc].setdefault((row.get("domain_key") or "", node), []).append(row)
    items: list[dict] = []
    inferred = False
    for key in sorted(set(by_side[side_a.document_id]) & set(by_side[side_b.document_id])):
        domain_key, node = key
        domain = atlas.get(domain_key) or {}
        label, region_label = (domain.get("nodes") or {}).get(node, ("", ""))
        if not label:
            continue  # 現行版のラベルが引けない（内部 ID を表示名にしない）
        rows_a = by_side[side_a.document_id][key]
        rows_b = by_side[side_b.document_id][key]
        if any(r.get("status") != "confirmed" for r in rows_a + rows_b):
            inferred = True
        items.append({
            "label": label,
            "region_label": region_label,
            "domain_label": _domain_label(domain.get("name") or "", domain_key),
            "a": _placement_side(rows_a),
            "b": _placement_side(rows_b),
        })
    # 概念（領域の中）を先に、領域だけの一致を後に。並びは分野 → 領域 → 名前。
    items.sort(key=lambda x: (not x["region_label"], x["domain_label"], x["region_label"], x["label"]))
    truncated = len(items) > schema.CONCEPTS_MAX_ITEMS
    items = items[: schema.CONCEPTS_MAX_ITEMS]
    for doc, side in ((side_a.document_id, side_a), (side_b.document_id, side_b)):
        if not placed[doc]:
            facts.append(schema.FACT_CONCEPTS_NOT_PLACED_TEMPLATE.format(title=side.title or "この論文"))
    if not items and all(placed.values()):
        facts.append(schema.FACT_CONCEPTS_NONE)
    if inferred:
        facts.append(schema.FACT_CONCEPTS_INFERRED)
    if unmapped:
        facts.append(schema.FACT_CONCEPTS_UNMAPPED)
    if truncated:
        facts.append(schema.FACT_TRUNCATED)
    return {"label": schema.CONCEPTS_LABEL, "both": items, "facts": facts}


# ---------------------------------------------------------------------------
# 全体
# ---------------------------------------------------------------------------


def compare_sides(side_a: Side, side_b: Side, *, link_rows: list[dict] | None = None,
                  element_labels: dict | None = None, same_paper: bool = False,
                  placements: list[dict] | None = None, atlas: dict | None = None) -> dict:
    """2 つの片側から比較の DTO を組み立てる（§4 の契約）。"""
    link_rows = link_rows or []
    linked = linked_entries_index(link_rows)
    facts = [schema.FACT_CLOSED_WORLD, schema.FACT_NOT_IDENTITY]
    if same_paper:
        facts.append(schema.FACT_SAME_PAPER_VERSION)
    equations, pairs = compare_equations(side_a, side_b, linked_entries=linked)
    matched = ({a for a, _ in pairs}, {b for _, b in pairs})
    for index, side in enumerate((side_a, side_b)):
        title = side.title or "この論文"
        if not side.equations:
            facts.append(schema.FACT_NO_EQUATIONS_TEMPLATE.format(title=title))
        elif any(eq.get("reconstructed") and eq.get("equation_id") in matched[index] for eq in side.equations):
            # 一致に効いた式に復元が含まれるときだけ（経路は言わない — Y9）。
            facts.append(schema.FACT_RECONSTRUCTED_TEMPLATE.format(title=title))
        if not side.symbols:
            facts.append(schema.FACT_NO_SYMBOLS_TEMPLATE.format(title=title))
    for key in ("both_truncated", "a_only_truncated", "b_only_truncated"):
        if equations.get(key):
            equations["facts"].append(schema.FACT_TRUNCATED)
            break
    symbols = compare_symbols(side_a, side_b)
    procedures = compare_procedures(side_a, side_b, equation_pairs=pairs)
    for section in (symbols, procedures):
        if any(section.get(k) for k in ("both_truncated", "a_only_truncated", "b_only_truncated")):
            section["facts"].append(schema.FACT_TRUNCATED)
    return {
        "available": True,
        "documents": {
            "a": {"document_id": side_a.document_id, "title": side_a.title},
            "b": {"document_id": side_b.document_id, "title": side_b.title},
        },
        "facts": facts,
        "library": compare_library(side_a, side_b, link_rows, element_labels=element_labels or {}),
        "concepts": compare_concepts(side_a, side_b, placements, atlas),
        "equations": equations,
        "symbols": symbols,
        "procedures": procedures,
    }
