---
id: IK-1391
title: "論文レーダーが主張の概念名の断片（記号・前置詞・述語の形を含む句）を検索語として供給した"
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
    processing: [input_handling]
    structure: [none]
    connection: [contract]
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
    処理軸 input_handling — 主張の概念名の検査が字数・記号・数字だけを見ており、前置詞や述語の形を含む句（constraint on B / spectrum unchanged）を名詞句として通した。接続軸 contract — 主張の抽出側の概念名の形と、検索語の契約（名詞句）が両立していなかった。構造・統制は要素なし。
generalization:
  level: repo_pattern
  general_form: "LLM が抽出した概念名を検索語にするとき、名詞句でない断片（記号・前置詞句・述語）を検査せずに渡す"
pattern: contract-changed-one-side
discovery:
  perspective: [symptom_report, data_inspection]
  note: "既定の供給語に short-wavelength spectrum unchanged / gamma-simplicity constraint on B が並び、どの候補にも当たらなかった。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: >-
    主張の概念の段で is_claim_fragment_phrase（1 字の語・of / and 以外の前置詞・最後の語が過去分詞）を通さない。
  landed_in:
    - "backend/core/paper_discovery/radar.py"
    - "backend/tests/test_paper_radar_lqg_loop.py"
  verification:
    methods: [guardrail]
    unverified:
      - "開発 DB のほかの教材の主張の概念（DB を読めなかった）"
      - "前置詞を含む正当な名詞句を落とす率"
related: [IK-1390]
view_of: []
history: []
---

## 課題

主張の一節の言い回しがチップに並び、検索語として無効だった。

## 発見の観点

既定の供給語に short-wavelength spectrum unchanged / gamma-simplicity constraint on B が並び、どの候補にも当たらなかった。（所見は uxsim/runs/lqg_loop/r1/ の S1_A / S2_A / S3_A）

## 解決の観点

名詞句の契約を供給の段で検査する。

## 一般化

LLM が抽出した概念名を検索語にするとき、名詞句でない断片（記号・前置詞句・述語）を検査せずに渡す。
