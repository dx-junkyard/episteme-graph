---
id: IK-1301
title: "カードの見本で、切れた式と描けない式が生の TeX のまま出ていたのに、撮影時の検査が通っていた"
status: open
recorded_at: 2026-11-30
resolved_at: null
sources:
  - "docs/features/method_cards_design.md"
feature_context:
  realizing: "手法のカードの見本を撮影し、教師役・学生役に画像で読ませる"
  layers: [cycle_verification]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [contract]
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
    処理軸 input_handling — 式を書き出すときに長さで切っており、切れた式は描画に失敗した。
    接続軸 contract — 数式の共有の口は、描画に失敗した式を「素の式 + 印」で返す。撮影時の検査は別の印（クラス名）を
    探していたので、失敗を 0 件と数えた。構造軸・統制軸は見たが要素なし。
generalization:
  level: general
  general_form: "失敗の印を出す側と探す側で印の名前が違い、検査が失敗を 0 件と報告する"
pattern: guardrail-does-not-cover-new-path
discovery:
  perspective: [symptom_report, data_inspection]
  note: "学生役が、論文の式が生の LaTeX のまま出て読めないと答えた。撮影の報告では描画の失敗は 0 件だった。"
resolution:
  perspective: [pending]
  note: >-
    見本の道具の側では直した（式は全文で渡し、長すぎる式・描けない式はカードに出さない。検査は共有の口が付ける属性を探す。
    式の幅は数式の書体が読み込まれてから測る）。製品のカード部品はまだ無いので、実装時に同じ扱いと検査を入れる。
  landed_in: []
related: []
view_of: []
history: []
---

## 課題

見本のカードの「論文での使われ方」で、式が途中で切れたり、論文独自の命令を含んだりして描画できないと、生の TeX が
そのまま出ていた。撮影時の検査は描画の失敗を数えていたが、0 件と報告していた。

## 発見の観点

評価役の所見（画像を見た人の言葉）と、検査の報告を突き合わせた。

## 解決の観点

未解決（製品のコードに着地していない）。見本の道具では、出す側（式を渡す・描けないときの扱い）と、確かめる側
（失敗の印の探し方）の両方を直し、撮り直して失敗が画像に出ないことを見た。

## 一般化

frontmatter の general_form のとおり。
