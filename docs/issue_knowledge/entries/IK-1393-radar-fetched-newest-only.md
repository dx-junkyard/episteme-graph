---
id: IK-1393
title: "論文レーダーが arXiv から常に新しい順で取り出し、分野の原典・定番の総説が候補に届かなかった"
status: resolved
recorded_at: 2026-12-10
resolved_at: 2026-12-10
sources:
  - "docs/features/paper_radar_design.md §28"
feature_context:
  realizing: "起点の論文に近い論文を arXiv から取り、読む人が次の 1 本を自分で選べる一覧にする"
  layers: [paper_radar]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [none]
    governance: [assignment]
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
    統制軸 assignment — 取り出す順が既定の新しい順に固定され、読む人が選べなかった（arXiv の一致順は使える状態だった）。処理・構造・接続は要素なし。
generalization:
  level: general
  general_form: "外部検索の取り出し順が新着に固定され、母集団の選び方を利用者が選べない"
pattern: available-but-unwired
discovery:
  perspective: [symptom_report]
  note: "3 名とも 30 件すべてが 2026 年の投稿で、原典・定番の総説を辿れなかった。"
resolution:
  perspective: [explicit_contract, single_point_fix]
  note: >-
    fetch_order（match / newest）を足し、近い + キーフレーズありは一致の強い順を既定にした。arXiv の呼び出しは 1 検索 1 回のまま。分野購読の order（手元の並べ替え）とは別の語。
  landed_in:
    - "backend/core/paper_discovery/radar.py"
    - "backend/core/paper_discovery/arxiv_client.py"
    - "backend/api/routes/paper_discovery.py"
    - "frontend/public/js/admin-paper-radar.js"
  verification:
    methods: [guardrail]
    unverified:
      - "一致の強い順で実際に原典が並ぶか（arXiv を呼んでいない）"
      - "mid / far で一致の強い順を選んだときの並び"
related: [IK-1395]
view_of: []
history: []
---

## 課題

新着しか取らないため、入口の次に読む基礎の論文が候補に出なかった。

## 発見の観点

3 名とも 30 件すべてが 2026 年の投稿で、原典・定番の総説を辿れなかった。（所見は uxsim/runs/lqg_loop/r1/ の S1_A / S2_A / S3_A）

## 解決の観点

取り出す順を選べるようにし、主題で絞るときは一致の強い順を既定にした。

## 一般化

外部検索の取り出し順が新着に固定され、母集団の選び方を利用者が選べない。
