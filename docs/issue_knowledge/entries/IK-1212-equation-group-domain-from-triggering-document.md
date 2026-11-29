---
id: IK-1212
title: "複数論文にまたがる式の候補の分野が、解析を流した 1 本の論文の run の分野で決まる"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/shared_library_vision_design.md"
  - "docs/features/concept_registry_design.md"
feature_context:
  realizing: "共通部品を分野別に見る"
  layers: [concept_registry, frontend_admin_ui]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [target]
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
    接続軸 target — 候補の分野を決める対象が「支持する論文すべて」でなく「この段を流した論文」になっていた。その論文の run の分野（旧既定 particle_physics）で宇宙論の式が素粒子物理に入った。
generalization:
  level: repo_pattern
  general_form: "複数の対象にまたがる値を、処理を起こした 1 つの対象の属性で決める"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [symptom_report, data_inspection]
  note: "T1 がパワースペクトルの定義の候補が素粒子物理にあるのを見つけ、支持 5 論文の分野を DB で引いて 1 本だけが particle_physics だと確かめた。"
resolution:
  perspective: [single_point_fix, first_class_state]
  note: "identity_candidates.group_domain_key が支持論文すべての分野が一致したときだけその分野、それ以外は unassigned。誤りを直す操作として POST /entries/{id}/domain（監査つき）と詳細の選択を足した。既にある行は自動では書き換えない。"
  landed_in:
    - "backend/core/library/identity_candidates.py"
    - "backend/core/library/store.py"
    - "backend/api/routes/library.py"
    - "frontend/public/js/admin-library-tools.js"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "確定済みのパワースペクトルの定義の分野の付け替え（教員の操作に委ねる）"
      - "画面での目視（反映前）"
related: []
view_of: []
history: []
---

## 課題

複数論文にまたがる式の候補の分野が、解析を流した 1 本の論文の run の分野で決まる。教師・学生のペルソナが実物の開発スタックで使い込んだ所見（goal_loop r1）から起票した。

## 発見の観点

T1 がパワースペクトルの定義の候補が素粒子物理にあるのを見つけ、支持 5 論文の分野を DB で引いて 1 本だけが particle_physics だと確かめた。

## 解決の観点

identity_candidates.group_domain_key が支持論文すべての分野が一致したときだけその分野、それ以外は unassigned。誤りを直す操作として POST /entries/{id}/domain（監査つき）と詳細の選択を足した。既にある行は自動では書き換えない。

## 一般化

複数の対象にまたがる値を、処理を起こした 1 つの対象の属性で決める。
