# 2 本の論文の部品を並べて比べる（Paper Pair Compare）

状態: v1 実装済み（2026-11-27・migration なし）。正本はこの文書と `backend/core/paper_compare/`。

## 1. 目的

研究者（博士課程のペルソナ S2）が「どの論文のどの式・手続きが、別の論文のどれと同じか／違うか」を 1 画面で
突き合わせられるようにする。従来はグラフレビュー・理論モジュール・ライブラリがすべて 1 論文単位で、2 ループ RSD
と FoG が Π^[n] 基底を共有することは API の JSON を自作スクリプトで集合演算して初めて分かった
（goal_loop r1 の S2 報告の F2〜F4、T2 所見 4・5）。

## 2. 不変条項

| ID | 条項 |
|---|---|
| PC1 | 読み時導出・保存なし・LLM 0 回・埋め込み呼び出し 0 回。core は SELECT だけ。 |
| PC2 | 両方の document を `_ensure_document_viewable` に通す。不可視と不在は同じ 404。 |
| PC3 | 閉世界の言い方（「この 2 本の解析結果の中では」）。一致は同じ道具の**候補**で、確定はライブラリ。 |
| PC4 | 一致度・件数を DTO・画面に出さない（並べ替えにだけ使う）。片側の一覧の切り詰めは事実文で言う。 |
| PC5 | 同じ記号でも意味を断定しない（定める式の形 → 定める材料 → 定義の文の有無 の段で言い分ける）。 |
| PC6 | 工程の型（定義・導出などの動詞）だけの一致は手続きの共有に数えない。 |
| PC7 | 大きい論文でもメモリを抑える: `component_graph` の artifact と `graph_json` を読まない。artifact は 5 stage だけ。 |
| PC8 | 新しい書き込み経路を作らない。候補化は既存の `POST /api/admin/library/entries` と `POST /api/admin/deliberation/identity-links` を呼ぶだけ。確定は人間（ライブラリ）。 |

## 3. 入口

- 教材行の「⋯」→「ほかの論文と並べて比べる…」。相手は教材の一覧に出ている行（読める論文）から選ぶ（一覧 API を呼び直さない）。
- `window.PaperCompare.open(a, b, titleA?, titleB?)`（グラフレビューの related・ライブラリのカードから別担当が結ぶ）。

## 4. DTO（`GET /api/admin/documents/{a}/compare/{b}`・TeacherDisplayRoute）

```
{available, documents:{a:{document_id,title}, b:{...}}, facts:[...],
 library:{confirmed_label, candidate_label, confirmed:[{entry_id,name,entry_type_label,justification_label,a_items,b_items}], candidate:[...], facts},
 equations:{both:[{match_tier,match_tier_label,match_reason,a:{equation_id,display_label,latex,section_title,reconstructed,subexpression?},
                   b:[{…同上, symbol_map:[{a,b,same}], numbers_match, library_entry?}]}], a_only, b_only, *_truncated, facts},
 symbols:{both:[{relation,relation_label,a:{symbol,definition},b:{…}}], generic:[{symbol}], a_only, b_only, *_truncated, facts},
 procedures:{both:[{a:{module_key,label,summary,process_label}, b:{…}, basis:[{kind,text,equations?|symbols?}], shared_operations}], a_only, b_only, *_truncated, facts}}
```

## 5. 規則

1. **式の形**（`compare.match_equations`）: A の式ごとに、骨格 → 記号と添字の塊 → 符号と並びを無視 → 部分式 の順で最も強い段の一致を
   1 つ選ぶ（`core/library/equation_skeleton` の段・`is_substantial`・`is_generic_equation` を流用）。段の言葉は
   `core/library/schema.py::EQUATION_MATCH_TIER_TEXTS`、記号の対応表は `symbol_correspondence`。章は
   `knowledge_equations_live.section_id`（無ければ block → 節）を `document_structure` の見出しへ（論文層と同じ畳み方）。
2. **記号**（`compare.compare_symbols`）: 照合キーは `theory_modules.schema.symbol_match_key`。ただしこのキーは大文字小文字を畳むので、
   比較では `case_signature`（書体命令を外した英字の並び・大文字小文字あり）の一致も要求する（IK-1266）。関係は
   同じ形で定める → 同じ記号（具体的な記号）から定める → 両方に定義の文 → 比べられない、の 4 段。1 文字で両側とも定義の文の無い記号は畳む。
3. **手続き**（`compare.compare_procedures`）: 外枠の理論モジュール（`build_theory_modules(graph_json={})`・5 stage の artifact）どうしを、
   ①式の形が一致した式を両方が含む、②「具体的な記号」（添字つき・裸のギリシャ文字名でない）を両方が定めるか共通の基礎として受け取る、
   で組にする。裸のギリシャ文字（θ・η）は根拠にしない（IK-1267）。1 モジュールの相手は上限 3。
   保存行（`knowledge_theory_modules_live`）は入出力記号を持たないため使わない。
