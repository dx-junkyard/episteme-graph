---
id: IK-1355
title: "攻略・手法の型の読み取りを流していない論文と、流して何も見つからなかった論文が、画面で見分けられない"
status: open
recorded_at: 2026-12-05
resolved_at: null
sources:
  - "docs/architecture/knowledge_reproduction_review_2026-09-19.md §8"
  - "docs/features/knowledge_space_design.md"
feature_context:
  realizing: "研究者・教員が知識の空間とグラフレビューで、論文の攻略の型と手法をたどる"
  layers: [frontend_admin_ui, graph_review]
classification:
  axes:
    processing: [none]
    structure: [representation]
    connection: [none]
    governance: [completion]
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
    構造 representation: 読み取りは行のある結果だけを表（paper_attack_readings / method_step_kinds）に残し、
    「流したが該当が無かった」「材料が無く AI を呼ばなかった（skipped）」は戻り値と監査の記帳にしか残らない。画面が読む表に、
    未実行と該当なしを分ける表現が無い。
    統制 completion: 画面の「この論文の攻略の読み取りはまだありません。」は行の有無だけで決めており、読み取りが済んだかの
    正本になっていない。
    処理: 個々の判定は設計どおり。
    接続: 監査には status が残るが、画面の正本として渡す受け皿が無いので接続の欠落ではなく表現の欠落とした。
generalization:
  level: general
  general_form: "結果の行の有無だけで状態を表すため、処理していないことと、処理して何も無かったことが同じに見える"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [symptom_report, data_inspection]
  note: >-
    知識の空間で攻略の型・手法が出ない論文があり、DB を数えると読み取りが解析済みの一部の論文にしか流れていなかった。画面の
    事実文と DTO を読むと、未実行と該当なしで同じ表示だった。
resolution:
  perspective: [pending]
  note: >-
    未解決。読み取りを流した事実（結果の status・日時・材料の範囲）を論文ごとに残す受け皿を作り、画面が「まだ読み取っていません」
    と「読み取りましたが、このコーパスの中では該当がありません」を言い分ける案がある。どこに残すか（専用の行か、監査の読み出しか）は
    決めていない。
  landed_in: []
related: []
view_of: []
history: []
---

## 課題

攻略の読み取り（「攻略を読み取る」）と手法の型の読み取り（「手法の型を読み取る」）は、教員の明示操作でだけ流れる。今回、
解析が終わった論文の一部にしか流れておらず、知識の空間で攻略の型・手法が出ない論文があった。

確かめた事実:

- グラフレビューの「この論文の攻略」は、読み取りの行が 1 件も無いと「この論文の攻略の読み取りはまだありません。」を出す
  （`backend/core/attack_patterns/derive.py` / `projection.py` の `FACT_READINGS_NOT_YET`）。読み取りを流したが該当が無かったとき・
  材料が無く AI を呼ばなかったとき（`skipped`）も行は作られないので、同じ文になる。
- 読み取りの結果（`ready` / `skipped` / `failed`）は API の戻り値と監査の記帳（`attack_reading.propose` / `method_step_kind.propose`）
  にだけ残り、画面が読む表には残らない。
- 知識の空間は `paper_attack_readings` / `method_step_kinds` の行から点と線を作る（`backend/core/knowledge_space/sources.py`）。
  行の無い論文を中心にしても、攻略の型・手法のまとまりが出ないだけで、事実文も出ない（`builder._facts` は論文に事実文を付けない）。

利用者には「この論文は攻略の型と関係が無い」のか「まだ読み取っていない」のかが分からず、次に何をすればよいか（読み取りを流すか）
が画面から決まらない。

## 発見の観点

利用者の「攻略の型が出ない」から遡り（`symptom_report`）、DB の読み取りの行を論文ごとに数えた（`data_inspection`）。

## 解決の観点

未解決。何が分かれば解けるか: 読み取りを流した事実を論文単位で持つ場所と、それを知識の空間・グラフレビューの両方が同じ
読み手で読む形。

## 一般化

結果の行だけを残す設計では、「やっていない」と「やって無かった」が同じになる。処理したこと自体を状態として残し、画面は
両者を別の文で言う。
