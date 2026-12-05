---
id: IK-1235
title: "作業台の当てはまりが全論文を「かなり近い」に置き、一般的なノードが論文を吸い込む（論文×アンカーで校正した絶対の閾値を短いノード文×論文重心に流用）"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/workbench_design.md"
feature_context:
  realizing: "作業台で自分の枠に論文を当てはめ、はみ出しを見て枠を直す"
  layers: [learner_experience_b]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [condition]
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
    処理軸 logic — core/workbench/fit.py が論文ごとに最も近いノードの絶対の cosine を label_vocab の着地の閾値（0.36/0.30）と比べていた。接続軸 condition — 閾値を校正した比較条件（論文テキスト×アンカーの合成文）と適用先（日本語の短いノード文×英語の論文重心）が違い、同じ分野のコーパスでは cosine が 0.42〜0.58 に集まって片側に張り付いた。設計書の pre-mortem はこの型を挙げていたが、実データでの確認が 1 本の論文だけだった。
generalization:
  level: general
  general_form: "校正した対象と違う比較条件に閾値を流用し、母集団が同質だと判定が片側に張り付く"
pattern: threshold-reused-across-regimes
discovery:
  perspective: [data_inspection, reproduction]
  note: "開発 DB の保存済みのノード埋め込みと論文の重心（先頭 20 チャンク）の cosine 分布を 3 人の枠で出した（新しい埋め込みは呼んでいない）。"
resolution:
  perspective: [representation_change, guardrail_fix]
  note: "範囲の論文が 6 本以上ならノードごとに cosine を標準化し、軸の中で z が最大のノードに z≥0.5 かつ cosine≥0.30 で置く。少ないときは従来の絶対の閾値で、決め方を method_label と事実文で示す。"
  landed_in:
    - "backend/core/workbench/fit.py"
    - "backend/core/workbench/schema.py"
    - "backend/tests/test_workbench_fit_remediation.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "稼働中の API での計算（再ビルド前）は未実施。保存済みベクトルでの再計算で確かめた"
      - "WIMP・原始磁場の論文は FoG のノードに残った（埋め込みだけでは限界）"
related: []
view_of: []
history: []
---

## 課題

作業台の当てはまりが全論文を「かなり近い」に置き、一般的なノードが論文を吸い込む（論文×アンカーで校正した絶対の閾値を短いノード文×論文重心に流用）

## 発見の観点

開発 DB の保存済みのノード埋め込みと論文の重心（先頭 20 チャンク）の cosine 分布を 3 人の枠で出した（新しい埋め込みは呼んでいない）。

## 解決の観点

範囲の論文が 6 本以上ならノードごとに cosine を標準化し、軸の中で z が最大のノードに z≥0.5 かつ cosine≥0.30 で置く。少ないときは従来の絶対の閾値で、決め方を method_label と事実文で示す。

## 一般化

校正した対象と違う比較条件に閾値を流用し、母集団が同質だと判定が片側に張り付く（型 `threshold-reused-across-regimes`）。材料は goal_loop 第 1 周の学生ペルソナの使い込み（uxsim/runs/goal_loop/r1/）。
