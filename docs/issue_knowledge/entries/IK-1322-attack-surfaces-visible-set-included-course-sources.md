---
id: IK-1322
title: "攻略の型の「現れる論文」と攻略の表が、コース経由で見える論文（開いて確かめられない論文）まで並べていた"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/attack_pattern_library_design.md"
feature_context:
  realizing: "攻略の型のライブラリの教員・研究者の面で、閲覧できる論文だけを並べる"
  layers: [auth_visibility, graph_review]
classification:
  axes:
    processing: [none]
    structure: [aggregation]
    connection: [condition]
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
    接続軸 condition — 一覧の可視集合（list_visible_document_ids = 公開テンプレートのコースの sources を含む）と、着いた先の判定
    （_ensure_document_viewable = 論文単位）が違い、一覧に出るのに開くと 404 の論文があった。構造軸 aggregation — 研究の面の
    「読める論文」の正本が無く、面ごとに学習者向けの集合を借りていた。処理・統制の軸は見たが要素なし。
generalization:
  level: general
  general_form: "一覧の可視集合と行き先の権限判定を別々に持つと、一覧に出るのに開けない項目ができる"
pattern: entry-scope-mismatch
discovery:
  perspective: [boundary_walk, data_inspection]
  note: "審判が c975bbb1（他教員の private 文書・公開テンプレートのコースの sources）で、空間・カードには出るが attack-readings・compare は 404 になることを DB と API で確かめた。"
resolution:
  perspective: [canonical_source]
  note: >-
    攻略の型の route の可視集合を services.list_research_visible_document_ids（論文単位で開ける論文だけ・担当 A が正本として新設）に替えた。
    関数が無い・失敗したときは空集合（fail-closed）。route から list_visible_document_ids を参照しないことをテストで固定。
  principles: []
  landed_in:
    - "backend/api/routes/attack_patterns.py"
    - "backend/tests/test_attack_patterns_teacher_candidates.py"
  verification:
    methods: [guardrail]
    unverified:
      - "正本の関数（担当 A）の着地前に書いたため、実関数との結合は全体テストでだけ確かめる。着地前は空集合に倒れる"
related: [IK-1313]
view_of: []
history: []
---

## 課題

攻略の型のカードの「現れる論文」・攻略の表・同じ妨げの別の攻略は、学習者向けの可視集合（コース経由の開示を含む）で論文を並べていた。
他の教員の private な論文が、公開テンプレートのコースに入っているだけで並び、開くと 404 になった。

## 発見の観点

一覧に出る論文を、行き先の権限判定で開けるか 1 本ずつ突き合わせた。

## 解決の観点

研究の面の「読める論文」を 1 つの正本に寄せ、一覧と行き先を同じ範囲にした。

## 一般化

一覧の可視集合は、行き先の権限判定と同じ正本から取る。
