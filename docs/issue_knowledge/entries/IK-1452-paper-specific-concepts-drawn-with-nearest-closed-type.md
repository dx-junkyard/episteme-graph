---
id: IK-1452
title: "論文の図解が、その論文ならではの概念を閉じた部品の近い型で代用し、解析が終わっても自動では作られず、グラフを渡り歩く画面から届かなかった"
status: resolved
recorded_at: 2026-12-13
resolved_at: 2026-12-13
sources:
  - "docs/features/paper_visual_explainer_design.md"
feature_context:
  realizing: "解析した論文に、その論文ならではの概念の図が解析の終わりに出来ていて、グラフを渡り歩く画面からすぐ見られる"
  layers: [shared_infra, pipeline_a, frontend_admin_ui]
classification:
  axes:
    processing: [none]
    structure: [representation]
    connection: [information]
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
    構造軸 representation — 図の仕様が閉じた 32 型の JSON だけで、型に無い概念の像を表す受け皿が無く、近い型への代用で形の情報が
    落ちていた（生成の検査や描画の不良ではない）。接続軸 information — 図解の生成は教員の手動操作にだけ結ばれ、解析パイプラインと、
    論文を点としてたどる画面（知識の空間・グラフレビュー）には配線されていなかった。
generalization:
  level: repo_pattern
  general_form: "誤りを防ぐために表現を閉じた語彙に限ると、語彙に無い対象は近い語で代用され、その対象に固有の情報が復元できない形で落ちる"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [symptom_report]
  note: "オーナーの要求（特有の概念に美しい図を）に対し、現状の差を 4 点（手動のみ・概念を選ぶ段なし・閉じた型の上限・入口が 1 つ）として示した。"
resolution:
  perspective: [representation_change, carry_through]
  note: >-
    閉じた部品の本体は変えず、保存できる型に自由描画（AI の SVG・サニタイザ必須・画面は画像として表示）と区画「この論文ならではの概念」を
    足した。概念は逐語引用を必須にし、図の中の文字に本体と同じ検査を掛け、別の 1 コールで照合する。解析パイプラインの末尾にステージを足し
    （今回の run の解析結果を素材に渡す・承認済みの図のある教材は飛ばす）、知識の空間とグラフレビューに「図解を見る」を置いた。
  landed_in:
    - "backend/core/visual_explainer/concepts.py"
    - "backend/core/visual_explainer/freeform.py"
    - "backend/core/visual_explainer/builder.py"
    - "backend/core/document_pipeline/orchestrator.py"
    - "frontend/public/js/paper-plates.js"
    - "frontend/public/js/knowledge-space.js"
    - "backend/tests/test_visual_explainer_concepts.py"
    - "backend/tests/test_visual_explainer_stage.py"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "描かれた形が概念を正しく表しているか（機械検査は図の中の文字だけ。実物の 3 枚は目で見た）"
      - "受け手（初学者役）が見て分かるか"
      - "パイプラインを最初から通した run でのステージの実行"
  principles:
    - principle: sync-by-stable-key-and-protect-human-decisions
      use: consulted
      note: "図は安定キーを持たないので同期の部品は採らず、「人が確定した列を保護する」だけを採った（承認済みの図のある教材はステージもやり直しも飛ばす）。"
related: [IK-1405]
view_of: []
history: []
---

## 課題

論文の図解は閉じた 32 型の部品だけで描くので、その論文ならではの概念は近い型で代用されていた。図解は教員が押したときだけ作られ、
入口は教材管理の行メニューだけだった。

## 発見の観点

オーナーの要求と現状を突き合わせた（症状の報告）。

## 解決の観点

表現の受け皿を足す（自由描画と「特有の概念」の区画）+ 作る経路と見る経路を配線する（パイプライン末尾のステージ・渡り歩く画面の入口）。
安全（サニタイザ）・根拠（逐語引用）・確定（候補で始まり教員が承認）は残した。

## 一般化

誤りを防ぐための閉じた語彙は、語彙に無い対象を近い語へ寄せて固有の情報を落とす。語彙を広げるのではなく、検査できる範囲（文字・根拠）を
決めたうえで自由な表現の受け皿を別に置き、検査できない範囲は事実文で示す。
