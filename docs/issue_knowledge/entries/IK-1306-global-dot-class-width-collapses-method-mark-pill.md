---
id: IK-1306
title: "管理画面の共通の .dot の固定幅が効いて、2 文字の型の印が名前に重なる"
status: resolved
recorded_at: 2026-12-02
resolved_at: 2026-12-02
sources:
  - "docs/features/method_cards_design.md"
feature_context:
  realizing: "手法のカードと一覧で、型の印を名前の前に出す"
  layers: [graph_review]
classification:
  axes:
    processing: [logic]
    structure: [decomposition]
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
    構造軸 decomposition — 部品ごとの見た目の規則が名前で分かれておらず、管理画面の共通の CSS に同じクラス名 .dot（幅 7px 固定）があり、カード側の .dot は min-width だけを指定していたので、幅が 7px に固定されて 2 文字の印が外にはみ出した。処理軸は指定の漏れ。接続・統制の軸は見たが要素なし。
generalization:
  level: general
  general_form: "別の部品が同じ短いクラス名を持ち、片方の固定値が他方に効く"
pattern: same-name-different-referents
discovery:
  perspective: [trace_walk]
  note: "実機で、印が「n次」の型を親に持つカードを画像で見た。1 文字の印では気づかなかった。"
resolution:
  perspective: [single_point_fix]
  note: >-
    カード側の規則で width: auto と margin を明示した。
  principles: []
  landed_in:
    - "frontend/public/css/method-card.css"
    - "backend/tests/test_method_names_ui_static.py"
  verification:
    methods: [guardrail, docker_e2e, reproduction_rerun]
    unverified:
      - "学習画面でカードを出す場合（Phase 4）に同じ衝突が無いこと"
related: []
view_of: []
history: []
---

## 課題

印が 2 文字の型（「n次」「⟨⟩」など）で、印のピルの文字が名前の先頭に重なった。Phase 2 から在った。

## 発見の観点

実機の画面を歩き、画像で見た。

## 解決の観点

1 箇所の修正とテストでの固定。

## 一般化

frontmatter の general_form のとおり。
