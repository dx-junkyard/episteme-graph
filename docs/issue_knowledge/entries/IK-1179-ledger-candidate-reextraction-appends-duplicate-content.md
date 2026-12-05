---
id: IK-1179
title: "台帳の LLM 候補（検証スコープ候補・反証条件候補）の再抽出が列 || 新候補 で追記するため、candidate_id（uuid4）だけ違う同じ内容の候補が並び、却下済みの提案も候補として戻る"
status: resolved
recorded_at: 2026-11-07
resolved_at: 2026-11-07
sources:
  - "docs/features/doubt_layer_issues.md"
  - "docs/features/stakes_ledger_design.md"
feature_context:
  realizing: "教員が台帳の詳細で LLM の検証スコープ候補・反証条件候補を確かめて確定・却下し、管理画面から候補の再抽出をかける"
  layers: [doubt_d, stakes_ledger_sl]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [none]
    governance: [resume]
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
    処理軸 input_handling — scope_candidates/worker.py と falsification_conditions/worker.py の _append_candidates が
    新しい候補を既存の列と照合せず SET 列 = 列 || CAST(:new AS jsonb) で追記していた。candidate_id は schema.py の
    ScopeCandidate / FalsificationCandidate が uuid4 で毎回振る（システム採番で正しい）ので、ID では重複が見えない。
    統制軸 resume — 明示リフレッシュ・analyzed_at の巻き戻し（日次上限超過時）で同じ行が再抽出される運用が前提にあり、
    再実行で前回の結果（教員の dismissed を含む）との突き合わせが無かった。構造軸 none（列は候補の列として正しい）。
    接続軸 none（運ぶ情報の欠落ではない）。前提候補（assumption_mining）は cluster_key の一意索引と ON CONFLICT DO NOTHING で
    既に冪等なので対象外。
generalization:
  level: repo_pattern
  general_form: "再実行のたびに生成物を追記する列で、生成物の ID を毎回新しく振るため、内容の同じ提案が別物として積み上がり、人が却下した提案も戻ってくる"
pattern: reexecution-overwrites-human-decision
discovery:
  perspective: [inventory, invariant_audit]
  note: >-
    利用者の規則（2026-11-07「変わってはならない ID・名前はシステムが振って持つ」）に照らした LLM 生成物の ID の棚卸しで、
    候補の candidate_id はシステム採番（uuid4）で正しい一方、追記側に内容での同一性判定が無いことを見つけた。
    P4（却下も保持）と突き合わせ、却下済みの内容が再抽出で candidate として並び直すことを確かめた。
resolution:
  perspective: [representation_change, guardrail_fix]
  note: >-
    内容（検証スコープは condition / domain / precision / system、反証条件は statement / kind の NFKC・空白畳み・末尾句読点除去・
    casefold した文）の sha256 を候補の同一性に使い、追記の前に既存（status を問わない — 却下済みも）と同じ追記の中の重複を除く
    （core/doubt/candidate_dedup.py。worker は SELECT … FOR UPDATE で既存列を読んでから追記）。candidate_id は uuid4 のまま。
    ID・作成時刻・確信度・理由・逐語の根拠は内容に含めない（同じ提案の言い直しを別行にしない）。除いた数は worker の戻り値
    duplicates_skipped とログに残す。既に重複して保存された行は掃除していない（読み側は従来どおり全件を出す）。
  landed_in:
    - "f47d9ee3"
    - "backend/core/doubt/candidate_dedup.py"
    - "backend/core/doubt/scope_candidates/worker.py"
    - "backend/core/doubt/falsification_conditions/worker.py"
    - "backend/tests/test_doubt_candidate_dedup_ik1179.py"
  verification:
    methods: [guardrail]
    unverified:
      - "実 DB での再抽出（明示リフレッシュ）の前後比較"
      - "既に重複して保存された候補の掃除（行は残したまま）"
related: [IK-1178]
view_of: []
history:
  - date: '2026-11-07'
    field: status
    from: open
    to: resolved
    reason: >-
      追記の前に内容の hash で既存・同じ追記内の重複を除くようにした（episteme-graph f47d9ee3）。
---

## 課題

症状: 管理画面から候補の再抽出をかけると、台帳の詳細に同じ検証スコープ候補・反証条件候補が 2 度 3 度並ぶ。却下した候補と
同じ内容が、候補として戻ってくる。

原因（確定）: worker が新しい候補を既存の列と照合せず `||` で追記していた。候補の ID は毎回 uuid4 で振られるので、ID では
同じ提案と分からない。

## 発見の観点

LLM 生成物の識別子の棚卸し（inventory）で、ID の採番は正しいが追記に内容の同一性判定が無いことを見た。却下も保持する
規律（P4）と突き合わせた（invariant_audit）。

## 解決の観点

候補の同一性を内容の hash で表す（representation_change）。ID はシステム採番のまま変えない。テストで既存（却下済みを含む）・
同じ追記内の重複除去と、全部重複なら書かないことを固定した（guardrail_fix）。

## 一般化

LLM で何かを作るとき、識別子はシステムが振る。ただし振り直した ID は同一性の判定に使えないので、再実行で積み上がる列では
内容の正規化文の hash を同一性に使う。確かめ方: 同じ入力で 2 回抽出し、2 回目に列が増えないこと・却下済みが戻らないことを見る。
