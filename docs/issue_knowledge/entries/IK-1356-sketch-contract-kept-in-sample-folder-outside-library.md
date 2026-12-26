---
id: IK-1356
title: "カード専用の絵の部品（下絵）の契約の正本が見本フォルダにあり、部品ライブラリの目録にも載らなかった"
status: resolved
recorded_at: 2026-12-05
resolved_at: 2026-12-05
sources:
  - "docs/features/method_cards_design.md"
  - "docs/features/paper_visual_explainer_design.md"
feature_context:
  realizing: "手法のカードに載せる小さな絵の部品を、ほかの絵の部品と同じ一覧から探して使えるようにする"
  layers: [concept_registry, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [aggregation]
    connection: [information]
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
    構造軸 aggregation — 下絵の型・欄・選択肢の契約の正本が見本の置き場（サーバのイメージに入らない）にあり、型名だけがサーバ側の
    定数に写されていた。同じ事実の定義が 2 か所あり、どちらが正本かがサーバから見えない。接続軸 information — 部品ライブラリの目録は
    図解の絵の型だけから導かれ、下絵の契約がそこへ渡る経路が無かったので、作った部品が一覧に現れなかった。処理軸・統制軸は見たが
    要素なし（描画と見本そのものは正しく動いていた）。
generalization:
  level: general
  general_form: "機能ごとに作った部品の契約が、その機能の作業用の置き場に正本として残り、共通の部品の目録に合流しない"
pattern: duplicate-canonical-sources
discovery:
  perspective: [inventory]
  note: "依頼者の問い（カードの絵に使った部品をライブラリに登録しているか）を受け、同梱カードの絵の手段と目録の型の一覧を並べた。"
resolution:
  perspective: [canonical_source, carry_through]
  note: >-
    契約を backend へ移して唯一の正本とし、見本フォルダの写しを消した。型名は契約から導く。目録は契約・見本・同梱カードから導出し、
    図解の絵の型とは混ぜずに独立のまとまりとして目録の応答に合流させた。
  landed_in:
    - "backend/core/method_cards/sketch_contract.json"
    - "backend/core/method_cards/sketch_contract.py"
    - "backend/core/method_cards/sketch_catalog.py"
    - "backend/core/method_cards/sketch_samples.json"
    - "backend/core/visual_explainer/catalog.py"
    - "backend/tests/test_method_card_sketch_catalog.py"
  verification:
    methods: [guardrail, docker_e2e]
    unverified:
      - "学習画面でカードを開いたときの表示（学習者には凍結版のカードだけが出るため）"
related: [IK-1359]
view_of: []
history: []
---

## 課題

同梱の手法のカード 105 枚のうち多くの絵はカード専用の下絵（30 型）で描かれていたが、絵の部品ライブラリの目録と「部品の一覧」に載って
いなかった。契約（型ごとの名前・描かれるもの・欄・選択肢）の正本は見本フォルダにあり、サーバ側には型名の写しだけがあった。

## 発見の観点

同梱カードが使う絵の手段と、目録が返す型の一覧の突き合わせ。

## 解決の観点

正本を 1 つに決めて写しを消し、目録を導出にした（手法のカードの設計書 §24 SK1〜SK3・§24.5）。

## 一般化

frontmatter の general_form のとおり。機能専用の部品を足すときは、契約の正本の置き場と共通の目録への合流を先に決める。
