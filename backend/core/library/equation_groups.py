"""式の候補を「結ばれる式の集まり」でまとめる（shared_library_vision_design.md §12.5）。

r9（§12.4）は「一致した部分式」ごとにエントリを立てたので、同じ式の組から別の部分式で
同じ定義が 3 件に分かれ、同じ論文の別の版が同じエントリに 2 回結ばれた。r10 は次のとおり:

1. **全体で 1 回導出する**（:func:`derive_equation_groups`・純関数）: コーパスの live な式すべてに
   ついて、別の論文の式との**最も強い段の一致を 1 つ**選び（骨格 → 記号と添字の塊 → 符号と並び
   を無視 → 一般形でない最も大きい部分式）、その一致を辺にして式を連結成分にまとめる。どの教材
   から段を流しても同じ集まりになる（順序に依存しない）。
2. **1 論文 1 式**: 集まりの中で、同じ論文（``same_paper`` で同じ論文の別の版も同じとみなす）からは
   代表の 1 式だけを結ぶ。代表は段の強さ → 復元由来でない → document_id → 式 ID の順。
3. **名前は「何を定める式か」から**: 代表の式の ``defined_symbols`` の先頭（無ければ左辺）を読める
   文字にして「w(a) を定める式」「P(k) を定める式の一部」。数式は ``$…$`` でエントリの ``summary`` と
   ``body.matched_form_latex`` に持つ。仮の名前であることは ``body.name_provisional`` と ``summary`` の
   一文で示す（名前の接頭辞にしない）。
4. **旧い候補の整理**（:func:`retire_unproduced`）: 誰も判断していない機械由来の式の候補で、
   いまの導出が出さないものを、行を消さずに倒す（エントリ = ``dismissed`` + 印の ``review_note`` /
   リンク = ``rejected`` + evidence に印）。人が判断した行には触らない。印つきで倒した行は、
   同じものを導出がもう一度出したら候補に戻す（:func:`revive_if_machine_retired`）— 機械の整理が
   「再提案しない」に巻き込まれない。

FastAPI・LLM を import しない。``DELETE FROM`` を書かない（CL9）。
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional

from . import schema

logger = logging.getLogger(__name__)

#: 規則の版（evidence に残す）。
EQUATION_GROUP_RULE_VERSION = "r10"
#: 集まりのエントリの ``candidate_key`` の接頭辞（r9 の ``cand|eq|{digest}`` とは別の名前空間）。
GROUP_KEY_PREFIX = "g"
#: 機械が整理した行の印（エントリの ``review_note`` / リンクの evidence の ``basis``）。人の判断と
#: 区別するために使い、印の無い ``dismissed`` / ``rejected`` には触らない。
MACHINE_RETIRED_NOTE = (
    "式の候補の規則を改めたため、機械が候補から外しました（人の判断ではありません。記録は残しています）。"
)
MACHINE_RETIRED_BASIS = "rule_retired"
#: 仮の名前であることを言う一文（エントリの summary の先頭）。
PROVISIONAL_SUMMARY = "機械が式の形から付けた仮の名前です。確定するときに、何の式かが分かる名前に直してください。"
#: 名前に使う記号の読める形の上限。
NAME_SYMBOL_MAX_CHARS = 24
#: 名前の末尾（段が部分式なら「の一部」）。
NAME_SUFFIX_WHOLE = " を定める式"
NAME_SUFFIX_PART = " を定める式の一部"
NAME_FALLBACK = "式の形の一致"

_TIER_RANK = {tier: rank for rank, tier in enumerate(schema.EQUATION_MATCH_TIERS)}


@dataclass
class Match:
    """1 つの式の最も強い一致（自分の側の材料だけ）。"""

    tier: str
    result: Any
    text: str  # 部分式の段のときの自分の側の書き方（それ以外は空）
    partners: list[str] = field(default_factory=list)  # 相手の式のキー


@dataclass
class Group:
    key: str
    tier: str
    members: list[tuple[dict, Match, int]]  # (式, 一致, 形の番号)
    papers: list[str]
    name: str
    summary: str
    matched_form_latex: str


def equation_key(eq: dict) -> str:
    return f"{eq['document_id']}|{eq['equation_id']}"


def paper_keys(documents: dict[str, dict], same_paper: Callable[[dict, dict], bool]) -> dict[str, str]:
    """``{document_id: 論文のキー}``（同じ論文の別の版は同じキー。並び順に依存しない）。"""
    ids = sorted(documents)
    parent = {d: d for d in ids}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            try:
                if same_paper(documents[a], documents[b]):
                    ra, rb = find(a), find(b)
                    if ra != rb:
                        parent[max(ra, rb)] = min(ra, rb)
            except Exception:  # noqa: BLE001 — 判定できなければ別の論文として扱う
                continue
    return {d: find(d) for d in ids}


def _best_match(
    eq: dict,
    *,
    paper_of: dict[str, str],
    whole_index: dict[str, dict[str, list[dict]]],
    sub_index: dict[str, list[dict]],
    subexpressions_of: Callable[[dict], list],
    is_substantial: Callable[[Any], bool],
) -> Optional[Match]:
    own_paper = paper_of.get(eq["document_id"], eq["document_id"])

    def partners_for(candidates: Iterable[dict], skeleton_text: str) -> list[str]:
        out = []
        for other in candidates or ():
            if paper_of.get(other["document_id"], other["document_id"]) == own_paper:
                continue
            if other["_skel_text"].get(skeleton_text) is None:
                continue
            out.append(equation_key(other))
        return sorted(set(out))

    for tier in (
        schema.MATCH_TIER_SKELETON,
        schema.MATCH_TIER_SYMBOL_UNIT,
        schema.MATCH_TIER_SIGN_INSENSITIVE,
    ):
        result = eq["tiers"].get(tier)
        if result is None or not is_substantial(result) or eq.get("generic_whole"):
            continue
        partners = partners_for(whole_index.get(tier, {}).get(result.digest), result.skeleton)
        if partners:
            return Match(tier=tier, result=result, text="", partners=partners)
    for sub in subexpressions_of(eq):
        partners = partners_for(sub_index.get(sub.result.digest), sub.result.skeleton)
        if partners:
            return Match(
                tier=schema.MATCH_TIER_SUBEXPRESSION, result=sub.result, text=sub.text, partners=partners
            )
    return None


def derive_equation_groups(
    equations: list[dict],
    *,
    paper_of: dict[str, str],
    subexpressions_of: Callable[[dict], list],
    is_substantial: Callable[[Any], bool],
    is_reconstructed: Callable[[dict], bool] = lambda eq: False,
    readable: Callable[[str], str] = lambda text: text,
) -> list[Group]:
    """コーパス全体の式の集まり（純関数・決定論・並び順に依存しない）。

    ``equations`` の各要素は ``identity_candidates._equation_row`` の形（``tiers`` を持つ）。
    """
    eqs = sorted(equations, key=equation_key)
    by_key = {equation_key(eq): eq for eq in eqs}
    whole_index: dict[str, dict[str, list[dict]]] = {}
    sub_index: dict[str, list[dict]] = {}
    for eq in eqs:
        eq["_skel_text"] = {}
        for tier, result in eq["tiers"].items():
            if is_substantial(result) and not eq.get("generic_whole"):
                whole_index.setdefault(tier, {}).setdefault(result.digest, []).append(eq)
                eq["_skel_text"][result.skeleton] = True
        for sub in subexpressions_of(eq):
            sub_index.setdefault(sub.result.digest, []).append(eq)
            eq["_skel_text"][sub.result.skeleton] = True

    matches: dict[str, Match] = {}
    for eq in eqs:
        match = _best_match(
            eq,
            paper_of=paper_of,
            whole_index=whole_index,
            sub_index=sub_index,
            subexpressions_of=subexpressions_of,
            is_substantial=is_substantial,
        )
        if match is not None:
            matches[equation_key(eq)] = match

    parent = {k: k for k in matches}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for key, match in matches.items():
        for partner in match.partners:
            other = matches.get(partner)
            if other is None:
                continue  # 相手の側に一致が無い — 辺は張らない
            if (
                match.tier == schema.MATCH_TIER_SUBEXPRESSION
                and other.tier == schema.MATCH_TIER_SUBEXPRESSION
                and other.result.digest != match.result.digest
            ):
                # 部分式の辺は、相手が**別の部分式**を最も強い一致にしているときは張らない。
                # 片方だけの部分式で結ぶと、別の形どうしが 1 つの集まりに連なる（§12.5 の実測:
                # 潮汐の形 ∇∇Φ∇∇Φ が Horndeski の第 5 項の集まりに入った）。相手の一致が式全体の
                # 段なら張る（式全体が同じ形の相手は、同じ部分式も持つ）。
                continue
            ra, rb = find(key), find(partner)
            if ra != rb:
                parent[max(ra, rb)] = min(ra, rb)

    components: dict[str, list[str]] = {}
    for key in sorted(matches):
        components.setdefault(find(key), []).append(key)

    groups: list[Group] = []
    for members in components.values():
        reps: dict[str, tuple[dict, Match]] = {}
        for key in members:
            eq = by_key[key]
            match = matches[key]
            paper = paper_of.get(eq["document_id"], eq["document_id"])
            rank = (
                _TIER_RANK.get(match.tier, 99),
                1 if is_reconstructed(eq) else 0,
                eq["document_id"],
                eq["equation_id"],
            )
            current = reps.get(paper)
            if current is None or rank < current[2]:
                reps[paper] = (eq, match, rank)
        if len(reps) < 2:
            continue
        chosen = sorted(reps.values(), key=lambda item: item[2])
        digests = sorted({match.result.digest for _eq, match, _rank in chosen})
        form_number = {digest: index + 1 for index, digest in enumerate(digests)}
        lead_eq, lead_match, _ = chosen[0]
        tier = lead_match.tier
        name_eq, name_match = _name_source(chosen, readable=readable)
        key = schema.KEY_SEPARATOR.join(
            (schema.CANDIDATE_KEY_PREFIX, schema.EQUATION_CANDIDATE_KEY_PREFIX, GROUP_KEY_PREFIX, digests[0])
        )
        name = group_name(name_eq, name_match, readable=readable)
        latex = matched_form_latex(lead_eq, lead_match)
        groups.append(
            Group(
                key=key,
                tier=tier,
                members=[(eq, match, form_number[match.result.digest]) for eq, match, _ in chosen],
                papers=sorted(reps),
                name=name,
                summary=f"{PROVISIONAL_SUMMARY}一致した形: ${latex}$" if latex else PROVISIONAL_SUMMARY,
                matched_form_latex=latex,
            )
        )
    groups.sort(key=lambda g: g.key)
    return groups


def matched_form_latex(eq: dict, match: Match) -> str:
    """一致した形の LaTeX（自分の側。部分式ならその部分、式全体なら段 1 の書き方）。"""
    if match.text:
        return match.text
    from core.library import equation_skeleton as _es

    try:
        return _es.render_tokens(_es._base_tokens(eq.get("latex"), eq.get("plain_text")))
    except Exception:  # noqa: BLE001
        return ""


_NAME_FORBIDDEN_CHARS = set("+=/·,; ")


def _symbol_base(readable_text: str) -> str:
    base = readable_text.split("(", 1)[0]
    return base.split("_", 1)[0]


def _usable_name_symbol(readable_text: str) -> bool:
    """名前に使える記号か（式の断片 ``q+13ζ`` や長い記述を名前にしない）。"""
    text = readable_text.strip()
    if not text or len(text) > NAME_SYMBOL_MAX_CHARS:
        return False
    head = text.split("(", 1)[0]
    return not any(ch in _NAME_FORBIDDEN_CHARS or ch == "-" for ch in head)


def _name_source(chosen: list, *, readable: Callable[[str], str]) -> tuple[dict, Match]:
    """名前を付ける代表（定める記号が一致した形の中に現れる代表を優先・無ければ先頭）。"""
    for eq, match, _rank in chosen:
        symbol = readable(_defined_symbol_latex(eq, lhs_fallback=False))
        if not _usable_name_symbol(symbol):
            continue
        form = readable(matched_form_latex(eq, match))
        if _symbol_base(symbol) and _symbol_base(symbol) in form:
            return eq, match
    return chosen[0][0], chosen[0][1]


def _defined_symbol_latex(eq: dict, *, lhs_fallback: bool = True) -> str:
    symbol = str(eq.get("defined_symbol") or "").strip()
    if symbol or not lhs_fallback:
        return symbol
    from core.library import equation_skeleton as _es

    try:
        tokens = _es._base_tokens(eq.get("latex"), eq.get("plain_text"))
    except Exception:  # noqa: BLE001
        return ""
    if "=" not in tokens:
        return ""
    lhs = tokens[: tokens.index("=")]
    return _es.render_tokens(lhs)


def group_name(eq: dict, match: Match, *, readable: Callable[[str], str]) -> str:
    """「何を定める式か」から付けた仮の名前（数式の字句を空白で区切った LaTeX を入れない）。"""
    symbol = readable(_defined_symbol_latex(eq, lhs_fallback=False)).strip()
    form = readable(matched_form_latex(eq, match))
    if (
        match.tier == schema.MATCH_TIER_SUBEXPRESSION
        and _usable_name_symbol(symbol)
        and _symbol_base(symbol) not in form
    ):
        symbol = ""  # 部分式に現れない記号を名前にしない（何の一部かが読めない）
    if not _usable_name_symbol(symbol):
        symbol = readable(_defined_symbol_latex({**eq, "defined_symbol": ""})).strip()
    if not _usable_name_symbol(symbol):
        return NAME_FALLBACK
    suffix = NAME_SUFFIX_PART if match.tier == schema.MATCH_TIER_SUBEXPRESSION else NAME_SUFFIX_WHOLE
    return f"{symbol}{suffix}"


def group_digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------------------
# DB（読み出し・機械の整理・復帰）。書き込みは状態遷移だけで DELETE は無い（CL9）。
# ---------------------------------------------------------------------------

_DOCUMENTS_WITH_EQUATIONS_SQL = """
    SELECT d.id::text, d.title, d.filename, d.source_url, d.source_path
      FROM documents d
     WHERE EXISTS (SELECT 1 FROM knowledge_equations_live e WHERE e.document_id = d.id)
