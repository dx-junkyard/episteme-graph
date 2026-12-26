---
id: IK-1395
title: "論文レーダーの候補に総説・講義ノートかどうかの手がかりが無く、入門者が読める論文を題と要旨を読んで探すしかなかった"
status: resolved
recorded_at: 2026-12-10
resolved_at: 2026-12-10
sources:
  - "docs/features/paper_radar_design.md §28"
feature_context:
  realizing: "起点の論文に近い論文を arXiv から取り、読む人が次の 1 本を自分で選べる一覧にする"
  layers: [paper_radar]
classification:
  axes:
    processing: [none]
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
    接続軸 information — arXiv の応答に含まれる著者のコメント・掲載情報をパースの段で捨てており、文書の種類の判定に使える情報が後段に届かなかった。ほかの軸は要素なし。
generalization:
  level: repo_pattern
  general_form: "外部 API の応答にある付帯情報を取り込みの段で捨て、利用者が判断に要る区別を表示できない"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [symptom_report]
  note: "近い帯の先頭が最も専門的な論文で、総説は 3 番目だった。3 名とも題と要旨の語（review / lectures / non-experts）を自分で拾って選んだ。"
resolution:
  perspective: [carry_through, single_point_fix]
  note: >-
    arxiv:comment / arxiv:journal_ref をパースして ArxivEntry に持ち（DTO・写しの列には載せない）、document_genre が題 → コメント → 掲載情報 → 要旨の語から決定論で総説・講義の印と根拠の語を付ける。判定できない候補には何も付けない。帯の中の並びは変えない。
  landed_in:
    - "backend/core/paper_discovery/arxiv_client.py"
    - "backend/core/paper_discovery/schema.py"
    - "backend/core/paper_discovery/radar.py"
    - "frontend/public/js/admin-paper-radar.js"
  verification:
    methods: [guardrail]
    unverified:
      - "実際の arXiv の comment / journal_ref の表記の幅（保存済みの応答に欄が無く、arXiv を呼んでいない）"
      - "写しから再表示したときは comment が無い（題・要旨だけで判定）"
related: [IK-1393]
view_of: []
history: []
---

## 課題

総説か専門研究かを見分けられなかった。

## 発見の観点

近い帯の先頭が最も専門的な論文で、総説は 3 番目だった。3 名とも題と要旨の語（review / lectures / non-experts）を自分で拾って選んだ。（所見は uxsim/runs/lqg_loop/r1/ の S1_A / S2_A / S3_A）

## 解決の観点

同じ 1 回の呼び出しで返るメタデータから、根拠の語つきで印を付ける。

## 一般化

外部 API の応答にある付帯情報を取り込みの段で捨て、利用者が判断に要る区別を表示できない。
