---
id: IK-1218
title: "サーバに届かない間、ライブラリの一覧が「エントリがありません」・候補が見出しだけに見える"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/shared_library_vision_design.md"
  - "docs/features/concept_registry_design.md"
feature_context:
  realizing: "ライブラリを開いて登録を確かめる"
  layers: [concept_registry, frontend_admin_ui]
classification:
  axes:
    processing: [logic]
    structure: [none]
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
    処理軸 logic — 取得失敗（!res.ok）を空の一覧と同じ戻り値に倒し、候補の取得失敗は区画を空にしていた。
generalization:
  level: repo_pattern
  general_form: "取得の失敗を空の結果と同じ表示にする"
pattern: failure-reported-as-success
discovery:
  perspective: [symptom_report]
  note: "T1 が api-server 停止中に開き、登録が消えたと誤解しかけた。"
resolution:
  perspective: [single_point_fix]
  note: "一覧・候補・一望の取得失敗は「読み込めませんでした（登録が消えたわけではありません）」の事実文を出す。論文名を最も薄い色から主色・太字に。"
  landed_in:
    - "frontend/public/js/admin.js"
    - "frontend/public/js/admin-library-tools.js"
    - "frontend/public/css/styles.css"
  verification:
    methods: [guardrail]
    unverified:
      - "サーバを止めた状態での画面の目視"
related: []
view_of: []
history: []
---

## 課題

サーバに届かない間、ライブラリの一覧が「エントリがありません」・候補が見出しだけに見える。教師・学生のペルソナが実物の開発スタックで使い込んだ所見（goal_loop r1）から起票した。

## 発見の観点

T1 が api-server 停止中に開き、登録が消えたと誤解しかけた。

## 解決の観点

一覧・候補・一望の取得失敗は「読み込めませんでした（登録が消えたわけではありません）」の事実文を出す。論文名を最も薄い色から主色・太字に。

## 一般化

取得の失敗を空の結果と同じ表示にする。
