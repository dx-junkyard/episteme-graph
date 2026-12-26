---
id: IK-1351
title: "式どうしのつながりの正規化を保存済みの成果に掛け直すと、前回の shared_symbol の入力が上流の宣言に化けて固定された"
status: resolved
recorded_at: 2026-12-05
resolved_at: 2026-12-05
sources:
  - "docs/architecture/knowledge_reproduction_review_2026-09-19.md §8"
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "解析をやり直すとき、保存済みの式の成果から導出のつながりを組み直す"
  layers: [pipeline_a, theory_artifacts]
classification:
  axes:
    processing: [none]
    structure: [representation]
    connection: [none]
    governance: [resume]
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
    統制 resume: 再実行のたびに正規化の出力が次の入力になり、同じ成果に 2 回掛けると結果が変わった（冪等でない）。
    構造 representation: 正規化の出力（shared_symbol の入力・相手の入力の写しである output_equation_ids）と
    上流の宣言が同じ欄に入り、読み直すときに区別していなかった。出所の欄はあったが、読み手が使っていなかった。
    処理: 個々の判定の条件ではなく、何を宣言として読むかの問題。
    接続: 段の間で値は落ちていない。
generalization:
  level: general
  general_form: "処理の出力が同じ欄に書き戻され、次の実行でそれを元の入力として読むため、再実行のたびに派生物が根拠に昇格する"
pattern: projection-mistaken-for-source
discovery:
  perspective: [data_inspection, boundary_walk]
  note: >-
    保存済みの成果に新しい規則を掛けて比べたとき、旧来の shared_symbol の入力が derivation_step として残り、規則で外れなかった。
    再実行 × 保存済みの成果の境界で見えた。
resolution:
  perspective: [representation_change, guardrail_fix]
  note: >-
    正規化済みの式（link_status か link_provenance を持つ）では、出所に derivation_step を持つ入力（と出所の記録の無い入力）だけを
    宣言として読み、shared_symbol / textual_reference だけの入力は捨てて計算し直す。output_equation_ids は写しなので読まない。
    宣言どうしの循環で落とした宣言は withheld_input_links から戻して同じ判断をする。出所も状態も無い古い成果は従来どおり読む。
  landed_in:
    - "src/episteme_graph/agents/symbol_registry/link_normalizer.py"
    - "src/tests/agents/symbol_registry/test_link_normalizer_structure.py"
  verification:
    methods: [guardrail, docker_e2e]
    unverified:
      - "出所の記録が無い古い成果の中に、正規化済みなのに状態も出所も持たない成果があるか"
related: [IK-1350]
view_of: []
history: []
---

## 課題

`EquationLinkNormalizer` は、正規化した結果を同じ `input_equation_ids` / `output_equation_ids` に書き戻す。次に同じ成果へ
掛け直すと、前回の `shared_symbol` の入力も「上流が宣言した入力」として読まれ、出所が `derivation_step` に化けて固定された。
規則を直しても、保存済みの成果には古い無関係な入力が残る形だった。

## 発見の観点

保存済みの成果に新しい規則を掛けた結果と、宣言だけに戻した成果に掛けた結果を比べた（`data_inspection`）。再実行と保存済みの
成果の境界（`boundary_walk`）で差が出た。

## 解決の観点

宣言と派生を出所で読み分ける（`representation_change`）。2 回掛けて全式が一致すること、旧い shared_symbol の入力が宣言に
昇格しないこと、出所の無い古い成果は従来どおり読むことをテストで固定した（`guardrail_fix`）。28 本で、2 回掛けた結果と、
宣言だけに戻した成果に掛けた結果が一致した。

## 一般化

処理の出力を入力と同じ欄に書き戻すなら、出所の印で読み分け、次の実行では元の入力だけを読む。そうしないと再実行のたびに
派生物が根拠になる。
