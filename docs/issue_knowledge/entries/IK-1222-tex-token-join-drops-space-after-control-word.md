---
id: IK-1222
title: "記号の名前を作るときに字句を空白なしで連結・空白を全削除し、\\phi X が \\phiX、\\bar W が \\barW という別の命令になる"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/shared_library_vision_design.md §12.7"
feature_context:
  realizing: "式の骨格の一致で論文をまたぐ同じ形を候補にし、記号の対応表を教員に見せる"
  layers: [concept_registry, pipeline_a]
classification:
  axes:
    processing: [input_handling]
    structure: [aggregation]
    connection: [none]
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
    処理軸 input_handling — equation_skeleton._merge_symbol_units は添字の字句を "".join で連結し、
    symbol_registry.normalize_symbol は波括弧を消したあと re.sub(r"\s+", "", …) で空白を全削除した。命令語の直後に
    英字が続く箇所の区切りが消え、\phiX / \barW / \hatB という未定義の命令ができた。構造軸 aggregation —
    TeX の字句の連結規則（命令語の境界）を持つ 1 箇所が無く、tex_archive の展開器だけが境界を保っていた。
generalization:
  level: general
  general_form: "トークン列を文字列に戻すとき、区切りが意味を持つ箇所（命令語と英字の境）まで一律に詰め、別の語に化ける"
pattern: rule-enforced-per-surface
discovery:
  perspective: [symptom_report, data_inspection]
  note: >-
    T1・S2 が「一致した形」の G_{3\phiX}・記号の \barW(λ)・\hatB^abc を見た。開発 DB で
    element_identity_links.evidence（6 件）・library_entries（1 件）・knowledge_symbols.agent_payload の
    canonical_symbol（18 件）に詰まった命令が保存されていることを確かめ、生成元の 2 関数を特定した。
resolution:
  perspective: [canonical_source, single_point_fix]
  note: >-
    連結の規則 join_tex（命令語の直後に英字が続くときだけ空白を残す）と空白の除去 collapse_tex_whitespace を
    tex_package_macros.py に置き、normalize_symbol はそれを使う（波括弧は空白に置き換えてから畳む）。
    equation_skeleton は A層を import しない層なので同じ規則を _join_tex として持ち、一致をテストで固定した。
    既に詰まって保存された値は IK-1223 の読み直しで表示時に分け直す（保存値は書き換えない）。
  landed_in:
    - "src/episteme_graph/agents/tex_package_macros.py"
    - "src/episteme_graph/agents/symbol_registry/builder.py"
    - "backend/core/library/equation_skeleton.py"
    - "backend/tests/test_math_macros_core.py"
  verification:
    methods: [guardrail]
    unverified:
      - "記号表の canonical_symbol が変わるため、再解析で記号の stable_key が付け直しになり得る（再解析は未実施）"
      - "骨格の段の digest は記号名を見ないので変わらない想定だが、29 論文での流し直しは未実施"
  principles:
    - principle: route-all-surfaces-through-one-point
      use: consulted
      note: "字句の連結規則を 1 つの関数に置き、2 つの生成元をそれに寄せた"
related: [IK-1220, IK-1223]
view_of: []
history: []
---

## 課題

症状: 記号と一致した形が \phiX・\barW のように崩れて表示・保存される。

原因: 字句の連結と空白の除去が命令語の境界を保たなかった。

## 発見の観点

所見の崩れた記号を、開発 DB の保存値と生成元の関数で突き合わせた。

## 解決の観点

連結の規則を 1 つの関数に置き、生成元をそれに寄せた。

## 一般化

LaTeX の字句を文字列に戻すときは、命令語の直後の英字の前に区切りを残す。
