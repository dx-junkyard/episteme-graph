---
id: IK-1327
title: "知識の空間から手法・攻略の型のカードを開くと、通ってきた論文と手順を渡さず「この論文での使われ方」が落ちた"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "知識の空間で論文から手法へ移り、手法のカードを開く"
  layers: [frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [target]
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
    接続軸 target — カードは文脈 {document_id, step} を受けて論文での手順と根拠の文を出せるのに、空間は MethodCard.open に空の文脈を渡していた（openTarget）。移動のたびに「どの論文から来たか」を捨てていた。担当 A が線ごとに open（document_id・step_ref）を足したので、画面は移り先に控えて渡す。処理・構造・統制の軸は見たが要素なし。
generalization:
  level: general
  general_form: "画面から画面へ移るとき、移り先が受けられる文脈（どの対象から来たか）を渡さないと、移り先は一般の説明に縮退する"
pattern: context-lost-across-execution-boundary
discovery:
  perspective: [trace_walk, symptom_report]
  note: "ペルソナがカードの API を直接呼んで、document_id と step を渡せば論文での手順が出ることを確かめ、空間の呼び出しと突き合わせた。"
resolution:
  perspective: [carry_through, single_point_fix]
  note: "一覧の行・図の点から移るとき、その線の open を移り先の文脈として控え、「カードを開く」で document_id と step（= step_ref）を渡す。無ければ通ってきた直近の論文を document_id として渡す。図を広げる・戻すでは保つ。"
  principles: []
  landed_in:
    - "frontend/public/js/knowledge-space.js"
    - "docs/manual/teacher/30-admin-knowledge-space.md"
    - "backend/tests/test_knowledge_space_ui_static.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "画面は担当 B のハーネス（開発 DB から組んだ本物の DTO をそのまま流す）で確かめた。開発スタックの実機（稼働中の API に担当 A のバックエンドを載せた状態）では未確認"
      - "攻略の型のカードは document_id を受けても今は使わない（method-card.js は手法のカードにだけ文脈を使う）。カード側で使うかは担当 C の持ち分"
      - "カードの画面（method-card.js）に文脈が実際に出ることは、ハーネスではカードを差し替えたので見ていない"
related: []
view_of: []
history: []
---

## 課題

論文から手法へ移ってカードを開くと、カードは論文を知らず、その論文での手順と文が出なかった。

## 発見の観点

カードの API と空間の呼び出しを 1 本の経路で辿った。

## 解決の観点

線が持つ文脈を移り先まで運ぶ。

## 一般化

「どこから来たか」は移動のたびに捨てず、移り先が受けられる形で控えて渡す。
