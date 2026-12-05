---
id: IK-1215
title: "装置模型の部品（ショット雑音・平均化）に、定義の文に語が現れただけの宇宙論の記号が候補として結び付く"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/shared_library_vision_design.md"
  - "docs/features/concept_registry_design.md"
feature_context:
  realizing: "記号を共通の概念に結ぶ"
  layers: [concept_registry, frontend_admin_ui]
classification:
  axes:
    processing: [logic]
    structure: [representation]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    構造軸 representation — 規則 ⑥ は語境界の一致だけを見て、結び先の種類（信号への操作である装置模型か、理論の量か）を区別しなかった。「平均」「雑音」の語で別物が結ばれた。
generalization:
  level: repo_pattern
  general_form: "同じ語が種類の違う対象を指すのに、語の一致だけで同一性の候補を作る"
pattern: same-name-different-referents
discovery:
  perspective: [symptom_report, data_inspection]
  note: "T1・S2 が候補カードで気づき、DB で記号の候補 9 本すべてが装置模型の部品宛てだと確かめた。"
resolution:
  perspective: [single_point_fix, state_transition]
  note: "symbol_concepts の照合から装置模型の 3 種別を外し、規則の実行時に誰も判断していない既存の候補を rule_retired の印で倒す（行は消さない）。詳細の［記号の候補を探す］は装置模型では理由の事実文を返す。"
  landed_in:
    - "backend/core/library/symbol_concepts.py"
    - "backend/api/routes/library.py"
  verification:
    methods: [guardrail]
    unverified:
      - "既存 9 本の整理は次に規則が走ったとき（パイプラインか［記号の候補を探す］）に効く — 実 DB では未実行"
      - "記号の表示崩れ（空白の落ちた canonical_symbol）は本件では直していない（IK-1222 / IK-1223 の側）"
related: []
view_of: []
history: []
---

## 課題

装置模型の部品（ショット雑音・平均化）に、定義の文に語が現れただけの宇宙論の記号が候補として結び付く。教師・学生のペルソナが実物の開発スタックで使い込んだ所見（goal_loop r1）から起票した。

## 発見の観点

T1・S2 が候補カードで気づき、DB で記号の候補 9 本すべてが装置模型の部品宛てだと確かめた。

## 解決の観点

symbol_concepts の照合から装置模型の 3 種別を外し、規則の実行時に誰も判断していない既存の候補を rule_retired の印で倒す（行は消さない）。詳細の［記号の候補を探す］は装置模型では理由の事実文を返す。

## 一般化

同じ語が種類の違う対象を指すのに、語の一致だけで同一性の候補を作る。
