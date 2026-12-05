---
id: IK-1206
title: "札の当たり判定が中央の小さな範囲しか無く端や絵柄を押せない（外部ライブラリの独自形状の寸法の扱いを思い込み、直した後も箱の取り方でずれた）"
status: resolved
recorded_at: 2026-11-23
resolved_at: 2026-11-23
sources:
  - "docs/features/theory_architecture_diagram_design.md"
feature_context:
  realizing: "理論モジュールの部品を札として描き、押して選べるようにする"
  layers: [graph_review]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [none]
    governance: [review]
  axis_confidence:
    processing: medium
    structure: low
    connection: low
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — frontend/public/js/theory-architecture.js が、描画ライブラリの独自形状は返した寸法を当たり判定・ドラッグ開始・線の端に使うものと仮定していたが、ライブラリは既定の大きさ由来の箱を使った。標準の箱へ替えた後は、ライブラリが返す箱が角丸の半径の分だけ外側に広いことを織り込まず、中身の配置がずれた。外部の挙動への仮定の誤り。統制軸 review — ソース文字列の静的検査と中央クリックの確認だけでは見えず、実物の操作で初めて落ちた（medium）。型は辞書に合うものが無く、検査が字面に依存する点で test-pins-implementation-text に近い近似（確信度は低）。
generalization:
  level: general
  general_form: "外部部品の挙動を仕様の思い込みで使い、字面の検査や代表点の確認では見えず、実物の操作の全域で初めて落ちる"
pattern: test-pins-implementation-text
discovery:
  perspective: [reproduction, data_inspection]
  note: "ヘッドレスブラウザで実物の教材を開き、札の四隅と絵柄の位置を押して選択を確かめた。スクリーンショットで中身と枠の位置関係を見た。"
resolution:
  perspective: [responsibility_move, guardrail_fix]
  note: "当たり判定・ドラッグ・線の端をライブラリの標準の箱に任せ、中身は描画後に重ねる形へ移した。箱の取得を 1 箇所にまとめ、描画・絵柄の判定・区画の枠が同じ箱を通る。"
  landed_in:
    - "frontend/public/js/theory-architecture.js"
    - "backend/tests/test_theory_architecture_ui_static.py"
  verification:
    methods: [manual_ui, guardrail]
    unverified:
      - "教員本人のブラウザでの目視は未実施"
      - "ドラッグ操作の確認は未実施"
related: [IK-1205]
view_of: []
history: []
---

## 課題

症状: 札の端や左上の絵柄を押しても選べない。直した後も、中身が枠に乗り、ラベルが帯の外から始まった。

原因: 2 段。独自形状の寸法がライブラリの当たり判定に使われなかった。標準の箱へ替えた後は、ライブラリの返す箱が角丸の分だけ外側に広い点を織り込まなかった。

## 発見の観点

実物の教材を実際に押し、見た（reproduction）。

## 解決の観点

判定をライブラリに任せ、箱の取得を 1 箇所に集めた（responsibility_move）。検査も追加した。

## 一般化

外部部品の挙動は、仕様の思い込みでなく実物で確かめる。代表点だけでなく範囲の端でも確かめる。
