---
id: IK-1257
title: "コース外の論文議論の痕跡（センチネル _doc:）を、わたしの地図が learning_courses の ID として引き、旅・近傍が「記録されていません」で終わる"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/corpus_roaming_design.md §15"
feature_context:
  realizing: "本人の問いの痕跡から、議論した論文の理論構成と、同じ部品を使う別の論文へ辿る"
  layers: [personal_network, corpus_roaming, discuss]
classification:
  axes:
    processing: [none]
    structure: [representation]
    connection: [target]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: high
    connection: high
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    構造軸 representation / 接続軸 target — コース外の議論の痕跡は course_id にセンチネル `_doc:{document_id}`（正本 core/discuss/context.py）を持つが、personal_graph/queries.fetch_course_document_ids はそれを learning_courses.id として引いて空集合を返した。範囲表示・旅の [1'] はコースの sources を前提にしており、議論した 1 論文に決まっているのに対象が空になった。あわせて、確定済みの同一性リンクの式が main ノードに束ねられていないとき、点ビューの糸（装置2）は何も出さなかった。
generalization:
  level: general
  general_form: "特別な値（センチネル）を持つ識別子を、通常の名前空間の ID として下流に流し、解決できずに空に縮退する"
pattern: id-namespace-conflated
discovery:
  perspective: [symptom_report, data_inspection]
  note: >-
    学生ペルソナ S3（統計・機械学習の修士・宇宙論は初めて）が実物で論文の海とコース外の議論を使い込んだ所見（uxsim/runs/goal_loop/r1/S3.md・画面の写し）を、是正担当が開発 DB（読み取りのみ）と作業ツリーのコードで確かめた。
resolution:
  perspective: [single_point_fix, carry_through]
  note: >-
    fetch_course_document_ids がセンチネルを正本関数 parse_document_context で 1 論文に解く（旅・近傍・暫定ノードの全経路がここを通る）。範囲表示はコース外の議論を FACT_RANGE_DOCUMENT_DISCUSSION で議論した論文の理論構成として出し、出口案内はコース外に無い着地画面ではなく開幕画面の式のボタン（discuss.js が式の明示アンカーを添える）を言う。論文単位の共通部品の糸（confirmed 同一性リンク → active で凍結版のある部品 → 閲覧できる別の論文）を範囲表示の事実文と旅のステップに足した（主語は論文で、記録の位置は主張しない）。
  landed_in:
    - "backend/core/personal_graph/queries.py"
    - "backend/core/personal_graph/nearby.py"
    - "backend/core/personal_graph/journey.py"
    - "frontend/public/js/discuss.js"
    - "frontend/public/js/corpus-sea.js"
    - "backend/tests/test_personal_map_document_discussion.py"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "共通部品の糸は実データでは出ていない（IK-1260: 確定済みの部品に凍結版が無い）"
      - "稼働中の API・画面では未確認（再ビルドが必要）"
      - "主張のチップから押した問いは主張の ID の形がグラフの参照と揃わず、範囲表示のまま"
related: []
view_of: []
history: []
---

## 課題

症状: 論文の海で議論した 2 問が、わたしの地図の旅で「この記録からたどれる道は、まだ記録されていません。」、近傍で「このトピックの教材は、まだ理論構成に対応づけられていません。」になった。

原因: センチネルの course_id をコースの ID として引き、議論した論文が範囲に入らなかった。

## 発見の観点

開発 DB（読み取りのみ）で本人の痕跡を引き、近傍・旅の関数を手元のコードで直接呼んで切り分けた（data_inspection）。

## 解決の観点

センチネルの解決を DB 読み取りの入口 1 か所に置いた（single_point_fix）。議論した論文と共通部品の対応を範囲表示と旅まで運んだ（carry_through）。

## 一般化

特別な値の ID は、正本の解釈関数で解いてから名前空間に入れる。
