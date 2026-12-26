---
id: IK-1462
title: "中心命題が指す分割前の主張 ID を atomic な子へ展開する是正が片方の後段にしか無く、部品生成では参照がほとんど解決できず、子の区分も欠けて選抜の後ろに回っていた"
status: resolved
recorded_at: 2026-12-25
resolved_at: 2026-12-25
sources:
  - "docs/pipeline/agents.md"
  - "docs/pipeline/overview.md"
feature_context:
  realizing: "中心命題を支える主張を、部品の根拠として引けるようにする"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information, contract]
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
    確認済み: component_assembly の入力（seq 24176 / 24439）で thesis_nodes が親（span 単位・composite）の ID を指し、accepted_claims と available_claims には atomic な子しか無かった。展開は dsl_linking の中の私有関数だけにあった（IK-0807 が未是正と記した残り）。子の行は claim_tier が空で、選抜の順位が背景扱いになり、中心命題の子が一覧から落ちた。
generalization:
  level: general
  general_form: "二つの消費者が同じ参照を読むのに、参照の解決規則が片方の中に閉じていて、もう片方には解決できない参照が渡る"
pattern: rule-enforced-per-surface
discovery:
  perspective: [data_inspection]
  note: "実運転の応答者が、部品生成の入力で thesis の claim_id が分割前の ID を指すと注記していた。"
resolution:
  perspective: [canonical_source, carry_through]
  note: >-
    親子の展開・span との突合を共通モジュールに移し、両方の後段が使う。部品生成の子の行に、元の span の区分・役割・ブロックを補う。atomic な子の無い主張は根拠に引けないので、別のキーに分けて渡す。根拠に使える ID の説明を accepted_claims と available_claims の両方に直した。
  landed_in:
    - "src/episteme_graph/agents/claim_object_builder/downstream_claims.py"
    - "src/episteme_graph/agents/component_assembly/input_builder.py"
    - "src/episteme_graph/agents/component_assembly/prompt.py"
    - "src/episteme_graph/agents/dsl_linking/input_builder.py"
    - "src/tests/agents/claim_object_builder/test_downstream_claims.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "開発スタックでの流し直し（実際の LLM 応答で DSL と部品の根拠が良くなるか）は未実施"
      - "中心命題の再構成そのものの入力は span 単位のまま（後段で展開する）"
      - "部品の根拠が良くなったかの比較（参照の解決だけを見た）"
related: [IK-0719, IK-0807, IK-1460]
view_of: []
history: []
---

## 課題

中心命題の再構成は span 単位の主張を読むので、親の ID を返す。DSL 側は子へ展開していたが、部品生成は親の ID をそのまま渡し、一覧には子しか無かった。注記は「一覧の ID はすべて使える」と述べるが、中心命題の ID はどちらの一覧にも無かった。

## 発見の観点

部品生成の入力の中で、参照と二つの一覧を突き合わせた（`data_inspection`）。

## 解決の観点

解決規則の正本を一つにし、両方の後段に通した。実運転の応答から組み直した入力で、参照が一覧の中で解決し、区分の空いた行が無いことを確かめた。

## 一般化

一つの消費者の中で直した解決規則は、同じ参照を読む別の消費者には効かない。

## 2026-12-26 の流し直しでの確認

効いた。部品生成の要求（seq 24710・24780・24794・25051・25088・25158・25210 ほか）で、中心命題の参照は子の主張の ID に展開され、すべて一覧の
中で解決した。atomic な子の無い主張は別のキーに分かれて渡っている（24703・24710・25158）。是正前の同じ論文の要求（24686）では、参照の多くが
どちらの一覧にも無く、区分の空いた行もあった。

残り: 区分の空いた行が一部の入力に一行だけ残る（24710・25088・25158）。どの経路の主張かは追っていない。
