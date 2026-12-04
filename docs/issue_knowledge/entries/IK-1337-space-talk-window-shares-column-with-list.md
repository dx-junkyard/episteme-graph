---
id: IK-1337
title: "知識の空間の対話の窓を一覧と同じ列に積んだため、開くと一覧が押し縮められ、移った先の中身が読めなかった"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "知識の空間（グラフレビューから開く、種類をまたいで 1 つ先をたどる画面）"
  layers: [frontend_admin_ui, graph_review]
classification:
  axes:
    processing: [none]
    structure: [decomposition]
    connection: [none]
    governance: [none]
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
    構造軸 decomposition — 右の列 1 本に一覧と対話の窓を縦に積む割り付けで、どちらかを広げると他方が縮む。第 1 周で窓を図の上から列の中へ移したが、同じ列の中なので一覧は 300px ほどに縮んだ。広い画面では列を分けないと再発する。処理・接続・統制は見たが要素なし。
generalization:
  level: general
  general_form: "1 つの領域に 2 つの読み物を積むと、片方を開くたびに他方が読めなくなる"
pattern: last-mile-missing
discovery:
  perspective: [symptom_report]
  note: "第 2 周の再演（P4 #9・P2 N4・P1 N2）で、1440×900 で窓の下の一覧が読めないと全員が指摘した。"
resolution:
  perspective: [representation_change]
  note: "横 1200px 以上では、対話の窓を一覧の隣の 3 つ目の列にする（右の列を display: contents で解いて格子に直接置く）。開閉で ks-talk-open を切り替え、図の寸法を取り直す。狭い画面は従来の積み方。"
  principles: []
  landed_in:
    - "frontend/public/css/knowledge-space.css"
    - "frontend/public/js/knowledge-space.js"
    - "backend/tests/test_knowledge_space_ui_static.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "開発 DB から組んだ DTO をハーネス（Playwright・1440×900）で描き、対話を開いたまま移動して一覧の最後のまとまりまで読めることを見た。開発スタックの実機では未確認"
related: []
view_of: []
history: []
---

## 課題

対話の窓が一覧を押し縮めた。

## 発見の観点

第 2 周の再演（P4 #9・P2 N4・P1 N2）で、1440×900 で窓の下の一覧が読めないと全員が指摘した。

## 解決の観点

広い画面では列を分ける。

## 一般化

並べて読むものは、同じ領域に積まず並べる。
