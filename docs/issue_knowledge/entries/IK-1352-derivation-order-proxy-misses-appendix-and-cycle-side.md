---
id: IK-1352
title: "式どうしのつながりの規則が文書の順を導出の向きの代わりにしているため、付録で導く論文・循環を切る側・順の取れない経路で向きを誤る"
status: open
recorded_at: 2026-12-05
resolved_at: null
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
    処理 logic: 「前にある定義が上流」という条件は、結果を本文で先に書き付録で導く論文では逆に働く。2 本循環を切るときの
    「記号の定義の向き」も、本文の式の直後の where 節で定義する形では逆の側を残すことがある。必要な入力が規則で外れ、
    手順ごと外れるものもある。いずれも判定の条件の限界。
    接続 meaning: 後段は入力を導出の向きと読むが、規則は文書の順を向きの代わりに使っている。
    構造: 付録・where 節の所属を表す欄が無いことが原因かは確かめていない。所属を候補の位置から取れるなら規則の条件で足りるので none とした。
    統制: 手続や順序の問題ではない。
generalization:
  level: general
  general_form: "並びの順を因果や導出の向きの代わりに使うため、並びと向きが食い違う文書で向きが逆になり、並びの取れない入力では関係そのものが消える"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [data_inspection, adversarial_review]
  note: >-
    規則を直したあとで作り直した 8 本を点検役が再点検し、本文の導出と手順の入力の向きを突き合わせて残った型を拾った。
resolution:
  perspective: [pending]
  note: >-
    未解決。付録の中の式には付録の中と本文の定義だけを上流として許す、where 節の所属を候補の位置から持つ、などの案があるが
    実測していない。出力の検査で「入力の無い結果・関係式」が誤りになる式が増えた件の扱い（link_status の語彙を足すか、
    序論の先出しを review に回すか）も決めていない。
  landed_in: []
related: [IK-1350, IK-1353]
view_of: []
history: []
---

## 課題

IK-1350 の是正のあとに残った、文書の順を手掛かりにすることの限界。

- 結果（成長の式など）を本文で先に示し、付録で導く論文では、付録の導出の途中の式に本文の結果が上流として付き、導出が逆向きに
  読まれる（06b3d852 は再点検でも「直してから使う」のまま）。
- 2 本の循環を切るとき、正しい側（定義 → 本文の式）を落として逆の側を残すことがある（99a7b8ba の指示関数と重み付きの場、
  83d927b7 の M・B̂・x_12）。where 節で定義する式で起きている。
- 必要な入力まで外れ、手順ごと消えるものがある（842bd9cb の c_eff の定義・Fourier の推定量、83d927b7 の b_e・K_GR）。
- GROBID 経路の成果は block_id が番号の列にならず順が取れないため、`shared_symbol` が付かなくなる。今回の 28 本に GROBID の
  成果は無く、実測していない。
- 出力の検査（`export_validation_gate.py` の `EQ_RESULT_RELATION_WITHOUT_INPUT`）で誤りになる式が増えた。誤ったつながりで
  隠れていた「上流の無い結果」が正直に出た形だが、扱いは決めていない。

## 発見の観点

作り直し後の再点検（`data_inspection`）で、前回の指摘が直ったか・新しく出たかを手順ごとに確かめた。是正を壊すつもりで
読む見方（`adversarial_review`）で、循環を切った側の向きまで追った。

## 解決の観点

未解決。何が分かれば解けるか: 付録・where 節の所属を、文書構造と候補の位置から決定論で取れるか。取れるなら順の規則に
「所属の中での前後」を足す。GROBID 経路の成果を 1 本通して実測する。

## 一般化

並びの順は向きの近似にすぎない。並びと向きが食い違う構成（結果の先出し・付録・後置の定義）を試しの入力として持ち、
近似が外れる所を数えてから規則にする。
