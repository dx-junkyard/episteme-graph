---
id: IK-1252
title: "論文層がノードごとに式の本体を複製し、縮退スナップショットの無い旧 run でグラフ取得が生成ログを丸ごと読む（IK-1207 の残り）"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/theory_module_layer_design.md"
  - "docs/features/graph_paper_layer_design.md"
feature_context:
  realizing: "グラフレビューの論文層・グラフを読み出す"
  layers: [graph_review, graph_paper_layer]
classification:
  axes:
    processing: [resource]
    structure: [representation]
    connection: [none]
    governance: [budget]
  axis_confidence:
    processing: high
    structure: high
    connection: medium
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    ノードの equations に LaTeX・平文・説明の本体を毎回入れていた。旧 run の縮退判定と式の記録の読み出しが全 stage を読んでいた。
generalization:
  level: repo_pattern
  general_form: "同じ本体を参照ごとに複製する表現と、使わない部分まで読む読み出しが重なると応答とメモリが膨らむ"
pattern: external-budget-exceeded
discovery:
  perspective: [data_inspection]
  note: >-
    goal_loop r1 のペルソナ（T1・T2・S2・S3）の実物での使い込みと、開発 DB の読み取りでの DTO の実測。
resolution:
  perspective: [representation_change, order_and_budget]
  note: >-
    式の本体はトップの equations 表に 1 回、ノードは {equation_id, role} の参照に（画面と SA層解決器は表から引き旧形も読む）。旧 run の縮退判定は生成ログを nodes/edges を除いて SQL で読み、式の記録の読み出しは equation_semantics の 1 stage だけ。実測: 論文層 f5c8189d 1.34→1.06MB、bf2204b2 1.80→1.49MB。
  landed_in:
    - "backend/core/graph_paper_layer/builder.py"
    - "backend/core/assistant_context/resolvers/graph_review.py"
    - "backend/api/routes/theory_components.py"
    - "frontend/public/js/admin-graph-review.js"
  verification:
    methods: [scratch_db, guardrail]
    unverified:
      - "最大の論文（06b3d852）での応答サイズは測っていない"
      - "ノードごとの claims / evidence の複製は残る"
related: [IK-1207]
view_of: []
history: []
---

## 課題

論文層がノードごとに式の本体を複製し、縮退スナップショットの無い旧 run でグラフ取得が生成ログを丸ごと読む（IK-1207 の残り）。ノードの equations に LaTeX・平文・説明の本体を毎回入れていた。旧 run の縮退判定と式の記録の読み出しが全 stage を読んでいた。

## 発見の観点

goal_loop r1 のペルソナの使い込み（uxsim/runs/goal_loop/r1/T1・T2・S2・S3）と、開発 DB の読み取りでサーバの外から関数を呼んだ DTO の実測。

## 解決の観点

式の本体はトップの equations 表に 1 回、ノードは {equation_id, role} の参照に（画面と SA層解決器は表から引き旧形も読む）。旧 run の縮退判定は生成ログを nodes/edges を除いて SQL で読み、式の記録の読み出しは equation_semantics の 1 stage だけ。実測: 論文層 f5c8189d 1.34→1.06MB、bf2204b2 1.80→1.49MB。

## 一般化

同じ本体を参照ごとに複製する表現と、使わない部分まで読む読み出しが重なると応答とメモリが膨らむ
