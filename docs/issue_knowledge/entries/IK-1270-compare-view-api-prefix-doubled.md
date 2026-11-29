---
id: IK-1270
title: "比較画面が apiFetch に /api 付きのパスを渡し、/api/api/… で SPA の HTML が返り本文が読めない"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/paper_pair_compare_design.md"
feature_context:
  realizing: "2 本の論文の式・記号・手続きを並べ、同じ道具と違う道具を突き合わせる"
  layers: [graph_review, concept_registry]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [contract]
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
    接続軸 contract — admin.js の apiFetch は API='/api' を前置する。新しいモジュールは /api/admin/... を渡していた。
generalization:
  level: general
  general_form: "部品の単体確認では、呼び出し側の前提（前置される接頭辞）が見えず、実機の経路で初めて壊れる"
pattern: last-mile-missing
discovery:
  perspective: [symptom_report]
  note: >-
    goal_loop 第 2 周のペルソナ（S2・T1）が是正の反映後の実機で比較画面を使った所見。
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: >-
    指揮者が /admin/... に直し、全管理モジュールの apiFetch のパスを検査する guardrail を新設した。
  landed_in: [frontend/public/js/admin-paper-compare.js, backend/tests/test_admin_api_fetch_path_guardrails.py]
  verification:
    methods: [guardrail]
    unverified: ["教訓: DTO を page.route で差し込み fetch を直接注入した単体の撮影では、実際の apiFetch を通らないので見えなかった"]
related: []
view_of: []
history: []
---

## 課題

症状: モーダルの本文が赤字の JSON 解析エラーだけになった。

## 発見の観点

実機（稼働中の管理画面）で操作した。

## 解決の観点

設計書 paper_pair_compare_design.md §8 の追補を参照。

## 一般化

frontmatter の general_form を参照。
