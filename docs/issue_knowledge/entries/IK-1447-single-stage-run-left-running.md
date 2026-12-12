---
id: IK-1447
title: "単一ステージの実行のあと、使用モデルの記録が completed の run を running に書き戻し、終わった run が解析中のまま残った"
status: resolved
recorded_at: 2026-12-12
resolved_at: 2026-12-12
sources:
  - "docs/pipeline/overview.md"
feature_context:
  realizing: "単一ステージ（start_stage = target_stage の LLM ステージ）の実行が終わったら run が完了として残る"
  layers: [pipeline_a]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [none]
    governance: [completion]
  axis_confidence:
    processing: medium
    structure: medium
    connection: low
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — 使用モデルを記録する更新が status を常に running で書き、完了の書き込みの後に走ると completed を上書きした
    （記録の目的と無関係な列まで書き戻す更新）。統制軸 completion — 完了の状態の正本が後の書き込みで上書きされた。接続軸は low の none（完了の文脈が記録の段へ渡らなかったと見る余地はある）。
generalization:
  level: repo_pattern
  general_form: "付随の記録を書く更新が状態の列も既定値で書き、先に確定した状態を巻き戻す"
pattern: full-update-clobbers-unrelated-fields
discovery:
  perspective: [symptom_report]
  note: "LQG 周回: 単一ステージ実行の run が解析中のまま残り、次の起動で取り残しとして failed に倒された。"
resolution:
  perspective: [carry_through]
  note: >-
    _record_stage_model_if_used に run_finished を渡し、ステージで止まった（完了した）ときは completed のまま記録する。
  landed_in:
    - "backend/core/document_pipeline/orchestrator.py"
    - "backend/tests/test_pipeline_restart_resume_stale.py"
  verification:
    methods: [guardrail, manual_ui]
    unverified:
      - "失敗で止まった単一ステージ実行の status"
related: [IK-1446]
view_of: []
history: []
---

## 課題

単一ステージの実行のあと、使用モデルの記録が completed の run を running に書き戻し、終わった run が解析中のまま残った。

## 発見の観点

LQG 周回の症状報告（起動時に取り残しとして failed に倒された）。

## 解決の観点

記録の更新に「run が終わった」ことを渡し、completed のまま記録する。実機: 3 本で run が completed に戻ることを確かめた。

## 一般化

付随の記録の更新が状態の列を既定値で書き、確定した状態を巻き戻す。
