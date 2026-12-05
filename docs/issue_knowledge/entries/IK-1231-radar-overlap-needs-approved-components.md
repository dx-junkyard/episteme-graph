---
id: IK-1231
title: "論文レーダーの部品との重なり（≒）が承認済み部品だけを材料にするため、承認前の教材（研究目的で集めた論文）では永久に空"
status: deferred
recorded_at: 2026-11-26
resolved_at: null
sources:
  - "docs/features/paper_radar_design.md §26"
feature_context:
  realizing: "起点の論文の主題に近い論文を、arXiv の検索で取った網から近さで並べて教員に提示する"
  layers: [paper_radar, paper_discovery]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [none]
    governance: [assignment]
  axis_confidence:
    processing: medium
    structure: medium
    connection: low
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    統制軸 assignment — radar._seed_component_labels は承認済み（component）だけを重なりの材料にする（§12.3・§17 の「承認前の部品は使わない — PD3 / KR2」）。承認前の部品を未確認ラベル付きで出すかは、確定の担当の解釈を変える判断なので是正担当は実装しなかった。なお開発 DB の部品名は「Horndeski action and field equations」のような説明的な長い名前で、要旨への部分一致で当たる見込みは低い。
generalization:
  level: repo_pattern
  general_form: "人の確認を材料の前提にした機能が、確認の行為をしない利用者には永久に空になる"
pattern: completion-defined-by-proxy
discovery:
  perspective: [symptom_report, invariant_audit]
  note: "教師ペルソナ T2 が実物の教材 06b3d852 / 18f79546 / bf2204b2 でレーダーを使い込み、所見として記録した（uxsim/runs/goal_loop/r1/T2.md）。是正担当が保存済みの応答 JSON と開発 DB（読み取りのみ）で原因を確かめた。"
resolution:
  perspective: [deferred_decision]
  note: "判断点としてオーナーに返す（推奨: 承認前の部品は使わない。重なりは compare（AI の比較）の overlaps で承認前の部品リストを「承認前」と付けて渡す既存の経路 §22.5 が受け皿になる）。"
related: []
view_of: []
history: []
---

## 課題

症状: 3 起点とも「承認済みの理論部品が無いため、部品との重なりは出していません」。

## 発見の観点

教師ペルソナ T2 の所見（uxsim/runs/goal_loop/r1/T2.md）を §17 の不変条項と突き合わせた。

## 解決の観点

未解決（オーナー判断待ち）。

## 一般化

人の確認を材料の前提にする機能は、確認しない利用者の経路を確かめる。

## 判断点

承認前の部品を未確認ラベル付きで重なりに出すかは、§17 の「承認前の部品は使わない（PD3 / KR2）」の解釈を変える。是正担当は実装せず、オーナー判断に返した。
