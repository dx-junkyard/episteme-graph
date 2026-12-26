---
id: IK-1464
title: "「et al.」の点を文末と読み、直後の引用を文頭の主語に置き換えたので、本文に「et al. The authors of [ref]」が入った"
status: resolved
recorded_at: 2026-12-25
resolved_at: 2026-12-25
sources:
  - "docs/pipeline/agents.md"
feature_context:
  realizing: "TeX の引用を本文の中で文として読める形に置き換える"
  layers: [pipeline_a]
classification:
  axes:
    processing: [logic]
    structure: [none]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: high
    structure: medium
    connection: medium
    governance: high
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    処理軸 logic — 引用の置き換えは、直前が文末記号なら文頭の引用として主語の句を置くが、略語の点を文末と区別する条件が無かった。原稿の独自マクロの展開ではなく、この分岐の誤りなので他の軸は none。
generalization:
  level: repo_pattern
  general_form: "文の区切りを記号の一致だけで決めると、略語の点を文末と読み、後ろの語の役割を取り違える"
pattern: extent-decided-by-proxy-signal
discovery:
  perspective: [data_inspection]
  note: "1305.3463 の要求（seq 23928・24428）と、同じ形の chunk 要約（22801・22827・22905 など）を並べ、置き換えの分岐に遡った。"
resolution:
  perspective: [single_point_fix]
  note: >-
    「al.」の後の引用は常に印だけを置き、ほかの文末にならない略語の後も文頭とみなさない。
  landed_in:
    - "backend/core/document_pipeline/tex_archive.py"
    - "backend/tests/test_tex_residue_ik1463.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "実物の原稿での取り込み直し"
      - "略語の表に無い略語（点で終わる誌名など）の直後の引用"
      - "是正後のコードで実物の原稿を取り込み直すこと（2026-12-26 の運転は、是正前に作った文書構造を再利用していて、この是正を通っていない）"
related: [IK-1422, IK-1463]
view_of: []
history: []
---

## 課題

「Foo et al. \cite{…} showed …」が「Foo et al. The authors of [ref] showed …」になり、主語が二つある文が本文に入った。

## 発見の観点

要求の本文の決まった句が、原稿ではなく取り込み側の定数と一致することから分岐を特定した（`data_inspection`）。

## 解決の観点

略語の点を文末から除く条件を足した。文頭の引用に主語を補う元の働きは残している。

## 一般化

役割の span の分割（IK-1422）と同じ、略語の点と文末の取り違え。

## 2026-12-26 の流し直しでの確認

「et al. The authors of [ref]」は要求に再び出た（seq 24868・24955・25026。どれも 910bd4d9 の論文）。同じ文が是正前の取り込みの要求
（22801・22827）にあり、文書構造の再利用による。同じ形の文を是正前（HEAD）と現行の tex_archive.py に通すと、是正前は主語の句を足し、現行は
「et al. [ref]」のままになる。実物の再取り込みでは確かめていない。
