---
id: IK-1228
title: "論文レーダーの距離帯の閾値が別レジーム（分野重心×要旨・マニュアル節）の値の流用で、同じカテゴリの網ではほとんどが「近い」に張り付く。事実文も「候補の中での相対」と実装（起点との絶対の近さ）と違うことを言っていた"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/paper_radar_design.md §26"
feature_context:
  realizing: "起点の論文の主題に近い論文を、arXiv の検索で取った網から近さで並べて教員に提示する"
  layers: [paper_radar, paper_discovery]
classification:
  axes:
    processing: [wording]
    structure: [representation]
    connection: [meaning]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: medium
    connection: high
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 meaning — label_vocab.RADAR_DISTANCE_THRESHOLD_* は DISCOVERY_RELEVANCE（分野重心×要旨）と help_kb の 0.45 / 0.30 を流用していたが、レーダーは起点 1 本の本文重心×同じカテゴリの要旨で、開発 DB の 170 組の中央値が 0.54。構造軸 representation（レジームごとの表が無かった）。処理軸 wording — NOTE_BAND_POPULATION / READING_NOTE が帯を「取得した候補の中での比較」と書いていたが、ranking.band_candidates は起点との絶対の cosine で切っている。
generalization:
  level: general
  general_form: "尺度の成立条件が違う比較（文書重心×同分野の要旨）に別の比較で決めた閾値を当て、判定が片側に張り付く"
pattern: threshold-reused-across-regimes
discovery:
  perspective: [symptom_report, data_inspection]
  note: "教師ペルソナ T2 が実物の教材 06b3d852 / 18f79546 / bf2204b2 でレーダーを使い込み、所見として記録した（uxsim/runs/goal_loop/r1/T2.md）。是正担当が保存済みの応答 JSON と開発 DB（読み取りのみ）で原因を確かめた。 起点 5 本の本文重心と他の教材 34 本の先頭チャンクの cosine を開発 DB で測った。"
resolution:
  perspective: [representation_change, doc_correction]
  note: "実測（10% 点 0.42 / 中央 0.54 / 75% 点 0.59 / 90% 点 0.64）から 0.60 / 0.50 に校正し（同じ下位分野・同じ分野の別主題・分野内で離れた主題が分かれる）、事実文を「起点の論文の本文と各候補の要旨の近さで分けています」に直した。値は env にせず label_vocab の 1 箇所。"
  landed_in:
    - "backend/core/label_vocab.py"
    - "backend/core/paper_discovery/radar.py"
    - "backend/tests/test_paper_radar_wave26.py"
    - "docs/features/paper_radar_design.md §26"
    - "docs/manual/teacher/11-admin-materials.md"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "実候補（arXiv の要旨の埋め込み）での分布 — 埋め込み API の呼び出しは禁止のため、教材の先頭チャンクを要旨の代用にした"
      - "宇宙論以外の分野での分布"
      - "T2 の実網の候補が帯ごとにどう分かれるか"
related: []
view_of: []
history: []
---

## 課題

症状: 近い論文 50 件中 36 件が「近い」で、選別の手がかりにならない。

原因: 閾値を別の比較から流用していた。事実文も帯の決め方を相対比較と誤って述べていた。

## 発見の観点

教師ペルソナ T2 の実物での使い込みの所見（uxsim/runs/goal_loop/r1/T2.md）を、保存済みの応答と開発 DB（読み取りのみ）で確かめた（symptom_report / data_inspection）。

## 解決の観点

適用先のレジームで分布を測り、両側に判定が出る値に校正した。

## 一般化

閾値は適用先の比較条件で測ってから置く。
