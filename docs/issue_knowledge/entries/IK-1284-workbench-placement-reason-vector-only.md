---
id: IK-1284
title: "作業台で論文が置かれた理由が「ベクトルで近い」だけで、信じてよいか判断できない"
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
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: medium
    connection: medium
    governance: low
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 information — 置き方は近さのラベルしか持たず、判断の手がかりになる語を記録していなかった。
generalization:
  level: general
  general_form: "自動判定の結果だけを見せ、根拠の手がかりを残さない"
pattern: last-mile-missing
discovery:
  perspective: [reproduction]
  note: "goal_loop 第 2 周の学生ペルソナ（S2・S3）が、是正を反映した実機で使って見つけた。"
resolution:
  perspective: [single_point_fix]
  note: "計算のとき、ノードの説明と論文の中心命題に共通する英字の語を記録し、置き方の行に添える（埋め込み・LLM なし）。"
  landed_in:
    - "backend/core/workbench/fit.py"
    - "backend/api/routes/workbench.py"
    - "frontend/public/js/workbench.js"
  verification:
    methods: [guardrail]
    unverified:
      - "反映後の実機での確認は未実施"
related: []
view_of: []
history: []
---

## 課題

作業台で論文が置かれた理由が「ベクトルで近い」だけで、信じてよいか判断できない

## 発見の観点

第 2 周の学生ペルソナの使い込み（uxsim/runs/goal_loop/r2/）。

## 解決の観点

計算のとき、ノードの説明と論文の中心命題に共通する英字の語を記録し、置き方の行に添える（埋め込み・LLM なし）。

## 一般化

自動判定の結果だけを見せ、根拠の手がかりを残さない（型 `last-mile-missing`）。
