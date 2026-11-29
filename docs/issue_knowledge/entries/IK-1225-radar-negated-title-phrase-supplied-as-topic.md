---
id: IK-1225
title: "論文レーダーが題名の否定の文脈（… without dark matter）の句をキーフレーズに供給し、網が対比の相手（暗黒物質）の論文で埋まる"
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
    connection: [meaning]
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
    処理軸 input_handling — backend/core/paper_discovery/radar.py の _phrase_runs が without を機能語として区切るだけで、直後の句を他の句と同じ主題の語として扱った。接続軸 meaning — 題名の文法上の否定（対比の相手）が検索語の材料に渡る段階で落ち、主題の語に読み替わった。構造・統制は none（語彙表や手続の欠けではない）。
generalization:
  level: general
  general_form: "名詞句を機械的に抜き出すとき、否定・除外の文脈を落として、主題の対比の相手を主題の語として使う"
pattern: scope-widened-silently
discovery:
  perspective: [symptom_report, data_inspection]
  note: "教師ペルソナ T2 が実物の教材 06b3d852 / 18f79546 / bf2204b2 でレーダーを使い込み、所見として記録した（uxsim/runs/goal_loop/r1/T2.md）。是正担当が保存済みの応答 JSON と開発 DB（読み取りのみ）で原因を確かめた。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: "否定・除外の語（without / beyond / no / instead of など。正本は radar._NEGATING_WORDS / _NEGATING_PAIRS の 2 つ）の直後の句を材料から外し（split_negated_phrases）、題名で否定された句は中心命題・要旨・主張の概念に肯定形で現れても供給しない（supply_blocked_norms / is_blocked_phrase）。教員が承認・確認した語には掛けない。"
  landed_in:
    - "backend/core/paper_discovery/radar.py"
    - "backend/tests/test_paper_radar_wave26.py"
    - "docs/features/paper_radar_design.md §26"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "是正後の供給語で arXiv を検索し直した網（arXiv の live 呼び出しは禁止のため未実施）"
      - "beyond を否定として扱うため、ハイフンの無い beyond Horndeski のような理論の名前が落ちる（材料の他の箇所に肯定形で現れても題名の否定が勝つ）"
      - "画面での表示（ブラウザは開いていない）"
related: []
view_of: []
history: []
---

## 課題

症状: 起点「… Horndeski theory of gravity without dark matter」の近い論文 50 件中 39 件が暗黒物質の論文になった。

原因: 名詞句の切り出しが without を区切りとしてしか見ず、直後の dark matter を主題の語として供給した。

## 発見の観点

教師ペルソナ T2 の実物での使い込みの所見（uxsim/runs/goal_loop/r1/T2.md）を、保存済みの応答と開発 DB（読み取りのみ）で確かめた（symptom_report / data_inspection）。

## 解決の観点

否定の文脈の句を材料から外す 1 箇所の関数を置き、題名・中心命題・要旨・主張の概念の全段に効かせた。

## 一般化

語を抜き出す規則は、文法上の否定・除外を対比の相手として扱う。
