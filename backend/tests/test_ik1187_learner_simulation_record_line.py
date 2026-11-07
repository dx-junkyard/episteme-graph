"""IK-1187: 学生向けの一行の検証シミュレーション由来の文は「どんな実行で・何の値を何の値と比べたか」と SB1 の固定文を言う。

sim-sandbox E-0018: 「この内容には検証の記録があります（M_max の出力を記載値と比べ、相対差 0.45%。…）」を、学生と AI が
「論文の最大質量（15 回の学習の信用区間）が検証された」かどうか読み分けられなかった。
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in (str(ROOT / "backend"), str(ROOT / "backend" / "api")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.simulation_bridge import quantity, schema  # noqa: E402

COMPARED = [{"symbol": r"M_\mathrm{max}", "reference_value": 2.062, "obtained_value": 2.0713812,
             "relative_diff": 0.004549, "unit": "M☉", "axis": "reference", "obtained_kind": "theory"}]
CONDITION = "入力 Gamma=2.0, K=235.0, dr=0.005, eps_c_max=5000.0, eps_c_min=100.0, n_points=40.0"


def _scope(**kw):
    import routes.doubt as doubt

    base = {"condition": CONDITION, "domain": "理論モジュール『L_TOV』",
            "precision": quantity.precision_text(COMPARED), "system": schema.NO_WIRING_SYSTEM_LABEL,
            "recorded_by": "teacher-uuid", "compared": COMPARED}
    base.update(kw)
    return doubt._scope_out(base)


def _line(status="indirectly_supported", **kw):
    import routes.doubt as doubt

    return doubt._learner_fact_line("claim", status, [_scope(**kw)])


def test_no_wiring_line_fixed_wording():
    assert _line() == (
        "この内容には検証シミュレーションの記録があります（配線なし（模擬観測は理論の出力そのもの）の実行 1 回で、M_max の出力 2.07138 M☉ を"
        "論文の記載値 2.062 M☉ と比べ、相対差 0.45%。記録された条件: " + CONDITION + "）。"
        "シミュレーションの一致は検証ではなく、分析の妥当性の候補にとどまります。"
    )


def test_wired_line_names_the_wiring():
    line = _line(system="ガウス雑音 σ=0.05")
    assert "（配線『ガウス雑音 σ=0.05』の実行 1 回で、" in line
    assert "配線なし" not in line


def test_tail_is_the_simulation_screen_fact_sb1():
    """末尾の 1 文は検証シミュレーション画面の固定事実文と同じ定数（文言を 2 か所に書かない）。"""
    assert _line().endswith(schema.FACT_NOT_VERIFICATION)
    for js in ("simulation-lab.js", "admin-simulation-bridge.js"):
        src = (ROOT / "frontend" / "public" / "js" / js).read_text(encoding="utf-8")
        assert f'"{schema.FACT_NOT_VERIFICATION}"' in src, js


def test_values_follow_precision_axis_kt7():
    """一行の数は学生の API に既に出ている precision 軸の数と同じ（数を足さない — KT7）。"""
    line = _line()
    precision = quantity.precision_text(COMPARED)
    nums_line = set(re.findall(r"\d+(?:\.\d+)?", line.split("記録された条件")[0]))
    nums_precision = set(re.findall(r"\d+(?:\.\d+)?", precision)) | {"1"}  # 「実行 1 回」
    assert nums_line <= nums_precision
    assert "teacher-uuid" not in line and "検証の記録があります" not in line


def test_directly_verified_wording_unchanged():
    line = _line(status="directly_verified")
    assert line == f"この内容は「{CONDITION}」の範囲で検証されたと記録されています。"


def test_no_compared_keeps_condition_wording():
    assert _line(compared=None) == f"この内容には検証の記録（記録された条件: 「{CONDITION}」）があります。"


def test_copilot_learner_view_block_carries_new_line():
    """Copilot の [学生に見える一行] は同じ投影の文をそのまま並べる（IK-1177）。"""
    from routes.admin_assistant import LEARNER_VIEW_HEADER, format_learner_view_block

    block = format_learner_view_block({"target_label": "maximum mass", "fact_line": _line()})
    assert block.startswith(LEARNER_VIEW_HEADER)
    assert "出典カードの一行: この内容には検証シミュレーションの記録があります（配線なし（模擬観測は理論の出力そのもの）の実行 1 回で、" in block
    assert block.endswith(schema.FACT_NOT_VERIFICATION)
