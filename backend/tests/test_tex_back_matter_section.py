"""後付け（参考文献・謝辞）を最後の節にぶら下げない（IK-1450）。"""

from pathlib import Path

from core.document_pipeline import tex_archive


def test_back_matter_blocks_do_not_belong_to_the_last_section():
    src = Path(tex_archive.__file__).read_text(encoding="utf-8")
    start = src.index("    def add_back_matter(")
    body = src[start : src.index("    def add_text_piece(", start)]
    assert "section_id=None," in body
    assert "section_id=current_section_id" not in body
    assert '"back_matter": True' in body  # 落とさず、非本文の印で残す
