---
id: IK-1295
title: "構成図の札・related の事実文に合成主張の英語の定型文（An equation of this paper defines FoM.）が出る"
status: resolved
recorded_at: 2026-11-27
resolved_at: 2026-11-27
sources:
  - "docs/features/shared_library_vision_design.md"
feature_context:
  realizing: "理論モジュールの札に理論対象を日本語と記号で示す"
  layers: [graph_review, theory_artifacts]
classification:
  axes:
    processing: [logic]
    structure: [none]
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
    処理軸 logic — 記号抽出の正規表現が $…$ 区切りの記号しか取らず、取れないと本文の補欠に落ちた。保存行のラベルにも残る。
generalization:
  level: general
  general_form: "英語を出さない規律が一部の経路（記号の抽出に失敗したときの補欠）を通らない"
pattern: rule-enforced-per-surface
discovery:
  perspective: [data_inspection, trace_walk]
  note: "教師ペルソナ T1 第 3 周の所見を開発 DB（読み取り専用）で確かめた。"
resolution:
  perspective: [single_point_fix, guardrail_fix]
  note: "記号を $ なしでも取り、補欠の本文は日本語を含むときだけ使う。related は保存行の英語定型文を読み時に記号へ置き換える。"
  landed_in:
    - "backend/core/theory_modules/builder.py"
    - "backend/tests/test_library_growth_attachments.py"
  verification:
    methods: [guardrail]
    unverified:
      - "稼働中の API への反映と段の流し直し（指揮者が行う）"
related: []
view_of: []
history: []
---

## 課題

構成図の札・related の事実文に合成主張の英語の定型文（An equation of this paper defines FoM.）が出る

## 発見の観点

教師ペルソナの所見を、開発 DB（読み取り専用）の行と artifact で確かめた。

## 解決の観点

全経路が通る 1 箇所で直し、ガードレールのテストで固定した。

## 一般化

frontmatter の general_form のとおり。
