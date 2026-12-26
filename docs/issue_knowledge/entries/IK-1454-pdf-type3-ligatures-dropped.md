---
id: IK-1454
title: "Type 3 フォントの PDF は合字に Unicode の対応が無く、GROBID が文字を落として語が割れたままチャンク・主張・逐語引用になった"
status: resolved
recorded_at: 2026-12-24
resolved_at: 2026-12-24
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "PDF しか無い論文でも、本文の語が原本どおりの綴りでチャンク・主張・逐語引用になる"
  layers: [pipeline_a]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: medium
    connection: high
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    接続軸 information — PDF の文字層には合字の位置の文字が制御文字として残っているのに、GROBID の出力へ移る段でその文字が
    落ち、語が空白で割れたまま後段の全ての母集合になった。処理軸 input_handling は medium — 対応の無いグリフという入力の形を
    取り込みが扱っていなかった。表現と統制は要素なし。
generalization:
  level: general
  general_form: "入力の形式が文字の対応を持たないために変換の段が文字を黙って落とし、壊れた語がそれ以降の全段の素材になる"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection]
  note: "PostScript しか無い論文を PDF 経路で取り込み、チャンクと逐語引用の語が割れているのを読んだ。"
resolution:
  perspective: [carry_through]
  note: >-
    同じ PDF の文字層を文字の位置から語に組み直し、文字層に実在する語だけを「割れた形 → 元の語」の表にして、GROBID の直後に
    TEI のタグの外の文字列へ 1 回当てる（非 LLM・推測しない・決まらない断片は書き換えない）。
  landed_in:
    - "backend/core/document_pipeline/pdf_ligatures.py"
    - "backend/core/document_pipeline/orchestrator.py"
    - "backend/tests/test_pdf_ligature_repair.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "2 段組の PDF"
      - "OT1 以外の符号のフォント"
      - "引用の開き角括弧が落ちる件（未是正）"
      - "GROBID が落ちて PyMuPDF 経路になった PDF（修復は TEI にだけ当たる）"
      - "取り込み済みの古い PDF 教材（流し直すまで直らない）"
related: [IK-0332, IK-0420]
view_of: []
history: []
---

## 課題

PostScript から作られた PDF はビットマップ（Type 3）フォントで、合字（ff / fi / fl / ffi / ffl）のグリフに Unicode の対応が無い。
PyMuPDF は TeX の OT1 符号の位置を制御文字として返し、GROBID はその文字を落として前後を空白で割るため、チャンク・主張・逐語引用が
"well de ned" "quantum eld theory" のように割れた。

## 発見の観点

取り込んだ成果の本文を読んだ（`data_inspection`）。割れ方が合字の位置に揃っていることから、PDF の文字層と GROBID の受け渡しに遡った。

## 解決の観点

落ちた情報は同じ PDF の文字層にあるので、それを根拠に後段へ運び直す。辞書の推測は使わない。開発スタックで構造の取り込みの段から
流し直し、置き換えが当たってチャンクの語が原本どおりになることを DB で確かめ、単体テストを置いた。

## 一般化

変換の段は扱えない文字を黙って落とす。壊れた語は後段のどこでも元に戻せないので、入口で同じ原本の別の層を根拠に戻す。
