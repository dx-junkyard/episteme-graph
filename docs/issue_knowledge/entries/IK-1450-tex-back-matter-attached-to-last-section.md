---
id: IK-1450
title: "TeX の後付け（参考文献・謝辞）が最後の節の中身として扱われ、最後の章の表示と章ごとの検索に書誌が混ざった"
status: resolved
recorded_at: 2026-12-12
resolved_at: 2026-12-12
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "TeX から取り込んだ論文の章が、その章の本文だけを中身として持つ"
  layers: [pipeline_a]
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
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    構造軸 representation — 後付けのブロックは「非本文」の印を持つのに、所属の欄には直前の節（最後の章）が入り、
    「どの章にも属さない」を表せていなかった。印を読まない読み手（章の表示・章の題での絞り込み）が書誌を章の中身として読んだ。
generalization:
  level: repo_pattern
  general_form: "種別の印は付けたが所属の欄は直前の値を引き継ぎ、印を読まない読み手が別種の項目を同じまとまりの中身として扱う"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [symptom_report]
  note: >-
    LQG 周回 第 5 周: 入門講義の最後の章に書誌の区画が 4 つ入り、議論の検索で書誌の題名が本文の章より上に来た
    （頭脳の報告「抜粋が参考文献の並びだけ」）。検索の側の除外は IK-1448。
resolution:
  perspective: [representation_change]
  note: >-
    tex_archive.add_back_matter が後付けのブロックを節に属させない（section_id=None）。非本文の印（raw.back_matter）は残す。
  landed_in:
    - "backend/core/document_pipeline/tex_archive.py"
    - "backend/tests/test_tex_back_matter_section.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "既存の教材（再解析まで最後の章に書誌が残る。検索からは IK-1448 で外れている）"
related: [IK-1448]
view_of: []
history: []
---

## 課題

TeX の `thebibliography` と謝辞のブロックが、直前の節（最後の章）に属するものとして保存され、最後の章の表示と章ごとの検索に書誌が混ざった。

## 発見の観点

LQG 周回 第 5 周の症状報告（議論の材料が参考文献の並びだけだった）。

## 解決の観点

後付けのブロックは節に属させない。非本文の印は残し、落とさない。入門講義の実物の原稿を是正後の取り込みに通し、後付けのブロックがどの節にも属さず、最後の章のブロックが本文だけになることを確かめた（2026-12-12）。

## 一般化

種別の印は付けたが所属は直前の値を引き継ぎ、印を読まない読み手が別種の項目を同じまとまりの中身として扱う。
