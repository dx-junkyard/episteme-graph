---
id: IK-1277
title: "式の形が違う「同じものの別の書き方」を共通の部品に結ぶ経路が API にしか無く、ライブラリが育たない"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/shared_library_vision_design.md"
  - "docs/features/graph_paper_layer_design.md"
feature_context:
  realizing: "論文の式を共通ライブラリの部品に教員が結ぶ"
  layers: [graph_review, concept_registry]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [assignment]
  axis_confidence:
    processing: medium
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    機械の照合（骨格）は形の違う同じ式を結べず、人が結ぶ同一性リンク作成 API に画面の入口が無かった。
generalization:
  level: repo_pattern
  general_form: "機械が拾えない関係を人が記帳する API があっても、画面の入口が無ければ記帳は起きない"
pattern: available-but-unwired
discovery:
  perspective: [symptom_report]
  note: >-
    goal_loop 第 3 周。指揮者が教師の立場で API から結ぶと、ライブラリの部品が 4 本の論文にまたがった。
resolution:
  perspective: [single_point_fix]
  note: >-
    グラフレビューの式の項・部品の「共通ライブラリ」区画・論文の順の式の印に「共通の部品に結ぶ…」を足した。
    確定済みの部品を検索して式と並べ、理由（必須）付きで既存 API に候補として記録し、同じ画面で確定も押せる。
    結んだ後は論文層（shared_parts）を読み直す。新しい書き込み経路は作っていない。
  landed_in:
    - "frontend/public/js/admin-graph-review.js"
    - "backend/core/help_kb/admin_ui_anchors.py"
    - "docs/manual/teacher/26-admin-graph-review.md"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "確定の操作は実機で押していない（候補として記録するところまで）"
related: [IK-1246]
view_of: []
history: []
---

## 課題

式の形が違う同じ式を、教員が画面から共通の部品に結べなかった。

## 発見の観点

goal_loop 第 3 周の所見と、指揮者の API での試行。

## 解決の観点

グラフレビューの式の項から、既存の同一性リンク API を呼ぶ小さな画面を開けるようにした。

## 一般化

機械が拾えない関係を人が記帳する API があっても、画面の入口が無ければ記帳は起きない。
