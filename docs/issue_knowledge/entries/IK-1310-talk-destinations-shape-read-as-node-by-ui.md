---
id: IK-1310
title: "知識の空間の対話で、行き先の候補のボタンの文字が空になった（行き先の包みを点そのものとして読んでいた）"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "対話の応答が返した行き先の候補を、押せるボタンとして並べる"
  layers: [frontend_admin_ui, cycle_verification]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [contract]
    governance: [completion]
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
    接続軸 contract — 応答の行き先は「点と理由の組」で返るが、画面は組そのものを点として読み、名前と種類が空になった。
    統制軸 completion — 画面と対話の API を別々の担当が同時に作り、画面の確認は画面の担当が自分で作った偽の応答（行き先が点そのものの形）
    だけで行われ、本物の応答を画面に流す確認が残っていた。処理・構造の軸は見たが要素なし。
generalization:
  level: general
  general_form: "前段と後段を同時に別々に作り、後段を自作の偽の出力で確かめると、偽の出力の形が契約とずれていても気づけない"
pattern: contract-changed-one-side
discovery:
  perspective: [reproduction]
  note: "開発スタックで検証用の教員アカウントから対話を 1 往復だけ実際に送り、画面写真で候補のボタンが空の点線の箱になっているのを見た。静的なテストと偽の応答のハーネスは通っていた。"
resolution:
  perspective: [single_point_fix]
  note: "画面は行き先の組から点を取り出して描く。点の参照が無い項目は並べない。"
  principles: []
  landed_in:
    - "frontend/public/js/knowledge-space.js"
  verification:
    methods: [docker_e2e]
    unverified:
      - "AI が応答を返せなかったとき（縮退）の候補の並びは、実機では起こしていない（単体のテストと偽の応答でだけ確かめた）"
related: []
view_of: []
history: []
---

## 課題

知識の空間の対話の窓で、AI の応答に付く行き先の候補が、文字の無い点線の小さな箱として出た。理由の文だけが並び、
どこへ行く候補なのかが読めなかった。

## 発見の観点

実機で対話を 1 往復だけ送り、画面写真を見た。

## 解決の観点

画面の 1 か所で、行き先の組から点を取り出す。

## 一般化

同時に別々に作った前段と後段は、後段の担当が作った偽の出力ではなく、前段の本物の出力を後段に流して確かめる。
偽の出力を使うなら、契約の例（設計書の応答例）をそのまま貼る。
