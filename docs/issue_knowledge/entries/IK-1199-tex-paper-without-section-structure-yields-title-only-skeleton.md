---
id: IK-1199
title: "TeX で取り込んだ論文の一部で節の構造が取れず、論文の骨格を作る材料が題名だけになる（解析は完了になる）"
status: open
recorded_at: 2026-11-21
resolved_at: null
sources:
  - "docs/pipeline/overview.md"
  - "docs/features/paper_radar_design.md"
feature_context:
  realizing: "TeX の論文から文書構造を復元して後段の材料にする"
  layers: [pipeline_a]
classification:
  axes:
    processing: [input_handling]
    structure: [none]
    connection: [information]
    governance: [completion]
  axis_confidence:
    processing: low
    structure: medium
    connection: high
    governance: medium
  proposals: []
  cause_status: hypothesis
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    仮説: 接続軸 information —
    骨格を作る段への要求に題名しか入っておらず、節・要旨・本文の情報が渡っていなかった（要求の記録で確認。別々の頭脳が 2
    回とも同じ報告をした）。処理軸 input_handling は仮説 —
    同じ論文はチャンクと式の数が他の論文より一桁少なく、TeX
    の構成（本文の分割や節の書き方）を取り込みが読めていない疑いがあるが、原本との照合は未実施（low）。統制軸
    completion — 骨格の被覆は処理 0 と記録されるが、解析は完了になり教材の行からは気づけない。
generalization:
  level: repo_pattern
  general_form: "入口で構造を取り損ねた文書が、後段では中身の乏しい材料としてそのまま処理され、どの段も失敗せずに完了する"
pattern: upstream-loss-masked-downstream
discovery:
  perspective: [data_inspection]
  note: >-
    レーダー候補 20 本の一括解析（2026-11-20〜21）。2611.18557
    の骨格の要求を担当した頭脳が「題名しか無い」と報告し、作り直しでも同じだった。チャンクと式の件数も 20
    本の中で最小だった。
resolution:
  perspective: [pending]
  note: >-
    未解決。原本の TeX
    の構成を見て、取り込みが読めていない形（本文の分割・節の命令・クラス固有の書き方）を特定する。節が 1
    つも取れないときは、完全性の検査で欠落として報告する。
  landed_in: []
related: []
view_of: []
history: []
---

## 課題

症状: 1 本の論文で、骨格の材料が題名だけ。チャンクと式が極端に少ない。解析は完了し、参照の健全性も ok になる。

原因（仮説）: TeX の構成を取り込みが読めておらず、節の構造が取れていない。

## 発見の観点

骨格の段への要求の中身と、件数の分布を見た（data_inspection）。

## 解決の観点

未解決（pending）。方針は resolution.note に書いた。

## 一般化

入口の取りこぼしは後段の成功に隠れる。入口で「節が取れたか」を事実として残し、取れていなければ後段の前に知らせる。
