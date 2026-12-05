---
id: IK-1170
title: "C 層の主張の承認（teacher_approved）が台帳の明示的合意に数えられず、承認画面・応答に台帳の状態が出ず、台帳にも承認が出ないため、教員はどちらの画面からも他方の判断を確かめられない"
status: open
recorded_at: 2026-11-06
resolved_at: null
sources:
  - "docs/architecture/persona_enactment_testing_design.md"
  - "docs/features/graph_dialogue_review_design.md"
  - "docs/architecture/data-model.md"
feature_context:
  realizing: "教員が観測系の主張をグラフレビューで承認し、同じ主張の台帳（検証状態・候補）と照らし合わせる"
  layers: [endorsement_c, doubt_d, graph_review]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [review]
  axis_confidence:
    processing: medium
    structure: low
    connection: medium
    governance: medium
  proposals: []
  cause_status: hypothesis
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    仮説: 接続軸 information — 承認（POST /api/admin/claims/{id}/review）の応答は ClaimOut で台帳の語が無く、台帳の
    consensus_explicit_label は承認後も「承認記録なし」。承認と検証記録の分離は設計どおりだが、互いの状態を相手の画面に運ぶ経路が無い。統制軸 review —
    「明示的合意」が何の承認を数えるのか（C 層の承認を数えないのが意図か）が台帳側の文書から読めない。確定に要る確認: 台帳の明示的合意の正本が何を数えるか（ledger_builder の consensus
    の入力）と、C 層の承認を数えないのが意図かどうか。
generalization:
  level: repo_pattern
  general_form: "同じ対象への二つの判断（承認と検証の記録）が別々の場に残り、どちらの場も他方を表示しないため、判断した人が両者を照らし合わせられない"
pattern: available-but-unwired
discovery:
  perspective: [data_inspection, reproduction]
  note: >-
    sim-sandbox E-0012（2026-11-06・campaign c-sandbox-p01-simlab-teacher・te-03-meticulous-seminar・コース 1bad7d9f・対象版
    820ca694） の (c)（直接 API・te-03）。ea819881 の承認は 200、承認前後で台帳の
    verification_status・verification_scopes・consensus_explicit_label・simulation_candidates・evidence_lines
    はすべて不変（E-0012-data/direct-api-probe-c-d-e.json の c_approve）。
resolution:
  perspective: [pending]
  note: >-
    未解決。明示的合意が C 層の承認を数えない意図の確認が先（意図なら台帳に「承認は別の記録」と事実文で出す、意図でなければ数える）。承認の画面に台帳の検証状態を 1 行出す。
  landed_in: []
related: [IK-1162, IK-1171, IK-1177]
view_of: []
history:
  - date: '2026-11-07'
    field: related
    from: "[IK-1162, IK-1171]"
    to: "[IK-1162, IK-1171, IK-1177]"
    reason: >-
      IK-1177 の解決で、教員の Copilot が承認と台帳の関係を問われると「承認と台帳の記帳は別の記録で、現在は承認しても台帳の
      検証状態・明示的合意は変わらない（明示的合意が数えるのは部品の説明への承認だけ）」と答えるようになった
      （docs/admin_operations/doubt.md#approval-vs-ledger・教員マニュアル 18 #approval-vs-ledger）。これは現状を説明する
      だけで、承認の画面に台帳の状態を出す・明示的合意の定義を決める本課題は解いていない。status は open のまま。
      本課題が解けたら、その節の「現在は」の記述を直す（backend/tests/test_admin_assistant_cross_layer.py が
      明示的合意の正本の数え方と節の文を固定している）。
---

## 課題

症状: 教員が主張を承認しても台帳の「明示的合意」は承認記録なしのまま、承認画面にも台帳は出ない。

原因（仮説）: 二つの判断の記録を互いに運ぶ経路が無く、明示的合意が何を数えるかが文書で読めない（basis）。

## 発見の観点

承認の前後で台帳を読み比べた（data_inspection）。ペルソナはグラフレビューで承認の前に止まった（IK-1171）。

## 解決の観点

未解決。明示的合意の定義の確認が先。

## 一般化

同じ対象に複数の層の判断が残る仕組み全般で再発しうる。確かめ方: 一方の判断をした直後に他方の画面を開き、判断が見えるか・数えられるかを見る。
