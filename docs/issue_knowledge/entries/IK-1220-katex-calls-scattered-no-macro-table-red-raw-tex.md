---
id: IK-1220
title: "KaTeX の呼び出しが面ごとにばらばらで、マクロ表も描画失敗時の扱いも共有されず、式が赤い生 TeX のまま出る"
status: resolved
recorded_at: 2026-11-26
resolved_at: 2026-11-26
sources:
  - "docs/features/shared_library_vision_design.md §12.7"
feature_context:
  realizing: "論文から取り出した式を、ナレッジライブラリの候補・グラフレビューの論文での該当箇所・学習画面の教材に数式として描く"
  layers: [frontend_admin_ui, frontend_learning_ui, concept_registry, graph_review]
classification:
  axes:
    processing: [none]
    structure: [aggregation]
    connection: [none]
    governance: [none]
  axis_confidence:
    processing: medium
    structure: high
    connection: medium
    governance: medium
  proposals: []
  cause_status: confirmed
  review: candidate
  reviewed_by: null
  reviewed_at: null
  basis: >-
    構造軸 aggregation — KaTeX の呼び出しが 7 ファイル 10 箇所（原稿スタジオ・学習画面 3・W層・再構成・図解・
    シミュレーション 2）に散り、マクロ表・パッケージ命令の受け皿・失敗時の代替を持つ 1 箇所が無かった。各面は
    throwOnError:false の既定に任せ、KaTeX は未定義の命令を含む式全体を赤い生 TeX で返していた。処理軸は none
    （各面の呼び出し自体は正しい）。
generalization:
  level: general
  general_form: "外部ライブラリの呼び出しを面ごとに直書きし、設定（拡張の表・失敗時の扱い）を共有する口を持たないため、どの面にも同じ欠陥が出て、直すたびに面の数だけ書き足すことになる"
pattern: rule-enforced-per-surface
discovery:
  perspective: [symptom_report, inventory]
  note: >-
    教師ペルソナ T1・T2 と学生ペルソナ S2 が実物の教材で、式の候補・論文での該当箇所に赤い生 TeX を見た
    （2026-11-26）。是正担当が frontend/public/js の KaTeX 呼び出しを全部洗い出し、開発 DB の式 1,969 件と
    チャンクの式 3,021 件を Chromium の KaTeX で描いて失敗を数えた。
resolution:
  perspective: [canonical_source, guardrail_fix]
  note: >-
    共有の口 frontend/public/js/math-macros.js（window.EGMath）を新設し、全呼び出しを
    EGMath.renderToString / EGMath.autoRenderOptions に通した。口はパッケージ命令の展開（IK-1221）・マクロ表・
    未定義の命令の名前表示（意味は推測しない）・式番号に入った参照キーと数式中の \. の除去・描画できない式の代替
    （素の式 + 「この式は描画できませんでした」）を持つ。html の読み込み順と ?v=、動画レンダラの COPY を揃えた。
  landed_in:
    - "frontend/public/js/math-macros.js"
    - "frontend/public/js/app.js"
    - "frontend/public/js/admin-lecture-studio.js"
    - "frontend/public/js/paper-plates.js"
    - "frontend/public/js/simulation-lab.js"
    - "frontend/public/admin.html"
    - "frontend/public/index.html"
    - "videorenderer/Dockerfile"
    - "backend/tests/test_math_macros_ui_static.py"
  verification:
    methods: [guardrail, reproduction_rerun]
    unverified:
      - "稼働中の frontend コンテナは古いコードのまま（再ビルド前）で、実画面での見え方は未確認（Chromium の単体描画で確認）"
      - "node が無い環境のため、JS と Python の展開の一致は動画レンダラのイメージの Chromium で確かめた（CI の node テストは skip され得る）"
  principles:
    - principle: route-all-surfaces-through-one-point
      use: consulted
      note: "描画の口を 1 つにし、口を通らない KaTeX 呼び出しを全 JS の走査で落とす"
related: [IK-1221, IK-1222, IK-1223, IK-1224]
view_of: []
history: []
---

## 課題

症状: 式の候補・論文での該当箇所・構成図の札で、式が赤い生 TeX のまま出て読めない。

原因: KaTeX の呼び出しが面ごとに直書きで、マクロ表も失敗時の扱いも共有されていなかった。

## 発見の観点

ペルソナの使い込みの所見（symptom_report）を、呼び出し箇所の棚卸しと実データの一括描画（inventory）で確かめた。

## 解決の観点

描画の口を 1 つに置き（canonical_source）、口を通らない呼び出しを静的検査で落とす（guardrail_fix）。

## 一般化

外部の描画ライブラリは共有の口から呼び、拡張の表と失敗時の代替をその口に持たせる。
