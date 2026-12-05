---
id: IK-1219
title: "EFTofLSS の中核の道具（Π^[n] 基底・カウンター項・η=lnD）が式の候補に立たない"
status: open
recorded_at: 2026-11-26
resolved_at: null
sources:
  - "docs/features/shared_library_vision_design.md"
  - "docs/features/concept_registry_design.md"
feature_context:
  realizing: "論文をまたいで同じ道具を同じものとして扱う"
  layers: [concept_registry, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [representation]
    connection: [none]
    governance: [none]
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
    構造軸 representation — 規則 ⑦ は式の字句の骨格の一致しか表せず、定義の式（≡）や再帰定義のように書き方が論文ごとに違う同一性・手続きの同一性を表せない。
generalization:
  level: repo_pattern
  general_form: "同一性の判定が表層の形に限られ、定義・手続きとしての同一性を表せない"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [symptom_report, data_inspection]
  note: "S2・T1 が EFT 論文どうしの候補 0 件を確かめた（S2-F4・T1 物語 4）。"
resolution:
  perspective: [pending, deferred_decision]
  note: "未解決。導出規則の限界として設計書 §12.6 に事実を書いた。受け皿は人が結ぶ経路（作業台の部品の共有 → ライブラリの候補）で、作業台側は別担当。"
  landed_in: []
related: []
view_of: []
history: []
---

## 課題

EFTofLSS の中核の道具（Π^[n] 基底・カウンター項・η=lnD）が式の候補に立たない。教師・学生のペルソナが実物の開発スタックで使い込んだ所見（goal_loop r1）から起票した。

## 発見の観点

S2・T1 が EFT 論文どうしの候補 0 件を確かめた（S2-F4・T1 物語 4）。

## 解決の観点

未解決。導出規則の限界として設計書 §12.6 に事実を書いた。受け皿は人が結ぶ経路（作業台の部品の共有 → ライブラリの候補）で、作業台側は別担当。

## 一般化

同一性の判定が表層の形に限られ、定義・手続きとしての同一性を表せない。
