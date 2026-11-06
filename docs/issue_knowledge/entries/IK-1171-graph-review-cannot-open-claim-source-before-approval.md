---
id: IK-1171
title: "グラフレビューのノード一覧から主張の原文・根拠を開く導線が無いため、根拠を読まないと承認しない教員が承認の前で止まる"
status: open
recorded_at: 2026-11-06
resolved_at: null
sources:
  - "docs/architecture/persona_enactment_testing_design.md"
  - "docs/features/graph_dialogue_review_design.md"
feature_context:
  realizing: "教員がグラフレビューで観測系の主張の原文と根拠を読み、承認する"
  layers: [graph_review, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [target]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: low
    connection: medium
    governance: low
  proposals: []
  cause_status: hypothesis
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    仮説: 接続軸 target — グラフレビューの一覧はノードの review_status・publish_ready
    等を出すが、主張の原文（source_quote）・根拠のチャンクへ渡る対象の参照を持たない。IK-1162（ノードが論理要素に解決されない）と同じく、図の要素から根拠を開く経路が欠けている。確定に要る確認:
    グラフレビューの画面に主張の原文を開く操作が別の場所にあるか（ペルソナの見落としか、導線の不在か）。
generalization:
  level: repo_pattern
  general_form: "承認の画面から承認対象の根拠へ渡る導線が無く、根拠を読んでから判断する利用者が判断の前で止まる"
pattern: last-mile-missing
discovery:
  perspective: [reproduction]
  note: >-
    sim-sandbox E-0012（2026-11-06・campaign c-sandbox-p01-simlab-teacher・te-03-meticulous-seminar・コース 1bad7d9f・対象版
    820ca694） の run 1（20261106T141256Z-88619）手 10。te-03 は「承認の根拠となる原文を開いて確認できない」と承認を保留して gave_up。審判 C が blocked
    として拾った。
resolution:
  perspective: [pending]
  note: >-
    未解決。候補: グラフレビューの主張の行に原文と出典チャンクを開く操作を置く（ノード対話を経由しない）。IK-1162 の候補②と同じ方向。
  landed_in: []
related: [IK-1162, IK-1170]
view_of: []
history: []
---

## 課題

症状: 教員がグラフレビューで主張の原文・根拠を開けず、承認しないまま止まる。

原因（仮説）: 承認の画面から根拠への導線が無い（basis）。

## 発見の観点

精読型の教員ペルソナの通しで、承認の前で止まった（reproduction）。

## 解決の観点

未解決。画面に別の導線があるかの確認が先。

## 一般化

承認・確定の画面全般で再発しうる。確かめ方: 承認対象を承認の画面から一操作で原文まで辿れるかを見る。
