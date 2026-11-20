"""コロンの無い TeX の ``\\label`` キーを印字番号として表示しない（IK-1194）。

``is_tex_label_key`` は ``eq:acf`` の形だけを label キーと見ていた。TeX 経路の論文には
``skewness-consistency`` / ``delta-fourier`` / ``sigma0`` のようにコロンの無いキーが多く、
式の表示名が「式 (skewness-consistency)」になっていた。
"""

from __future__ import annotations

import pytest

from core.display_projection import is_tex_label_key
from core.theory_modules.schema import has_printed_label


@pytest.mark.parametrize(
    "label",
    ["eq:F2", "skewness-consistency", "delta-fourier", "sigma0", "tdeltag-dhost", "general_skew.consistency"],
)
def test_label_keys_are_not_printed_numbers(label):
    assert is_tex_label_key(label) is True
    assert has_printed_label({"label": label}) is False


@pytest.mark.parametrize(
    "label",
    ["12", "2.7", "A.3", "B1", "3a", "S5", "2.7a", "A12", "IV.3", "C.12", "(12)", "1.2.3", "BK"],
)
def test_printed_numbers_stay_printed(label):
    assert is_tex_label_key(label) is False
    assert has_printed_label({"label": label}) is True


def test_text_with_spaces_is_not_a_label_key():
    # 空白を含む文は label キーではない（題名や文を誤って落とさない）。
    assert is_tex_label_key("Friedmann equation") is False
