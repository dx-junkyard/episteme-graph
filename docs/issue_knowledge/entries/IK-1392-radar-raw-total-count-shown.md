---
id: IK-1392
title: "論文レーダーと分野購読の検索結果の上に arXiv の該当件数が生の数字で出ていた"
status: resolved
recorded_at: 2026-12-10
resolved_at: 2026-12-10
sources:
  - "docs/features/paper_radar_design.md §28"
feature_context:
  realizing: "起点の論文に近い論文を arXiv から取り、読む人が次の 1 本を自分で選べる一覧にする"
  layers: [paper_radar]
classification:
  axes:
    processing: [wording]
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
    処理軸 wording — 該当件数を数字のまま連結して表示していた（挙動は正しい）。件数そのものは読む人の判断材料にならず、要るのは網が広すぎるかどうかだけ。ほかの軸は要素なし。
generalization:
  level: repo_pattern
  general_form: "外部検索の該当件数を数字のまま表示し、読む人が網の広さを判断できない"
pattern: rule-enforced-per-surface
discovery:
  perspective: [symptom_report, invariant_audit]
  note: "total 127408 / 949 / 435 / 2024 が画面に出ていた（設計の数値の規律 PD4 / PR2 は候補の点数だけを禁じていた）。"
resolution:
  perspective: [single_point_fix, canonical_source]
  note: >-
    search.total_scope_note を正本に、すべて / 一部 / ごく一部 の 3 段の事実文（total_note）にし、両画面は total を描かない。API の total は後方互換で残す。
  landed_in:
    - "backend/core/paper_discovery/search.py"
    - "backend/core/paper_discovery/radar.py"
    - "frontend/public/js/admin-paper-radar.js"
    - "frontend/public/js/admin-paper-discovery.js"
  verification:
    methods: [guardrail]
    unverified:
      - "画面の実機表示（ブラウザで開いていない）"
      - "引用グラフ検索の経路（total_note を付けていない）"
related: []
view_of: []
history: []
---

## 課題

「該当件数: 127408」が出ていた。

## 発見の観点

total 127408 / 949 / 435 / 2024 が画面に出ていた（設計の数値の規律 PD4 / PR2 は候補の点数だけを禁じていた）。（所見は uxsim/runs/lqg_loop/r1/ の S1_A / S2_A / S3_A）

## 解決の観点

段階の事実文にする。

## 一般化

外部検索の該当件数を数字のまま表示し、読む人が網の広さを判断できない。
