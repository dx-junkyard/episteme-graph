---
id: IK-1363
title: "下絵の型の描画が 1 つの意味しか持たず、カードごとの意味の違いを表せないため、絵が誤る・別の意味に読める群が出た"
status: resolved
recorded_at: 2026-12-05
resolved_at: 2026-12-05
sources:
  - "docs/features/method_cards_design.md"
feature_context:
  realizing: "閉じた型の小さな絵で、手法ごとの要点（接する・足し合わせる・定義する 等）を描き分ける"
  layers: [concept_registry, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [representation]
    connection: [meaning]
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
    構造軸 representation — 型の契約に、カードごとに違う意味（等式か定義か・和か積か並べるだけか・接するか交わるか・くり返すか・
    条件の水準が 0 か）を書く居場所が無く、描画は型ごとに 1 つの意味に固定されていた。接続軸 meaning — 同じ型を使うカードどうしで、
    絵の意味とカードの意味が食い違った（接線のはずが割線・和が「どれか 1 つを選ぶ」に見える・≡ が等式にも使われる）。処理・統制の軸は見たが要素なし。
generalization:
  level: general
  general_form: "閉じた語彙の部品が意味の違いを表す欄を持たず、使い手ごとに違う意味が 1 つの見た目に畳まれる"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection, symptom_report]
  note: >-
    どのカードの絵かを伏せた画像を学生役・教員役に見せ、「何を描いた絵か」の読みとカードの要点を突き合わせた（周ごとに別の評価役）。
resolution:
  perspective: [representation_change, vocabulary_table]
  note: >-
    型ごとに意味の違いを表す選択肢と欄を契約に足し（relation・join・loop・mark・level・anchor 等）、描画をそれに従わせ、各カードに選択肢を当てた。
    固有の要点を描けないカードは下絵を外した。
  landed_in:
    - "backend/core/method_cards/sketch_contract.json"
    - "frontend/public/js/method-card-sketch.js"
    - "backend/library_common/method_cards.json"
    - "backend/library_common/method_cards_named.json"
  verification:
    methods: [reproduction_rerun, guardrail]
    unverified:
      - "6 周目の所見を直した後の再評価（IK-1364）"
      - "人の専門家による式と物理の確認"
      - "打ち消しの斜線が取り消しと読めるか"
related: [IK-1364]
view_of: []
history: []
---

## 課題

1 周目の評価で、下絵が絵として誤っていた（`approx_window` の `line` が割線・`curve_root` の条件の線が常に正の高さ ほか）、別の意味に
読めた（`split_parts` が「選ぶ」に見える・`two_forms` の ≡ が定義にも等式にも使われる・`steps_chain` に戻りの矢印が無い・
`principle_branch` の印が鏡映だけ ほか）群が出た。

## 発見の観点

伏せた画像による学生役・教員役の読み取りと、カードの要点の突き合わせ。

## 解決の観点

意味の違いを契約の選択肢・欄として表せるようにした（手法のカードの設計書 §24.6 の表）。周ごとに別の評価役で再評価し、教員役の
「外したほうがよい」は 2 周目以降 0、事実の誤りの指摘は 3〜6 周目で 0 だった。6 周目にも、意味の違いを表す選択肢を
2 つ足した（`ladder_orders.feed`・`stretch_circle.stretch` の `both_along`）。

## 一般化

frontmatter の general_form のとおり。
