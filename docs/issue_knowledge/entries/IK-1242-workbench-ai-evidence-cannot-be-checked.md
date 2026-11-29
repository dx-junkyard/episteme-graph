---
id: IK-1242
title: "AI の指摘の根拠の引用がどこから来たか確かめられない（引用は解析の要約からで、論文の原文への入口が無い）"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/workbench_design.md"
feature_context:
  realizing: "作業台の AI の指摘の根拠を論文で確かめる"
  layers: [learner_experience_b]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: low
    structure: low
    connection: medium
    governance: low
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 information — 逐語の根拠は素材表（題・中心の問い・中心命題）から取られるのに、その出所も素材も画面に無かった。S1 は日本語の引用を論文の原文と取り違えかけた。
generalization:
  level: general
  general_form: "検証可能性を謳う引用の出所が画面から辿れず、利用者が確かめられない"
pattern: last-mile-missing
discovery:
  perspective: [symptom_report]
  note: "S1・S2 の報告。"
resolution:
  perspective: [carry_through]
  note: "GET /papers/{id}/summary と指摘カードの「この論文の要約を見る」で中心の問い・中心命題と、引用がこの要約から取られている事実文を出す。"
  landed_in:
    - "backend/api/routes/workbench.py"
    - "frontend/public/js/workbench.js"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "論文の原文の該当箇所（章）への移動は作っていない（学習画面に論文を直接開く URL が無い）"
related: []
view_of: []
history: []
---

## 課題

AI の指摘の根拠の引用がどこから来たか確かめられない（引用は解析の要約からで、論文の原文への入口が無い）

## 発見の観点

S1・S2 の報告。

## 解決の観点

GET /papers/{id}/summary と指摘カードの「この論文の要約を見る」で中心の問い・中心命題と、引用がこの要約から取られている事実文を出す。

## 一般化

検証可能性を謳う引用の出所が画面から辿れず、利用者が確かめられない（型 `last-mile-missing`）。材料は goal_loop 第 1 周の学生ペルソナの使い込み（uxsim/runs/goal_loop/r1/）。
