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
