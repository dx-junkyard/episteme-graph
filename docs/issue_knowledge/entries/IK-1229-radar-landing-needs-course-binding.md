---
id: IK-1229
title: "論文レーダーの着地予測・新しい面がコースの分野設定にしか頼らず、コースを作らずに論文を集める教員には起点の論文の配置があっても永久に出ない"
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
    processing: [none]
    structure: [none]
    connection: [condition]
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
    接続軸 condition — radar.resolve_seed の分野は corpus.document_domain_keys（教材を含むコースの cartridge_id）だけから決まり、起点の論文自身の landscape_placements（開発 DB では 30 本すべてに astrophysics の配置あり）は照合先の分野の決定に使われていなかった。処理・構造・統制は none。
generalization:
  level: repo_pattern
  general_form: "照合先の決定に、利用者の別の行為（コース作成）を前提条件として置き、その行為をしない利用者には機能が永久に出ない"
pattern: available-but-unwired
discovery:
  perspective: [symptom_report, data_inspection]
  note: "教師ペルソナ T2 が実物の教材 06b3d852 / 18f79546 / bf2204b2 でレーダーを使い込み、所見として記録した（uxsim/runs/goal_loop/r1/T2.md）。是正担当が保存済みの応答 JSON と開発 DB（読み取りのみ）で原因を確かめた。"
resolution:
  perspective: [carry_through, explicit_contract]
  note: "コースが無いときは起点の生きている配置が最も多い分野（退役した分野を除く）を照合先にし（placement_domain_key・seed.domain_source）、そのときは事実文で配置（AI の推定を含む）から選んだと言う。ベクトル索引が無い分野では「分野の地図」タブで作れることを事実文に足した。"
  landed_in:
    - "backend/core/paper_discovery/radar.py"
    - "backend/tests/test_paper_radar_wave26.py"
    - "backend/tests/test_paper_radar_core.py"
    - "docs/features/paper_radar_design.md §26"
    - "docs/manual/teacher/11-admin-materials.md"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "開発 DB の atlas_anchor_embeddings が 0 行のため、着地予測そのものは是正後も出ない（事実文が NO_DOMAIN から NO_ANCHORS に変わることまで）"
      - "ベクトル索引を作った後の着地予測の実表示"
related: []
view_of: []
history: []
---

## 課題

症状: 3 起点とも「コースに分野の地図が設定されていないため…」で着地予測が出ない。

原因: 照合先の分野をコースからしか引いていなかった。

## 発見の観点

教師ペルソナ T2 の実物での使い込みの所見（uxsim/runs/goal_loop/r1/T2.md）を、保存済みの応答と開発 DB（読み取りのみ）で確かめた（symptom_report / data_inspection）。

## 解決の観点

起点の論文自身の配置から分野を選ぶ経路を足し、出所を事実文で言う。

## 一般化

機能の前提にほかの操作を置くときは、その操作をしない利用者の経路を確かめる。
