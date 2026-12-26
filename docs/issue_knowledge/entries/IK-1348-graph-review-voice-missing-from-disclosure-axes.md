---
id: IK-1348
title: "グラフ対話レビューの音声（話した声・読み上げる返事）が外部の AI へ渡るのに、可視性 6 軸の AI 通過点に宣言されていなかった"
status: resolved
recorded_at: 2026-12-05
resolved_at: 2026-12-05
sources:
  - "docs/features/knowledge_space_voice_design.md §6.4"
  - "docs/features/disclosure_axes_design.md"
feature_context:
  realizing: "教員・研究者が声で AI と対話しながら論文の構造を確かめる"
  layers: [disclosure_axes, tts_voice, deliberation_w]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [information]
    governance: [review]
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
    処理: 文字起こし・読み上げの処理そのものに不良は無い。
    構造: 可視性 6 軸の表現（AI 通過点の欄）は既にあり、表せない形ではなかった。
    接続 information: 新しい LLM の feature を KNOWN_FEATURES・scene に登録したときに、同じ事実が
    可視性の宣言へ渡っていなかった（登録は 3 か所だが宣言は 4 か所目で、手順に含まれていなかった）。
    統制 review: 宣言のガードレールは「宣言した feature が KNOWN_FEATURES にある」方向しか検査せず、
    外部へ送る feature が宣言されているかの逆方向を見ていない。
generalization:
  level: repo_pattern
  general_form: "外部へ送る呼び出し口を足したとき、登録簿には載せても当事者向けの宣言に載せ忘れ、片方向の検査では見つからない"
pattern: disclosure-not-declared
discovery:
  perspective: [invariant_audit, doc_code_diff]
  note: >-
    知識の空間の声の設計で、グラフレビューの音声ルートを前例として読み、その feature
    （deliberation:voice_stt / deliberation:voice_tts）を可視性 6 軸の AI 通過点と突き合わせた。
resolution:
  perspective: [explicit_contract, guardrail_fix]
  note: >-
    course_materials の AI 通過点に、グラフレビューの音声 2 件と知識の空間の声 2 件を足した
    （送るもの = 話した声 / 読み上げる返事の文 / 聞き取りの手がかりにする部品の名前）。
    4 件の存在をガードレールで固定した。外部へ送る全 feature が宣言されているかの逆方向の網羅検査は
    宣言済みでない feature が他にもあり得るため、この変更では足していない。
  landed_in:
    - "backend/core/disclosure_axes.py"
    - "backend/tests/test_knowledge_space_voice_guardrails.py"
  verification:
    methods: [guardrail]
    unverified:
      - "外部へ送る feature 全体と AI 通過点の逆方向の突合（ほかの宣言漏れの有無）"
      - "公開ビュー（GET /api/disclosure）の画面での表示"
related: [IK-0014]
view_of: []
history: []
---

## 課題

グラフ対話レビューの音声入出力（`POST /api/admin/deliberation/voice/{transcribe,speak}`）は、
教員の話した声と返事の文を外部の AI（文字起こし・読み上げ）へ送る。feature は
`KNOWN_FEATURES` と scene に登録されていたが、可視性 6 軸（`core/disclosure_axes.py`）の
AI 通過点には載っておらず、当事者向けの宣言に現れなかった。

原因は、feature を足すときの登録先（`KNOWN_FEATURES`・`llm_policy.scene_for_feature`・
ルートの権能）に可視性の宣言が含まれておらず、宣言のガードレールも「宣言した feature が
登録簿にある」方向しか見ていないこと。

## 発見の観点

知識の空間の声の設計で前例の音声ルートを読み、その feature を可視性の宣言と突き合わせた
（`invariant_audit` / `doc_code_diff`）。

## 解決の観点

宣言を足し（`explicit_contract`）、足した 4 件の存在をガードレールで固定した（`guardrail_fix`）。
外部へ送る全 feature と宣言の逆方向の網羅検査は、ほかの宣言漏れを洗い出す別の作業になるので
この変更には含めていない。

## 一般化

外部へ送る呼び出し口を足したとき、登録簿（feature 語彙・scene）には載せても、当事者向けの
宣言（可視性の表）に載せ忘れる。検査が片方向だと見つからない。辞書の型
`disclosure-not-declared` に当たる。
