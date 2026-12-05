---
id: IK-1266
title: "記号の照合キーが大文字小文字を畳むため、T と t・\\mathcal{S} と s を同じ記号として突き合わせる"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/paper_pair_compare_design.md"
feature_context:
  realizing: "2 本の論文の式・記号・手続きを並べ、同じ道具と違う道具を突き合わせる"
  layers: [graph_review, concept_registry]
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
    構造軸 representation — symbol_match_key（theory_modules.schema）が最後に lower() し、書体命令も外すため、作用 \\mathcal{S} と略記 s、応力の跡 T と時間 t が同じキーになった。
generalization:
  level: general
  general_form: "照合用に正規化したキーが、別の量を区別する情報（大文字小文字）まで落とす"
pattern: same-name-different-referents
discovery:
  perspective: [data_inspection]
  note: >-
    博士課程のペルソナ S2 の所見を、是正担当が開発 DB（読み取りのみ）の実物 5 組で確かめた。
resolution:
  perspective: [representation_change]
  note: >-
    比較ではキーに加えて大文字小文字を残す署名（compare.case_signature）の一致を要求した。正本のキーは他の利用者（構成図・シミュレーション）のため変えていない。
  landed_in: [backend/core/paper_compare/compare.py]
  verification:
    methods: [guardrail, scratch_db]
    unverified: ["symbol_match_key を使うほかの面（理論モジュールの入出力記号など）は未確認"]
  principles:
    - principle: route-all-surfaces-through-one-point
      use: consulted
      note: "比較の規則は core/paper_compare の 1 箇所に置き、画面は素通しにした"
related: []
view_of: []
history: []
---

## 課題

症状: EFT × Horndeski の比較で、作用 S と略記 s が「両方にある記号」に並んだ。

## 発見の観点

開発 DB（読み取りのみ）の実物の組で比較の出力を確かめた。

## 解決の観点

設計書 paper_pair_compare_design.md の実装記録を参照。

## 一般化

frontmatter の general_form を参照。