4. **共通ライブラリ**: 両方の document が状態 confirmed / candidate のリンクを持つ live なエントリ。エントリも両側のリンクも確定なら
   「確定済みの共通部品」、ほかは候補。本文の近さだけの候補（`is_proximity_only_candidate`）は出さない（CL4）。

## 6. 設計時の検査（pre-mortem）

| 変更の性質 | 型 | 本書での扱い |
|---|---|---|
| 記号名の照合 | `same-name-different-referents` | 大文字小文字の署名・裸のギリシャ文字の除外（IK-1266 / 1267）。 |
| 式の同一性を形で代用 | `extent-decided-by-proxy-signal` | 段の言葉で弱さを言い、記号・手続きの区画を併置（IK-1268）。 |
| 大きい論文の読み出し | `external-budget-exceeded` | PC7（component_graph / graph_json を読まない）を guardrail で固定。 |
| 新しい画面に既存規則を効かせる | `guardrail-does-not-cover-new-path` | TeacherDisplayRoute・アンカー網羅テストの対象 JS に登録。 |
| 権限の伝達 | `condition-not-propagated` | 両 document を route で個別にゲート（PC2）。 |

当たらない族: 再実行と削除（保存しない）・確定の担当（確定経路を持たない）。

## 7. 実装記録（2026-11-27）

- core: `backend/core/paper_compare/{schema,compare,loaders,__init__}.py`。API: `backend/api/routes/paper_compare.py`（main.py 直接登録）。
  UI: `frontend/public/js/admin-paper-compare.js` + `css/admin-paper-compare.css`（数式は `window.EGMath.renderToString` だけ）。
  アンカー 5（`materials.row-paper-compare` / `paper-compare.{modal,partner-select,open-graph,library-propose}`）+ マニュアル
  `docs/manual/teacher/29-admin-paper-compare.md` + capability `materials.paper_compare`（guidance_only）。
- 実測（開発 DB・サーバの外から core を呼ぶ）:
  - (i) 4ab24c55 × c795b2cf: 式 0・記号に Π^[n]_ij（別の意味の可能性）・手続き 3 組が Π^[n]_ij（RSD 側は共有の基礎 eq_Pi_ij）で結ばれた。
    式に出ない原因は時間微分の書き方の違い（IK-1268）、「同じ記号から定める」に上がらない原因は used_symbols に Π^{[n-1]} が無いこと（IK-1269）。
  - (ii) Horndeski 3 本: 06b3d852 × 18f79546・f5c8189d × 18f79546・06b3d852 × f5c8189d のどれでも、式の部分式
    `G_5(φ,X) G_{μν}∇^μ∇^ν φ` と記号 L_2〜L_5（同じ記号から定めている）、確定済みの共通部品「[T1] Horndeski ラグランジアン」が出た。
  - (iii) 4ab24c55 × 06b3d852: 式 0・手続き 0、記号は H・q・Ω_m・汎用の記号程度。期待どおり「共有はほとんど無い」。
    S2 のいう P_L(k) の定義の一致はこの組には無い（06b3d852 に該当式が無い）。
  - メモリ: tracemalloc の peak は 1 回の比較で約 15〜18MB、所要 2〜3 秒（4ab24c55 × 06b3d852 ほか 4 組）。
- 候補化（PC8）: 下書きのエントリ（`entry_type='equation'`・`domain_key='unassigned'`・凍結前）+ 2 つの式からの同一性リンク候補。
  `POST /entries` は人が作るエントリを review_status=confirmed で作る既存の挙動のままで、凍結と同一性リンクの確定は別操作。

## 8. 追補（第 2 周の実機所見の是正・2026-11-27）

- 入口（IK-1271）: ⋯ メニューのパネルが click の伝播を止めるため、admin.js が項目に直接リスナーを付け `PaperCompare.openPicker` を呼ぶ（委譲は撤去）。
  API の接頭辞の二重付け（IK-1270）は指揮者が是正。DTO を差し込む単体の撮影では実物の `apiFetch` を通らないので見えなかった。
- 記号の判定（IK-1272）: 定義の文は断片（末尾が `:` `,` や as/are/is、主な語が 3 未満）を数えない。関係に
  `definitions_worded_differently`「両方にある（定義の書き方は異なります）」を足し、「別の意味の可能性」は**添字の無い記号**で、
  散文どうしの主な語（5 語以上）がまったく重ならないときだけにした。実物 4ab24c55 × c795b2cf: f・Π^[n]_ij は「書き方は異なる」、
  M だけが「別の意味の可能性」（速度の冪の添字と n̂ の挿入回数 — 実際に別の数）。
