---
id: IK-1259
title: "論文の海の地図が骨格の座標のまま概念ラベルを描き、小さな領域でラベルと円が重なって読めない・開いた直後が空白"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/corpus_roaming_design.md §15"
feature_context:
  realizing: "分野の地図の上で、論文が置かれた場所を名前で読んで選ぶ"
  layers: [corpus_roaming, frontend_learning_ui]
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
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — corpus-sea.js は骨格の L1 座標（コースの地図用に決めた寸法）をそのまま使い、高さ 48 の領域に 2 行 3 列の概念とラベル（点の 18 下）を置いたため、ラベルが下の行・隣の列と重なり、論文の円（点の右上にずらして置く）もラベルに被った。分野を選ぶ前の画面には何も出していなかった。
generalization:
  level: general
  general_form: "別の描画のために決めた座標・寸法を、文字の大きさの違う描画でそのまま使い、ラベルが重なる"
pattern: threshold-reused-across-regimes
discovery:
  perspective: [symptom_report]
  note: >-
    学生ペルソナ S3（統計・機械学習の修士・宇宙論は初めて）が実物で論文の海とコース外の議論を使い込んだ所見（uxsim/runs/goal_loop/r1/S3.md・画面の写し）を、是正担当が開発 DB（読み取りのみ）と作業ツリーのコードで確かめた。
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: >-
    海は自前の描画なので、領域の並び（列と上下の帯）は骨格のまま保ち、領域の中の概念をラベル幅から決めた格子に並べ直して最大 2 行に折り、足りない領域は帯ごと下へ伸ばす（layoutLevel / wrapLabel）。論文の円は概念の点の上に重ね、title でホバー名、押した円に枠。分野を選ぶ前は一文を出す（自動では選ばない）。段階ビン（CR3）は不変。
  landed_in:
    - "frontend/public/js/corpus-sea.js"
    - "frontend/public/css/styles.css"
    - "backend/tests/test_corpus_sea_render_and_map_ui_static.py"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "素粒子物理の分野の地図の見た目"
      - "幅の狭い画面"
related: []
view_of: []
history: []
---

## 課題

症状: 「観測・装置・データ解析」で「統計推論 シミュレーション装置・検出器」が一続きに見え、どの円がどれか位置で分からなかった。

## 発見の観点

所見の画面の写しと骨格の座標（読み取りのみ）を突き合わせた（symptom_report）。

## 解決の観点

描画側で領域の中を組み直す 1 つの関数を置いた（single_point_fix）。

## 一般化

座標を借りるときは、文字の大きさと密度が同じかを確かめ、違えば中身を組み直す。
