---
id: IK-1453
title: "TeX の題・著者を波括弧 1 段の入れ子までの正規表現で読み、題がファイル名になり、著者名に連絡先と肩付きの印が混ざった"
status: resolved
recorded_at: 2026-12-24
resolved_at: 2026-12-24
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "TeX から取り込んだ論文の題と著者名が、原稿の書き方によらず一覧でそのまま読める"
  layers: [pipeline_a]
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
    処理軸 input_handling — 題と著者の引数の読み取りが入れ子 1 段までの正規表現で、題の脚注の中に引用命令がある形（2 段）に
    当たらず、題の推定にも失敗してファイル名に落ちた。著者欄では注の命令の本文と所属の肩付きの印を名前から外していなかった。
    表現・段階間の受け渡し・統制は変えずに直るので他の軸は none。
generalization:
  level: repo_pattern
  general_form: "入れ子を持つ入力の文法を固定の深さまでしか読まず、超えた形を黙って取り落として代替値が出る"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection]
  note: "論文の追加取り込み（2026-12-24）で、教材一覧の題がファイル名になり、著者名に連絡先が混ざっていた。"
resolution:
  perspective: [single_point_fix]
  note: >-
    題・著者の引数を入れ子の深さを問わない括弧の対応読みで取り（閉じ括弧が無ければ空にして題の推定の経路へ）、著者欄からは
    注の命令と肩付きの印を外す。旧の正規表現は撤去。
  landed_in:
    - "backend/core/document_pipeline/tex_archive.py"
    - "backend/tests/test_pdf_ligature_repair.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "既に取り込み済みの教材の題（自動では直らない。発見した 1 本は手で直した）"
      - "節の見出しなど、同じ 1 段の入れ子の正規表現を使う他の命令"
related: [IK-1443, IK-1384]
view_of: []
history: []
---

## 課題

旧い REVTeX の原稿（`\documentstyle`）を取り込むと、教材の題がファイル名になり、著者名に `\thanks{…}` の連絡先と所属の肩付きの印が
混ざった。原因は `\title{…}` / `\author{…}` の読み取りが波括弧 1 段の入れ子までの正規表現だったことと、著者欄の注を外していなかったこと。

## 発見の観点

取り込んだ教材の一覧を見た（`data_inspection`）。題がファイル名であることから、原稿の題の命令の形に遡った。

## 解決の観点

単一の読み取り処理を直せば足りると見立てた。実物の原稿で題と著者 2 名が取れること、単体テストと既存の TeX 系テストが通ることを確かめた。

## 一般化

入れ子を持つ文法を固定の深さで読むと、超えた形は「無い」扱いになり、代替値（ファイル名など）がそれらしく出る。
