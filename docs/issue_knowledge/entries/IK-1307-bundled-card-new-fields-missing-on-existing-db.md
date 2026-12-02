---
id: IK-1307
title: "同梱カードの本文に足した欄が、取り込み済みの DB では入らず、逆引きと「実現する手法」が空になる"
status: resolved
recorded_at: 2026-12-03
resolved_at: 2026-12-03
sources:
  - "docs/features/attack_pattern_library_design.md"
  - "docs/features/method_cards_design.md"
feature_context:
  realizing: "手法のカードから、その手法が仕える攻略の型を引く"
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
    接続軸 contract — 同梱の JSON（作る側）に欄 concession / serves を足したが、同梱の取り込みは「既存行を上書きしない」規則なので、
    すでに取り込まれた DB の行（読む側が見るもの）には欄が届かない。作る側だけを変え、既存のデータへ届ける経路を持たなかった。
    処理・構造・統制の軸は見たが要素なし（上書きしない規則そのものは、教員が直したカードを守るための意図した規則）。
generalization:
  level: general
  general_form: "取り込み時に一度だけ写す既定値に項目を足しても、取り込み済みの行には届かない"
pattern: contract-changed-one-side
discovery:
  perspective: [data_inspection]
  note: "開発スタックの実 DB で API を歩き、逆引きの区画が事実文「…攻略の型が結ばれていません」になったのを見た。単体テストは新しい本文を器具に使うので通っていた。"
resolution:
  perspective: [single_point_fix]
  note: >-
    DB には書かず、本文に欄のキー自体が無い同梱由来のカードに限り、読み時に同梱 JSON の値を既定値として使う。
    補う入口は 1 箇所で、教員向け・学習者向けの両方が通る。本文に欄があれば（空の列の明示を含め）本文が勝つ。
  principles: []
  landed_in:
    - "backend/core/method_cards/bundled_defaults.py"
    - "backend/core/method_cards/store.py"
    - "backend/tests/test_method_cards_bundled_defaults.py"
  verification:
    methods: [guardrail, docker_e2e]
    unverified:
      - "教員が同梱カードの本文を編集して保存した後に、欄が本文へ写って固定されるかどうか（保存の経路は見ていない）"
      - "攻略の型のカード自体に将来欄を足した場合（同じ補い方は入れていない）"
related: []
view_of: []
history: []
---

## 課題

手法のカードの本文に `concession` / `serves` を足して同梱の JSON を作り直したが、開発スタックの DB には Phase 1 より前に
取り込まれたカードの行があり、欄が入らなかった。攻略の読み取りの画面の「手法からの逆引き」と、攻略の型のカードの
「実現する手法」が空になった。本番の DB も同じ状態になる。

## 発見の観点

実 DB での API の通し。新しい本文を使う単体テストでは見えない。

## 解決の観点

読み時に同梱の値を既定値として補う 1 箇所。DB を書き換える移行は入れていない（教員が直したカードを上書きしない規則を保つ）。

## 一般化

frontmatter の general_form のとおり。同梱の既定値に項目を足すときは、取り込み済みの行にどう届くかを先に決める。
