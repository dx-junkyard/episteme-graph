---
id: IK-1174
title: "学習者の共有 API が本文の claim_ids で run に無い観測系の主張にも台帳候補を立てる一方、run の observation_claim_ids には残さないため、教員の画面（run の主張から候補を引く）から見えない孤立候補ができる"
status: resolved
recorded_at: 2026-11-06
resolved_at: 2026-11-06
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
  perspective: [fail_closed, guardrail_fix]
  note: >-
    run の主張は実行のときに固定という run の形に合わせ、共有の本文 claim_ids は run の observation_claim_ids の部分集合だけを受け、外れる主張があれば共有の前に
    422（「別の主張で確かめるには、その主張を選んで実行し直す」）。run に主張を後書きする案は、run が append-only で後書きが候補 ID だけという契約を崩すので採らなかった。教員側の
    ledger-candidate API（routes/simulation_bridge.py）の claim_ids 上書きは教員本人の判断の経路として残した（同じ孤立は起こりうる・未対処）。
  landed_in:
    - "backend/api/routes/simulation_lab.py"
    - "backend/tests/test_simulation_lab_api.py"
    - "docs/features/simulation_bridge_design.md §14.3"
  verification:
    methods: [guardrail]
    unverified:
      - "教員側の ledger-candidate API の claim_ids 上書きによる同型の孤立候補"
      - "uxsim の learning.simlab.share（claim_hint）が run に無い主張を指したときの 422 の観察文"
related: [IK-1164]
view_of: []
history:
  - date: '2026-11-06'
    field: status
    from: open
    to: resolved
    reason: >-
      共有の本文の claim_ids を run の主張の部分集合だけ受け、外れれば共有の前に 422 にした（episteme-graph の本コミット）。
---

## 課題

症状: 共有 API に claim_ids を付けると、台帳には候補が立つのに、教員が開く共有された実行の画面には「台帳の候補はありません」と出る。

原因（確定）: run の主張（作成時に固定）を共有の引数が差し替え、差し替えた条件が run に残らない（basis）。

## 発見の観点

運転側の API 操作と教員ペルソナの通しで、台帳の候補と教員の画面を突き合わせた（reproduction・data_inspection）。

## 解決の観点

条件を差し替える入口を閉じた（fail_closed）。run の主張の部分集合だけを受け、外れれば共有の前に 422。テストで 422・未共有のまま・
候補なし・部分集合は通ることを固定した（guardrail_fix）。

## 一般化

作成時に条件を固定する記録に、後の操作が条件を上書きできる引数を持つ API 全般で再発しうる。確かめ方: 後の操作に別の条件を渡し、
派生物と記録の画面の両方を見る。
