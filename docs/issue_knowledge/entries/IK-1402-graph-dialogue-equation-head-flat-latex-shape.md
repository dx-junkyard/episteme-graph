---
id: IK-1402
title: "対話の材料の式が、読み手の入力の形の食い違いで本文を失い、表示ラベルの短い頭出しだけになった"
status: resolved
recorded_at: 2026-12-11
resolved_at: 2026-12-11
sources:
  - "docs/features/graph_dialogue_review_design.md §19"
feature_context:
  realizing: "グラフ全体の AI 対話に、論文の式を本文（右辺まで）付きで渡す"
  layers: [graph_review, deliberation_w]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [contract]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: high
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 contract — 式の読み手 equation_latex_snippet はネスト形（source_extraction.latex）を読むのに、_equation_head は平たい {latex: …} を渡し、空が返って表示ラベルの頭出し（40 字ほど）に落ちた。例外も警告も出ない。
generalization:
  level: general
  general_form: "読み手の期待する入力の形と渡す形が食い違い、読み手が黙って空を返して、より貧しい代替に落ちる"
pattern: unchecked-type-contract-at-boundary
discovery:
  perspective: [symptom_report, data_inspection]
  note: "研究者役に AI が「式の先頭しか示されていません」と答えた（LQG 周回 C2）。digest の head を読むと LaTeX の本文が無く、表示ラベルの頭出しだけだった。"
resolution:
  perspective: [explicit_contract]
  note: >-
    _equation_head が読み手の読むネスト形 {source_extraction: {latex}} で渡す。あわせて _EQUATION_LATEX_CHARS 90→240・_MAX_EQUATION_BLOCK_CHARS 4000→8000（コード定数）。
  landed_in:
    - "backend/core/deliberation/graph_dialogue.py"
    - "backend/tests/test_graph_dialogue_equations.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実機の LLM 応答（live 呼び出しをしていない）"
      - "予算を広げたことによる 1 ターンのプロンプトの長さの実測"
related: []
view_of: []
history: []
---

## 課題

対話の材料「この論文の式」の各行が、式の本文を持たず、表示ラベルの短い頭出しだけになっていた。AI は「式の先頭しか示されていません」と答えた。

## 発見の観点

digest の各行の head を読み、LaTeX 本文が空で頭出しに落ちていることを確かめ、読み手が読むキーの形との食い違いを突き合わせた。

## 解決の観点

読み手が読む形で渡し（境界の形を揃え）、本文が入る幅に上限を広げた。

## 一般化

既存の読み手を呼ぶときは、読み手が読む入力の形で渡す。黙って空を返す読み手は、形の食い違いを貧しい代替で隠す。
