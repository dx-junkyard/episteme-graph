"""TeX archive parsing for the document pipeline.

This module converts an arXiv-style ``.tar.gz`` source bundle into the same
``DocumentStructureResult`` shape produced by the PDF document-structure agent.
It intentionally reads archive members in memory instead of extracting them to
disk.
"""
from __future__ import annotations

import io
import os
import posixpath
import re
import tarfile
import unicodedata
import zlib
from dataclasses import dataclass

from episteme_graph.agents.document_structure.schema import (
    DocumentMetadata,
    DocumentStructureResult,
    Section,
    TypedBlock,
)
from episteme_graph.agents.document_structure.author_extraction import (
    extract_authors_from_tex,
)

_TEX_EXT = ".tex"
_BIB_EXT = ".bib"
_STY_EXT = ".sty"
_USEPACKAGE_RE = re.compile(r"\\usepackage\s*(?:\[[^\]]*\])?\s*\{([^{}]+)\}")
_MAX_ARCHIVE_BYTES = 100 * 1024 * 1024
_MAX_MEMBER_BYTES = 10 * 1024 * 1024
#: tar を走査するときに読み進めてよい展開後バイト数の上限（gzip 爆弾で CPU を焼かない）。
#: 個々の member は :data:`_MAX_MEMBER_BYTES` で縛る。ここは「読み飛ばし」も含めた総量。
_MAX_TAR_SCAN_BYTES = 200 * 1024 * 1024
#: tar に並べてよい member 数の上限（ヘッダだけの爆弾で TarInfo を溜め込まない）。
_MAX_ARCHIVE_MEMBERS = 5_000
_MAX_EXPANDED_CHARS = 2_000_000
_INPUT_RE = re.compile(r"\\(?:input|include)\s*\{([^}]+)\}")
_BRACED_ARG = r"((?:[^{}]|\{[^{}]*\})*)"
_SECTION_RE = re.compile(
    rf"\\(?P<section_cmd>section|subsection|subsubsection)(?P<section_star>\*?)\s*(?:\[[^\]]*\])?\s*\{{(?P<section_title>{_BRACED_ARG})\}}"
)
#: ``\\paragraph{見出し}``（段落見出し — 節にはしない）と ``\\appendix``（以降の節は付録）。
_PARAGRAPH_RE = re.compile(
    rf"\\(?P<paragraph_cmd>paragraph|subparagraph)\*?\s*(?:\[[^\]]*\])?\s*\{{(?P<paragraph_title>{_BRACED_ARG})\}}"
)
_PARAGRAPH_LABEL_TAIL_RE = re.compile(
    rf"\\(?:sub)?paragraph\*?\s*(?:\[[^\]]*\])?\s*\{{{_BRACED_ARG}\}}\s*$"
)
_APPENDIX_CMD_RE = re.compile(r"\\(?P<appendix_cmd>appendix)\b(?!\s*\{)")
#: 本文ではない後付け（謝辞・資金・参考文献）。役割判定・主張採否の母集合に入れない。
_BACK_MATTER_ENV_RE = re.compile(
    r"\\begin\s*\{(?P<back_env>acknowledgments|acknowledgements|acknowledgment|acknowledgement|thebibliography)\}"
)
_BACK_MATTER_TITLE_RE = re.compile(
    r"^\s*(?:acknowledge?ments?|funding|funding\s+information|financial\s+support|謝辞)\s*[.:]?\s*$",
    re.IGNORECASE,
)
_BLOCK_ENV_RE = re.compile(
    r"\\begin\{(?P<env>equation\*?|align\*?|eqnarray\*?|gather\*?|multline\*?|flalign\*?|alignat\*?|figure\*?|table\*?)\}"
    r"(?P<env_body>.*?)"
    r"\\end\{(?P=env)\}",
    re.DOTALL,
)
# ``$$`` は直前が空白・行頭・句読点のときだけ表示数式の開始とみなす（``$h$$\\ldef$$H_0$`` の
# ように隣接するインライン数式の継ぎ目を表示数式と読み違えると、段落が数式の途中で割れる）。
_DISPLAY_MATH_RE = re.compile(r"(?P<display_math>(?<![^\s:.,;(])\$\$.*?\$\$|\\\[.*?\\\])", re.DOTALL)
_CAPTION_RE = re.compile(r"\\caption(?:\[[^\]]*\])?\{([^{}]+)\}", re.DOTALL)
_LABEL_RE = re.compile(r"\\label\s*\{([^{}]+)\}")
_REF_RE = re.compile(r"\\(?:ref|eqref|autoref|cref|Cref)\s*\{([^{}]+)\}")
_CITE_RE = re.compile(r"\\(?:cite|citep|citet|citealp|citealt|citeauthor|citeyear)\*?(?:\[[^\]]*\]){0,2}\s*\{([^{}]+)\}")
_BIB_ENTRY_RE = re.compile(r"@(?P<entry_type>[A-Za-z]+)\s*\{\s*(?P<key>[^,\s]+)\s*,(?P<body>.*?)(?=^@\w+\s*\{|\Z)", re.DOTALL | re.MULTILINE)
_BIB_FIELD_RE = re.compile(r"(?P<field>[A-Za-z][A-Za-z0-9_-]*)\s*=\s*(?P<value>\{(?:[^{}]|\{[^{}]*\})*\}|\"[^\"]*\"|[^,\n]+)", re.DOTALL)
_ABSTRACT_RE = re.compile(r"\\begin\{abstract\}(.*?)\\end\{abstract\}", re.DOTALL)
_TITLEPAGE_RE = re.compile(r"\\begin\{titlepage\}(.*?)\\end\{titlepage\}", re.DOTALL)
_COMMAND_WITH_ARG_RE = re.compile(r"\\[a-zA-Z@]+\*?(?:\[[^\]]*\])?\{([^{}]*)\}")
_COMMAND_RE = re.compile(r"\\[a-zA-Z@]+\*?(?:\[[^\]]*\])?")
_CONTROL_SEQUENCE_RE = re.compile(r"\\(?:[A-Za-z@]+|.)")
_MATH_LAYOUT_COMMAND_RE = re.compile(r"\\hspace\*?\s*\{[^{}]*\}")
_MATH_REF_COMMAND_RE = re.compile(r"\\(?P<cmd>eqref|ref|autoref|cref|Cref)\s*\{(?P<key>[^{}]+)\}")
_MACRO_DEF_COMMANDS = ("def", "gdef", "edef", "xdef")
_NEWCOMMAND_NAMES = ("newcommand", "renewcommand", "providecommand")
_MAX_SIMPLE_MACROS = 600
_MAX_MACRO_EXPANSION_PASSES = 8
_ALIGNMENT_ENVS = {"align", "eqnarray", "gather", "multline", "flalign", "alignat"}
_MATH_ENV_BASE = _ALIGNMENT_ENVS | {
    "equation", "flalign", "alignat", "math", "displaymath", "split",
}
_TEX_ENV_TOKEN_RE = re.compile(
    r"\\(?P<kind>begin|end)\s*\{(?P<env>[A-Za-z*]+)\}"
)


@dataclass(frozen=True)
class TexMacro:
    name: str
    replacement: str
    arg_count: int = 0
    #: ``\\def\\SU(2){…}`` のように、命令名の直後に決まった文字列を要求する定義の、その文字列
    #: （引数は取らない。一致しないときは展開しない — IK-1382）。
    delimiter: str = ""


@dataclass(frozen=True)
class TexArchiveSource:
    source_file: str
    expanded_tex: str
    title: str | None
    authors: list[str]
    bibliography: dict[str, dict]


def build_structure_from_tex_archive(
    archive_bytes: bytes,
    *,
    document_id: str,
    source_file: str,
    cartridge_id: str | None = None,
) -> DocumentStructureResult:
    """Build a pipeline document structure from a gzipped tar TeX bundle."""
    source = load_tex_archive(archive_bytes, source_file=source_file)
    recovery: dict = {}
    blocks, sections = _tex_to_blocks_and_sections(
        source.expanded_tex,
        document_id,
        bibliography=source.bibliography,
        recovery=recovery,
        title=source.title,
    )
    author_result = extract_authors_from_tex(source.expanded_tex)
    # 環境の別名マクロ（``\\be`` / ``\\beqa``）を戻した版で数式を数える（ブロック化と同じ見え方）。
    structural_tex = _expand_structural_aliases(
        _drop_macro_definitions(source.expanded_tex)[0], _extract_simple_macros(source.expanded_tex)
    )
    unclosed_math_environments = _detect_unclosed_math_environments(structural_tex)
    # Issue #420: compute the TeX equation inventory at ingest from the expanded
    # source and persist it on the metadata (display math counts + symbolic
    # labels), so downstream completeness / coverage can detect TeX math without
    # re-storing the large source.
    tex_equation_inventory = _compute_tex_equation_inventory(structural_tex)
    source_bytes = len(source.expanded_tex.encode("utf-8"))
    authors = [_tex_accents(name) for name in (author_result.authors or source.authors)]
    author_extraction = author_result.to_metadata()
    if not author_result.authors and authors:
        author_extraction = {
            "source": "tex_front_matter",
            "confidence": 0.6,
            "needs_review": True,
            "review_reasons": ["tex_author_macro_missing"],
            "candidate_sources": {"tex_front_matter": authors},
        }
    metadata = DocumentMetadata(
        title=source.title,
        authors=authors,
        pages=0,
        parser_reached_eof=True,
        source_bytes_total=source_bytes,
        source_bytes_processed=source_bytes,
        unclosed_math_environments=unclosed_math_environments,
        author_extraction=author_extraction,
        tex_equation_inventory=tex_equation_inventory,
        structure_recovery={"parser_source": "tex_archive", **recovery},
    )
    result = DocumentStructureResult(
        document_id=document_id,
        source_file=source.source_file,
        cartridge_id=cartridge_id,
        metadata=metadata,
        sections=sections,
        blocks=blocks,
    )
    return result


def load_tex_archive(archive_bytes: bytes, *, source_file: str) -> TexArchiveSource:
    if not archive_bytes:
        raise ValueError("empty TeX archive")
    if len(archive_bytes) > _MAX_ARCHIVE_BYTES:
        raise ValueError("TeX archive is too large")

    members, bib_members = _read_archive_members(archive_bytes)
    if not members:
        raise ValueError("TeX archive contains no .tex files")

    main_name = _select_main_tex(members)
    expanded = _expand_inputs(main_name, members, seen=set())
    expanded = _normalize_section_environments(expanded)
    expanded = expanded[:_MAX_EXPANDED_CHARS]
    title_macros = _extract_simple_macros(expanded)
    glossary = _extract_glossary(expanded)
    title_raw = _resolve_glossary(_first_command_argument(expanded, "title"), title_macros, glossary,
                                  used=set(), headings_short=False)
    title = _clean_title(title_raw, title_macros) or _infer_title(expanded, title_macros)
    authors_raw = (_clean_text(_strip_author_notes(_first_command_argument(expanded, "author")))
                   or _infer_authors(expanded))
    authors = _split_authors(authors_raw)
    bibliography = _parse_bibliography(bib_members)
    return TexArchiveSource(
        source_file=f"{source_file}:{main_name}",
        expanded_tex=expanded,
        title=title or None,
        authors=authors,
        bibliography=bibliography,
    )


#: 単一ファイル投稿（tar ではなく素の gzip）で復元した .tex に与える名前。
_SINGLE_MEMBER_NAME = "main.tex"

#: 素の gzip を「TeX ソースである」と判断するための印。拡張子も member 名も無いので、
#: 中身そのものに LaTeX の骨格があることだけを根拠にする（PDF や画像を .tex として
#: 取り込まないための fail-closed）。
_TEX_DOCUMENT_MARKERS = ("\\documentclass", "\\begin{document}", "\\documentstyle")


class TexArchiveTooLargeError(ValueError):
    """展開後のサイズが上限を超えた（gzip 爆弾を含む）。``ValueError`` の部分型。"""


def _bounded_gunzip(data: bytes, limit: int) -> bytes | None:
    """gzip を **展開しながら** 上限で打ち切る（``gzip.decompress`` を丸ごと呼ばない）。

    ``gzip.decompress`` は展開し終えてからでないと大きさを確かめられないため、
    数百 KB の gzip 爆弾で数百 MB〜GB のメモリを確保してしまう（2026-10-01 レビュー M3）。
    ここは ``zlib.decompressobj(16 + MAX_WBITS)`` に ``max_length = limit + 1`` を渡し、
    上限を 1 バイトでも超えたら :class:`TexArchiveTooLargeError` を投げる。

    gzip として壊れているときは ``None``（呼び出し側が「読めない」として扱う）。
    """
    decompressor = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        raw = decompressor.decompress(data, limit + 1)
    except zlib.error:
        return None
    if len(raw) <= limit and not decompressor.eof:
        # 途中で切れた gzip（旧 ``gzip.decompress`` は EOFError）— 読めないものとして扱う。
        return None
    if len(raw) > limit or decompressor.unconsumed_tail:
        raise TexArchiveTooLargeError("TeX source is too large when decompressed")
    return raw


def _read_single_gzip_member(archive_bytes: bytes) -> dict[str, str]:
    """tar ではない素の gzip を「1ファイルの TeX ソース」として読む。

    arXiv の TeX Source（``/src/<id>``）は、**複数ファイルの投稿なら .tar.gz、
    単一ファイルの投稿なら .tex を gzip しただけのバイト列**を返す。後者を
    :func:`tarfile.open` は開けないので、ここで畳んでおかないと「TeX ソースを選んだのに
    単一ファイル投稿の論文だけ解析できない」という取りこぼしになる。

    LaTeX の骨格が見当たらないバイト列は**受け取らない**（空 dict を返し、呼び出し側が
    ``.tar.gz`` として不正である旨のエラーに落とす）。
    """
    raw = _bounded_gunzip(archive_bytes, _MAX_MEMBER_BYTES)
    if raw is None:
        return {}
    text = _decode_tex(raw)
    if not any(marker in text for marker in _TEX_DOCUMENT_MARKERS):
        return {}
    return {_SINGLE_MEMBER_NAME: text}


def _read_archive_members(archive_bytes: bytes) -> tuple[dict[str, str], dict[str, str]]:
    tex_members: dict[str, str] = {}
    bib_members: dict[str, str] = {}
    try:
        with tarfile.open(fileobj=io.BytesIO(archive_bytes), mode="r:gz") as tf:
            # getmembers() は全ヘッダを先に読み切って溜め込むので使わない（member 数と
            # 読み進める総量の両方を縛る — gzip 爆弾で CPU とメモリを焼かない）。
            for index, member in enumerate(tf):
                if index >= _MAX_ARCHIVE_MEMBERS:
                    raise TexArchiveTooLargeError("TeX archive has too many members")
                if member.offset_data + max(0, member.size) > _MAX_TAR_SCAN_BYTES:
                    raise TexArchiveTooLargeError("TeX archive is too large when decompressed")
                if not member.isfile():
                    continue
                lower_name = member.name.lower()
                if not (
                    lower_name.endswith(_TEX_EXT)
                    or lower_name.endswith(_BIB_EXT)
                    or lower_name.endswith(_STY_EXT)
                ):
                    continue
                safe_name = _safe_member_name(member.name)
                if safe_name is None:
                    continue
                if member.size > _MAX_MEMBER_BYTES:
                    continue
                extracted = tf.extractfile(member)
                if extracted is None:
                    continue
                raw = extracted.read(_MAX_MEMBER_BYTES + 1)
                if len(raw) > _MAX_MEMBER_BYTES:
                    continue
                if lower_name.endswith(_TEX_EXT) or lower_name.endswith(_STY_EXT):
                    # 同梱の .sty（論文ローカルのマクロ・番号付けの宣言）は ``\usepackage`` の
                    # 位置で前付けに読み込む（:func:`_expand_inputs`）。本文の候補にはならない。
                    tex_members[safe_name] = _decode_tex(raw)
                else:
                    bib_members[safe_name] = _decode_tex(raw)
    except tarfile.TarError as exc:
        # tar として読めないバイト列は、単一ファイル投稿（素の gzip）の可能性がある。
        single = _read_single_gzip_member(archive_bytes)
        if not single:
            raise ValueError("invalid .tar.gz TeX archive") from exc
        return single, {}
    return tex_members, bib_members


def _safe_member_name(name: str) -> str | None:
    normalized = posixpath.normpath(name).lstrip("/")
    if normalized.startswith("../") or normalized == "..":
        return None
    return normalized


