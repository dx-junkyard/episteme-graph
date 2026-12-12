---
id: IK-1361
title: "下絵を DOM に付く前の要素に描くため、寸法を測る処理が空振りし、カードの中で数式が枠から切れた"
status: resolved
recorded_at: 2026-12-05
resolved_at: 2026-12-05
sources:
  - "docs/features/method_cards_design.md"
feature_context:
  realizing: "手法のカードの下絵の中で、数式を枠に収め、同じ役の文字の大きさをそろえる"
  layers: [frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [condition]
    governance: [ordering]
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
    接続軸 condition — 寸法を測る処理は「要素が DOM に付いて寸法が出ている」ことを前提にしていたが、その前提が描画の呼び出し側から
    渡らず、未接続の要素でも測った結果をそのまま採っていた。統制軸 ordering — カードの部品は組み立ててから DOM に付けるので、描画と
    測定の順序が前提と逆になった。一覧の画面では付いた要素に描くので症状が出なかった。処理軸・構造軸は見たが要素なし。
generalization:
  level: general
  general_form: "表示の寸法に依存する処理を、表示される前の段で一度だけ行い、表示された後にやり直す口が無い"
pattern: context-lost-across-execution-boundary
discovery:
  perspective: [data_inspection]
  note: "開発スタックでカードを開き、下絵の数式が枠から切れ、同じ型の一覧の見本では切れていないことを撮影で比べた。"
resolution:
  perspective: [explicit_contract, order_and_budget]
  note: >-
    描画の側で未接続を検知し、付いて寸法が出たときに測り直す（ResizeObserver、無い環境は数フレームの再試行）。付いた後に呼べる口 refit を足し、
    カードの部品は付けた後に呼ぶ。
  landed_in:
    - "frontend/public/js/method-card-sketch.js"
    - "frontend/public/js/method-card.js"
  verification:
    methods: [docker_e2e]
    unverified:
      - "ResizeObserver の無い環境"
      - "学習画面・知識の空間からカードを開いたときの表示"
related: []
view_of: []
history: []
---

## 課題

カードは部品を組み立ててから DOM に付けるので、下絵は付く前の要素に描かれる。数式を枠に収める処理と同じ役の文字をそろえる処理は
寸法が 0 のまま空振りし、カードの中で式が切れた。

## 発見の観点

実物の撮影（カードの中と一覧の見本の比較）。

## 解決の観点

測る処理を「付いた後に何度でもやり直せる」形にした（手法のカードの設計書 §24.5・§24.7）。数式の長いカードが幅 1440 と 760 で枠に
収まることを開発スタックで確かめた。

## 一般化

frontmatter の general_form のとおり。
