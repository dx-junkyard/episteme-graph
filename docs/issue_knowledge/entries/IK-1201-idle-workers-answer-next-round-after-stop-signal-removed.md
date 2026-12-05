---
id: IK-1201
title: "停止の合図を外して次の周を始めたとき、待機中だった前の周の応答役が新しい周の要求に応え、別のモデルの応答が混ざった"
status: open
recorded_at: 2026-11-21
resolved_at: null
sources:
  - "docs/architecture/improvement_cycle.md"
feature_context:
  realizing: "LLM の肩代わり役を入れ替えて、同じ処理を別のモデルでやり直す"
  layers: [cycle_implementation]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [target]
    governance: [ordering]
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
    統制軸 ordering —
    前の周の応答役がすべて終了したことを確かめる前に、停止の合図を外して次の周の処理を起動した。待機中だった応答役 2
    体が合図の消えたのを見て応答を再開した。接続軸 target — 要求の置き場が周をまたいで共通で、要求に「どの周・どの
    モデルが応えるべきか」の宛先が無いため、どの応答役でも取れた。処理軸・構造軸は none。
generalization:
  level: general
  general_form: "共有の受け皿から仕事を取る作業者を入れ替えるとき、前の作業者の終了を確かめずに次を流し、仕事に宛先が無いので前の作業者が取ってしまう"
pattern: scope-widened-silently
discovery:
  perspective: [data_inspection]
  note: >-
    Sonnet の応答役で 20 本を解析した後、Opus でやり直す周を始めた（2026-11-
    21）。前の周の応答役の終了報告に、新しい周の要求の番号が含まれていた。応答ファイルの名前から、混ざったのは 20
    件と特定した。
resolution:
  perspective: [pending]
  note: >-
    未解決（運転の手順で回避中）。次の周は、前の応答役の終了報告をすべて受けてから始める。恒久策は、要求の取得を工程と担当で
    絞る仕組み（今回の後半で足した振り分け）を最初から使い、周ごとに受け皿を分けること。
  landed_in: []
related: []
view_of: []
history: []
---

## 課題

症状: 別のモデルでやり直した解析に、前のモデルの応答が混ざった。比較では項目単位で除外できたが、成果にはそのまま入った。

原因: 前の周の応答役の終了を確かめずに次の周を始めた。要求に宛先が無かった。

## 発見の観点

応答役の終了報告の番号と、応答ファイルの名前を突き合わせた（data_inspection）。

## 解決の観点

未解決（pending）。方針は resolution.note に書いた。

## 一般化

作業者を入れ替えるときは、先に前の作業者を止め切る。仕事には宛先を付ける。
