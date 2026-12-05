"""IK-1186: 学習者向けの一行と対象の表示名に TeX（``$N=15$``・``M_\\mathrm{max}``・``$R_{1.4}$``）をそのまま出さない。

正規化は ``simulation_bridge.quantity.learner_display_text`` の 1 か所。学習者向けの台帳の投影（``_learner_wording``）が
表示名・事実の一行・根拠の線の一行・スコープの値に通し、Copilot の「[学生に見える一行]」はその投影をそのまま使う。
本文の TeX 全体は除かない（``$`` と書体命令・空白命令だけ外し、``^{+0.07}`` や ``\\frac`` は残す）。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
for _path in (str(BACKEND), str(BACKEND / "api"), str(ROOT / "src")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

from core.simulation_bridge import quantity as q  # noqa: E402

CLAIM_TEX = (r"Across $N=15$ independent training runs, the inferred neutron star maximum mass is "
             r"$M_\mathrm{max}=2.06^{+0.07}_{-0.09}$ (68% CI).")


@pytest.mark.parametrize("raw,shown", [
    (r"$M_\mathrm{max}$", "M_max"),
    (r"M_\mathrm{max}", "M_max"),
    (r"M_{\rm max}", "M_max"),
    (r"$R_{1.4}$", "R_1.4"),
    (r"\Lambda_{1.4}", "Λ_1.4"),
    (r"$\Lambda_{1.4}$", "Λ_1.4"),
    (r"$N=15$", "N=15"),
    (r"The unenforced $\chi$EFT consistency", "The unenforced χEFT consistency"),
    (r"2.06\,M_\odot", "2.06 M_☉"),
    ("普通の文（記号なし）", "普通の文（記号なし）"),
])
def test_display_text(raw, shown):
    assert q.learner_display_text(raw) == shown


def test_claim_text_keeps_meaningful_tex():
    """本文は論文の原文。``$`` と書体命令だけ外し、上下付きの幅（^{+0.07}_{-0.09}）は残す。"""
    assert q.learner_display_text(CLAIM_TEX) == (
        "Across N=15 independent training runs, the inferred neutron star maximum mass is "
        "M_max=2.06^{+0.07}_{-0.09} (68% CI).")
    assert q.learner_display_text(r"\frac{a}{b}") == r"\frac{a}{b}"


def test_display_matches_quantity_key():
    """表示の形は照合の鍵と同じ量を指す（鍵の規則に寄せる）。"""
    for raw in (r"M_\mathrm{max}", r"$R_{1.4}$", r"\Lambda_{1.4}"):
        assert q.quantity_key(q.learner_display_text(raw)) == q.quantity_key(raw)


def test_no_numbers_added():
    """KT7: 整形は数を足さない（入力に無い数字を出さない）。"""
    for raw in (CLAIM_TEX, r"$R_{1.4}$", r"\Lambda_{1.4}"):
        assert sorted(re.findall(r"\d", q.learner_display_text(raw))) == sorted(re.findall(r"\d", raw))


def test_compared_summary_uses_display_symbol():
    out = q.learner_compared_summary([{"symbol": r"M_\mathrm{max}", "relative_diff": 0.0045, "axis": "reference"}])
    assert out == "M_max の出力を記載値と比べ、相対差 0.45%"


def test_learner_projection_normalizes_label_lines_and_scopes():
    from routes.doubt import _learner_wording

    line = _learner_wording({
        "target_label": CLAIM_TEX,
        "fact_line": r"この内容には検証の記録（記録された条件: 「$R_{1.4}$ < 13 km」）があります。",
        "evidence_lines_fact": r"根拠の線が記帳されています（種類: 外部検証）。研究室の外の実行による確認があります（numpy: $M_\mathrm{max}$ は 2.07）。",
        "verification_status_label": "直接検証の記帳あり",
        "scopes": [{"condition": r"$\Lambda_{1.4}$ < 800"}],
    })
    assert line["target_label"].startswith("Across N=15 ")
    assert "M_max=2.06" in line["target_label"]
    assert "「R_1.4 < 13 km」" in line["fact_line"]
    assert "（numpy: M_max は 2.07）" in line["evidence_lines_fact"]
    assert "根拠の線が記録されています" in line["evidence_lines_fact"]  # 学習者の語の読み替えも従来どおり
    assert line["verification_status_label"] == "直接検証の記録あり"
    assert line["scopes"] == [{"condition": "Λ_1.4 < 800"}]
    for key in ("target_label", "fact_line", "evidence_lines_fact"):
        assert "$" not in line[key] and "\\mathrm" not in line[key]


def test_copilot_block_uses_the_projection():
    import routes.admin_assistant as route_mod
    from routes.doubt import _learner_wording

    block = route_mod.format_learner_view_block(_learner_wording({
        "target_label": CLAIM_TEX, "verification_status_label": "間接的な支持あり",
        "fact_line": "この内容には検証の記録があります（M_max の出力を記載値と比べ、相対差 0.45%）。",
    }))
    assert block.startswith("[学生に見える一行] 対象「Across N=15 independent training runs")
    assert "$" not in block and "\\mathrm" not in block
