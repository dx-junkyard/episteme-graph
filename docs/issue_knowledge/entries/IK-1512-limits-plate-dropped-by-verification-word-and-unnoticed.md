---
id: IK-1512
title: "論文の図解で、「距離が確かめられた天体」と書いた限界の図が検証の状態の語として落ち、限界の図が無いまま進んだ"
status: open
recorded_at: 2026-12-26
resolved_at: null
sources:
  - "docs/features/paper_visual_explainer_design.md"
feature_context:
  realizing: "図が検証の状態を語らないことと、限界の図を必ず 1 枚置くことを両立する"
  layers: [shared_infra]
classification:
  axes:
    processing: [logic]
    structure: [none]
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
    処理軸 logic — 検証の状態の語を素の部分一致で見ており、論文の対象についての連体の「確かめられた」も当たる。統制軸 completion — まとめの図が無いことは構成の違反として作り直しに回るが、限界の図が無いことは数えない。
generalization:
  level: repo_pattern
  general_form: "禁止語の検査で図を 1 枚落とし、必須の役割が空いたことを後の検査が数えない"
pattern: substring-match-false-positive
discovery:
  perspective: [data_inspection]
  note: "seq 26016 の応答の限界の図が、次の要求（seq 26036）の前回の図に無い。検査の関数に通すと「確かめられた」が当たっていた。26036 の応答の限界の図も同じ語で落ちる。"
resolution:
  perspective: [pending]
  note: >-
    未解決。不変条項 PV10（図は検証の状態を語らない）の当て方に触れるので、直さず記帳した。案: ①限界の図が無いことを構成の違反に足し、落ちた理由を作り直しに渡す ②連体の「〜が確かめられた＋名詞」を外す。②は論文の主張の検証の状態との見分けが字面では難しい。
  landed_in: []
related: [IK-1508]
view_of: []
history: []
---

## 課題

限界の図は 1 枚必ず置く決まりだが、検査で落ちても、ほかに違反が無ければ作り直しは走らない。

## 発見の観点

前後の要求と応答の図の列を突き合わせ、消えた図を検査に通した（`data_inspection`）。

## 解決の観点

未解決（`pending`）。

## 一般化

図や項目を落とす検査を足すときは、落ちた後に必須の役割が空くかを同じ場所で見る。
