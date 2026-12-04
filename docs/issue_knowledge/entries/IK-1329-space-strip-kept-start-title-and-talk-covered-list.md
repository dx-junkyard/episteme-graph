---
id: IK-1329
title: "知識の空間の上の帯の題が出発点のままで、対話の窓が右の一覧を覆い、対話に通ってきた場所が渡らなかった"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "知識の空間で、いまどこに立っているかを示し、対話と一覧を同時に読めるようにする"
  layers: [frontend_admin_ui]
classification:
  axes:
    processing: [logic]
    structure: [decomposition]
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
    処理軸 logic — 上の帯の題を open() で 1 回だけ設定し、移動で更新しなかった。移っても一覧のスクロール位置が残り、いまの点の名前が見えなかった。構造軸 decomposition — 対話の窓を画面に固定した浮き窓にしていたため、右の列（一覧）と同じ場所を取り合って覆った。対話の要求は中心しか送らず、通ってきた場所が材料に入らなかった（担当 A が trail を受けるようにした）。接続・統制の軸は見たが要素なし。
generalization:
  level: general
  general_form: "移動する画面で、現在地の表示を開いたときの値で固定し、補助の窓を本体と同じ場所に浮かせると、利用者は自分がどこに居るかを見失う"
pattern: last-mile-missing
discovery:
  perspective: [symptom_report]
  note: "ペルソナの画面写真で、題が出発の論文のまま・対話の窓が一覧の下半分を覆っていることを確かめた。"
resolution:
  perspective: [single_point_fix, representation_change]
  note: "帯の題を「出発: 〜 ／ いま: 〜」にして移動のたびに更新。移ったら一覧を頭から見せる。対話の窓は右の列の中（一覧の下）に開き、一覧は縮んでスクロールできる。対話の要求に trail（古い順）を足す。図の枠の大きさが変わったら描き直す。"
  principles: []
  landed_in:
    - "frontend/public/js/knowledge-space.js"
    - "frontend/public/css/knowledge-space.css"
    - "docs/manual/teacher/30-admin-knowledge-space.md"
    - "backend/tests/test_knowledge_space_ui_static.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "画面は担当 B のハーネス（開発 DB から組んだ本物の DTO をそのまま流す）で確かめた。開発スタックの実機（稼働中の API に担当 A のバックエンドを載せた状態）では未確認"
      - "狭い画面（860px 未満の縦並び）での対話の窓と一覧の高さの配分は見ていない"
      - "対話の応答は自作の応答で流した（要求の本文に trail が入ることだけを確かめた）"
related: []
view_of: []
history: []
---

## 課題

移っても上の帯の題が出発の論文のままで、対話の窓が一覧の下半分を覆った。対話は中心しか知らず、来た道を「無い」と答えた。

## 発見の観点

ペルソナの画面写真を見た。

## 解決の観点

現在地を移動のたびに描き直し、窓を一覧と同じ列に並べる。

## 一般化

移動する画面は「出発」と「いま」を両方示し、補助の窓は本体を覆わない列に置く。