- 表示（IK-1274）: 記号は同じ行の `notation_variants` の波括弧つきの書き方を優先（`display_symbol`）。
- 移動（IK-1273）: DTO に `section_id`（式）・`equation_id`（記号 = 定める式 / 手続き = 出力の式）を足し、各行の「論文の順で開く」が
  `GraphReview.openAt(..., {view:"paper", equationId, sectionId})` を呼ぶ。比較は隠すだけで、左下の「比較に戻る」で戻る。
- 実機の通し（稼働中の frontend に作業ツリーの JS を page.route で差し替え）: ⋯ → 項目 → 相手の選択 → 本文 → 記号の行の
  「論文の順で開く」→ グラフレビューの論文の順、まで通った（4ab24c55 はグラフ未構築のため論文の順は事実文のみ）。

## 9. 追補（語（概念）の重なり・添字の ℓ — LQG の若手 3 名の所見 B4・2026-12-11）

**実測（開発 DB・読み取りのみ）**: 短い総説 610674b5 × Zakopane 講義 6d0ed934 は式 0・手続き 0・記号 4（汎用 6）。式は 51 / 96 本あるが、
面積の固有値は総説では本文中の面積ギャップ `\underline{\Delta} := 4\sqrt{3}\pi\gamma\ell_{Pl}^2` だけで √(j(j+1)) の式が無い。
スピンフォームの振幅は総説 `\prod_f A_f(j_f)\prod_v A^{(\gamma)}_v(j_f,i_e)`・講義 `\prod_f (2j_f+1)\prod_v A_v(j_f,v_e)` で
面の振幅の書き方が実際に違う。面積の原典 a1a97e8a × A new look 3d29f9e0 の面積の式は `\sum_l \hbar \sqrt{j_l(j_l+1)}` と
`\sum_{l\in\Sigma}\sqrt{j_l(j_l+1)}` で、係数 ℏ と和の範囲が違い、共通の核 `\sqrt{j(j+1)}` は記号 1 つの部分式（部分式の下限
未満・角運動量一般の Casimir と区別できない）。講義 × A new look は同じ著者の重なる文で式 12・手続き 9 が結ばれており、
**骨格の段は壊れていない**。拾えない組は書き方が実際に違うので、段を緩めない（誤って結ぶ方向 — 一般形の除外と部分式の下限は保つ）。

**直したもの**: ①記号の照合で添字の `\ell` を `l` に畳む（`compare.compare_symbol_key` / `case_signature`。`h_{\ell}` と `h_l`・
`j_{\ell}` と `j_l`。別の添字の字 `j_l` と `j_f` は別の量なので畳まない。基底の `\ell`（長さの記号）はキーで区別したまま。
正本の `symbol_match_key` は理論モジュール・シミュレーションも使うので変えない）。②DTO に区画 `concepts`
（`{label, both:[{label, region_label, domain_label, a:{perspective_labels, provenance_labels}, b:{…}}], facts}`）を足した:
2 本が**分野の地図の同じ場所**（`landscape_placements` の live = confirmed / inferred / review_required を、
`atlas_store.load_frozen_history` → `build_node_resolver` で現行版へ読み替えたノード）に置かれている組を、観点と出所
（「教員確認済み」「AIによる推定（未確認）」）つきで並べる。式・記号の一致とは別の事実として区画を分け、その旨を事実文で言う。
対応の付かないノード・ラベルの引けないノードは並べない（内部 ID を表示名にしない）。共通ライブラリの重なりは既存の区画のまま。
実測で 610674b5 × 6d0ed934 に「量子幾何」、a1a97e8a × 3d29f9e0 に「背景独立性」「運動学的量子化」「量子幾何」が出る（いずれも AI の推定）。

PC の条項との照合: PC1（SELECT のみ・LLM 0 回 — 既存の配置を読むだけ）/ PC3（閉世界・「同じ場所に置かれている」は記録の事実で
同一性の主張ではない）/ PC4（数なし・上限 20 で切ったら事実文）/ PC8（書き込みなし）。画面は `admin-paper-compare.js` の
`renderConcepts`（文言はサーバの素通し）。

### 9.1 pre-mortem

| 変更の性質 | 型 | 扱い |
|---|---|---|
| 照合キーの畳み方を比較だけで変える | `duplicate-canonical-sources` | 正本 `symbol_match_key` は変えず、比較側の 1 関数に閉じる（理由をコメントに書いた）。キーと署名の両方を同じ規則で畳む |
| 既存の配置を新しい面に出す | `condition-not-propagated` / `rule-enforced-per-surface` | 学習者の面ではない（教員の比較・TeacherDisplayRoute）。可視性は呼び出し側が両方を `_ensure_document_viewable` 済み。rejected・superseded は読まない |
| AI 推定の配置を並べる | `ai-decides-instead-of-human` | 行ごとに出所ラベル・区画の事実文で未確認を言う |
