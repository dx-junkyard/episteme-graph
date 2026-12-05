---
id: IK-1302
title: "手法のカードの「この論文での使われ方」に、式の逐語が生の TeX で出て、式の上に「番号なし」の見出しが付く"
status: resolved
recorded_at: 2026-11-30
resolved_at: 2026-11-30
sources:
  - "docs/features/method_cards_design.md"
feature_context:
  realizing: "手法のカードで、選んだ手順の入力の式・出力の式・原文の根拠を見せる"
  layers: [graph_review]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [none]
    governance: [none]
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
    処理軸 input_handling — 根拠の欄は evidence の本文を散文として出す作りで、式そのものが根拠の手順（TeX 経路）では
    生の TeX を引用符で囲んで出した。式の見出しは一覧向けのラベル（番号の無い式を先頭の字で見分ける）をそのまま使い、
    すぐ下に式を描く場面でも付けていた。構造・接続・統制の軸は見たが要素なし。
generalization:
  level: general
  general_form: "散文向けの欄に数式の逐語を区別せずに通し、一覧向けの見分け用ラベルを、本体を描く場面にも付ける"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [trace_walk]
  note: "開発スタックを起動し、描画用コンテナのブラウザでグラフレビューから手順のカードを開いて画面の文字を読んだ。"
resolution:
  perspective: [single_point_fix]
  note: >-
    カードの射影で、TeX と判定される根拠は引用に出さず（式だけが根拠のときは「見つかりません」とも言わない）、
    式を描ける番号なしの式には見出しを付けない。
  landed_in:
    - "backend/core/method_cards/projection.py"
    - "backend/tests/test_method_cards_projection.py"
  verification:
    methods: [guardrail, docker_e2e, reproduction_rerun]
    unverified:
      - "PDF 経路の教材の手順"
      - "散文と式が 1 つの根拠に混ざる場合"
related: []
view_of: []
history: []
---

## 課題

手順の行から手法のカードを開くと、「原文の根拠」に `\begin{aligned} …` の文字列がそのまま出た。上に描いた式と同じ内容だった。
式の上には「番号なし: 式の先頭…」の見出しが付き、すぐ下の式と重なっていた。

## 発見の観点

実機の画面を歩き、カードの文字を書き出して読んだ。固定の DTO を使った単体ページの撮影では、根拠が散文の例しか無く見えなかった。

## 解決の観点

カードの射影の 1 箇所で直し、テストで固定した。作り直して同じ手順のカードを開き、症状が消えたことを見た。

## 一般化

frontmatter の general_form のとおり。
