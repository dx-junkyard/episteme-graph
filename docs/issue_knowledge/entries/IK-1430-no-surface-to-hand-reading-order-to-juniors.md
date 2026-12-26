---
id: IK-1430
title: "指導者が若手に「読む順・見る所・問い・次の方向」を渡す面が無く、指示をシステムの外に書くしかなかった"
status: resolved
recorded_at: 2026-12-11
resolved_at: 2026-12-11
sources:
  - "docs/features/reading_path_design.md"
feature_context:
  realizing: "指導者が若手に読む順と見る所と問いを渡し、若手がそこから論文との議論へ 1 手で進む"
  layers: [corpus_roaming, discuss]
classification:
  axes:
    processing: [none]
    structure: [representation]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: medium
    governance: low
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    構造軸 representation — 「誰が誰に、どの順で、どの論文のどこを、どの問いと共に読ませるか」を持つ行・型がどこにも無かった
    （作業台の枠は本人だけ・購読は分野の検索条件だけ・グループ共有は論文を渡すだけ・コースは解析済みの論文からの重い経路）。
    接続軸 information — 指導者の意図（順序・見る所・問い）が若手の画面へ届く経路が無く、システムの外のファイルに落ちた。
    処理軸は none（各面の処理は仕様どおり）。統制軸は low の none（誰が書くか・監視にしないかは設計で決めた事項で、欠陥の原因ではない）。
generalization:
  level: repo_pattern
  general_form: "利用者どうしの間で受け渡したい意図（順序・注目箇所・問い）を表す型がシステムに無く、受け渡しがシステムの外に落ちる"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [symptom_report]
  note: "LQG 周回でベテラン 2 名が若手 3 名に指示を渡せず（T1 所見 1・5、T2 §4-1 第 1 位）、若手 3 名とも「次の 1 本」で止まった。"
resolution:
  perspective: [first_class_state, fail_closed]
  note: >-
    紹介の枠（reading_paths・migration 112）を作業台とは別の種類として一級の行にした。書くのは research.work、宛先は既存の開示範囲の語彙
    （既定は本人のみ）。見る所は論文層 DTO の章・式の ID だけを受けてサーバがラベルを付け直す。読み手の可視性は必須引数で受け、
    閲覧できない論文の項目は題を出さず事実文だけ（渡しても閲覧権限は広がらない）。読み手は学習画面のサイドバーから開き、題 → document
    直付け discuss、問い → 入力欄に入れるだけ。読んだ印・閲覧の事実は記録しない。
  landed_in:
    - "backend/db/112_reading_paths.sql"
    - "backend/core/reading_paths/store.py"
    - "backend/core/reading_paths/projection.py"
    - "backend/api/routes/reading_paths.py"
    - "frontend/public/js/reading-path-view.js"
    - "frontend/public/js/reading-path-editor.js"
    - "backend/tests/test_reading_paths_api.py"
  principles:
    - principle: enforce-condition-in-query-with-required-argument
      use: consulted
      note: "読み手の可視集合を fetch_document_rows / project_path_for_reader の必須キーワード引数にし、題は ANY(:doc_ids) で積だけ引く。"
  verification:
    methods: [guardrail]
    unverified:
      - "実機の画面（学習画面のサイドバーの入口・モーダル・議論の入力欄への差し込み・書き手のページ）は開いていない"
      - "実際の論文で組んだ論文層 DTO からの見る所の選択肢（擬似 DTO でしか確かめていない）"
      - "LQG 周回での再演（若手が読む順から次の 1 本へ進めるか）"
related: []
view_of: []
history: []
---

## 課題

指導者が若手に「読む順・見る所・問い・次の方向」を渡す面が無く、指示をシステムの外に書くしかなかった。

## 発見の観点

LQG 周回でベテラン 2 名が若手 3 名に指示を渡せず（T1 所見 1・5、T2 §4-1 第 1 位）、若手 3 名とも「次の 1 本」で止まった。

## 解決の観点

紹介の枠（reading_paths）を作業台とは別の種類として一級の行にし、宛先は既存の開示範囲の語彙、見る所は論文層 DTO の ID、
読み手の可視性は必須引数で閉じた。読み手は学習画面のサイドバーから開き、題から論文との議論へ進む。

## 一般化

利用者どうしの間で受け渡したい意図（順序・注目箇所・問い）を表す型がシステムに無く、受け渡しがシステムの外に落ちる。
