---
id: IK-1365
title: "下絵の数式入りの文字が折り返しの規則を通らずブラウザ任せになり、語の途中（「視／線」）で折れた"
status: resolved
recorded_at: 2026-12-05
resolved_at: 2026-12-05
sources:
  - "docs/features/method_cards_design.md"
feature_context:
  realizing: "小さな絵の中の札を、語の途中で折らずに枠へ収める"
  layers: [frontend_admin_ui, frontend_learning_ui]
classification:
  axes:
    processing: [none]
    structure: [responsibility]
    connection: [contract]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: high
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    構造軸 responsibility — 文字の欄の折り返しの規則（開き括弧の直後・区切りの直前・熟語の途中で折らない）は、文字だけの札を組む経路にしか
    置かれておらず、数式を含む塊を組む別の経路は折り返しを描画側の既定に任せていた。接続軸 contract — 「札はこの規則で折る」という
    約束が、数式を含む札には掛かっていなかった。処理・統制の軸は見たが要素なし。
generalization:
  level: general
  general_form: "表示の規則を一方の組み立て経路にだけ置き、もう一方の経路は既定の振る舞いに任せるため、規則が片方にしか効かない"
pattern: rule-enforced-per-surface
discovery:
  perspective: [data_inspection, symptom_report]
  note: "4 周目の伏せた画像の評価で、学生役と教員役の両方が注記の「視線」が「視」と「線」に割れていると指摘した。"
resolution:
  perspective: [canonical_source, single_point_fix]
  note: >-
    数式を含む塊の地の文も、文字の欄と同じ切れ目の判定で決める。規則上よい切れ目の間を折らない小片にしてつなぎ、そこでだけ折れるようにした。
  landed_in:
    - "frontend/public/js/method-card-sketch.js"
  verification:
    methods: [reproduction_rerun, docker_e2e]
    unverified:
      - "よい切れ目が 1 つも無い長い地の文（1 片のまま字を小さくして収める）の読みやすさ"
      - "切れ目の判定が文字の欄と数式を含む札で同じ関数を通ることを固定する検査（置いていない）"
related: [IK-1364]
view_of: []
history: []
---

## 課題

`named:yamamoto-estimator` の下絵の注記が「視」と「線の角度」で折れた。文字の欄の折り返しの規則は文字だけの札にしか掛かっておらず、
数式を含む札の地の文はブラウザの折り返しに任されていた。

## 発見の観点

伏せた画像による学生役・教員役の評価（4 周目）。

## 解決の観点

同じ切れ目の判定を数式を含む札にも通した（手法のカードの設計書 §24.6「4〜6 周目の直し」）。5 周目の評価でこの所見は再び挙がらず、
6 周目の直しの後に絵のあるカード 86 枚を幅 2 通りで開いて数式のはみ出しが無いことを見た。

## 一般化

frontmatter の general_form のとおり。
