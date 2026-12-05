---
id: IK-1338
title: "知識の空間の検索で、2 文字の重なり 1 組だけの点（「ループ」→「リープフロッグ法」）が出て、説明文の一致が名前の一致と同じ段に並んだ"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "知識の空間（グラフレビューから開く、種類をまたいで 1 つ先をたどる画面）"
  layers: [graph_review, frontend_admin_ui]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — 2 文字の重なりの段が「1 組でも重なれば当てる」で、問い合わせの 2 文字組のごく一部しか重ならない点も出た。部分一致の段は名前・別名と説明文を同じ段に入れていた。検索の札は題を 28 字で切り、分野の点にどの地図かが無かった。構造・接続・統制は見たが要素なし。
generalization:
  level: general
  general_form: "語の重なりで当てる検索は、重なりの割合を見ないと、偶然の字の一致が結果に混じる"
pattern: substring-match-false-positive
discovery:
  perspective: [symptom_report, data_inspection]
  note: "第 2 周の再演（P2 N2・N8）で、検索の結果に字の重なりだけの雑音が混じると指摘された。"
resolution:
  perspective: [single_point_fix]
  note: "2 文字の重なりは問い合わせの 2 文字組の過半が重なるときだけ当てる。名前・別名の部分一致を説明文の部分一致より前の段にする。検索の結果の分野の点に where（分野の名前・領域）を足し、画面は題を 2 行まで折り返す。"
  principles: []
  landed_in:
    - "backend/core/knowledge_space/search.py"
    - "backend/core/knowledge_space/builder.py"
    - "frontend/public/js/knowledge-space.js"
    - "frontend/public/css/knowledge-space.css"
    - "backend/tests/test_knowledge_space_wave2.py"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "日本語と英語の別名の橋（「カットオフ」→ Cutoff の題）はこの是正の外（別名の層が要る）"
related: []
view_of: []
history: []
---

## 課題

検索に字の偶然の一致が混じった。

## 発見の観点

第 2 周の再演（P2 N2・N8）で、検索の結果に字の重なりだけの雑音が混じると指摘された。

## 解決の観点

重なりの割合と、名前か説明かの段を分ける。

## 一般化

部分一致は、どこに当たったかで段を分ける。
