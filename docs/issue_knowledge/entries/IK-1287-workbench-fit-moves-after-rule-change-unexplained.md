---
id: IK-1287
title: "作業台で、枠も範囲も変えていないのに計算し直すと配置が動き、理由が出ない（判定の規則を更新したため）"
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
    connection: [version]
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
    接続軸 version — 記録が判定の規則の版と範囲を持たないので、前回との差の原因（規則の更新・範囲の変化）を言い分けられなかった。
generalization:
  level: general
  general_form: "派生物の生成規則の版を記録せず、規則の更新による変化を利用者の操作の結果に見せる"
pattern: stale-derivative-served
discovery:
  perspective: [reproduction, data_inspection]
  note: "goal_loop 第 3 周の学生ペルソナ（S2）が新しい論文 2 本の追加後に使い、保存済みの当てはまりの記録と突き合わせた。"
resolution:
  perspective: [single_point_fix]
  note: "記録に rule_version と範囲の論文を刻み、前回と違えば差の事実文で言う。同じ入力なら同じ結果になることをテストで固定した。"
  landed_in:
    - "backend/core/workbench/fit.py"
    - "backend/core/workbench/schema.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "反映後の実機での確認は未実施"
related: []
view_of: []
history: []
---

## 課題

作業台で、枠も範囲も変えていないのに計算し直すと配置が動き、理由が出ない（判定の規則を更新したため）

## 発見の観点

第 3 周の学生ペルソナの使い込み（uxsim/runs/goal_loop/r3/）。

## 解決の観点

記録に rule_version と範囲の論文を刻み、前回と違えば差の事実文で言う。同じ入力なら同じ結果になることをテストで固定した。

## 一般化

派生物の生成規則の版を記録せず、規則の更新による変化を利用者の操作の結果に見せる（型 `stale-derivative-served`）。
