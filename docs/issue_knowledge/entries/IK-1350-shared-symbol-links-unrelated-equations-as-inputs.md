---
id: IK-1350
title: "式どうしのつながりの shared_symbol 規則が、記号の字面の一致だけで無関係な式を手順の入力に結んでいた"
status: resolved
recorded_at: 2026-12-05
resolved_at: 2026-12-05
sources:
  - "docs/architecture/knowledge_reproduction_review_2026-09-19.md §8"
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "論文の式どうしの導出のつながりを組み、手法の型・攻略の読み取りと理論操作グラフの材料にする"
  layers: [pipeline_a, theory_artifacts]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [meaning]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理 logic: 決定論の正規化が「ある記号を定義する式 → その記号を使う式」を文書全体で全部結ぶ条件になっていて、
    文書の順・再定義・値の設定・共通の定義の束を見ていなかった。判定の条件そのものの誤り。
    接続 meaning: 後段（導出チェーン・読み取りの材料）は入力を「導出に使った式」と読むが、この規則が作る入力は
    「同じ字面の記号を含む」だけの関係で、段の間で入力の意味がずれていた。
    構造: 出所を表す欄（link_provenance）は既にあり、表現の不足ではない。
    統制: 上流の AI の判断ではなく決定論の規則が出どころで、確定の手続や順序の問題ではない。
generalization:
  level: general
  general_form: "共通の名前を含むことを関係の根拠にして結び、順序・再定義・共通の土台を見ないため、無関係なものが前段として積まれる"
pattern: fallback-fabricates-missing-link
discovery:
  perspective: [data_inspection, invariant_audit]
  note: >-
    読み取りを流す前に、点検役が式の手順の入力と論文の本文を突き合わせ、ほぼ全論文で無関係・逆向きの入力と 2 本の循環を見つけた。
    入力の出所（link_provenance）を数えると、指摘の大半が shared_symbol だった。
resolution:
  perspective: [single_point_fix, explicit_contract]
  note: >-
    上流の宣言は変えず、shared_symbol だけを構造の手掛かりで絞った（文書の順 / 直前の定義 1 つ / 値の設定は定義に使わない /
    共有の基礎 / 宣言どうしの 2 本循環）。外した入力は捨てず withheld_input_links に理由つきで残す契約にした。
    1 文字の記号を同じ節に限る案・共有の基礎を常に外す案・閾値を上げる案は、入力の無い式や束が増えるため採らなかった。
  landed_in:
    - "src/episteme_graph/agents/symbol_registry/link_normalizer.py"
    - "src/episteme_graph/agents/equation_semantics/schema.py"
    - "src/tests/agents/symbol_registry/test_link_normalizer_structure.py"
    - "docs/pipeline/agents.md"
  verification:
    methods: [guardrail, docker_e2e, reproduction_rerun]
    unverified:
      - "GROBID 経路の成果（block_id が番号の列にならず順が取れない）での挙動"
      - "点検で問題なしとされた手順から外れた入力のうち、本当に必要だったものの見極め"
      - "点検の注記は判定者 1 人分の手での書き起こし"
related: [IK-1351, IK-1352, IK-1353]
view_of: []
history: []
---

## 課題

知識の空間で「攻略の型」「手法」が出ない論文があり、読み取りを残りの論文に流す前に材料を点検した。式の手順の入力に、
その式の導出に使わない式（字面が同じ別物の記号の定義・計量やハッブル率のような共通の定義の束・後ろにある下流の式）が
付いていた。互いを入力にする 2 本の循環もあった。

原因は AI の判断ではなく、決定論の `EquationLinkNormalizer` の `shared_symbol` 規則だった。記号の定義を持つ式を、その記号を
使う式すべての入力にしていたため、文書の順・再定義・値の設定（`a = 5`）を区別できなかった。読み取りはこの入力を
「導出に使った式」として読むので、無関係な入力が手法の型・攻略の材料に混ざる。

## 発見の観点

実データの点検（`data_inspection`）で、手順ごとに入力の式と本文の導出を突き合わせた。「情報を落とさない・出所を正直に」
の原則（`invariant_audit`）に照らし、入力の出所の記録から規則の出どころを特定した。

## 解決の観点

規則 1 か所の条件を直す（`single_point_fix`）。そのうえで外した入力を `withheld_input_links` に理由つきで残す契約にした
（`explicit_contract`）。28 本で、点検が無関係・逆向きと指摘した入力の大半が消えた。残った型は IK-1352・IK-1353。

## 一般化

「同じ名前を含む」は関係の根拠にならない。名前の一致で前段を補うときは、順序・最寄りの定義・共通の土台を条件に入れ、
外したものを捨てずに残す。
