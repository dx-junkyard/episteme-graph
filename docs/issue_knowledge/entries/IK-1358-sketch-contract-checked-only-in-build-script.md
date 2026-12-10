---
id: IK-1358
title: "下絵の欄・選択肢・個数の検査が同梱の組み立てスクリプトにだけあり、保存の経路は検査しなかった"
status: resolved
recorded_at: 2026-12-05
resolved_at: 2026-12-05
sources:
  - "docs/features/method_cards_design.md"
feature_context:
  realizing: "手法のカードの下絵の仕様を、同梱・教員の編集・AI の原案のどこから来ても同じ決まりで保存する"
  layers: [concept_registry]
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
    構造軸 responsibility — 欄と選択肢の決まりを守る責任が、保存のモデルではなく作る側の 1 つの道具に置かれていた。接続軸 contract — 契約に
    合わない仕様（型に無い欄・語彙外の選択肢・個数の範囲外）が保存の境界で止まらず、描画まで届き得た。処理軸・統制軸は見たが要素なし。
generalization:
  level: general
  general_form: "仕様の決まりを作る側の道具だけが検査し、ほかの書き込み経路は同じ決まりを通らない"
pattern: rule-enforced-per-surface
discovery:
  perspective: [inventory]
  note: "下絵の仕様を書き込む経路（同梱の組み立て・教員の編集・AI の原案）を並べ、どこで契約が検査されるかを見た。"
resolution:
  perspective: [canonical_source, explicit_contract]
  note: >-
    契約による検査を 1 箇所に置き、保存のモデルがそれを呼ぶ。同梱の組み立てもその検査を通る。配列の個数と整数の範囲も契約に書いて同じ検査で見る。
    読み時には検査しない（既存の行を読めなくしない）。
  principles:
    - principle: route-all-surfaces-through-one-point
      use: extracted
      note: "全経路が通る保存のモデルに規則を置いた。新しい書き込み経路が迂回できないことを走査する検査までは置いていない。"
  landed_in:
    - "backend/core/method_cards/sketch_contract.py"
    - "backend/core/method_cards/schema.py"
    - "backend/scripts/build_method_card_seed.py"
    - "backend/tests/test_method_card_sketch_contract.py"
  verification:
    methods: [guardrail]
    unverified:
      - "教員の編集画面・AI の原案から契約に合わない下絵を送ったときの実機の表示"
related: [IK-1356]
view_of: []
history: []
---

## 課題

下絵の欄・選択肢の検査は同梱の組み立てスクリプトだけが行い、サーバ側のモデルは型名しか閉じていなかった。

## 発見の観点

書き込み経路ごとの検査の有無の列挙。

## 解決の観点

保存のモデルを唯一の検査点にした（手法のカードの設計書 §24 SK4）。同梱の全カードが検査を通ることを確かめてから入れた。

## 一般化

frontmatter の general_form のとおり。
