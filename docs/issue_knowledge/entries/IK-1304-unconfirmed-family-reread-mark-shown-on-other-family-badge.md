---
id: IK-1304
title: "族の読み直しが未確定の候補の印が、別の族の絵柄のバッジに付く"
status: resolved
recorded_at: 2026-11-30
resolved_at: 2026-11-30
sources:
  - "docs/features/method_cards_design.md"
feature_context:
  realizing: "構成図の札の主役のバッジに、手順の型の印を重ねる"
  layers: [graph_review]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [none]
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
    処理軸 logic — 札の印は「主役の族の手順がすべて同じ型」で決めていたが、型がその族のものかを見ていなかった。候補は族を変えない決まりなので、別の族の型を読んだ候補では絵柄（解析の族）と印（読んだ族の型）が食い違った。構造・接続・統制の軸は見たが要素なし。
generalization:
  level: general
  general_form: "未確定の読み替えを一部の表示にだけ先に反映し、確定待ちの表示と食い違わせる"
pattern: completion-defined-by-proxy
discovery:
  perspective: [trace_walk]
  note: "実機の API で、族の読み直しを含む候補の手順を持つ部品の DTO を確定の前後で見比べた。"
resolution:
  perspective: [single_point_fix]
  note: >-
    札の印は、型が主役の族のものであるときだけ付ける（builder の 1 箇所）。確定すれば族が変わり、印も付く。
  principles: []
  landed_in:
    - "backend/core/theory_modules/builder.py"
    - "backend/tests/test_method_kinds_dto.py"
  verification:
    methods: [guardrail, docker_e2e, reproduction_rerun]
    unverified:
      - "手順の行の印（候補は別の族の型でも輪郭で出す。行には「解析では◯◯の操作」の文が並ぶ）の読まれ方"
related: []
view_of: []
history: []
---

## 課題

解析では「正規化」、読み取りでは「定義 › 形を仮定して置く」の候補を持つ部品で、正規化の絵柄のバッジに「仮」の印が付いた。

## 発見の観点

確定の前後の DTO を並べて読んだ。

## 解決の観点

builder の判定に条件を足し、テストで固定した。

## 一般化

frontmatter の general_form のとおり。
