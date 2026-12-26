---
id: IK-1364
title: "下絵の改善の周回を、最後の周の直し（6 周目の 3 件）の後の状態を評価しないまま閉じている（前の周の直しが新しい誤りを入れた実例がある）"
status: open
recorded_at: 2026-12-05
resolved_at: null
sources:
  - "docs/features/method_cards_design.md"
feature_context:
  realizing: "評価 → 直し → 再評価の周回で、絵の部品を受け手に伝わる形へ改善する"
  layers: [cycle_verification]
classification:
  axes:
    processing: [regression]
    structure: [none]
    connection: [none]
    governance: [completion]
  axis_confidence:
    processing: medium
    structure: medium
    connection: medium
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    統制軸 completion — 周回の終わりを「最後の周の所見を直した」ことで判定しており、直した後の状態が受け手に伝わるかは評価していない。
    処理軸 regression — 2 周目の事実の誤り 3 枚は、どれも 1 周目の直しで絵を新しく当てたか選択肢を新しく使ったカードから出ており、
    直しが新しい誤りを入れることが実際に起きた。構造・接続の軸は見たが要素なし。
    2026-12-05 の 4〜6 周目で、3〜5 周目の直しは次の周の評価役が読み直した。残るのは 6 周目の直し 3 件だけ。
generalization:
  level: general
  general_form: "評価と直しをくり返す周回を、直しを入れた時点で閉じ、直した後の状態を確かめていない"
pattern: completion-defined-by-proxy
discovery:
  perspective: [inventory]
  note: "周ごとの評価の記録を並べ、2 周目の事実の誤りがどのカードから出たかを 1 周目の直しの一覧と突き合わせた。"
resolution:
  perspective: [pending]
  note: >-
    未解決（範囲を狭めた）。3〜5 周目の直しは次の周で評価役が読み直し、事実の誤りの指摘は出なかった。6 周目の直し 3 件
    （階段の矢印の出どころの選択肢・Γ を数式で書く・縦を大きく伸ばす選択肢）は、撮り直しの前後の画素の差分と見本を目で確かめただけで、
    評価役の読み直しをしていない。
  landed_in: []
related: [IK-1363]
view_of: []
history:
  - date: 2026-12-05
    field: resolution.note
    from: "3 周目の直しの後が未評価"
    to: "6 周目の直し 3 件の後が未評価"
    reason: "4〜6 周目を回し、3〜5 周目の直しは次の周で読み直したため範囲を狭めた"
---

## 課題

下絵の改善は 6 周で止め、6 周目の所見を直した後（3 件）の状態は評価役が読み直していない（3〜5 周目の直しは次の周で読み直した）。
当初（3 周の時点）は 3 周目の直しの後が未評価だった。2 周目に教員役が事実の誤りを指摘した 3 枚
（`named:laplace-approximation` / `kind:derives.by_estimate` / `named:laplace-transform`）は、どれも 1 周目の直しで絵を新しく当てたか
選択肢を新しく使ったカードだった。3〜5 周目の直しは次の周で事実の誤りを生まなかった。6 周目の直しに同じことが起きていないかは分からない。

## 発見の観点

周ごとの評価の記録と直しの一覧の突き合わせ。

## 解決の観点

未解決。6 周目の直し 3 件（とくに新しく選択肢を当てたカード）を評価役が読み直すまで閉じない。`sum_two_curves` が使われていない・形が固定である
ことは範囲として設計書 §24.8 に書いた（課題としては起こさない）。

## 一般化

frontmatter の general_form のとおり。
