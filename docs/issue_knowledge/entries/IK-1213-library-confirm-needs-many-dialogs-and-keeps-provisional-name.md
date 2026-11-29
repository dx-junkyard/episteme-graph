---
id: IK-1213
title: "共通部品の確定が概念 1 回 + 結び付きごとに 1 回のダイアログになり、仮の名前のまま確定できる"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/shared_library_vision_design.md"
  - "docs/features/concept_registry_design.md"
feature_context:
  realizing: "候補の共通部品を確かめて確定する"
  layers: [concept_registry, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [decomposition]
    connection: [none]
    governance: [review]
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
    統制軸 review — 「名前を直してください」は文で言うだけで確定の操作が強制せず、仮の名前のまま確定された（T2-6）。構造軸 decomposition — 1 つの判断（この部品はこれらの論文の同じもの）が概念とリンク n 本の別々の確定に割れていた。
generalization:
  level: repo_pattern
  general_form: "規則を文で言うだけで操作が強制せず、1 つの判断が複数の確認に割れている"
pattern: completion-defined-by-proxy
discovery:
  perspective: [symptom_report]
  note: "T1 がパワースペクトルの定義で確認ダイアログを 6 回押し、確認文が支持論文 5 本のうち 3 本しか挙げないことを記録した。"
resolution:
  perspective: [required_argument, first_class_state]
  note: "POST /entries/{id}/confirm-with-links: 名前（仮の名前の候補では必須）・外さなかった結び付きを 1 回で確定し decision_context（basis knowledge_library.confirm_with_links）を記帳。/review の確定も仮の名前では 422。ダイアログは支持論文を全部挙げ、詳細の生 JSON は畳み、由来は題名で出す。"
  landed_in:
    - "backend/api/routes/library.py"
    - "backend/core/decision_context.py"
    - "frontend/public/js/admin-library-tools.js"
    - "frontend/public/js/admin.js"
  verification:
    methods: [guardrail]
    unverified:
      - "実 DB への確定の書き込み（読み取り専用の規律のため未実施）"
      - "画面での目視（反映前）"
related: []
view_of: []
history: []
---

## 課題

共通部品の確定が概念 1 回 + 結び付きごとに 1 回のダイアログになり、仮の名前のまま確定できる。教師・学生のペルソナが実物の開発スタックで使い込んだ所見（goal_loop r1）から起票した。

## 発見の観点

T1 がパワースペクトルの定義で確認ダイアログを 6 回押し、確認文が支持論文 5 本のうち 3 本しか挙げないことを記録した。

## 解決の観点

POST /entries/{id}/confirm-with-links: 名前（仮の名前の候補では必須）・外さなかった結び付きを 1 回で確定し decision_context（basis knowledge_library.confirm_with_links）を記帳。/review の確定も仮の名前では 422。ダイアログは支持論文を全部挙げ、詳細の生 JSON は畳み、由来は題名で出す。

## 一般化

規則を文で言うだけで操作が強制せず、1 つの判断が複数の確認に割れている。
