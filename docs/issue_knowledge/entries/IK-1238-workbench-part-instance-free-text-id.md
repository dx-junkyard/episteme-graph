---
id: IK-1238
title: "部品の現れ方が式を指さない（自由記入の欄・存在しない ID が通る・カードに内部 ID が出る）"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/workbench_design.md"
feature_context:
  realizing: "作業台の部品に、論文の中の式を現れ方として結ぶ"
  layers: [learner_experience_b, frontend_learning_ui]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [contract]
    governance: [none]
  axis_confidence:
    processing: high
    structure: low
    connection: medium
    governance: low
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 input_handling — 「式の番号など（任意）」が自由記入で、store は element_id の実在を検査しなかった。接続軸 contract — 現れ方の element_id は解析の式の ID を指す契約なのに、入口がそれを選ばせず、表示は ID をそのままチップに出した。
generalization:
  level: general
  general_form: "参照の ID を自由入力で受け、実在を検査せず、内部 ID をそのまま表示する"
pattern: unchecked-type-contract-at-boundary
discovery:
  perspective: [reproduction, data_inspection]
  note: "S2 が JSON から内部 ID を写して入力し、カードに eq_tex_b88 が出た。S1 は番号が分からず日本語で書いた。"
resolution:
  perspective: [explicit_contract, guardrail_fix]
  note: "paper_elements.py が論文の式・理論モジュールの一覧（表示ラベル・LaTeX・章）を返し、画面は論文を選ぶとそこから選ぶピッカーにした。ルートは式・モジュールの ID を実在検査（無ければ 422）。DTO は解決できた現れ方に表示ラベルと LaTeX を添え、内部 ID の形の文字列は出さない。"
  landed_in:
    - "backend/core/workbench/paper_elements.py"
    - "backend/api/routes/workbench.py"
    - "frontend/public/js/workbench.js"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "KaTeX の描画は CDN に届かない環境で未確認"
related: []
view_of: []
history: []
---

## 課題

部品の現れ方が式を指さない（自由記入の欄・存在しない ID が通る・カードに内部 ID が出る）

## 発見の観点

S2 が JSON から内部 ID を写して入力し、カードに eq_tex_b88 が出た。S1 は番号が分からず日本語で書いた。

## 解決の観点

paper_elements.py が論文の式・理論モジュールの一覧（表示ラベル・LaTeX・章）を返し、画面は論文を選ぶとそこから選ぶピッカーにした。ルートは式・モジュールの ID を実在検査（無ければ 422）。DTO は解決できた現れ方に表示ラベルと LaTeX を添え、内部 ID の形の文字列は出さない。

## 一般化

参照の ID を自由入力で受け、実在を検査せず、内部 ID をそのまま表示する（型 `unchecked-type-contract-at-boundary`）。材料は goal_loop 第 1 周の学生ペルソナの使い込み（uxsim/runs/goal_loop/r1/）。
