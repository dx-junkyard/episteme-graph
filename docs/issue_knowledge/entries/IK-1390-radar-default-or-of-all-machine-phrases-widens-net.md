---
id: IK-1390
title: "論文レーダーの既定条件が機械供給の語をすべて OR で結び、上位の一般語が網を分野の外へ広げた"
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
    connection: [condition]
    governance: [assignment]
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
    接続軸 condition — 供給の段（題名・中心命題・主張の概念）がそれぞれ主題に近いかの条件を持たず、全部が同じ有効状態で検索へ渡った。統制軸 assignment — 教員が選んでいない機械供給の語が既定で検索条件になり、網の広さを決めていた。処理軸は個々の抽出は仕様どおりで要素なし、構造軸は供給の正本は 1 つで要素なし。
generalization:
  level: general
  general_form: "機械が供給した候補語を既定で全部有効にして OR で検索し、主題の外の一般語が網を広げる"
pattern: default-hides-choice
discovery:
  perspective: [symptom_report, data_inspection]
  note: "2104.04394 起点の既定クエリが gr-qc の大半に当たり、40 件中 LQG は 1 件だった（radar_review_near_default2.json）。関心語 1 語で 30 件すべてが該当分野になった。"
resolution:
  perspective: [explicit_contract, single_point_fix]
  note: >-
    既定で有効にする出所を題名・承認済み部品・確認済みの地図に限り、中心命題・主張の語は外した状態のチップで並べる（無ければ中心命題 → 主張の順に 1 段だけ有効）。題名の段を主張の概念より先に採り、外した理由を keyphrase_supply.default_note で言う。
  landed_in:
    - "backend/core/paper_discovery/radar.py"
    - "backend/tests/test_paper_radar_lqg_loop.py"
  verification:
    methods: [guardrail]
    unverified:
      - "是正後の既定クエリでの実網（arXiv を呼んでいない）"
      - "開発 DB のほかの教材での既定の語（DB を読めなかった）"
      - "題名の句が広すぎる論文（題が一般語だけの論文）"
related: [IK-1370, IK-1371, IK-1391]
view_of: []
history: []
---

## 課題

既定の検索語が題名・中心命題・主張の概念からの語の OR で、`general relativity` が網を gr-qc の大半に広げた。

## 発見の観点

2104.04394 起点の既定クエリが gr-qc の大半に当たり、40 件中 LQG は 1 件だった（radar_review_near_default2.json）。関心語 1 語で 30 件すべてが該当分野になった。（所見は uxsim/runs/lqg_loop/r1/ の S1_A / S2_A / S3_A）

## 解決の観点

既定で使う語の出所を主題を言うもの・人が確かめたものに限り、ほかはチップとして残す。

## 一般化

機械が供給した候補語を既定で全部有効にして OR で検索し、主題の外の一般語が網を広げる。
