---
id: IK-1241
title: "AI の反例・対立する枠の本文にプロンプト内の論文の番号（D5・D7）がそのまま出る"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/workbench_design.md"
feature_context:
  realizing: "作業台の AI の指摘を読み、どの論文のことか分かる"
  layers: [learner_experience_b]
classification:
  axes:
    processing: [wording]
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
    接続軸 information — 素材表の持ち手（D1…）はプロンプトの中だけの番号なのに、AI の文に混ざったまま保存・表示された。持ち手→題の写像は material が持っていたが、保存の前に通す口が無かった。
generalization:
  level: general
  general_form: "内部でだけ意味を持つ番号が、生成文を通って利用者の画面に漏れる"
pattern: id-namespace-conflated
discovery:
  perspective: [reproduction]
  note: "S1・S2 の画面と challenges の statement_body に D5・D23 が出ていた。"
resolution:
  perspective: [single_point_fix]
  note: "material.replace_handles を反例役と対立する枠の保存の前に通す（表示経路ごとに直さない）。素材表に無い持ち手は推測しない。"
  landed_in:
    - "backend/core/workbench/material.py"
    - "backend/core/workbench/challenger.py"
    - "backend/core/workbench/rival.py"
  verification:
    methods: [guardrail]
    unverified:
      - "保存済みの古い指摘は対応表が無いので置き換わらない"
  principles:
    - principle: route-all-surfaces-through-one-point
      use: extracted
      note: "持ち手→題の置き換えを、反例役と対立する枠の保存の前の 1 箇所に置いた"
related: []
view_of: []
history: []
---

## 課題

AI の反例・対立する枠の本文にプロンプト内の論文の番号（D5・D7）がそのまま出る

## 発見の観点

S1・S2 の画面と challenges の statement_body に D5・D23 が出ていた。

## 解決の観点

material.replace_handles を反例役と対立する枠の保存の前に通す（表示経路ごとに直さない）。素材表に無い持ち手は推測しない。

## 一般化

内部でだけ意味を持つ番号が、生成文を通って利用者の画面に漏れる（型 `id-namespace-conflated`）。材料は goal_loop 第 1 周の学生ペルソナの使い込み（uxsim/runs/goal_loop/r1/）。