def _decode_tex(raw: bytes) -> str:
    for encoding in ("utf-8", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _select_main_tex(members: dict[str, str]) -> str:
    scored: list[tuple[int, str]] = []
    candidates = {
        name: text for name, text in members.items() if not name.lower().endswith(_STY_EXT)
    } or members
    for name, text in candidates.items():
        score = 0
        base = posixpath.basename(name).lower()
        if base == "main.tex":
            score += 50
        if "\\documentclass" in text:
            score += 40
        if "\\begin{document}" in text:
            score += 40
        score += min(len(text) // 2000, 20)
        scored.append((score, name))
    return max(scored, key=lambda item: (item[0], -len(item[1])))[1]


_SECTION_ENV_BEGIN_RE = re.compile(
    r"\\begin\s*\{(?P<cmd>(?:sub){0,2}section)(?P<star>\*?)\}\s*(?=[\[{])"
)
_SECTION_ENV_END_RE = re.compile(r"\\end\s*\{(?:sub){0,2}section\*?\}")


def _normalize_section_environments(tex: str) -> str:
    """環境の形で書かれた節（``\\begin{section}{Title} … \\end{section}``）を命令の形に直す（IK-1456）。

    LaTeX は命令を環境としても書ける。1990 年代の原稿にこの書き方があり、節の読み取り
    （``\\section{…}`` の正規表現）に当たらず、33 ページの論文が「節 1 つ・見出しなし」になった。
    題の引数が続く ``\\begin`` だけを直す（引数の無い ``\\begin{section}`` は触らない）。
    """
    if "\\begin" not in tex or "section" not in tex:
        return tex
    normalized, count = _SECTION_ENV_BEGIN_RE.subn(lambda m: f"\\{m.group('cmd')}{m.group('star')}", tex)
    if not count:
        return tex
    return _SECTION_ENV_END_RE.sub("", normalized)


def _expand_inputs(name: str, members: dict[str, str], *, seen: set[str]) -> str:
    if name in seen:
        return ""
    seen.add(name)
    text = _strip_comments(members[name])
    base_dir = posixpath.dirname(name)

    def replace(match: re.Match[str]) -> str:
        ref = match.group(1).strip()
        ref_name = ref if ref.lower().endswith(_TEX_EXT) else f"{ref}.tex"
        candidates = [
            posixpath.normpath(posixpath.join(base_dir, ref_name)),
            posixpath.normpath(ref_name),
        ]
        for candidate in candidates:
            if candidate in members:
                return "\n" + _expand_inputs(candidate, members, seen=seen) + "\n"
        return ""

    def inline_package(match: re.Match[str]) -> str:
        # 論文に同梱された .sty（``\usepackage{style}``）だけを読み込む。マクロ（``\be`` 等）と
        # 番号付けの宣言（``\numberwithin``）がここにある論文で、式番号・環境の別名を取り違えない。
        inlined: list[str] = []
        for package in _split_tex_keys(match.group(1)):
            candidates = [
                posixpath.normpath(posixpath.join(base_dir, f"{package}{_STY_EXT}")),
                posixpath.normpath(f"{package}{_STY_EXT}"),
            ]
            for candidate in candidates:
                if candidate in members and candidate not in seen:
                    seen.add(candidate)
                    inlined.append(_strip_comments(members[candidate]))
                    break
        if not inlined:
            return match.group(0)
        return match.group(0) + "\n" + "\n".join(inlined) + "\n"

    text = _USEPACKAGE_RE.sub(inline_package, text)
    return _INPUT_RE.sub(replace, text)


#: コメント ``%`` から行末まで。TeX は行末の改行も食べる（``The sum%`` の次の行は同じ段落に続く）。
#: 次の行が空行なら改行は残す（空行 = 段落の区切りは TeX でも段落の区切り）。
_COMMENT_RE = re.compile(r"(?<!\\)%[^\n]*(?:\n(?![ \t]*(?:\n|$))[ \t]*)?")


def _strip_comments(text: str) -> str:
    """コメントを外す。**コメントの行末の改行も一緒に外す**（TeX と同じ）。

    改行を残すと、コメントだけの行が空行になって段落が割れ、``The sum%`` / ``%`` /
    ``\\footnote{…}`` / ``%`` / `` is over …`` の文が 3 つのブロックに分かれる（IK-1385）。"""
    return _COMMENT_RE.sub("", text.replace("\r\n", "\n"))


def _tex_to_blocks_and_sections(
    tex: str,
    document_id: str,
    *,
    bibliography: dict[str, dict] | None = None,
    recovery: dict | None = None,
    title: str | None = None,
) -> tuple[list[TypedBlock], list[Section]]:
    macros = _extract_simple_macros(tex)
    # 本文に書かれたマクロの定義は本文ではない。別名を開く前に外す（開いたあとでは定義の形が崩れる — IK-1463）。
    body, body_definitions = _drop_macro_definitions(_document_body(tex))
    body = _expand_structural_aliases(body, macros)
    # 描画の命令（``picture`` 環境）は式・本文の母集合に入れない。式の中では印に置き換える（IK-1381）。
    body, drawings = _omit_drawing_environments(body)
    # 略語参照（``\\gls`` / ``\\pve``）は本文の順で解決する（初出だけフル表記 — U1 seq 3019）。
    body = _resolve_glossary(body, macros, _extract_glossary(tex))
    # 番号付けの宣言（``\\renewcommand{\\theequation}`` など）は本文に書かれていても効くので前付けに足す。
    preamble = _preamble(tex) + "\n" + body_definitions
    labels = _build_label_map(body, preamble=preamble)
    # 番号付けは脚注の中の式も数える（上）。脚注を割らず、ラベル付き式は脚注の直後へ保存し、
    # その他はインラインにする（括弧が崩れて後続本文が混ざるのを防ぐ — G1 seq 1297）。
    body = _inline_footnote_display_math(body)
    stats = recovery if recovery is not None else {}
    for key in ("table_bodies", "lists", "front_matter_blocks", "punctuation_only_fragments", "footnotes",
                "back_matter_blocks", "paragraph_headings", "equation_connectives"):
        stats.setdefault(key, 0)
    section_numbering = _section_numbering_enabled(body, preamble)
    section_counters = {1: 0, 2: 0, 3: 0}
    in_appendix = False
    back_matter_kind: str | None = None
    stats["footnotes"] += len(_FOOTNOTE_CMD_RE.findall(body))
    seen_equation_labels: set[str] = set()
    if drawings:
        stats["drawing_environments_omitted"] = drawings
    blocks: list[TypedBlock] = []
    sections: list[Section] = []
    current_section_id: str | None = None
    order = 0
    # 図表の float（ブロック範囲 [start, end) と label）。組版上の出現位置ではなく本文が参照する
    # 節へ寄せるために控える（U1 seq 3100 / 3109 — 付録の表が結論節の中に落ちる）。
    floats: list[tuple[int, int, list[str]]] = []

    def add_block(
        text: str,
        block_type: str,
        *,
        section_id: str | None = None,
        raw: dict | None = None,
        equation_label: str | None = None,
    ) -> None:
        nonlocal order
        cleaned = text.strip()
        if not cleaned:
            return
        if block_type == "body_paragraph" and not _is_meaningful_text(cleaned):
            # 記号・句読点だけの断片（式の間の「,」等）はブロックにしない（IK-0696）。
            stats["punctuation_only_fragments"] += 1
            return
        # 脚注は書かれた位置ではなく所属する文の終わりへ寄せ、本文の文を割らない。脚注の本文は
        # raw.footnotes にも分けて残す（後段が本文の母集合から外せるように — IK-0713）。
        if block_type == "body_paragraph" and blocks and blocks[-1].block_type == "equation_block":
            # 式の環境の後ろに書かれた句読点（「``\\end{eqnarray}. Thus, …``」）は前の式のもの。段落の頭に
            # 残すと「. Thus, …」になる。段落から外し、外した字は raw に残す（IK-1488）。
            detached = _LEADING_EQUATION_PUNCTUATION_RE.match(cleaned)
            if detached:
                cleaned = cleaned[detached.end():]
                raw = {**(raw or {}), "detached_equation_punctuation": detached.group(1)}
                stats["detached_equation_punctuation"] = stats.get("detached_equation_punctuation", 0) + 1
        cleaned, footnotes = _relocate_footnotes_to_sentence_end(cleaned)
        if footnotes:
            raw = {**(raw or {}), "footnotes": footnotes}
        blocks.append(
            TypedBlock(
                block_id=f"tex_b{len(blocks) + 1}",
                page=1,
                order=order,
                text=cleaned,
                block_type=block_type,
                confidence=0.85,
                equation_label=equation_label,
                section_id=section_id,
                raw={"parser_source": "tex_archive", **(raw or {})},
            )
        )
        order += 1

    def add_table_body(env: str, piece: str) -> None:
        rows = _tabular_rows(piece, macros=macros, labels=labels)
        if not rows:
            return
        stats["table_bodies"] += 1
        add_block(
            "\n".join(rows),
            "body_paragraph",
            section_id=current_section_id,
            raw={"container_type": "table", "in_table": True, "table_rows": len(rows),
                 "table_env": env, **_tex_reference_metadata(piece, bibliography)},
        )

    def add_front_matter(kind: str, piece: str) -> None:
        # 前付け（題名・著者・所属・ORCID・連絡先）は本文ではない。落とさず unknown 型で残す
        # （役割判定・主張採否の母集合は body_paragraph だけ — IK-0696）。
        piece = _ORCID_CMD_RE.sub(lambda m: f" (ORCID: {m.group(1).strip()})", piece or "")
        lines = [
            _clean_prose(line, macros=macros, labels=labels)
            for line in _LINE_BREAK_RE.split(piece)
        ]
        text = "\n".join(line for line in lines if _is_meaningful_text(line))
        if not text:
            return
        stats["front_matter_blocks"] += 1
        add_block(
            text,
            "unknown",
            section_id=current_section_id,
            raw={"front_matter": True, "front_matter_kind": kind},
        )

    def add_paragraph_heading(title: str, **extra: object) -> None:
        # 段落見出し（``\\paragraph{Stochasticity.}``・「Introduction.—」）は本文の頭に混ぜず、見出しの
        # ブロックにする。節は作らない（節の一覧・番号は section 系だけ）。
        nonlocal back_matter_kind
        if _BACK_MATTER_TITLE_RE.match(title):
            back_matter_kind = "acknowledgments"
        elif back_matter_kind == "acknowledgments":
            back_matter_kind = None
        stats["paragraph_headings"] += 1
        add_block(
            title.rstrip(" .:"),
            "subsection_heading",
            section_id=current_section_id,
            raw={"paragraph_heading": True, **extra,
                 **({"back_matter": True, "back_matter_kind": back_matter_kind} if back_matter_kind else {})},
        )

    def add_back_matter(kind: str, text: str) -> None:
        # 謝辞・資金・参考文献は本文ではない。落とさず非本文の型で残す（役割判定・主張採否の
        # 母集合は body_paragraph だけ — 前付けと同じ扱い。IK-0696 系・2610.08908）。
        cleaned = _clean_prose(text, macros=macros, labels=labels)
        if not _is_meaningful_text(cleaned):
            return
        stats["back_matter_blocks"] += 1
        add_block(
            cleaned,
            "reference_entry" if kind == "bibliography" else "unknown",
            # IK-1450: 後付け（参考文献・謝辞）は最後の節の中身ではない。節にぶら下げると、
            # 章の表示・章ごとの検索・学ぶ単位に書誌が混ざる（入門講義の最後の章に書誌 4 区画）。
            section_id=None,
            raw={"back_matter": True, "back_matter_kind": kind},
        )

    leading_run = True  # まだ地の文（文章の段落）に出会っていない（表紙の並びの中に居る）

    def add_text_piece(text: str) -> None:
        nonlocal leading_run
        pieces = _split_text_segment(text, before_first_section=current_section_id is None)
        cover: set[tuple[int, int]] = set()
        if current_section_id is None and leading_run:
            cover, leading_run = _cover_paragraphs(pieces, title, macros=macros, labels=labels)
        for piece_index, (piece_kind, env, piece) in enumerate(pieces):
            if back_matter_kind and piece_kind == "list":
                for paragraph in _paragraphs(piece):
                    add_back_matter(back_matter_kind, paragraph)
            elif piece_kind == "table_body":
                add_table_body(env, piece)
            elif piece_kind == "list":
                lines = _list_lines(env, piece, macros=macros, labels=labels)
                if lines:
                    stats["lists"] += 1
                    add_block(
                        "\n".join(lines),
                        "body_paragraph",
                        section_id=current_section_id,
                        raw={"container_type": "list", "list_env": env,
                             **_tex_reference_metadata(piece, bibliography)},
                    )
            elif piece_kind == "front_matter":
                add_front_matter(env, piece)
            elif piece_kind == "abstract":
                for paragraph in _paragraphs(piece):
                    add_block(
                        _clean_prose(paragraph, macros=macros, labels=labels),
                        "body_paragraph",
                        section_id=current_section_id,
                        raw={"abstract": True, **_tex_reference_metadata(paragraph, bibliography)},
                    )
            else:
                for paragraph_index, paragraph in enumerate(_paragraphs(piece)):
                    if back_matter_kind and _split_run_in_heading(
                        _clean_prose(paragraph, macros=macros, labels=labels)
                    ) is None:
                        add_back_matter(back_matter_kind, paragraph)
                        continue
                    if current_section_id is None and (
                        (piece_index, paragraph_index) in cover or _looks_like_front_matter_paragraph(paragraph)
                    ):
                        add_front_matter("paragraph", paragraph)
                        continue
                    cleaned = _clean_prose(paragraph, macros=macros, labels=labels)
                    run_in = _split_run_in_heading(cleaned)
                    if run_in is not None:
                        add_paragraph_heading(run_in[0], run_in=True)
                        cleaned = run_in[1]
                        if back_matter_kind:
                            add_back_matter(back_matter_kind, cleaned)
                            continue
                    add_block(
                        cleaned,
                        "body_paragraph",
                        section_id=current_section_id,
                        raw=_tex_reference_metadata(paragraph, bibliography),
                    )

    for segment in _segment_tex(body):
        if segment[0] == "section":
            level, title = segment[1], _clean_prose(segment[2], macros=macros, labels=labels)
            starred = bool(segment[3]) if len(segment) > 3 else False
            if not title:
                continue
            number = None
            if not starred:
                section_counters[level] += 1
                for deeper in range(level + 1, 4):
                    section_counters[deeper] = 0
                if section_numbering:
                    number = _format_section_number(section_counters, level, appendix=in_appendix)
            back_matter_kind = "acknowledgments" if _BACK_MATTER_TITLE_RE.match(title) else None
            parent_id = None
            for previous in reversed(sections):
                if previous.level < level:
                    parent_id = previous.section_id
                    break
            section_id = f"sec_{len(sections) + 1}"
            sections.append(
                Section(
                    section_id=section_id,
                    title=title,
                    level=level,
                    order=len(sections),
                    page_start=1,
                    page_end=1,
                    parent_section_id=parent_id,
                    section_number=number,
                    is_appendix=in_appendix,
                )
            )
            current_section_id = section_id
            add_block(
                title,
                "section_heading" if level == 1 else "subsection_heading",
                section_id=section_id,
                raw={"back_matter": True, "back_matter_kind": back_matter_kind} if back_matter_kind else None,
            )
        elif segment[0] == "paragraph":
            title = _clean_prose(segment[1], macros=macros, labels=labels)
            if not title:
                continue
            add_paragraph_heading(title)
        elif segment[0] == "appendix":
            in_appendix = True
            section_counters = {1: 0, 2: 0, 3: 0}
            back_matter_kind = None
        elif segment[0] == "back_matter_start":
            back_matter_kind = "acknowledgments"
        elif segment[0] == "back_matter":
            env = segment[1]
            if env == "thebibliography":
                for item in re.split(r"\\bibitem\s*(?:\[[^\]]*\])?\s*\{[^{}]*\}", segment[2])[1:]:
                    add_back_matter("bibliography", item)
            else:
                for paragraph in _paragraphs(segment[2]):
                    add_back_matter("acknowledgments", paragraph)
        elif segment[0] == "equation":
            raw_equation = segment[1]
            env = segment[2] if len(segment) > 2 else None
            label = _extract_equation_label(raw_equation)
            latex = _clean_equation(raw_equation, macros=macros, env=env, labels=labels)
            metadata = _tex_reference_metadata(raw_equation, bibliography)
            if label and label in seen_equation_labels:
                # 原本が同じ \label を 2 つの式に付けている。2 つ目以降に同じ式 ID を配らない
                # （式 ID がラベル由来のため、別の式が 1 つに潰れる — IK-1383）。ラベルは落とさず残す。
                metadata["duplicate_label"] = label
                stats["duplicate_equation_labels"] = stats.get("duplicate_equation_labels", 0) + 1
                label = None
            elif label:
                seen_equation_labels.add(label)
            if len(segment) > 3:
                metadata.update(segment[3])
            printed = [
                labels[key].number
                for key in metadata.get("labels", [])
                if key in labels and labels[key].kind == _REF_KIND_EQUATION and labels[key].number
            ]
            if printed:
                # 印字番号（TeX には書かれず組版で数える番号）を決定論で数えられたときだけ持たせる
                # （IK-0681 / IK-0697 — 地の文の「式 (N)」と同じ数え方）。
                metadata["printed_numbers"] = printed
            if is_drawing_only_equation(latex):
                # 図だけの「式」（描画の環境・画像を式の形で置いたもの）は式として数えない。
                # 図の注記として本文側に残し、元の LaTeX と描画の印は raw に保つ（IK-1421・P4）。
                stats["drawing_only_equations"] = stats.get("drawing_only_equations", 0) + 1
                add_block(
                    f"${latex}$",
                    "unknown",
                    section_id=current_section_id,
                    raw={"latex": latex, "extraction_source": "tex_source", "drawing_equation": True,
                         **({"equation_label": label} if label else {}), **metadata},
                )
                continue
            add_block(
                latex,
                "equation_block",
                section_id=current_section_id,
                raw={"latex": latex, "extraction_source": "tex_source", **metadata},
                equation_label=label,
            )
        elif segment[0] in {"figure", "table"}:
            float_start = len(blocks)
            caption = _clean_prose(_caption_text(segment[1]), macros=macros, labels=labels)
            block_type = "figure_caption" if segment[0] == "figure" else "table_caption"
            if caption:
                add_block(caption, block_type, section_id=current_section_id)
            if segment[0] == "table":
                # 表組みの本体は落とさず、表由来と分かる本文ブロックにする（GROBID 経路と同じ形）。
                for piece_kind, env, piece in _split_text_segment(segment[1], before_first_section=False):
                    if piece_kind == "table_body":
                        add_table_body(env, piece)
            float_labels = [_label_key(m.group(1)) for m in _LABEL_RE.finditer(segment[1]) if m.group(1).strip()]
            if len(blocks) > float_start and float_labels:
                floats.append((float_start, len(blocks), float_labels))
        else:
            add_text_piece(segment[1])

    moved = _relocate_floats_to_referencing_section(blocks, floats)
    if moved:
        stats["relocated_floats"] = moved

    stats["equation_connectives"] += _mark_equation_connectives(blocks)
    if _attach_implicit_section(blocks, sections):
        stats["implicit_section"] = 1

    if sections and blocks:
        _refresh_section_ranges(sections, blocks)
    return blocks, sections


#: 節の見出しが 1 つも無い論文（レター形式）に置く、見出しなしの節の題（IK-1444）。
IMPLICIT_SECTION_TITLE = "本文（節の見出しのない論文）"
_IMPLICIT_SECTION_BLOCK_TYPES = frozenset({
    "body_paragraph", "equation_block", "figure_caption", "table_caption", "list_item", "unknown",
})


def _attach_implicit_section(blocks: list[TypedBlock], sections: list[Section]) -> bool:
    """節の見出しが無い論文で、本文のブロックを 1 つの節にまとめる。まとめたら True。

    ``\\section`` を持たないレター形式の論文は ``sections`` が空のまま通り、節を単位に材料を選ぶ
    後段（論文の骨格の入力・論文の順・学ぶ単位）に本文が 1 行も届かなかった（ABCK: 骨格が
    「入力にはタイトルしかなく」と題からの推定になった）。見出しのブロックは作らない
    （論文に無い見出しを本文に足さない）。参考文献など本文でないブロックは節に入れない。
    """
    if sections or not blocks:
        return False
    body = [
        block for block in blocks
        if not getattr(block, "section_id", None)
        and getattr(block, "block_type", "") in _IMPLICIT_SECTION_BLOCK_TYPES
        and not ((getattr(block, "raw", None) or {}).get("back_matter"))
    ]
    if not any(getattr(block, "block_type", "") == "body_paragraph" for block in body):
        return False
    section_id = "sec_1"
    sections.append(
        Section(
            section_id=section_id,
            title=IMPLICIT_SECTION_TITLE,
            level=1,
            order=0,
            page_start=1,
            page_end=1,
            parent_section_id=None,
            section_number=None,
            is_appendix=False,
        )
    )
    for block in body:
        block.section_id = section_id
    return True


def _relocate_floats_to_referencing_section(
    blocks: list[TypedBlock], floats: list[tuple[int, int, list[str]]]
) -> int:
    """図表の float を、本文が最初に参照する段落の直後へ移す（所属節で並べる）。

    LaTeX の float は組版の都合で書かれた位置（例: 結論節の途中）に置かれることがあり、
    出現位置で節を決めると付録の表が結論節のブロック列に挟まる（U1 seq 3100 / 3109）。
    float が置かれた節の本文がその float を参照していれば動かさない。参照が別の節にしか無い
    ときだけ、最初に参照する本文段落の直後へ移し、``raw.relocated_from_section_id`` に元の節を
    残す（情報を落とさない）。参照が無い float は書かれた位置のまま。戻り値は移した float の数。
    """
    if not floats or not blocks:
        return 0
    float_index = {idx for start, end, _labels in floats for idx in range(start, end)}
    first_ref: dict[str, int] = {}
    refs_by_section: dict[str | None, set[str]] = {}
    for idx, block in enumerate(blocks):
        if idx in float_index or block.block_type != "body_paragraph":
            continue
        for ref in (block.raw or {}).get("refs") or []:
            key = ref.get("key") if isinstance(ref, dict) else None
            if not key:
                continue
            first_ref.setdefault(key, idx)
            refs_by_section.setdefault(block.section_id, set()).add(key)
    moves: list[tuple[int, int, int, str | None]] = []
    for start, end, labels in floats:
        own_section = blocks[start].section_id
        if any(label in refs_by_section.get(own_section, set()) for label in labels):
            continue
        anchors = [first_ref[label] for label in labels if label in first_ref]
        if not anchors:
            continue
        anchor = min(anchors)
        target_section = blocks[anchor].section_id
        if target_section == own_section:
            continue
        moves.append((start, end, anchor, target_section))
    if not moves:
        return 0
    moving = {idx for start, end, _a, _t in moves for idx in range(start, end)}
    after_anchor: dict[int, list[TypedBlock]] = {}
    for start, end, anchor, target_section in moves:
        group = []
        for idx in range(start, end):
            block = blocks[idx]
            block.raw = {**(block.raw or {}), "relocated_from_section_id": block.section_id}
            block.section_id = target_section
            group.append(block)
        after_anchor.setdefault(anchor, []).extend(group)
    reordered: list[TypedBlock] = []
    for idx, block in enumerate(blocks):
        if idx in moving:
            continue
        reordered.append(block)
        reordered.extend(after_anchor.get(idx, []))
    for position, block in enumerate(reordered):
        block.block_id = f"tex_b{position + 1}"
        block.order = position
    blocks[:] = reordered
    return len(moves)


_FOOTNOTE_DISPLAY_RE = re.compile(
    r"\\begin\{(?P<env>equation\*?|align\*?|eqnarray\*?|gather\*?|multline\*?|flalign\*?|displaymath)\}"
    r"(?P<inner>.*?)\\end\{(?P=env)\}"
    r"|\$\$(?P<dd>.*?)\$\$|\\\[(?P<br>.*?)\\\]",
    re.DOTALL,
)


def _inline_footnote_display_math(body: str) -> str:
    """Keep footnotes balanced and retain labeled display math for the registry.

    Unlabeled math remains inline. Labeled math is moved immediately after its
    footnote, with an equation reference left in the footnote text.
    """
    if "\\footnote" not in (body or ""):
        return body or ""
    parts: list[str] = []
    pos = 0
    for match in _FOOTNOTE_CMD_RE.finditer(body):
        if match.start() < pos:
            continue
        inner, end = _read_balanced_braced(body, match.end())
        if inner is None or not _FOOTNOTE_DISPLAY_RE.search(inner):
            continue

        labeled_displays: list[str] = []

        def inline(display: re.Match[str]) -> str:
            env = (display.group("env") or "").rstrip("*")
            latex = display.group("inner") if display.group("env") else (display.group("dd") or display.group("br") or "")
            symbolic_labels = [_label_key(label.group(1)) for label in _LABEL_RE.finditer(latex)]
            if symbolic_labels:
                labeled_displays.append(display.group(0))
                return " " + ", ".join(rf"\eqref{{{key}}}" for key in symbolic_labels) + " "
            latex = _LABEL_RE.sub("", latex)
            latex = re.sub(r"\\(?:nonumber|notag)\b", "", latex)
            latex = re.sub(r"\\(begin|end)\{split\}", r"\\\1{aligned}", latex)
            latex = re.sub(r"\s+", " ", latex).strip()
            if env in _ALIGNMENT_ENVS:
                latex = rf"\begin{{aligned}} {latex} \end{{aligned}}"
            return f" ${latex}$ " if latex else " "

        parts.append(body[pos:match.end()])
        parts.append("{" + _FOOTNOTE_DISPLAY_RE.sub(inline, inner) + "}")
        parts.extend("\n" + display + "\n" for display in labeled_displays)
        pos = end
    parts.append(body[pos:])
    return "".join(parts)


def _preamble(tex: str) -> str:
    """``\\begin{document}`` より前（同梱 .sty を読み込んだ後の前付け）。"""
    match = re.search(r"\\begin\{document\}", tex or "")
    return (tex or "")[: match.start()] if match else ""


_SECTION_COUNTER_OVERRIDE_RE = re.compile(
    r"\\(?:re)?newcommand\s*\{?\\the(?:sub)*section|\\(?:setcounter|addtocounter)\s*\{(?:sub)*section\}"
)


def _section_numbering_enabled(body: str, preamble: str = "") -> bool:
    """節番号を決定論で数えてよいか（``\\thesection`` の再定義・カウンタの直接設定が無い）。"""
    return not _SECTION_COUNTER_OVERRIDE_RE.search((preamble or "") + "\n" + (body or ""))


def _format_section_number(counters: dict[int, int], level: int, *, appendix: bool) -> str | None:
    top = counters.get(1, 0)
    if top <= 0:
        return None
    if appendix:
        if top > 26:
            return None
        head = chr(ord("A") + top - 1)
    else:
        head = str(top)
    parts = [head] + [str(counters.get(depth, 0)) for depth in range(2, level + 1)]
    return ".".join(parts)


#: 式の前置きだけの短い断片（「with」「as follows」「where」）の語数の上限。
#: 式の直後の段落の頭に残った、前の式の句読点（「. Thus」「, where」。「...」や小数「.5」は含めない）。
_LEADING_EQUATION_PUNCTUATION_RE = re.compile(r"^([.,;:])\s+(?=[^\s.,;:])")
#: 走り込み見出し（「Introduction.—The …」）。句点 + ダッシュは見出しと本文を同じ段落に組む版面の書式で、
#: 通常の文の終わりには現れない。見出しは短い（IK-1492）。
_RUN_IN_HEADING_RE = re.compile(
    r"^(?P<title>[A-Z\u3040-\u30ff\u4e00-\u9fff][^.!?。$—–\[\]（）]{2,80})[.。]\s?[—–]\s?(?=[A-Z$\[(\u3040-\u30ff\u4e00-\u9fff])"
)
_RUN_IN_HEADING_MAX_WORDS = 8


def _split_run_in_heading(text: str) -> tuple[str, str] | None:
    """段落の頭の走り込み見出しを（見出し, 残りの本文）に分ける。無ければ None。"""
    match = _RUN_IN_HEADING_RE.match(text or "")
    if not match:
        return None
    title = match.group("title").strip()
    if len(title.split()) > _RUN_IN_HEADING_MAX_WORDS:
        return None
    return title, text[match.end():].strip()


_CONNECTIVE_MAX_WORDS = 3
_SENTENCE_END_RE = re.compile(r"[.!?。．]\s*$")


def _mark_equation_connectives(blocks: list[TypedBlock]) -> int:
    """数式ブロックの直前にある、文になっていない短いつなぎ語の段落を非本文の型にする。

    ``\\begin{equation}`` の前の「with」「as follows」のような断片は、本文の文ではなく式への
    つなぎである。役割判定・主張採否の母集合を水増ししないよう ``unknown`` にし、
    ``raw.equation_connective`` を付けて残す（落とさない）。数式を含む断片は対象外。
    """
    marked = 0
    for index, block in enumerate(blocks[:-1]):
        if block.block_type != "body_paragraph" or blocks[index + 1].block_type != "equation_block":
            continue
        raw = block.raw or {}
        if raw.get("in_table") or raw.get("container_type") or raw.get("abstract"):
            continue
        text = (block.text or "").strip()
        if "$" in text or _SENTENCE_END_RE.search(text):
            continue
        if len(text.split()) > _CONNECTIVE_MAX_WORDS:
            continue
        block.block_type = "unknown"
        block.raw = {**raw, "equation_connective": True}
        marked += 1
    return marked


def _document_body(tex: str) -> str:
    match = re.search(r"\\begin\{document\}(.*?)\\end\{document\}", tex, re.DOTALL)
    body = match.group(1) if match else tex
    titlepage = _TITLEPAGE_RE.search(body)
    if titlepage:
        abstract = _first_match(_ABSTRACT_RE, titlepage.group(1))
        body = body[: titlepage.start()] + ("\n\n" + abstract + "\n\n" if abstract else "\n\n") + body[titlepage.end():]
    return _place_command_form_abstract(tex, body)


_ABSTRACT_CMD_RE = re.compile(r"\\abstract\s*(?=\{)")


def _find_abstract_command(text: str | None) -> re.Match[str] | None:
    """``\\abstract{…}`` の使用箇所（``\\def\\abstract{`` のような定義は除く）。"""
    for match in _ABSTRACT_CMD_RE.finditer(text or ""):
        before = (text or "")[: match.start()].rstrip()
        if before.endswith(("\\def", "\\gdef", "\\edef", "\\xdef", "{", "\\let")):
            continue
        return match
    return None


def _place_command_form_abstract(tex: str, body: str) -> str:
    """本文に ``abstract`` 環境が無い論文の要旨を、最初の節より前に置く（2610.08908）。

    JHEP 系のクラスは要旨を ``\\abstract{…}`` のコマンドで前付け（``\\begin{document}`` より前）に
    書く。本文だけを読むと要旨が丸ごと落ち、骨格の「要旨」欄に導入の段落が入る。
    前付けに ``\\begin{abstract}`` 環境で書かれた要旨も同じ扱いにする。
    """
    if _ABSTRACT_RE.search(body or ""):
        return body
    abstract = ""
    span: tuple[int, int] | None = None
    match = _find_abstract_command(body)
    if match:
        inner, end = _read_balanced_braced(body, match.end())
        if inner is not None:
            abstract, span = inner, (match.start(), end)
    if not abstract:
        env = _ABSTRACT_RE.search(tex or "")
        if env:
            abstract = env.group(1)
        else:
            match = _find_abstract_command(tex)
            if match:
                inner, _end = _read_balanced_braced(tex, match.end())
                abstract = inner or ""
    if not abstract.strip():
        return body
    if span is not None:
        body = body[: span[0]] + body[span[1]:]
    wrapped = "\n\n\\begin{abstract}" + abstract + "\\end{abstract}\n\n"
    maketitle = re.search(r"\\maketitle\b", body)
    if maketitle:
        return body[: maketitle.end()] + wrapped + body[maketitle.end():]
    return wrapped + body


_ACK_CMD_RE = re.compile(r"\\(?P<ack_cmd>acknowledge?ments?)\b(?!\s*\{)")


def _segment_tex(body: str) -> list[tuple]:
    """本文を区間の並びに分ける。

    種別: ``text`` / ``section``（level, 題, 星付きか）/ ``paragraph``（段落見出しの題）/
    ``appendix`` / ``equation`` / ``figure`` / ``table`` / ``back_matter``（環境名, 中身）/
    ``back_matter_start``（``\\acknowledgments`` のような後付けの開始コマンド）。
    """
    segments: list[tuple] = []
    equation_groups: list[tuple[int, int, list[str]]] = []
    for group_start in re.finditer(r"\\begin\s*\{subequations\}", body):
        closing = _find_env_end(body, "subequations", group_start.end())
        if closing is None:
            continue
        group_labels: list[str] = []
        cursor = _skip_ws(body, group_start.end())
        while label_match := _LABEL_RE.match(body, cursor):
            group_labels.append(label_match.group(1))
            cursor = _skip_ws(body, label_match.end())
        if group_labels:
            equation_groups.append((group_start.end(), closing[0], group_labels))
    pos = 0
    combined = re.compile(
        rf"{_SECTION_RE.pattern}|{_PARAGRAPH_RE.pattern}|{_APPENDIX_CMD_RE.pattern}"
        rf"|{_BACK_MATTER_ENV_RE.pattern}|{_ACK_CMD_RE.pattern}"
        rf"|{_BLOCK_ENV_RE.pattern}|{_DISPLAY_MATH_RE.pattern}",
        re.DOTALL,
    )
    scan = 0
    while True:
        match = combined.search(body, scan)
        if not match:
            break
        end = match.end()
        if match.group("back_env"):
            env = match.group("back_env")
            closing = _find_env_end(body, env, match.end())
            if closing is None:
                scan = match.end()
                continue
            segment = ("back_matter", env, body[match.end():closing[0]])
            end = closing[1]
        elif match.group("section_cmd"):
            level = {"section": 1, "subsection": 2, "subsubsection": 3}[match.group("section_cmd")]
            segment = ("section", level, match.group("section_title"), bool(match.group("section_star")))
        elif match.group("paragraph_cmd"):
            segment = ("paragraph", match.group("paragraph_title"))
        elif match.group("appendix_cmd"):
            segment = ("appendix",)
        elif match.group("ack_cmd"):
            segment = ("back_matter_start", match.group("ack_cmd"))
        elif match.group("env"):
            env = match.group("env").rstrip("*")
            kind = "figure" if env == "figure" else "table" if env == "table" else "equation"
            segment = (kind, match.group("env_body"), env)
        else:
            segment = ("equation", match.group("display_math"))
        if match.start() > pos:
            segments.append(("text", body[pos:match.start()]))
        if segment[0] == "equation" and len(segment) > 2:
            group_labels = [label for start, end, labels in equation_groups
                            if start <= match.start() < end for label in labels]
            segments.extend(
                ("equation", piece, segment[2],
                 {"equation_group_labels": group_labels} if group_labels else {})
                for piece in _split_labeled_equations(segment[1], segment[2])
            )
        else:
            segments.append(segment)
        pos = scan = end
    if pos < len(body):
        segments.append(("text", body[pos:]))
    return segments


def _split_labeled_equations(body: str, env: str) -> list[str]:
    """Keep separately numbered align equations as separate source blocks.

    A numbered equation can span several ``nonumber`` rows. Partition only at
    labeled top-level rows, retaining continuation rows and nested environments.
    A single labeled equation (or several aliases on one row) stays unchanged.
    """
    if env not in {"align", "alignat", "eqnarray", "gather", "flalign"}:
        return [body]
    rows = _split_top_level(body, "\\\\")
    labeled_rows = [row for row in rows if _LABEL_RE.search(row)]
    # Some authors put each label before its first row instead of after its
    # final continuation. In that convention the next label starts the next
    # equation, rather than finishing the current one.
    labels_start_equations = len(labeled_rows) > 1 and all(
        _LABEL_RE.match(row.lstrip()) for row in labeled_rows
    )
    groups: list[str] = []
    pending: list[str] = []
    for row in rows:
        if labels_start_equations and _LABEL_RE.search(row) and any(piece.strip() for piece in pending):
            groups.append("\\\\".join(pending))
            pending = []
        pending.append(row)
        if not labels_start_equations and _LABEL_RE.search(row):
            groups.append("\\\\".join(pending))
            pending = []
    if labels_start_equations and pending:
        groups.append("\\\\".join(pending))
        pending = []
    if len(groups) <= 1:
        return [body]
    if pending:
        groups[-1] += "\\\\" + "\\\\".join(pending)
    return groups


# ---------------------------------------------------------------------------
# 略語・用語集（glossaries / glossaries-extra / acronym / acro）
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class TexGlossaryEntry:
    key: str
    short: str
    long: str = ""
    first: str = ""
    plural: str = ""
    long_plural: str = ""
    acronym: bool = True


_GLOSSARY_DEF_RE = re.compile(
    r"\\(?P<cmd>newacronym|newabbreviation|newglossaryentry|longnewglossaryentry|DeclareAcronym|acrodef|acro|newacro)"
    r"(?![A-Za-z@])\s*(?:\[[^\]]*\])?\s*(?=\{)"
)
_GLOSSARY_REF_RE = re.compile(
    r"\\(?P<cmd>gls|Gls|GLS|glspl|Glspl|GLSpl|glstext|Glstext|glsfirst|Glsfirst|glsname|Glsname|"
    r"glssymbol|glsdesc|Glsdesc|glsentryshort|glsentrylong|glsentryname|glsentrytext|glsentrydesc|"
    r"glsxtrshort|glsxtrlong|glsxtrfull|"
    r"acrshort|Acrshort|ACRshort|acrshortpl|acrlong|Acrlong|acrlongpl|Acrlongpl|acrfull|Acrfull|acrfullpl|"
    r"acs|Acs|acsp|acl|Acl|aclp|Aclp|acf|Acf|acfp|Acfp|ac|Ac|acp|Acp|glslink|glsdisp)"
    r"(?![A-Za-z@])\*?\s*(?:\[[^\]]*\])?\s*(?=\{)"
)
_GLOSSARY_RESET_RE = re.compile(r"\\(?:glsresetall|acresetall|glsreset|acreset)(?![A-Za-z@])\s*(?:\{[^{}]*\})?")
_TEXORPDFSTRING_RE = re.compile(r"\\texorpdfstring\s*(?=\{)")
_HEADING_ARG_RE = re.compile(r"\\(?:part|chapter|section|subsection|subsubsection|paragraph|caption)\*?\s*(?:\[[^\]]*\])?\s*(?=\{)")
_MAX_GLOSSARY_ENTRIES = 2_000


def _split_kv(body: str) -> dict[str, str]:
    """``name={PVE}, description={prior-volume effect}`` を辞書にする（波括弧の入れ子を許す）。"""
    out: dict[str, str] = {}
    items: list[str] = []
    depth = 0
    buf: list[str] = []
    for char in body:
        if char == "{":
            depth += 1
        elif char == "}":
            depth = max(0, depth - 1)
        elif char == "," and depth == 0:
            items.append("".join(buf))
            buf = []
            continue
        buf.append(char)
    items.append("".join(buf))
    for item in items:
        if "=" not in item:
            continue
        key, _sep, value = item.partition("=")
        value = value.strip()
        if value.startswith("{") and value.endswith("}"):
            value = value[1:-1]
        out[key.strip().lower()] = value.strip()
    return out


def _extract_glossary(tex: str) -> dict[str, TexGlossaryEntry]:
    """論文の略語・用語集の定義を読む（``\\newacronym`` / ``\\newglossaryentry`` / acronym・acro）。"""
    entries: dict[str, TexGlossaryEntry] = {}
    for match in _GLOSSARY_DEF_RE.finditer(tex or ""):
        if len(entries) >= _MAX_GLOSSARY_ENTRIES:
            break
        cmd = match.group("cmd")
        key, pos = _read_balanced_braced(tex, match.end())
        if key is None:
            continue
        key = key.strip()
        pos = _skip_ws(tex, pos)
        if cmd in {"newacronym", "newabbreviation"}:
            short, pos = _read_balanced_braced(tex, pos)
            pos = _skip_ws(tex, pos)
            long, _pos = _read_balanced_braced(tex, pos)
            if short is None or long is None:
                continue
            entries[key] = TexGlossaryEntry(key, short.strip(), long.strip())
        elif cmd in {"acro", "acrodef", "newacro"}:
            short = key
            if pos < len(tex) and tex[pos] == "[":
                bracket, pos = _read_bracket_arg(tex, pos)
                short = (bracket or key).strip()
                pos = _skip_ws(tex, pos)
            long, _pos = _read_balanced_braced(tex, pos)
            if long is None:
                continue
            entries[key] = TexGlossaryEntry(key, short, long.strip())
        elif cmd == "DeclareAcronym":
            body, _pos = _read_balanced_braced(tex, pos)
            if body is None:
                continue
            kv = _split_kv(body)
            if kv.get("short"):
                entries[key] = TexGlossaryEntry(key, kv["short"], kv.get("long", ""),
                                                plural=kv.get("short-plural-form", ""),
                                                long_plural=kv.get("long-plural-form", ""))
        else:  # newglossaryentry / longnewglossaryentry
            body, pos = _read_balanced_braced(tex, pos)
            if body is None:
                continue
            kv = _split_kv(body)
            name = kv.get("text") or kv.get("name") or ""
            if not name:
                continue
            description = kv.get("description", "")
            if cmd == "longnewglossaryentry":
                pos = _skip_ws(tex, pos)
                description, _pos = _read_balanced_braced(tex, pos)
                description = (description or "").strip()
            # 略語の形の名前（空白を含まない短い語）で説明があるときは、初出を「説明 (略語)」にする。
            looks_abbrev = bool(re.fullmatch(r"\S{1,16}", re.sub(r"\$[^$]*\$", "", name))) and bool(description)
            entries[key] = TexGlossaryEntry(
                key, name, description if looks_abbrev else "",
                first=kv.get("first", ""), plural=kv.get("plural", ""), acronym=looks_abbrev,
            )
    return entries


def _capitalize(text: str, mode: str) -> str:
    if mode == "all":
        return text.upper()
    if mode == "first":
        idx = next((i for i, ch in enumerate(text) if ch.isalpha()), None)
        if idx is not None:
            return text[:idx] + text[idx].upper() + text[idx + 1:]
    return text


def _glossary_text(entry: TexGlossaryEntry | None, key: str, cmd: str, *, first_use: bool) -> str:
    """1 つの参照命令を本文の語にする。定義が読めなければ key をそのまま残す（残骸を出さない）。"""
    base = cmd.lower()
    caps = "all" if cmd in {"GLS", "GLSpl", "ACRshort"} else ("first" if cmd[:1].isupper() else "")
    plural = base.endswith("pl") or base in {"acsp", "aclp", "acfp", "acp"}
    if entry is None:
        return _capitalize(key, caps)
    short = (entry.plural if plural and entry.plural else entry.short + ("s" if plural else ""))
    long = entry.long
    if long and plural:
        long = entry.long_plural or long + "s"
    if base in {"glsentrylong", "acrlong", "acrlongpl", "acl", "aclp", "glsxtrlong", "glsdesc", "glsentrydesc"}:
        text = long or short
    elif base in {"acrfull", "acrfullpl", "acf", "acfp", "glsxtrfull"}:
        text = f"{long} ({short})" if long else short
    elif base in {"gls", "glspl", "ac", "acp"} and first_use:
        if entry.first:
            text = entry.first
        else:
            text = f"{long} ({short})" if long else short
    else:
        text = short
    return _capitalize(text, caps)


def _resolve_glossary(
    text: str,
    macros: dict[str, TexMacro] | None,
    glossary: dict[str, TexGlossaryEntry] | None,
    *,
    used: set[str] | None = None,
    headings_short: bool = True,
) -> str:
    """略語の参照（``\\gls{pve}`` / ``\\pve`` → ``\\gls{pve}\\xspace``）を文書順に語へ置き換える。

    初出は「フル表記 (略語)」、以後は略語（glossaries の既定と同じ）。節題・caption の中の参照は
    略語だけにして初出を消費しない。定義が読めない参照は key を残す。``\\texorpdfstring{TeX}{PDF}``
    は TeX 側だけを残し、``\\xspace`` は除く（U1 seq 3019 / 3094 / 3118）。
    """
    if not text:
        return text or ""
    text = _replace_command_args(text, _TEXORPDFSTRING_RE, lambda args: args[0], 2)
    has_refs = _GLOSSARY_REF_RE.search(text) is not None
    if macros and ("\\" in text):
        # 略語参照へ展開される引数なしの論文マクロ（``\\pve``）を先に開く（初出の順序を本文で決める）。
        def open_macro(match: re.Match[str]) -> str:
            macro = macros.get(match.group(0))
            if macro is None or macro.arg_count != 0 or macro.delimiter:
                return match.group(0)
            expanded = _expand_simple_macros(macro.replacement, macros)
            if _GLOSSARY_REF_RE.search(expanded):
                return expanded
            return match.group(0)

        opened = _CONTROL_SEQUENCE_RE.sub(open_macro, text)
        has_refs = has_refs or opened != text
        text = opened
    if not has_refs:
        return _XSPACE_RE.sub("", text) if "\\xspace" in text else text
    used = used if used is not None else set()
    entries = glossary or {}
    heading_spans: list[tuple[int, int]] = []
    if headings_short:
        for match in _HEADING_ARG_RE.finditer(text):
            _body, end = _read_balanced_braced(text, match.end())
            if _body is not None:
                heading_spans.append((match.end(), end))

    out: list[str] = []
    pos = 0
    for match in _GLOSSARY_REF_RE.finditer(text):
        if match.start() < pos:
            continue
        key, end = _read_balanced_braced(text, match.end())
        if key is None:
            continue
        key = key.strip()
        cmd = match.group("cmd")
        out.append(text[pos:match.start()])
        if cmd in {"glslink", "glsdisp"}:
            end_ws = _skip_ws(text, end)
            shown, shown_end = _read_balanced_braced(text, end_ws)
            if shown is not None:
                out.append(shown)
                pos = shown_end
                used.add(key)
                continue
        in_heading = any(start <= match.start() < stop for start, stop in heading_spans)
        first_use = key not in used and not in_heading
        out.append(_glossary_text(entries.get(key), key, cmd, first_use=first_use))
        if cmd.lower() in {"gls", "glspl", "ac", "acp"} and not in_heading:
            used.add(key)
        # ``\\gls{key}[挿入]`` の挿入句はそのまま後ろに置く。
        pos = end
        if pos < len(text) and text[pos] == "[":
            insert, after = _read_bracket_arg(text, pos)
            if insert is not None:
                out.append(insert)
                pos = after
    out.append(text[pos:])
    resolved = "".join(out)
    resolved = _GLOSSARY_RESET_RE.sub("", resolved)
    return _XSPACE_RE.sub("", resolved)


def _replace_command_args(text: str, pattern: re.Pattern[str], render, arg_count: int) -> str:
    """``\\cmd{a}{b}`` 型の命令を ``render([a, b])`` に置き換える（引数が読めなければ残す）。"""
    if not pattern.search(text):
        return text
    out: list[str] = []
    pos = 0
    for match in pattern.finditer(text):
        if match.start() < pos:
            continue
        args: list[str] = []
        cursor = match.end()
        for _ in range(arg_count):
            cursor = _skip_ws(text, cursor)
            arg, cursor_next = _read_balanced_braced(text, cursor)
            if arg is None:
                break
            args.append(arg)
            cursor = cursor_next
        if len(args) != arg_count:
            continue
        out.append(text[pos:match.start()])
        out.append(render(args))
        pos = cursor
    out.append(text[pos:])
    return "".join(out)


def _paragraphs(text: str) -> list[str]:
    text = re.sub(r"\\(?:maketitle|tableofcontents|bibliography|bibliographystyle)\b(?:\{[^{}]*\})?", "\n\n", text)
    return [part for part in re.split(r"\n\s*\n+", text) if part.strip()]


#: 描画の環境（座標と線の命令の並び。式・本文として読める中身を持たない）。
_DRAWING_ENVS = ("picture", "tikzpicture", "pspicture")
_DRAWING_ENV_TOKEN_RE = re.compile(r"\\(?P<kind>begin|end)\s*\{(?P<env>picture|tikzpicture|pspicture)\}")
#: 描画にだけ効く長さ・線の太さの指定（環境の外に置かれる）。
_DRAWING_SETUP_RE = re.compile(
    r"\\setlength\s*\{?\s*\\unitlength\s*\}?\s*\{[^{}]*\}"
    r"|\\unitlength\s*=?\s*[-+.\d]+\s*(?:pt|cm|mm|in|em|ex|bp)\b"
    r"|\\linethickness\s*\{[^{}]*\}"
)
#: 描画を外した跡の印（本文では消し、式の中では :data:`DRAWING_MATH_MARKER` に置く）。
_DRAWING_SENTINEL = "\\egdrawing"
_DRAWING_SENTINEL_RE = re.compile(r"\$\s*\\egdrawing(?![A-Za-z@])\s*\$|\\egdrawing(?![A-Za-z@])")
#: 式の中に描画があった位置の印（座標の並びを式として渡さない）。
DRAWING_MATH_MARKER = r"\text{[diagram]}"


def _omit_drawing_environments(body: str) -> tuple[str, int]:
    """``picture`` 等の描画環境を外し、跡に印を置く（入れ子を数える。戻り値は外した数）。"""
    if not body or "\\begin" not in body:
        return body or "", 0
    out: list[str] = []
    pos = 0
    depth = 0
    start = 0
    count = 0
    for match in _DRAWING_ENV_TOKEN_RE.finditer(body):
        if match.group("kind") == "begin":
            if depth == 0:
                out.append(body[pos:match.start()])
                start = match.start()
            depth += 1
        elif depth:
            depth -= 1
            if depth == 0:
                out.append(f" {_DRAWING_SENTINEL} ")
                pos = match.end()
                count += 1
    if depth:
        # 閉じていない描画は触らない（どこまでが描画か決められない）。
        out.append(body[start:] if start >= pos else body[pos:])
    else:
        out.append(body[pos:])
    text = "".join(out)
    if count:
        text = _DRAWING_SETUP_RE.sub("", text)
    return text, count


_EQUATION_GRAPHICS_RE = re.compile(
    r"\\raisebox\s*\{[^{}]*\}\s*(?:\[[^\]]*\]\s*)*\{\s*\\includegraphics\s*(?:\[[^\]]*\])?\s*\{[^{}]*\}\s*\}"
    r"|\\includegraphics\s*(?:\[[^\]]*\])?\s*\{[^{}]*\}"
)
#: 式の両辺を分ける関係（描画だけの辺を見つけるため）。
_DRAWING_RELATION_RE = re.compile(
    r"\\(?:longmapsto|mapsto|longrightarrow|rightarrow|to|equiv|simeq|approx|sim|Longrightarrow)(?![A-Za-z])|:=|=|&"
)
_DRAWING_FILLER_RE = re.compile(
    r"\\(?:quad|qquad|,|;|:|!| |left|right|big|Big|bigg|Bigg|nonumber|notag)(?![A-Za-z])|\\\\|[\s.,;{}()]"
)


def is_drawing_only_equation(latex: str) -> bool:
    """描画の印を含み、印のほかに式の中身が無い辺がある式（``\\Gamma_5 = [図]`` / ``[図] \\longmapsto …``）。

    こうした「式」は図の注記であって、式として意味を解析させない（IK-1421）。印が因子の 1 つに
    すぎない式（``Z = \\sum \\prod_f (2j_f+1) \\prod_v [図]``）は式のまま残す。
    """
    if DRAWING_MATH_MARKER not in (latex or ""):
        return False
    sides = _DRAWING_RELATION_RE.split(latex)
    marker_only = False
    content_sides = 0
    for side in sides:
        rest = _DRAWING_FILLER_RE.sub("", side.replace(DRAWING_MATH_MARKER, ""))
        if rest:
            content_sides += 1
        elif DRAWING_MATH_MARKER in side:
            marker_only = True
    # 図だけの辺があり、図のほかに関係で結ばれた中身が 2 辺そろっていない（``A = [図] = e\\gamma\\delta``
    # のように図を挟んで式が成り立っているものは式のまま）。
    return marker_only and content_sides <= 1


def _drop_drawing_sentinel(text: str) -> str:
    if not text or "egdrawing" not in text:
        return text or ""
    return re.sub(r"[ \t]{2,}", " ", _DRAWING_SENTINEL_RE.sub(" ", text))


def _clean_equation(
    text: str,
    *,
    macros: dict[str, TexMacro] | None = None,
    env: str | None = None,
    labels: dict[str, "TexLabelTarget"] | None = None,
) -> str:
    cleaned = text.strip()
    if "egdrawing" in cleaned:
        cleaned = re.sub(r"\\egdrawing(?![A-Za-z@])", lambda _m: DRAWING_MATH_MARKER, cleaned)
    if "includegraphics" in cleaned:
        # 式の中に貼った画像（``\\prod_v \\raisebox{-1.6cm}{\\includegraphics{Euclidean.pdf}}``）も
        # 描画の印に置く。ファイル名・寸法を式として渡さない（IK-1421）。
        cleaned = _EQUATION_GRAPHICS_RE.sub(lambda _m: DRAWING_MATH_MARKER, cleaned)
    if env == "alignat":
        # ``\\begin{alignat}{2}`` の列数の引数は式の中身ではない。
        cleaned = re.sub(r"^\{\s*\d+\s*\}", "", cleaned).strip()
    cleaned = re.sub(r"^\$\$|\$\$$", "", cleaned)
    cleaned = re.sub(r"^\\\[|\\\]$", "", cleaned)
    cleaned = _LABEL_RE.sub("", cleaned)
    cleaned = _expand_simple_macros(cleaned, _math_mode_macros(macros))
    cleaned = _expand_package_math(cleaned, macros)
    cleaned = _XSPACE_RE.sub("", cleaned)
    cleaned = _unwrap_ensuremath(cleaned)
    cleaned = _replace_math_refs(cleaned, labels)
    cleaned = _MATH_LAYOUT_COMMAND_RE.sub("", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return _renderable_equation_latex(cleaned, env=env)


_XSPACE_RE = re.compile(r"\\xspace(?![A-Za-z@])\s*(?:\{\})?")
_UNESCAPED_DOLLAR_RE = re.compile(r"(?<!\\)\$")
_MATH_MODE_MACRO_CACHE: dict[int, tuple[dict, dict]] = {}


def _text_body_as_math(replacement: str) -> str:
    """地の文用のマクロ本体（``$\\Lambda$CDM``）を数式の中に入れられる形にする。

    数式の中で ``$…$`` 入りの本体を展開すると ``$$\\Lambda$CDM$`` になり、先頭の ``$$`` が
    display math の開きと読まれて数百字が 1 数式になる（U1 seq 3022 / 3076 / 3091 / 3112）。
    ``$`` の内側は数式のまま、外側の語は ``\\text{…}`` に包む（``\\ensuremath`` と同じ扱い）。
    """
    parts = _UNESCAPED_DOLLAR_RE.split(replacement)
    out: list[str] = []
    for idx, part in enumerate(parts):
        if idx % 2 == 1:
            out.append(part)
        elif part.strip():
            out.append(f"\\text{{{part}}}")
        else:
            out.append(part)
    return "".join(out)


def _math_mode_macros(macros: dict[str, TexMacro] | None) -> dict[str, TexMacro]:
    """数式の中で展開するときのマクロ表（本体に ``$`` を含むものだけ数式向けに直す）。"""
    if not macros:
        return {}
    cached = _MATH_MODE_MACRO_CACHE.get(id(macros))
    if cached is not None and cached[0] is macros:
        return cached[1]
    derived = {
        name: (
            TexMacro(macro.name, _text_body_as_math(macro.replacement), macro.arg_count, macro.delimiter)
            if _UNESCAPED_DOLLAR_RE.search(macro.replacement)
            else macro
        )
        for name, macro in macros.items()
    }
    if len(_MATH_MODE_MACRO_CACHE) > 64:
        _MATH_MODE_MACRO_CACHE.clear()
    _MATH_MODE_MACRO_CACHE[id(macros)] = (macros, derived)
    return derived


def _replace_math_refs(latex: str, labels: dict[str, "TexLabelTarget"] | None = None) -> str:
    def replace(match: re.Match[str]) -> str:
        key = _label_key(match.group("key"))
        if not key:
            return ""
        target = (labels or {}).get(key)
        token = target.number if target and target.number else key
        if match.group("cmd") == "eqref":
            return f"({token})"
        return token

    return _MATH_REF_COMMAND_RE.sub(replace, latex or "")


_DEFINITION_CMD_RE = re.compile(
    r"\\(?P<cmd>def|gdef|edef|xdef|let|newcommand|renewcommand|providecommand|DeclareRobustCommand"
    r"|DeclareMathOperator|newenvironment|renewenvironment)(?![A-Za-z@])\*?"
)
_LET_RE = re.compile(r"\s*\\(?:[A-Za-z@]+|.)\s*=?\s*(?:\\(?:[A-Za-z@]+|.)|[^\s\\{}])")


def _definition_end(text: str, match: re.Match[str]) -> int | None:
    """マクロ定義の終わりの位置。形が読めない定義は ``None``（触らない）。"""
    cmd = match.group("cmd")
    pos = _skip_ws(text, match.end())
    if cmd == "let":
        let = _LET_RE.match(text, pos)
        return let.end() if let else None
    if cmd in _MACRO_DEF_COMMANDS:
        name, pos = _read_control_sequence(text, pos)
        brace = text.find("{", pos)
        # 名前から本体までは引数の並びだけ（段落をまたがない）。
        if not name or brace == -1 or brace - pos > 80 or "\n\n" in text[pos:brace]:
            return None
        body, end = _read_balanced_braced(text, brace)
        return None if body is None else end
    if pos < len(text) and text[pos] == "{":
        name, pos = _read_balanced_braced(text, pos)
    else:
        name, pos = _read_control_sequence(text, pos)
    if not name:
        return None
    pos = _skip_ws(text, pos)
    while pos < len(text) and text[pos] == "[":
        arg, pos = _read_bracket_arg(text, pos)
        if arg is None:
            return None
        pos = _skip_ws(text, pos)
    for _ in range(2 if cmd.endswith("environment") else 1):
        body, pos = _read_balanced_braced(text, _skip_ws(text, pos))
        if body is None:
            return None
    return pos


def _drop_macro_definitions(body: str) -> tuple[str, str]:
    """``\\begin{document}`` の後ろに書かれたマクロの定義を外す。戻り値は（本文, 外した定義）。

    定義は :func:`_extract_simple_macros` が全文から読み終えている。本文に残すと、本体だけが地の文に流れて
    「``[1]Eq. (#1)``」「``${1\\over2}$12 $\\alpha$ …``」のような段落になる（IK-1463）。
    """
    if not body or "\\" not in body:
        return body or "", ""
    out: list[str] = []
    dropped: list[str] = []
    pos = 0
    for match in _DEFINITION_CMD_RE.finditer(body):
        if match.start() < pos:
            continue
        end = _definition_end(body, match)
        if end is None:
            continue
        head = body[pos:match.start()]
        out.append(head)
        dropped.append(body[match.start():end])
        # 定義だけの行は行ごと外す（空行を残すと段落が割れる）。
        line_start = not body[:match.start()].rstrip(" \t") or body[:match.start()].rstrip(" \t").endswith("\n")
        newline = re.compile(r"[ \t]*\n").match(body, end) if line_start else None
        pos = newline.end() if newline else end
    if not dropped:
        return body, ""
    out.append(body[pos:])
    return "".join(out), "\n".join(dropped)


#: 箱を重ねて記号を組む命令（``\\raise`` / ``\\rlap`` …）。
_BOX_BUILD_RE = re.compile(r"\\(?:raise|lower|rlap|llap|raisebox|kern|setbox|vcenter)(?![A-Za-z@])")
#: 箱の組み立てにしか効かない命令・寸法・区切り。外して残るのが、紙面に見える字。
_BOX_NOISE_RE = re.compile(
    r"\\(?:displaystyle|textstyle|scriptstyle|scriptscriptstyle|rm|bf|sf|it|mathrm|mathrel|mathop|mathbin|hbox|mbox"
    r"|vbox|rlap|llap|setbox|box|wd|ht|dp|kern|raise|lower|raisebox|vrule|hrule|hss|hfil|hfill|buildrel|over|stackrel"
    r"|overset|underset|mathchoice|text|textrm|ensuremath|vcenter|hskip|relax)(?![A-Za-z@])"
    r"|\\[,;:! ]|\b(?:height|width|depth|to|spread)(?![A-Za-z])"
    r"|[-+]?(?:\d+\.?\d*|\.\d+)\s*(?:pt|cm|mm|in|em|ex|bp|mu)?|[-+=.${}\s]"
)
_STACKED_RELATIONS = {
    frozenset({"<", "\\sim"}): "\\lesssim",
    frozenset({">", "\\sim"}): "\\gtrsim",
    frozenset({"<", "\\approx"}): "\\lessapprox",
    frozenset({">", "\\approx"}): "\\gtrapprox",
}


def _simplify_box_symbol(replacement: str) -> str:
    """箱を重ねて組んだ記号を、同じ字の標準の命令に直す（IK-1463）。

    amssymb の無い時代の原稿は ``\\lesssim`` を ``\\mathrel{\\rlap{\\raise.5ex\\hbox{$<$}}…}``、
    ``\\mathbb{C}`` を「縦棒を重ねた C」の ``\\mathchoice`` 4 通りで組む。箱の命令は画面で描けず、展開すると
    本文に数百字の残骸が入る。寸法と箱の命令を外して残った字が、不等号と波線の組か、縦棒つきの大文字 1 つの
    ときだけ直す。ほかの ``\\mathchoice`` は 1 つ目（表示用）の組み方だけを残す。
    """
    if not replacement or not (_BOX_BUILD_RE.search(replacement) or "\\mathchoice" in replacement):
        return replacement
    residue = _BOX_NOISE_RE.sub(" ", replacement)
    tokens = re.findall(r"\\[A-Za-z@]+|\\.|\S", residue)
    if _BOX_BUILD_RE.search(replacement):
        relation = _STACKED_RELATIONS.get(frozenset(tokens)) if len(tokens) <= 8 else None
        if relation:
            return relation
        if "\\vrule" in replacement and len(set(tokens)) == 1 and re.fullmatch(r"[A-Z]", tokens[0]):
            return f"\\mathbb{{{tokens[0]}}}"
    start = replacement.find("\\mathchoice")
    if start == -1:
        return replacement
    pos = start + len("\\mathchoice")
    choices: list[str] = []
    for _ in range(4):
        choice, pos = _read_balanced_braced(replacement, _skip_ws(replacement, pos))
        if choice is None:
            return replacement
        choices.append(choice)
    return replacement[:start] + "{" + choices[0] + "}" + replacement[pos:]


def _extract_simple_macros(tex: str) -> dict[str, TexMacro]:
    """Collect simple TeX macros that can be expanded with bounded parsing.

    This intentionally handles only zero-argument and one-required-argument
    definitions. More complex TeX macros are skipped to avoid corrupting source
    math.
    """
    macros: dict[str, TexMacro] = {}
    pos = 0
    while len(macros) < _MAX_SIMPLE_MACROS:
        idx = tex.find("\\", pos)
        if idx == -1:
            break
        command, after = _read_control_sequence(tex, idx)
        if not command:
            pos = idx + 1
            continue
        name = command[1:]
        if name in _MACRO_DEF_COMMANDS:
            parsed = _parse_def_macro(tex, after)
        elif name in _NEWCOMMAND_NAMES:
            parsed = _parse_newcommand_macro(tex, after)
        else:
            parsed = None
        if parsed:
            macro, end = parsed
            if "\\xspace" in macro.replacement:
                # ``\xspace`` は「後ろが語なら空白を入れる」だけの組版指示。展開先に残すと数式の中で
                # 未知の命令になり、地の文では数式の目印に誤読される（U1 seq 3022 / 3076）。
                macro = TexMacro(macro.name, _XSPACE_RE.sub("", macro.replacement).strip(), macro.arg_count, macro.delimiter)
            simplified = _simplify_box_symbol(macro.replacement) if macro.arg_count == 0 else macro.replacement
            if simplified != macro.replacement:
                macro = TexMacro(macro.name, simplified, macro.arg_count, macro.delimiter)
            if _is_safe_simple_macro(macro):
                macros[macro.name] = macro
            pos = end
        else:
            pos = after
    if _declares_math_package(tex):
        # physics / tensor 等の命令は KaTeX が知らない。論文がそのパッケージを宣言しているときだけ、
        # 式の掃除で標準の LaTeX に展開する（IK-1221。規則の正本は agents/tex_package_macros.py）。
        macros[_PACKAGE_MACROS_MARKER] = TexMacro(_PACKAGE_MACROS_MARKER, "", 0)
    return macros


#: 式の掃除でパッケージの命令を展開する印（マクロ表に相乗りさせる。本文に現れない名前）。
_PACKAGE_MACROS_MARKER = "\\@egpackagemacros"
#: 展開の規則を持つパッケージ（``\\usepackage{physics}`` 等）。
_MATH_PACKAGES = frozenset({"physics", "physics2", "tensor", "braket"})


def _declares_math_package(tex: str) -> bool:
    for match in _USEPACKAGE_RE.finditer(_preamble(tex or "")):
        names = {name.strip() for name in match.group(1).split(",")}
        if names & _MATH_PACKAGES:
            return True
    return False


def _expand_package_math(latex: str, macros: dict[str, TexMacro] | None) -> str:
    if not latex or not macros or _PACKAGE_MACROS_MARKER not in macros:
        return latex
    from episteme_graph.agents.tex_package_macros import expand_package_macros

    return expand_package_macros(latex)


def _expand_simple_macros(latex: str, macros: dict[str, TexMacro]) -> str:
    if not latex or not macros:
        return latex
    expanded = latex
    for _ in range(_MAX_MACRO_EXPANSION_PASSES):
        changed = False
        parts: list[str] = []
        pos = 0
        for match in _CONTROL_SEQUENCE_RE.finditer(expanded):
            macro = macros.get(match.group(0))
            if macro is None or match.start() < pos:
                continue
            replacement = macro.replacement
            end = match.end()
            if macro.delimiter:
                if not expanded.startswith(macro.delimiter, end):
                    continue
                end += len(macro.delimiter)
            if macro.arg_count:
                args: list[str] = []
                cursor = end
                for _ in range(macro.arg_count):
                    arg_start = _skip_ws(expanded, cursor)
                    arg, arg_end = _read_macro_argument(expanded, arg_start)
                    if arg is None:
                        break
                    args.append(arg)
                    cursor = arg_end
                if len(args) != macro.arg_count:
                    continue
                # ``#1`` … ``#9`` を一度に置き換える（引数の中の ``#`` を二度読まない）。
                template = replacement

                def fill(m: re.Match[str], template: str = template) -> str:
                    arg = args[int(m.group(1)) - 1]
                    # ``\\langle#1`` + ``W`` → ``\\langle W``（詰めると ``\\langleW`` という別の制御語になる）。
                    if arg[:1].isalpha() and re.search(r"\\[A-Za-z@]+$", template[:m.start()]):
                        return " " + arg
                    return arg

                replacement = re.sub(r"#([1-9])", fill, template)
                end = cursor
            before = expanded[pos:match.start()] or ("".join(parts) if parts else "")
            parts.append(expanded[pos:match.start()])
            if replacement[:1].isalpha() and re.search(r"\\[A-Za-z@]+$", before):
                # ``\\to\\gsc`` → ``\\to G_…``（前の制御語と展開結果の英字を詰めない — J0）。
                parts.append(" ")
            parts.append(replacement)
            if (
                end < len(expanded)
                and expanded[end].isalpha()
                and re.search(r"\\[A-Za-z@]+$", replacement)
            ):
                # 展開結果が制御語で終わり、次が英字なら語の区切りを残す（``\\to`` + ``G`` → ``\\to G``。
                # 詰めると ``\\toG`` という別の制御語になる — J0）。
                parts.append(" ")
            pos = end
            changed = True
        if not changed:
            break
        parts.append(expanded[pos:])
        expanded = "".join(parts)
    return expanded


#: 環境の開始・終了・節見出しだけを置き換える別名マクロ（``\\newcommand{\\be}{\\begin{equation}}`` /
#: ``\\newcommand\\acknowledgments{\\section*{Acknowledgments}}``）の置き換え先。
_STRUCTURAL_ALIAS_RE = re.compile(
    # 位置の指定つき（``\\def\\bfig{\\begin{figure}[h]}``）と、画像の命令の別名（``\\def\\ig{\\includegraphics}``）も
    # 構造の別名。開かないと図が切り出されず、``$\\begin{figure}[h]$`` と caption が本文に混ざる（IK-1463）。
    r"^\s*(?:\\begin\s*\{[A-Za-z*]+\}(?:\s*\[[^\]]*\])?|\\end\s*\{[A-Za-z*]+\}"
    r"|\\includegraphics\*?(?:\s*\[[^\]]*\])?"
    r"|\\(?:section|subsection|subsubsection|paragraph)\*?\s*\{[^{}]*\})\s*$"
)
#: 別名の置き換え先の前後に付く、組版にしか効かない命令（``\\newcommand{\\be}{\\nopagebreak[3]\\begin{equation}}``）。
#: 環境の印を判定する前に外す。外さないと別名が環境として戻らず、式が地の文に流れて
#: ``\\int`` / ``\\prod`` / ``\\langle`` が剥がれた断片になる（IK-1380）。
_LAYOUT_NOOP_RE = re.compile(
    r"\\(?:nopagebreak|pagebreak|nolinebreak|linebreak|allowbreak|goodbreak|filbreak)(?![A-Za-z@])\s*(?:\[\s*\d\s*\])?"
    r"|\\(?:noindent|indent|par|medskip|smallskip|bigskip|vfill|hfill|centering|relax|null)(?![A-Za-z@])"
    r"|\\(?:vspace|hspace|vskip)\*?\s*(?:\{[^{}]*\}|[-+.\d]+\s*(?:pt|cm|mm|in|em|ex)\b)"
)


def _strip_layout_noops(replacement: str) -> str:
    return _LAYOUT_NOOP_RE.sub("", replacement or "").strip()


def _expand_structural_aliases(text: str, macros: dict[str, TexMacro] | None) -> str:
    """本文の構造を決める別名マクロだけを先に展開する（IK-0696 系・2610.08908）。

    ``\\be … \\ee`` / ``\\beqa … \\eeqa`` / ``\\bseq … \\eseq`` のように環境を別名で書く論文で、
    数式環境を数式ブロックとして切り出す前に元の ``\\begin{…}`` / ``\\end{…}`` へ戻す。
    戻さないと地の文のマクロ展開（:func:`_text_mode_macro_math`）が ``$\\begin{eqnarray}$`` を
    作り、式の中身が平文化されて ``\\partial`` 等が剥がれた断片が本文に残る。
    展開するのは引数を取らず、置き換え先が環境の印か節見出し 1 つだけのマクロに限る。
    """
    if not text or not macros:
        return text or ""
    aliases = {
        name: _strip_layout_noops(macro.replacement)
        for name, macro in macros.items()
        if macro.arg_count == 0 and _STRUCTURAL_ALIAS_RE.match(_strip_layout_noops(macro.replacement))
    }
    if aliases:
        def replace(match: re.Match[str]) -> str:
            return aliases.get(match.group(0), match.group(0))

        text = _CONTROL_SEQUENCE_RE.sub(replace, text)
    # 参照の別名（``\\newcommand{\\eq}[1]{(\\ref{#1})}``）も本文の段で開く。地の文では引数つきの
    # マクロを展開しないので、開かないと ``\\eq{gauge}`` が命令ごと消えて「gives rise to gauge.」の
    # ように番号の代わりにラベルの名前が残る（IK-1385）。
    ref_aliases = {
        name: macro for name, macro in macros.items()
        if macro.arg_count == 1 and _REFERENCE_ALIAS_RE.match(macro.replacement or "")
    }
    if ref_aliases:
        text = _expand_simple_macros(text, ref_aliases)
    # 引数で式を包む環境の別名（``\\def\\eq#1{\\begin{equation}#1\\end{equation}}`` /
    # ``\\def\\eqs#1{\\eq{\\Align{#1}}}``）も本文の段で開く。開かないと ``\\eq{…}`` の中の式が
    # 地の文に流れ、式ブロックが 1 つもできない（IK-1421・2611.39722）。
    wrappers = _environment_wrapper_macros(macros)
    if wrappers:
        text = _expand_simple_macros(text, wrappers)
    return text


#: 環境の別名マクロが包んでよい環境（数式の環境と、その中で使う整列・場合分けの環境）。
_WRAPPER_ENVS = _MATH_ENV_BASE | {
    "aligned", "gathered", "alignedat", "cases", "matrix", "pmatrix", "bmatrix", "vmatrix", "array",
}
_WRAPPER_ENV_RE = re.compile(r"\\(?:begin|end)\s*\{(?P<env>[A-Za-z*]+)\}")
_WRAPPER_RESIDUE_RE = re.compile(
    r"\\label\s*\{#\d\}|#\d|[{}\s]|\\\\|\\(?:nonumber|notag|displaystyle)(?![A-Za-z@])"
)


def _environment_wrapper_macros(macros: dict[str, TexMacro]) -> dict[str, TexMacro]:
    """引数を環境で包むだけのマクロ（置き換え先が ``\\begin``/``\\end``・引数・``\\label{#n}``・
    ほかの包みマクロの呼び出しだけ）。包む環境は :data:`_WRAPPER_ENVS` に限る（図・引用の箱は開かない）。"""
    candidates: dict[str, tuple[TexMacro, set[str], bool]] = {}
    for name, macro in macros.items():
        if not (1 <= macro.arg_count <= 2) or macro.delimiter:
            continue
        body = macro.replacement or ""
        envs = [m.group("env") for m in _WRAPPER_ENV_RE.finditer(body)]
        if any(env.rstrip("*") not in _WRAPPER_ENVS for env in envs):
            continue
        rest = _WRAPPER_RESIDUE_RE.sub("", _WRAPPER_ENV_RE.sub("", body))
        calls = set(_CONTROL_SEQUENCE_RE.findall(rest))
        if _CONTROL_SEQUENCE_RE.sub("", rest):
            continue  # 包む以外の文字（記号・語）を足すマクロは開かない
        candidates[name] = (macro, calls, bool(envs))
    # ほかの包みマクロだけを呼び、どこかで環境に届くものに絞る（不動点）。
    keep = {name for name, (_m, calls, has_env) in candidates.items() if has_env and not calls}
    changed = True
    while changed:
        changed = False
        for name, (_m, calls, _has_env) in candidates.items():
            if name not in keep and calls and calls <= keep | {name} and calls - {name}:
                keep.add(name)
                changed = True
    return {name: candidates[name][0] for name in keep}


#: 置き換え先が参照 1 つ（前後の括弧・語・空白だけ）の別名マクロ。
_REFERENCE_ALIAS_RE = re.compile(
    r"^[^\\{}]{0,20}\\(?:ref|eqref|autoref|cref|Cref)\s*\{#1\}[^\\{}]{0,10}$"
)


def _parse_def_macro(text: str, pos: int) -> tuple[TexMacro, int] | None:
    pos = _skip_ws(text, pos)
    macro_name, pos = _read_control_sequence(text, pos)
    if not macro_name:
        return None
    pos = _skip_ws(text, pos)
    arg_count = 0
    delimiter = ""
    # 引数の並び ``#1#2…`` だけ（区切り文字つきの引数は扱わない）。
    while pos < len(text) and text[pos] == "#":
        if pos + 1 >= len(text) or text[pos + 1] != str(arg_count + 1):
            return None
        arg_count += 1
        pos = _skip_ws(text, pos + 2)
    if arg_count == 0 and pos < len(text) and text[pos] != "{":
        # ``\\def\\SU(2){…}``: 命令名の直後に要求する決まった文字列（引数なし）。
        brace = text.find("{", pos)
        literal = text[pos:brace] if brace != -1 else ""
        if not literal or len(literal) > 20 or re.search(r"[#\\\s%}]", literal):
            return None
        delimiter = literal
        pos = brace
    if pos >= len(text) or text[pos] != "{":
        return None
    replacement, end = _read_balanced_braced(text, pos)
    if replacement is None:
        return None
    return TexMacro(macro_name, replacement.strip(), arg_count, delimiter), end


def _parse_newcommand_macro(text: str, pos: int) -> tuple[TexMacro, int] | None:
    pos = _skip_ws(text, pos)
    if pos < len(text) and text[pos] == "*":
        pos = _skip_ws(text, pos + 1)
    if pos < len(text) and text[pos] == "{":
        macro_token, pos = _read_balanced_braced(text, pos)
        if macro_token is None:
            return None
        macro_name = macro_token.strip()
    else:
        macro_name, pos = _read_control_sequence(text, pos)
    if not macro_name:
        return None
    pos = _skip_ws(text, pos)
    arg_count = 0
    if pos < len(text) and text[pos] == "[":
        arg_text, pos = _read_bracket_arg(text, pos)
        if arg_text is None:
            return None
        arg_text = arg_text.strip()
        if not re.fullmatch(r"[0-9]?", arg_text):
            return None
        arg_count = int(arg_text or "0")
        pos = _skip_ws(text, pos)
    if pos < len(text) and text[pos] == "[":
        return None
    if pos >= len(text) or text[pos] != "{":
        return None
    replacement, end = _read_balanced_braced(text, pos)
    if replacement is None:
        return None
    return TexMacro(macro_name, replacement.strip(), arg_count), end


def _read_control_sequence(text: str, pos: int) -> tuple[str | None, int]:
    if pos >= len(text) or text[pos] != "\\":
        return None, pos
    match = _CONTROL_SEQUENCE_RE.match(text, pos)
    if not match:
        return None, pos
    return match.group(0), match.end()


def _read_balanced_braced(text: str, pos: int) -> tuple[str | None, int]:
    if pos >= len(text) or text[pos] != "{":
        return None, pos
    depth = 0
    escaped = False
    for idx in range(pos, len(text)):
        char = text[idx]
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return text[pos + 1:idx], idx + 1
    return None, pos


def _read_macro_argument(text: str, pos: int) -> tuple[str | None, int]:
    """引数 1 つを読む（``{…}`` か、波括弧の無い 1 トークン = 制御語か 1 文字。TeX と同じ）。

    ``\\bk{W}\\psi`` の 2 つ目の引数は ``\\psi``。区切りの記号（``}`` ``&`` ``^`` ``_`` ``$``）は
    引数にしない（式の断片で取り違えないため）。"""
    if pos >= len(text):
        return None, pos
    if text[pos] == "{":
        return _read_balanced_braced(text, pos)
    if text[pos] == "\\":
        token, end = _read_control_sequence(text, pos)
        if not token or token == "\\\\":
            return None, pos
        return token, end
    if text[pos] in "}&^_$%#~":
        return None, pos
    return text[pos], pos + 1


def _read_bracket_arg(text: str, pos: int) -> tuple[str | None, int]:
    if pos >= len(text) or text[pos] != "[":
        return None, pos
    end = text.find("]", pos + 1)
    if end == -1:
        return None, pos
    return text[pos + 1:end], end + 1


def _skip_ws(text: str, pos: int) -> int:
    while pos < len(text) and text[pos].isspace():
        pos += 1
    return pos


def _is_safe_simple_macro(macro: TexMacro) -> bool:
    if not macro.name.startswith("\\"):
        return False
    if not 0 <= macro.arg_count <= 9:
        return False
    if macro.delimiter and macro.arg_count:
        return False
    # 置き換え先が参照できるのは宣言した数までの引数だけ（``#`` の他の用法は扱わない）。
    allowed = "".join(str(i) for i in range(1, macro.arg_count + 1))
    invalid_arg_refs = re.sub(rf"#[{allowed}]", "", macro.replacement) if allowed else macro.replacement
    if "#" in invalid_arg_refs:
        return False
    if len(macro.name) > 80 or len(macro.replacement) > 500:
        return False
    if re.search(r"\\(?:def|gdef|edef|xdef|newcommand|renewcommand|providecommand)\b", macro.replacement):
        return False
    return True


def _renderable_equation_latex(latex: str, *, env: str | None = None) -> str:
    """Keep TeX source-backed equations renderable after stripping env wrappers."""
    cleaned = (latex or "").strip()
    if not cleaned:
        return ""
    cleaned = re.sub(r"\\(?:nonumber|notag)\b", "", cleaned).strip()
    has_environment = bool(re.search(r"\\begin\{[^{}]+\}", cleaned))
    has_alignment = bool(re.search(r"(?<!\\)&", cleaned) or re.search(r"\\\\", cleaned))
    if env in _ALIGNMENT_ENVS:
        # 別名マクロが前後に置いた空の行（``\\\\#1\\\\``）は式の中身ではない。
        cleaned = re.sub(r"^(?:\\\\\s*)+(?!\[)|(?:\s*\\\\)+$", "", cleaned).strip()
        return rf"\begin{{aligned}} {cleaned} \end{{aligned}}"
    if has_alignment and not has_environment:
        return rf"\begin{{aligned}} {cleaned} \end{{aligned}}"
    return cleaned


def _label_key(value: str) -> str:
    """``\\label`` / ``\\ref`` のキーの正規化（空白を除く — ``eq: tri-def`` → ``eq:tri-def``。J0）。

    LaTeX はキーの空白も字として扱うが、論文内では定義と参照が同じ書き方なので、空白を除いても
    対応は変わらない。下流（式 ID ``eq_tri-def``・ラベル検証）は空白の無いキーを前提にする。
    """
    return re.sub(r"\s+", "", value or "")


def _extract_equation_label(text: str) -> str | None:
    match = _LABEL_RE.search(text)
    return (_label_key(match.group(1)) or None) if match else None


def _split_tex_keys(value: str) -> list[str]:
    return [part.strip() for part in (value or "").split(",") if part.strip()]


def _tex_reference_metadata(text: str, bibliography: dict[str, dict] | None = None) -> dict:
    source_labels = [m.group(1) for m in _LABEL_RE.finditer(text or "") if m.group(1).strip()]
    labels = [_label_key(m.group(1)) for m in _LABEL_RE.finditer(text or "") if m.group(1).strip()]
    refs = [
        {"key": _label_key(key), "kind": "ref"}
        for match in _REF_RE.finditer(text or "")
        for key in _split_tex_keys(match.group(1))
    ]
    citations = []
    bibliography = bibliography or {}
    for match in _CITE_RE.finditer(text or ""):
        for key in _split_tex_keys(match.group(1)):
            item = {"key": key}
            if key in bibliography:
                item["bib"] = bibliography[key]
            citations.append(item)
    metadata: dict = {}
    if labels:
        metadata["labels"] = labels
        metadata["source_labels"] = source_labels
    if refs:
        metadata["refs"] = refs
    if citations:
        metadata["citations"] = citations
    return metadata


def _parse_bibliography(bib_members: dict[str, str]) -> dict[str, dict]:
    entries: dict[str, dict] = {}
    for source_file, text in bib_members.items():
        for match in _BIB_ENTRY_RE.finditer(text or ""):
            key = match.group("key").strip()
            if not key:
                continue
            fields: dict[str, str] = {}
            for field_match in _BIB_FIELD_RE.finditer(match.group("body") or ""):
                field = field_match.group("field").strip().lower()
                value = _clean_bib_value(field_match.group("value"))
                if field and value:
                    fields[field] = value
            entries[key] = {
                "key": key,
                "entry_type": match.group("entry_type").strip().lower(),
                "source_file": source_file,
                **fields,
            }
    return entries


#: TeX のアクセント記法 → Unicode の結合文字（I2 seq 1658: ``Schr\\"odinger`` → ``Schrödinger``）。
_TEX_ACCENT_MARKS = {
    '"': "\u0308", "'": "\u0301", "`": "\u0300", "^": "\u0302", "~": "\u0303", "=": "\u0304",
    ".": "\u0307", "u": "\u0306", "v": "\u030c", "H": "\u030b", "c": "\u0327", "k": "\u0328",
    "r": "\u030a", "d": "\u0323", "b": "\u0331",
}
_TEX_SPECIAL_LETTERS = {
    "ss": "ß", "o": "ø", "O": "Ø", "ae": "æ", "AE": "Æ", "oe": "œ", "OE": "Œ",
    "aa": "å", "AA": "Å", "l": "ł", "L": "Ł", "i": "ı", "j": "ȷ",
}
_TEX_SYMBOL_ACCENT_RE = re.compile(
    r"\\(?P<mark>[\"'`^~=.])\s*(?:\{\s*(?:\\(?P<bdotless>[ij])\b\s*|(?P<braced>[A-Za-z]))\s*\}"
    r"|\\(?P<dotless>[ij])\b|(?P<bare>[A-Za-z]))"
)
_TEX_LETTER_ACCENT_RE = re.compile(
    r"\\(?P<mark>[uvHckrdb])\s*\{\s*(?:\\(?P<bdotless>[ij])\b\s*|(?P<braced>[A-Za-z]))\s*\}"
)
_TEX_SPECIAL_LETTER_RE = re.compile(r"\{?\\(?P<name>ss|ae|AE|oe|OE|aa|AA|o|O|l|L)(?![A-Za-z])\s*\}?")


def _tex_accents(text: str | None) -> str:
    """TeX のアクセント・特殊文字（``\\"o`` / ``\\'{e}`` / ``\\c{c}`` / ``\\ss``）を Unicode にする（NFC）。"""
    if not text or "\\" not in text:
        return text or ""

    def accent(match: re.Match[str]) -> str:
        base = match.group("braced") or match.groupdict().get("bare") or ""
        dotless = match.group("bdotless") or match.groupdict().get("dotless")
        if dotless:
            base = dotless  # ``\\'{\\i}`` は点なしの i に符号を付ける = 通常の í
        if not base:
            return match.group(0)
        return unicodedata.normalize("NFC", base + _TEX_ACCENT_MARKS[match.group("mark")])

    text = _TEX_SYMBOL_ACCENT_RE.sub(accent, text)
    text = _TEX_LETTER_ACCENT_RE.sub(accent, text)
    return _TEX_SPECIAL_LETTER_RE.sub(lambda m: _TEX_SPECIAL_LETTERS[m.group("name")], text)


def _clean_bib_value(value: str) -> str:
    value = (value or "").strip().rstrip(",").strip()
    if (value.startswith("{") and value.endswith("}")) or (value.startswith('"') and value.endswith('"')):
        value = value[1:-1]
    value = _tex_accents(value)
    value = re.sub(r"\{([^\W\d_])\}", r"\1", value)  # ``Schr{ö}dinger`` の 1 文字の波括弧
    value = re.sub(r"\s+", " ", value)
    return value.strip()


#: 本文中のインライン数式（``$…$`` / ``$$…$$`` / ``\\(…\\)``）。``\\$`` は区切りに数えない。
_INLINE_MATH_SEGMENT_RE = re.compile(
    # 単一の ``$`` を先に試す（``$h$$\\ldef$$H_0$`` のような隣接するインライン数式を
    # ``$$…$$`` と読み違えない。中身の無い ``$$`` は単一側で一致せず ``$$…$$`` に落ちる）。
    r"(?<!\\)\$(?P<d>[^$]+?)(?<!\\)\$|(?<!\\)\$\$(?P<dd>.+?)(?<!\\)\$\$|\\\((?P<p>.+?)\\\)",
    re.DOTALL,
)


def _caption_text(segment: str) -> str:
    """``\\caption[短い]{本文}`` の本文（波括弧の入れ子を許す — 数式入りの caption を落とさない）。"""
    match = re.search(r"\\caption\*?\s*", segment or "")
    if not match:
        return ""
    pos = _skip_ws(segment, match.end())
    if pos < len(segment) and segment[pos] == "[":
        _short, pos = _read_bracket_arg(segment, pos)
        pos = _skip_ws(segment, pos)
    body, _end = _read_balanced_braced(segment, pos)
    return body or ""


def _clean_inline_math(
    latex: str,
    macros: dict[str, TexMacro] | None,
    labels: dict[str, "TexLabelTarget"] | None = None,
) -> str:
    cleaned = _LABEL_RE.sub("", latex or "")
    cleaned = _expand_simple_macros(cleaned, _math_mode_macros(macros))
    cleaned = _expand_package_math(cleaned, macros)
    cleaned = _XSPACE_RE.sub("", cleaned)
    cleaned = _unwrap_ensuremath(cleaned)
    cleaned = _replace_math_refs(cleaned, labels)
    cleaned = _MATH_LAYOUT_COMMAND_RE.sub("", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _clean_prose(
    text: str | None,
    *,
    macros: dict[str, TexMacro] | None = None,
    labels: dict[str, "TexLabelTarget"] | None = None,
    _depth: int = 0,
) -> str:
    """本文・caption・節見出しの整形。**インライン数式は ``$…$`` のまま残す**。

    2026-10-10: 旧実装は本文も ``_clean_text`` に通しており、``$`` を外したうえで
    ``\\Lambda`` 等のコマンドと波括弧をすべて消していた（``$R_{\\Lambda_c}$`` →
    ``R__c``、``$\\bar B\\to D^{(*)}\\tau\\bar\\nu$`` → ``B D^(*)``）。その本文を読む後段
    （主張・根拠の引用・前提・要約）は崩れた記法を受け取り、LLM が記法を作り直していた。
    数式の外側だけを従来どおり平文化し、数式は論文の簡単なマクロを展開した LaTeX で残す。
    """
    if not text:
        return ""
    text = _drop_drawing_sentinel(text)
    # 脚注は数式の切り分けより先に区切る（脚注の中の数式も「（脚注: …）」の内側に残す）。
    text = _mark_footnotes(text)
    # 引用は段落全体で置く（主語の位置かを、数式で区切った断片ではなく文の並びで判断する）。
    text = _replace_citations(text)
    # 参照の前置きの言語は段落全体で決める（数式で区切った断片に日本語が無くても日本語の段落はある）。
    english = _is_english_text(_INLINE_MATH_SEGMENT_RE.sub(" ", text))
    parts: list[str] = []
    pos = 0

    def append_fragment(fragment: str) -> None:
        # 地の文のマクロが数式で始まる・終わることがある（``\\lcdm`` → ``$\\Lambda$CDM``）。
        # 直前の数式と ``$`` が隣接すると ``$$`` になるので空白で離す。
        if fragment.startswith("$") and "".join(parts).endswith("$"):
            parts.append(" ")
        parts.append(fragment)

    for match in _INLINE_MATH_SEGMENT_RE.finditer(text):
        append_fragment(_clean_text_fragment(text[pos:match.start()], macros, labels, english=english, depth=_depth))
        latex = _clean_inline_math(match.group("dd") or match.group("d") or match.group("p") or "", macros, labels)
        if latex:
            # 隣接する数式は空白で離す（``$a$$b$`` は描画側で ``$$…$$`` と読まれる）。
            if "".join(parts).endswith("$"):
                parts.append(" ")
            parts.append(f"${latex}$")
        pos = match.end()
    append_fragment(_clean_text_fragment(text[pos:], macros, labels, english=english, depth=_depth))
    out = re.sub(r"\s+", " ", "".join(parts)).strip()
    # 地の文のマクロの展開で隣り合った ``$`` + ``$``（``$a$$b$``）を離す（display math と読ませない）。
    return re.sub(r"(?<=[^\s$\\])\$\$(?=[^\s$])", "$ $", out) if "$$" in out else out


_ENSUREMATH_RE = re.compile(r"\\ensuremath\s*(?=\{)")
_ENSUREMATH_ANY_RE = re.compile(r"\\ensuremath(?![A-Za-z@])\s*")


def _unwrap_ensuremath(latex: str) -> str:
    """数式の中の ``\\ensuremath{X}`` を ``X`` にする（入れ子も外す）。

    ``\\ensuremath`` は「数式モードでなければ数式にする」だけのマクロで、数式の中では
    中身そのもの。論文のマクロ（``\\newcommand\\vev[1]{\\ensuremath{\\left\\langle #1\\right\\rangle}}``）
    を展開すると数式に残り、描画できない（2026-10-16, S1 seq 2773 / 2821 / 2833 / 2842）。
    波括弧が閉じていない ``\\ensuremath`` は制御語だけを落とす。地の文での判定
    （:func:`_text_mode_macro_math`）は展開結果の ``\\ensuremath`` を見るので、ここでは外さない。
    """
    if not latex or "\\ensuremath" not in latex:
        return latex
    out = latex
    for _ in range(_MAX_MACRO_EXPANSION_PASSES * 4):
        match = _ENSUREMATH_ANY_RE.search(out)
        if match is None:
            break
        body, end = _read_balanced_braced(out, match.end())
        head = out[: match.start()]
        tail = out[match.end():] if body is None else body + out[end:]
        # 包みを外した継ぎ目で、前の制御語と後ろの英字が詰まって別の制御語にならないよう空白を残す
        # （``k\\leq\\ensuremath{k_{UV}}`` → ``k\\leq k_{UV}``。詰まると ``\\leqk`` になり描けない — IK-1335）。
        if _TRAILING_CONTROL_WORD_RE.search(head) and tail[:1].isalpha():
            tail = " " + tail
        out = head + tail
    return out


_TRAILING_CONTROL_WORD_RE = re.compile(r"\\[A-Za-z@]+$")
_MATH_MARKER_RE = re.compile(r"[_^]|\\[A-Za-z]+")


#: 地の文の書体・間隔の命令（数式の目印にしない — ``{\\tt COMET}`` を ``$…$`` に包まない）。
_TEXT_MODE_COMMANDS = frozenset({
    "tt", "it", "bf", "rm", "sc", "sf", "sl", "em", "emph", "textit", "textbf", "texttt", "textrm",
    "textsc", "textsf", "textsl", "textup", "textmd", "underline", "mbox", "hbox", "text", "xspace",
    "ttfamily", "itshape", "bfseries", "scshape", "rmfamily", "sffamily", "upshape", "normalfont",
})


def _is_math_expansion(expanded: str) -> bool:
    if re.search(r"[_^]", expanded):
        return True
    return any(name not in _TEXT_MODE_COMMANDS for name in re.findall(r"\\([A-Za-z]+)", expanded))


def _expand_text_math_arguments(text: str, macros: dict[str, TexMacro], stash: list[str]) -> str:
    """地の文に直接書かれた ``\\ensuremath{…}`` と、本体の全体が数式の引数つきマクロを数式として退避する。

    ``\\newcommand{\\EQ}[1]{\\ensuremath{\\displaystyle #1}}`` の ``\\EQ{\\prod_{i=1}^{N} P}`` は地の文に現れる数式。
    展開しないと命令だけが剥がれて「``_i=1^N P``」になる（IK-1463）。
    """
    out: list[str] = []
    pos = 0
    for match in _CONTROL_SEQUENCE_RE.finditer(text):
        if match.start() < pos:
            continue
        name = match.group(0)
        if name == "\\ensuremath":
            count, body = 1, "#1"
        else:
            macro = macros.get(name)
            if macro is None or not macro.arg_count:
                continue
            body = macro.replacement.strip()
            ensure = _ENSUREMATH_RE.match(body)
            if ensure:
                inner, inner_end = _read_balanced_braced(body, ensure.end())
                if inner is None or body[inner_end:].strip():
                    continue
                body = inner
            elif re.fullmatch(r"\$[^$]+\$", body):
                body = body[1:-1]
            else:
                continue
            count = macro.arg_count
        args: list[str] = []
        cursor = match.end()
        for _ in range(count):
            arg, cursor = _read_macro_argument(text, _skip_ws(text, cursor))
            if arg is None:
                break
            args.append(arg)
        if len(args) != count:
            continue
        filled = _expand_simple_macros(f"{name}{text[match.end():cursor]}", {name: TexMacro(name, body, count)})
        latex = _clean_inline_math(filled, macros)
        out.append(text[pos:match.start()])
        pos = cursor
        if latex:
            stash.append(f"${latex}$")
            out.append(f"\x00{len(stash) - 1}\x00")
    out.append(text[pos:])
    return "".join(out)


def _text_mode_macro_math(
    text: str, macros: dict[str, TexMacro] | None, *, depth: int = 0
) -> tuple[str, list[str]]:
    """地の文で使われた論文のマクロ（``\\RD`` → ``\\ensuremath{R_D}``）を展開し、数式に
    なるものは退避して占位子に置く（平文化で波括弧・コマンドが消されないように）。"""
    stash: list[str] = []
    if "\\ensuremath" in text or macros:
        text = _expand_text_math_arguments(text, macros or {}, stash)
    if not macros:
        return text, stash

    def replace(match: re.Match[str]) -> str:
        macro = macros.get(match.group(0))
        if macro is None or macro.arg_count != 0 or macro.delimiter:
            return match.group(0)
        expanded = _XSPACE_RE.sub("", _expand_simple_macros(macro.replacement, macros)).strip()
        inner = expanded
        ensure = _ENSUREMATH_RE.match(expanded)
        if ensure:
            body, _end = _read_balanced_braced(expanded, ensure.end())
            inner = body if body is not None else expanded
        elif _UNESCAPED_DOLLAR_RE.search(expanded):
            # 本体が自分で数式を区切る地の文のマクロ（``\\lcdm`` → ``$\\Lambda$CDM``）は、外側を
            # ``$…$`` で包まない（包むと ``$$\\Lambda$CDM$`` — U1 seq 3076）。本体を地の文として整形し、
            # 中の数式は数式のまま残す。
            if depth >= _MAX_MACRO_EXPANSION_PASSES:
                return expanded
            stash.append(_clean_prose(expanded, macros=None, _depth=depth + 1))
            return f"\x00{len(stash) - 1}\x00"
        elif not _is_math_expansion(expanded):
            return expanded
        latex = _clean_inline_math(inner, macros)
        if not latex:
            return ""
        stash.append(f"${latex}$")
        return f"\x00{len(stash) - 1}\x00"

    return _CONTROL_SEQUENCE_RE.sub(replace, text), stash


def _clean_text_fragment(
    text: str,
    macros: dict[str, TexMacro] | None = None,
    labels: dict[str, "TexLabelTarget"] | None = None,
    *,
    english: bool | None = None,
    depth: int = 0,
) -> str:
    """数式を含まない地の文の平文化（前後の空白は残す — 数式との継ぎ目を保つ）。"""
    if not text:
        return ""
    text = _XSPACE_RE.sub("", text)
    text = _TEX_DIMEN_ASSIGN_RE.sub(" ", _TEXT_GRAPHICS_RE.sub(" ", text))
    text, stash = _text_mode_macro_math(text, macros, depth=depth)
    if stash:
        cleaned = _clean_text_fragment(text, None, labels, english=english)
        return re.sub(r"\x00(\d+)\x00", lambda m: stash[int(m.group(1))], cleaned)
    text = _tex_accents(text)
    text = _replace_text_refs(text, labels, english=english)
    text = _tex_quotes(text)
    text = _tex_dashes(text)
    text = _COLOR_ARG_RE.sub("", text)
    text = re.sub(r"\\(?:label|url)\*?(?:\[[^\]]*\])?\{[^{}]*\}", "", text)
    text = re.sub(r"\\href\s*\{[^{}]*\}", "", text)
    text = _LAYOUT_COMMAND_RE.sub(" ", text)
    text = _strip_env_tokens(text)
    # 改行（\\ / \\[10pt]）・間隔の記号は語の区切りにする（「\ \\」「10pt」を残さない）。
    text = _LINE_BREAK_RE.sub(" ", text)
    text = _SPACING_SYMBOL_RE.sub(" ", text)
    text = _CONTROL_SYMBOL_RE.sub(lambda m: "" if m.group(1) in "{}" else m.group(1), text)
    previous = None
    while previous != text:
        previous = text
        text = _COMMAND_WITH_ARG_RE.sub(r"\1", text)
    text = _COMMAND_RE.sub("", text)
    text = text.replace("~", " ")
    text = re.sub(r"[{}]", "", text)
    text = re.sub(r"\\(?=\W|$)", "", text)
    return re.sub(r"\s+", " ", text)


def _clean_text(text: str | None, labels: dict[str, "TexLabelTarget"] | None = None) -> str:
    if not text:
        return ""
    text = _TEX_DIMEN_ASSIGN_RE.sub(" ", _TEXT_GRAPHICS_RE.sub(" ", text))
    text = _tex_accents(text)
    text = _mark_footnotes(text)
    text = _replace_text_refs(text, labels)
    text = _tex_quotes(text)
    text = _tex_dashes(text)
    text = _COLOR_ARG_RE.sub("", text)
    text = re.sub(r"\\(?:label|url)\*?(?:\[[^\]]*\])?\{[^{}]*\}", "", text)
    text = re.sub(r"\\href\s*\{[^{}]*\}", "", text)
    text = _LAYOUT_COMMAND_RE.sub(" ", text)
    text = _strip_env_tokens(text)
    text = re.sub(r"\$([^$]+)\$", r"\1", text)
    previous = None
    while previous != text:
        previous = text
        text = _COMMAND_WITH_ARG_RE.sub(r"\1", text)
    text = _COMMAND_RE.sub("", text)
    text = text.replace("\\&", "&").replace("~", " ")
    text = re.sub(r"[{}]", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _first_match(pattern: re.Pattern[str], text: str) -> str:
    match = pattern.search(text)
    return match.group(1) if match else ""


_COMMAND_ARG_OPENERS = {
    "title": re.compile(r"\\title(?:\[[^\]]*\])?(?=\{)"),
    "author": re.compile(r"\\author(?:\[[^\]]*\])?(?=\{)"),
}
_AUTHOR_NOTE_RE = re.compile(r"\\(?:thanks|footnote|footnotemark|altaffiliation|email)\s*(?:\[[^\]]*\])?\s*(?=\{)")
#: 題に付く注の命令（謝辞・連絡先・注への参照）。``\\footnote`` は :func:`_clean_title` が印を外す。
_TITLE_NOTE_RE = re.compile(
    r"\\(?:thanks|thanksref|tnoteref|altaffiliation|email)\s*(?:\[[^\]]*\])?\s*(?=\{)"
)
_AUTHOR_MARK_RE = re.compile(r"\$\s*(?:\{\s*\})?\s*\^\s*(?:\{[^{}$]*\}|[^\s{}$])\s*\$")


def _first_command_argument(tex: str, name: str) -> str:
    """``\\title{…}`` / ``\\author{…}`` の引数を、波括弧の入れ子の深さを問わずに読む。

    旧実装は 1 段の入れ子までの正規表現（:data:`_BRACED_ARG`）で、題の脚注の中に ``\\cite{…}`` が
    あるだけで（2 段）題が取れず、教材の題がファイル名になった（IK-1453）。閉じ括弧が見つからない
    ときは空を返す（題の推定の経路へ落ちる）。
    """
    for opener in _COMMAND_ARG_OPENERS[name].finditer(tex):
        inner, _end = _read_balanced_braced(tex, opener.end())
        if inner is not None:
            return inner
    return ""


def _strip_author_notes(text: str) -> str:
    """著者欄から注（``\\thanks{…}`` など）と所属の肩付きの印（``${}^{1}$``）を外す。

    注の本文（連絡先など）は著者名ではない。外さないと「Abhay Ashtekar^1Electronic address: …」が
    著者名になった（IK-1453）。
    """
    return _AUTHOR_MARK_RE.sub("", _drop_note_commands(text, _AUTHOR_NOTE_RE))


def _drop_note_commands(text: str, pattern: re.Pattern[str]) -> str:
    """``pattern`` に当たる注の命令を、引数の本文ごと外す（閉じ括弧が無い命令は残す）。"""
    out: list[str] = []
    pos = 0
    while True:
        match = pattern.search(text, pos)
        if not match:
            out.append(text[pos:])
            break
        out.append(text[pos:match.start()])
        _inner, end = _read_balanced_braced(text, match.end())
        pos = end if _inner is not None else match.end()
        if _inner is None:
            out.append(text[match.start():match.end()])
    return "".join(out)


def _split_authors(authors_raw: str) -> list[str]:
    if not authors_raw:
        return []
    parts = re.split(r"\s+(?:and|AND)\s+|\\\\|;", authors_raw)
    return [part.strip() for part in parts if part.strip()]


def _compute_tex_equation_inventory(tex: str) -> dict:
    """Compute the canonical TeX equation inventory at ingest (issue #420).

    Delegates to ``completeness.tex_equation_inventory`` so ingest and the
    completeness / coverage checks share one definition of display-math counting
    and symbolic-label extraction. Resilient: any failure yields an empty
    inventory rather than breaking ingestion.
    """
    try:
        from .completeness import tex_equation_inventory
    except Exception:  # pragma: no cover - import resilience
        try:
            from core.document_pipeline.completeness import tex_equation_inventory
        except Exception:
            return {"display_math_blocks": 0, "labels": [], "label_count": 0}
    try:
        return tex_equation_inventory(tex)
    except Exception:  # pragma: no cover - defensive
        return {"display_math_blocks": 0, "labels": [], "label_count": 0}


def _detect_unclosed_math_environments(tex: str) -> list[str]:
    stack: list[str] = []
    unmatched: set[str] = set()
    uncommented = re.sub(r"(?m)(?<!\\)%.*$", "", tex)
    for match in _TEX_ENV_TOKEN_RE.finditer(uncommented):
        env = match.group("env")
        if env.rstrip("*") not in _MATH_ENV_BASE:
            continue
        if match.group("kind") == "begin":
            stack.append(env)
        elif stack and stack[-1] == env:
            stack.pop()
        else:
            unmatched.add(env)
    unmatched.update(stack)
    return sorted(unmatched)


def _clean_title(text: str | None, macros: dict[str, TexMacro] | None = None) -> str:
    """題名（``documents.title``）の整形。**数式とその中の論文マクロを落とさない**。

    ``documents.title`` は教材一覧・レーダー・比較・ファイル名の代替に平文として読まれるので、
    題名は平文で返す。ただし本文と同じ規律で、インライン数式は :func:`_clean_prose` が論文の
    簡単なマクロを展開した LaTeX として残し、その ``$…$`` 区間だけを
    :func:`core.theory_modules.schema.plain_math`（数式 → 読める平文の正本）で記号を残した
    平文に落とす。旧実装は :func:`_clean_text` で ``$`` を外したあと論文マクロを未知の命令として
    消しており、``adopting $\\Mpc$ over $\\Mpch$ units`` が「adopting over units」になった
    （IK-0801）。
    """
    if not text:
        return ""
    from core.theory_modules.schema import plain_math

    # 題の \\thanks{…} も題名に含めない（IK-1443）。平文化の後では本文と区別できないので、ここで外す。
    prose = (_clean_prose(_drop_note_commands(text, _TITLE_NOTE_RE), macros=macros)
             or _clean_prose(text, macros=macros))
    # 題の脚注（\\title{…\\footnote{Lectures given at …}}）は題名に含めない（IK-1443）。題は一覧・
    # レーダー・読む順・議論の見出しに 1 行で出るので、脚注が付くと題が読めなくなる。
    # 脚注を外して題が空になるときだけ、外す前の文を使う。
    without_notes, notes = _split_footnote_markers(prose)
    if notes and without_notes.strip():
        prose = without_notes
    plain = _INLINE_MATH_SEGMENT_RE.sub(
        lambda m: plain_math(m.group("dd") or m.group("d") or m.group("p") or ""), prose
    )
    return re.sub(r"\s+", " ", plain).strip()


def _infer_title(tex: str, macros: dict[str, TexMacro] | None = None) -> str | None:
    titlepage = _first_match(_TITLEPAGE_RE, tex)
    if not titlepage:
        # Hand-set front matter need not use the titlepage environment. Restrict
        # the search to the document prefix so large headings in the body cannot
        # become the paper title.
        titlepage = _document_body(tex)
        boundary = re.search(r"\\(?:begin\s*\{abstract\}|(?:sub)*section\b)", titlepage)
        if boundary:
            titlepage = titlepage[:boundary.start()]
    # Balanced groups preserve nested font wrappers and title mathematics. A
    # flat [^{}]+ match misses {\\Large{\\bf ...}} and truncates math arguments.
    for opening in re.finditer(r"\{\s*\\(?:Large|LARGE|huge|Huge)\b", titlepage):
        group, _end = _read_balanced_braced(titlepage, opening.start())
        if group and re.search(r"\\(?:bf|bfseries|textbf)\b", group):
            title = _clean_title(group, macros)
            if title:
                return title
    patterns = [
        r"\{\\Large\s+\\bf\s+([^{}]+)\}",
        r"\{\\LARGE\s+\\bf\s+([^{}]+)\}",
        r"\\bfseries\s+([^\\{}]+)",
    ]
    for pattern in patterns:
        match = re.search(pattern, titlepage, re.DOTALL)
        if match:
            title = _clean_title(match.group(1), macros)
            if title:
                return title
    return _infer_sized_title_lines(titlepage, macros)


#: 手組みの表紙で題に使われる大きさの指定（大きいほど後ろ）。
_TITLE_SIZES = ("large", "Large", "LARGE", "huge", "Huge")
_SIZED_GROUP_RE = re.compile(r"\\centerline\s*(?=\{)|\{(?=\s*\\(?:large|Large|LARGE|huge|Huge)(?![A-Za-z]))")
_SIZE_CMD_RE = re.compile(r"\\(large|Large|LARGE|huge|Huge)(?![A-Za-z])")


def _infer_sized_title_lines(titlepage: str, macros: dict[str, TexMacro] | None = None) -> str | None:
    """``\\centerline{\\LARGE …}`` を行ごとに並べた手組みの表紙（LaTeX 2.09・\\title なし）から題を取る。

    いちばん大きな文字の行が続く範囲を 1 つの題として結ぶ（題が 2 行に割られていることがある）。
    太字の指定を要求しない（旧来の表紙は大きさだけで題を組む — IK-1384）。"""
    groups: list[tuple[int, str]] = []
    pos = 0
    while True:
        match = _SIZED_GROUP_RE.search(titlepage, pos)
        if not match:
            break
        brace = match.end() if titlepage[match.end():match.end() + 1] == "{" else match.start()
        brace = titlepage.find("{", brace)
        content, end = _read_balanced_braced(titlepage, brace)
        if content is None:
            pos = match.end()
            continue
        size = _SIZE_CMD_RE.search(content[:40])
        rank = _TITLE_SIZES.index(size.group(1)) + 1 if size and not content[:size.start()].strip("{ ") else 0
        groups.append((rank, _SIZE_CMD_RE.sub(" ", content, count=1) if rank else content))
        pos = end
    if not groups:
        return None
    best = max(rank for rank, _ in groups)
    if best < _TITLE_SIZES.index("Large") + 1:
        return None
    lines: list[str] = []
    for rank, content in groups:
        if rank == best:
            lines.append(content)
        elif lines:
            break
    title = _clean_title(" ".join(lines), macros)
    return title or None


def _infer_authors(tex: str) -> str:
    titlepage = _first_match(_TITLEPAGE_RE, tex)
    if not titlepage:
        return ""
    name_matches = re.findall(r"\b([A-Z][A-Za-z.-]+)~+([A-Z][A-Za-z.-]+)\b", titlepage)
    if name_matches:
        return "; ".join(f"{first} {last}" for first, last in name_matches)
    match = re.search(r"\{\\large\s+(.*?)\}", titlepage, re.DOTALL)
    if not match:
        return ""
    authors = re.sub(r"\$.*?\$", "", match.group(1))
    authors = re.sub(r"\\\\(?:\[[^\]]*\])?", ";", authors)
    authors = authors.replace("~", " ")
    authors = re.sub(r"\band\b", ";", authors)
    authors = authors.replace(",", ";")
    return _clean_text(authors)


def _refresh_section_ranges(sections: list[Section], blocks: list[TypedBlock]) -> None:
    block_orders = {b.section_id: b.order for b in blocks if b.section_id}
    ordered = sorted(sections, key=lambda section: block_orders.get(section.section_id, section.order))
    for idx, section in enumerate(ordered):
        section.order = idx
        section.page_start = 1
        section.page_end = 1


# ---------------------------------------------------------------------------
# 参照・脚注・環境の平文化（IK-0696 / IK-0697 / IK-0698, 2026-10-16）
# ---------------------------------------------------------------------------
#
# 旧実装は ``\ref`` / ``\eqref`` / ``\cite`` を引数ごと空文字にし（「In , we」「Eq.,」
# 「Table .」が残った）、``\footnote{…}`` を中身に置き換えて直前の語へ密着させ
# （「theoremWe remind …」）、数式・図表以外の環境（center / itemize / tabular /
# subequations …）を「コマンド → 引数」の一律規則で環境名・列指定の文字列にしていた。
# ここは情報を落とさない（P4）方向で、参照は読める代用に、脚注は区切りを付けて、環境は
# 開始・終了の印だけを落として中身を残す。

#: 参照先の種類（ラベルの定義位置から決める）。
_REF_KIND_EQUATION = "equation"
_REF_KIND_SECTION = "section"
_REF_KIND_FIGURE = "figure"
_REF_KIND_TABLE = "table"
_REF_KIND_OTHER = "other"

#: 引用の固定の目印（著者名・年は TeX の地の文からは分からないので作らない）。論文の言語に依らない
#: 形にする（英語の本文に日本語の目印を混ぜない — 2610.08908 / F0 seq 1218）。
CITATION_MARKER = "[ref]"
#: 引用が文の主語（``\\citet{…} showed`` / 文頭の ``\\citep{…} computed``）のときの既定の語。
#: 著者名は分からないので作らず、「誰かの研究」であることだけを英文として読める形で残す。
CITATION_SUBJECT = "the authors of " + CITATION_MARKER
_TEXTUAL_CITE_COMMANDS = {"citet", "citeauthor", "textcite", "Citet", "Textcite", "Citeauthor"}
_CITE_AFTER_PREPOSITION_RE = re.compile(
    r"\b(?:of|by|in|see|from|to|and|or|with|following|cf\.|e\.g\.,?|i\.e\.,?|Refs?\.|refs?\.)[\s~]*$"
)
_SENTENCE_START_RE = re.compile(r"(?:^|(?<![A-Z][a-z])(?<!\b[A-Za-z])[.!?:])[\s~]*$")
#: 脚注の区切り（本文の文に溶かさない）。
FOOTNOTE_OPEN = "（脚注: "
FOOTNOTE_CLOSE = "）"

_TEXT_REF_RE = re.compile(
    r"\\(?P<cmd>eqref|ref|autoref|cref|Cref|vref|pageref)\*?\s*\{(?P<keys>[^{}]*)\}"
)
_TEXT_CITE_RE = re.compile(
    r"\\(?P<cite_cmd>cite|citep|citet|citealp|citealt|citeauthor|citeyear|citenum|parencite|textcite|autocite"
    r"|Citet|Textcite|Citeauthor)"
    r"\*?(?:\s*\[[^\]]*\]){0,2}\s*\{[^{}]*\}"
)
#: 色の指定（``\\textcolor{blue}{本文}`` の ``{blue}``・``\\color{red}``）。色名は本文の語ではない。
#: ``\\textcolor`` / ``\\colorbox`` は色の引数だけを落とし、本文の引数は後段の平文化で残る。
_COLOR_ARG_RE = re.compile(
    r"(?<=\\textcolor)\s*(?:\[[^\]]*\])?\s*\{[^{}]*\}|(?<=\\colorbox)\s*(?:\[[^\]]*\])?\s*\{[^{}]*\}"
    r"|\\color\s*(?:\[[^\]]*\])?\s*\{[^{}]*\}"
)
_FOOTNOTE_CMD_RE = re.compile(r"\\footnote(?:text)?\s*(?:\[[^\]]*\])?\s*(?=\{)")
_LINE_BREAK_RE = re.compile(r"\\\\\*?(?:\s*\[[^\]]*\])?")
_ENV_BEGIN_TOKEN_RE = re.compile(
    r"\\begin\s*\{(?P<env>[A-Za-z*]+)\}(?:\s*\[[^\]]*\])*"
)
_ENV_END_TOKEN_RE = re.compile(r"\\end\s*\{[A-Za-z*]+\}")
#: 開始の印の後ろに必須引数（幅・列指定）を取る環境。中身ではないので印と一緒に落とす。
_ENV_WITH_LAYOUT_ARGS = {
    "minipage", "tabular", "tabular*", "tabularx", "tabulary", "longtable",
    "wrapfigure", "wraptable", "multicols", "array", "supertabular",
}
_LAYOUT_ARG = r"\{(?:[^{}]|\{(?:[^{}]|\{[^{}]*\})*\})*\}"
_TABLE_RULE_RE = re.compile(
    r"\\(?:cline|cmidrule)(?:\([^)]*\))?\s*\{[^{}]*\}|"
    r"\\(?:hline|toprule|midrule|bottomrule|endhead|endfirsthead|endfoot|endlastfoot|tabularnewline|addlinespace)\b"
)
_MULTI_CELL_RE = re.compile(r"\\multicolumn\s*\{[^{}]*\}\s*\{[^{}]*\}|\\multirow\s*\{[^{}]*\}\s*\{[^{}]*\}")
_CONTROL_SYMBOL_RE = re.compile(r"\\([%$#_&{}])")
_SPACING_SYMBOL_RE = re.compile(r"\\[,;:! /@]")
_LAYOUT_COMMAND_RE = re.compile(
    r"\\(?:vspace|vskip|hspace|hskip|setcounter|addtocounter|renewcommand|newcommand|setlength|addvspace)"
    r"\b\*?(?:\[[^\]]*\])?(?:\s*\{[^{}]*\})*"
)

_TEX_UNIT = r"(?:true\s*)?(?:pt|cm|mm|in|em|ex|bp|pc|mu)(?![A-Za-z])"
_TEX_NUMBER = r"[-+]?\s*(?:\d+\.?\d*|\.\d+)"
_TEX_GLUE = (
    rf"{_TEX_NUMBER}\s*{_TEX_UNIT}"
    rf"(?:\s*plus\s*{_TEX_NUMBER}\s*(?:{_TEX_UNIT}|fil+))?(?:\s*minus\s*{_TEX_NUMBER}\s*(?:{_TEX_UNIT}|fil+))?"
)
#: 素の TeX の寸法の指定（``\\baselineskip=24pt`` / ``\\vskip 0.1cm`` / ``\\parskip 12pt plus .5pt``）。
#: 命令だけを外すと「= 24pt」「0.1cm」が本文に残る（IK-1463）。値ごと外す。
_TEX_DIMEN_ASSIGN_RE = re.compile(
    r"\\(?:vskip|hskip|mskip|kern|mkern|raise|lower|moveleft|moveright|baselineskip|normalbaselineskip|lineskip"
    r"|lineskiplimit|parskip|parindent|hangindent|leftskip|rightskip|topskip|hsize|vsize|hoffset|voffset|textwidth"
    r"|textheight|topmargin|oddsidemargin|evensidemargin|headheight|headsep|footskip|columnsep|abovedisplayskip"
    r"|belowdisplayskip|abovedisplayshortskip|belowdisplayshortskip|epsfxsize|epsfysize)(?![A-Za-z@])"
    rf"\s*(?:=|by\b)?\s*(?:{_TEX_GLUE}|[-+]?\d*\.?\d*\s*\\(?:baselineskip|parskip|parindent|hsize|vsize|textwidth"
    r"|textheight|linewidth|columnwidth)(?![A-Za-z@]))"
    rf"|\\[A-Za-z@]+\s*=\s*(?!\d+\s+in\b){_TEX_GLUE}"
    rf"|(?<=\\hbox)\s*(?:to|spread)\s*{_TEX_GLUE}|(?<=\\vbox)\s*(?:to|spread)\s*{_TEX_GLUE}"
    r"|\\(?:tolerance|pretolerance|hbadness|vbadness|clubpenalty|widowpenalty|interlinepenalty|brokenpenalty|penalty"
    r"|hyphenpenalty|exhyphenpenalty|looseness|pageno|magnification)(?![A-Za-z@])\s*=?\s*[-+]?\d+"
)
#: 地の文に置かれた画像（図の環境の外）。ファイル名は本文の語ではない。
_TEXT_GRAPHICS_RE = re.compile(
    r"\\(?:includegraphics|epsfig|psfig|epsfbox|epsffile)\*?\s*(?:\[[^\]]*\]\s*)*\{[^{}]*\}"
)

_TABULAR_ENVS = ("tabular", "tabular*", "tabularx", "tabulary", "longtable", "supertabular")
_TABULAR_WIDTH_ENVS = {"tabular*", "tabularx", "tabulary", "supertabular*"}
_LIST_ENVS = ("itemize", "enumerate", "description", "compactitem", "compactenum")
#: 前付け（題名・著者・所属・連絡先・ORCID）のコマンド。本文ブロックにしない。
_FRONT_MATTER_COMMANDS = (
    "title", "author", "affiliation", "affil", "altaffiliation", "address", "email",
    "orcid", "orcidlink", "institute", "inst", "date", "keywords", "pacs",
    "collaboration", "homepage", "thanks", "correspondingauthor", "subtitle",
)
_FRONT_MATTER_CMD_RE = re.compile(
    r"\\(?P<cmd>" + "|".join(sorted(_FRONT_MATTER_COMMANDS, key=len, reverse=True)) + r")\b\*?"
)
_ORCID_CMD_RE = re.compile(r"\\orcid(?:link)?\s*\{([^{}]*)\}")
_ORCID_RE = re.compile(r"\b\d{4}-\d{4}-\d{4}-\d{3}[\dX]\b")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
#: ブロックにしてよい本文か（記号・句読点だけのブロックを作らない）。
_MEANINGFUL_TEXT_RE = re.compile(r"[A-Za-z0-9\u3040-\u30ff\u4e00-\u9fff]|\$")

#: 参照の直前の語がすでに参照先の種類を言っているときは番号だけを置く（「Eq. (3)」）。
_REF_PRECEDING_NAME_RE = {
    _REF_KIND_EQUATION: re.compile(
        r"(?:\bEqn?s?\b\.?|\bEquations?|式|[)}][\s~]*(?:,|and|or|to|-|–))[\s~]*$", re.IGNORECASE
    ),
    # 「Sect.」「Sects.」・ピリオドなしの「Sec」「Fig」「Tab」も種類の名前として読む（IK-0723:
    # 「Sect.~\cref{sec:x}」が「Sect. Sec. 3」、「Fig~\ref{f}」が「Fig 図 1」になった）。
    _REF_KIND_SECTION: re.compile(
        r"(?:\bSec(?:ts?|s)?\b\.?|\bSections?|§|\bApp(?:endix|endices|\.)|\bChapters?|\bCh\.|節)[\s~]*$",
        re.IGNORECASE,
    ),
    _REF_KIND_FIGURE: re.compile(r"(?:\bFigs?\b\.?|\bFigures?|\bPanels?|図)[\s~]*$", re.IGNORECASE),
    _REF_KIND_TABLE: re.compile(r"(?:\bTabs?\b\.?|\bTables?|表)[\s~]*$", re.IGNORECASE),
}
#: 種類の名前の語だけ（「Eq.」「Appendix」）— 並びの継ぎ目（「) and」）は含めない。
_REF_KIND_NAME_ONLY_RE = {
    _REF_KIND_EQUATION: re.compile(r"(?:\bEqn?s?\b\.?|\bEquations?|式)[\s~]*$", re.IGNORECASE),
    _REF_KIND_SECTION: _REF_PRECEDING_NAME_RE[_REF_KIND_SECTION],
    _REF_KIND_FIGURE: _REF_PRECEDING_NAME_RE[_REF_KIND_FIGURE],
    _REF_KIND_TABLE: _REF_PRECEDING_NAME_RE[_REF_KIND_TABLE],
}
#: 英語の本文での前置き（本文に日本語の文字が無いとき。英文に「式」を混ぜない — G2 seq 1340）。
_REF_PREFIX_EN = {
    _REF_KIND_EQUATION: "Eq. ",
    _REF_KIND_SECTION: "Sec. ",
    _REF_KIND_FIGURE: "Fig. ",
    _REF_KIND_TABLE: "Tab. ",
}
_JAPANESE_TEXT_RE = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
_REF_PREFIX = {
    _REF_KIND_EQUATION: "式 ",
    _REF_KIND_SECTION: "§",
    _REF_KIND_FIGURE: "図 ",
    _REF_KIND_TABLE: "表 ",
}


@dataclass(frozen=True)
class TexLabelTarget:
    """``\\label`` の参照先。``number`` は印字番号を決定論で数えられたときだけ入る。"""

    kind: str
    number: str | None = None


def _guess_ref_kind(key: str) -> str:
    lowered = (key or "").strip().lower()
    head = re.split(r"[:._-]", lowered, maxsplit=1)[0]
    if head in {"eq", "eqn", "eqs", "equation", "e"}:
        return _REF_KIND_EQUATION
    if head in {"sec", "ssec", "subsec", "section", "app", "appendix", "ch", "chap", "chapter", "s"}:
        return _REF_KIND_SECTION
    if head in {"fig", "figure", "f"}:
        return _REF_KIND_FIGURE
    if head in {"tab", "table", "tbl", "t"}:
        return _REF_KIND_TABLE
    return _REF_KIND_OTHER


#: 範囲・列挙の継ぎ目の直前にある参照 1 つ（「\\ref{app:B}--」「(\\ref{a}), 」「\\ref{b} and 」）。
#: 末尾から繰り返し剥がし、先頭の語（Appendices / Eqs. / Figs. / Secs.）まで遡る。
_REF_CHAIN_TAIL_RE = re.compile(
    r"\(?\\(?:eqref|ref|autoref|cref|Cref|vref)\*?\s*\{[^{}]*\}\)?"
    r"(?:\\[,;:! ]|[\s~])*(?:---|--|-|–|—|,|&|\band\b|\bor\b|\bto\b)(?:\\[,;:! ]|[\s~])*\(?$",
    re.IGNORECASE,
)


def _strip_ref_chain(preceding: str) -> str:
    """直前の文字列から、範囲・列挙で先に並んだ参照の連なりを剥がした残り（先頭の語の側）を返す。

    ``Appendices~\\ref{app:B}--\\ref{app:F}`` の 2 つ目なら ``Appendices~`` を返す。連なりが
    無ければ入力をそのまま返す。
    """
    current = preceding or ""
    for _ in range(64):
        match = _REF_CHAIN_TAIL_RE.search(current)
        if not match:
            break
        current = current[: match.start()]
    return current


#: 著者が開いた括弧の中に、参照と継ぎ目だけが並んでいるところ（「(」「(\\ref{a}, 」「(\\ref{a} and 」）。
_OPEN_REF_PAREN_RE = re.compile(
    r"\((?:\s*\\(?:ref|autoref|cref|Cref|vref)\*?\s*\{[^{}]*\}(?:\\[,;:! ]|[\s~])*"
    r"(?:---|--|-|–|—|,|;|&|\band\b|\bor\b|\bto\b)(?:\\[,;:! ]|[\s~])*)*$",
    re.IGNORECASE,
)
#: 参照の直前の語を読むときに見る長さ（段落の頭から毎回読み直さない）。
_REF_CONTEXT_TAIL_CHARS = 400
_REF_PLACEHOLDER_RE = re.compile("\x02(\\d+)\x02")


def _ref_context(preceding: str) -> str:
    """参照の直前の文字列を、組版の命令を外した読みで返す（IK-0723 の再発）。

    直前の語の判定（「Sect.」なら番号だけ）は TeX の原文の字面を見ていたので、語と参照の間に
    組版の印が挟まると「Sect.」を種類の語と読めず「Sect. Sec. 2」になった — ``Sect.\\@~`` /
    ``Sect.{}~`` / ``{Sect.}~`` / ``\\textit{Sect.}~`` / ``Sect.~\\hyperref[…]{\\ref*{…}}``。
    ここで書体・リンクの命令と波括弧を外し（中身は残す）、印字されるとおりの語に戻してから
    判定する。先に並んだ参照（範囲・列挙の判定に使う）は字面のまま残す。``\\S`` は「§」。
    """
    tail = (preceding or "")[-_REF_CONTEXT_TAIL_CHARS:]
    if "\\" not in tail and "{" not in tail and "}" not in tail:
        return tail
    kept: list[str] = []

    def keep(match: re.Match[str]) -> str:
        kept.append(match.group(0))
        return f"\x02{len(kept) - 1}\x02"

    tail = _TEXT_REF_RE.sub(keep, tail)
    tail = re.sub(r"\\S(?![A-Za-z@])", "§", tail)
    tail = re.sub(r"\\[@/]", "", tail)
    tail = _COMMAND_RE.sub("", tail)
    tail = tail.replace("{", "").replace("}", "")
    return _REF_PLACEHOLDER_RE.sub(lambda m: kept[int(m.group(1))], tail)


def _render_one_ref(
    cmd: str,
    key: str,
    preceding: str,
    labels: dict[str, TexLabelTarget] | None,
    *,
    english: bool = False,
) -> str:
    target = (labels or {}).get(key)
    kind = target.kind if target else _guess_ref_kind(key)
    if cmd == "eqref":
        kind = _REF_KIND_EQUATION
    token = (target.number if target and target.number else None) or key
    if kind == _REF_KIND_OTHER:
        return token
    # 「Sec.\\,\\ref」「Eq.\\ \\ref」— 細い空白の印も語と参照の間の空白として読む。
    preceding = re.sub(r"(?:\\[,;:! ]|[\s~])+$", " ", preceding or "")
    # 範囲・列挙（「Appendices~\\ref{B}--\\ref{F}」「Figs.~\\ref{a}, \\ref{b} and \\ref{c}」）の
    # 2 つ目以降は、連なりの先頭の語で判断する（先頭の語がある限り番号だけ。「B--Sec. F」にしない）。
    base = _strip_ref_chain(preceding)
    lead = base if base != preceding else preceding
    if cmd not in {"cref", "Cref", "autoref", "eqref"} and any(
        other != kind and pattern.search(lead) for other, pattern in _REF_KIND_NAME_ONLY_RE.items()
    ):
        # 直前の語が別の種類を言っている（「Appendix \\ref{…}」のラベルが組版上は式の番号を指す）
        # ときは、LaTeX が印字するとおり番号だけを置く（「Appendix 式 (A.4)」にしない）。
        return token
    if kind == _REF_KIND_EQUATION and cmd != "eqref" and _OPEN_REF_PAREN_RE.search((preceding or "").rstrip(" ~")):
        # 「Eq.~(\ref{eq:a})」「(\ref{a},\ref{b})」— 括弧は著者が書いているので番号（かラベル）だけを置く
        # （並びの 2 つ目以降に括弧を足して「(1, (2))」にしない — IK-1487）。
        return token
    body = f"({token})" if kind == _REF_KIND_EQUATION else token
    # \cref / \autoref も、直前の語がすでに同じ種類を言っていれば番号だけを置く。LaTeX は種類名を
    # 重ねて印字するが、それは原文の重複であって読み手に渡す情報ではない（IK-0723:
    # 「Sect.~\cref{sec:x}」→「Sect. Sec. 3」）。\cref 系は名前の語だけで判断する（並びの継ぎ目
    # 「) and」は名前ではない）。連なりの先頭の語（「Sects.~\cref{a} and \cref{b}」）も見る。
    # 語と番号の間に著者が括弧を書いた形（「Sect.~(\\ref{…})」）も、語の後の括弧として読む
    # （「Sect. (Sec. 2)」にしない — IK-0723）。
    named_pre = re.sub(r"\(\s*$", "", preceding or "")
    named_lead = re.sub(r"\(\s*$", "", lead or "")
    if cmd in {"cref", "Cref", "autoref"}:
        name_re = _REF_KIND_NAME_ONLY_RE[kind]
        named = bool(name_re.search(named_pre) or name_re.search(named_lead))
    else:
        named = bool(
            _REF_PRECEDING_NAME_RE[kind].search(named_pre) or _REF_PRECEDING_NAME_RE[kind].search(named_lead)
        )
    if named:
        return body
    return f"{(_REF_PREFIX_EN if english else _REF_PREFIX)[kind]}{body}"


#: TeX の合字の記法（``---`` = em ダッシュ・``--`` = en ダッシュ）と、同じ字を出す命令（IK-0827）。
_TEX_DASH_COMMAND_RE = re.compile(r"\\(?P<dash>textemdash|textendash)(?![A-Za-z@])\s*(?:\{\})?")


def _tex_dashes(text: str) -> str:
    """TeX の合字の記法を字にする（地の文の断片のみ・数式は通らない — IK-0827）。

    ``central--satellite`` は「central–satellite」、``pairs---we`` は「pairs—we」。記法のまま
    本文に残すと表示に出て、役割判定（LLM）が ``---`` を文の区切りと読んで span を割る
    （次の span が「---we will omit …」で始まった）。``\\textemdash`` / ``\\textendash`` は
    後段の命令の除去で字ごと消えるので、ここで字に置く（情報を落とさない）。参照の範囲
    （``\\ref{a}--\\ref{b}``）は参照の置換の後に通るので、範囲の判定には影響しない。
    """
    if "-" not in text and "\\text" not in text:
        return text
    text = _TEX_DASH_COMMAND_RE.sub(lambda m: "\u2014" if m.group("dash") == "textemdash" else "\u2013", text)
    return text.replace("---", "\u2014").replace("--", "\u2013")


def _tex_quotes(text: str) -> str:
    """TeX の引用符（````…''`` / ```…'``）を ``"…"`` / ``'…'`` にする（地の文の断片のみ・数式は通らない）。"""
    if "`" not in text and "''" not in text:
        return text
    text = text.replace("``", '"').replace("''", '"')
    return text.replace("`", "'")


#: 引用の目印の直後で句点と次の文の大文字が詰まっている箇所（原文 ``\\cite{…}.In the PBS``）。
_CITATION_RUN_ON_RE = re.compile(re.escape(CITATION_MARKER) + r"([.!?])(?=[A-Z])")


def _replace_citations(text: str) -> str:
    if not text or "\\cite" not in text and "cite" not in text:
        return text or ""
    replaced = _TEXT_CITE_RE.sub(lambda m: _render_citation(m, text), text)
    # 原文が ``\\cite{…}.In`` と空白なしで次の文を続けていても、文の区切りの空白を補う
    # （2026-10-16, radar_loop S0 seq 2790: 「[ref].In the PBS」で 2 文が 1 span に融合した）。
    # 語は足さない — 空白 1 字だけ。
    return _CITATION_RUN_ON_RE.sub(lambda m: f"{CITATION_MARKER}{m.group(1)} ", replaced)


def _render_citation(match: re.Match[str], text: str) -> str:
    """引用 1 つを :data:`CITATION_MARKER` に置く。主語の位置なら :data:`CITATION_SUBJECT`。

    主語の位置 = ``\\citet`` 系（natbib が著者名を出す書き方）か、文頭に置かれた引用。
    前置詞の後（``by \\citet{x}``）は主語ではないので目印だけにする。
    """
    cmd = match.group("cite_cmd")
    preceding = text[: match.start()]
    if cmd == "citeyear":
        return CITATION_MARKER
    if _CITE_AFTER_PREPOSITION_RE.search(preceding):
        return CITATION_MARKER
    abbreviation = re.search(r"([A-Za-z][A-Za-z.]*)\.[\s~]*$", preceding)
    if abbreviation and abbreviation.group(1).lower() == "al":
        # 「Abramowski et al.~\\cite{…} to H.E.S.S. data」: 著者名は書いてある。略語の点は文末ではない
        # （文頭と読むと「et al. The authors of [ref] to …」になる — IK-1464）。
        return CITATION_MARKER
    at_sentence_start = bool(_SENTENCE_START_RE.search(preceding)) and not (
        abbreviation and abbreviation.group(1).lower() in _NON_TERMINAL_ABBREVIATIONS
    )
    if cmd in _TEXTUAL_CITE_COMMANDS or at_sentence_start:
        if at_sentence_start:
            return CITATION_SUBJECT[0].upper() + CITATION_SUBJECT[1:]
        return CITATION_SUBJECT
    return CITATION_MARKER


def _is_english_text(text: str) -> bool:
    """日本語の文字（かな・漢字）を含まない本文を英語の本文とみなす。"""
    # 取り込みが付ける目印（脚注の区切り）は本文の言語ではない。
    stripped = _TEXT_REF_RE.sub("", text or "").replace(FOOTNOTE_OPEN, " ").replace(FOOTNOTE_CLOSE, " ")
    return not _JAPANESE_TEXT_RE.search(stripped)


def _replace_text_refs(
    text: str,
    labels: dict[str, TexLabelTarget] | None = None,
    *,
    english: bool | None = None,
) -> str:
    """地の文の ``\\ref`` 系・``\\cite`` 系を読める代用に置く（空文字にしない — IK-0697）。

    - 式: 印字番号が数えられれば「式 (3)」、数えられなければラベルを残して「式 (eq:main)」。
      直前の語が「Eq.」「Eqs.」「式」なら「(3)」だけを置く（「Eq. 式 (3)」にしない）。
    - 節・図・表: 「§2」「図 1」「表 2」（直前が「Section」「Fig.」「Table」なら番号だけ）。
    - 引用: 固定の目印 :data:`CITATION_MARKER` を 1 つ（複数キーでも 1 つ・著者名は作らない）。
    """
    if not text or "\\" not in text:
        return text or ""
    text = _replace_citations(text)
    # 本文の言語に合わせて前置きを選ぶ（日本語の文字が無ければ英語の本文として「Eq. (5.5)」）。
    if english is None:
        english = _is_english_text(text)

    def replace(match: re.Match[str]) -> str:
        cmd = match.group("cmd")
        keys = [_label_key(key) for key in _split_tex_keys(match.group("keys"))]
        if cmd == "pageref":
            return ""
        if not keys:
            return ""
        raw_preceding = text[: match.start()]
        # 直前の語は印字される読みで判定する（組版の印で「Sect.」を見落とさない — IK-0723）。
        preceding = _ref_context(raw_preceding)
        rendered = [_render_one_ref(cmd, keys[0], preceding, labels, english=english)]
        rendered.extend(
            _render_one_ref(cmd, key, "式" if cmd == "eqref" else preceding, labels, english=english)
            for key in keys[1:]
        )
        joined = ", ".join(rendered)
        # 「Eq.\\eqref{…}」「Sec.\\ref{…}」のように語と参照が密着していれば空白を 1 つ挟む。
        if joined and raw_preceding and re.search(r"[A-Za-z0-9.,;:]$", raw_preceding):
            return " " + joined
        return joined

    return _TEXT_REF_RE.sub(replace, text)


def _mark_footnotes(text: str) -> str:
    """``\\footnote{…}`` を「（脚注: …）」に置き、本文の語へ密着させない（IK-0698）。"""
    if not text or "\\footnote" not in text:
        return text or ""
    parts: list[str] = []
    pos = 0
    while True:
        match = _FOOTNOTE_CMD_RE.search(text, pos)
        if not match:
            break
        body, end = _read_balanced_braced(text, match.end())
        if body is None:
            parts.append(text[pos:match.end()])
            pos = match.end()
            continue
        parts.append(text[pos:match.start()].rstrip())
        inner = _mark_footnotes(body).strip()
        if inner:
            parts.append(f"{FOOTNOTE_OPEN}{inner}{FOOTNOTE_CLOSE}")
        pos = end
    parts.append(text[pos:])
    return "".join(parts)


#: 文末の句点の直前に来ても文を終えない略語（「Fig. 3」「et al. (2020)」）。小文字で比べる。
_NON_TERMINAL_ABBREVIATIONS = {
    "fig", "figs", "eq", "eqs", "eqn", "eqns", "sec", "secs", "sect", "sects", "tab", "tabs",
    "ref", "refs", "al", "cf", "vs", "e.g", "i.e", "app", "ch", "approx", "resp", "no", "vol", "ed", "eds",
}
_SENTENCE_CLOSERS = "\"'’”)]}"


def _split_footnote_markers(text: str) -> tuple[str, list[tuple[int, str]]]:
    """本文から「（脚注: …）」を外す。戻り値は (脚注を除いた本文, [(本文上の挿入位置, 脚注の印)])。

    脚注の中の脚注（入れ子）は外側の印に含めたまま 1 つとして扱う。閉じが見つからない印は
    本文に残す（情報を落とさない）。
    """
    base: list[str] = []
    found: list[tuple[int, str]] = []
    pos = 0
    length = 0
    while True:
        start = text.find(FOOTNOTE_OPEN, pos)
        if start < 0:
            break
        depth = 0
        index = start
        end = -1
        while index < len(text):
            if text.startswith(FOOTNOTE_OPEN, index):
                depth += 1
                index += len(FOOTNOTE_OPEN)
                continue
            if text.startswith(FOOTNOTE_CLOSE, index):
                depth -= 1
                index += len(FOOTNOTE_CLOSE)
                if depth == 0:
                    end = index
                    break
                continue
            index += 1
        if end < 0:
            break
        before = text[pos:start].rstrip()
        base.append(before)
        length += len(before)
        found.append((length, text[start:end]))
        pos = end
    base.append(text[pos:])
    return "".join(base), found


def _sentence_end_after(text: str, position: int) -> int | None:
    """``position`` 以降で文が終わる位置（句点と閉じ記号の直後）。数式 ``$…$`` の中は見ない。

    文の終わり = 「. ! ?」の後に閉じ記号が続き、その後が空白 + 大文字・数式・角括弧、または本文の末尾。
    句点の直前の語が略語（「Fig.」「et al.」）なら文の終わりとみなさない。見つからなければ None。
    """
    in_math = False
    index = position
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text):
            index += 2
            continue
        if char == "$":
            in_math = not in_math
            index += 1
            continue
        if not in_math and char in ".!?":
            end = index + 1
            while end < len(text) and text[end] in _SENTENCE_CLOSERS:
                end += 1
            rest = text[end:]
            word = re.search(r"([A-Za-z][A-Za-z.]*)$", text[:index])
            abbreviation = bool(word) and word.group(1).lower().rstrip(".") in _NON_TERMINAL_ABBREVIATIONS
            if not abbreviation and (not rest.strip() or re.match(r"\s+[A-Z$\[(\"“]", rest)):
                return end
        index += 1
    return None


def _relocate_footnotes_to_sentence_end(text: str) -> tuple[str, list[str]]:
    """「（脚注: …）」を書かれた位置から所属する文の終わりへ移し、脚注の本文の一覧も返す（IK-0713）。

    TeX の ``\\footnote`` は文の途中（語の直後）にも置かれる。その位置に括弧書きを残すと本文の 1 文が
    脚注で割れ、後段の文分割で「 leading to」だけの断片ができる。文の終わりが判定できなければ
    ブロックの末尾に置く。同じ文に複数あれば書かれた順に並べる。脚注は捨てない（P4）。
    """
    if not text or FOOTNOTE_OPEN not in text:
        return text, []
    base, found = _split_footnote_markers(text)
    if not found:
        return text, []
    groups: dict[int, list[str]] = {}
    for position, marker in found:
        before = base[:position].rstrip()
        terminal = before.rstrip(_SENTENCE_CLOSERS)
        if terminal[-1:] in {".", "!", "?"} and _sentence_end_after(base, len(terminal) - 1) == len(before):
            # 文末の句点の後ろに書かれた脚注はその場（次の文の終わりへ送らない）。
            target = len(before)
        else:
            target = _sentence_end_after(base, position)
            if target is None:
                target = len(base.rstrip())
        groups.setdefault(target, []).append(marker)
    pieces: list[str] = []
    cursor = 0
    for target in sorted(groups):
        pieces.append(base[cursor:target])
        pieces.append("".join(groups[target]))
        cursor = target
    tail = base[cursor:]
    if tail and not tail[0].isspace() and pieces and pieces[-1].endswith(FOOTNOTE_CLOSE):
        tail = " " + tail
    pieces.append(tail)
    out = re.sub(r"[ \t]+", " ", "".join(pieces)).strip()
    bodies = [marker[len(FOOTNOTE_OPEN):-len(FOOTNOTE_CLOSE)].strip() for _, marker in found]
    return out, [body for body in bodies if body]


def _strip_env_tokens(text: str) -> str:
    """数式・図表以外の環境の開始・終了の印（と幅・列指定）を落とし、中身を残す（IK-0696）。"""
    if not text or ("\\begin" not in text and "\\end" not in text):
        return text or ""
    pieces: list[str] = []
    pos = 0
    for match in _ENV_BEGIN_TOKEN_RE.finditer(text):
        if match.start() < pos:
            continue
        end = match.end()
        env = match.group("env")
        if env in _ENV_WITH_LAYOUT_ARGS:
            for _ in range(2 if env in _TABULAR_WIDTH_ENVS else 1):
                arg_pos = _skip_ws(text, end)
                if arg_pos >= len(text) or text[arg_pos] != "{":
                    break
                arg, arg_end = _read_balanced_braced(text, arg_pos)
                if arg is None:
                    break
                end = arg_end
        pieces.append(text[pos:match.start()])
        pieces.append(" ")
        pos = end
    pieces.append(text[pos:])
    return _ENV_END_TOKEN_RE.sub(" ", "".join(pieces))


def _is_meaningful_text(text: str) -> bool:
    return bool(_MEANINGFUL_TEXT_RE.search(text or ""))


def _find_env_end(text: str, env: str, start: int) -> tuple[int, int] | None:
    """``start`` 以降で ``env`` を閉じる ``\\end{env}`` の (開始, 終了)。入れ子を数える。"""
    token_re = re.compile(r"\\(?P<kind>begin|end)\s*\{" + re.escape(env) + r"\}")
    depth = 1
    for match in token_re.finditer(text, start):
        depth += 1 if match.group("kind") == "begin" else -1
        if depth == 0:
            return match.start(), match.end()
    return None


def _split_top_level(text: str, separator: str) -> list[str]:
    """波括弧・入れ子環境の外にある区切り（``\\\\`` か ``&``）で分ける。"""
    parts: list[str] = []
    depth = 0
    env_depth = 0
    buf: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        if text.startswith("\\begin", i):
            env_depth += 1
        elif text.startswith("\\end", i):
            env_depth = max(0, env_depth - 1)
        char = text[i]
        if separator == "\\\\" and text.startswith("\\\\", i) and depth == 0 and env_depth == 0:
            parts.append("".join(buf))
            buf = []
            match = _LINE_BREAK_RE.match(text, i)
            i = match.end() if match else i + 2
            continue
        if char == "\\" and i + 1 < n:
            buf.append(text[i:i + 2])
            i += 2
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth = max(0, depth - 1)
        elif separator == "&" and char == "&" and depth == 0 and env_depth == 0:
            parts.append("".join(buf))
            buf = []
            i += 1
            continue
        buf.append(char)
        i += 1
    parts.append("".join(buf))
    return parts


def _read_tabular_body(text: str, env: str, after_begin: int) -> tuple[str, int] | None:
    """``\\begin{tabular}`` 直後から位置・幅・列指定を読み飛ばし、(本体, 終了位置) を返す。"""
    pos = _skip_ws(text, after_begin)
    if pos < len(text) and text[pos] == "[":
        _opt, pos = _read_bracket_arg(text, pos)
        pos = _skip_ws(text, pos)
    arg_count = 2 if env in _TABULAR_WIDTH_ENVS else 1
    for _ in range(arg_count):
        pos = _skip_ws(text, pos)
        if pos < len(text) and text[pos] == "{":
            _arg, end = _read_balanced_braced(text, pos)
            if _arg is None:
                return None
            pos = end
    closing = _find_env_end(text, env, pos)
    if closing is None:
        return None
    return text[pos:closing[0]], closing[1]


def _tabular_rows(body: str, *, macros, labels) -> list[str]:
    """表組みの本体を「セル | セル」の行の並びにする（列指定・罫線は落とす）。"""
    body = _TABLE_RULE_RE.sub(" ", body or "")
    body = _MULTI_CELL_RE.sub(" ", body)
    rows: list[str] = []
    for raw_row in _split_top_level(body, "\\\\"):
        cells = [_clean_prose(cell, macros=macros, labels=labels) for cell in _split_top_level(raw_row, "&")]
        cells = [cell for cell in cells if cell]
        if cells and any(_is_meaningful_text(cell) for cell in cells):
            rows.append(" | ".join(cells))
    return rows


def _list_lines(env: str, body: str, *, macros, labels, depth: int = 0) -> list[str]:
    """itemize / enumerate / description の項目を 1 項目 1 行にする（入れ子は字下げ）。"""
    lines: list[str] = []
    chunks = _split_items(body)
    number = 0
    indent = "  " * depth
    for label, chunk in chunks:
        nested: list[str] = []
        rest_parts: list[str] = []
        pos = 0
        for match in re.finditer(r"\\begin\s*\{(?P<env>" + "|".join(_LIST_ENVS) + r")\}", chunk):
            if match.start() < pos:
                continue
            closing = _find_env_end(chunk, match.group("env"), match.end())
            if closing is None:
                continue
            rest_parts.append(chunk[pos:match.start()])
            nested.extend(
                _list_lines(match.group("env"), chunk[match.end():closing[0]], macros=macros, labels=labels, depth=depth + 1)
            )
            pos = closing[1]
        rest_parts.append(chunk[pos:])
        text = _clean_prose("".join(rest_parts), macros=macros, labels=labels)
        term = _clean_prose(label, macros=macros, labels=labels) if label else ""
        if not text and not term and not nested:
            continue
        number += 1
        if env in {"enumerate", "compactenum"}:
            marker = f"{number}. "
        elif term:
            marker = f"{term}: "
        else:
            marker = "- "
        if text or term:
            lines.append(f"{indent}{marker}{text}".rstrip())
        lines.extend(nested)
    return lines


def _split_items(body: str) -> list[tuple[str, str]]:
    """リスト本体を最上位の ``\\item[ラベル]`` で分ける（入れ子のリストの中の \\item は分けない）。"""
    items: list[tuple[str, str]] = []
    depth = 0
    current_label: str | None = None
    buf_start: int | None = None
    token_re = re.compile(r"\\(?P<kind>begin|end)\s*\{[A-Za-z*]+\}|\\item\b")
    for match in token_re.finditer(body):
        kind = match.group("kind")
        if kind == "begin":
            depth += 1
            continue
        if kind == "end":
            depth = max(0, depth - 1)
            continue
        if depth:
            continue
        if buf_start is not None:
            items.append((current_label or "", body[buf_start:match.start()]))
        pos = _skip_ws(body, match.end())
        current_label = None
        if pos < len(body) and body[pos] == "[":
            label, pos = _read_bracket_arg(body, pos)
            current_label = label
        buf_start = pos
    if buf_start is not None:
        items.append((current_label or "", body[buf_start:]))
    return items


def _read_front_matter_command(text: str, match: re.Match[str]) -> tuple[str, int] | None:
    pos = _skip_ws(text, match.end())
    while pos < len(text) and text[pos] == "[":
        _opt, pos = _read_bracket_arg(text, pos)
        if _opt is None:
            return None
        pos = _skip_ws(text, pos)
    if pos >= len(text) or text[pos] != "{":
        return None
    body, end = _read_balanced_braced(text, pos)
    if body is None:
        return None
    return body, end


def _split_text_segment(text: str, *, before_first_section: bool) -> list[tuple[str, str, str]]:
    """本文の区間を (種別, 環境名/コマンド, 中身) の並びに分ける。

    種別は ``text``（段落へ）/ ``table_body``（表組みの本体）/ ``list``（箇条書き）/
    ``front_matter``（題名・著者・所属・ORCID 等）。
    """
    pieces: list[tuple[str, str, str]] = []
    env_pattern = "|".join(re.escape(env) for env in (*_TABULAR_ENVS, *_LIST_ENVS))
    combined = re.compile(
        r"\\begin\s*\{(?P<env>" + env_pattern + r")\}"
        r"|" + _FRONT_MATTER_CMD_RE.pattern
        + (r"|\\begin\s*\{(?P<center>center)\}" if before_first_section else "")
        + r"|\\begin\s*\{(?P<abstract>abstract)\}"
    )
    pos = 0
    scan = 0
    while True:
        match = combined.search(text, scan)
        if not match:
            break
        if match.group("env"):
            env = match.group("env")
            if env in _TABULAR_ENVS:
                parsed = _read_tabular_body(text, env, match.end())
                if parsed is None:
                    scan = match.end()
                    continue
                body, end = parsed
                kind = "table_body"
            else:
                closing = _find_env_end(text, env, match.end())
                if closing is None:
                    scan = match.end()
                    continue
                body, end = text[match.end():closing[0]], closing[1]
                kind = "list"
            pieces.append(("text", "", text[pos:match.start()]))
            pieces.append((kind, env, body))
        elif match.groupdict().get("abstract"):
            closing = _find_env_end(text, "abstract", match.end())
            if closing is None:
                scan = match.end()
                continue
            body, end = text[match.end():closing[0]], closing[1]
            pieces.append(("text", "", text[pos:match.start()]))
            pieces.append(("abstract", "abstract", body))
        elif match.groupdict().get("center"):
            closing = _find_env_end(text, "center", match.end())
            if closing is None:
                scan = match.end()
                continue
            body, end = text[match.end():closing[0]], closing[1]
            if not _looks_like_front_matter(body):
                scan = match.end()
                continue
            pieces.append(("text", "", text[pos:match.start()]))
            pieces.append(("front_matter", "center", body))
        else:
            parsed = _read_front_matter_command(text, match)
            if parsed is None:
                scan = match.end()
                continue
            body, end = parsed
            pieces.append(("text", "", text[pos:match.start()]))
            pieces.append(("front_matter", match.group("cmd"), body))
        pos = scan = end
    pieces.append(("text", "", text[pos:]))
    return [piece for piece in pieces if piece[0] != "text" or piece[2].strip()]


def _looks_like_front_matter(raw: str) -> bool:
    """節の前の center 環境・段落が前付け（著者行・所属・ORCID・連絡先）か。"""
    if _ORCID_RE.search(raw or "") or _EMAIL_RE.search(raw or ""):
        return True
    if re.search(r"\\(?:orcid|orcidlink|inst|affil|thanks|email|footnotemark)\b", raw or ""):
        return True
    # 改行区切りの短い行が並び、文末の句点が無い（題名・著者・所属の塊）。
    lines = [line.strip() for line in _LINE_BREAK_RE.split(raw or "") if line.strip()]
    return len(lines) >= 2 and not any(re.search(r"[.!?]\s*$", _clean_text(line)) and len(_clean_text(line)) > 80 for line in lines)


def _build_label_map(body: str, *, preamble: str = "") -> dict[str, TexLabelTarget]:
    """``\\label`` → 参照先（種類と、決定論で数えられるときだけ印字番号）。

    LaTeX の番号付けの規則のうち、確実に再現できる範囲だけを数える（式: 番号付き環境の
    行単位・``\\nonumber`` / ``\\notag`` / ``\\tag`` / subequations、節: section 系、
    図・表: ``\\caption`` の出現順）。``\\numberwithin`` / ``\\theequation`` の再定義 /
    カウンタの直接設定 / ``\\appendix`` 以降の式番号は数えず、ラベルの種類だけを返す
    （違う番号を出すより、ラベルを残す方が正直 — IK-0697 / IK-0681）。
    """
    labels: dict[str, TexLabelTarget] = {}
    # 番号付けの宣言は同梱 .sty を含む前付けにも書かれる（``\\numberwithin{equation}{section}``）。
    declarations = (preamble or "") + "\n" + (body or "")
    # ``\\numberwithin{equation}{section}`` だけは決定論で数えられる（「節番号.通し番号」・節ごとに
    # 振り直し）。それ以外の番号付けの変更は数えずラベルを残す（違う番号を出さない）。
    section_wise = bool(re.search(r"\\(?:numberwithin|counterwithin)\s*\{equation\}\s*\{section\}", declarations))
    # ``\\@addtoreset{equation}{section}`` は numberwithin の古い書き方（節ごとに振り直す）。
    within_pairs = re.findall(
        r"\\(?:numberwithin|counterwithin|@addtoreset)\s*\{([^{}]*)\}\s*\{([^{}]*)\}", declarations
    )
    equation_within = [parent.strip() for counter, parent in within_pairs if counter.strip() == "equation"]
    section_wise = bool(equation_within) and all(parent == "section" for parent in equation_within)
    # ``\\renewcommand{\\theequation}{\\thesection.\\arabic{equation}}`` は numberwithin と同じ形の
    # 宣言（.sty で併記されることが多い）。それ以外の \\theequation の再定義は数えない。
    theequation_defs = re.findall(
        r"\\(?:re)?newcommand\s*\{?\\theequation\}?\s*\{((?:[^{}]|\{[^{}]*\})*)\}", declarations
    )
    section_style_only = all(
        re.sub(r"\s+", "", body_def) == r"\thesection.\arabic{equation}" for body_def in theequation_defs
    )
    eq_numbering = (
        not re.search(r"\\(?:setcounter|addtocounter)\s*\{equation\}", declarations)
        and (not theequation_defs or (section_wise and section_style_only))
        and (not equation_within or section_wise)
    )
    sec_numbering = _section_numbering_enabled(body, preamble)
    if section_wise and not sec_numbering:
        eq_numbering = False
    float_numbering = not re.search(
        r"\\(?:re)?newcommand\s*\{?\\the(?:figure|table)|\\(?:setcounter|addtocounter)\s*\{(?:figure|table)\}",
        declarations,
    )
    counters = {"equation": 0, "section": 0, "subsection": 0, "subsubsection": 0, "figure": 0, "table": 0}
    appendix = False
    current = TexLabelTarget(_REF_KIND_OTHER, None)

    math_envs = r"equation\*?|align\*?|eqnarray\*?|gather\*?|multline\*?|flalign\*?|alignat\*?"
    token_re = re.compile(
        r"\\(?P<sec>section|subsection|subsubsection)(?P<star>\*?)\s*(?:\[[^\]]*\])?\s*\{"
        r"|\\begin\s*\{(?P<math>" + math_envs + r")\}"
        r"|\\begin\s*\{(?P<float>figure|table)\*?\}"
        r"|\\begin\s*\{(?P<sub>subequations)\}"
        r"|\\end\s*\{(?P<subend>subequations)\}"
        r"|\\begin\s*\{(?P<other>[A-Za-z*]+)\}"
        r"|\\label\s*\{(?P<label>[^{}]+)\}"
        r"|\\(?P<appendix>appendix)\b"
        r"|\$\$(?P<dd>.*?)\$\$|\\\[(?P<br>.*?)\\\]",
        re.DOTALL,
    )
    transparent = {"center", "flushleft", "flushright", "minipage", "quote", "quotation",
                   "abstract", "document", "itemize", "description", "small", "footnotesize"}
    sub_parent: str | None = None
    sub_letter = 0
    section_head = ""
    section_target: TexLabelTarget | None = None

    def next_equation_number() -> str | None:
        nonlocal sub_letter
        if sub_parent is not None:
            sub_letter += 1
            return f"{sub_parent}{chr(ord('a') + sub_letter - 1)}" if sub_parent and sub_letter <= 26 else None
        counters["equation"] += 1
        return equation_token(counters["equation"])

    def equation_token(value: int) -> str | None:
        if not eq_numbering:
            return None
        if section_wise:
            # ``\\numberwithin{equation}{section}``: 「節番号.通し番号」（付録は「A.1」）。
            return f"{section_head}.{value}" if section_head else None
        return str(value) if not appendix else None

    pos = 0
    while True:
        match = token_re.search(body, pos)
        if not match:
            break
        pos = match.end()
        if match.group("sec"):
            if match.group("star"):
                continue
            name = match.group("sec")
            counters[name] += 1
            if name == "section":
                counters["subsection"] = counters["subsubsection"] = 0
                if section_wise:
                    counters["equation"] = 0
                    section_head = (
                        chr(ord("A") + counters["section"] - 1) if appendix and counters["section"] <= 26
                        else ("" if appendix else str(counters["section"]))
                    ) if sec_numbering else ""
            elif name == "subsection":
                counters["subsubsection"] = 0
            top = (chr(ord("A") + counters["section"] - 1) if appendix and counters["section"] <= 26 else str(counters["section"]))
            parts = [top]
            if name in {"subsection", "subsubsection"}:
                parts.append(str(counters["subsection"]))
            if name == "subsubsection":
                parts.append(str(counters["subsubsection"]))
            current = TexLabelTarget(_REF_KIND_SECTION, ".".join(parts) if sec_numbering else None)
            section_target = current
        elif match.group("math"):
            env = match.group("math")
            closing = _find_env_end(body, env, match.end())
            if closing is None:
                continue
            env_body = body[match.end():closing[0]]
            pos = closing[1]
            starred = env.endswith("*")
            base = env.rstrip("*")
            rows = [env_body] if base in {"equation", "multline"} else _split_top_level(env_body, "\\\\")
            last = None
            # ``eqnarray`` は環境の先頭と番号の付いた行の後で参照先を次の番号に進めるので、番号の付かない行の
            # ``\\label`` は「次に付く番号」を指す（``align`` 系と違う — IK-1486）。その行まで控えておく。
            pending: list[str] = []
            for row in rows:
                if not row.strip() and len(rows) > 1:
                    continue
                tag = re.search(r"\\tag\*?\s*\{([^{}]*)\}", row)
                if tag:
                    number = tag.group(1).strip() or None
                elif starred or re.search(r"\\(?:nonumber|notag)\b", row):
                    # 番号の付かない行は LaTeX の参照先を進めない（\\label は直前の参照先 —
                    # 節・付録・前の式 — を指す。2610.08908 の付録の \\paragraph ラベル）。
                    if base == "eqnarray":
                        pending.extend(_label_key(label.group(1)) for label in _LABEL_RE.finditer(row))
                        continue
                    for label in _LABEL_RE.finditer(row):
                        labels.setdefault(_label_key(label.group(1)), last or current)
                    continue
                else:
                    number = next_equation_number()
                target = TexLabelTarget(_REF_KIND_EQUATION, number)
                for label in _LABEL_RE.finditer(row):
                    labels.setdefault(_label_key(label.group(1)), target)
                for key in pending:
                    labels.setdefault(key, target)
                pending = []
                last = target
            if pending:
                # 後ろに番号の付く行が無い。式を指すことだけを残し、印字されない番号は作らない。
                for key in pending:
                    labels.setdefault(key, TexLabelTarget(_REF_KIND_EQUATION, None))
            if last is not None:
                current = last
        elif match.group("float"):
            kind = match.group("float")
            closing = _find_env_end(body, kind + ("*" if body[match.end() - 2] == "*" else ""), match.end())
            if closing is None:
                closing = _find_env_end(body, kind, match.end())
            if closing is None:
                continue
            env_body = body[match.end():closing[0]]
            pos = closing[1]
            float_current = TexLabelTarget(kind, None)
            float_labels: dict[str, TexLabelTarget] = {}
            for token in re.finditer(r"\\(?P<cap>caption)\b|\\label\s*\{(?P<lab>[^{}]+)\}", env_body):
                if token.group("cap"):
                    counters[kind] += 1
                    float_current = TexLabelTarget(kind, str(counters[kind]) if float_numbering else None)
                else:
                    # 同じ図表の中で同じラベルを caption の前後に二重に書いた場合（2610.08908 の
                    # ``\\begin{table}\\label{tab:priors} … \\caption{…}\\label{tab:priors}``）は、LaTeX と
                    # 同じく後の定義（caption の後 = 表の番号）を採る。
                    float_labels[_label_key(token.group("lab"))] = float_current
            for key, target in float_labels.items():
                labels.setdefault(key, target)
        elif match.group("sub"):
            counters["equation"] += 1
            sub_parent = equation_token(counters["equation"]) or ""
            sub_letter = 0
            current = TexLabelTarget(_REF_KIND_EQUATION, sub_parent or None)
        elif match.group("subend"):
            sub_parent = None
        elif match.group("other"):
            if match.group("other").rstrip("*") not in transparent:
                current = TexLabelTarget(_REF_KIND_OTHER, None)
        elif match.group("label"):
            target = current
            if section_target is not None and _PARAGRAPH_LABEL_TAIL_RE.search(body[max(0, match.start() - 400):match.start()]):
                # ``\\paragraph{…}\\label{app:x}`` は著者が段落見出し（節）を指したラベル。LaTeX の
                # 組版上は直前の式の番号になるが、「Appendix A.2」より「Appendix A」と読むのが著者の
                # 意図なので、囲んでいる節の番号を採る（2610.08908 の付録・G1 seq 1243）。
                target = section_target
            labels.setdefault(_label_key(match.group("label")), target)
        elif match.group("appendix"):
            appendix = True
            counters["section"] = 0
        # $$…$$ / \[…\] は番号を持たないので読み飛ばすだけ。
    return labels


def _looks_like_front_matter_paragraph(raw: str) -> bool:
    """最初の節より前の段落が前付けか（ORCID・連絡先・所属の印があるときだけ — 要旨を巻き込まない）。"""
    if _ORCID_RE.search(raw or "") or _EMAIL_RE.search(raw or ""):
        return True
    return bool(re.search(r"\\(?:orcid|orcidlink|inst|affil|affiliation|email|thanks)\b", raw or ""))


#: 所属を表す語（機関の種類。機関名・分野名は書かない）。
_INSTITUTION_RE = re.compile(
    r"\b(?:Universit\w*|Institut\w*|Department|Dept|Division|Laborator\w+|Academy|Center|Centre|College|Facult\w+"
    r"|School|Observator\w+|Instituto|Departamento|Facultad)\b"
)
_COVER_DATE_RE = re.compile(
    r"^\(?(?:(?:Dated|Date|Received|Revised|Submitted)\b:?\s*)?(?:\d{1,2}(?:st|nd|rd|th)?\s+)?"
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December)\b[\s\d,]*\)?\.?$",
    re.IGNORECASE,
)
#: 表紙の報告番号（``CTP-TAMU-49/97`` / ``hep-th/9901001``）。英大文字か機関の略号に番号が続く 1 語。
_REPORT_NUMBER_RE = re.compile(r"^(?:[A-Z][A-Za-z]*(?:[-/][A-Za-z0-9]+)*[-/]\d[\w/-]*|[a-z]+(?:-[a-z]+)?/\d{7})$")


def _is_prose_paragraph(cleaned: str) -> bool:
    """文章の段落か（語が多く、小文字で始まる語が過半）。題・著者・所属・報告番号の並びと分ける。"""
    words = re.findall(r"[^\W\d_][\w'’-]*", _INLINE_MATH_SEGMENT_RE.sub(" ", cleaned))
    if _JAPANESE_TEXT_RE.search(cleaned):
        return len(cleaned) >= 80
    return len(words) >= 20 and sum(1 for w in words if w[0].islower()) >= 0.6 * len(words)


def _has_cover_evidence(raw: str, cleaned: str, title_key: str) -> bool:
    if _looks_like_front_matter_paragraph(raw) or _COVER_DATE_RE.match(cleaned):
        return True
    key = re.sub(r"[\W_]+", "", cleaned).casefold()
    if title_key and key.startswith(title_key):
        return True
    if _INSTITUTION_RE.search(cleaned):
        return True
    tokens = cleaned.split()
    return bool(tokens) and any(_REPORT_NUMBER_RE.match(token) for token in tokens)


def _cover_paragraphs(
    pieces: list[tuple[str, str, str]], title: str | None, *, macros, labels
) -> tuple[set[tuple[int, int]], bool]:
    """最初の節より前の並びのうち、表紙（報告番号・題・著者・所属・日付）の段落を選ぶ（IK-1463）。

    手組みの表紙（``\\title`` / ``\\author`` を使わない原稿）は本文の段落と同じ形で並ぶ。文章の段落に出会うまでを
    表紙の範囲とし、その中で表紙の印（題と同じ文・所属・連絡先・日付・報告番号）を持つ最後の段落までを表紙とみなす
    （間に挟まれた著者の行も含む）。印が 1 つも無ければ何も選ばない。要旨の環境があれば、その手前までが範囲。
    戻り値は（選んだ段落の (piece, paragraph) の番号, まだ文章の段落に出会っていないか）。
    """
    title_key = re.sub(r"[\W_]+", "", _clean_prose(title or "", macros=macros)).casefold()
    if len(title_key) < 10:
        title_key = ""
    run: list[tuple[int, int]] = []
    last = 0
    for piece_index, (kind, _env, piece) in enumerate(pieces):
        if kind == "abstract":
            return set(run), False
        if kind != "text":
            continue
        for paragraph_index, paragraph in enumerate(_paragraphs(piece)):
            cleaned = _split_footnote_markers(_clean_prose(paragraph, macros=macros, labels=labels))[0]
            if not _is_meaningful_text(cleaned):
                continue
            if _is_prose_paragraph(cleaned):
                return set(run[:last]), False
            run.append((piece_index, paragraph_index))
            if _has_cover_evidence(paragraph, cleaned, title_key):
                last = len(run)
    return set(run[:last]), True
