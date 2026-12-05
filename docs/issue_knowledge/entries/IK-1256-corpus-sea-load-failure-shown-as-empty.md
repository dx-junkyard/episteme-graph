---
id: IK-1256
title: "論文の海で一覧の取得に失敗したとき、「この分野で閲覧できる論文はまだありません」と空の状態を言う"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/corpus_roaming_design.md §15"
feature_context:
  realizing: "分野の地図の上で、閲覧できる論文を一覧する"
  layers: [corpus_roaming, frontend_learning_ui]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [none]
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
    処理軸 logic — corpus-sea.js の getJson が 404・5xx・通信失敗をすべて null に丸め、一覧は null を空配列として「論文はまだありません」を出した。失敗と空を分ける分岐が無かった。
generalization:
  level: general
  general_form: "取得の失敗と結果が空であることを同じ値に丸め、空の文言で失敗を言い換える"
pattern: failure-reported-as-success
discovery:
  perspective: [symptom_report]
  note: >-
    学生ペルソナ S3（統計・機械学習の修士・宇宙論は初めて）が実物で論文の海とコース外の議論を使い込んだ所見（uxsim/runs/goal_loop/r1/S3.md・画面の写し）を、是正担当が開発 DB（読み取りのみ）と作業ツリーのコードで確かめた。
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: >-
    取得を「取れた / 404 / 失敗」に分ける fetchJsonResult を置き、骨格と一覧の失敗は「読み込めませんでした。」と再読み込みのボタンにした。分野の一覧の失敗も事実文にした。空の文言は取得に成功して空のときだけ。
  landed_in:
    - "frontend/public/js/corpus-sea.js"
    - "backend/tests/test_corpus_sea_render_and_map_ui_static.py"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "サーバが実際に 5xx を返す状況での画面（失敗の再現はしていない）"
related: []
view_of: []
history: []
---

## 課題

症状: サーバが落ちた日に、論文の海が「この分野で閲覧できる論文はまだありません。」と出た。

原因: 取得の失敗を空と同じ値に丸めていた。

## 発見の観点

所見の画面の写しと、取得関数の分岐を突き合わせた（symptom_report）。

## 解決の観点

取得の結果を 3 つに分ける 1 か所の関数を置いた（single_point_fix）。

## 一般化

「無い」と言えるのは、取れて空だったときだけ。
