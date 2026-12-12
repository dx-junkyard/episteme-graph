---
id: IK-1411
title: "論文の順の式チップを押すと共通の部品に結ぶ画面が開き、式の全体・日本語の説明に届かなかった"
status: resolved
recorded_at: 2026-12-11
resolved_at: 2026-12-11
sources:
  - "AGENTS.md"
  - "docs/features/graph_paper_layer_design.md"
feature_context:
  realizing: "論文の順から、読みたい式の全体と二層説明に 1 手で届く"
  layers: [graph_review, graph_paper_layer]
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
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 information — 論文層の DTO は式ごとに LaTeX 全体と説明（explanation）を持っていたが、式チップの押下は結ぶ画面（登録作業）に配線され、詳細を描く経路が無かった。
generalization:
  level: general
  general_form: "表示に要る素材は応答に載っているのに、押した先が別の作業の画面に配線されていて利用者が素材に届かない"
pattern: available-but-unwired
discovery:
  perspective: [symptom_report]
  note: "S1・S3 が式チップを押して「共通の部品に結ぶ」画面に着き、説明に届かなかった（B3）。"
resolution:
  perspective: [explicit_contract]
  note: >-
    式チップの既定を右ペインの式の詳細（式の全体を EGMath で・定める記号・説明・論文での場所（章 ID）・この式を使う手順・理論モジュール）にし、結ぶのは詳細の中のボタンにした。新 API なし。
  landed_in:
    - "frontend/public/js/admin-graph-review.js"
    - "backend/tests/test_graph_review_paper_equation_detail.py"
  verification:
    methods: [guardrail]
    unverified:
      - "画面での押下の確認（反映前に作業を区切ったため未実施）"
related: []
view_of: []
history: []
---

## 課題

論文の順の式チップを押すと共通の部品に結ぶ画面が開き、式の全体・日本語の説明に届かなかった。

## 発見の観点

S1・S3 が式チップを押して「共通の部品に結ぶ」画面に着き、説明に届かなかった（B3）。

## 解決の観点

式チップの既定を右ペインの式の詳細（式の全体を EGMath で・定める記号・説明・論文での場所（章 ID）・この式を使う手順・理論モジュール）にし、結ぶのは詳細の中のボタンにした。新 API なし。

## 一般化

表示に要る素材は応答に載っているのに、押した先が別の作業の画面に配線されていて利用者が素材に届かない。
