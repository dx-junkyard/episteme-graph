---
id: IK-1413
title: "同名の章（Transition amplitudes）が 2 つあり、該当箇所の行き先と見出しが区別できなかった"
status: resolved
recorded_at: 2026-12-11
resolved_at: 2026-12-11
sources:
  - "AGENTS.md"
  - "docs/features/graph_paper_layer_design.md"
feature_context:
  realizing: "部品から論文での該当箇所へ送り、どの章かを読み手が見分ける"
  layers: [graph_review, graph_paper_layer]
classification:
  axes:
    processing: [none]
    structure: [representation]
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
    構造軸 representation — 章の同定は章 ID で行っていたが、表示は見出しの文字列だけで、同名の章を見分けられず、式の無い概観の章が先に並んだ。
generalization:
  level: general
  general_form: "同じ表示名を持つ別の対象を、表示名だけで並べて読み手が取り違える"
pattern: same-name-different-referents
discovery:
  perspective: [symptom_report]
  note: "S2 が Z_C の該当箇所で同名の 2 行を見て、概観の章へ飛んだ（B3）。"
resolution:
  perspective: [single_point_fix]
  note: >-
    paperSectionTitles が同名の章に親の章の見出し（無ければ何番目か）を添え、該当箇所は式が実際に在る章を先に並べる。章へ送るのは章 ID で引く showPaperSection の 1 関数。
  landed_in:
    - "frontend/public/js/admin-graph-review.js"
    - "backend/tests/test_theory_architecture_ui_static.py"
  verification:
    methods: [guardrail]
    unverified:
      - "画面での目視（未実施）"
related: []
view_of: []
history: []
---

## 課題

同名の章（Transition amplitudes）が 2 つあり、該当箇所の行き先と見出しが区別できなかった。

## 発見の観点

S2 が Z_C の該当箇所で同名の 2 行を見て、概観の章へ飛んだ（B3）。

## 解決の観点

paperSectionTitles が同名の章に親の章の見出し（無ければ何番目か）を添え、該当箇所は式が実際に在る章を先に並べる。章へ送るのは章 ID で引く showPaperSection の 1 関数。

## 一般化

同じ表示名を持つ別の対象を、表示名だけで並べて読み手が取り違える。
