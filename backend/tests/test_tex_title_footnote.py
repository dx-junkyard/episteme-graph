"""題名から脚注を外す（IK-1443）。"""
from core.document_pipeline import tex_archive as t


def test_title_footnote_is_not_part_of_the_title():
    title = t._clean_title(
        r"Introductory lectures to loop quantum gravity\footnote{Lectures given at the 3eme Ecole, Jijel, 2009}"
    )
    assert title == "Introductory lectures to loop quantum gravity"


def test_title_without_footnote_is_unchanged():
    assert t._clean_title("Zakopane lectures on loop gravity") == "Zakopane lectures on loop gravity"


def test_footnote_only_title_keeps_the_text():
    # 脚注を外すと空になる題は、外す前の文を使う（情報を落とさない）
    assert t._clean_title(r"\footnote{Only a note}") != ""


def test_title_thanks_is_not_part_of_the_title():
    # \thanks の本文が題に直結して残っていた（IK-1443 の追補）。入れ子の引用があっても外す
    for note in (r"\thanks{Work supported by X}", r"\thanks {see \cite{a} and $x^{2}$}", r"\thanksref{t1}",
                 r"\footnote[1]{Note}", r"\footnotemark[1]"):
        assert t._clean_title("Loop gravity" + note) == "Loop gravity"
    assert t._clean_title(r"Loop\thanks{X} gravity") == "Loop gravity"


def test_title_math_marks_are_kept_when_thanks_is_dropped():
    assert t._clean_title(r"Decay of $^{3}$H\thanks{X}") == t._clean_title(r"Decay of $^{3}$H")


def test_thanks_only_title_keeps_the_text():
    assert t._clean_title(r"\thanks{Only a note}") == "Only a note"


def test_archive_title_drops_thanks():
    tex = r"""\documentclass{article}
\title{Loop gravity\thanks{Work supported by X}}
\author{A. Author}
\begin{document}\maketitle
\section{Intro} Body text of the paper.
\end{document}"""
    import gzip

    assert t.load_tex_archive(gzip.compress(tex.encode()), source_file="x.gz").title == "Loop gravity"
