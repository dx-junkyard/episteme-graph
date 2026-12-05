---
id: IK-1183
title: "教員の検証シミュレーションの概要の観測系の主張の一覧が、論文の結果の文（D 段）を引かずに A〜C 段だけを返していたため、学習者が結果の文に共有した実行の候補の主張を教員の一覧で名前から引けず、教員自身の実行でも結果の文を記帳先に選べなかった"
status: resolved
recorded_at: 2026-11-07
resolved_at: 2026-11-07
sources:
  - "docs/features/simulation_bridge_design.md §4.5"
  - "docs/features/stakes_ledger_design.md §4.1"
feature_context:
  realizing: "教員が検証シミュレーションの画面で、学習者が論文の結果の文に共有した実行を読み判断し、自分の実行の記帳先に結果の文を選ぶ"
  layers: [simulation_bridge_sb, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 information — 第 4 段 D（結果の量の文）は観測系の主張の一覧の関数に IK-1164 ① で足され、学習者側の呼び出しだけが
    それを求める引数を渡していた。教員側の概要は同じ関数を引数なしで呼び、D 段の情報が教員の一覧に運ばれていなかった。
    処理軸 none — 一覧の関数と D 段の判定は正しく働いている。構造軸・統制軸 none。
generalization:
  level: repo_pattern
  general_form: "一覧の関数に後から足した段を任意の引数で有効にしたため、呼び出し元の片方だけが有効にし、もう片方の利用者の一覧から新しい段が欠ける"
pattern: available-but-unwired
discovery:
  perspective: [data_inspection, reproduction]
  note: >-
    sim-sandbox E-0013（2026-11-07・episteme-graph 720e2786）。te-03 の資格で GET /api/admin/simulation/documents/ce667c63…/overview
    を読むと observation_targets は χEFT の主張 4 件（A〜C 段）だけで、st-11 が共有した run 30c2f3b2 の observation_claim_ids の
    9c458bf5（M_max の結果の文）が無かった。uxsim の候補の判断（claim_hint）が一覧のラベルで当たらず、ハーネスに台帳の見出しの
    ラベルで当てる代替を足した（uxsim/runner/simlab_exec.py _candidate_claim_label）。
resolution:
  perspective: [carry_through, guardrail_fix]
  note: >-
    教員の概要で observation_claim_targets に include_result_claims=True を渡し、D 段を出力の記号で絞らずに全部返す
    （service.annotate_result_claims）。学習者側と同じ添え書き（note「この論文の結果の文（M_max）」・result_quantities）を付け、
    管理画面は note があれば identified_via の生の語の代わりに note を出す。絞らない理由（設計書 §4.5 に明記）: 出力の記号による
    絞り込みは学習者が記帳先を選ぶときの規則で、教員の一覧は共有された run の候補の主張の名前を引く一覧でもあり、学習者が
    どの記号で選んだかは教員の側に無い。
  landed_in:
    - "backend/api/routes/simulation_bridge.py"
    - "backend/core/simulation_bridge/service.py"
    - "frontend/public/js/admin-simulation-bridge.js"
    - "backend/tests/test_simulation_bridge_api.py"
    - "backend/tests/test_simulation_bridge_service.py"
    - "docs/features/simulation_bridge_design.md §4.5"
  verification:
    methods: [guardrail]
    unverified:
      - "砂場での実機確認（api-server・frontend の再ビルド後に te-03 の概要で 9c458bf5 が note 付きで出ること）は未実施"
      - "管理画面の主張の選択肢が D 段の全件で長くなる場合の表示（件数の多い論文）は見ていない"
related: [IK-1164, IK-1181, IK-1182]
view_of: []
history:
  - date: '2026-11-07'
    field: status
    from: open
    to: resolved
    reason: >-
      教員の概要で D 段を絞らずに返し、学習者側と同じ添え書きを付けた（episteme-graph の本コミット）。
---

## 課題

症状: 教員の検証シミュレーションの画面の観測系の主張の一覧に、論文の結果の文が出ない。学習者が結果の文を選んで
共有した実行の候補は表示されるが、一覧から主張の名前を引けず、教員自身の実行でも結果の文を選べない。

原因（確定）: 教員側の概要が D 段を求める引数を渡していなかった（basis）。

## 発見の観点

共有 run の observation_claim_ids と概要の observation_targets を突き合わせた（data_inspection）。ペルソナの候補の判断で
主張の名前が一覧に当たらないことが見えた（reproduction）。

## 解決の観点

学習者側で既に使っていた D 段の情報を教員側の呼び出しに運び（carry_through）、D 段が絞られずに note 付きで出ることを
テストで固定した（guardrail_fix）。

## 一般化

同じ一覧の関数を複数の利用者の画面が呼ぶ機能全般で再発しうる。確かめ方: 一覧の関数に足した任意の引数を grep し、
呼び出し元ごとに渡しているかを見る。
