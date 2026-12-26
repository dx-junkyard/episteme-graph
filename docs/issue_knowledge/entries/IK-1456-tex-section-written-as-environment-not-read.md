---
id: IK-1456
title: "節を環境の形（begin{section} と end{section}）で書いた TeX 原稿は節の読み取りに当たらず、長い論文が見出しなしの節一つになった"
status: resolved
recorded_at: 2026-12-24
resolved_at: 2026-12-24
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "TeX から取り込んだ論文の節の構成が、原稿の書き方によらず文書構造と論文の順にそのまま出る"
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
    処理軸 input_handling — LaTeX は節の命令を環境としても書けるが、節の読み取りは命令の形の正規表現だけで、環境の形を
    扱っていなかった。表現・段階間の受け渡し・統制は変えずに、入力の書き方を揃えれば直るので他の軸は none。
generalization:
  level: repo_pattern
  general_form: "入力の文法が許す別の書き方を扱わないため、構成が黙って無いものになり、代替の形（区切りなし）がそれらしく出る"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection]
  note: "論文の追加取り込み（2026-12-24）で、長い論文が節一つ・見出しなしと解析され、骨格も見出しの無い論文と報告していた。"
resolution:
  perspective: [single_point_fix]
  note: >-
    題の引数が続く節の環境だけを命令の形に直して対応する終わりの命令を外す前処理を、入力の展開の直後に一回当てる。
  landed_in:
    - "backend/core/document_pipeline/tex_archive.py"
    - "backend/tests/test_pdf_ligature_repair.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "開発スタックで文書構造の段から流し直した結果（流し直し中）"
      - "段落など節以外の命令を環境の形で書いた原稿"
      - "取り込み済みの他の教材に同じ書き方があるかの点検"
related: [IK-1453, IK-1444]
view_of: []
history: []
---

## 課題

古い REVTeX の原稿が節を `\begin{section} {Introduction} … \end{section}`（命令を環境として書く形）で書いており、節の読み取り
（`\section{…}` の正規表現）に当たらず、長い論文が節一つ・見出しなしになった。

## 発見の観点

取り込んだ成果の節の構成を読み、原稿の節の書き方に遡った（`data_inspection`）。

## 解決の観点

単一の前処理で書き方を命令の形に揃えれば足りると見立てた。実物の原稿をローカルで構造化して節が取れること、単体テストと既存の
TeX 系テストが通ることを確かめた。

## 一般化

同じ意味の別の書き方を読まないと、構成は「無い」扱いになり、区切りの無い結果がそれらしく出る。
