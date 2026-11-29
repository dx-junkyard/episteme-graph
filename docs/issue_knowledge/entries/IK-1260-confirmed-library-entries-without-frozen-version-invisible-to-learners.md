---
id: IK-1260
title: "教員が確定した共通部品（review_status=confirmed）に凍結版が無く、学習者の旅・近傍の糸に出ない"
status: open
recorded_at: 2026-11-26
resolved_at: null
sources:
  - "docs/features/corpus_roaming_design.md §15"
feature_context:
  realizing: "教員が確定した共通部品を通して、学習者が同じ部品を使う別の論文へ辿る"
  layers: [image_library_l, concept_registry, personal_network]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [version]
    governance: [completion]
  axis_confidence:
    processing: medium
    structure: medium
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    統制軸 completion / 接続軸 version — 2026-11-26 に教員ペルソナが確定した 5 件（パワースペクトルの定義・CPL・Hu–Sawicki・Horndeski・FLRW）は library_entries.review_status=confirmed だが latest_version_no=0（凍結版なし）。学習者の経路は凍結版の名前だけを読む（IK-0954・fetch_library_entry_names）ため、確定済みの同一性リンクがあっても糸が生成されない。確定と公開（凍結）が別操作で、確定が完了に見える。
generalization:
  level: general
  general_form: "確定と公開を別の操作にした構造で、確定だけで終わり、読み手には何も届かない"
pattern: last-mile-missing
discovery:
  perspective: [data_inspection]
  note: >-
    学生ペルソナ S3（統計・機械学習の修士・宇宙論は初めて）が実物で論文の海とコース外の議論を使い込んだ所見（uxsim/runs/goal_loop/r1/S3.md・画面の写し）を、是正担当が開発 DB（読み取りのみ）と作業ツリーのコードで確かめた。
resolution:
  perspective: [pending]
  note: >-
    未解決（ライブラリ側の担当）。選択肢: 確定の画面で「学習者に見せるには凍結が必要」を事実文で出す / 確定と同時に初版を凍結する（L層の昇格規律に照らす判断が要る）。学習者側の経路（IK-1257）は凍結されれば糸を出す。
  landed_in: []
related: []
view_of: []
history: []
---

## 課題

症状: 議論した論文の式が CPL の共通部品に確定済みでも、わたしの地図に「共通部品『…』は論文『…』にも現れます」が出ない。

## 発見の観点

開発 DB（読み取りのみ）で library_entries と library_entry_versions を突き合わせた（data_inspection）。

## 解決の観点

未解決（pending）。

## 一般化

公開の弁が確定と別にあるなら、確定の場で公開がまだであることを言う。
