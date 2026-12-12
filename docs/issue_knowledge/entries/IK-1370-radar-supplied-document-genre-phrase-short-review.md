---
id: IK-1370
title: "論文レーダーが総説の題「A Short Review of …」から文書の種類の句「Short Review」を検索語として供給した"
status: resolved
recorded_at: 2026-12-10
resolved_at: 2026-12-10
sources:
  - "docs/features/paper_radar_design.md §27"
feature_context:
  realizing: "起点の論文の主題に近い論文を、arXiv の検索で取った網から近さで並べて教員に提示する"
  layers: [paper_radar]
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
    処理軸 input_handling — 題名の名詞句の切り出しが、機能語と動詞だけを区切りにし、文書の体裁を言う語（review / lectures）を
    主題の語と同じに扱っていたため、「Short Review」「Zakopane lectures」が句として残った。開発 DB の 37 本の題で前後を比べた。
    構造・接続・統制の軸は見たが要素なし（供給の段の順・契約は正しい）。
generalization:
  level: repo_pattern
  general_form: "名詞句の機械抽出で、文書の種類・体裁を言う語を主題の語と区別せず、外部検索の条件に入れる"
pattern: scope-widened-silently
discovery:
  perspective: [symptom_report, data_inspection]
  note: "LQG の周回で総説 2104.04394 を起点にした seed の既定のキーフレーズに Short Review が有効で並んだ（uxsim/runs/lqg_loop/r1/seed_review.json）。"
resolution:
  perspective: [single_point_fix, vocabulary_table]
  note: >-
    文書の種類の語（review / lecture / introduction / overview / tutorial / report / essay）を名詞句の区切りにし、文書の種類の語と
    添う形容詞だけの句を検索語の契約（is_quality_keyphrase）で落とす。survey / summary / primer / perspective は他分野の主題語になるので入れない。
  landed_in:
    - "backend/core/paper_discovery/radar.py"
    - "backend/tests/test_paper_discovery_supply_terms.py"
    - "docs/features/paper_radar_design.md §27"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "是正後の供給語での実網（arXiv 未呼び出し）"
      - "英語以外の題の文書の種類の語（表は英語だけ）"
related: [IK-1227, IK-1371]
view_of: []
history: []
---

## 課題

総説「A Short Review of Loop Quantum Gravity」を起点にすると、既定で有効な供給語に「Short Review」が入った。文書の種類を言う語で、
分野を絞らない。講義録「Zakopane lectures on loop gravity」も「Zakopane lectures」が句になった。

## 発見の観点

保存済みの seed の応答と、開発 DB（読み取りのみ）の 37 本の題・写しの要旨・中心命題で `title_thesis_keyphrases` を前後比較した。

## 解決の観点

文書の種類の語を句の区切りにした（`_DOCUMENT_GENRE_WORDS`）。変わったのは 2104.04394 と 1102.3660 だけで、ほかの 35 本は不変。

## 一般化

機械抽出の材料の語には、主題を言う語と、文書の体裁を言う語が混ざる。体裁の語は区切りとして扱い、主題の句にしない。
