---
id: IK-1357
title: "同梱カードの絵（下絵・絵の部品）を直しても、取り込み済みの DB の行には届かなかった"
status: resolved
recorded_at: 2026-12-05
resolved_at: 2026-12-05
sources:
  - "docs/features/method_cards_design.md"
feature_context:
  realizing: "同梱の手法のカードの絵を改善し、既存の環境のカードにも反映する"
  layers: [concept_registry, graph_review]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [contract]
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
    接続軸 contract — 同梱の JSON（作る側）の絵を直しても、同梱の取り込みは既存行を上書きしない規則なので、既存の行（読む側が見るもの）に
    変更が届く経路が無かった。先行の課題は欄の追加で、本件は既存の欄の値の変更。処理・構造・統制の軸は見たが要素なし（上書きしない規則は
    人が直したカードを守るための意図した規則）。
generalization:
  level: general
  general_form: "取り込み時に一度だけ写す既定の内容を後から直しても、取り込み済みの行には届かない"
pattern: contract-changed-one-side
discovery:
  perspective: [inventory]
  note: "下絵の改善の周回を設計するとき、同梱の取り込みが既存行を上書きしない規則と、直した絵が誰に届くかを照らした。"
resolution:
  perspective: [single_point_fix, explicit_contract]
  note: >-
    DB には書かず、同梱由来・候補のまま・凍結版なし・一度も本文が編集されていない行に限り、読み時に同梱 JSON の絵を使う。
    「編集されていない」は revision と created_by / updated_by から確かに言える条件だけで判定し、言えない行は補わない側に倒す。
  landed_in:
    - "backend/core/method_cards/bundled_defaults.py"
    - "backend/core/method_cards/store.py"
    - "backend/tests/test_method_card_sketch_defaults.py"
  verification:
    methods: [guardrail, docker_e2e]
    unverified:
      - "教員がカードを編集した後・凍結した後の行で、本文の絵が残ることの実機での確認（単体テストのみ）"
related: [IK-1307]
view_of: []
history: []
---

## 課題

下絵を直して同梱 JSON を作り直しても、開発スタックや本番の DB に取り込み済みのカードの行は古い絵のままになる。

## 発見の観点

同梱の取り込みの規則（既存行を上書きしない）と、直した絵の届き先の照合。

## 解決の観点

先行の課題と同じ読み時の補いの 1 箇所を、絵にも広げた（手法のカードの設計書 §24 SK6）。開発スタックの API の応答と同梱の絵が
全カードで一致することを突き合わせた。

## 一般化

frontmatter の general_form のとおり。同梱の既定の内容を直すときは、取り込み済みの行に届くかを先に決める。
