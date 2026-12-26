---
id: IK-1494
title: "合字の復元の後も、論文に 1 度しか出ない語（「modi ed」「coe cients」）だけが割れたまま残った"
status: open
recorded_at: 2026-12-26
resolved_at: null
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "PDF の文字層で抜けた合字が、1 度しか出ない語でも元に戻る"
  layers: [pipeline_a]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [unknown]
    governance: [none]
  axis_confidence:
    processing: low
    structure: medium
    connection: low
    governance: medium
  proposals: []
  cause_status: hypothesis
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    仮説: 語が行またぎで割れて現れ、間に添字や脚注の行が挟まって、つないだ形が作れなかったために表に載らなかった。実物の PDF の文字層で、modified と coefficients が現れる行と次の行を見れば確定する。
generalization:
  level: repo_pattern
  general_form: "文書の中の別の出現を根拠に直す仕組みが、1 度しか出ない語では根拠を持てない"
pattern: information-dropped-as-unrepresentable
discovery:
  perspective: [data_inspection]
  note: "同じ論文で sufficient や difficulty は戻っているのに、この 2 語は残っていた。"
resolution:
  perspective: [pending]
  note: >-
    実物の文字層が手元に無く、原因を確かめられない。推測では直さない。
  landed_in: []
related: [IK-1454, IK-1493]
view_of: []
history: []
---

## 課題

「This modi ed graphical notation」「The coe cients c i depend on」が残った。どちらの語も、集めた本文の中ではこの 1 か所にだけ現れた。

## 発見の観点

戻った語と残った語の出現回数を比べた（`data_inspection`）。

## 解決の観点

未解決（原因は仮説）。文字層を見てから、つなぐ行の選び方を直すか、別の根拠を使うかを決める。

## 一般化

出現を根拠にする復元は、出現が少ないところで弱い。
