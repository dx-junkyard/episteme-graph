---
id: IK-1174
title: "学習者の共有 API が本文の claim_ids で run に無い観測系の主張にも台帳候補を立てる一方、run の observation_claim_ids には残さないため、教員の画面（run の主張から候補を引く）から見えない孤立候補ができる"
status: open
recorded_at: 2026-11-06
resolved_at: null
sources:
  - "docs/features/simulation_bridge_design.md"
  - "docs/architecture/persona_enactment_testing_design.md"
feature_context:
  realizing: "学習者が実行を共有して観測系の主張の台帳に候補を立て、教員が共有された実行の画面から候補を判断する"
  layers: [simulation_bridge_sb, doubt_d]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [condition]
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
    接続軸 condition — 観測系の主張は実行のときに決まり run に保存される（run は append-only・後書きは ledger_candidate_id だけ）。教員の画面はrun の
    observation_claim_ids から候補を引く。共有の本文 claim_ids はその条件を後から差し替える入口で、候補は台帳に立つが run
    には残らず、教員の画面は「観測系の主張が選ばれていないため、台帳の候補はありません」と出す。処理軸 input_handling — 本文の claim_ids を run
    の主張と照合せず受けていた。学習画面は本文を送らないので画面からは起きないが、API と uxsim の行為（claim_hint）から起きる。
generalization:
  level: repo_pattern
  general_form: "記録の作成時に決まる条件を、後の操作の引数が差し替えられるため、派生物は新しい条件で作られ、記録を引く側からは見えない"
pattern: condition-not-propagated
discovery:
  perspective: [reproduction, data_inspection]
  note: >-
    sim-sandbox E-0012（2026-11-06・campaign c-sandbox-p01-simlab-teacher・te-03-meticulous-seminar・コース 1bad7d9f・対象版
    820ca694） の機構の確認・試行 1（20261106T142556Z-89969）。運転側が st-11 として未共有 run 1809a82a を share 本文 claim_ids=[ea819881]
    で共有 → 候補 c2a88912 は台帳に立ったが run の observation_claim_ids は空のままで、教員の画面に候補が出ず te-03 は手 4 で gave_up。
resolution:
  perspective: [pending]
  note: >-
    未解決。候補: 共有の本文の claim_ids を run の主張と照合する（run に保存するか、run の主張の外を拒む）。
  landed_in: []
related: [IK-1164]
view_of: []
history: []
---

## 課題

症状: 共有 API に claim_ids を付けると、台帳には候補が立つのに、教員が開く共有された実行の画面には「台帳の候補はありません」と出る。

原因（確定）: run の主張（作成時に固定）を共有の引数が差し替え、差し替えた条件が run に残らない（basis）。

## 発見の観点

運転側の API 操作と教員ペルソナの通しで、台帳の候補と教員の画面を突き合わせた（reproduction・data_inspection）。

## 解決の観点

未解決。候補: 共有の本文の claim_ids を run の主張と照合する（run に保存するか、run の主張の外を拒む）。

## 一般化

作成時に条件を固定する記録に、後の操作が条件を上書きできる引数を持つ API 全般で再発しうる。確かめ方: 後の操作に別の条件を渡し、
派生物と記録の画面の両方を見る。
