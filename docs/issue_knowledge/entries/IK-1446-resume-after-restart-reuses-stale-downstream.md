---
id: IK-1446
title: "作り直し（start_stage 指定）の途中で止まった run を再開すると、作り直しより前に作られた後段の成果を再利用して「完了」になり、新しい前段と古い後段が 1 つの run に混ざった"
status: resolved
recorded_at: 2026-12-12
resolved_at: 2026-12-12
sources:
  - "docs/pipeline/overview.md"
feature_context:
  realizing: "解析を途中から作り直したあと中断・再開しても、run の成果が同じ入力から作られたものにそろう"
  layers: [pipeline_a]
classification:
  axes:
    processing: [none]
    structure: [none]
    connection: [version]
    governance: [resume]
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
    接続軸 version — 作り直しの開始点という版の境目が、中断をまたいだ再開の実行へ運ばれず、再開は「artifact があれば再利用」の
    規則だけで後段を判定した。作り直しより前に作られた後段の成果が新しい前段と混ざった（ABCK で 3 回）。統制軸 resume — 再開の再利用判定が作り直しの印を見ていなかった。
generalization:
  level: repo_pattern
  general_form: "上流を作り直す実行が中断されると、再開の実行がその意図を知らず、作り直しより古い下流の成果を有効なものとして再利用する"
pattern: stale-derivative-served
discovery:
  perspective: [symptom_report]
  note: "LQG 周回: ABCK の骨格は本文由来なのに中心の問いは「タイトルからの推定」のまま、という同じ run 内の食い違いが 3 回起きた。"
resolution:
  perspective: [carry_through]
  note: >-
    restart の開始時に stage_outputs[RESTART_KEY] = {start_stage, started_at} を残し、再開のとき stale_stages_after_restart が
    「開始点以降で開始時刻より前に作られた成果」（persistence.get_run_artifact_times）を再利用せず作り直す（stale_stages_recomputed）。
  landed_in:
    - "backend/core/document_pipeline/orchestrator.py"
    - "backend/core/document_pipeline/persistence.py"
    - "backend/tests/test_pipeline_restart_resume_stale.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "印を持たない是正前の run（再開は従来どおり）"
related: [IK-1447]
view_of: []
history: []
---

## 課題

作り直しの途中で止まった run を再開すると、作り直しより前に作られた後段の成果を再利用して完了になり、新旧が 1 つの run に混ざった。

## 発見の観点

LQG 周回の症状報告（同じ run の骨格と中心の問いの出所が食い違う）。

## 解決の観点

作り直しの開始点と開始時刻を run に残し、再開はそれより古い後段の成果を再利用しない。
2026-12-12 に実機で再現確認: 作り直しを途中で止めて再開すると、run の `resume.stale_stages_recomputed` に開始点以降の段が並んだ。

## 一般化

上流を作り直す実行の意図が中断をまたいで運ばれないと、再開が古い下流を有効として使う。
