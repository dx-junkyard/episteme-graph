---
id: IK-1396
title: "論文レーダーの着地が上位と次点の差の小さいハブのアンカーに付き、要旨と無関係なノードを示す（少数の候補に残る）"
status: open
recorded_at: 2026-12-10
resolved_at: null
sources:
  - "docs/features/paper_radar_design.md §28"
feature_context:
  realizing: "起点の論文に近い論文を arXiv から取り、読む人が次の 1 本を自分で選べる一覧にする"
  layers: [paper_radar]
classification:
  axes:
    processing: [none]
    structure: [representation]
    connection: [meaning]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: low
    connection: medium
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    構造軸 representation — 着地は最近傍のアンカー 1 つだけを持ち、次点との差（どのノードとも同程度に近いか）を表していない。接続軸 meaning — 英語の論文どうしの cosine は全体が高く、近さの段階表の意味がずれる。
generalization:
  level: general
  general_form: "最近傍の 1 件だけを結果として出し、次点との差が無いあいまいな一致も確かな一致と同じ形で表示する"
pattern: threshold-reused-across-regimes
discovery:
  perspective: [symptom_report, data_inspection]
  note: "κ(R,T) 重力の論文の着地が Chern-Simons 理論、AdS の論文の新しい面が Ashtekar-Lewandowski 測度だった（候補の少数に残る）。"
resolution:
  perspective: [pending]
  note: >-
    未解決。landing_for_vector で上位と次点の差が小さいときは着地を出さない規則が候補だが、保存済みの応答にベクトルが無く実物で確かめられないため入れていない。
related: [IK-1394]
view_of: []
history: []
---

## 課題

集合で多い値は §28 で候補ごとに出さなくしたが、少数の誤った着地は残る。

## 発見の観点

κ(R,T) 重力の論文の着地が Chern-Simons 理論、AdS の論文の新しい面が Ashtekar-Lewandowski 測度だった（候補の少数に残る）。（所見は uxsim/runs/lqg_loop/r1/ の S1_A / S2_A / S3_A）

## 解決の観点

未解決。上位と次点の差（最近傍の一意さ）を見る規則が候補で、実物のベクトルで確かめてから入れる。

## 一般化

最近傍の 1 件だけを結果として出し、次点との差が無いあいまいな一致も確かな一致と同じ形で表示する。
