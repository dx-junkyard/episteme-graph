---
id: IK-1205
title: "共通に使う式との結線を全部描く表示規則が、モジュールの多い論文で線に埋もれて読めなくなる（小さい実例で決めた規則を規模の違う対象にそのまま適用した）"
status: resolved
recorded_at: 2026-11-23
resolved_at: 2026-11-23
sources:
  - "docs/features/theory_architecture_diagram_design.md"
feature_context:
  realizing: "理論モジュールを構成図の形で描く"
  layers: [graph_review]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: low
    connection: medium
    governance: low
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — frontend/public/js/theory-architecture.js が共通の式・吸い込み口との結線を既定で全部描く規則を持ち、見本の規模では成立したが、部品と共通の式が多い対象では線の数が受け渡しの線を覆った。表示規則の適用範囲の誤り。辞書の型としては閾値を別の規模にそのまま使った型に近いが、閾値ではなく描画量の規則なので確信度は低（近似）。
generalization:
  level: repo_pattern
  general_form: "小さい実例で決めた表示の規則を、規模の違う対象にそのまま当てて、量が増えると読めなくなる"
pattern: threshold-reused-across-regimes
discovery:
  perspective: [data_inspection]
  note: "実物の論文の応答を取り出して単体のページで描き、スクリーンショットで線が読めないことを見た。"
resolution:
  perspective: [representation_change]
  note: "常時描くのはモジュール間の受け渡しだけにし、共通の式・吸い込み口との結線は選んだ部品の分だけ描いた。"
  landed_in:
    - "frontend/public/js/theory-architecture.js"
  verification:
    methods: [manual_ui]
    unverified:
      - "さらに大きい規模の論文での読みやすさ"
      - "教員本人のブラウザでの目視は未実施"
related: []
view_of: []
history: []
---

## 課題

症状: 部品の多い論文で結線が受け渡しの線を埋め、図が読めない。

原因: 見本の規模で決めた「結線を全部描く」規則を、規模の違う対象へそのまま当てた。

## 発見の観点

実物の応答を描いて見た（data_inspection）。

## 解決の観点

常時描く情報を絞り、詳細は選択時だけ描くよう表現を変えた（representation_change）。設計書 §5.2 に理由がある。

## 一般化

表示規則は、対象の規模が違う実物で確かめる。量が増えても読める出し方（常時と選択時の分離）にする。
