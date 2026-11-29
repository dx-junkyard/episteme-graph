---
id: IK-1247
title: "「近い構造」が汎用の工程名の重なりだけで物理的に無関係な論文の組（どの起点にも現れるハブ）を出す"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/theory_module_layer_design.md"
  - "docs/features/graph_paper_layer_design.md"
feature_context:
  realizing: "理論モジュールの近い構造を論文間で示す"
  layers: [graph_review]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [meaning]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    近い構造の判定が工程の型の重なりだけで、記号・式の対応を見ていなかった。
generalization:
  level: repo_pattern
  general_form: "代理信号（形の一部の一致）だけで関係を宣言すると、無関係な組が関係として提示される"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [symptom_report, data_inspection]
  note: >-
    goal_loop r1 のペルソナ（T1・T2・S2・S3）の実物での使い込みと、開発 DB の読み取りでの DTO の実測。
resolution:
  perspective: [explicit_contract, guardrail_fix]
  note: >-
    工程の型の共有に加え、共有する記号（添字付き等の特徴的な記号でコーパスでありふれていないもの）か式の骨格（equation_skeleton・自明/一般形を除く）の一致を最低 1 つ要求し、根拠（共通する記号・同じ形の式）を DTO と画面に出す。実測: Horndeski の 3 本が L_2〜L_5・α_K で結ばれ、FoG・2 ループ起点のハブ「A Universal Ratio…」は消えた。2 ループ RSD（4ab24c55）は理論モジュールの保存行が無いため照合対象外（再解析で照合可）。
  landed_in:
    - "backend/core/theory_modules/related.py"
    - "backend/core/library/structural_matches.py"
    - "backend/tests/test_theory_module_identity.py"
  verification:
    methods: [scratch_db, guardrail]
    unverified:
      - "2 ループ RSD ⇄ FoG の Π^[n] 基底の対は保存行が無く確かめられていない"
related: [IK-1207]
view_of: []
history: []
---

## 課題

「近い構造」が汎用の工程名の重なりだけで物理的に無関係な論文の組（どの起点にも現れるハブ）を出す。近い構造の判定が工程の型の重なりだけで、記号・式の対応を見ていなかった。

## 発見の観点

goal_loop r1 のペルソナの使い込み（uxsim/runs/goal_loop/r1/T1・T2・S2・S3）と、開発 DB の読み取りでサーバの外から関数を呼んだ DTO の実測。

## 解決の観点

工程の型の共有に加え、共有する記号（添字付き等の特徴的な記号でコーパスでありふれていないもの）か式の骨格（equation_skeleton・自明/一般形を除く）の一致を最低 1 つ要求し、根拠（共通する記号・同じ形の式）を DTO と画面に出す。実測: Horndeski の 3 本が L_2〜L_5・α_K で結ばれ、FoG・2 ループ起点のハブ「A Universal Ratio…」は消えた。2 ループ RSD（4ab24c55）は理論モジュールの保存行が無いため照合対象外（再解析で照合可）。

## 一般化

代理信号（形の一部の一致）だけで関係を宣言すると、無関係な組が関係として提示される
