"""PDF の文字層で抜けた合字（ff / fi / fl / ffi / ffl）を、同じ PDF の文字層から決定論で戻す（IK-1454）。

1990 年代の論文は arXiv に PostScript だけが置かれていることがあり（TeX 原稿なし）、そこから作られた PDF は
ビットマップ（Type 3）フォントで、合字のグリフに Unicode の対応が無い。PyMuPDF は TeX の OT1 符号の位置
（0x0B〜0x0F）をそのまま制御文字として返し、GROBID はその文字を落として前後を空白で割る。結果は
「de ned」「e ective」「quantum eld」で、主張・逐語引用・検索の埋め込みがすべて割れた語のまま流れる。

ここでは推測をしない。**同じ PDF の文字層に「de<0x0C>ned」が実在する語だけ**を、割れた形 → 元の語の表に
して、TEI（GROBID の出力）のタグの外の文字列に当てる。

- 0x0B〜0x0F は数式フォントでは別の記号（α β γ δ ε）なので、英語の語の形をしていて断片に語らしさが
  あるときだけ合字と読む（:func:`_restore_word`）。
- 語の途中で割れた形（"de ned"）は、その並びが文字層にそのまま現れないときだけ戻す。
- 語頭・語末で割れた形（"eld" ← field / "sti" ← stiff）は、残った断片が文字層に単独の語として現れず、
  元の語が 1 つに決まるときだけ戻す（"at" ← flat・"x" ← fix のような実在の語を書き換えない）。

LLM・外部 API を使わない。FastAPI を import しない。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

#: TeX の OT1 符号での合字の位置。
OT1_LIGATURES: dict[str, str] = {
    "\x0b": "ff",
    "\x0c": "fi",
    "\x0d": "fl",
    "\x0e": "ffi",
    "\x0f": "ffl",
}
_LIGATURE_CLASS = "[\x0b-\x0f]"
#: 合字の位置の文字を 1 つ以上含む「語」（英字と合字の位置の文字の連なり）。
_BROKEN_WORD_RE = re.compile(rf"[A-Za-z]*{_LIGATURE_CLASS}[A-Za-z\x0b-\x0f]*")
_WORD_RE = re.compile(r"[A-Za-z]+")
_TAG_SPLIT_RE = re.compile(r"(<[^>]+>)")
#: 断片の英小文字がこの数以上あれば語と読む（数式フォントの α β … と分ける目安の 1 つ）。
MIN_LOWERCASE_LETTERS = 3
#: 文字層にこの数以上の合字の語が無ければ何もしない（偶然の制御文字で表を作らない）。
MIN_BROKEN_WORDS = 5
#: 語頭・語末で割れて 1 つだけ残った断片は、この長さ以上のときだけ戻す（"ve" ← five は "we've" を壊す）。
MIN_LONE_FRAGMENT_LENGTH = 3


@dataclass
class LigatureRepair:
    """割れた形 → 元の語の表と、当てた結果の要約。"""

    #: 語の途中で割れた形（断片の並び）→ 元の語。
    split_words: dict[tuple[str, ...], str] = field(default_factory=dict)
    #: 語頭・語末で割れて断片が 1 つだけ残った形 → 元の語。
    lone_fragments: dict[str, str] = field(default_factory=dict)
    replaced: int = 0

    @property
    def available(self) -> bool:
        return bool(self.split_words or self.lone_fragments)

    def summary(self) -> dict:
        return {
            "applied": self.replaced > 0,
            "known_forms": len(self.split_words) + len(self.lone_fragments),
            "replaced": self.replaced,
        }

    def repair_text(self, text: str) -> str:
        """タグを含まない文字列の割れた語を戻す。"""
        if not text or not self.available:
            return text
        out = text
        # 断片の多い形から当てる（"di" "cult" より "di" "cul" "…" のような長い並びを先に）。
        for fragments in sorted(self.split_words, key=lambda f: (-len(f), -len(" ".join(f)))):
            pattern = re.compile(
                r"(?<![A-Za-z])" + r"[ \t]+".join(re.escape(part) for part in fragments) + r"(?![A-Za-z])"
            )
            out, count = pattern.subn(self.split_words[fragments], out)
            self.replaced += count
        if self.lone_fragments:
            def _swap(match: re.Match[str]) -> str:
                word = self.lone_fragments.get(match.group(0))
                if word is None:
                    return match.group(0)
                self.replaced += 1
                return word

            out = _WORD_RE.sub(_swap, out)
        return out

    def repair_markup(self, markup: str) -> str:
        """XML（TEI）のタグの外の文字列だけを戻す。"""
        if not markup or not self.available:
            return markup
        parts = _TAG_SPLIT_RE.split(markup)
        for index in range(0, len(parts), 2):
            if parts[index]:
                parts[index] = self.repair_text(parts[index])
        return "".join(parts)


_WORD_SHAPE_RE = re.compile(r"[A-Z]?[a-z]+")
_VOWELS = frozenset("aeiouy")


def _restore_word(broken: str) -> tuple[str, tuple[str, ...]] | None:
    """合字の位置の文字を含む語 → (元の語, 割れたあとに残る断片)。合字と読めなければ None。

    数式フォントでは同じ位置が α β γ δ ε なので、英語の語の形（先頭だけ大文字可・残りは小文字）を
    していて、残る断片に語らしさ（小文字 3 つ以上 / 母音 / 語頭・語末の合字で小文字 2 つ以上）が
    あるものだけを合字と読む（``h<0x0B>j`` = ⟨α| を "hffj" にしない）。
    """
    fragments = tuple(part for part in re.split(_LIGATURE_CLASS, broken) if part)
    if not fragments:
        return None
    word = "".join(OT1_LIGATURES.get(ch, ch) for ch in broken)
    if not _WORD_SHAPE_RE.fullmatch(word):
        return None
    letters = "".join(fragments)
    lowercase = sum(1 for ch in letters if "a" <= ch <= "z")
    wordlike = (
        lowercase >= MIN_LOWERCASE_LETTERS
        or any(ch in _VOWELS for ch in letters.lower())
        or (len(fragments) == 1 and lowercase >= 2)
    )
    if not wordlike:
        return None
    return word, fragments


def _without_hyphenated_halves(text: str) -> str:
    """行末のハイフンで割れた語の前半と後半を外した文字列（IK-1493）。

    「defi-」「nite」の後半は語ではないのに、行頭に単独の「nite」として並び、「その断片は実在の語だから
    書き換えない」という歯止めに当たって、本文の「a nite set」（← finite）が戻らなくなる。つないだ形は
    :func:`raw_text_layer` が 2 行の間に 1 行として足しているので、情報は減らない。
    """
    rows = [row.split() for row in text.split("\n")]
    for index, words in enumerate(rows):
        if not words or not words[-1].endswith("-") or len(words[-1]) < 2:
            continue
        head = words[-1][:-1]
        following = index + 1
        if (
            index + 2 < len(rows)
            and len(rows[index + 1]) == 1
            and rows[index + 2]
            and rows[index + 1][0] == head + rows[index + 2][0]
        ):
            following = index + 2
        if following < len(rows) and rows[following]:
            words.pop()
            rows[following] = rows[following][1:]
    return "\n".join(" ".join(row) for row in rows)


def build_repair_from_raw_text(raw_text: str) -> LigatureRepair:
    """PDF の文字層の生の文字列（制御文字を残したもの）から表を作る。"""
    repair = LigatureRepair()
    restored: list[tuple[str, tuple[str, ...]]] = []
    for match in _BROKEN_WORD_RE.finditer(raw_text or ""):
        result = _restore_word(match.group(0))
        if result is not None:
            restored.append(result)
    if len(restored) < MIN_BROKEN_WORDS:
        return repair
    # 「正しい文字層」= 合字を戻した文字列。割れた形がここにそのまま現れるなら、それは本物の並び。
    truth = "".join(OT1_LIGATURES.get(ch, ch) for ch in raw_text)
    truth_words = set(_WORD_RE.findall(_without_hyphenated_halves(truth)))
    truth_flat = " ".join(_WORD_RE.findall(truth))

    split_candidates: dict[tuple[str, ...], set[str]] = {}
    lone_candidates: dict[str, set[str]] = {}
    for word, fragments in restored:
        if len(fragments) >= 2:
            split_candidates.setdefault(fragments, set()).add(word)
        else:
            lone_candidates.setdefault(fragments[0], set()).add(word)
    for fragments, words in split_candidates.items():
        if len(words) != 1:
            continue
        if re.search(r"(?<![A-Za-z])" + re.escape(" ".join(fragments)) + r"(?![A-Za-z])", truth_flat):
            continue
        repair.split_words[fragments] = next(iter(words))
    for fragment, words in lone_candidates.items():
        if len(words) != 1 or fragment in truth_words or len(fragment) < MIN_LONE_FRAGMENT_LENGTH:
            continue
        repair.lone_fragments[fragment] = next(iter(words))
    return repair


#: 同じ行とみなすベースラインの差（pt）と、語の切れ目とみなす字間（文字の大きさに対する比）。
_BASELINE_TOLERANCE = 1.5
_WORD_GAP_RATIO = 0.18


def _page_lines(page) -> list[list[str]]:
    """1 ページの文字を位置から行と語に組み直す。

    Type 3 フォントの PDF では、PyMuPDF の行・語の区切りはカーニングの切れ目ごとに割れる
    （"net" / "w" / "orks"）。文字の位置（ベースラインと左右の端）から自分で組み直す。
    """
    chars: list[tuple[float, float, float, float, str]] = []
    for block in page.get_text("rawdict").get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                size = float(span.get("size") or 0.0) or 10.0
                for char in span.get("chars", []):
                    text = char.get("c") or ""
                    if not text or text.isspace() and text not in OT1_LIGATURES:
                        continue
                    x0, _y0, x1, _y1 = char.get("bbox") or (0.0, 0.0, 0.0, 0.0)
                    origin = char.get("origin") or (x0, _y1)
                    chars.append((float(origin[1]), float(x0), float(x1), size, text))
    chars.sort(key=lambda item: (item[0], item[1]))
    rows: list[list[tuple[float, float, float, float, str]]] = []
    for item in chars:
        if rows and abs(item[0] - rows[-1][-1][0]) <= _BASELINE_TOLERANCE:
            rows[-1].append(item)
        else:
            rows.append([item])
    lines: list[list[str]] = []
    for row in rows:
        row.sort(key=lambda item: item[1])
        words: list[str] = []
        current = ""
        previous_end: float | None = None
        for _y, x0, x1, size, text in row:
            if previous_end is not None and x0 - previous_end > _WORD_GAP_RATIO * size and current:
                words.append(current)
                current = ""
            current += text
            previous_end = x1
        if current:
            words.append(current)
        if words:
            lines.append(words)
    return lines


def raw_text_layer(pdf_bytes: bytes) -> str:
    """PDF の文字層を、制御文字を残したまま位置から語に組み直して返す。読めなければ空文字（修復しない）。

    行末のハイフンで割れた語は、つないだ形も 1 行として足す（GROBID はつないだ形で出す）。
    """
    try:
        import fitz  # PyMuPDF
    except Exception:  # pragma: no cover - 実行環境に PyMuPDF が無い
        return ""
    try:
        document = fitz.open(stream=pdf_bytes, filetype="pdf")
    except Exception:
        return ""
    try:
        out: list[str] = []
        for page in document:
            lines = _page_lines(page)
            for index, words in enumerate(lines):
                out.append(" ".join(words))
                if words[-1].endswith("-") and len(words[-1]) > 1 and index + 1 < len(lines):
                    out.append(words[-1][:-1] + lines[index + 1][0])
        return "\n".join(out)
    except Exception:
        return ""
    finally:
        document.close()


#: 開き括弧を失った引用の番号（"representation 1, 2] is" の "1, 2]"）。直前に開き括弧があるものは対象外。
_ORPHAN_CITATION_RE = re.compile(r"(?<![\[(\d,;\-–])(?P<lead>\s|^)(?P<nums>\d{1,3}(?:\s*[,;\-–]\s*\d{1,3})*)\]")
_OPEN_CITATION_RE = re.compile(r"\[\s*\d")
#: 開き括弧の無い引用がこの数以上あり、開き括弧のある引用より十分多いときだけ戻す。
MIN_ORPHAN_CITATIONS = 5


def restore_citation_brackets(markup: str) -> tuple[str, int]:
    """同じ種類の PDF で落ちる引用の開き括弧を戻す（"1, 2]" → "[1, 2]"）。戻り値は (文字列, 戻した数)。

    合字と同じく Type 3 フォントの PDF で起きる（GROBID が "[" を落とす）。文書全体で開き括弧の無い形が
    支配的なときだけ当てる（区間 "(1, 2]" や、括弧のそろった普通の PDF を書き換えない）。
    """
    if not markup:
        return markup, 0
    parts = _TAG_SPLIT_RE.split(markup)
    orphans = sum(len(_ORPHAN_CITATION_RE.findall(parts[i])) for i in range(0, len(parts), 2))
    opened = sum(len(_OPEN_CITATION_RE.findall(parts[i])) for i in range(0, len(parts), 2))
    if orphans < MIN_ORPHAN_CITATIONS or orphans <= 3 * opened:
        return markup, 0
    restored = 0
    for index in range(0, len(parts), 2):
        if not parts[index]:
            continue
        parts[index], count = _ORPHAN_CITATION_RE.subn(lambda m: f"{m.group('lead')}[{m.group('nums')}]", parts[index])
        restored += count
    return "".join(parts), restored


def repair_tei_ligatures(tei_xml: str | None, pdf_bytes: bytes | None) -> tuple[str | None, dict]:
    """GROBID の TEI の割れた語を、同じ PDF の文字層を根拠に戻す。戻り値は (TEI, 要約)。

    例外は外へ出さない（修復できなければ元の TEI をそのまま返す）。
    """
    if not tei_xml or not pdf_bytes:
        return tei_xml, {"applied": False, "known_forms": 0, "replaced": 0}
    try:
        repair = build_repair_from_raw_text(raw_text_layer(pdf_bytes))
        if not repair.available:
            return tei_xml, repair.summary()
        repaired = repair.repair_markup(tei_xml)
        repaired, brackets = restore_citation_brackets(repaired)
        return repaired, {**repair.summary(), "citation_brackets_restored": brackets}
    except Exception:
        return tei_xml, {"applied": False, "known_forms": 0, "replaced": 0}