"""


def load_document_identities(session: Any) -> dict[str, dict]:
    """``{document_id: {title, filename, source_url, source_path}}``（式を持つ教材だけ）。"""
    from sqlalchemy import text as sa_text

    rows = session.execute(sa_text(_DOCUMENTS_WITH_EQUATIONS_SQL)).fetchall()
    out: dict[str, dict] = {}
    for row in rows:
        if len(row) < 5:
            continue
        out[str(row[0])] = {
            "title": row[1], "filename": row[2], "source_url": row[3], "source_path": row[4],
        }
    return out


def produced_link_keys(groups: list[Group]) -> set[tuple[str, str, str]]:
    """導出が出す ``(candidate_key, document_id, 式 ID)`` の集合。"""
    return {
        (group.key, eq["document_id"], eq["equation_id"])
        for group in groups
        for eq, _match, _form in group.members
    }


def retire_unproduced(
    session: Any,
    groups: list[Group],
    *,
    attached: Optional[set[tuple[str, str, str]]] = None,
) -> dict:
    """いまの導出が出さない、誰も判断していない機械由来の式の候補を倒す（行は消さない）。

    - エントリ: ``entry_type='equation'`` ・``review_status='candidate'`` ・``decided_by IS NULL`` ・
      ``mapping_justification='skeleton_match'`` ・``candidate_key`` が ``cand|eq|`` で始まり、いまの
      導出のキーに無く、**人が判断したリンクを 1 本も持たない**もの → ``dismissed`` + 印の
      ``review_note``。
    - リンク: ``instance_element_type='equation'`` ・``status='candidate'`` ・``decided_by IS NULL`` ・
      ``skeleton_match`` で、いまの導出の ``(キー, 論文, 式)`` に無いもの → ``rejected`` + evidence に印。
      ``attached``（``(エントリ id, 論文, 式)``・:func:`derive_entry_attachments` が出す現れ方の候補）
      にあるリンクは倒さない（§12.9）。

    Returns:
        ``{"entries_retired": bool, "links_retired": bool}``（件数は画面に出さないので真偽だけ）。
    """
    from sqlalchemy import text as sa_text

    keys = sorted({group.key for group in groups})
    produced = produced_link_keys(groups)
    entry_rows = session.execute(
        sa_text(
            """
            SELECT e.id::text, e.candidate_key
              FROM library_entries e
             WHERE e.entry_type = :equation
               AND e.review_status = :candidate
               AND e.decided_by IS NULL
               AND e.mapping_justification = :skeleton
               AND e.candidate_key LIKE 'cand|eq|%'
               AND NOT EXISTS (
                   SELECT 1 FROM element_identity_links l
                    WHERE l.shared_part_id = e.id AND l.decided_by IS NOT NULL
               )
            """
        ),
        {
            "equation": schema.ENTRY_TYPE_EQUATION,
            "candidate": schema.REVIEW_STATUS_CANDIDATE,
            "skeleton": schema.JUSTIFICATION_SKELETON,
        },
    ).fetchall()
    retire_entries = [str(row[0]) for row in entry_rows if str(row[1] or "") not in keys]
    if retire_entries:
        session.execute(
            sa_text(
                """
                UPDATE library_entries
                   SET review_status = :dismissed, review_note = :note,
                       decided_at = now(), updated_at = now()
                 WHERE id = ANY(CAST(:ids AS uuid[]))
                   AND review_status = :candidate AND decided_by IS NULL
                """
            ),
            {
                "dismissed": schema.REVIEW_STATUS_DISMISSED,
                "note": MACHINE_RETIRED_NOTE,
                "ids": retire_entries,
                "candidate": schema.REVIEW_STATUS_CANDIDATE,
            },
        )
    link_rows = session.execute(
        sa_text(
            """
            SELECT l.id::text, e.candidate_key, l.instance_document_id::text, l.instance_element_id,
                   l.shared_part_id::text
              FROM element_identity_links l
              JOIN library_entries e ON e.id = l.shared_part_id
             WHERE l.instance_element_type = 'equation'
               AND l.status = 'candidate'
               AND l.decided_by IS NULL
               AND l.mapping_justification = :skeleton
            """
        ),
        {"skeleton": schema.JUSTIFICATION_SKELETON},
    ).fetchall()
    retire_links = [
        str(row[0])
        for row in link_rows
        if (str(row[1] or ""), str(row[2] or ""), str(row[3] or "")) not in produced
        and (str(row[4] if len(row) > 4 else "") or "", str(row[2] or ""), str(row[3] or ""))
        not in (attached or set())
    ]
    if retire_links:
        session.execute(
            sa_text(
                """
                UPDATE element_identity_links
                   SET status = 'rejected', decided_at = now(), updated_at = now(),
                       evidence = COALESCE(evidence, '[]'::jsonb) || CAST(:mark AS jsonb)
                 WHERE id = ANY(CAST(:ids AS uuid[]))
                   AND status = 'candidate' AND decided_by IS NULL
                """
            ),
            {"ids": retire_links, "mark": _machine_mark_json()},
        )
    return {"entries_retired": bool(retire_entries), "links_retired": bool(retire_links)}


def _machine_mark_json() -> str:
    import json

    return json.dumps(
        [{"basis": MACHINE_RETIRED_BASIS, "rule_version": EQUATION_GROUP_RULE_VERSION,
          "note": MACHINE_RETIRED_NOTE}],
        ensure_ascii=False,
    )


def is_machine_retired_entry(entry: Optional[dict]) -> bool:
    return bool(
        entry
        and entry.get("review_status") == schema.REVIEW_STATUS_DISMISSED
        and not entry.get("decided_by")
        and str(entry.get("review_note") or "") == MACHINE_RETIRED_NOTE
    )


def is_machine_retired_link(link: Optional[dict]) -> bool:
    if not link or link.get("status") != "rejected" or link.get("decided_by"):
        return False
    for item in link.get("evidence") or ():
        if isinstance(item, dict) and item.get("basis") == MACHINE_RETIRED_BASIS:
            return True
    return False


def revive_entry(session: Any, entry_id: str) -> None:
    """機械が倒したエントリを候補に戻す（導出がもう一度出したとき。人の判断の行には触らない）。"""
    from sqlalchemy import text as sa_text

    session.execute(
        sa_text(
            """
            UPDATE library_entries
               SET review_status = :candidate, review_note = '', decided_at = NULL, updated_at = now()
             WHERE id = CAST(:id AS uuid) AND review_status = :dismissed
               AND decided_by IS NULL AND review_note = :note
            """
        ),
        {
            "candidate": schema.REVIEW_STATUS_CANDIDATE,
            "dismissed": schema.REVIEW_STATUS_DISMISSED,
            "id": entry_id,
            "note": MACHINE_RETIRED_NOTE,
        },
    )


def revive_link(session: Any, link_id: str) -> None:
    """機械が倒したリンクを候補に戻す（印は evidence から外す）。"""
    from sqlalchemy import text as sa_text

    session.execute(
        sa_text(
            """
            UPDATE element_identity_links
               SET status = 'candidate', decided_at = NULL, updated_at = now(),
                   evidence = COALESCE((
                       SELECT jsonb_agg(item) FROM jsonb_array_elements(evidence) item
                        WHERE item->>'basis' IS DISTINCT FROM :basis
                   ), '[]'::jsonb)
             WHERE id = CAST(:id AS uuid) AND status = 'rejected' AND decided_by IS NULL
            """
        ),
        {"id": link_id, "basis": MACHINE_RETIRED_BASIS},
    )


# ---------------------------------------------------------------------------
# 既存の部品への「現れ方」の候補（§12.9・IK-1290）
# ---------------------------------------------------------------------------
#
# 集まりのキーは一致した形の digest から作るので、後から来た論文の式が加わると集まりの
# キーが変わり、確定済みのエントリ（古いキー）に辿り着けなかった（人が確定した式は blocked で
# 外れ、残りが 1 論文になって集まりも立たない）。ここでは集まりとは別に、**成立済みのエントリに
# 結ばれている式の一致形**（確定済みリンクの式・集まりが出した候補リンクの式）と骨格の段で
# 一致する式を、そのエントリへのリンク候補にする。エントリは増やさない（CL3 はエントリの
# 成立条件であって、成立済みのエントリへ 3 本目を足すことを妨げない）。
#
# - 一致形の材料はリンクの evidence の段（式全体の段 → その段の digest / 部分式の段 → 記録した
#   部分式の digest。部分式の歯止めはそのまま）。段の記録の無い人のリンク（W層で手で結んだ式）は
#   式全体の骨格を一致形とみなす。
# - **現れ方の候補から一致形を作らない**（候補が候補を呼ぶ連鎖を作らない）。人が確定したら一致形になる。
# - 1 論文 1 式（同じ論文の別の版を含む）。そのエントリに同じ論文のリンクが既にあれば
#   （候補・確定・人の見送りのいずれでも）足さない。機械が整理した印のリンクは判断に数えない。
# - 人が別の部品に確定した式には足さない（集まりの規則と同じ）。

#: evidence に残す部分式の書き方の長さ（``identity_candidates.EQUATION_SUBEXPRESSION_EVIDENCE_MAX_CHARS``
#: と同じ値。切り詰められた書き方は前方一致で照らす）。
SUBEXPRESSION_EVIDENCE_PREFIX_CHARS = 200
#: 現れ方の候補の evidence の印（一致形の材料から外すため）。
ATTACHED_TO_ENTRY_KEY = "attached_to_entry"
_WHOLE_TIERS = (
    schema.MATCH_TIER_SKELETON,
    schema.MATCH_TIER_SYMBOL_UNIT,
    schema.MATCH_TIER_SIGN_INSENSITIVE,
)


@dataclass
class Attachment:
    """成立済みのエントリへの現れ方の候補 1 件（自分の側の材料だけ）。"""

    entry_id: str
    eq: dict
    tier: str
    result: Any
    text: str  # 部分式の段のときの自分の側の書き方


def _is_attachment_evidence(evidence: Iterable[Any]) -> bool:
    return any(isinstance(item, dict) and item.get(ATTACHED_TO_ENTRY_KEY) for item in evidence or ())


def _link_tier_and_sub(evidence: Iterable[Any]) -> tuple[str, str]:
    for item in evidence or ():
        if isinstance(item, dict) and item.get("match_tier"):
            return str(item.get("match_tier") or ""), str(item.get("subexpression") or "")
    return "", ""


def entry_forms(
    links: Iterable[dict],
    *,
    equations: dict[str, dict],
    subexpressions_of: Callable[[dict], list],
    is_substantial: Callable[[Any], bool],
) -> dict[tuple, set[str]]:
    """``{一致形のキー: {エントリ id}}``。

    ``links`` の各要素は ``{entry_id, document_id, equation_id, status, evidence}``（候補と確定の
    リンクだけを渡す）。現れ方の候補（:data:`ATTACHED_TO_ENTRY_KEY`）は確定済みのときだけ使う。
    """
    out: dict[tuple, set[str]] = {}
    for link in links:
        status = str(link.get("status") or "")
        evidence = link.get("evidence") or []
        if status not in ("confirmed", "candidate"):
            continue
        if status != "confirmed" and _is_attachment_evidence(evidence):
            continue
        eq = equations.get(f"{link.get('document_id')}|{link.get('equation_id')}")
        if eq is None:
            continue
        tier, sub_text = _link_tier_and_sub(evidence)
        entry_id = str(link.get("entry_id") or "")
        if tier == schema.MATCH_TIER_SUBEXPRESSION:
            if not sub_text:
                continue
            for sub in subexpressions_of(eq):
                if sub.text == sub_text or (
                    len(sub_text) >= SUBEXPRESSION_EVIDENCE_PREFIX_CHARS and sub.text.startswith(sub_text)
                ):
                    out.setdefault(("s", sub.result.digest), set()).add(entry_id)
                    break
            continue
        if eq.get("generic_whole"):
            continue
        whole = tier if tier in _WHOLE_TIERS else schema.MATCH_TIER_SKELETON
        result = (eq.get("tiers") or {}).get(whole)
        if result is not None and is_substantial(result):
            out.setdefault(("w", whole, result.digest), set()).add(entry_id)
    return out


def derive_entry_attachments(
    equations: list[dict],
    *,
    forms: dict[tuple, set[str]],
    paper_of: dict[str, str],
    entry_links: dict[str, list[dict]],
    equation_links: dict[str, list[dict]],
    subexpressions_of: Callable[[dict], list],
    is_substantial: Callable[[Any], bool],
    is_reconstructed: Callable[[dict], bool] = lambda eq: False,
) -> list[Attachment]:
    """成立済みのエントリへの現れ方の候補（純関数・決定論・並び順に依存しない）。

    ``entry_links``: ``{entry_id: [{document_id, equation_id, status, decided_by, evidence}]}``
    （状態を問わず）。``equation_links``: ``{式のキー: [{entry_id, status, ...}]}``。
    """
    if not forms:
        return []
    papers_of_entry: dict[str, set[str]] = {}
    for entry_id, links in entry_links.items():
        for link in links:
            if is_machine_retired_link(link):
                continue
            doc = str(link.get("document_id") or "")
            papers_of_entry.setdefault(entry_id, set()).add(paper_of.get(doc, doc))
    best: dict[tuple[str, str], tuple[tuple, Attachment]] = {}
    for eq in sorted(equations, key=equation_key):
        key = equation_key(eq)
        own_links = equation_links.get(key, [])
        confirmed_elsewhere = {
            str(l.get("entry_id") or "") for l in own_links if l.get("status") == "confirmed"
        }
        linked_entries = {
            str(l.get("entry_id") or "") for l in own_links if not is_machine_retired_link(l)
        }
        paper = paper_of.get(eq["document_id"], eq["document_id"])
        found: dict[str, tuple[str, Any, str]] = {}
        if not eq.get("generic_whole"):
            for tier in _WHOLE_TIERS:
                result = (eq.get("tiers") or {}).get(tier)
                if result is None or not is_substantial(result):
                    continue
                for entry_id in forms.get(("w", tier, result.digest), ()):
                    found.setdefault(entry_id, (tier, result, ""))
        if any(k[0] == "s" for k in forms):
            for sub in subexpressions_of(eq):
                for entry_id in forms.get(("s", sub.result.digest), ()):
                    found.setdefault(entry_id, (schema.MATCH_TIER_SUBEXPRESSION, sub.result, sub.text))
        for entry_id, (tier, result, text) in found.items():
            if entry_id in linked_entries:
                continue  # その部品に既に結ばれている（候補・確定・人の見送り）
            if confirmed_elsewhere - {entry_id}:
                continue  # 人が別の部品に確定した式
            if paper in papers_of_entry.get(entry_id, set()):
                continue  # 1 論文 1 式（同じ論文の別の版を含む）
            rank = (
                _TIER_RANK.get(tier, 99),
                1 if is_reconstructed(eq) else 0,
                eq["document_id"],
                eq["equation_id"],
            )
            slot = (entry_id, paper)
            current = best.get(slot)
            if current is None or rank < current[0]:
                best[slot] = (rank, Attachment(entry_id=entry_id, eq=eq, tier=tier, result=result, text=text))
    return [item for _rank, item in sorted(best.values(), key=lambda pair: (pair[1].entry_id, pair[0]))]


def attachment_link_keys(attachments: Iterable[Attachment]) -> set[tuple[str, str, str]]:
    """``(entry_id, document_id, 式 ID)``（:func:`retire_unproduced` が倒さない現れ方の候補）。"""
    return {(a.entry_id, a.eq["document_id"], a.eq["equation_id"]) for a in attachments}
