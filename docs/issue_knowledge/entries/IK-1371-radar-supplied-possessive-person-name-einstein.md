---
id: IK-1371
title: "論文レーダーが要旨の所有格「Einstein's smooth continuum」から人名 1 語「Einstein」を検索語として供給し、en ダッシュの複合名「Press–Schechter」を 2 語に割った"
status: resolved
recorded_at: 2026-12-10
resolved_at: 2026-12-10
sources:
  - "docs/features/paper_radar_design.md §27"
feature_context:
  realizing: "起点の論文の主題に近い論文を、arXiv の検索で取った網から近さで並べて教員に提示する"
  layers: [paper_radar]
classification:
  axes:
    processing: [input_handling]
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
    処理軸 input_handling — 固有名の 1 語の判定が、直後の小文字の名詞（Doppler shifts）と大文字の語（Cubic Galileon）は修飾として除いていたが、
    所有格の 's を見ていなかった。また語の切り出しが en ダッシュで割れ、Press–Schechter の両側が 1 語の候補になった。
    構造・接続・統制は見たが要素なし。
generalization:
  level: repo_pattern
  general_form: "固有名の機械抽出で、別の語を修飾しているだけの名前の出現（所有格・ダッシュでつないだ複合名）を単独の主題として数える"
pattern: scope-widened-silently
discovery:
  perspective: [symptom_report, data_inspection]
  note: "LQG の総説の seed で Einstein が既定で有効に並んだ。開発 DB の前後比較で 2611.15188 の Press / Schechter も見つかった。"
resolution:
  perspective: [single_point_fix]
  note: >-
    所有格の出現は数えない（_is_possessive_occurrence）。英字に挟まれた en ダッシュ類は材料の段（strip_tex_for_phrases）で ASCII の
    ハイフンにそろえ、複合名を 1 語のまま保つ（Press-Schechter が供給される）。日本語の名詞が続く出現（Einstein フレーム）を落とす規則は、
    Euclid 型の Euclid まで落としたので取り下げた。
  landed_in:
    - "backend/core/paper_discovery/radar.py"
    - "backend/tests/test_paper_discovery_supply_terms.py"
  verification:
    methods: [guardrail, scratch_db]
    unverified:
      - "日本語の中心命題の「Einstein フレーム」のような修飾は残る（文字だけでは接尾辞と名詞を見分けられない）"
      - "引用の著者名（Kitaura and Sinigaglia の Kitaura）は理論名と区別できず残る"
related: [IK-1370, IK-1227]
view_of: []
history: []
---

## 課題

要旨の「physics beyond Einstein」は否定の文脈で外れていたが、「where Einstein's smooth continuum breaks down」の所有格の出現が
1 語の固有名として数えられ、「Einstein」が網を広げる語として供給された。

## 発見の観点

LQG の seed の応答と、開発 DB の 37 本の前後比較。

## 解決の観点

所有格の出現を数えない・en ダッシュの複合名を 1 語に保つ。変わったのは 2104.04394（Einstein が落ちた）と 2611.15188
（Press / Schechter → Press-Schechter）だけ。

## 一般化

名前の出現が別の語を修飾しているだけ（所有格・複合名の片側）のときは、その名前を単独の主題として数えない。
