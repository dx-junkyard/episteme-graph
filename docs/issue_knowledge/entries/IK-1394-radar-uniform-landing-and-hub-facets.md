---
id: IK-1394
title: "論文レーダーの着地・新しい面・近さが候補の大半で同じ値になり、候補を見分ける手がかりにならなかった"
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
    structure: [representation]
    connection: [meaning]
    governance: [none]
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
    構造軸 representation — 着地・新しい面を候補ごとの属性としてだけ持ち、候補集合の中で区別になるかを表していなかった。接続軸 meaning — 英語どうしの比較で着地の近さの段階が全件「かなり近い」に張り付き、どの候補にも近いハブのアンカー（Chern-Simons 理論・Ashtekar-Lewandowski 測度）が要旨と無関係な候補にも付いた。
generalization:
  level: general
  general_form: "候補ごとの注釈が集合のほとんどで同じ値になり、区別の情報を持たないまま候補ごとに表示される"
pattern: threshold-reused-across-regimes
discovery:
  perspective: [symptom_report, data_inspection]
  note: "保存済みの 4 応答で、近さは 3 応答で全件同じ段階、着地「運動学的量子化」はスピンフォームの検索の 14 件、Ashtekar-Lewandowski 測度は新しい面の過半に付いた。"
resolution:
  perspective: [representation_change, single_point_fix]
  note: >-
    thin_common_annotations: 着地か新しい面として候補の 1/3 以上（3 件以上）に現れるノードは候補ごとに出さず事実文 1 行に、近さが全件同じ段階なら近さを外して事実文 1 行に。着地キーは残し common の印だけ付ける（測れなかったとは言わない）。閾値の表は増やさない。
  landed_in:
    - "backend/core/paper_discovery/radar.py"
    - "frontend/public/js/admin-paper-radar.js"
    - "backend/tests/fixtures/paper_radar/lqg_loop_r1.json"
  verification:
    methods: [guardrail]
    unverified:
      - "少数の候補に付く誤った着地（κ(R,T) 重力の Chern-Simons 理論）は残る — 上位と次点の差を見る規則はベクトルが要り入れていない"
      - "ほかの分野の応答での区別の出方"
related: [IK-1396]
view_of: []
history: []
---

## 課題

着地の近さが全件同じ、ハブのノードが無関係な候補にも付いた。

## 発見の観点

保存済みの 4 応答で、近さは 3 応答で全件同じ段階、着地「運動学的量子化」はスピンフォームの検索の 14 件、Ashtekar-Lewandowski 測度は新しい面の過半に付いた。（所見は uxsim/runs/lqg_loop/r1/ の S1_A / S2_A / S3_A）

## 解決の観点

候補集合の中で区別になる値だけを候補ごとに出す。

## 一般化

候補ごとの注釈が集合のほとんどで同じ値になり、区別の情報を持たないまま候補ごとに表示される。
