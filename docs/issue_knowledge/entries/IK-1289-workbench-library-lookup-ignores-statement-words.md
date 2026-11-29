---
id: IK-1289
title: "作業台の共通ライブラリの照会が、部品の内容に書いた固有名や結んだ式を照合に使わない"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/workbench_design.md"
feature_context:
  realizing: "作業台で自分の枠に論文を当てはめ、部品を結ぶ"
  layers: [learner_experience_b, frontend_learning_ui]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: low
    connection: medium
    governance: low
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 input_handling — 英字の語の重なりを部品の名前だけから取り、結んだ現れ方の式も照会に渡していなかった。
generalization:
  level: general
  general_form: "照合の入力を一部の欄に限り、利用者が書いた手がかりを落とす"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [reproduction, data_inspection]
  note: "goal_loop 第 3 周の学生ペルソナ（S2）が新しい論文 2 本の追加後に使い、保存済みの当てはまりの記録と突き合わせた。"
resolution:
  perspective: [single_point_fix]
  note: "英字の語は内容からも取り、部品のカードからの照会では結んだ式の LaTeX を式の形の照合に渡す。"
  landed_in:
    - "backend/core/workbench/library_lookup.py"
    - "backend/api/routes/workbench.py"
    - "frontend/public/js/workbench.js"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "反映後の実機での確認は未実施"
related: []
view_of: []
history: []
---

## 課題

作業台の共通ライブラリの照会が、部品の内容に書いた固有名や結んだ式を照合に使わない

## 発見の観点

第 3 周の学生ペルソナの使い込み（uxsim/runs/goal_loop/r3/）。

## 解決の観点

英字の語は内容からも取り、部品のカードからの照会では結んだ式の LaTeX を式の形の照合に渡す。

## 一般化

照合の入力を一部の欄に限り、利用者が書いた手がかりを落とす（型 `information-dropped-as-unrepresentable`）。
