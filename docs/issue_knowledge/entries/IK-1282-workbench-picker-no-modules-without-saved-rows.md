---
id: IK-1282
title: "作業台の論文ピッカーで、理論モジュールの保存行が無い教材は 0 件となり、理由が出ない"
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
    接続軸 information — 構成図は読み時に組み立てるが、ピッカーは保存行だけを読むので、保存の段を走らせていない教材が空に見えた。
generalization:
  level: general
  general_form: "派生物の保存行が無いことを、事実を言わずに空として見せる"
pattern: upstream-loss-masked-downstream
discovery:
  perspective: [reproduction]
  note: "goal_loop 第 2 周の学生ペルソナ（S2・S3）が、是正を反映した実機で使って見つけた。"
resolution:
  perspective: [single_point_fix]
  note: "保存行が無ければ FACT_NO_SAVED_MODULES を出す（読み時の組み立ては IK-1207 の規律で行わない）。"
  landed_in:
    - "backend/api/routes/workbench.py"
    - "backend/core/workbench/schema.py"
  verification:
    methods: [guardrail]
    unverified:
      - "反映後の実機での確認は未実施"
related: []
view_of: []
history: []
---

## 課題

作業台の論文ピッカーで、理論モジュールの保存行が無い教材は 0 件となり、理由が出ない

## 発見の観点

第 2 周の学生ペルソナの使い込み（uxsim/runs/goal_loop/r2/）。

## 解決の観点

保存行が無ければ FACT_NO_SAVED_MODULES を出す（読み時の組み立ては IK-1207 の規律で行わない）。

## 一般化

派生物の保存行が無いことを、事実を言わずに空として見せる（型 `upstream-loss-masked-downstream`）。
