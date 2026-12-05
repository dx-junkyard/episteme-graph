---
id: IK-1286
title: "範囲が「選んだ論文」の作業台の枠に、後から読めるようになった論文が入らず、それを知る手段も無い"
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
    structure: low
    connection: medium
    governance: low
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 information — 範囲は本人が決める（WB3）ので自動で広げないのは正しいが、範囲の外に新しい論文がある事実を出していなかった。
generalization:
  level: general
  general_form: "固定した集合の外に増えた要素を、利用者に知らせない"
pattern: last-mile-missing
discovery:
  perspective: [reproduction, data_inspection]
  note: "goal_loop 第 3 周の学生ペルソナ（S2）が新しい論文 2 本の追加後に使い、保存済みの当てはまりの記録と突き合わせた。"
resolution:
  perspective: [single_point_fix]
  note: "範囲外の新しい読める論文を scope_additions と事実文で出し、［範囲に足す］の 1 操作で足せるようにした。差には新しく置けた論文の入った場所を出す。"
  landed_in:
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

範囲が「選んだ論文」の作業台の枠に、後から読めるようになった論文が入らず、それを知る手段も無い

## 発見の観点

第 3 周の学生ペルソナの使い込み（uxsim/runs/goal_loop/r3/）。

## 解決の観点

範囲外の新しい読める論文を scope_additions と事実文で出し、［範囲に足す］の 1 操作で足せるようにした。差には新しく置けた論文の入った場所を出す。

## 一般化

固定した集合の外に増えた要素を、利用者に知らせない（型 `last-mile-missing`）。
