---
id: IK-1326
title: "知識の空間の図で、束への線と 2 つ先への線を常に実線で描き、広げた図が切れていることも言わなかった"
status: resolved
recorded_at: 2026-12-04
resolved_at: 2026-12-04
sources:
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "知識の空間の図で、結びつきの確かさを線の種類で示す"
  layers: [frontend_admin_ui]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [information]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — 束への線を sure: true に固定していた（buildLayout）。束の中に確定が 1 つも無くても実線で、凡例の「実線: 人が確かめた」と食い違った。「図で広げる」は 14 点で切るが、切ったことを図に書かなかった。接続軸 information — 2 つ先の予告の DTO が確かさを持たず、画面は実線で描くしかなかった（担当 A が preview[].sure を足した）。構造・統制の軸は見たが要素なし。
generalization:
  level: general
  general_form: "まとめた表示・予告の表示で、まとめる前の性質（確かさ・欠け）を固定値で置くと、凡例が約束する読み方と食い違う"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [invariant_audit, symptom_report]
  note: "ペルソナが 27 本の論文の分野を広げて 14 本しか描かれないのに気づかず、審判が KS6（出所の正直さ）と照合した。"
resolution:
  perspective: [carry_through, single_point_fix]
  note: "束への線は束ねた項目に確定が 1 つでもあれば実線、無ければ点線。2 つ先は preview[].sure。広げて収まらなかったら図の上の帯に事実文（数なし）。2 つ先の論文の点にも短い題を出し、重なれば位置をずらす。"
  principles: []
  landed_in:
    - "frontend/public/js/knowledge-space.js"
    - "frontend/public/css/knowledge-space.css"
    - "docs/manual/teacher/30-admin-knowledge-space.md"
    - "backend/tests/test_knowledge_space_ui_static.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "画面は担当 B のハーネス（開発 DB から組んだ本物の DTO をそのまま流す）で確かめた。開発スタックの実機（稼働中の API に担当 A のバックエンドを載せた状態）では未確認"
      - "名前の重なり回避は 1440×900 の画面だけで見た。狭い画面では論文の題どうしが詰まる可能性が残る"
related: []
view_of: []
history: []
---

## 課題

束と 2 つ先の線が、確かめられていなくても実線だった。図で広げたまとまりの一部が描かれていないことが図から読めず、2 つ先の論文の点には名前が無かった。

## 発見の観点

凡例の約束と描画の固定値を突き合わせた。

## 解決の観点

確かさをサーバから受けて線に運び、切ったことは事実文で言う。

## 一般化

束ね・予告・上限での切り詰めは、元の性質を集約した値（どれか 1 つでも確定なら実線）で描き、切ったことは数を出さずに言う。
