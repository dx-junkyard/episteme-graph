---
id: IK-1343
title: "手法のカードと攻略の行の「原文の根拠」が、大文字小文字や句点だけ違う同じ文を重ねて出し、段落の頭 600 字を切って出した"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/attack_pattern_library_design.md"
feature_context:
  realizing: "読み取りの根拠として論文の原文を見せる"
  layers: [graph_review, frontend_admin_ui]
classification:
  axes:
    processing: [input_handling]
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
    処理軸 input_handling — 重複の判定が文字列の完全一致で、正規化が無かった。接続軸 information — span の ID が範囲を持たず、文の位置が後段に渡らないため、段落の頭に倒れた。
generalization:
  level: repo_pattern
  general_form: "根拠の範囲を位置情報の無い ID から決めると、範囲が取れず段落の頭という代わりの範囲に倒れる"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [data_inspection]
  note: "実 DB の読み取りで span の ID と引用を調べた。"
resolution:
  perspective: [single_point_fix, representation_change]
  note: >-
    sentence_key で文を正規化して重複を除く。span が引けないときは主張の本文と一致する文を探し、無ければ対象の文の周りを窓で切る。
  principles: []
  landed_in:
    - "backend/core/attack_patterns/derive.py"
    - "backend/core/method_cards/projection.py"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "数式を含む段落の窓は KaTeX の描画まで見ていない"
related: []
view_of: []
history: []
---

## 課題

手法のカードと攻略の行の「原文の根拠」が、大文字小文字や句点だけ違う同じ文を重ねて出し、段落の頭 600 字を切って出した。

## 発見の観点

実 DB の読み取りで span の ID と引用を調べた。

## 解決の観点

sentence_key で文を正規化して重複を除く。span が引けないときは主張の本文と一致する文を探し、無ければ対象の文の周りを窓で切る。

## 一般化

根拠の範囲を位置情報の無い ID から決めると、範囲が取れず段落の頭という代わりの範囲に倒れる。
