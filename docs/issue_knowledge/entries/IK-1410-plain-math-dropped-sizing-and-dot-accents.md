---
id: IK-1410
title: "キャンバス・帯の平文化が Big を字に残し、ȧ の点・波括弧なしの分数・数式中の l を落としていた"
status: resolved
recorded_at: 2026-12-11
resolved_at: 2026-12-11
sources:
  - "AGENTS.md"
  - "docs/features/graph_paper_layer_design.md"
feature_context:
  realizing: "構成図の札・副題で、理論の式の記号を読める形で見せる"
  layers: [graph_review]
classification:
  axes:
    processing: [input_handling]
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
    処理軸 input_handling — 平文化の正本 plain_math が区切りの大きさの命令（\Big）を命令名ごと字に残し、時間微分の点（\dot）を他の飾りと同じく落とし、\frac12 のような波括弧なしの分数を開けず、数式の中で未定義の \l（\l_P）を扱えなかった。
generalization:
  level: general
  general_form: "数式を平文へ落とす変換が、量そのものを変える記号（時間微分の点）を飾りと同じ扱いで落とし、組版だけの命令を字として残す"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [symptom_report]
  note: "LQG 周回 r1 の 3 名が構成図の札「Big(a/a Big)²」・副題「fracS_Nℏ=frac12」・l_P を報告（B2）。"
resolution:
  perspective: [canonical_source, single_point_fix]
  note: >-
    plain_math の 1 箇所で、サイズ命令を除去・\dot/\ddot を結合文字で残す（NFC）・波括弧なしの分数引数を読む・\l を ℓ にする。KaTeX 側は math-macros.js の MACROS に \l → \ell。保存行は読み時に再計算されるので既存教材もそのまま直る。
  landed_in:
    - "backend/core/theory_modules/schema.py"
    - "frontend/public/js/math-macros.js"
    - "backend/tests/test_graph_review_paper_equation_detail.py"
  verification:
    methods: [guardrail]
    unverified:
      - "開発スタックへの反映と 3 論文の構成図の目視（指揮者が使用量の枠の復帰後に実施）"
      - "知識の空間の点ラベルに $ が残る件（name は平文・label に $ が残る応答を観測。稼働中のプロセスが古い可能性があり、反映後に確かめる）"
related: []
view_of: []
history: []
---

## 課題

キャンバス・帯の平文化が Big を字に残し、ȧ の点・波括弧なしの分数・数式中の l を落としていた。

## 発見の観点

LQG 周回 r1 の 3 名が構成図の札「Big(a/a Big)²」・副題「fracS_Nℏ=frac12」・l_P を報告（B2）。

## 解決の観点

plain_math の 1 箇所で、サイズ命令を除去・\dot/\ddot を結合文字で残す（NFC）・波括弧なしの分数引数を読む・\l を ℓ にする。KaTeX 側は math-macros.js の MACROS に \l → \ell。保存行は読み時に再計算されるので既存教材もそのまま直る。

## 一般化

数式を平文へ落とす変換が、量そのものを変える記号（時間微分の点）を飾りと同じ扱いで落とし、組版だけの命令を字として残す。
