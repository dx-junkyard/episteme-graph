---
id: IK-1316
title: "知識の空間の対話の材料が画面より狭く、画面に出ている文や通ってきた論文を AI が「無い」と言った"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "知識の空間（グラフレビューから開く、種類をまたいで 1 つ先までたどる面）"
  layers: [graph_review, rag_chat]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [information]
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
    接続軸 information — 材料は種類・名前・1 行の説明・関係の名前だけで、線の文・通ってきた場所が渡っていなかった。中心が移ると候補が移動先の 1 つ先に縛られた。処理軸 logic — 発話の全文を 1 つの問い合わせにして照合したため、長い日本語の文が 2 文字の重なりに落ちて無関係な点に当たった。
generalization:
  level: general
  general_form: "画面が見せている文脈を、AI への材料の組み立てが別の経路で作り直すと、材料が画面より狭くなる"
pattern: context-lost-across-execution-boundary
discovery:
  perspective: [reproduction]
  note: "ペルソナが画面に出ている μ・Σ の文や逐語を尋ねると、AI が見当たらないと答えた。「ループ」がリープフロッグに当たった。"
resolution:
  perspective: [carry_through]
  note: "talk の要求に trail（通ってきた場所・新しい方から 8 個・索引に無いものは捨てる）を足して候補に入れ、1 つ先の候補には線の文を出所の種別つきで材料に入れる。検索は発話を語（ASCII の語・漢字カタカナの連なり）に割って完全一致・部分一致だけで照合し、全体の照合を後に並べる。"
  principles: []
  landed_in:
    - "backend/core/knowledge_space/talk.py"
    - "backend/core/knowledge_space/search.py"
    - "backend/api/routes/knowledge_space.py"
  verification:
    methods: [guardrail]
    unverified:
      - "日本語 ⇄ 英語・別名の橋は無い（論文の題・英語の部品名には語の照合でも届かない）"
      - "画面が trail を送る配線は担当 B"
      - "実際の LLM の応答は確かめていない（偽の turn だけ）"
related: []
view_of: []
history: []
---

## 課題

知識の空間の対話で、画面に出ている論文の文や、さっき通ってきた論文について尋ねると、AI が見当たらないと答えた。

## 発見の観点

ペルソナが画面に出ている μ・Σ の文や逐語を尋ねると、AI が見当たらないと答えた。「ループ」がリープフロッグに当たった。

## 解決の観点

talk の要求に trail（通ってきた場所・新しい方から 8 個・索引に無いものは捨てる）を足して候補に入れ、1 つ先の候補には線の文を出所の種別つきで材料に入れる。検索は発話を語（ASCII の語・漢字カタカナの連なり）に割って完全一致・部分一致だけで照合し、全体の照合を後に並べる。

## 一般化

画面と対話を並べる面では、画面の状態（通ってきた場所・表示中の文）を材料の候補として明示的に渡す。
