---
id: IK-1227
title: "論文レーダーのキーフレーズ供給に、論文自身が名付けたコード名（Mercury）・一般語 1 語の概念（offset）・複数語の固有名の修飾語（Cubic）・単位（h/Mpc）・数詞の切れ端（two independent）・句の切れ端（Kurtosis consistency）が混ざる"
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
    processing: [input_handling]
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
    処理軸 input_handling — radar.py の供給の段（主張の概念・題名・要旨の固有名）が、語を検索語として使えるかの検査（is_quality_keyphrase ほか）で、新しい名前・修飾語・単位の組・数詞・句の切れ端を区別していなかった。開発 DB の 5 本で供給語を並べて確かめた。接続・構造・統制は none。
generalization:
  level: repo_pattern
  general_form: "名詞句の機械抽出で、新しい固有名・修飾語・単位・数詞・切れ端を主題の語と区別せず、外部検索の網を分野外へ広げる"
pattern: scope-widened-silently
discovery:
  perspective: [symptom_report, data_inspection]
  note: "教師ペルソナ T2 が実物の教材 06b3d852 / 18f79546 / bf2204b2 でレーダーを使い込み、所見として記録した（uxsim/runs/goal_loop/r1/T2.md）。是正担当が保存済みの応答 JSON と開発 DB（読み取りのみ）で原因を確かめた。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: "①We present X, a … / X (…) の同格で論文自身が名付けた名前は供給しない（introduced_names）②主張の概念の 1 語は題名・中心命題・要旨のどこかに現れるときだけ使う（filter_concept_phrases。一般語の表は作らない）③大文字の語が続く固有名の修飾語は 1 語で採らない ④単位と 1 文字だけの組（h/Mpc）は採らない ⑤数詞を句の区切りにする ⑥採った句と端で重なり、つなぐと材料の句になる切れ端は採らず、語数の上限内なら採った句を長い句に置き換える（Kurtosis consistency relation）。"
  landed_in:
    - "backend/core/paper_discovery/radar.py"
    - "backend/tests/test_paper_radar_wave26.py"
    - "docs/features/paper_radar_design.md §26"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "同格を伴わない名前の導入（We developed X to …）は拾わない"
      - "是正後の供給語での実網（arXiv 未呼び出し）"
      - "開発 DB は読み取りのみの実物で、複製 DB ではない"
related: []
view_of: []
history: []
---

## 課題

症状: Mercury 起点で offset / Mercury / Cubic が供給され、Kerr ブラックホールの影の論文が「近い」に入った。

原因: 語を検索語として使えるかの検査が、新しい名前・修飾語・単位・切れ端を区別していなかった。

## 発見の観点

教師ペルソナ T2 の実物での使い込みの所見（uxsim/runs/goal_loop/r1/T2.md）を、保存済みの応答と開発 DB（読み取りのみ）で確かめた（symptom_report / data_inspection）。

## 解決の観点

供給の入口の検査に規則を足し、開発 DB の 5 本で是正前後の供給語を並べて確かめた。

## 一般化

機械抽出の語は、外部検索で別の主題に当たらないかの観点で検査する。
