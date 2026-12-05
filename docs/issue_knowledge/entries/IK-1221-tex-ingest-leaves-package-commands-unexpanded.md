---
id: IK-1221
title: "TeX の取り込みが論文の宣言したパッケージ（physics / tensor）の命令を展開せず、\\qty・\\dd・\\vb・\\tensor が保存済みの式に残る"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/shared_library_vision_design.md §12.7"
feature_context:
  realizing: "arXiv の TeX から式を取り出して保存し、画面と後段の照合で使う"
  layers: [pipeline_a, frontend_admin_ui, frontend_learning_ui]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [meaning]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 input_handling — tex_archive の展開器は論文が \newcommand / \def で定義した 0・1 引数のマクロだけを
    展開し、\usepackage で読み込んだパッケージが定義する命令（physics の \qty(…) のように区切り記号を引数に取る形を
    含む）は対象外だった。接続軸 meaning — 取り込みは「標準の LaTeX」を前提に後段（KaTeX・骨格・プレーン化）へ
    渡すが、実際にはパッケージ依存の命令が混ざり、後段がその意味を知らなかった。live の式 1,969 件中 68 件が該当。
generalization:
  level: repo_pattern
  general_form: "取り込みが原文の拡張（パッケージ・方言）を展開しないまま標準形として保存し、後段の各消費者がその方言を知らずに壊れる"
pattern: upstream-loss-masked-downstream
discovery:
  perspective: [symptom_report, data_inspection]
  note: >-
    T2 が論文での該当箇所で \dds² や \qty[…] の赤字を見た。開発 DB（読み取りのみ）で knowledge_equations の
    命令を集計し、\vb 314・\qty 201・\dd 185・\dv 69・\tensor 51・\pdv 45 回を確認した。
resolution:
  perspective: [canonical_source, representation_change]
  note: >-
    展開規則の正本を src/episteme_graph/agents/tex_package_macros.py に置き（決定論・stdlib）、画面側は同じ規則の
    JS 版（math-macros.js）で保存済みの式も描く。取り込みは論文が physics / physics2 / tensor / braket を
    \usepackage で宣言しているときだけ _clean_equation / _clean_inline_math で展開する（意味が分かる場合に限る）。
    両言語の一致は fixture で固定。
  landed_in:
    - "src/episteme_graph/agents/tex_package_macros.py"
    - "backend/core/document_pipeline/tex_archive.py"
    - "frontend/public/js/math-macros.js"
    - "backend/tests/fixtures/tex_macros/package_macro_cases.json"
    - "backend/tests/test_math_macros_core.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "physics を宣言する論文の再解析は行っていない（取り込み側の展開は単体テストのみ）。再解析すると式の LaTeX が変わり、stable_key の付け直しになり得る"
  principles:
    - principle: route-all-surfaces-through-one-point
      use: consulted
      note: "上流（取り込み）の是正は新規分のため、既存の保存値は全描画経路が通る口で直す"
related: [IK-1220]
view_of: []
history: []
---

## 課題

症状: 保存済みの式に \qty・\dd・\vb・\tensor が残り、KaTeX が描けない。

原因: 取り込みの展開器がパッケージの命令を対象にしていなかった。

## 発見の観点

所見の赤字を、開発 DB の式の命令の集計で確かめた。

## 解決の観点

展開規則の正本を 1 つ置き、描画側と取り込み側（宣言がある論文のみ）の両方から使う。

## 一般化

原文の方言は取り込みで標準形に開くか、少なくとも全消費者が通る口で開く。
