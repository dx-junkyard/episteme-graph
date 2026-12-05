---
id: IK-1168
title: "損失のまとまり（L_TOV）のように値を出せない理論モジュールからの生成が、cannot_compute を事実文で示しつつ中身のない simulate（return {}）を候補として保存するため、採用・実行できる空の版が残る"
status: open
recorded_at: 2026-11-06
resolved_at: null
sources:
  - "docs/features/simulation_bridge_design.md"
feature_context:
  realizing: "学習者が値を出せない理論モジュール（損失・関数形の無い式）を選んで下書きを生成し、採用・実行に進む"
  layers: [simulation_bridge_sb, learner_experience_b]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [none]
    governance: [completion]
  axis_confidence:
    processing: medium
    structure: low
    connection: low
    governance: medium
  proposals: []
  cause_status: hypothesis
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    仮説: 処理軸 logic — generate_program は cannot_compute があっても AST 検査に通る source を ProgramDraft として返し、route はそれを
    candidate として保存する。値を出せないと判定した結果と、保存される版の状態（採用・実行できる候補）が対応していない。統制軸completion — 「生成できた」の判定が AST
    の合否で、出力の有無を見ていない。構造軸・接続軸は見ていない部分が残るので low。確定に要る確認: io_contract.outputs が空・cannot_compute
    ありの下書きが採用・実行でどう扱われるか（実行は空の theory_outputs で成功するか）。
generalization:
  level: repo_pattern
  general_form: "「作れない」と判定した生成物を空の成果物として保存し、通常の成果物と同じ操作（採用・実行）を許す"
pattern: failure-reported-as-success
discovery:
  perspective: [reproduction]
  note: >-
    sim-sandbox E-0011（2026-11-06・campaign
    c-sandbox-p01-simlab・st-11-m1-neutron-first-sim・s-sim-own-code-share・コース 1bad7d9f・対象版 820ca694） の run 1・2 の手
    9。生成の応答は事実文「資料の式だけでは値を出せない記号があります（L_TOV）」とdef simulate(inputs, params): return {} の候補を同時に返した。io_contract
    は生成のたびに変わった。
resolution:
  perspective: [pending]
  note: >-
    未解決。候補: cannot_compute があり出力が空の下書きは候補として保存せず（または採用不可の状態で保存し）、事実文と「自分のコードを書く」導線だけを返す。
  landed_in: []
related: [IK-1166, IK-1167]
view_of: []
history: []
---

## 課題

症状: 値を出せないまとまりで生成すると、「値を出せない」の事実文と並んで return {} の下書きが候補として残り、採用・実行の操作が出る。

原因（仮説）: 生成の成否を AST の合否で決め、出力の有無・cannot_compute を保存の状態に反映していない（basis）。

## 発見の観点

ペルソナの通しで生成の応答と保存された版を突き合わせた（reproduction）。

## 解決の観点

未解決。空の版を採用・実行したときの挙動を確かめてから、保存しないか採用不可で保存するかを選ぶ。

## 一般化

生成が「作れない」と判定しうる機能全般（コード・図・要約）で再発しうる。確かめ方: 生成不能な入力で生成し、空の成果物が通常の成果物と
同じ操作を許すかを見る。
