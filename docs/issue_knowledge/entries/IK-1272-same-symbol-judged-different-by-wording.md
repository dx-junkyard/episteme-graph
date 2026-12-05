---
id: IK-1272
title: "同じ量の記号（f・Π^[n]）が、定義の文の言い回しが違うだけで「同じ記号・別の意味の可能性」に入る"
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
    処理軸 logic — 両方に定義の文があるだけで「別の意味の可能性」にしていた。式と散文・別の側面の説明でも同じ判定になった。
generalization:
  level: general
  general_form: "言い回しの違いを意味の違いの根拠にし、同じものを最も弱い言い方で見せる"
pattern: threshold-reused-across-regimes
discovery:
  perspective: [symptom_report]
  note: >-
    goal_loop 第 2 周のペルソナ（S2・T1）が是正の反映後の実機で比較画面を使った所見。
resolution:
  perspective: [single_point_fix]
  note: >-
    断片を定義の文として数えず、食い違う材料（添字の無い記号で散文どうし・主な語が重ならない）があるときだけ「別の意味の可能性」。ほかは「両方にある（定義の書き方は異なります）」。
  landed_in: [backend/core/paper_compare/compare.py, backend/core/paper_compare/schema.py]
  verification:
    methods: [guardrail, scratch_db]
    unverified: ["4 組以外の論文の組"]
related: []
view_of: []
history: []
---

## 課題

症状: 4ab24c55 × c795b2cf で f と Π^[n]_ij が別の意味の可能性と表示された（是正後は M だけが残る）。

## 発見の観点

実機（稼働中の管理画面）で操作した。

## 解決の観点

設計書 paper_pair_compare_design.md §8 の追補を参照。

## 一般化

frontmatter の general_form を参照。
