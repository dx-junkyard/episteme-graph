---
id: IK-1362
title: "部品の一覧で下絵の選択肢を押すと、強調が押した行ではなく別の行のボタンに掛かった"
status: resolved
recorded_at: 2026-12-05
resolved_at: 2026-12-05
sources:
  - "docs/features/method_cards_design.md"
feature_context:
  realizing: "部品の一覧で下絵の選択肢を切り替え、選んだ値を強調して見本を描き直す"
  layers: [frontend_admin_ui]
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
    処理軸 logic — 押下時の処理が強調を切り替える対象の行を、ループで最後に代入された変数から引いていたため、押した行ではなく最後に作った
    行のボタンを対象にした。構造・接続・統制の軸は見たが要素なし（単一の処理の誤り）。
generalization:
  level: general
  general_form: "操作の対象を、操作した要素そのものではなく、繰り返しの中で最後に代入された変数から決める"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [boundary_walk]
  note: "開発スタックの画面で選択肢の値を順に押し、押した値の強調が行ごとに切り替わるかを記録した。"
resolution:
  perspective: [single_point_fix]
  note: "選択肢 1 つの行を関数に切り出し、強調の切り替えをその行の中に閉じた。"
  landed_in:
    - "frontend/public/js/admin-plates-gallery.js"
  verification:
    methods: [docker_e2e]
    unverified:
      - "キーボード操作で選択肢を切り替えたときの強調"
related: []
view_of: []
history: []
---

## 課題

選択肢が 2 行ある下絵で値を押すと、絵は描き直されるが、強調が押した行に掛からなかった（`approx_window` の `shape=periodic`、
`split_parts` の `join=product` で記録）。

## 発見の観点

実機の画面で値を順に押し、行ごとの強調を記録した。

## 解決の観点

対象を変数ではなく操作した要素の行に結んだ。歩き直しで、押した値だけがその行で強調されることを見た。

## 一般化

frontmatter の general_form のとおり。
