---
id: IK-1323
title: "攻略の型のカードが「何も手放さない」と「論文によって変わります」を並べ、論文ごとの手放したもの・使った手法を出さなかった"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/attack_pattern_library_design.md"
feature_context:
  realizing: "攻略の型のカードで、型の一般の値と論文ごとの値を見分けて読む"
  layers: [frontend_admin_ui, graph_review]
classification:
  axes:
    processing: [wording]
    structure: [none]
    connection: [meaning]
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
    接続軸 meaning — カードの手放すもの・実現する手法は型の一般の値で、論文の読み取りの値（concession_kind・使った手順の手法）とは別の
    意味なのに、同じ見出しの下で区別なく出た（空間・グラフレビューは論文の値を出すので食い違って見えた）。処理軸 wording — 論文によって
    変わる型でカードの値に「典型」と添えず、「何も手放さない」と並んで矛盾に読めた。構造・統制の軸は見たが要素なし。
generalization:
  level: repo_pattern
  general_form: "型の一般の値と事例ごとの値を同じ見出しで出すと、事例の画面と食い違って見える"
pattern: same-name-different-referents
discovery:
  perspective: [symptom_report]
  note: "P4（入門者）がカードと空間の「現れる論文」「実現する手法」の食い違い、P3 が空間とグラフレビューの手放すものの食い違いを報告した。"
resolution:
  perspective: [carry_through]
  note: >-
    カードの「現れる論文」の各行に、その論文の読み取り自身の手放したもの（カードの値は出さない）と使った手順から引いた手法を添える。
    論文によって変わる型ではカードの値に「典型: 」を添える。2 本の論文の比較の手放すものも、読み取り自身の値を優先する。
  principles: []
  landed_in:
    - "backend/core/attack_patterns/derive.py"
    - "frontend/public/js/method-card.js"
    - "docs/manual/teacher/26-admin-graph-review.md"
  verification:
    methods: [guardrail]
    unverified:
      - "空間側の値（担当 A）と実データで突き合わせていない"
related: [IK-1317]
view_of: []
history: []
---

## 課題

攻略の型のカードは、手放すもの・実現する手法を型の一般の値だけで出し、論文ごとの値を出さなかった。論文によって変わる型では
「何も手放さない」と「論文によって変わります」が並び、どちらなのか読めなかった。

## 発見の観点

同じ攻略の型を、カード・空間・グラフレビューで読み比べた。

## 解決の観点

一般の値と論文ごとの値を見出しで分け、論文ごとの値は現れる論文の行に運ぶ。

## 一般化

型の一般の値と事例の値は、同じ見出しの下に並べない。
