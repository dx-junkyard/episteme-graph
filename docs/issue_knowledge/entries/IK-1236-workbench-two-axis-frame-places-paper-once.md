---
id: IK-1236
title: "2 軸の枠で論文が 1 ノードにしか置かれず、升目の空きが見えない・偽の空き地が出る（置き方の一意制約が論文単位）"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/workbench_design.md"
feature_context:
  realizing: "作業台で 2 つの軸の枠を作り、論文の無い升目（研究の空き地）を見つける"
  layers: [learner_experience_b, migrations_db]
classification:
  axes:
    processing: [none]
    structure: [representation]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: high
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    構造軸 representation — workbench_frame_placements が UNIQUE(frame_id, document_id) で、論文 × 軸の置き方を表せなかった。軸は並べ方の向きとして画面にあるのに、データは 1 配置しか持てず、交点が表現できない。
generalization:
  level: general
  general_form: "多次元の分類を 1 次元の一意制約で持ち、交差の情報を表せない"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [reproduction]
  note: "S2 が 2 軸 10 領域の枠で当てはまりを計算し、論文が 1 本ずつ 1 領域にしか置かれないことを見た。"
resolution:
  perspective: [representation_change, canonical_source]
  note: "migration 104 で axis_key を足し一意制約を (frame_id, document_id, axis_key) に。軸の決め方の正本を fit.node_axis_keys、読み手は fit.effective_placements（論文×軸でいちばん新しい行）に一本化し、画面は 2 軸の升目と軸ごとのはみ出しを描く。"
  landed_in:
    - "backend/db/104_workbench_placement_axis.sql"
    - "backend/core/workbench/fit.py"
    - "backend/core/workbench/store.py"
    - "frontend/public/js/workbench.js"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "migration 104 を実 DB に適用していない"
      - "画面は差し替えた応答で歩いた（実 API は再ビルド前）"
related: []
view_of: []
history: []
---

## 課題

2 軸の枠で論文が 1 ノードにしか置かれず、升目の空きが見えない・偽の空き地が出る（置き方の一意制約が論文単位）

## 発見の観点

S2 が 2 軸 10 領域の枠で当てはまりを計算し、論文が 1 本ずつ 1 領域にしか置かれないことを見た。

## 解決の観点

migration 104 で axis_key を足し一意制約を (frame_id, document_id, axis_key) に。軸の決め方の正本を fit.node_axis_keys、読み手は fit.effective_placements（論文×軸でいちばん新しい行）に一本化し、画面は 2 軸の升目と軸ごとのはみ出しを描く。

## 一般化

多次元の分類を 1 次元の一意制約で持ち、交差の情報を表せない（型 `information-dropped-as-unrepresentable`）。材料は goal_loop 第 1 周の学生ペルソナの使い込み（uxsim/runs/goal_loop/r1/）。
