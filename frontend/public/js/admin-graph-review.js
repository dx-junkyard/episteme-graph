/**
 * グラフ対話レビュー（Graph Dialogue Review）
 * 正本: docs/features/graph_dialogue_review_design.md
 *
 * 教材管理「アップロード済み教材」の各行から起動するフルスクリーンモーダル。
 * 理論操作グラフを見取り図に、①構造を見る ②AI と確かめる ③その場で確定する
 * （component 承認/却下・backing claim 承認）を1画面で行う。
 *
 * - ES5 / IIFE。window.GraphReview を公開。admin.js の initApp() から init({...}) で DI。
 * - グラフ描画は window.LectureStudio.graphView（原稿スタジオの lsGraph* 純関数群の
 *   公開面）へ委譲する（GR8: 描画ロジックを二重実装しない）。
 * - 承認・却下は教員の明示ボタンのみ（GR1）。AI 応答から承認 API を呼ぶ経路は無い。
 * - ノード対話 = 既存 W層 sessions API / グラフ全体対話 = graph-sessions API。
 *   confidence の生値は扱わない（GR3 — API 側が confidence_label のみ返す）。
 * - ハンズフリー音声対話は window.AdminVoiceChat（DOM 非依存エンジン）へ委譲し、
 *   ここは「文字起こし → sendChatText → 読み上げ」の配線だけを持つ。音声から
 *   承認・却下 API を呼ぶ経路は作らない（GR1: 確定は教員の明示ボタンのみ）。
 */
(function () {
  "use strict";

  var deps = { apiFetch: null, escHtml: null, getToken: null };

  var state = {
    documentId: null,
    title: "",
    graph: null,
    loading: false,
    layer: "main",
    unreviewedOnly: false,
    selectedNodeId: "",
    network: null,
    chatMode: "graph", // "graph" | "node"
    nodeSessions: {},  // component_id -> session dict
    graphSession: null,
    chatMessages: [],  // 表示中モードのメッセージ [{role, content, stance}]
    chatAnnotations: [], // 直近応答の候補注釈
    chatStanceLabel: "", // 直近応答の stance_label（履歴分の表示にも使う）
    chatBusy: false,
    detailNotice: null, // 再描画をまたいで一度だけ再表示する操作結果 {message, kind}
    view: "graph",      // "graph" | "paper"（左ペインの表示。論文層 = graph_paper_layer_design.md）
    paperLayer: null,   // 論文層 DTO（読み時射影。取得前は null）
    paperLayerError: null, // 論文層の取得失敗の事実文（グラフ・レビュー操作は止めない）
    preserveViewOnce: false, // 次の再描画でズーム・パンを維持する（fit しない）
    focusNodeOnce: "",  // 次の描画で視点を合わせるノード（論文の順 → グラフの双方向）
    voiceLoop: null,    // AdminVoiceChat のコントローラ（起動中のみ）
    voicePlayer: null,  // 読み上げ中の Audio（停止時に止める）
    nodePositions: {},  // 教員が動かしたノードの位置 {node_id: {x, y}}（端末に保存）
    // 理論モジュール層（theory_module_layer_design.md §8.1）。層トグルの1つだが
    // state.layer には入れない（getScreenContext の layer 語彙と画面の層フィルタを変えない）。
    moduleView: false,        // true = キャンバスにモジュール図を描く
    selectedModuleKey: "",    // モジュール図で選択中のモジュール（または sink・母線）の読み時キー
    selectedModuleFamily: "", // 構成図で押した絵柄の族（詳細の手順の行を強調する。空 = なし）
    paperHighlight: null,     // 「論文で開く」で強調する {sectionId, equationIds}（表示のみ・保存しない）
    selectedEquationId: "",   // 論文の順の式チップで開いた式（右ペインに式そのものの詳細。IK-1411）
    namesBusy: false,         // 名前の生成・確定の操作中（二重送信しない）
    kindsBusy: false,         // 手法の型の読み取り・確定の操作中（二重送信しない）
    methodCatalog: null,      // 「型を選ぶ」の選択肢（GET /admin/method-cards。開いた時に 1 回だけ取る）
    methodNameBusy: false,    // 名前のある手法の結び付け・原案・判断の操作中（二重送信しない）
    methodNameNotice: null,   // 取り直しの後に手順の行へ戻す事実文 {step, text, kind}
    archView: null,           // 構成図の mount 結果（setSelected を持つ。箱の図・他の層では null）
    paperLocations: [],       // 詳細ペインの「論文での該当箇所」の行（ボタンは添字だけを持つ）
    theoryModules: null,      // theory-modules DTO（読み時導出。取得前は null）
    theoryModulesError: null, // 取得失敗の事実文（グラフ・レビュー操作は止めない）
    layerChosenByUser: false, // 教員が層を選んだら、初期表示の自動切替をしない
    moduleAutoDecided: false, // 初期表示（O-3 (b)）の判定は開くたびに一度だけ
    // 同じ構造のモジュールを持つ論文（theory_module_layer_design.md §13.7 / §13.9）。
    // 最初に外枠モジュールを選んだときに教材ごと 1 回だけ取得する（ポーリングしない）。
    relatedModules: null,          // theory-modules/related DTO（取得前・失敗時は null）
    relatedModulesRequested: false, // この教材で取得を始めたか（開くたびに戻す）
    relatedModulesFailed: false,   // 取得失敗（区画ごと出さない fail-soft）
    // 攻略の読み取り（attack_pattern_library_design.md §7.5 / §10）。区画を初めて開いたときに 1 回取る。
    attack: null,             // GET /admin/documents/{id}/attack-readings の DTO（取得前・失敗時は null）
    attackError: "",          // 取得失敗の事実文（区画の中に出す。グラフ・レビュー操作は止めない）
    attackRequested: false,   // この教材で取得を始めたか（開くたびに戻す）
    attackOpen: false,        // 区画の開閉（描き直しで閉じない）
    attackBusy: false,        // 読み取る・確定・見送り・付け替え・手で作る の操作中（二重送信しない）
    attackForbidden: false,   // 編集権限が無いと分かった（403/404）。以後ボタンを無効にして理由を出す
    attackNotice: null,       // 取り直しの後に区画の先頭へ戻す事実文 {text, kind}
  };

  // -------------------------------------------------------------------------
  // ノード配置の保存（教員が動かした位置を覚えておく）
  //
  // 自動レイアウト（graphView.layoutPositions）は毎回同じ配置を返すため、教員が
  // ドラッグで動かしても層の切替・承認後の再読み込みで元に戻ってしまっていた。
  // 動かした位置は「その端末で見るときの都合」なのでサーバへは持たせず、
  // localStorage に教材単位で置く（node_id は層をまたいで一意なので層では分けない）。
  // 保存できない環境（プライベートウィンドウ等）では黙って自動配置のまま動く。
  // -------------------------------------------------------------------------
  var POSITION_STORAGE_PREFIX = "eg_graph_review_layout:";
  var POSITION_STORAGE_MAX_NODES = 600; // 際限なく膨らませない

  function positionStorageKey(documentId) {
    return POSITION_STORAGE_PREFIX + String(documentId || "");
  }

  function loadNodePositions(documentId) {
    try {
      var raw = window.localStorage.getItem(positionStorageKey(documentId));
      if (!raw) return {};
      var parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== "object") return {};
      var clean = {};
      Object.keys(parsed).forEach(function (id) {
        var pos = parsed[id];
        if (!pos || typeof pos.x !== "number" || typeof pos.y !== "number") return;
        if (!isFinite(pos.x) || !isFinite(pos.y)) return;
        clean[id] = { x: pos.x, y: pos.y };
      });
      return clean;
    } catch (e) {
      return {};
    }
  }

  function persistNodePositions() {
    var documentId = state.documentId;
    if (!documentId) return;
    try {
      var ids = Object.keys(state.nodePositions);
      if (!ids.length) {
        window.localStorage.removeItem(positionStorageKey(documentId));
        return;
      }
      if (ids.length > POSITION_STORAGE_MAX_NODES) {
        // 上限を超えたら古いものから落とす（保存自体を諦めない）。
        ids.slice(0, ids.length - POSITION_STORAGE_MAX_NODES).forEach(function (id) {
          delete state.nodePositions[id];
        });
      }
      window.localStorage.setItem(
        positionStorageKey(documentId), JSON.stringify(state.nodePositions)
      );
    } catch (e) { /* 保存できない環境では自動配置のまま続ける */ }
  }

  function hasSavedNodePositions() {
    return Object.keys(state.nodePositions || {}).length > 0;
  }

  // 自動レイアウトの上に、教員が動かした位置だけを重ねる（表示中のノードのみ）。
  function withSavedPositions(positions, nodes) {
    var g = gv();
    (nodes || []).forEach(function (node) {
      var id = g.nodeId(node);
      var saved = id && state.nodePositions[id];
      if (saved) positions[id] = { x: saved.x, y: saved.y };
    });
    return positions;
  }

  // ドラッグ終了時に、動かしたノードの位置だけを控える。
  function rememberDraggedNodes(network, nodeIds) {
    if (!network || !nodeIds || !nodeIds.length) return;
    var moved = false;
    try {
      var current = network.getPositions(nodeIds);
      nodeIds.forEach(function (id) {
        var pos = current[id];
        if (!pos || !isFinite(pos.x) || !isFinite(pos.y)) return;
        state.nodePositions[id] = { x: Math.round(pos.x), y: Math.round(pos.y) };
        moved = true;
      });
    } catch (e) { return; }
    if (!moved) return;
    persistNodePositions();
    renderResetLayoutButton();
  }

  function resetNodePositions() {
    state.nodePositions = {};
    persistNodePositions();
    renderResetLayoutButton();
    renderNetwork(); // 自動レイアウトで組み直す（視点は fit に戻す）
    setStatus("graph-review-graph-status", "ノードの配置を自動の並びに戻しました。", "info");
  }

  function renderResetLayoutButton() {
    var btn = document.getElementById("graph-review-reset-layout");
    if (!btn) return;
    btn.disabled = !hasSavedNodePositions();
    btn.title = btn.disabled
      ? "ノードをドラッグで動かすと、その配置がこの端末に保存されます。"
      : "動かしたノードの配置を捨てて、自動の並びに戻します。";
  }

  // component / claim の review_status → 表示ラベル（graphView と同じ語彙世界。
  // graphView.sourceBackingLabel は backing 用なので、承認状態はここで持つ）。
  var REVIEW_STATUS_LABELS = {
    teacher_approved: "承認済み",
    teacher_reviewed: "承認済み",
    endorsed: "承認済み",
    teacher_review_required: "未レビュー",
    review_required: "要確認",
    needs_revision: "要修正",
    rejected: "却下",
    source_backed: "原文裏付けあり（未承認）",
  };
  var APPROVED_STATUSES = { teacher_approved: true, teacher_reviewed: true, endorsed: true };

  // 解析結果にしか無い根拠 claim の出所（reference_index の origin）→ 表示ラベル。
  // claim_object（通常の claim 生成物）は出所を書かない（情報量ゼロのチップを増やさない）。
  var CLAIM_ORIGIN_LABELS = {
    equation_synthesis: "式から合成",
    atomic_rewrite: "主張の細分化",
  };

  // 論文層（graph_paper_layer_design.md §3）の語彙 → 表示ラベル。
  // いずれも論文層 DTO だけで閉じる小さな表で、graphView の語彙とは重ならない。
  var EQUATION_ROLE_LABELS = {
    input: "入力",
    intermediate: "中間",
    output: "出力",
    definition: "定義",
    constraint: "制約",
    linked: "関連",
  };
  var SYMBOL_ROLE_LABELS = { eliminated: "消去", retained: "保持" };
  var EXPLANATION_STATUS_LABELS = { approved: "承認済み", candidate: "候補" };

  // 論文層の事実文（PL8: 欠落は例外にせず1行の事実として出す）。
  var PAPER_LOADING_TEXT = "論文層を読み込んでいます…";
  var PAPER_ERROR_TEXT = "論文層を取得できませんでした。";
  var PAPER_UNAVAILABLE_TEXT = "この教材では、論文の順で表示できる解析結果がありません。";
  var PAPER_SECTION_EMPTY_TEXT = "この章は、図の部品と対応づけられていません。";
  var NEAR_STRUCTURE_SAME_FORM_TEXT = "同じ形の式がある";
  var SHARED_PARTS_HEADING = "共通ライブラリ";
  var SHARED_PART_GLYPH = "◆";
  var PAPER_UNLOCATED_TEXT = "論文上の位置を特定できませんでした（式・根拠・claim へのリンクがありません）";
  var PAPER_NODE_MISSING_TEXT = "このノードに対応する論文側の情報はありません。";

  // キャンバスの離散マーク（設計書 §5.3）。論文側の要素（章・式・引用・図表）が
  // 結び付いているノードに1文字だけ足す。**種別だけ**を示し、件数は出さない（PL4）。
  var PAPER_CUE_GLYPH = "¶";
  var PAPER_CUE_LEGEND_TEXT = "¶ 論文要素あり";
  var PAPER_CUE_KIND_LABELS = [
    { key: "sections", label: "章" },
    { key: "equations", label: "式" },
    { key: "evidence", label: "引用" },
    { key: "figures", label: "図表" },
    { key: "tables", label: "図表" },
  ];

  // 是正 F6（2026-09-10・六つのレンズ §4 第1波 #5）: 解析時の警告は承認しても
  // 消えない（サーバが退避する）。承認ボタンの隣に事実文として並置し、押す前に
  // 「疑う材料」が目に入るようにする（vision §4 改訂原則1）。件数は出さない。
  var ANALYSIS_WARNING_HEADING = "解析時点の警告（承認は止めません。内容を確認のうえ判断してください）:";

  // 画面文脈アダプター（assistant_screen_adapter_design.md §4.1 / SA1）。
  // 画面が AI 対話へ渡すのは「参照だけ」。描画されたテキスト・DTO 本体は渡さない。
  var SCREEN_CONTEXT_SCREEN = "graph_review";
  var SCREEN_CONTEXT_MAX_ENTITIES = 20;
  var SCREEN_CONTEXT_MAX_TITLE_CHARS = 40;

  // AI 応答の立場ラベル（GR1）。応答本文に留保を散らす代わりに、この1枚のチップが
  // 「AI の読みであって確定ではない」ことを引き受ける。文字列の正はサーバの
  // stance_label で、履歴の再読み込み（サーバ応答を伴わない描画）だけがここへ落ちる。
  var STANCE_LABEL_FALLBACK = "AIの読み（未確認）";

  // 網羅性の但し書き（「未レビューのノードや式詳細は多数ありますが…」）を AI 応答の
  // 本文から外し、会話の最後の1枚のラベルが引き受ける（§18）。この画面の目的は
  // 概要を掴むことで、網羅性は教員がここから正確に判断するものではない。件数は
  // 出さない（GR3）。文字列の正本はサーバの core/label_vocab.py::REVIEW_PENDING_LABEL
  // で、ここは逐語ミラー（一致は ui_static テストが固定）。
  var REVIEW_PENDING_LABEL = "未レビューの要素あり";

  // 理論モジュール層（theory_module_layer_design.md §7.3 / §8.1）の事実文と見出し。
  // 件数・接点の本数・閾値は描かない（TM6）。内部 ID（module_key / eq_op_ 等）は
  // 描かず、DTO の label / display_label だけを出す（TM10）。
  var MODULE_LAYER_LABEL = "理論モジュール";
  var MODULE_LOADING_TEXT = "理論モジュールを読み込んでいます…";
  var MODULE_ERROR_TEXT = "理論モジュールを取得できませんでした。";
  var MODULE_UNAVAILABLE_TEXT = "この教材では式の導出が再現されていないため、理論モジュールを組めません。";
  var MODULE_CLAIM_SEQUENCE_EMPTY_TEXT = "この教材では式の導出を再現できていません。主張の並びは『論文の順』で見られます。";
  var MODULE_EMPTY_DETAIL_TEXT = "モジュールを選ぶと、何を受けて何を返すか（外から受ける式・外へ出す式）と、中の手順が表示されます。";
  // 何も選んでいないときの右ペインの先頭（図の読み方）。解析の事実文は畳みの中へ。
  var MODULE_GUIDE_HEADING = "図の読み方";
  var MODULE_GUIDE_LINES = [
    "札の読み方: 左の色つきの印が工程の系統（置く・変える・絞る・確かめる）、太い字が部品の名前（AI によるもので、教員の確認前のものを含みます）、その下が記号です。",
    "区画の番号（①②…）は読む順です。理論の出発点から結果へ向かいます。",
    "札や帯を押すと、中身・つながり（線）・論文での場所が出ます。"
  ];
  // 理論モジュールの詳細でだけ、枠の裏付け状態を「原文との対応」の言い方にする（graphView の語彙は変えない）。
  var MODULE_BACKING_LABELS = {
    source_backed: "確認済み",
    partially_source_backed: "一部のみ確認",
    review_required: "未確認",
    inferred: "推定"
  };
  var MODULE_BACKING_CHIP_PREFIX = "原文との対応: ";
  // 見出し・式の要約の出所（札の上には書かず、詳細ペインの見出し横に出す）。
  var MODULE_SUMMARY_SOURCE_LABELS = {
    explanation: "AI による説明の候補（未確認）",
    summary: "解析による要約（未確認）"
  };
  // 部品の短い名前（AI の候補 → 教員の確定。theory_architecture_diagram_design.md §12）。
  var PART_NAME_MAX_CHARS = 14;
  var PART_NAME_STATUS_LABELS = {
    candidate: "AI の候補（未確認）",
    approved: "確認済み",
    teacher: "教員が付けた名前"
  };
  var PART_NAME_TOO_LONG_TEXT = "名前は 14 字までです。";
  var PART_NAME_EMPTY_TEXT = "名前を入力してください。";
  var PART_NAME_FORBIDDEN_TEXT = "この教材を編集できる教員だけが実行できます。";
  var PART_NAMES_PROPOSE_CONFIRM = "この論文の部品の説明・工程・記号を外部の AI に送り、短い名前の候補を作ります。確定済みの名前は変わりません。";
  var PART_NAMES_PROPOSING_TEXT = "名前の候補を作っています…";
  var PART_NAMES_DONE_TEXT = "名前の候補を作りました。";
  var MODULE_SINK_THESIS_HEADING = "導いたこと";
  var MODULE_SINK_INPUTS_SUMMARY = "受け取る式";
  var MODULE_NOTES_SUMMARY = "解析上の注記";
  // 図の上の要点の帯（論文層 DTO の再構成文。教員の確定ではない）。
  var MODULE_SUMMARY_ROWS = [
    { key: "central_question", heading: "問い" },
    { key: "central_thesis", heading: "導いたこと" },
    { key: "goal", heading: "ねらい" }
  ];
  var MODULE_SUMMARY_SOURCE_LABEL = "AI による読み取り（未確認）";
  var MODULE_SUMMARY_FOLD_AFTER = 3;
  var MODULE_COMPARISON_HEADING = "照合用（AI の原案）";
  var MODULE_ISOLATED_TEXTS = {
    cycle: "導出のつながりに循環があるため単独にしています",
    interface_too_wide: "隣の手順と接点が多く、まとめていません",
  };
  // 同じ構造のモジュールを持つ論文（§13.9）。「同じ構造」は事実で、同一性の候補ではない
  // （TM13）ので候補の status は出さない。件数・指紋は描かない。タイトルはリンクにしない
  // （v1）ので操作要素ではなく事実の区画 — data-ui-anchor は付けない。
  var MODULE_RELATED_HEADING = "同じ構造のモジュールを持つ論文";
  var MODULE_RELATED_NOTE = "工程の型と、受け渡す式の形が同じモジュールを持つ論文です（閲覧できる論文だけを示します）。";
  var MODULE_RELATED_NONE_TEXT = "このモジュールと同じ構造のモジュールを持つ他の論文は、このコーパスの中では見つかっていません。";
  // 照合の対象外（§22 A）。成員が少ないか、単一の工程の型だけのモジュールは照合しない。
  var MODULE_RELATED_INELIGIBLE_TEXT = "このモジュールは工程が少ないか単一の工程の型だけでできているため、構造の照合の対象にしていません。";
  var MODULE_RELATED_UNMATCHED_TEXT = "このモジュールは保存済みのモジュールと対応が取れないため、同じ構造の論文を示していません。";
  var MODULE_SINK_PREFIX = "sink:"; // 合成ノードの vis id（表示しない）
  // 区画を左から並べる段階の順（A層 component_graph.schema.THEORY_STAGES の順。語彙の鍵だけで、
  // 日本語の表示名は element-vocab.js が正本）。
  var MODULE_STAGE_ORDER = [
    "theory_basis", "observation_model", "observable_construction", "equation_system",
    "elimination", "consistency_relation", "diagnostic_application"
  ];
  var MODULE_BUS_PREFIX = "bus:";   // 共通に使う式の母線の vis id（表示しない）
  // 論文での該当箇所（theory_architecture_diagram_design.md §6.2）。論文層 DTO との突き合わせだけで組み、
  // 章の解決はここでやり直さない。所在が無いときは推定せず事実文にする（AD5）。
  var MODULE_LOCATION_HEADING = "論文での該当箇所";
  var MODULE_LOCATION_NONE_TEXT = "この部品の式は、論文の章との対応が取れていません。";
  var MODULE_LOCATION_LOADING_TEXT = "論文層を読み込んでいます。読み込み後に該当箇所を表示します。";
  var MODULE_LOCATION_OPEN_LABEL = "論文の順で開く";
  var METHOD_CARD_BUTTON_LABEL = "手法";
  // 手法の型の読み取り（method_cards_design.md §21.5）。族・型の名前は DTO の文字列を描く（この JS に表を持たない）。
  var METHOD_KINDS_PROPOSE_CONFIRM = "この論文の式の導出の手順（操作の語・解析の要約・式・根拠の文）を外部の AI に送り、" +
    "手順ごとの手法の型を読み取ります。確定・見送り済みの手順は読み直しません。";
  var METHOD_KINDS_PROPOSING_TEXT = "手法の型を読み取っています…";
  var METHOD_KINDS_DONE_TEXT = "手法の型の読み取りを終えました。";
  var METHOD_KINDS_FAILED_TEXT = "手法の型を読み取れませんでした。";
  var METHOD_KIND_DECIDE_FAILED_TEXT = "操作できませんでした。";
  var METHOD_KIND_FORBIDDEN_TEXT = "この教材を編集できる教員だけが実行できます。";
  var METHOD_KIND_ANALYSIS_PREFIX = "解析では「";
  var METHOD_KIND_ANALYSIS_SUFFIX = "」の操作";
  var METHOD_KIND_PICK_LABEL = "型を選ぶ";
  var METHOD_KIND_PICK_PLACEHOLDER = "型を選んでください";
  var METHOD_KIND_PICK_FAMILY_ONLY = "（型は指定しない）";
  var METHOD_KIND_CATALOG_FAILED_TEXT = "型の一覧を取得できませんでした。";
  // 名前のある手法（method_cards_design.md §22.6）。手法の名前・状態・出所の文言は DTO の文字列を描く。
  var METHOD_NAME_LINE_PREFIX = "名前のある手法: ";
  var METHOD_NAME_PICK_LABEL = "名前のある手法を結ぶ";
  var METHOD_NAME_PICK_PLACEHOLDER = "名前のある手法を選んでください";
  var METHOD_NAME_PICK_NONE_TEXT = "この手順の族には、取り込まれている名前のある手法がありません。";
  var METHOD_NAME_DRAFT_LABEL = "名前の原案を作る";
  var METHOD_NAME_DRAFT_CONFIRM = "この手順の材料（操作の語・解析の要約・式・根拠の文）と、この族の名前のある手法の一覧を" +
    "外部の AI に送り、名前のある手法の原案を作ります。AI を 1 回呼びます。結果は候補（未確認）として保存され、" +
    "確定するまで手法のカードには反映されません。よろしいですか？";
  var METHOD_NAME_DRAFTING_TEXT = "名前のある手法の原案を作っています…";
  var METHOD_NAME_DRAFT_FAILED_TEXT = "名前のある手法の原案を作れませんでした。";
  var METHOD_NAME_REJECT_PROMPT = "見送りの理由を入力してください（理由は記録に残ります）。";
  var METHOD_NAME_REJECT_EMPTY_TEXT = "見送りには理由が必要です。送信していません。";
  var METHOD_NAME_DECIDE_FAILED_TEXT = "操作できませんでした。";
  var METHOD_CATALOG_LABEL = "手法の一覧";
  // この論文の攻略（attack_pattern_library_design.md §7.5 / §10）。妨げ・手放すものの型の名前・状態・出所・事実文は
  // DTO の文字列を描く（語彙の表をこの JS に持たない）。数（本数・割合・確信度）は描かない（AK7）。
  var ATTACK_SECTION_TITLE = "この論文の攻略";
  var ATTACK_PROPOSE_LABEL = "攻略を読み取る";
  var ATTACK_PROPOSE_CONFIRM = "この論文の主張（妨げ・手放したものの候補の文）と式の導出の手順、攻略の型の一覧を" +
    "外部の AI に送り、攻略の読み取りの候補を作ります。AI を 1 回呼びます。結果は候補（未確認）として保存され、" +
    "確定済み・見送り済みの読み取りは変わりません。よろしいですか？";
  var ATTACK_PROPOSING_TEXT = "攻略を読み取っています…";
  var ATTACK_PROPOSE_FAILED_TEXT = "攻略を読み取れませんでした。";
  var ATTACK_FORBIDDEN_TEXT = "この教材を編集できる教員だけが実行できます。";
  var ATTACK_LOADING_TEXT = "攻略の読み取りを読み込んでいます…";
  var ATTACK_LOAD_FAILED_TEXT = "攻略の読み取りを読み込めませんでした。区画を閉じて開き直してください。";
  var ATTACK_DECIDE_FAILED_TEXT = "操作できませんでした。";
  var ATTACK_STORY_HEADING = "論文の筋";
  var ATTACK_CANDIDATES_HEADING = "候補";
  var ATTACK_REVERSE_HEADING = "手法からの逆引き";
  var ATTACK_MANUAL_HEADING = "手で 1 行作る";
  var ATTACK_PART_LABELS = {
    obstacle: "妨げ",
    strategy: "攻略の型",
    methods: "使った手法",
    concession: "手放したもの",
    steps: "使った手順"
  };
  var ATTACK_APPROVE_LABEL = "確定";
  // 確定の前に原文と在りかを見る（ks_loop 第 1 周 P5 所見 3）。主張の文は解析の書き換えのことがあるので、
  // 論文の逐語は別に折りたたみで出す（ラベルは DTO の source_quote_label）。
  var ATTACK_SOURCE_LOCATE_LABEL = "論文の順でこの章を開く";
  var ATTACK_APPROVE_REASON_PLACEHOLDER = "確定の理由（任意・記録に残ります）";
  var ATTACK_DISMISS_LABEL = "見送り";
  var ATTACK_DISMISS_SEND_LABEL = "見送る";
  var ATTACK_DISMISS_PLACEHOLDER = "見送りの理由（記録に残ります）";
  var ATTACK_DISMISS_EMPTY_TEXT = "見送りには理由が必要です。送信していません。";
  var ATTACK_REASSIGN_LABEL = "攻略の型を付け替える";
  var ATTACK_REASSIGN_PLACEHOLDER = "付け替える攻略の型を選んでください";
  var ATTACK_UNDECIDED_OPTION = "（型は未定）";
  var ATTACK_MANUAL_OBSTACLE_LABEL = "妨げの型";
  var ATTACK_MANUAL_OBSTACLE_CLAIMS_LABEL = "妨げの文（論文の主張から選ぶ・選ばなくてもよい）";
  var ATTACK_MANUAL_STRATEGY_LABEL = "攻略の型";
  var ATTACK_MANUAL_STEPS_LABEL = "使った手順";
  var ATTACK_MANUAL_CONCESSION_CLAIMS_LABEL = "手放した文（論文の主張から選ぶ）";
  var ATTACK_MANUAL_SUBMIT_LABEL = "この内容で作る（確定で入ります）";
  var ATTACK_MANUAL_NONE_TEXT = "（選べる項目がありません）";
  var ATTACK_MANUAL_DONE_TEXT = "読み取りを 1 行作りました。";
  var ATTACK_HIGHLIGHT_NO_STEPS_TEXT = "この読み取りには使った手順がありません。構成図では強調できません。";
  var ATTACK_HIGHLIGHT_NO_MODULE_TEXT = "使った手順は、構成図の部品に含まれていません。";
  var ATTACK_HIGHLIGHT_NO_MAP_TEXT = "この教材では構成図を描けないため、使った手順の一覧だけを示しています。";
  var ATTACK_HIGHLIGHT_DONE_TEXT = "使った手順を持つ部品を構成図で強調しました。";
  var MODULE_LOCATION_QUOTE_MAX = 2;
  var MODULE_BUS_HEADING_PREFIX = "共通に使う式";
  var MODULE_CANVAS_LABEL_MAX_CHARS = 48;
  var MODULE_CANVAS_LABEL_LINE_CHARS = 16;

  function esc(text) {
    return deps.escHtml ? deps.escHtml(text == null ? "" : String(text)) : String(text == null ? "" : text);
  }

  function gv() {
    return (window.LectureStudio && window.LectureStudio.graphView) || null;
  }

  // claim 本文・ノードの説明は「地の文に TeX が混ざる」文字列。数式は数式として出す
  // （生の $P_{\rm L}(k)$ を教員に読ませない）。描画の実装は原稿スタジオの正本
  // graphView.inlineMathHtml に委譲し、未ロード時は素のエスケープへ縮退する（GR8）。
  function richText(text) {
    var view = gv();
    if (view && view.inlineMathHtml) return view.inlineMathHtml(text);
    return esc(text);
  }

  function reviewStatus(node) {
    return String((node && node.review_status) || "teacher_review_required");
  }

  function reviewStatusLabel(status) {
    return REVIEW_STATUS_LABELS[String(status || "")] || String(status || "") || "未レビュー";
  }

  function isApproved(status) { return !!APPROVED_STATUSES[String(status || "")]; }
  function isRejected(status) { return String(status || "") === "rejected"; }
  function isUnreviewedNode(node) {
    var status = reviewStatus(node);
    return !isApproved(status) && !isRejected(status);
  }

  function graphNodes() {
    return (state.graph && state.graph.nodes) || [];
  }

  function nodeById(nodeId) {
    var view = gv();
    var nodes = graphNodes();
    for (var i = 0; i < nodes.length; i++) {
      if (view.nodeId(nodes[i]) === nodeId) return nodes[i];
    }
    return null;
  }

  // 「まだ人が見ていない要素が残っているか」だけを返す（層トグルに依らず、AI が読む
  // grounding と同じ母集合 = debug 層を除く全ノード。件数・内訳は出さない）。
  function hasPendingReviewElements() {
    var nodes = graphNodes();
    for (var i = 0; i < nodes.length; i++) {
      var node = nodes[i];
      if (String((node && node.graph_layer) || "main").toLowerCase() === "debug") continue;
      if (isUnreviewedNode(node)) return true;
    }
    return false;
  }

  function unreviewedNodesInView() {
    // グラフ未ロード・読み込み失敗中は空扱い（filterByLayer に null を渡さない）。
    if (!state.graph) return [];
    // モジュール図はレビュー対象のノードを描かない（承認は式の詳細層・主グラフで行う）。
    if (state.moduleView) return [];
    var view = visibleGraphView();
    return (view.nodes || []).filter(isUnreviewedNode);
  }

  // theory_components の行 ID（DB UUID）かどうか。集約 main ノード（theory_op_0001 等の
  // graph-native ID）は行を持たないため、承認・却下の対象にしない。
  function isDbUuid(value) {
    return /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(String(value || ""));
  }

  // 「深く検討」／ノード対話が指す実体要素の ID。
  //
  // 理論操作グラフのノードは3種類の ID を持ちうる:
  //   - DB UUID（component ノード。debug 層や旧グラフ）→ そのまま theory_components の行。
  //   - graph-native ID（theory_op_0001 = 集約 main ノード / eq_op_0001 = 式の詳細層）
  //     → theory_components の行を持たないため、それ自体では要素として開けない。
  //     代わりに集約元の代表要素（representative_component_id。component_assembly の
  //     agent 側 ID）を使う。backend は agent 側 ID を document_id スコープで解決する。
  // どれも取れないノードは実体要素に解決できないので、ボタンを出さず事実文で案内する
  // （422 を「指定が不正」として見せない）。
  function deliberationTargetId(node) {
    if (!node) return "";
    var nodeId = gv().nodeId(node);
    if (isDbUuid(nodeId)) return nodeId;
    var representative = String(node.representative_component_id || "").trim();
    if (representative) return representative;
    var linked = node.linked_component_ids;
    if (linked && linked.length) {
      for (var i = 0; i < linked.length; i++) {
        var candidate = String(linked[i] || "").trim();
        if (candidate) return candidate;
      }
    }
    return "";
  }

  // 送信時にキャプチャした表示コンテキストが、応答到着時もまだ表示中かどうか。
  function isCurrentContext(mode, nodeKey) {
    if (state.chatMode !== mode) return false;
    if (mode === "node" && state.selectedNodeId !== nodeKey) return false;
    return true;
  }

  // -------------------------------------------------------------------------
  // モーダル骨格
  // -------------------------------------------------------------------------

  function ensureModal() {
    var modal = document.getElementById("graph-review-modal");
    if (modal) return modal;
    modal = document.createElement("div");
    modal.id = "graph-review-modal";
    modal.className = "graph-review-modal";
    modal.hidden = true;
    modal.innerHTML = "" +
      '<div class="graph-review-frame" role="dialog" aria-label="グラフレビュー" data-ui-anchor="graph-review.modal">' +
        '<div class="graph-review-header">' +
          '<div class="graph-review-title">🕸 グラフレビュー — <span id="graph-review-title-text"></span>' +
            '<span id="graph-review-graph-updated" class="graph-review-graph-updated"></span></div>' +
          '<div class="graph-review-toolbar">' +
            '<span class="graph-review-viewtoggle" data-ui-anchor="graph-review.paper-view">表示: ' +
              '<button type="button" class="graph-review-view-btn" data-graph-review-view="graph">グラフ</button>' +
              '<button type="button" class="graph-review-view-btn" data-graph-review-view="paper">論文の順</button>' +
            "</span>" +
            '<span id="graph-review-layer-toolbar" data-ui-anchor="graph-review.layer"></span>' +
            '<span id="graph-review-paper-cue-legend" class="graph-review-paper-cue-legend"></span>' +
            '<label class="graph-review-filter" data-ui-anchor="graph-review.filter-unreviewed">' +
              '<input type="checkbox" id="graph-review-unreviewed-toggle"> 未レビューのみ強調' +
            '</label>' +
            '<span id="graph-review-unreviewed-count" class="graph-review-count"></span>' +
            '<button type="button" id="graph-review-next-unreviewed" class="admin-action-btn" data-ui-anchor="graph-review.next-unreviewed">次の未レビューへ</button>' +
            '<button type="button" id="graph-review-module-names-propose" class="admin-action-btn" hidden data-ui-anchor="graph-review.module-names-propose">名前の候補を作る</button>' +
            '<button type="button" id="graph-review-method-kinds-propose" class="admin-action-btn" hidden data-ui-anchor="graph-review.method-kinds-propose">手法の型を読み取る</button>' +
            '<button type="button" id="graph-review-method-catalog" class="admin-action-btn" hidden data-ui-anchor="graph-review.method-catalog">' + esc(METHOD_CATALOG_LABEL) + '</button>' +
            '<button type="button" id="graph-review-attack-propose" class="admin-action-btn" data-ui-anchor="graph-review.attack-propose">' + esc(ATTACK_PROPOSE_LABEL) + '</button>' +
            '<button type="button" id="graph-review-reset-layout" class="admin-action-btn" data-ui-anchor="graph-review.reset-layout">配置を元に戻す</button>' +
            '<span class="graph-review-layout-hint">ノードはドラッグで動かせます（位置はこの端末に保存されます）</span>' +
            // 知識の空間（knowledge_space_design.md §6）: いまの論文を中心に、種類をまたぐ近傍を開く。
            // 空間はこの画面の上に重なり、閉じるとこの画面に戻る。モジュールが無ければ出さない。
            (window.KnowledgeSpace
              ? '<button type="button" id="graph-review-knowledge-space" class="admin-action-btn" data-ui-anchor="graph-review.open-knowledge-space">知識の空間で見る</button>'
              : "") +
            // 論文の図解（paper_visual_explainer_design.md §21）: 図と読み上げ原稿の確認・作成の画面を上に開く。
            (window.VisualExplainer
              ? '<button type="button" id="graph-review-open-plates" class="admin-action-btn" data-ui-anchor="graph-review.open-plates">図解を見る</button>'
              : "") +
            '<button type="button" id="graph-review-close" class="admin-action-btn">閉じる</button>' +
          '</div>' +
        '</div>' +
        // 解析の縮退の事実（IK-0715）。操作要素ではない事実の 1 行なのでアンカーは付けない。
        '<div id="graph-review-degradation" class="graph-review-degradation" hidden ' +
          'style="font-size:12px;color:var(--color-text-secondary);padding:4px 12px;' +
          'border-bottom:1px solid var(--color-border-tertiary)"></div>' +
        '<div class="graph-review-body">' +
          '<div class="graph-review-graph-pane">' +
            '<div id="graph-review-paper-summary" class="graph-review-paper-summary" hidden></div>' +
            // 攻略の区画（attack_pattern_library_design.md §10）。要点の帯の下・既定は折りたたみ・
            // 理論モジュール図の有無に関わらず出す。中身は開いたときに取る（遅延取得）。
            '<details id="graph-review-attack" class="graph-review-attack">' +
              '<summary data-ui-anchor="graph-review.attack-section">' + esc(ATTACK_SECTION_TITLE) + "</summary>" +
              '<div id="graph-review-attack-body" class="graph-review-attack-body"></div>' +
            "</details>" +
            '<div id="graph-review-arch-samples" class="graph-review-arch-samples" hidden></div>' +
            '<div id="graph-review-network-wrap" class="graph-review-network-wrap">' +
              '<div id="graph-review-network" class="graph-review-network" tabindex="0"></div>' +
            "</div>" +
            '<div id="graph-review-arch-legend" class="graph-review-arch-legend" hidden></div>' +
            '<div id="graph-review-paper" class="graph-review-paper" hidden></div>' +
            '<div id="graph-review-graph-status" class="graph-review-status"></div>' +
          '</div>' +
          '<div class="graph-review-side">' +
            '<div id="graph-review-detail" class="graph-review-detail"></div>' +
            '<div class="graph-review-chat" data-ui-anchor="graph-review.chat">' +
              '<div class="graph-review-chat-tabs">' +
                '<button type="button" id="graph-review-chat-tab-graph" class="graph-review-chat-tab" data-ui-anchor="graph-review.graph-chat">グラフ全体とAI対話</button>' +
                '<button type="button" id="graph-review-chat-tab-node" class="graph-review-chat-tab">選択中のノードとAI対話</button>' +
              '</div>' +
              '<div id="graph-review-chat-log" class="graph-review-chat-log"></div>' +
              '<div id="graph-review-chat-newchat" class="graph-review-chat-newchat"></div>' +
              '<div id="graph-review-chat-annotations" class="graph-review-chat-annotations"></div>' +
              // 外部 AI 転送の常設事実文の担体（disclosure_axes_design.md, DA2）。
              '<div class="disclosure-note-slot" id="graph-review-disclosure-note"></div>' +
              '<div class="graph-review-chat-input-row">' +
                '<textarea id="graph-review-chat-input" rows="2" placeholder="このグラフについて質問（例: 裏付けが弱いのはどこですか）"></textarea>' +
                '<button type="button" id="graph-review-chat-send" class="admin-action-btn">送信</button>' +
                '<button type="button" id="graph-review-voice-btn" class="admin-action-btn graph-review-voice-btn" data-ui-anchor="graph-review.voice">🎤 音声</button>' +
              '</div>' +
              '<span id="graph-review-voice-status" class="graph-review-voice-status"></span>' +
              '<div id="graph-review-chat-status" class="graph-review-status"></div>' +
            '</div>' +
          '</div>' +
        '</div>' +
      '</div>';
    document.body.appendChild(modal);
    bindModalEvents(modal);
    return modal;
  }

  function bindModalEvents(modal) {
    // 外部 AI 転送の常設事実文（docs/features/disclosure_axes_design.md, DA2）: チャットの
    // 入力欄の直上に1行だけ置く。文言はサーバ（GET /api/disclosure）が正本で、取得
    // できないときは何も描かない（fail-soft）。同意ボタンは作らない（DA5）。
    if (window.DisclosureNote) {
      window.DisclosureNote.mount(
        modal.querySelector("#graph-review-disclosure-note"), "course_materials"
      );
    }
    modal.querySelector("#graph-review-close").addEventListener("click", close);
    var ksBtn = modal.querySelector("#graph-review-knowledge-space");
    if (ksBtn) ksBtn.addEventListener("click", openKnowledgeSpace);
    var platesBtn = modal.querySelector("#graph-review-open-plates");
    if (platesBtn) platesBtn.addEventListener("click", function () {
      if (state.documentId && window.VisualExplainer) window.VisualExplainer.open(state.documentId, state.title || "");
    });
    modal.addEventListener("click", function (e) {
      if (e.target === modal) close();
      // 式の項・論文の順の式チップの「共通の部品に結ぶ…」（IK-1277・描き直しに強い委譲）。
      var linkEl = e.target && e.target.closest ? e.target.closest("[data-graph-review-link-eq]") : null;
      if (linkEl && modal.contains(linkEl)) {
        e.preventDefault();
        openLinkDialog(linkEl.getAttribute("data-graph-review-link-eq"));
        return;
      }
      // 式チップの既定は「その式そのものの詳細」（IK-1411: 押すと結ぶ画面が開き、説明に届かなかった）。
      var eqEl = e.target && e.target.closest ? e.target.closest("[data-graph-review-eq-detail]") : null;
      if (eqEl && modal.contains(eqEl)) {
        e.preventDefault();
        openEquationDetail(eqEl.getAttribute("data-graph-review-eq-detail"));
      }
    });
    modal.addEventListener("keydown", function (e) {
      if (e.key !== "Enter" && e.key !== " ") return;
      var eqEl = e.target && e.target.getAttribute ? e.target : null;
      if (!eqEl || !eqEl.hasAttribute("data-graph-review-eq-detail")) return;
      e.preventDefault();
      openEquationDetail(eqEl.getAttribute("data-graph-review-eq-detail"));
    });
    modal.querySelector("#graph-review-reset-layout").addEventListener("click", resetNodePositions);
    modal.querySelector("#graph-review-module-names-propose").addEventListener("click", proposePartNames);
    modal.querySelector("#graph-review-method-kinds-propose").addEventListener("click", proposeMethodKinds);
    modal.querySelector("#graph-review-method-catalog").addEventListener("click", openMethodCatalog);
    modal.querySelector("#graph-review-attack-propose").addEventListener("click", proposeAttackReadings);
    modal.querySelector("#graph-review-attack").addEventListener("toggle", function () {
      state.attackOpen = !!this.open;
      if (this.open) loadAttackReadings(false);
    });
    modal.querySelector("#graph-review-unreviewed-toggle").addEventListener("change", function () {
      state.unreviewedOnly = !!this.checked;
      // 強調の切替は見ている範囲を変えない（ズーム・パンを保つ）。
      state.preserveViewOnce = true;
      renderNetwork();
    });
    modal.querySelectorAll("[data-graph-review-view]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        setView(this.getAttribute("data-graph-review-view"));
      });
    });
    modal.querySelector("#graph-review-next-unreviewed").addEventListener("click", gotoNextUnreviewed);
    modal.querySelector("#graph-review-chat-tab-graph").addEventListener("click", function () {
      switchChatMode("graph");
    });
    modal.querySelector("#graph-review-chat-tab-node").addEventListener("click", function () {
      if (state.selectedNodeId) switchChatMode("node");
    });
    modal.querySelector("#graph-review-chat-send").addEventListener("click", sendChat);
    modal.querySelector("#graph-review-voice-btn").addEventListener("click", toggleVoice);
    modal.querySelector("#graph-review-chat-input").addEventListener("keydown", function (e) {
      if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        sendChat();
      }
    });
  }

  function setStatus(elementId, message, kind) {
    var el = document.getElementById(elementId);
    if (!el) return;
    el.textContent = message || "";
    el.className = el.className.replace(/\bis-(info|error|success)\b/g, "").trim();
    if (message && kind) el.className += " is-" + kind;
  }

  // -------------------------------------------------------------------------
  // 起動・読み込み
  // -------------------------------------------------------------------------

  function open(documentId, title) {
    if (!deps.apiFetch || !gv()) {
      // 無言の no-op にしない（依存の読み込み漏れを教員に事実として伝える）。
      window.alert("グラフ描画モジュールを読み込めていないため、グラフレビューを開けません。ページを再読み込みしてください。");
      return;
    }
    state.documentId = documentId;
    state.nodePositions = loadNodePositions(documentId);
    state.title = title || "教材";
    state.graph = null;
    state.layer = "main";
    state.unreviewedOnly = false;
    state.selectedNodeId = "";
    state.chatMode = "graph";
    state.nodeSessions = {};
    state.graphSession = null;
    state.chatMessages = [];
    state.chatAnnotations = [];
    state.detailNotice = null;
    state.preserveViewOnce = false;
    state.focusNodeOnce = "";
    state.view = "graph";
    state.paperLayer = null;
    state.paperLayerError = null;
    state.moduleView = false;
    state.selectedModuleKey = "";
    state.selectedModuleFamily = "";
    state.paperHighlight = null;
    state.selectedEquationId = "";
    state.paperLocations = [];
    state.pendingOpenAt = null;
    state.theoryModules = null;
    state.theoryModulesError = null;
    state.layerChosenByUser = false;
    state.moduleAutoDecided = false;
    state.relatedModules = null;
    state.relatedModulesRequested = false;
    state.relatedModulesFailed = false;
    state.attack = null;
    state.attackError = "";
    state.attackRequested = false;
    state.attackOpen = false;
    state.attackBusy = false;
    state.attackForbidden = false;
    state.attackNotice = null;
    var modal = ensureModal();
    resetAttackSection();
    modal.hidden = false;
    stopVoice(); // 前回の音声セッションを持ち越さない
    document.getElementById("graph-review-title-text").textContent = state.title;
    document.getElementById("graph-review-graph-updated").textContent = "";
    renderDegradationBanner(null);
    document.getElementById("graph-review-unreviewed-toggle").checked = false;
    renderResetLayoutButton();
    setStatus("graph-review-graph-status", "グラフを読み込み中...", "info");
    renderViewToggle();
    renderPaperOutline();
    renderChatShell();
    loadGraph();
    // 論文層はグラフと並行して遅延取得する（設計書 §4.1）。失敗してもグラフ表示・
    // レビュー操作は止めない（PL8）。
    loadPaperLayer(documentId);
    // 理論モジュールも並行して遅延取得する（theory_module_layer_design.md §8.1）。
    // 届くまでは従来どおり主グラフを描く（ちらつきより正直さ。ポーリングしない）。
    loadTheoryModules(documentId);
  }

  // 外の画面（ライブラリ・論文の比較）から、教材・表示・項目を指定して開く公開口。
  // opts.view = "paper" なら論文の順で開く。opts.sectionId / opts.equationId は論文層が届いた後に
  // その章（式のチップ）を強調して送り、opts.nodeId はグラフが届いた後にそのノードを選ぶ。
  // 該当が無ければ黙って無視する（推測で別の場所へ飛ばない）。
  function openAt(documentId, title, opts) {
    open(documentId, title);
    var o = opts || {};
    state.pendingOpenAt = {
      view: o.view === "paper" ? "paper" : "",
      sectionId: String(o.sectionId || ""),
      equationId: String(o.equationId || ""),
      nodeId: String(o.nodeId || ""),
    };
    if (state.pendingOpenAt.view === "paper") {
      state.layerChosenByUser = true; // 構成図へ自動で切り替えない
      setView("paper");
    }
  }

  function applyPendingOpenAt() {
    var pending = state.pendingOpenAt;
    if (!pending) return;
    if (pending.nodeId && state.graph && nodeById(pending.nodeId)) {
      state.focusNodeOnce = pending.nodeId;
      selectNode(pending.nodeId);
      pending.nodeId = "";
    }
    if ((pending.sectionId || pending.equationId) && paperData()) {
      var sectionId = pending.sectionId;
      var equationIds = {};
      if (pending.equationId) {
        equationIds[pending.equationId] = true;
        var sections = (paperData().paper && paperData().paper.sections) || [];
        for (var i = 0; !sectionId && i < sections.length; i++) {
          (sections[i].equations || []).forEach(function (item) {
            if (item && String(item.equation_id) === pending.equationId) sectionId = String(sections[i].section_id || "");
          });
        }
      }
      if (sectionId) {
        state.paperHighlight = { sectionId: sectionId, equationIds: equationIds };
        if (state.view !== "paper") setView("paper");
        renderPaperOutline();
        var container = document.getElementById("graph-review-paper");
        var targets = container ? container.querySelectorAll("[data-graph-review-section-id]") : [];
        for (var j = 0; j < targets.length; j++) {
          if (targets[j].getAttribute("data-graph-review-section-id") !== sectionId) continue;
          if (targets[j].tagName === "DETAILS") targets[j].open = true;
          var delta = targets[j].getBoundingClientRect().top - container.getBoundingClientRect().top;
          container.scrollTop = container.scrollTop + delta - 8;
          break;
        }
      }
      pending.sectionId = "";
      pending.equationId = "";
    }
    if (!pending.nodeId && !pending.sectionId && !pending.equationId) state.pendingOpenAt = null;
  }

  // -------------------------------------------------------------------------
  // 共通の部品に結ぶ（IK-1277）: 式の形が違う「同じものの別の書き方」を教員が結ぶ画面の経路。
  // 書き込みは既存の同一性リンク API（作成 = 候補 / 確定）を呼ぶだけ。内部 ID は画面に出さない。
  // -------------------------------------------------------------------------

  var LINK_REASON_REQUIRED_TEXT = "結ぶ理由を 1 行書いてください（記録に残ります）。";
  var LINK_PICK_REQUIRED_TEXT = "結ぶ共通の部品を一覧から選んでください。";
  var LINK_NEW_NAME_REQUIRED_TEXT = "新しい部品の名前を書いてください（何を定める式かが分かる名前）。";

  // 式の表示（IK-1278 / 所見 5）: 印字番号があれば番号と式本文、無ければ式本文だけ（同じ式を二度出さない）。
  function linkEquationHtml(eq) {
    var label = String((eq && eq.label) || "");
    var latex = String((eq && eq.latex) || "");
    var printed = /^式\s*\(/.test(label);
    if (latex) return (printed ? richText(label) + " " : "") + richText("$" + latex + "$");
    return richText(withoutUnnumberedPrefix(label));
  }

  function linkEquationBody(equationId) {
    var data = paperData();
    var table = (data && data.equations && !Array.isArray(data.equations)) ? data.equations : {};
    var body = table[String(equationId)] || null;
    if (body) return { label: String(body.display_label || ""), latex: String(body.latex || "") };
    var modules = moduleList();
    for (var i = 0; i < modules.length; i++) {
      var list = (modules[i].member_equations || []).concat(modules[i].outputs || [], modules[i].inputs || []);
      for (var j = 0; j < list.length; j++) {
        if (list[j] && String(list[j].equation_id) === String(equationId)) {
          return { label: String(list[j].display_label || ""), latex: String(list[j].latex_snippet || "").replace(/^\$|\$…?$/g, "") };
        }
      }
    }
    return { label: "", latex: "" };
  }

  // -------------------------------------------------------------------------
  // 式そのものの詳細（IK-1411）: 論文の順の式チップを押した先。式の全体（LaTeX）・何を定めるか・
  // この式の説明（二層説明）・論文での場所（章 ID）・この式を使う手順と理論モジュール。
  // 共通の部品に結ぶのは、この詳細の中の操作。材料は論文層と理論モジュールの DTO だけ（新 API なし）。
  // -------------------------------------------------------------------------

  function paperEquationBody(equationId) {
    var data = paperData();
    var table = (data && data.equations && !Array.isArray(data.equations)) ? data.equations : {};
    return table[String(equationId || "")] || null;
  }

  function openEquationDetail(equationId) {
    if (!paperEquationBody(equationId)) return;
    state.selectedEquationId = String(equationId);
    renderDetail();
    markSelectedPaperChips();
  }

  function equationUsage(equationId) {
    var id = String(equationId || "");
    var body = paperEquationBody(id) || {};
    var out = { sectionIds: [], nodeIds: [], modules: [], symbols: [] };
    function addSection(sid) { if (sid && out.sectionIds.indexOf(sid) < 0) out.sectionIds.push(sid); }
    var data = paperData();
    var sections = (data && data.paper && data.paper.sections) || [];
    var home = String(body.section_id || "");
    addSection(home);
    sections.forEach(function (section) {
      (section.equations || []).forEach(function (item) {
        if (!item || String(item.equation_id || "") !== id) return;
        addSection(String(section.section_id || ""));
        paperSectionNodeIds(item.node_ids || []).forEach(function (nodeId) {
          if (out.nodeIds.indexOf(nodeId) < 0) out.nodeIds.push(nodeId);
        });
      });
    });
    moduleList().forEach(function (module) {
      if (!module) return;
      var hit = false;
      (module.member_equations || []).concat(module.outputs || [], module.inputs || []).forEach(function (item) {
        if (!item || String(item.equation_id || "") !== id) return;
        hit = true;
        (item.defined_symbols || []).forEach(function (sym) {
          var name = String(sym || "").trim();
          if (name && out.symbols.indexOf(name) < 0) out.symbols.push(name);
        });
      });
      if (hit && out.modules.indexOf(module) < 0) out.modules.push(module);
    });
    return out;
  }

  function renderEquationDetail(container) {
    var id = state.selectedEquationId;
    var body = paperEquationBody(id) || {};
    var usage = equationUsage(id);
    var titles = paperSectionTitles();
    var label = String(body.display_label || "");
    var printed = /^式\s*\(/.test(label);
    var html = '<div class="graph-review-detail-title">' + (printed ? richText(label) : "式") + "</div>";
    function block(title, inner) {
      if (!inner) return;
      html += '<div class="graph-review-paper-block"><div class="graph-review-paper-subtitle">' +
        esc(title) + "</div>" + inner + "</div>";
    }
    var latex = String(body.latex || "").trim();
    block("式の全体", '<div class="graph-review-paper-item-body graph-review-eq-full">' +
      (latex ? fullEquationHtml(latex) : richText(withoutUnnumberedPrefix(label))) + "</div>");
    if (usage.symbols.length) {
      block("何を定める式か", '<div class="graph-review-paper-item-body">定める記号: ' +
        usage.symbols.map(function (sym) { return richText("$" + sym + "$"); }).join("、") + "</div>");
    }
    block("この式の説明", itemExplanationHtml(body.explanation) || paperFactLine(EQUATION_NO_EXPLANATION_TEXT));
    if (usage.sectionIds.length) {
      block("論文での場所", '<div class="graph-review-paper-chips">' + usage.sectionIds.map(function (sid) {
        return '<button type="button" class="graph-review-paper-chip" data-graph-review-eq-section="' + esc(sid) + '">' +
          richText(titles[sid] || "（無題の章）") + "</button>";
      }).join("") + "</div>");
    }
    if (usage.nodeIds.length) block("この式を使う手順", paperNodeChips(usage.nodeIds));
    if (usage.modules.length) {
      block("この式を含む理論モジュール", "<ul>" + usage.modules.map(function (module) {
        var name = module.name && String(module.name.text || "").trim();
        return "<li>" + richText(name || String(module.label || "")) + "</li>";
      }).join("") + "</ul>");
    }
    block("共通の部品", linkButtonHtml(id));
    container.innerHTML = html;
    container.querySelectorAll("[data-graph-review-eq-section]").forEach(function (chip) {
      chip.addEventListener("click", function () {
        var eqIds = {};
        eqIds[id] = true;
        showPaperSection(this.getAttribute("data-graph-review-eq-section"), eqIds);
      });
    });
    container.querySelectorAll("[data-graph-review-node-id]").forEach(function (chip) {
      chip.addEventListener("click", function () {
        var nodeId = this.getAttribute("data-graph-review-node-id");
        state.focusNodeOnce = nodeId;
        selectNode(nodeId);
      });
    });
  }

  var EQUATION_NO_EXPLANATION_TEXT = "この式の説明はまだありません。";

  // 式の全体は $ で区切らず数式描画の共有の口（window.EGMath）へそのまま渡す（式の中に \raisebox{..}{$..$}
  // のような $ があっても区切りを取り違えない）。描けない式は EGMath が素の式 + 控えめな印に落とす。
  function fullEquationHtml(latex) {
    if (window.EGMath && typeof window.EGMath.renderToString === "function") {
      try {
        return window.EGMath.renderToString(latex, { displayMode: true, throwOnError: false, strict: "ignore", trust: false });
      } catch (e) { /* fall through */ }
    }
    return esc(latex);
  }

  function linkButtonHtml(equationId) {
    if (!equationId) return "";
    return '<button type="button" class="admin-action-btn graph-review-link-btn" data-graph-review-link-eq="' +
      esc(String(equationId)) + '" data-ui-anchor="graph-review.link-shared-part">共通の部品に結ぶ…</button>';
  }

  function openLinkDialog(equationId) {
    var eq = linkEquationBody(equationId);
    var dialog = document.getElementById("graph-review-link-dialog");
    if (!dialog) {
      dialog = document.createElement("div");
      dialog.id = "graph-review-link-dialog";
      dialog.className = "graph-review-link-dialog";
      dialog.setAttribute("data-ui-anchor", "graph-review.link-shared-part-dialog");
      document.body.appendChild(dialog);
    }
    var link = { equationId: String(equationId), entry: null, linkId: "", documentId: state.documentId };
    dialog.hidden = false;
    dialog.innerHTML =
      '<div class="graph-review-link-box" role="dialog" aria-label="共通の部品に結ぶ">' +
        '<div class="graph-review-detail-title">共通の部品に結ぶ</div>' +
        '<div class="graph-review-paper-note">式の形が違っても同じものなら、教員が結べます。既定は候補として記録し、確定は別に押します。</div>' +
        '<div class="graph-review-paper-subtitle">結ぼうとしている式</div>' +
        '<div class="graph-review-paper-item-body">' + linkEquationHtml(eq) + "</div>" +
        '<div class="graph-review-paper-subtitle">共通ライブラリを探す（名前・別名・式）</div>' +
        '<div class="graph-review-link-search"><input type="text" id="graph-review-link-q" placeholder="例: Horndeski / w_0 / FLRW">' +
          '<button type="button" class="admin-action-btn" id="graph-review-link-search-btn">探す</button></div>' +
        '<div id="graph-review-link-results"></div>' +
        '<details class="graph-review-paper-ops" data-ui-anchor="graph-review.link-shared-part-new">' +
          "<summary>該当する部品が無いとき: この式で新しい共通の部品の候補を起こす</summary>" +
          '<div class="graph-review-link-search"><input type="text" id="graph-review-link-new-name" placeholder="部品の名前（何を定める式か）">' +
          "</div>" +
          '<div class="graph-review-paper-note">候補として起こし、この式を結びます（理由は下の欄）。確定はナレッジライブラリで別に行います。</div>' +
          '<button type="button" class="admin-action-btn" id="graph-review-link-new-btn">候補を起こして結ぶ</button>' +
        "</details>" +
        '<div id="graph-review-link-compare"></div>' +
        '<div class="graph-review-paper-subtitle">結ぶ理由（必須・1 行）</div>' +
        '<input type="text" id="graph-review-link-reason" class="graph-review-link-reason">' +
        '<div class="graph-review-link-actions">' +
          '<button type="button" class="admin-action-btn" id="graph-review-link-submit" data-ui-anchor="graph-review.link-shared-part-submit">結ぶ（候補として記録）</button>' +
          '<button type="button" class="admin-action-btn" id="graph-review-link-confirm" data-ui-anchor="graph-review.link-shared-part-confirm" hidden>確定する</button>' +
          '<button type="button" class="admin-action-btn" id="graph-review-link-close">閉じる</button>' +
        "</div>" +
        '<div id="graph-review-link-status" class="graph-review-paper-note"></div>' +
      "</div>";
    function status(text) { dialog.querySelector("#graph-review-link-status").textContent = text || ""; }
    function renderCompare() {
      var el = dialog.querySelector("#graph-review-link-compare");
      if (!link.entry) { el.innerHTML = ""; return; }
      var form = linkEntryForm(link.entry);
      el.innerHTML = '<div class="graph-review-link-pair">' +
        '<div><div class="graph-review-paper-subtitle">共通の部品</div>' + richText(String(link.entry.name || "")) +
          (form ? "<div>" + richText(form) + "</div>" : "") + "</div>" +
        '<div><div class="graph-review-paper-subtitle">この論文の式</div>' + linkEquationHtml(eq) + "</div></div>";
    }
    function search() {
      var q = String(dialog.querySelector("#graph-review-link-q").value || "").trim();
      var out = dialog.querySelector("#graph-review-link-results");
      if (!q) { out.innerHTML = ""; return; }
      out.textContent = "探しています…";
      // 確定済みに加えて、人が作った候補（作業台の共有・教員の手作り = manual_curation）も探す（IK-1278）。
      // 機械が立てた候補・見送り済みは出さない。候補に結んでもリンクは候補のまま（部品の確定はライブラリ）。
      deps.apiFetch("/admin/library/entries?include_candidates=true&q=" + encodeURIComponent(q))
        .then(function (res) { if (!res.ok) throw new Error(); return res.json(); })
        .then(function (data) {
          var all = (data && data.entries) || [];
          var confirmed = all.filter(function (e) { return String(e.review_status || "confirmed") === "confirmed"; }).slice(0, 10);
          var candidates = all.filter(function (e) {
            return String(e.review_status || "") === "candidate" &&
              String(e.mapping_justification || "") === "manual_curation";
          }).slice(0, 10);
          var entries = confirmed.concat(candidates);
          if (!entries.length) {
            out.innerHTML = paperFactLine("該当する共通の部品（確定済み・人が作った候補）はありません。下の欄から、この式で新しい候補を起こせます。");
            return;
          }
          function group(title, list, offset) {
            if (!list.length) return "";
            return '<div class="graph-review-paper-subtitle">' + esc(title) + '</div><ul class="graph-review-link-list">' +
              list.map(function (entry, i) {
                var form = linkEntryForm(entry);
                return '<li><label><input type="radio" name="graph-review-link-pick" value="' + (offset + i) + '"> ' +
                  richText(String(entry.name || "")) + (form ? ' <span class="graph-review-paper-note">' + richText(form) + "</span>" : "") +
                  "</label></li>";
              }).join("") + "</ul>";
          }
          out.innerHTML = group("確定済みの共通の部品", confirmed, 0) +
            group("候補（未確定・人が作ったもの。結んだリンクも候補のまま）", candidates, confirmed.length);
          out.querySelectorAll("input[name='graph-review-link-pick']").forEach(function (radio) {
            radio.addEventListener("change", function () { link.entry = entries[parseInt(this.value, 10)] || null; renderCompare(); });
          });
        })
        .catch(function () { out.innerHTML = paperFactLine("共通ライブラリを読み込めませんでした。"); });
    }
    dialog.querySelector("#graph-review-link-search-btn").addEventListener("click", search);
    dialog.querySelector("#graph-review-link-q").addEventListener("keydown", function (e) { if (e.key === "Enter") search(); });
    dialog.querySelector("#graph-review-link-close").addEventListener("click", function () { dialog.hidden = true; });
    dialog.querySelector("#graph-review-link-new-btn").addEventListener("click", function () {
      var name = String(dialog.querySelector("#graph-review-link-new-name").value || "").trim();
      var reason = String(dialog.querySelector("#graph-review-link-reason").value || "").trim();
      if (!name) { status(LINK_NEW_NAME_REQUIRED_TEXT); return; }
      if (!reason) { status(LINK_REASON_REQUIRED_TEXT); return; }
      var btn = this;
      btn.disabled = true;
      // 既存 API の 2 段（論文の比較画面と同じ作法）: ①エントリを候補として作る ②この式を結ぶ。
      deps.apiFetch("/admin/library/entries", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          domain_key: "unassigned", entry_type: "equation", name: name, as_candidate: true,
          summary: reason, body: { matched_form_latex: eq.latex || "" },
          source_document_ids: [link.documentId]
        })
      }).then(function (res) {
        return res.json().then(function (body) { return { ok: res.ok, body: body }; }, function () { return { ok: res.ok, body: {} }; });
      }).then(function (r) {
        if (!r.ok || !(r.body && r.body.id)) { btn.disabled = false; status(linkErrorText(r.body)); return; }
        link.entry = r.body;
        renderCompare();
        dialog.querySelector("#graph-review-link-submit").click();
      }).catch(function () { btn.disabled = false; status("候補を起こせませんでした。"); });
    });
    dialog.querySelector("#graph-review-link-submit").addEventListener("click", function () {
      var reason = String(dialog.querySelector("#graph-review-link-reason").value || "").trim();
      if (!link.entry) { status(LINK_PICK_REQUIRED_TEXT); return; }
      if (!reason) { status(LINK_REASON_REQUIRED_TEXT); return; }
      var btn = this;
      btn.disabled = true;
      deps.apiFetch("/admin/deliberation/identity-links", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          instance_element_type: "equation", instance_element_id: link.equationId,
          document_id: link.documentId, shared_part_id: String(link.entry.id || ""), reason: reason
        })
      }).then(function (res) {
        return res.json().then(function (body) { return { ok: res.ok, body: body }; }, function () { return { ok: res.ok, body: {} }; });
      }).then(function (r) {
        if (!r.ok) { btn.disabled = false; status(linkErrorText(r.body)); return; }
        link.linkId = String((r.body && r.body.id) || "");
        var facts = ((r.body && r.body.facts) || []).filter(function (f) { return String(f || "").trim(); });
        var candidatePart = String(link.entry.review_status || "confirmed") !== "confirmed";
        status((facts.join(" ") || "候補として記録しました。") +
          (candidatePart ? " 結んだ部品はまだ候補です。部品と結び付きの確定はナレッジライブラリで行います。" : ""));
        var confirmBtn = dialog.querySelector("#graph-review-link-confirm");
        // 部品そのものが候補のときは、リンクの確定もライブラリで部品と一緒に判断する（ここでは出さない）。
        confirmBtn.hidden = !(link.linkId && r.body && r.body.status === "candidate" &&
          String(link.entry.review_status || "confirmed") === "confirmed");
        reloadSharedParts();
      }).catch(function () { btn.disabled = false; status("記録できませんでした。"); });
    });
    dialog.querySelector("#graph-review-link-confirm").addEventListener("click", function () {
      if (!link.linkId || !link.entry) return;
      var question = "この論文の式「" + plainLabel(eq.label) + "」と共通の部品『" + plainLabel(link.entry.name) +
        "』を同じものとして確定します。学生の画面にも共通部品として出ることがあります。よろしいですか？";
      if (!window.confirm(question)) return;
      var btn = this;
      btn.disabled = true;
      deps.apiFetch("/admin/deliberation/identity-links/" + encodeURIComponent(link.linkId) + "/confirm", { method: "POST" })
        .then(function (res) {
          return res.json().then(function (body) { return { ok: res.ok, body: body }; }, function () { return { ok: res.ok, body: {} }; });
        }).then(function (r) {
          if (!r.ok) { btn.disabled = false; status(linkErrorText(r.body)); return; }
          btn.hidden = true;
          status("確定しました。");
          reloadSharedParts();
        }).catch(function () { btn.disabled = false; status("確定できませんでした。"); });
    });
  }

  function linkEntryForm(entry) {
    var body = (entry && entry.body) || {};
    var latex = String(body.matched_form_latex || "").trim();
    if (latex) return latex.indexOf("$") >= 0 ? latex : "$" + latex + "$";
    return String((entry && entry.summary) || "").trim().slice(0, 80);
  }

  function linkErrorText(body) {
    var detail = body && body.detail;
    if (typeof detail === "string" && /[\u3040-\u30ff\u3400-\u9fff]/.test(detail)) return detail;
    return "結べませんでした（この式か共通の部品を確かめてください）。";
  }

  function plainLabel(text) {
    return String(text || "").replace(/\$/g, "").replace(/\s+/g, " ").trim();
  }

  // 結んだ後は論文層（shared_parts）を読み直し、詳細の「共通ライブラリ」区画に反映する。
  function reloadSharedParts() {
    if (state.documentId) loadPaperLayer(state.documentId);
  }

  // 知識の空間（knowledge_space_design.md §6）へ。グラフレビューは閉じず、空間をこの上に重ねる。
  function openKnowledgeSpace() {
    if (!window.KnowledgeSpace || !state.documentId) return;
    window.KnowledgeSpace.open({
      node: "paper:" + state.documentId,
      title: state.title,
      returnTo: { kind: "graph_review", document_id: state.documentId }
    });
  }

  function close() {
    var modal = document.getElementById("graph-review-modal");
    if (modal) modal.hidden = true;
    // 画面を閉じたらマイクを必ず解放する（見えない場所で録音を続けない）。
    stopVoice();
    if (state.network) {
      try { state.network.destroy(); } catch (e) { /* noop */ }
      state.network = null;
    }
  }

  function loadGraph(keepSelection) {
    var documentId = state.documentId;
    state.loading = true;
    deps.apiFetch("/admin/documents/" + encodeURIComponent(documentId) + "/component-graph")
      .then(function (res) {
        if (!res.ok) throw new Error("グラフの読み込みに失敗しました");
        return res.json();
      })
      .then(function (graph) {
        if (state.documentId !== documentId) return; // 別教材へ切替済みの遅延応答は破棄
        state.graph = graph || {};
        if (!keepSelection) state.selectedNodeId = "";
        setStatus("graph-review-graph-status", "", "");
        updateEmptyGraphStatus();
        // レビュー確定後の再読み込みでは、見ている範囲（ズーム・パン）を保つ。
        if (keepSelection) state.preserveViewOnce = true;
        // 理論モジュールが先に届いていれば、ここで初期表示を決める（O-3 (b)）。
        maybeStartWithModuleView();
        render();
        applyPendingOpenAt();
      })
      .catch(function (err) {
        setStatus("graph-review-graph-status", (err && err.message) || "グラフの読み込みに失敗しました", "error");
      })
      .finally(function () {
        state.loading = false;
      });
  }

  // 論文層（読み時射影・LLM 0回）。グラフとは別エンドポイントで、取得の成否は
  // グラフ表示・承認操作に影響させない（PL8 / 設計書 §4.1）。
  function loadPaperLayer(documentId) {
    deps.apiFetch("/admin/documents/" + encodeURIComponent(documentId) + "/paper-layer")
      .then(function (res) {
        if (!res.ok) throw new Error(PAPER_ERROR_TEXT);
        return res.json();
      })
      .then(function (data) {
        if (state.documentId !== documentId) return; // 別教材へ切替済みの遅延応答は破棄
        state.paperLayer = data || {};
        state.paperLayerError = null;
        // 論文層はグラフより後に届く。キャンバスの離散マークはこの時点で初めて
        // 決まるので描き直す（見ている範囲は動かさない）。
        if (state.view === "graph" && state.network) {
          state.preserveViewOnce = true;
          renderNetwork();
        }
        renderPaperCueLegend();
        renderPaperOutline();
        renderDetail();
        applyPendingOpenAt();
      })
      .catch(function () {
        if (state.documentId !== documentId) return;
        state.paperLayer = null;
        state.paperLayerError = PAPER_ERROR_TEXT;
        renderPaperCueLegend();
        renderPaperOutline();
        renderDetail();
      });
  }

  // 理論モジュール（読み時導出・LLM 0回。theory_module_layer_design.md §8.1）。
  // 取得の成否はグラフ表示・承認操作に影響させない。失敗時は (b-読) の目印を
  // 適用せず従来どおり全部描く（fail-to-current）。
  function loadTheoryModules(documentId) {
    deps.apiFetch("/admin/documents/" + encodeURIComponent(documentId) + "/theory-modules")
      .then(function (res) {
        if (!res.ok) throw new Error(MODULE_ERROR_TEXT);
        return res.json();
      })
      .then(function (data) {
        if (state.documentId !== documentId) return; // 別教材へ切替済みの遅延応答は破棄
        state.theoryModules = data || {};
        state.theoryModulesError = null;
        afterTheoryModulesArrived();
      })
      .catch(function () {
        if (state.documentId !== documentId) return;
        state.theoryModules = null;
        state.theoryModulesError = MODULE_ERROR_TEXT;
        afterTheoryModulesArrived();
      });
  }

  var EMPTY_GRAPH_TEXT = "この教材には表示できる理論操作グラフがありません。教材一覧で解析状況を確認してください。解析が完了していてもグラフが生成されない場合があります。完了済みの場合は、教材行の「⋯」→「検出要素」で解析結果を確認してください。";
  var EMPTY_GRAPH_WITH_MODULES_TEXT = "この教材には理論操作グラフのノードがありませんが、式の導出から理論モジュールの構成図は描けます。";

  // 理論操作グラフのノードが 0 のときの事実文（S2-F9 / IK-1249）。理論モジュールが導出できれば
  // 構成図へ進めることを言う（「グラフがありません」で止めない）。
  function updateEmptyGraphStatus() {
    if (!state.graph || graphNodes().length) return;
    if (moduleMapAvailable()) {
      setStatus("graph-review-graph-status", EMPTY_GRAPH_WITH_MODULES_TEXT, "info");
    } else if (state.theoryModules || state.theoryModulesError) {
      setStatus("graph-review-graph-status", EMPTY_GRAPH_TEXT, "info");
    }
  }

  function afterTheoryModulesArrived() {
    if (!state.graph) return; // グラフ到着時（loadGraph）に初期表示を決める
    updateEmptyGraphStatus();
    var switched = maybeStartWithModuleView();
    // 目印（claim_sequence_node_ids）はこの時点で初めて決まるので描き直す。
    // 自動で切り替えないときは見ている範囲を動かさない。
    if (!switched) state.preserveViewOnce = true;
    renderLayerToolbar();
    renderUnreviewedCount();
    renderNetwork();
    renderPaperCueLegend();
    renderDetail();
    if (switched) renderChatShell();
  }

  // 初期表示（O-3 (b)）: モジュールが導出できる教材だけモジュール図から始める。
  // 導出できない・取得に失敗した・教員が先に層を選んだ場合は従来どおり（主グラフ）。
  // グラフと理論モジュールの両方が届いた時点で、開くたびに一度だけ判定する。
  function maybeStartWithModuleView() {
    if (state.moduleAutoDecided || state.layerChosenByUser) return false;
    if (!state.graph) return false;
    if (!state.theoryModules && !state.theoryModulesError) return false; // まだ届いていない
    state.moduleAutoDecided = true;
    if (state.selectedNodeId) return false; // 教員がもうノードを見ている — 画面を奪わない
    if (!moduleMapAvailable()) return false;
    // 単層グラフ（主グラフだけ）でも、renderLayerToolbar が戻り先の「主グラフ」ボタンを出すので
    // モジュール図から始めてよい（theory_architecture_diagram_design.md §10: 式の詳細層を持たない
    // 教材では入口が無く、導出できているモジュール図に届かなかった）。
    state.moduleView = true;
    state.selectedNodeId = "";
    state.selectedModuleKey = "";
    return true;
  }

  // -------------------------------------------------------------------------
  // 描画
  // -------------------------------------------------------------------------

  function render() {
    renderGraphUpdatedAt();
    renderDegradationBanner(state.graph);
    renderViewToggle();
    renderLayerToolbar();
    renderUnreviewedCount();
    renderNetwork();
    renderPaperCueLegend();
    renderPaperOutline();
    renderDetail();
    renderChatShell();
  }

  // 左ペインの表示切替（グラフ / 論文の順）。network インスタンスは破棄せず、
  // 包みの hidden だけを切り替える。
  function setView(view) {
    var next = view === "paper" ? "paper" : "graph";
    if (next === state.view) return;
    state.view = next;
    renderViewToggle();
    renderPaperOutline();
    // 構成図の凡例は図を見ているときだけ（「論文の順」の上に残さない）。
    if (next !== "graph") { renderArchLegend(false); renderPaperSummary(false); }
    renderNamesButton();
    if (next === "graph") {
      // vis は非表示コンテナでの初期化・描画を苦手とするため、戻した時点で描き直す。
      renderNetwork();
      if (state.network) {
        try { state.network.redraw(); } catch (e) { /* noop */ }
      }
    }
    renderPaperCueLegend();
  }

  function renderViewToggle() {
    var modal = document.getElementById("graph-review-modal");
    if (!modal) return;
    modal.querySelectorAll("[data-graph-review-view]").forEach(function (btn) {
      var active = btn.getAttribute("data-graph-review-view") === state.view;
      btn.className = "graph-review-view-btn" + (active ? " is-active" : "");
    });
    var wrap = document.getElementById("graph-review-network-wrap");
    if (wrap) wrap.hidden = state.view !== "graph";
  }

  // グラフの鮮度の事実文。裏付け・要確認の情報は graph_json に解析時点で焼き込まれる
  // ため、解析処理の修正・承認後の状況は再解析まで反映されない — いつのグラフを
  // 見ているかを教員に隠さない（GR6 と同じ「正直な提示」の流儀）。
  function renderGraphUpdatedAt() {
    var el = document.getElementById("graph-review-graph-updated");
    if (!el) return;
    var updatedAt = String((state.graph && state.graph.graph_updated_at) || "");
    // 同じ工程の重複からの線を畳んだ事実文（IK-1207。文はサーバの正本をそのまま出す・数なし）。
    var foldFact = String((state.graph && state.graph.edge_folding_fact) || "");
    el.textContent = (updatedAt ? "（" + updatedAt.slice(0, 10) + " の解析結果を表示しています）" : "") +
      (foldFact ? " " + foldFact : "");
  }

  // 解析の縮退（IK-0715）。採用 run で AI の応答が得られず決定論の代替・空の成果に
  // 落ちた段があるときだけ 1 行出す。判定と事実文はサーバ（core/analysis_degradation.py）の
  // 1 投影が持ち、ここは status を見て文をそのまま並べるだけ（件数は出さない）。
  // 前置き文の正本は analysis_degradation.BANNER_PREFIX（逐語ミラー）。
  var DEGRADATION_BANNER_PREFIX = "この解析の一部は AI の応答が得られず決定論の代替で作られています：";

  function renderDegradationBanner(graph) {
    var el = document.getElementById("graph-review-degradation");
    if (!el) return;
    var deg = graph && graph.analysis_degradation;
    var facts = deg && deg.status === "degraded" && Array.isArray(deg.facts) ? deg.facts : [];
    if (!facts.length) {
      el.textContent = "";
      el.hidden = true;
      return;
    }
    el.textContent = DEGRADATION_BANNER_PREFIX + facts.join("");
    el.hidden = false;
  }

  // 単層グラフ（式の詳細層が無い教材）でモジュール図から戻るためのボタンの表示名。
  var SINGLE_LAYER_MAIN_LABEL = "主グラフ";

  function renderLayerToolbar() {
    var container = document.getElementById("graph-review-layer-toolbar");
    if (!container || !state.graph) return;
    // layerOptions は単層グラフ（main のみ）では空配列を返す = トグル不要。
    var options = gv().layerOptions(graphNodes());
    // 単層グラフでもモジュール図が描けるなら、戻り先の「主グラフ」と並べてトグルを出す
    // （件数は付けない。層が 1 つしか無いので数える意味が無い）。
    if (!options.length && moduleMapAvailable()) {
      options = [{ value: "main", label: SINGLE_LAYER_MAIN_LABEL, count: null }];
    }
    container.innerHTML = options.map(function (opt) {
      var active = !state.moduleView && opt.value === state.layer ? " is-active" : "";
      return '<button type="button" class="graph-review-layer-btn' + active + '" data-graph-review-layer="' +
        esc(opt.value) + '">' + esc(opt.label) +
        (opt.count == null ? "" : ' <span class="graph-review-layer-count">' + esc(String(opt.count)) + "</span>") +
        "</button>";
    }).join("") + moduleLayerButtonHtml(options);
    var moduleBtn = container.querySelector("[data-graph-review-module-view]");
    if (moduleBtn) moduleBtn.addEventListener("click", enterModuleView);
    container.querySelectorAll("[data-graph-review-layer]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var layer = this.getAttribute("data-graph-review-layer");
        state.layerChosenByUser = true;
        if (layer === state.layer && !state.moduleView) return;
        state.moduleView = false;
        state.selectedModuleKey = "";
        state.layer = layer;
        state.selectedNodeId = "";
        renderLayerToolbar();
        renderUnreviewedCount();
        renderNetwork();
        renderPaperCueLegend();
        renderDetail();
        // 選択が外れたのでノード対話タブは維持しない（送信時のエラーを防ぐ）。
        switchChatMode("graph");
      });
    });
  }

  // キャンバスの離散マークの凡例（設計書 §5.3）。マークの付いたノードが1つも無い
  // ときは出さない（説明だけが残らないように）。件数は書かない（PL4）。
  function renderPaperCueLegend() {
    var el = document.getElementById("graph-review-paper-cue-legend");
    if (!el) return;
    if (state.view !== "graph" || !state.graph || !paperData() || state.moduleView) { el.textContent = ""; return; }
    var view = visibleGraphView();
    var nodes = view.nodes || [];
    var marked = false;
    for (var i = 0; i < nodes.length; i++) {
      if (paperNodeHasElements(gv().nodeId(nodes[i]))) { marked = true; break; }
    }
    el.textContent = marked ? PAPER_CUE_LEGEND_TEXT : "";
  }

  function renderUnreviewedCount() {
    var el = document.getElementById("graph-review-unreviewed-count");
    if (!el) return;
    if (!state.graph || !graphNodes().length || state.moduleView) { el.textContent = ""; return; }
    el.textContent = "未レビュー " + unreviewedNodesInView().length + " 件";
  }

  function renderNetwork() {
    var container = document.getElementById("graph-review-network");
    if (!container || !state.graph) return;
    renderArchLegend(false); // 構成図を描けたときだけ renderModuleArchitecture が出す
    renderNamesButton();
    renderPaperSummary(false);
    // 論文の順で見ている間は vis を組まない（非表示コンテナでのレイアウトを避ける）。
    // 戻したときに setView が描き直す。
    if (state.view === "paper") return;
    // 破棄前に現在の視点を控える（preserveViewOnce のときだけ新 network へ引き継ぐ）。
    var savedPosition = null;
    var savedScale = null;
    if (state.network) {
      try {
        savedPosition = state.network.getViewPosition();
        savedScale = state.network.getScale();
      } catch (e) { savedPosition = null; savedScale = null; }
      try { state.network.destroy(); } catch (e) { /* noop */ }
      state.network = null;
    }
    state.archView = null;
    if (!graphNodes().length && !state.moduleView) {
      // ノード0件の事実文は loadGraph が出しているので、ここではステータスを触らない。
      container.innerHTML = "";
      return;
    }
    if (!window.vis || !window.vis.Network) {
      container.innerHTML = "";
      setStatus(
        "graph-review-graph-status",
        "グラフ描画ライブラリを読み込めていません。ページを再読み込みしてください。",
        "error"
      );
      return;
    }
    // 理論モジュール図（theory_module_layer_design.md §8.1）。描画は同じ graphView の
    // 関数へ合成ノードを渡すだけ（GR8: 新しい描画経路を作らない）。
    if (state.moduleView) {
      renderModuleNetwork(container, savedPosition, savedScale);
      return;
    }
    var view = visibleGraphView();
    var nodes = view.nodes || [];
    if (!nodes.length && view.claimSequenceHidden) {
      // (b-読) の目印を外したら式の詳細層に何も残らない = 式の導出が再現されていない。
      // 空のキャンバスを出さず、主張の並びの受け皿（論文の順）を事実文で示す。
      container.innerHTML = canvasFactHtml([MODULE_CLAIM_SEQUENCE_EMPTY_TEXT]);
      return;
    }
    container.innerHTML = ""; // 直前の事実文を残さない
    var displayEdges = gv().displayEdges(view.edges || []);
    var positions = withSavedPositions(gv().layoutPositions(nodes, displayEdges), nodes);
    var g = gv();

    var nodeSpecs = nodes.map(function (node, index) {
      var spec = g.visNodeSpec(node, index, positions, {});
      // 未レビューのみ強調: 承認/却下済みノードを薄く残す（構造の文脈を消さない）。
      if (state.unreviewedOnly && !isUnreviewedNode(node)) {
        spec.opacity = 0.22;
      }
      if (g.nodeId(node) === state.selectedNodeId) {
        spec.borderWidth = Math.max(spec.borderWidth || 2, 4);
      }
      // 論文要素あり（設計書 §5.3）。既存の ★ / ①（visNodeSpec）と同じくラベルへ
      // 1文字足すだけの離散マークで、件数は出さない（PL4）。tooltip には種別だけを
      // 並べる（式・引用・図表…）。
      var cueKinds = paperNodeElementKinds(g.nodeId(node));
      if (cueKinds.length) {
        spec.label = String(spec.label || "") + " " + PAPER_CUE_GLYPH;
        spec.title = String(spec.title || "") + "\n論文要素: " + cueKinds.join(" / ");
      }
      return spec;
    });
    var edgeSpecs = displayEdges.map(function (edge, index) {
      return g.visEdgeSpec(edge, index, {});
    }).filter(function (edge) { return edge.from && edge.to; });

    var byId = {};
    nodes.forEach(function (node) {
      var id = g.nodeId(node);
      if (id) byId[id] = node;
    });

    var network = new window.vis.Network(container, {
      nodes: new window.vis.DataSet(nodeSpecs),
      edges: new window.vis.DataSet(edgeSpecs),
    }, g.networkOptions());
    state.network = network;
    var keepView = !!(state.preserveViewOnce && savedPosition && typeof savedScale === "number");
    state.preserveViewOnce = false; // フラグは一度きり
    var focusOnce = state.focusNodeOnce && byId[state.focusNodeOnce] ? state.focusNodeOnce : "";
    state.focusNodeOnce = "";
    network.once("afterDrawing", function () {
      if (focusOnce) {
        // 「論文の順」で選んだノードへ、グラフへ戻ったときに視点を合わせる（§5.3 双方向）。
        try {
          network.focus(focusOnce, { scale: 1.0, animation: false });
          return;
        } catch (e) { /* 失敗時は下の keepView / fit へ落とす */ }
      }
      if (keepView) {
        try {
          network.moveTo({ position: savedPosition, scale: savedScale, animation: false });
          return;
        } catch (e) { /* 失敗時は fit へ落とす */ }
      }
      network.fit({ animation: false });
    });
    // 教員が動かした位置を覚える（層の切替・承認後の再読み込みで元に戻さない）。
    network.on("dragEnd", function (params) {
      rememberDraggedNodes(network, (params && params.nodes) || []);
    });
    network.on("click", function (params) {
      if (params.nodes && params.nodes.length && byId[params.nodes[0]]) {
        selectNode(params.nodes[0]);
        return;
      }
      state.selectedNodeId = "";
      renderDetail();
      if (state.chatMode === "node") {
        // 選択が外れたのでノード対話タブは維持しない。
        switchChatMode("graph");
      } else {
        renderChatShell();
      }
    });
    if (state.selectedNodeId && byId[state.selectedNodeId]) {
      try { network.selectNodes([state.selectedNodeId]); } catch (e) { /* noop */ }
    }
  }

  function selectNode(nodeId) {
    state.selectedEquationId = "";
    if (state.moduleView) {
      // モジュール図を見ている間に「論文の順」のノードチップが押された。モジュール図は
      // 理論操作グラフのノードを持たないので、そのノードの層へ切り替えてから選ぶ。
      var target = nodeById(nodeId);
      var targetLayer = String((target && target.graph_layer) || "main").toLowerCase();
      state.moduleView = false;
      state.selectedModuleKey = "";
      state.layerChosenByUser = true;
      state.layer = targetLayer === "main" ? "main" : (targetLayer === "equation_detail" ? "equation_detail" : "all");
      state.selectedNodeId = nodeId;
      renderLayerToolbar();
      renderUnreviewedCount();
      renderNetwork();
      renderPaperCueLegend();
    }
    state.selectedNodeId = nodeId;
    renderDetail();
    markSelectedPaperChips(); // 論文の順で見ているときの選択強調（描き直さず class のみ）
    if (state.chatMode === "node") {
      // ノードを移ったら対話文脈も移す（セッションはノード単位）。
      switchChatMode("node");
    } else {
      renderChatShell();
    }
  }

  function gotoNextUnreviewed() {
    if (state.moduleView) {
      setStatus("graph-review-graph-status",
        "理論モジュールの表示にはレビュー対象のノードがありません。層を「主グラフ」か「式の詳細」に切り替えてください。",
        "info");
      return;
    }
    var pending = unreviewedNodesInView();
    if (!pending.length) {
      setStatus("graph-review-graph-status", "この層に未レビューのノードはありません。", "info");
      return;
    }
    var g = gv();
    var ids = pending.map(function (node) { return g.nodeId(node); }).filter(Boolean);
    var index = ids.indexOf(state.selectedNodeId);
    var nextId = ids[(index + 1) % ids.length];
    selectNode(nextId);
    if (state.network) {
      try {
        state.network.selectNodes([nextId]);
        state.network.focus(nextId, { scale: 1.0, animation: { duration: 300, easingFunction: "easeInOutQuad" } });
      } catch (e) { /* noop */ }
    }
  }

  // -------------------------------------------------------------------------
  // 論文層（graph_paper_layer_design.md §3/§4.1）
  //
  // フレーム（理論操作グラフ）を触らず、論文側の骨格（章・式・図表・claim）と
  // 各ノードの「論文での対応」を読み時射影で表示する。表示するのは display_label /
  // title / text だけで、内部 ID（eq_op_0001 等）は描かない（PL7）。件数・
  // confidence は出さない（PL4）。
  // -------------------------------------------------------------------------

  function paperData() {
    return state.paperLayer || null;
  }

  function paperFactLine(text) {
    return '<div class="graph-review-paper-fact">' + richText(text) + "</div>";
  }

  function paperFactLines(facts, fallback) {
    var list = (facts || []).filter(function (fact) { return String(fact || "").trim(); });
    if (!list.length) return fallback ? paperFactLine(fallback) : "";
    return list.map(function (fact) { return paperFactLine(String(fact)); }).join("");
  }

  // 論文層 DTO のノード面（main は member を合算済みでサーバから来る）。
  function paperNodeEntry(nodeId) {
    var data = paperData();
    var nodes = (data && data.nodes) || null;
    if (!nodes || !nodeId) return null;
    return nodes[nodeId] || null;
  }

  // このノードに結び付いている論文要素の**種別**（設計書 §5.3 / PL4: 件数は出さない）。
  // 空配列 = 論文層に対応が無い（マークを出さない）。
  // ノードの式。本体（LaTeX・章・説明）はトップの equations 表に式ごとに 1 回だけあり、
  // ノードは {equation_id, role} の参照を持つ（IK-1252）。旧形（ノード内に本体）も読む。
  function paperEntryEquations(entry) {
    var data = paperData();
    var table = (data && data.equations && typeof data.equations === "object" && !Array.isArray(data.equations))
      ? data.equations : {};
    return ((entry && entry.equations) || []).map(function (ref) {
      var body = ref && table[String(ref.equation_id || "")];
      if (!body) return ref;
      var merged = {};
      Object.keys(body).forEach(function (key) { merged[key] = body[key]; });
      Object.keys(ref).forEach(function (key) { merged[key] = ref[key]; });
      return merged;
    }).filter(Boolean);
  }

  function paperNodeElementKinds(nodeId) {
    var entry = paperNodeEntry(nodeId);
    if (!entry) return [];
    var kinds = [];
    var seen = {};
    for (var i = 0; i < PAPER_CUE_KIND_LABELS.length; i++) {
      var kind = PAPER_CUE_KIND_LABELS[i];
      var list = entry[kind.key];
      if (!list || !list.length) continue;
      if (seen[kind.label]) continue;
      seen[kind.label] = true;
      kinds.push(kind.label);
    }
    return kinds;
  }

  function paperNodeHasElements(nodeId) {
    return paperNodeElementKinds(nodeId).length > 0;
  }

  // 章タイトルの索引（evidence / 式の所在表示に使う。DTO は section_id しか持たない）。
  // 章の表示名（章 ID → 見出し）。同じ見出しの章が複数あるときは、親の章の見出し（無ければ何番目の
  // 同名の章か）を添えて見分けられるようにする（IK-1413: 「Transition amplitudes」が 2 つあり、
  // 該当箇所の行き先が分からなかった）。章の同定は常に章 ID で行い、見出しの文字列で引かない。
  function paperSectionTitles() {
    var data = paperData();
    var sections = (data && data.paper && data.paper.sections) || [];
    var raw = {};
    var count = {};
    var seen = {};
    var index = {};
    sections.forEach(function (section) {
      var sid = String((section && section.section_id) || "");
      if (!sid) return;
      var title = String(section.title || "").trim();
      raw[sid] = title;
      if (title) count[title] = (count[title] || 0) + 1;
    });
    sections.forEach(function (section) {
      var sid = String((section && section.section_id) || "");
      if (!sid) return;
      var title = raw[sid];
      if (!title || count[title] < 2) { index[sid] = title; return; }
      seen[title] = (seen[title] || 0) + 1;
      var parentTitle = raw[String(section.parent_section_id || "")] || "";
      index[sid] = parentTitle && parentTitle !== title
        ? title + "（" + parentTitle + " の中）"
        : title + "（同名の章の " + seen[title] + " つ目）";
    });
    return index;
  }

  function paperSectionDisplayTitle(sectionId) {
    return String(paperSectionTitles()[String(sectionId || "")] || "");
  }

  function paperPageLabel(start, end) {
    var from = start == null || start === "" ? "" : String(start);
    var to = end == null || end === "" ? "" : String(end);
    if (from && to && from !== to) return "p." + from + "–" + to;
    if (from) return "p." + from;
    if (to) return "p." + to;
    return "";
  }

  // 「章タイトル ・ p.4」。どちらも無ければ空文字（推測しない — PL3）。
  function paperSourceLabel(sectionId, page, titles) {
    var parts = [];
    var title = titles ? String(titles[String(sectionId || "")] || "") : "";
    if (title) parts.push(title);
    var pageLabel = paperPageLabel(page, null);
    if (pageLabel) parts.push(pageLabel);
    return parts.join(" ・ ");
  }

  // ノードチップの表示名。グラフ側の見出し（stage ラベル / 式の見出し）を優先し、
  // 取れないときだけ DTO の label を使う。どちらも無ければ内部 ID は出さない（PL7）。
  function paperNodeLabel(nodeId) {
    var view = gv();
    var node = state.graph ? nodeById(nodeId) : null;
    // 式の詳細ノードはサーバが日本語の工程名 + 式の呼び名で組んだ display_label を持つ
    // （IK-1245。数式は $…$ のまま richText で描く）。
    if (node && node.operation_label && String(node.display_label || "").trim()) {
      return String(node.display_label);
    }
    if (node && view && view.detailHeading) {
      var heading = String(view.detailHeading(node, nodeId) || "");
      if (heading && heading !== nodeId) return heading;
    }
    var entry = paperNodeEntry(nodeId);
    var label = entry ? String(entry.label || "") : "";
    if (label && label !== nodeId) return label;
    return "（表示名なし）";
  }

  // 同じ見出しのノード（同じ式の操作が複数の導出の連なりに現れる）は 1 チップに畳む（IK-1412:
  // 章のチップが同じ並びで 4 回くり返された）。チップは先頭のノードを開き、畳んだノードは
  // data-graph-review-node-ids に持って選択強調に使う。
  function paperNodeChipGroups(nodeIds) {
    var groups = [];
    var byLabel = {};
    (nodeIds || []).forEach(function (id) {
      var nodeId = String(id || "").trim();
      if (!nodeId) return;
      var label = paperNodeLabel(nodeId);
      if (byLabel[label]) {
        if (byLabel[label].ids.indexOf(nodeId) < 0) byLabel[label].ids.push(nodeId);
        return;
      }
      byLabel[label] = { label: label, ids: [nodeId] };
      groups.push(byLabel[label]);
    });
    return groups;
  }

  function paperNodeChips(nodeIds) {
    var groups = paperNodeChipGroups(nodeIds);
    if (!groups.length) return "";
    return '<div class="graph-review-paper-chips">' + groups.map(function (group) {
      var selected = group.ids.indexOf(state.selectedNodeId) >= 0 ? " is-selected" : "";
      return '<button type="button" class="graph-review-paper-chip' + selected +
        '" data-graph-review-node-id="' + esc(group.ids[0]) + '" data-graph-review-node-ids="' +
        esc(group.ids.join(" ")) + '">' + richText(group.label) + "</button>";
    }).join("") + "</div>";
  }

  // 表示時だけ「番号なし: 」を落とす（中身が続くときだけ。論文層の DTO は変えない）。
  function withoutUnnumberedPrefix(label) {
    var prefix = "番号なし: ";
    if (label.indexOf(prefix) === 0 && label.slice(prefix.length).trim()) return label.slice(prefix.length).trim();
    return label;
  }

  function paperStaticChips(items) {
    var list = (items || []).filter(function (item) {
      return item && String(item.display_label || "").trim();
    });
    if (!list.length) return "";
    return '<div class="graph-review-paper-chips">' + list.map(function (item) {
      var located = item.equation_id && state.paperHighlight && state.paperHighlight.equationIds &&
        state.paperHighlight.equationIds[String(item.equation_id)] ? " is-located" : "";
      var shared = item.equation_id && sharedPartsOf(item.equation_id).some(function (part) {
        return part && part.status === "confirmed";
      });
      var selectedEq = item.equation_id && String(item.equation_id) === state.selectedEquationId ? " is-selected" : "";
      var eqAttr = item.equation_id ? ' data-graph-review-eq-detail="' + esc(String(item.equation_id)) +
        '" role="button" tabindex="0"' : "";
      return '<span class="graph-review-paper-chip is-static' + located + selectedEq + (shared ? " is-shared" : "") + '"' + eqAttr +
        (shared ? ' title="共通ライブラリの確定した部品に結ばれた式"' : "") + ">" +
        (shared ? '<span class="graph-review-shared-mark" aria-hidden="true">' + SHARED_PART_GLYPH + "</span>" : "") +
        richText(withoutUnnumberedPrefix(String(item.display_label))) + "</span>";
    }).join("") + "</div>";
  }

  // 章の骨組み（IK-1245）: 式の詳細ノードを工程の日本語名ごとにまとめ、「定義: $A$、$B$ ほか」の
  // 行にする。数は出さない。材料はサーバが付けた operation_label / display_label だけ。
  var PAPER_SKELETON_OBJECTS_MAX = 4;

  function paperSectionSkeleton(nodeIds) {
    var groups = [];
    var byOp = {};
    (nodeIds || []).forEach(function (nodeId) {
      var node = state.graph ? nodeById(nodeId) : null;
      var op = node ? String(node.operation_label || "").trim() : "";
      if (!op) return;
      var label = String(node.display_label || "");
      var prefix = op + ": ";
      var object = label.indexOf(prefix) === 0 ? label.slice(prefix.length).trim() : "";
      if (!byOp[op]) { byOp[op] = { op: op, objects: [], more: false }; groups.push(byOp[op]); }
      var group = byOp[op];
      if (!object) return;
      object.split("、").forEach(function (part) {
        var item = part.replace(/\s*ほか$/, "").trim();
        if (!item || group.objects.indexOf(item) >= 0) return;
        if (group.objects.length >= PAPER_SKELETON_OBJECTS_MAX) { group.more = true; return; }
        group.objects.push(item);
      });
    });
    if (!groups.length) return "";
    return '<ul class="graph-review-paper-skeleton">' + groups.map(function (group) {
      return '<li><span class="graph-review-paper-strong">' + esc(group.op) + "</span>" +
        (group.objects.length ? ": " + richText(group.objects.join("、") + (group.more ? " ほか" : "")) : "") +
        "</li>";
    }).join("") + "</ul>";
  }

  // 主張の並び（claim チェーン由来）のノードは章のチップに出さない（主張は「この章の主張」で読む）。
  function paperSectionNodeIds(nodeIds) {
    var hidden = claimSequenceNodeIndex() || {};
    return (nodeIds || []).filter(function (id) { return id && !hidden[String(id)]; });
  }

  function isDetailNodeId(nodeId) {
    var node = state.graph ? nodeById(nodeId) : null;
    return !!(node && String(node.graph_layer || "") === "equation_detail");
  }

  // 式から機械が合成した英語の定型主張（「An equation of this paper defines …」）は、章の骨組みと
  // 同じことを英語で言うだけなので出さない（IK-1245）。
  function isSynthesizedClaim(claim) {
    return /^synth_claim_/.test(String((claim && claim.agent_id) || ""));
  }

  function paperSectionHtml(section) {
    var level = parseInt(section.level, 10);
    if (!(level > 0)) level = 1;
    if (level > 3) level = 3;
    var pageLabel = paperPageLabel(section.page_start, section.page_end);
    var title = String(section.title || "").trim() || "（無題の章）";
    var nodeIds = paperSectionNodeIds(section.node_ids || []);
    var claims = (section.claims || []).filter(function (claim) {
      return claim && String(claim.text || "").trim() && !isSynthesizedClaim(claim);
    });
    var mainIds = nodeIds.filter(function (id) { return !isDetailNodeId(id); });
    var detailIds = nodeIds.filter(isDetailNodeId);
    var body = "";
    // 既定で見せるのは章の骨組み（何を定義し何を導くか）と主グラフの段のチップだけ。
    // 式の操作のチップと式の一覧は章ごとに畳む（IK-1245: 数百のチップで論文の順が読めなかった）。
    body += paperSectionSkeleton(detailIds);
    body += paperSectionSharedHtml(section.equations);
    if (mainIds.length) body += paperNodeChips(mainIds);
    var folded = "";
    if (detailIds.length) folded += paperNodeChips(detailIds);
    folded += paperStaticChips(section.equations);
    if (folded) {
      body += '<details class="graph-review-paper-ops"' + (paperSectionLocated(section) ? " open" : "") +
        "><summary>この章の式と操作</summary>" + folded + "</details>";
    }
    body += paperStaticChips(section.figures);
    body += paperStaticChips(section.tables);
    if (claims.length) {
      body += '<details class="graph-review-paper-claims"><summary>この章の主張</summary><ul>' +
        claims.map(function (claim) {
          return "<li>" + richText(claim.text) + "</li>";
        }).join("") + "</ul></details>";
    }
    var sectionKey = String(section.section_id || "");
    var sectionLocated = paperSectionLocated(section) ? " is-located" : "";
    var headHtml = richText(paperSectionDisplayTitle(section.section_id) || title) + (pageLabel ? '<span class="graph-review-paper-page">' + esc(pageLabel) + "</span>" : "");
    if (!nodeIds.length) {
      // 図の部品と対応づけられていない章は、閉じた 1 行に畳む（開くと従来の中身）。
      return '<details class="graph-review-paper-section is-empty-section is-level-' + level + sectionLocated +
        '" data-level="' + level + '" data-graph-review-section-id="' + esc(sectionKey) + '">' +
        '<summary class="graph-review-paper-section-head">' + headHtml +
        ' <span class="graph-review-paper-note">' + esc(PAPER_SECTION_EMPTY_TEXT) + "</span></summary>" +
        body + "</details>";
    }
    return '<div class="graph-review-paper-section is-level-' + level + sectionLocated + '" data-level="' + level +
      '" data-graph-review-section-id="' + esc(sectionKey) + '">' +
      '<div class="graph-review-paper-section-head">' + headHtml +
      "</div>" + body + "</div>";
  }

  // 章の式のうち、共通ライブラリの確定した部品に結ばれたものの名前（IK-1246・畳んだ中に隠さない）。
  function paperSectionSharedHtml(equations) {
    var names = [];
    (equations || []).forEach(function (item) {
      sharedPartsOf(item && item.equation_id).forEach(function (part) {
        if (part && part.status === "confirmed" && names.indexOf(String(part.name)) < 0) names.push(String(part.name));
      });
    });
    if (!names.length) return "";
    return '<div class="graph-review-paper-shared"><span class="graph-review-shared-mark" aria-hidden="true">' +
      SHARED_PART_GLYPH + "</span>共通の部品: " +
      names.map(function (name) { return "『" + richText(name) + "』"; }).join("、") + "</div>";
  }

  function paperSectionLocated(section) {
    var key = String((section && section.section_id) || "");
    return !!(state.paperHighlight && key && state.paperHighlight.sectionId === key);
  }

  function paperHeaderHtml(paper) {
    var rows = [];
    function row(label, value, useMath) {
      var text = String(value == null ? "" : value).trim();
      if (!text) return;
      rows.push('<div class="graph-review-paper-headrow"><span class="graph-review-paper-headlabel">' +
        esc(label) + "</span>" + (useMath ? richText(text) : esc(text)) + "</div>");
    }
    row("タイトル", paper.title, false);
    row("目的", paper.goal, true);
    row("中心の問い", paper.central_question, true);
    if (paper.central_thesis) row("中心命題", paper.central_thesis.full_text || paper.central_thesis.text, true);
    if (!rows.length) return "";
    return '<div class="graph-review-paper-header">' + rows.join("") + "</div>";
  }

  function paperBackboneHtml(backbone) {
    var list = (backbone || []).filter(function (block) {
      return block && (String(block.label || "").trim() || String(block.summary || "").trim());
    });
    if (!list.length) return "";
    return '<div class="graph-review-paper-block"><div class="graph-review-paper-block-title">論文の論理ブロック</div><ul>' +
      list.map(function (block) {
        var label = String(block.label || "").trim();
        var summary = String(block.summary || "").trim();
        return "<li>" + (label ? '<span class="graph-review-paper-strong">' + esc(label) + "</span>" : "") +
          (summary ? " " + richText(summary) : "") + "</li>";
      }).join("") + "</ul></div>";
  }

  // 被覆（掛かっていない論文要素）。失敗ではなく信号なので警告色にせず、件数も出さない
  // （PL4 / 設計書 §3.2）。
  function paperCoverageHtml(coverage) {
    if (!coverage) return "";
    var groups = [
      { title: "掛かっていない式", items: coverage.unbound_equations, key: "display_label" },
      { title: "掛かっていない図", items: coverage.unbound_figures, key: "display_label" },
      { title: "掛かっていない主張", items: coverage.unbound_claims, key: "text" },
      // P0-9: 骨格（論理ブロック）はあるのにノードが1つも掛かっていない箇所。
      { title: "掛かっていない骨格", items: coverage.unbound_backbone, key: "label" },
    ];
    var html = "";
    groups.forEach(function (group) {
      var list = (group.items || []).filter(function (item) {
        return item && String(item[group.key] || "").trim();
      });
      if (!list.length) return;
      html += '<div class="graph-review-paper-coverage-group"><div class="graph-review-paper-subtitle">' +
        esc(group.title) + "</div><ul>" + list.map(function (item) {
          var text = String(item[group.key]);
          return "<li>" + (group.key === "text" ? richText(text) : esc(text)) + "</li>";
        }).join("") + "</ul></div>";
    });
    if (!html) return "";
    return '<div class="graph-review-paper-coverage"><div class="graph-review-paper-block-title">' +
      "フレームに掛かっていない要素</div>" + html + "</div>";
  }

  // 中心命題の支持構造（P0-9 / 調査A F-14）。thesis_reconstruction の
  // support_structure を節ラベルごとに並べ、agent が合成した1文をそのまま読ませる。
  // 式は印字番号チップ、ノードは既存のノードチップ（クリックでそのノードへ）。
  // 件数バッジ・confidence は出さない（PL4）。空なら区画ごと出さない。
  function paperSupportStructureHtml(sections) {
    var list = (sections || []).filter(function (sec) {
      return sec && Array.isArray(sec.entries) && sec.entries.length;
    });
    if (!list.length) return "";
    var html = '<div class="graph-review-paper-block">' +
      '<div class="graph-review-paper-block-title">中心命題の支持構造</div>';
    list.forEach(function (sec) {
      var body = "";
      (sec.entries || []).forEach(function (entry) {
        var text = String((entry && entry.text) || "").trim();
        var labels = (entry && entry.equation_labels) || [];
        var item = text ? richText(text) : "";
        if (labels.length) {
          item += paperStaticChips(labels.map(function (label) {
            return { display_label: label };
          }));
        }
        // 主グラフの段のチップだけを並べ、式の操作は工程ごとの骨組みの行にまとめる（IK-1245）。
        var entryIds = paperSectionNodeIds((entry && entry.node_ids) || []);
        item += paperNodeChips(entryIds.filter(function (id) { return !isDetailNodeId(id); }));
        item += paperSectionSkeleton(entryIds.filter(isDetailNodeId));
        if (!item) return;
        body += "<li>" + item + "</li>";
      });
      if (!body) return;
      html += '<div class="graph-review-paper-coverage-group">' +
        '<div class="graph-review-paper-subtitle">' +
        esc(String(sec.section_label || sec.section_key || "")) + "</div><ul>" + body + "</ul></div>";
    });
    html += "</div>";
    return html;
  }

  // 概念関係（DSL 層。P0-9 / 調査A F-12「最も忠実なのに下流に届いていない層」）。
  // 主語は node_value で、node_id（n_001 等）は**表示しない**（PL7。DTO には
  // 識別キーとして入っているが画面には出さない）。極性は記号ではなくサーバが
  // 添えた語（polarity_label）で書く。
  // 空白を含まない snake_case の英語の識別子（解析の内部名）。
  function looksLikeIdentifier(value) {
    return /^[A-Za-z0-9]+(?:_[A-Za-z0-9]+)+$/.test(String(value || "").trim());
  }

  function paperDslHtml(dsl) {
    var nodes = (dsl && Array.isArray(dsl.nodes)) ? dsl.nodes : [];
    if (!nodes.length) return "";
    var valueById = {};
    nodes.forEach(function (node) {
      var value = String((node && node.node_value) || "").trim();
      if (node && node.node_id && value && !looksLikeIdentifier(value)) valueById[String(node.node_id)] = value;
    });
    if (!Object.keys(valueById).length) return "";
    // 既定は畳む（論文の順の主役は章の骨組み。IK-1245）。
    var html = '<details class="graph-review-paper-block"><summary class="graph-review-paper-block-title">' +
      "概念関係（DSL）</summary><ul>";
    nodes.forEach(function (node) {
      var value = String((node && node.node_value) || "").trim();
      // 解析が付けた英語の識別子（model_constraints_not_information_loss）は表示しない（IK-1245）。
      if (!value || looksLikeIdentifier(value)) return;
      html += '<li><span class="graph-review-paper-strong">' + esc(value) + "</span>" +
        paperNodeChips(paperSectionNodeIds((node && node.node_ids) || []).filter(function (id) {
          return !isDetailNodeId(id);
        })) + "</li>";
    });
    html += "</ul>";
    var edges = ((dsl && Array.isArray(dsl.edges)) ? dsl.edges : []).filter(function (edge) {
      return edge && valueById[String(edge.from_node_id)] && valueById[String(edge.to_node_id)];
    });
    if (edges.length) {
      html += '<div class="graph-review-paper-subtitle">関係</div><ul>';
      edges.forEach(function (edge) {
        var verb = String(edge.domain_verb || "").trim();
        var predicate = String(edge.core_predicate || "").trim();
        var relation = verb && predicate ? verb + " / " + predicate : (verb || predicate);
        var polarity = String(edge.polarity_label || "").trim();
        if (polarity) relation = relation ? relation + " ・ " + polarity : polarity;
        html += "<li>" + esc(valueById[String(edge.from_node_id)]) +
          ' <span class="graph-review-paper-rel">—[' + esc(relation) + "]→</span> " +
          esc(valueById[String(edge.to_node_id)]) + "</li>";
      });
      html += "</ul>";
    }
    html += "</details>";
    return html;
  }

  function renderPaperOutline() {
    var container = document.getElementById("graph-review-paper");
    if (!container) return;
    container.hidden = state.view !== "paper";
    if (state.view !== "paper") { container.innerHTML = ""; return; }

    if (state.paperLayerError) {
      container.innerHTML = paperFactLine(state.paperLayerError);
      return;
    }
    var data = paperData();
    if (!data) {
      container.innerHTML = paperFactLine(PAPER_LOADING_TEXT);
      return;
    }
    if (data.available === false) {
      container.innerHTML = paperFactLines(data.facts, PAPER_UNAVAILABLE_TEXT);
      return;
    }
    var paper = data.paper || {};
    var sections = paper.sections || [];
    var html = paperFactLines(data.facts, "");
    html += paperHeaderHtml(paper);
    if (sections.length) {
      html += sections.map(paperSectionHtml).join("");
    } else {
      html += paperFactLine(PAPER_UNAVAILABLE_TEXT);
    }
    html += paperBackboneHtml(paper.backbone);
    // P0-9: 文章層（支持構造）と DSL 層は骨格の隣に置く（章アウトラインの末尾）。
    html += paperSupportStructureHtml(paper.support_structure);
    html += paperDslHtml(paper.dsl);
    html += paperCoverageHtml(data.coverage);
    container.innerHTML = html;

    container.querySelectorAll("[data-graph-review-node-id]").forEach(function (chip) {
      chip.addEventListener("click", function () {
        var nodeId = this.getAttribute("data-graph-review-node-id");
        // 論文の順で見ている間は network を触らない（描画されていないため）。
        // 代わりに「次にグラフを描くときの視点」だけを覚えておき、グラフへ戻った
        // ときにそのノードへ合わせる（設計書 §5.3 の双方向ハイライト）。
        state.focusNodeOnce = nodeId;
        selectNode(nodeId);
      });
    });
  }

  function markSelectedPaperChips() {
    var container = document.getElementById("graph-review-paper");
    if (!container) return;
    container.querySelectorAll("[data-graph-review-node-id]").forEach(function (chip) {
      var ids = String(chip.getAttribute("data-graph-review-node-ids") || chip.getAttribute("data-graph-review-node-id") || "").split(" ");
      var selected = !!state.selectedNodeId && ids.indexOf(state.selectedNodeId) >= 0;
      chip.className = "graph-review-paper-chip" + (selected ? " is-selected" : "");
    });
    container.querySelectorAll("[data-graph-review-eq-detail]").forEach(function (chip) {
      var on = chip.getAttribute("data-graph-review-eq-detail") === state.selectedEquationId;
      if (chip.classList) chip.classList.toggle("is-selected", on);
    });
  }

  // 区画の見出し。選択ノードの章チップを見出しに並べることで、グラフを見たままでも
  // 「論文のどこか」が読める（設計書 §5.3 の双方向ハイライト。論文の順ビューでの
  // チップ選択強調と対になる）。章タイトルが無いノードでは見出しだけになる。
  function paperFacingHead(entry) {
    var chips = "";
    if (entry) {
      var sections = (entry.sections || []).map(function (section) {
        return { display_label: String(section.title || "").trim() };
      });
      chips = paperStaticChips(sections);
    }
    return '<div class="graph-review-paper-facing" data-ui-anchor="graph-review.paper-facing">' +
      '<div class="graph-review-paper-facing-head">' +
        '<div class="graph-review-paper-facing-title">論文での対応</div>' + chips +
      "</div>";
  }

  // 右ペイン「論文での対応」。取得前・失敗・available:false は区画ごと事実文1行に
  // 縮退し、既存のレビュー操作には影響させない（設計書 §4.1）。
  function paperFacingHtml(nodeId) {
    var tail = "</div>";
    if (state.paperLayerError) return paperFacingHead(null) + paperFactLine(state.paperLayerError) + tail;
    var data = paperData();
    if (!data) return paperFacingHead(null) + paperFactLine(PAPER_LOADING_TEXT) + tail;
    if (data.available === false) {
      return paperFacingHead(null) + paperFactLines(data.facts, PAPER_UNAVAILABLE_TEXT) + tail;
    }
    // 論文層の事実文（PL8）は available:true でも出る（例: 理論操作グラフが未構築で
    // ノードの対応を導出できない）。区画の先頭に置いて、欠落を無言にしない。
    var factsHtml = paperFactLines(data.facts, "");
    var entry = paperNodeEntry(nodeId);
    var head = paperFacingHead(entry) + factsHtml;
    if (!entry) return head + paperFactLine(PAPER_NODE_MISSING_TEXT) + tail;

    var titles = paperSectionTitles();
    var html = "";

    function block(title, body) {
      if (!body) return;
      html += '<div class="graph-review-paper-block"><div class="graph-review-paper-subtitle">' +
        esc(title) + "</div>" + body + "</div>";
    }

    var narrativeRole = String(entry.narrative_role || "").trim();
    if (narrativeRole) {
      html += '<div class="graph-review-paper-role">' + esc(narrativeRole) + "</div>";
    }

    // 論文上の位置（PL3: リンクの実所在のみ。無ければ推定せず事実文）。
    var sections = entry.sections || [];
    if (entry.unlocated || !sections.length) {
      html += paperFactLine(PAPER_UNLOCATED_TEXT);
    } else {
      block("論文上の位置", "<ul>" + sections.map(function (section) {
        var pageLabel = paperPageLabel(section.page_start, null);
        return "<li>" + esc(String(section.title || "").trim() || "（無題の章）") +
          (pageLabel ? '<span class="graph-review-paper-page">' + esc(pageLabel) + "</span>" : "") + "</li>";
      }).join("") + "</ul>");
    }

    var thesisRoles = (entry.thesis_roles || []).filter(function (role) {
      return role && (String(role.section_label || "").trim() || String(role.text || "").trim());
    });
    if (thesisRoles.length) {
      block("中心命題での役割", "<ul>" + thesisRoles.map(function (role) {
        var label = String(role.section_label || "").trim();
        return "<li>" + (label ? '<span class="graph-review-paper-strong">' + esc(label) + "</span> " : "") +
          richText(String(role.text || "")) + "</li>";
      }).join("") + "</ul>");
    }

    // 論文側の主張（DTO の nodes[].claims）。右下の「根拠 claim」がグラフの参照
    // インデックス由来なのに対し、こちらは論文層が章まで解決した対応。状態は
    // 既存の表示ラベルで書き（生の status コード・resolution は出さない）、
    // 承認操作は既存の「根拠 claim」行に一本化する（GR1: 出口を増やさない）。
    var paperClaims = (entry.claims || []).filter(function (claim) {
      return claim && String(claim.text || "").trim();
    });
    if (paperClaims.length) {
      block("論文側の主張", "<ul>" + paperClaims.map(function (claim) {
        var chips = [];
        if (String(claim.resolution || "") === "artifact") {
          chips.push("未承認（解析結果）");
        } else if (String(claim.review_status || "")) {
          chips.push(reviewStatusLabel(claim.review_status));
        }
        var source = paperSourceLabel(claim.section_id, null, titles);
        return "<li>" + richText(String(claim.text)) +
          chips.map(function (chip) {
            return '<span class="graph-review-chip">' + esc(chip) + "</span>";
          }).join("") +
          (source ? '<div class="graph-review-paper-note">' + esc(source) + "</div>" : "") +
          itemExplanationHtml(claim.explanation) +
          "</li>";
      }).join("") + "</ul>");
    }

    var equations = paperEntryEquations(entry);
    if (equations.length) {
      block("式", equations.map(function (equation) {
        var chips = [];
        var roleLabel = EQUATION_ROLE_LABELS[String(equation.role || "")] || "";
        if (roleLabel) chips.push(roleLabel);
        if (equation.needs_math_review) chips.push("数式要確認");
        var latex = String(equation.latex || "").trim();
        var body = latex ? richText("$" + latex + "$") : esc(String(equation.plain_text || ""));
        return '<div class="graph-review-paper-item">' +
          '<div class="graph-review-paper-item-head">' +
            '<span class="graph-review-paper-chip is-static">' + richText(String(equation.display_label || "")) + "</span>" +
            chips.map(function (chip) {
              return '<span class="graph-review-chip">' + esc(chip) + "</span>";
            }).join("") +
          "</div>" +
          '<div class="graph-review-paper-item-body">' + body + "</div>" +
          itemExplanationHtml(equation.explanation) +
          linkButtonHtml(equation.equation_id) +
          "</div>";
      }).join(""));
      var shared = sharedPartsHtml(equations.map(function (equation) { return equation.equation_id; }));
      if (shared) block(SHARED_PARTS_HEADING, shared);
    }

    var evidence = (entry.evidence || []).filter(function (item) {
      return item && String(item.text || "").trim();
    });
    if (evidence.length) {
      block("根拠の逐語引用", evidence.map(function (item) {
        var source = paperSourceLabel(item.section_id, item.page, titles);
        return '<blockquote class="graph-review-paper-quote">' + richText(String(item.text)) +
          (source ? '<cite class="graph-review-paper-source">' + richText(source) + "</cite>" : "") +
          "</blockquote>";
      }).join(""));
    }

    var media = [].concat(entry.figures || []).concat(entry.tables || []).filter(function (item) {
      return item && (String(item.display_label || "").trim() || String(item.caption || "").trim());
    });
    if (media.length) {
      block("図・表", "<ul>" + media.map(function (item) {
        var label = String(item.display_label || "").trim();
        var caption = String(item.caption || "").trim();
        return "<li>" + (label ? '<span class="graph-review-paper-strong">' + richText(label) + "</span>" : "") +
          (caption ? " " + richText(caption) : "") + "</li>";
      }).join("") + "</ul>");
    }

    var symbols = (entry.symbols || []).filter(function (item) {
      return item && String(item.symbol || "").trim();
    });
    if (symbols.length) {
      block("記号", "<ul>" + symbols.map(function (item) {
        var roleLabel = SYMBOL_ROLE_LABELS[String(item.role || "")] || "";
        var quote = String(item.definition_quote || "").trim();
        return "<li>" + richText("$" + String(item.symbol) + "$") +
          (roleLabel ? '<span class="graph-review-chip">' + esc(roleLabel) + "</span>" : "") +
          (quote ? '<div class="graph-review-paper-note">' + richText(quote) + "</div>" : "") +
          "</li>";
      }).join("") + "</ul>");
    }

    var derivations = entry.derivations || [];
    // 手順はチェーンごとに DTO の derivation_chains に 1 回だけ載る（IK-1207）。旧形の
    // derivation.steps も読む。
    var chainTable = (state.paperLayer && state.paperLayer.derivation_chains) || {};
    if (derivations.length) {
      block("導出", derivations.map(function (derivation) {
        var chainSteps = derivation.steps ||
          ((chainTable[String(derivation.derivation_id || "")] || {}).steps) || [];
        var steps = chainSteps.map(function (step) {
          var inputs = (step.input_labels || []).join(" , ");
          var outputs = (step.output_labels || []).join(" , ");
          var flow = inputs || outputs ? richText(inputs) + " → " + richText(outputs) : "";
          var reason = String(step.reason || "").trim();
          return "<li>" + esc(String(step.operation || "")) +
            (flow ? '<div class="graph-review-paper-flow">' + flow + "</div>" : "") +
            (reason ? '<div class="graph-review-paper-note">' + richText(reason) + "</div>" : "") +
            "</li>";
        }).join("");
        return '<div class="graph-review-paper-item">' +
          '<div class="graph-review-paper-item-head">' +
            '<span class="graph-review-paper-strong">' + esc(String(derivation.operation || "")) + "</span>" +
          "</div>" +
          (steps ? "<ul>" + steps + "</ul>" : "") +
          "</div>";
      }).join(""));
    }

    if (entry.explanation && String(entry.explanation.body || "").trim()) {
      // 説明の出所（DTO の explanation_element）。component に説明が無い論文では claim /
      // 式に付いた説明で代えるので、どの要素の説明かを隠さない（PL7: 内部 ID は出さず
      // 要素種別の表示名だけ。表示名の正本は element-vocab.js）。
      block("この論文での説明",
        explanationChipsHtml(entry.explanation) +
        explanationSourceHtml(entry.explanation_element) +
        '<div class="graph-review-paper-item-body">' + richText(String(entry.explanation.body)) + "</div>");
    }

    if (entry.component) {
      var componentRows = "";
      [
        { label: "要約", value: entry.component.summary },
        { label: "教えどころ", value: entry.component.teaching_takeaway },
        { label: "中心命題での位置", value: entry.component.role_in_thesis },
      ].forEach(function (row) {
        var text = String(row.value == null ? "" : row.value).trim();
        if (!text) return;
        componentRows += '<div class="graph-review-paper-headrow"><span class="graph-review-paper-headlabel">' +
          esc(row.label) + "</span>" + richText(text) + "</div>";
      });
      if (componentRows) block("論理要素の説明", componentRows);
    }

    if (!html) html = paperFactLine(PAPER_NODE_MISSING_TEXT);
    return head + html + tail;
  }

  // -------------------------------------------------------------------------
  // 理論モジュール層（theory_module_layer_design.md §4 / §7.3 / §8.1）
  //
  // backend の読み時導出（GET .../theory-modules）が返すモジュール・受け渡し・sink・
  // (b-読) の目印を描くだけで、境目の判定・claim チェーンの判定をフロントに再実装
  // しない。件数・接点の本数・閾値は描かない（TM6）。表示するのは label /
  // display_label / text / name だけで、読み時キーや式の内部 ID は描かない（TM10）。
  // -------------------------------------------------------------------------

  function theoryModulesData() {
    return state.theoryModules || null;
  }

  function moduleList() {
    var data = theoryModulesData();
    return (data && Array.isArray(data.modules)) ? data.modules : [];
  }

  function outerModules() {
    return moduleList().filter(function (module) {
      return module && module.module_key && String(module.level || "outer") !== "inner";
    });
  }

  function innerModulesOf(parentKey) {
    var key = String(parentKey || "");
    if (!key) return [];
    return moduleList().filter(function (module) {
      return module && String(module.level || "") === "inner" &&
        String(module.parent_module_key || "") === key;
    });
  }

  function moduleByKey(key) {
    var list = moduleList();
    for (var i = 0; i < list.length; i++) {
      if (list[i] && String(list[i].module_key || "") === String(key || "")) return list[i];
    }
    return null;
  }

  function moduleSinks() {
    var data = theoryModulesData();
    return (data && Array.isArray(data.sinks)) ? data.sinks : [];
  }

  function moduleFacts() {
    var data = theoryModulesData();
    return ((data && data.facts) || []).filter(function (fact) { return String(fact || "").trim(); });
  }

  // モジュール図を描けるか（available:false・外枠モジュールなしは描けない）。
  function moduleMapAvailable() {
    var data = theoryModulesData();
    if (!data || data.available === false) return false;
    return outerModules().length > 0;
  }

  // (b-読) の目印: キャンバスから外す詳細ノード（claim チェーン由来）。判定は
  // サーバの射影が行い、ここは目印を読むだけ。available:false の教材でも目印は
  // 付く（式の層が無い論文ほど主張の列で埋まっている）。取得前・失敗時は null
  // = 従来どおり全部描く（fail-to-current）。
  function claimSequenceNodeIndex() {
    var data = theoryModulesData();
    var ids = (data && Array.isArray(data.claim_sequence_node_ids)) ? data.claim_sequence_node_ids : [];
    var index = null;
    ids.forEach(function (id) {
      var key = String(id || "");
      if (!key) return;
      if (!index) index = {};
      index[key] = true;
    });
    return index;
  }

  // 表示中の層のノードと辺（graphView.filterByLayer + (b-読) の目印）。
  // 目印は「式の詳細」「すべて」の層にだけ適用する（主グラフには詳細ノードが無い）。
  function visibleGraphView() {
    var view = gv().filterByLayer(state.graph, state.layer);
    if (state.layer !== "equation_detail" && state.layer !== "all") return view;
    var hidden = claimSequenceNodeIndex();
    if (!hidden) return view;
    var g = gv();
    var allNodes = view.nodes || [];
    var nodes = allNodes.filter(function (node) { return !hidden[g.nodeId(node)]; });
    var edges = (view.edges || []).filter(function (edge) {
      var source = edge.source_component_id || edge.source || edge.from;
      var target = edge.target_component_id || edge.target || edge.to;
      return !hidden[source] && !hidden[target];
    });
    return { nodes: nodes, edges: edges, claimSequenceHidden: nodes.length !== allNodes.length };
  }

  // キャンバスの位置に出す事実文（空のキャンバスを見せない — TM8）。
  function canvasFactHtml(lines) {
    return '<div class="graph-review-canvas-fact">' + paperFactLines(lines, "") + "</div>";
  }

  function stageLabelJa(stageKey) {
    var vocab = window.ElementVocab;
    if (!vocab || !vocab.theoryStageLabel) return "";
    return vocab.theoryStageLabel(String(stageKey || "")) || "";
  }

  // キャンバスのラベル（vis は数式を描けないので $ 区切りだけ外し、長いものは
  // 切り詰めて折り返す）。文字列は DTO の label そのもので、内部 ID は含まない。
  function moduleCanvasLabel(text) {
    var value = String(text == null ? "" : text).replace(/\$/g, "").replace(/\s+/g, " ").trim();
    if (!value) return "（表示名なし）";
    if (value.length > MODULE_CANVAS_LABEL_MAX_CHARS) {
      value = value.slice(0, MODULE_CANVAS_LABEL_MAX_CHARS) + "…";
    }
    var lines = [];
    for (var i = 0; i < value.length; i += MODULE_CANVAS_LABEL_LINE_CHARS) {
      lines.push(value.slice(i, i + MODULE_CANVAS_LABEL_LINE_CHARS));
    }
    return lines.join("\n");
  }

  function moduleDisplayLabel(module) {
    // ノードのラベルはプレーンテキストなので、$…$ を落とした visual_label を先に使う
    //（詳細ペインは label / theory_object を richText で数式として描く）。
    var label = String((module && (module.visual_label || module.label)) || "").trim();
    if (label) return label;
    var verbs = (module && module.process_verbs) || [];
    return verbs.length ? verbs.join(" → ") : "（表示名なし）";
  }

  function sinkDisplayLabel(sink) {
    var op = String((sink && sink.operation_label) || "").trim();
    var outputs = ((sink && sink.output_labels) || []).filter(function (label) {
      return String(label || "").trim();
    });
    if (op && outputs.length) return op + " → " + outputs.join(", ");
    return op || outputs.join(", ") || "（表示名なし）";
  }

  // モジュール1つ → 理論操作グラフのノードと同じ形の合成ノード。色は dominant_stage
  // （stage 名を label に置いて graphView の既存の配色規則に通す）、枠は
  // source_backing_status（通常 / 細線 / 点線）の既存表現をそのまま使う。
  function moduleSyntheticNode(module, index) {
    return {
      component_id: String(module.module_key),
      component_type: "TheoryModule",
      label: String(module.dominant_stage || "").replace(/_/g, " "),
      display_label: moduleDisplayLabel(module),
      source_backing_status: String(module.source_backing_status || ""),
      graph_layer: "main",
      display_order: index,
    };
  }

  function sinkSyntheticNode(sink, index, order) {
    return {
      component_id: MODULE_SINK_PREFIX + index,
      component_type: "TheoryModuleSink",
      label: "",
      // キャンバスはプレーンテキスト。サーバが $…$ を落とした visual_label を先に使う。
      display_label: String((sink && sink.visual_label) || "").trim() || sinkDisplayLabel(sink),
      source_backing_status: "",
      graph_layer: "main",
      display_order: order,
    };
  }

  // 構成図（theory_architecture_diagram_design.md §5）の入力。母線の対象は
  // TheoryArchitecture.busFoundations が決める（二重に判定しない）。
  function busFoundationList() {
    var arch = window.TheoryArchitecture;
    var data = theoryModulesData();
    if (!arch || !arch.busFoundations || !data) return [];
    return arch.busFoundations(data);
  }

  // 札の色（段階）と枠（裏付け）は graphView の既存規則から受け取る（二重に持たない）。
  function moduleNodeStyle(module, index) {
    var g = gv();
    var spec = g.visNodeSpec(moduleSyntheticNode(module, index), index, {}, {});
    var arch = window.TheoryArchitecture;
    // graphView の仕様（段階の色・裏付けの枠）→ 構成図の札の見た目への読み替えは構成図側の 1 関数に置く
    // （GR8: この画面は vis のスタイルの語彙を自前で持たない）。
    if (arch && arch.styleFromVisSpec) return arch.styleFromVisSpec(spec, g.networkOptions().groups);
    return { borderWidth: spec.borderWidth || 2, dashes: false, opacity: spec.opacity };
  }

  // 図の上の要点の帯。材料は取得済みの論文層 DTO（問い・ねらい・導いたこと）だけ。
  // 解析が再構成した文なので出所ラベルを添える。無ければ帯ごと出さない。
  function renderPaperSummary(show) {
    var el = document.getElementById("graph-review-paper-summary");
    if (!el) return;
    var data = paperData();
    var paper = (data && data.available !== false && data.paper) || null;
    var rows = [];
    if (show && paper) {
      MODULE_SUMMARY_ROWS.forEach(function (row) {
        var raw = paper[row.key];
        var text = String((row.key === "central_thesis" ? (raw && (raw.full_text || raw.text)) : raw) || "").trim();
        if (text) rows.push({ heading: row.heading, text: text });
      });
    }
    var wasHidden = el.hidden;
    if (!rows.length) {
      el.innerHTML = ""; el.hidden = true;
      if (!wasHidden) refitAfterSummaryChange();
      return;
    }
    function rowHtml(row) {
      return '<div class="graph-review-paper-summary-row"><span class="graph-review-paper-summary-head">' +
        esc(row.heading) + "</span>" + richText(row.text) + "</div>";
    }
    var shown = rows.slice(0, MODULE_SUMMARY_FOLD_AFTER);
    var html = shown.map(rowHtml).join("");
    var arch = window.TheoryArchitecture;
    var order = arch && arch.readingOrderText && state.archView
      ? arch.readingOrderText(state.archView.model, stageLabelJa) : "";
    if (order) html += '<div class="graph-review-paper-summary-order">' + esc(order) + "</div>";
    html += '<div class="graph-review-paper-summary-source">' + esc(MODULE_SUMMARY_SOURCE_LABEL) + "</div>";
    el.innerHTML = html;
    el.hidden = false;
    if (wasHidden) refitAfterSummaryChange();
  }

  // 帯の出し入れでキャンバスの高さが変わる。描画ライブラリは大きさを追うが視点は合わせ直さないので、
  // 図の上端が帯の下に隠れた（改善ループ第 1 周の実機確認）。高さが落ち着いてから全体を収め直す。
  function refitAfterSummaryChange() {
    setTimeout(function () {
      if (!state.network || !state.moduleView) return;
      try { state.network.redraw(); fitFirstZone(state.network, state.archView && state.archView.model); } catch (e) { /* noop */ }
    }, 60);
  }

  function renderArchLegend(show) {
    var el = document.getElementById("graph-review-arch-legend");
    if (!el) return;
    var arch = window.TheoryArchitecture;
    if (!show || !arch || !arch.legendHtml) { el.innerHTML = ""; el.hidden = true; renderArchSamples(false); return; }
    // 各札の確認状況（図の mount と同じ stateSummary で判定する。全部同じなら 1 文、混在のときだけ角の印）。
    var marks = outerModules().map(function (module, index) { return moduleNodeStyle(module, index).mark || ""; });
    el.innerHTML = arch.legendHtml(theoryModulesData(), { marks: marks });
    wireMethodCardButtons(el);
    el.hidden = false;
    renderArchSamples(true);
  }

  // 要点の帯とキャンバスの間の 1 行の見本の帯（系統の色と外形・帯・水色の札）。
  function renderArchSamples(show) {
    var el = document.getElementById("graph-review-arch-samples");
    if (!el) return;
    var arch = window.TheoryArchitecture;
    var html = show && arch && arch.samplesHtml ? arch.samplesHtml(theoryModulesData()) : "";
    el.innerHTML = html;
    el.hidden = !html;
  }

  // 構成図で描く。独自描画が使えなければ false を返し、呼び出し側が従来の箱の図へ落とす（AD8）。
  // 初期表示は読む順 1 の区画に寄せ、札の字が読める倍率にする（T2-11 / IK-1276）。全体は
  // ホイール・ドラッグで見渡せる。区画が取れなければ従来どおり全体を収める。
  var MODULE_INITIAL_SCALE_MAX = 0.8;
  var MODULE_INITIAL_ZONES = 2;

  function fitFirstZone(network, model) {
    var ids = [];
    ((model && model.zones) || []).slice(0, MODULE_INITIAL_ZONES).forEach(function (zone) {
      ids = ids.concat((zone && zone.ids) || []);
    });
    try {
      if (!ids.length) { network.fit({ animation: false }); return; }
      network.fit({ nodes: ids, animation: false });
      if (network.getScale() > MODULE_INITIAL_SCALE_MAX) {
        network.moveTo({ scale: MODULE_INITIAL_SCALE_MAX, animation: false });
      }
    } catch (e) {
      try { network.fit({ animation: false }); } catch (e2) { /* noop */ }
    }
  }

  function renderModuleArchitecture(container, savedPosition, savedScale) {
    var arch = window.TheoryArchitecture;
    if (!arch || !arch.mount) return false;
    var g = gv();
    var styleByKey = {};
    outerModules().forEach(function (module, index) {
      styleByKey[String(module.module_key)] = moduleNodeStyle(module, index);
    });
    var result = null;
    try {
      result = arch.mount(container, theoryModulesData(), {
        sinkPrefix: MODULE_SINK_PREFIX,
        busPrefix: MODULE_BUS_PREFIX,
        stageOrder: MODULE_STAGE_ORDER,
        stageLabel: stageLabelJa,
        positions: state.nodePositions,
        selectedId: state.selectedModuleKey,
        baseOptions: g.networkOptions(),
        nodeStyle: function (module) { return styleByKey[String(module.module_key)] || null; }
      });
    } catch (e) {
      result = null;
    }
    if (!result) {
      container.innerHTML = "";
      return false;
    }
    var network = result.network;
    state.network = network;
    state.archView = result; // setSelected を呼ぶため（従来の箱の図では持たない）
    var keepView = !!(state.preserveViewOnce && savedPosition && typeof savedScale === "number");
    state.preserveViewOnce = false; // フラグは一度きり
    state.focusNodeOnce = "";       // モジュール図には詳細ノードが無い
    network.once("afterDrawing", function () {
      if (keepView) {
        try {
          network.moveTo({ position: savedPosition, scale: savedScale, animation: false });
          return;
        } catch (e) { /* 失敗時は fit へ落とす */ }
      }
      fitFirstZone(network, result.model);
    });
    network.on("dragEnd", function (params) {
      rememberDraggedNodes(network, (params && params.nodes) || []);
    });
    network.on("click", function (params) {
      var id = params.nodes && params.nodes.length ? String(params.nodes[0]) : "";
      if (id && result.model.nodeById[id]) {
        var family = "";
        if (params.pointer && params.pointer.canvas) family = result.iconAt(id, params.pointer.canvas) || "";
        selectModule(id, family);
        return;
      }
      selectModule("");
    });
    renderArchLegend(true);
    renderPaperSummary(true);
    return true;
  }

  function renderModuleNetwork(container, savedPosition, savedScale) {
    var data = theoryModulesData();
    if (state.theoryModulesError) {
      container.innerHTML = canvasFactHtml([state.theoryModulesError]);
      return;
    }
    if (!data) {
      container.innerHTML = canvasFactHtml([MODULE_LOADING_TEXT]);
      return;
    }
    if (!moduleMapAvailable()) {
      container.innerHTML = canvasFactHtml([MODULE_UNAVAILABLE_TEXT].concat(moduleFacts()));
      return;
    }
    container.innerHTML = "";
    if (renderModuleArchitecture(container, savedPosition, savedScale)) return;
    renderModuleNetworkBoxes(container, savedPosition, savedScale);
  }

  // 従来の箱の図（構成図の独自描画が使えないときの縮退先）。
  function renderModuleNetworkBoxes(container, savedPosition, savedScale) {
    var g = gv();
    var outer = outerModules();
    var sinks = moduleSinks();
    var nodes = [];
    var labels = {};
    var titles = {};
    var drawn = {};
    outer.forEach(function (module, index) {
      var node = moduleSyntheticNode(module, index);
      nodes.push(node);
      drawn[node.component_id] = "module";
      labels[node.component_id] = moduleCanvasLabel(node.display_label);
      var stageLabel = stageLabelJa(module.dominant_stage);
      var backingLabel = g.sourceBackingLabel(module.source_backing_status);
      titles[node.component_id] = [MODULE_LAYER_LABEL, stageLabel, backingLabel,
        String(module.visual_subtitle || module.subtitle || "").trim()]
        .filter(Boolean).join("\n");
    });
    sinks.forEach(function (sink, index) {
      var node = sinkSyntheticNode(sink, index, outer.length + index);
      nodes.push(node);
      drawn[node.component_id] = "sink";
      labels[node.component_id] = moduleCanvasLabel(node.display_label);
      titles[node.component_id] = "結果の吸い込み口（論文全体の結果をまとめる手順）";
    });

    var edges = [];
    ((data && data.edges) || []).forEach(function (edge, index) {
      var source = String((edge && edge.source) || "");
      var target = String((edge && edge.target) || "");
      if (!drawn[source] || !drawn[target] || source === target) return;
      edges.push({
        edge_id: "module-edge-" + index,
        source: source,
        target: target,
        relation: "FEEDS",
        equation_labels: (edge.equation_labels || []).filter(function (label) {
          return String(label || "").trim();
        }),
      });
    });
    // 共通に使う式のうち、あるモジュールが導いて他のモジュールが使うもの（DTO の
    // foundations[] の producer / consumer）も受け渡しとして描く。境目の数え方には入らない
    // 式なので、点線で通常の受け渡しと区別する。導くモジュールの無い（論文の出発点の）
    // 共通の式は辺にせず、詳細ペインの「共通に使う式」に出す。
    var foundationPairs = {};
    var foundationOrder = [];
    ((data && data.foundations) || []).forEach(function (foundation) {
      var label = String((foundation && foundation.display_label) || "").trim();
      ((foundation && foundation.producer_module_keys) || []).forEach(function (producer) {
        ((foundation && foundation.consumer_module_keys) || []).forEach(function (consumer) {
          var source = String(producer || "");
          var target = String(consumer || "");
          if (drawn[source] !== "module" || drawn[target] !== "module" || source === target) return;
          var pair = source + "\n" + target;
          if (!foundationPairs[pair]) {
            foundationPairs[pair] = { source: source, target: target, labels: [] };
            foundationOrder.push(pair);
          }
          if (label && foundationPairs[pair].labels.indexOf(label) < 0) foundationPairs[pair].labels.push(label);
        });
      });
    });
    foundationOrder.forEach(function (pair, index) {
      var entry = foundationPairs[pair];
      edges.push({
        edge_id: "module-foundation-edge-" + index,
        source: entry.source,
        target: entry.target,
        relation: "FEEDS",
        equation_labels: entry.labels,
        via_foundation: true,
      });
    });
    // sink への受け渡しは、DTO が渡し元のモジュールを明示したときだけ描く
    // （表示ラベルの一致で結び付けを推測しない — TM3）。
    sinks.forEach(function (sink, index) {
      ((sink && sink.source_module_keys) || []).forEach(function (key, j) {
        var source = String(key || "");
        if (drawn[source] !== "module") return;
        edges.push({
          edge_id: "module-sink-edge-" + index + "-" + j,
          source: source,
          target: MODULE_SINK_PREFIX + index,
          relation: "FEEDS",
          equation_labels: [],
        });
      });
    });

    var positions = withSavedPositions(g.layoutPositions(nodes, edges), nodes);
    var nodeSpecs = nodes.map(function (node, index) {
      var spec = g.visNodeSpec(node, index, positions, {});
      var id = node.component_id;
      spec.label = labels[id];
      spec.title = titles[id];
      if (drawn[id] === "sink") spec.shape = "database"; // sink は別の形で描く
      if (id === state.selectedModuleKey) {
        spec.borderWidth = Math.max(spec.borderWidth || 2, 4);
      }
      return spec;
    });
    var edgeSpecs = edges.map(function (edge, index) {
      var spec = g.visEdgeSpec(edge, index, {});
      // 辺のラベルは受け渡す式の印字番号だけ（関係の語は付けない）。
      if (edge.equation_labels.length) spec.label = edge.equation_labels.join(" / ");
      else delete spec.label;
      if (edge.via_foundation) spec.dashes = true; // 共通に使う式の受け渡し
      return spec;
    }).filter(function (edge) { return edge.from && edge.to; });

    var network = new window.vis.Network(container, {
      nodes: new window.vis.DataSet(nodeSpecs),
      edges: new window.vis.DataSet(edgeSpecs),
    }, g.networkOptions());
    state.network = network;
    var keepView = !!(state.preserveViewOnce && savedPosition && typeof savedScale === "number");
    state.preserveViewOnce = false; // フラグは一度きり
    state.focusNodeOnce = "";       // モジュール図には詳細ノードが無い
    network.once("afterDrawing", function () {
      if (keepView) {
        try {
          network.moveTo({ position: savedPosition, scale: savedScale, animation: false });
          return;
        } catch (e) { /* 失敗時は fit へ落とす */ }
      }
      network.fit({ animation: false });
    });
    network.on("dragEnd", function (params) {
      rememberDraggedNodes(network, (params && params.nodes) || []);
    });
    network.on("click", function (params) {
      if (params.nodes && params.nodes.length && drawn[params.nodes[0]]) {
        selectModule(params.nodes[0]);
        return;
      }
      selectModule("");
    });
    if (state.selectedModuleKey && drawn[state.selectedModuleKey]) {
      try { network.selectNodes([state.selectedModuleKey]); } catch (e) { /* noop */ }
    }
  }

  // 層トグルの「理論モジュール」ボタン。件数は付けない（TM6）。層トグル自体が無い
  // 単層グラフでは出さない（戻り先のボタンが無くなるため）。
  function moduleLayerButtonHtml(options) {
    if (!options || !options.length) return "";
    var active = state.moduleView ? " is-active" : "";
    return '<button type="button" class="graph-review-layer-btn graph-review-module-btn' + active +
      '" data-graph-review-module-view="1" data-ui-anchor="graph-review.module-view">' +
      esc(MODULE_LAYER_LABEL) + "</button>";
  }

  function enterModuleView() {
    state.layerChosenByUser = true;
    if (state.moduleView) return;
    state.moduleView = true;
    state.selectedNodeId = "";
    state.selectedModuleKey = "";
    renderLayerToolbar();
    renderUnreviewedCount();
    renderNetwork();
    renderPaperCueLegend();
    renderDetail();
    markSelectedPaperChips();
    // ノードの選択が外れたのでノード対話タブは維持しない。
    switchChatMode("graph");
  }

  function selectModule(key, family) {
    state.selectedEquationId = "";
    var changed = String(key || "") !== state.selectedModuleKey;
    state.selectedModuleKey = String(key || "");
    state.selectedModuleFamily = String(family || "");
    if (changed) state.paperHighlight = null; // 強調は開いた部品の間だけ
    // 外枠モジュールを初めて選んだときだけ「同じ構造の論文」を取りに行く（§13.9）。
    var selected = state.selectedModuleKey ? moduleByKey(state.selectedModuleKey) : null;
    if (selected && String(selected.level || "outer") !== "inner") loadRelatedModules();
    renderDetail();
    if (state.network) {
      try {
        if (state.selectedModuleKey) state.network.selectNodes([state.selectedModuleKey]);
        else state.network.unselectAll();
      } catch (e) { /* noop */ }
    }
    // 構成図の結線は選んだ部品の分だけ出す（空 = 全部の母線・吸い込み口の線を隠す）。
    if (state.archView && state.archView.setSelected) {
      try { state.archView.setSelected(state.selectedModuleKey); } catch (e) { /* noop */ }
    }
  }

  // 成員の step から式の詳細層の当該ノードへ（論文層の章チップと同じ focusNodeOnce の経路）。
  function focusModuleMemberStep(nodeId) {
    if (!nodeId) return;
    state.moduleView = false;
    state.selectedModuleKey = "";
    state.layerChosenByUser = true;
    state.layer = "equation_detail";
    state.focusNodeOnce = nodeId;
    state.selectedNodeId = nodeId;
    renderLayerToolbar();
    renderUnreviewedCount();
    renderNetwork();
    renderPaperCueLegend();
    renderDetail();
    markSelectedPaperChips();
    renderChatShell();
  }

  function moduleBlock(title, body) {
    if (!body) return "";
    return '<div class="graph-review-paper-block"><div class="graph-review-paper-subtitle">' +
      esc(title) + "</div>" + body + "</div>";
  }

  function moduleEquationChips(items) {
    return paperStaticChips(items);
  }

  // 手順が扱う式のうち、解析による要約があるものだけ（要約は英語のことがあるがそのまま出す）。
  // 出所の注意は見出しの横に 1 回だけ。
  // 日本語の文字（かな・漢字）を含むか。英語の要約は日本語の欄に出さない（IK-1250）。
  function hasJapaneseText(text) {
    return /[\u3040-\u30ff\u3400-\u9fff]/.test(String(text || ""));
  }

  function memberEquationsHtml(items) {
    var rows = (items || []).filter(function (item) {
      return item && String(item.summary || "").trim() && hasJapaneseText(item.summary);
    });
    if (!rows.length) return "";
    var seen = {};
    var chips = "";
    rows.forEach(function (item) {
      var label = MODULE_SUMMARY_SOURCE_LABELS[String(item.summary_source || "")] || "";
      if (!label || seen[label]) return;
      seen[label] = true;
      chips += ' <span class="graph-review-chip">' + esc(label) + "</span>";
    });
    return '<div class="graph-review-paper-block"><div class="graph-review-paper-subtitle">手順が扱う式' + chips +
      "</div><ul>" +
      rows.map(function (item) {
        return "<li>" + richText(String(item.display_label || "")) + ": " + esc(String(item.summary)) + "</li>";
      }).join("") + "</ul></div>";
  }

  // 詳細の見出し（IK-1250）: 名前があれば名前、無ければ主役の工程（2 つまで）+ 理論対象。
  // 工程の全部は直下の「工程」区画にあるので見出しで列挙しない。
  function moduleShortTitle(module) {
    if (module && module.name && String(module.name.text || "").trim()) return String(module.name.text);
    var words = [];
    (module && module.process_icons || []).forEach(function (item) {
      var label = item && String(item.label || "").trim();
      if (label && words.length < 2 && words.indexOf(label) < 0) words.push(label);
    });
    var object = String((module && module.theory_object) || "").trim();
    if (words.length && object) return words.join("・") + ": " + object;
    return words.join("・") || object || moduleDisplayLabel(module);
  }

  // 部品の式ごとの「共通の部品に結ぶ…」（IK-1277）。外へ出す式・成員の式だけ（多すぎる列挙を避ける）。
  function moduleLinkListHtml(module) {
    var seen = {};
    var rows = [];
    ((module && module.outputs) || []).concat((module && module.member_equations) || []).forEach(function (item) {
      var id = String((item && item.equation_id) || "");
      if (!id || seen[id] || rows.length >= 8) return;
      seen[id] = true;
      rows.push("<li>" + richText(withoutUnnumberedPrefix(String(item.display_label || ""))) + " " + linkButtonHtml(id) + "</li>");
    });
    if (!rows.length) return "";
    return '<details class="graph-review-paper-ops"><summary>式を共通の部品に結ぶ</summary><ul>' + rows.join("") + "</ul></details>";
  }

  function moduleEquationIds(module) {
    var ids = [];
    ["outputs", "inputs", "foundation", "member_equations"].forEach(function (key) {
      ((module && module[key]) || []).forEach(function (item) {
        var id = String((item && item.equation_id) || "");
        if (id && ids.indexOf(id) < 0) ids.push(id);
      });
    });
    return ids;
  }

  // 共通ライブラリとの結び付き（IK-1246）。材料は論文層 DTO の shared_parts（既存の同一性リンクを
  // 読んだもの）だけ。確定と候補を分け、他の論文は題名で挙げる（件数は出さない）。
  function sharedPartsOf(equationId) {
    var data = paperData();
    var table = (data && data.shared_parts && data.shared_parts.equation) || {};
    return table[String(equationId || "")] || [];
  }

  function sharedPartsHtml(equationIds) {
    var seen = {};
    var confirmed = [];
    var candidates = [];
    (equationIds || []).forEach(function (id) {
      sharedPartsOf(id).forEach(function (part) {
        if (!part || seen[part.entry_id]) return;
        seen[part.entry_id] = true;
        (part.status === "confirmed" ? confirmed : candidates).push(part);
      });
    });
    if (!confirmed.length && !candidates.length) return "";
    function line(part) {
      var others = (part.other_documents || []).filter(function (t) { return String(t || "").trim(); });
      var tail = others.length ? " — 他の論文: " + others.map(function (t) { return "『" + esc(t) + "』"; }).join("、") : "";
      if (part.others_hidden) tail += "（閲覧できない論文にもあります）";
      return '<li><span class="graph-review-shared-mark" aria-hidden="true">' + SHARED_PART_GLYPH + "</span>" +
        "共通の部品『" + richText(String(part.name || "")) + "』" + tail + "</li>";
    }
    var html = "";
    if (confirmed.length) {
      html += '<div class="graph-review-paper-subtitle">' + esc(confirmed[0].status_label || "") + "</div><ul>" +
        confirmed.map(line).join("") + "</ul>";
    }
    if (candidates.length) {
      html += '<div class="graph-review-paper-subtitle">' + esc(candidates[0].status_label || "") + "</div><ul>" +
        candidates.map(line).join("") + "</ul>";
    }
    return html;
  }

  function moduleFlowText(inputs, outputs) {
    var from = (inputs || []).filter(function (label) { return String(label || "").trim(); }).join(" , ");
    var to = (outputs || []).filter(function (label) { return String(label || "").trim(); }).join(" , ");
    if (!from && !to) return "";
    return from + " → " + to;
  }

  // 手順の族の絵柄（構成図と同じ表）。表が無い・族が無いときは空（絵柄なしで続ける）。
  function stepIconHtml(family, sizePx) {
    var arch = window.TheoryArchitecture;
    if (!arch || !arch.iconSvg || !String(family || "")) return "";
    return arch.iconSvg(String(family), sizePx);
  }

  // --- 手法のカード（method_cards_design.md §20.4）。カードの描画は method-card.js が正本 ---------

  // 開くボタン。参照（method_card）が無い・MethodCard が読み込まれていないときは何も出さない（MC11）。
  // context は {document_id, step}（任意。手順の行だけが渡す）。
  function methodCardButtonHtml(ref, step) {
    if (!ref || !String(ref.card_key || "") || !window.MethodCard) return "";
    return '<button type="button" class="mc-open-btn" data-method-card-key="' + esc(String(ref.card_key)) + '"' +
      (step ? ' data-method-card-step="' + esc(String(step)) + '"' : "") +
      ' data-ui-anchor="graph-review.method-card" title="手法のカードを開く">' + esc(METHOD_CARD_BUTTON_LABEL) + "</button>";
  }

  // 手順の行にだけ出す型の印（DTO の mark をそのまま。印の表をこの JS に持たない）。
  // 確定・語で決まった型 = 塗り / AI の候補（reading === "candidate"）= 輪郭だけ（§7・MC5）。
  function methodCardMarkHtml(ref) {
    var mark = ref && String(ref.mark || "").trim();
    if (!mark) return "";
    // 名前のある手法の候補の結び付け（link === "candidate"）も輪郭だけ（§22.6）。
    var candidate = String(ref.reading || "") === "candidate" || String(ref.link || "") === "candidate";
    return '<span class="mc-step-mark' + (candidate ? " is-candidate" : "") + '">' + esc(mark) + "</span>";
  }

  // 手順の行の下に付く型の読み取り（§21.5）。文はすべて DTO の文字列。
  function methodKindReadingHtml(member, stepRef) {
    var reading = member && member.kind_reading;
    var parts = [];
    if (reading && String(reading.id || "")) {
      var familyLabel = String(reading.family_label || "").trim();
      var name = String(reading.name || "").trim();
      var what = familyLabel && name && name !== familyLabel ? familyLabel + " › " + name : (familyLabel || name);
      var statusLabel = String(reading.status_label || "").trim();
      var candidate = String(reading.status || "") === "candidate";
      var line = statusLabel && what ? statusLabel + ": " + what : (statusLabel || what);
      if (line) parts.push('<div class="graph-review-kind-line">' + esc(line) + "</div>");
      var quote = String(reading.quote || "").trim();
      if (quote) parts.push('<div class="graph-review-kind-quote">' + richText("“" + quote + "”") + "</div>");
      var analysisLabel = String(reading.analysis_family_label || "").trim();
      if (reading.family_differs && analysisLabel) {
        parts.push('<div class="graph-review-paper-note">' +
          esc(METHOD_KIND_ANALYSIS_PREFIX + analysisLabel + METHOD_KIND_ANALYSIS_SUFFIX) + "</div>");
      }
      var rid = esc(String(reading.id));
      var buttons = "";
      if (candidate) {
        buttons += '<button type="button" class="admin-action-btn graph-review-kind-decide" data-graph-review-kind-decide="approve" ' +
          'data-graph-review-kind-reading="' + rid + '" data-ui-anchor="graph-review.method-kind-decide">確定</button>';
      }
      buttons += '<button type="button" class="admin-action-btn graph-review-kind-decide" data-graph-review-kind-decide="dismiss" ' +
        'data-graph-review-kind-reading="' + rid + '" data-ui-anchor="graph-review.method-kind-decide">見送り</button>';
      parts.push(buttons);
    }
    if (stepRef) {
      parts.push('<button type="button" class="admin-action-btn graph-review-kind-pick" data-graph-review-kind-pick="' +
        esc(stepRef) + '" data-ui-anchor="graph-review.method-kind-pick">' + esc(METHOD_KIND_PICK_LABEL) + "</button>" +
        '<span class="graph-review-kind-pick-slot"></span>');
    }
    if (!parts.length) return "";
    return '<div class="graph-review-kind-reading">' + parts.join("") +
      '<div class="graph-review-kind-status" role="status"></div></div>';
  }

  // 手順の行の名前のある手法（§22.6）。文はすべて DTO の文字列（method_link）。結び付けがあれば
  // 名前・状態・出所・引用と、候補なら [確定] [見送り]。無ければ「結ぶ」と「原案を作る」。
  function methodNameLinkHtml(member, stepRef) {
    var link = member && member.method_link;
    var parts = [];
    if (link && String(link.id || "")) {
      var head = METHOD_NAME_LINE_PREFIX + String(link.name || "").trim();
      var chips = "";
      var statusLabel = String(link.status_label || "").trim();
      var originLabel = String(link.origin_label || "").trim();
      if (statusLabel) chips += ' <span class="graph-review-chip">' + esc(statusLabel) + "</span>";
      if (originLabel) chips += ' <span class="graph-review-chip">' + esc(originLabel) + "</span>";
      parts.push('<div class="graph-review-name-line">' + richText(head) + chips + "</div>");
      var quote = String(link.quote || "").trim();
      // 引用が式そのもの（\begin で始まる）のときは数式として描く。文の引用はそのまま。
      if (quote && quote.indexOf("\\begin") === 0 && quote.indexOf("$") < 0) quote = "$" + quote + "$";
      if (quote) parts.push('<div class="graph-review-kind-quote">' + richText("“" + quote + "”") + "</div>");
      if (String(link.status || "") === "candidate") {
        var lid = esc(String(link.id));
        parts.push(
          '<button type="button" class="admin-action-btn graph-review-name-decide" data-graph-review-name-decide="confirm" ' +
            'data-graph-review-name-link="' + lid + '" data-ui-anchor="graph-review.method-name-decide">確定</button>' +
          '<button type="button" class="admin-action-btn graph-review-name-decide" data-graph-review-name-decide="reject" ' +
            'data-graph-review-name-link="' + lid + '" data-ui-anchor="graph-review.method-name-decide">見送り</button>');
      }
    } else if (stepRef) {
      var family = esc(String((member && member.family) || ""));
      parts.push(
        '<button type="button" class="admin-action-btn graph-review-name-pick" data-graph-review-name-pick="' + esc(stepRef) +
          '" data-graph-review-name-family="' + family + '" data-ui-anchor="graph-review.method-name-pick">' +
          esc(METHOD_NAME_PICK_LABEL) + "</button>" +
        '<button type="button" class="admin-action-btn graph-review-name-draft" data-graph-review-name-draft="' + esc(stepRef) +
          '" data-ui-anchor="graph-review.method-name-draft">' + esc(METHOD_NAME_DRAFT_LABEL) + "</button>" +
        '<span class="graph-review-name-pick-slot"></span>');
    }
    if (!parts.length) return "";
    var notice = state.methodNameNotice;
    var statusHtml = "";
    if (notice && stepRef && notice.step === stepRef) {
      statusHtml = '<div class="graph-review-name-status' + (notice.kind ? " is-" + esc(notice.kind) : "") +
        '" role="status">' + esc(notice.text) + "</div>";
    } else {
      statusHtml = '<div class="graph-review-name-status" role="status"></div>';
    }
    return '<div class="graph-review-name-link" data-graph-review-name-step="' + esc(stepRef || "") + '">' +
      parts.join("") + statusHtml + "</div>";
  }

  function wireMethodCardButtons(container) {
    if (!container || !window.MethodCard) return;
    var buttons = container.querySelectorAll("[data-method-card-key]");
    for (var i = 0; i < buttons.length; i++) {
      buttons[i].addEventListener("click", function (e) {
        e.stopPropagation();
        var key = this.getAttribute("data-method-card-key");
        var step = this.getAttribute("data-method-card-step") || "";
        var context = step && state.documentId ? { document_id: state.documentId, step: step } : null;
        window.MethodCard.open({ card_key: key }, context);
      });
    }
  }

  // 工程: 絵柄 + ラベル（ラベルはサーバの process_icons。無ければ従来の動詞の列）。
  function processStepsHtml(icons, verbs) {
    var list = (icons || []).filter(function (item) {
      return item && String(item.family || "") && String(item.label || "").trim();
    });
    if (list.length && window.TheoryArchitecture) {
      return '<div class="graph-review-arch-steps">' + list.map(function (item) {
        var hit = state.selectedModuleFamily && String(item.family) === state.selectedModuleFamily ? " is-family-hit" : "";
        return '<span class="graph-review-arch-step' + hit + '">' + stepIconHtml(item.family, 18) +
          "<span>" + esc(String(item.label)) + "</span>" + methodCardButtonHtml(item.method_card) + "</span>";
      }).join('<span class="graph-review-arch-step-sep">→</span>') + "</div>";
    }
    var plainVerbs = (verbs || []).filter(function (verb) { return String(verb || "").trim(); });
    return plainVerbs.length ? '<div class="graph-review-paper-flow">' + esc(plainVerbs.join(" → ")) + "</div>" : "";
  }

  // --- 論文での該当箇所（§6.2）。論文層 DTO の突き合わせだけで組む -----------------------

  function paperSectionIndex() {
    var data = paperData();
    var sections = (data && data.paper && data.paper.sections) || [];
    var index = { rank: {}, folded: {}, titles: {}, pages: {}, sections: sections };
    var displayTitles = paperSectionTitles();
    sections.forEach(function (section, position) {
      var sid = String((section && section.section_id) || "");
      if (!sid) return;
      index.rank[sid] = position;
      index.titles[sid] = displayTitles[sid] || String(section.title || "").trim();
      index.pages[sid] = paperPageLabel(section.page_start, section.page_end);
      (section.folded_section_ids || []).forEach(function (foldedId) {
        index.folded[String(foldedId)] = sid;
      });
    });
    return index;
  }

  // spec = {nodeIds: [論文層のノード ID], equations: [{equation_id, display_label}]}
  function moduleLocationRows(spec) {
    var index = paperSectionIndex();
    var rows = {};
    var order = [];
    function rowFor(sectionId) {
      var host = index.folded[sectionId] || sectionId;
      if (!host || index.rank[host] === undefined) return null; // 論文層が解決した章だけ（AD5）
      if (!rows[host]) {
        rows[host] = { sectionId: host, labels: [], seenLabel: {}, eqIds: {}, quotes: [], seenQuote: {} };
        order.push(host);
      }
      return rows[host];
    }
    function addEquation(sectionId, equationId, label) {
      var row = rowFor(sectionId);
      if (!row) return;
      if (equationId) row.eqIds[equationId] = true;
      if (label && !row.seenLabel[label]) {
        row.seenLabel[label] = true;
        row.labels.push({ display_label: label });
      }
    }
    ((spec && spec.nodeIds) || []).forEach(function (nodeId) {
      var entry = paperNodeEntry(nodeId);
      if (!entry) return;
      (entry.sections || []).forEach(function (section) { rowFor(String((section && section.section_id) || "")); });
      paperEntryEquations(entry).forEach(function (item) {
        addEquation(String(item.section_id || ""), String(item.equation_id || ""), String(item.display_label || ""));
      });
      (entry.evidence || []).forEach(function (item) {
        var row = rowFor(String((item && item.section_id) || ""));
        var text = String((item && item.text) || "").trim();
        if (!row || !text || row.seenQuote[text]) return;
        row.seenQuote[text] = true;
        row.quotes.push(text);
      });
    });
    ((spec && spec.equations) || []).forEach(function (ref) {
      var equationId = String((ref && ref.equation_id) || "");
      if (!equationId) return;
      index.sections.forEach(function (section) {
        (section.equations || []).forEach(function (item) {
          if (String(item.equation_id || "") !== equationId) return;
          addEquation(String(section.section_id || ""), equationId,
            String(item.display_label || (ref && ref.display_label) || ""));
        });
      });
    });
    // 式が実際に在る章を先に（IK-1413）。同じ側の中は論文の順。
    order.sort(function (a, b) {
      var ea = Object.keys(rows[a].eqIds).length ? 0 : 1;
      var eb = Object.keys(rows[b].eqIds).length ? 0 : 1;
      return ea !== eb ? ea - eb : index.rank[a] - index.rank[b];
    });
    return order.map(function (sid) {
      var row = rows[sid];
      row.title = index.titles[sid] || "（無題の章）";
      row.page = index.pages[sid] || "";
      return row;
    });
  }

  function moduleLocationBlock(spec) {
    if (state.paperLayerError) {
      return moduleBlock(MODULE_LOCATION_HEADING, paperFactLine(state.paperLayerError));
    }
    var data = paperData();
    if (!data) return moduleBlock(MODULE_LOCATION_HEADING, paperFactLine(MODULE_LOCATION_LOADING_TEXT));
    if (data.available === false) {
      return moduleBlock(MODULE_LOCATION_HEADING, paperFactLines(data.facts, PAPER_UNAVAILABLE_TEXT));
    }
    var rows = moduleLocationRows(spec);
    state.paperLocations = rows;
    if (!rows.length) return moduleBlock(MODULE_LOCATION_HEADING, paperFactLine(MODULE_LOCATION_NONE_TEXT));
    var quotesLeft = MODULE_LOCATION_QUOTE_MAX;
    var html = rows.map(function (row, position) {
      var quotes = "";
      row.quotes.forEach(function (text) {
        if (quotesLeft <= 0) return;
        quotesLeft -= 1;
        quotes += '<blockquote class="graph-review-paper-quote">' + richText(text) + "</blockquote>";
      });
      return '<div class="graph-review-paper-loc-row">' +
        '<div class="graph-review-paper-loc-head"><span class="graph-review-paper-strong">' + richText(row.title) + "</span>" +
          (row.page ? '<span class="graph-review-paper-page">' + esc(row.page) + "</span>" : "") + "</div>" +
        paperStaticChips(row.labels) + quotes +
        '<button type="button" class="admin-action-btn graph-review-paper-loc-open" ' +
          'data-graph-review-paper-loc="' + position + '" data-ui-anchor="graph-review.module-paper-location">' +
          esc(MODULE_LOCATION_OPEN_LABEL) + "</button></div>";
    }).join("");
    return moduleBlock(MODULE_LOCATION_HEADING, html);
  }

  // 左ペインを「論文の順」へ切り替え、その章まで送って強調する。選択中の部品と右ペインは残す。
  // ページ全体を動かさないよう、アウトラインの容器の scrollTop だけを動かす。
  function openPaperLocation(position) {
    var row = state.paperLocations[position];
    if (!row) return;
    var equationIds = {};
    Object.keys(row.eqIds).forEach(function (id) { equationIds[id] = true; });
    showPaperSection(row.sectionId, equationIds);
  }

  // 章 ID で論文の順のその章へ送り、強調する（見出しの文字列では引かない — IK-1413）。
  function showPaperSection(sectionId, equationIds) {
    state.paperHighlight = { sectionId: String(sectionId || ""), equationIds: equationIds || {} };
    setView("paper");
    renderPaperOutline(); // すでに論文の順だったときも強調を反映する
    var container = document.getElementById("graph-review-paper");
    if (!container) return;
    var targets = container.querySelectorAll("[data-graph-review-section-id]");
    for (var i = 0; i < targets.length; i++) {
      if (targets[i].getAttribute("data-graph-review-section-id") !== String(sectionId || "")) continue;
      if (targets[i].tagName === "DETAILS") targets[i].open = true; // 畳まれた章に飛んだら開く
      targets[i].querySelectorAll("details.graph-review-paper-ops").forEach(function (d) { d.open = true; });
      var delta = targets[i].getBoundingClientRect().top - container.getBoundingClientRect().top;
      container.scrollTop = container.scrollTop + delta - 8;
      return;
    }
  }

  function moduleMembersHtml(members) {
    var rows = (members || []).map(function (member) {
      if (!member) return "";
      var op = String(member.operation_label || "").trim() || "（操作名なし）";
      var flow = moduleFlowText(member.input_labels, member.output_labels);
      var text = flow ? op + "： " + flow : op;
      var nodeIds = (member.node_ids || []).filter(function (id) { return String(id || "").trim(); });
      var familyHit = state.selectedModuleFamily && String(member.family || "") === state.selectedModuleFamily
        ? " is-family-hit" : "";
      var icon = stepIconHtml(member.family, 16);
      var cardRef = member.method_card || null;
      var mark = methodCardMarkHtml(cardRef);
      var stepRef = String(((member.step_refs || [])[0]) || "");
      var validStep = stepRef.indexOf(":") > 0 ? stepRef : "";
      var cardBtn = methodCardButtonHtml(cardRef, validStep);
      var kindHtml = methodKindReadingHtml(member, validStep) + methodNameLinkHtml(member, validStep);
      if (!nodeIds.length) {
        return '<li><span class="graph-review-paper-chip is-static' + familyHit + '">' + icon + mark + richText(text) +
          "</span>" + cardBtn + kindHtml + "</li>";
      }
      return '<li><button type="button" class="graph-review-paper-chip graph-review-module-member' + familyHit + '" ' +
        'data-graph-review-module-member="' + esc(String(nodeIds[0])) + '" ' +
        'data-ui-anchor="graph-review.module-member">' + icon + mark + richText(text) + "</button>" + cardBtn + kindHtml + "</li>";
    }).join("");
    return rows ? '<ul class="graph-review-module-members">' + rows + "</ul>" : "";
  }

  function moduleInnerHtml(parentKey) {
    var inner = innerModulesOf(parentKey);
    if (!inner.length) return "";
    return inner.map(function (module) {
      var verbs = (module.process_verbs || []).join(" → ");
      return '<div class="graph-review-paper-item">' +
        '<div class="graph-review-paper-item-head"><span class="graph-review-paper-strong">' +
          richText(moduleDisplayLabel(module)) + "</span>" +
          (String(module.subtitle || "").trim()
            ? ' <span class="graph-review-chip">' + richText(String(module.subtitle)) + "</span>" : "") +
          "</div>" +
        (verbs ? '<div class="graph-review-paper-note">' + esc(verbs) + "</div>" : "") +
        moduleBlock("外から受ける式", moduleEquationChips(module.inputs)) +
        moduleBlock("外へ出す式", moduleEquationChips(module.outputs)) +
        "</div>";
    }).join("");
  }

  // 同じ構造のモジュールを持つ論文（GET .../theory-modules/related。§13.7 / §13.9）。
  // 教材ごとに 1 回だけ取得し、別教材の遅延応答は破棄する。失敗しても区画ごと出さない
  // だけで、モジュール図・承認操作は止めない（fail-soft）。
  function loadRelatedModules() {
    if (state.relatedModulesRequested) return;
    var documentId = state.documentId;
    if (!documentId) return;
    state.relatedModulesRequested = true;
    deps.apiFetch("/admin/documents/" + encodeURIComponent(documentId) + "/theory-modules/related")
      .then(function (res) {
        if (!res.ok) throw new Error("related unavailable");
        return res.json();
      })
      .then(function (data) {
        if (state.documentId !== documentId) return; // 別教材へ切替済みの遅延応答は破棄
        state.relatedModules = data || {};
        state.relatedModulesFailed = false;
        if (state.moduleView) renderDetail();
      })
      .catch(function () {
        if (state.documentId !== documentId) return;
        state.relatedModules = null;
        state.relatedModulesFailed = true;
        if (state.moduleView) renderDetail();
      });
  }

  function relatedEntryFor(module) {
    var data = state.relatedModules;
    var list = (data && Array.isArray(data.modules)) ? data.modules : [];
    var wanted = String((module && module.module_key) || "");
    if (!wanted) return null;
    for (var i = 0; i < list.length; i++) {
      if (list[i] && String(list[i].module_key || "") === wanted) return list[i];
    }
    return null;
  }

  // 近い構造（§22 B）。表示専用・同一性の候補ではない。このモジュールのラベルに一致する対だけを
  // ラベルの列挙で描く（数・指紋は描かない）。
  function nearStructureHtml(module, data) {
    var pairs = Array.isArray(data.near_structure) ? data.near_structure : [];
    if (!pairs.length) return "";
    var wanted = String(module.module_key || "");
    var lines = [];
    pairs.forEach(function (pair) {
      if (!pair) return;
      if (!wanted || String(pair.seed_module_key || "") !== wanted) return;
      var ops = (pair.shared_operation_labels || []).filter(function (op) { return String(op || "").trim(); });
      // 題名がファイル名のまま・arXiv の題名を表示している / 未取得の事実（§22.4・サーバの文面）。
      var titleNote = pair.peer_document_title_note ? "（" + esc(String(pair.peer_document_title_note)) + "）" : "";
      // 結んだ手がかり（IK-1247）: 共有する記号と、同じ形の式を共有するか（サーバが要求した根拠）。
      var symbols = (pair.shared_symbol_labels || []).filter(function (sym) { return String(sym || "").trim(); });
      var anchors = [];
      if (symbols.length) anchors.push("共通する記号: " + richText(symbols.join("、")));
      if (pair.shares_equation_form) anchors.push(esc(NEAR_STRUCTURE_SAME_FORM_TEXT));
      lines.push("<li>" + esc(String(pair.peer_document_title || "")) + titleNote + " — " +
        richText(String(pair.peer_module_label || "")) +
        (anchors.length ? "（" + anchors.join("・") + "）" : "") +
        (ops.length ? "（共通する工程: " + esc(ops.join("・")) + "）" : "") + "</li>");
    });
    if (!lines.length) return "";
    return '<div class="graph-review-paper-note">' + esc(String(data.near_structure_note || "")) + "</div>" +
      "<ul>" + lines.join("") + "</ul>";
  }

  // タイトルの列挙とサーバの事実文だけを描く（数・指紋・status・module_key は描かない）。
  // 取得前・失敗時・内側のまとまりでは何も描かない。列挙も事実文も無ければ区画を出さない
  // （閉世界の言明を足さない）。
  function relatedModulesHtml(module, notes) {
    if (!module || String(module.level || "outer") === "inner") return "";
    if (state.relatedModulesFailed) return "";
    var data = state.relatedModules;
    if (!data) return "";
    var facts = (data.facts || []).filter(function (fact) { return String(fact || "").trim(); });
    if (data.available === false) {
      var unavailableBlock = moduleBlock(MODULE_RELATED_HEADING, paperFactLines(facts, ""));
      if (notes) { notes.push(unavailableBlock); return ""; }
      return unavailableBlock;
    }
    var entry = relatedEntryFor(module);
    var body = "";
    if (!entry) {
      // 相手のないモジュールは DTO の行にならない（区画全体の事実文 1 行で伝える）。
      // 照合したが相手なし = 事実文があればそれだけ・無ければ「見つかっていません」。
      // 照合の対象に入っていない（保存行と対応が取れない）ときだけ対応不能の文を出す。
      var checked = Array.isArray(data.checked_module_keys) ? data.checked_module_keys : null;
      var wanted = String((module && module.module_key) || "");
      var ineligible = Array.isArray(data.ineligible_module_keys) ? data.ineligible_module_keys : [];
      if (checked && checked.indexOf(wanted) >= 0) {
        body = facts.length ? "" : paperFactLine(MODULE_RELATED_NONE_TEXT);
      } else if (ineligible.indexOf(wanted) >= 0) {
        body = paperFactLine(MODULE_RELATED_INELIGIBLE_TEXT);
      } else {
        body = paperFactLine(MODULE_RELATED_UNMATCHED_TEXT);
      }
    } else {
      var titles = [];
      (entry.documents || []).forEach(function (doc) {
        var title = String((doc && doc.title) || "").trim();
        if (title) titles.push(title);
      });
      if (titles.length) {
        body = '<div class="graph-review-paper-note">' + esc(MODULE_RELATED_NOTE) + "</div>" +
          "<ul>" + titles.map(function (title) { return "<li>" + esc(title) + "</li>"; }).join("") + "</ul>";
      } else if (!facts.length) {
        body = paperFactLine(MODULE_RELATED_NONE_TEXT);
      }
    }
    body += paperFactLines(facts, "");
    var nearHtml = nearStructureHtml(module, data);
    body += nearHtml;
    var relatedBlock = moduleBlock(MODULE_RELATED_HEADING, body);
    // 論文のタイトルが 1 つも無く事実文だけのときは、解析上の注記の畳みへ。
    if (notes && !nearHtml && !(entry && (entry.documents || []).length)) { notes.push(relatedBlock); return ""; }
    return relatedBlock;
  }

  // 札の見出しにした文と、その出所（AI による説明の候補 / 解析による要約。どちらも未確認）。
  function moduleHeadlineHtml(module) {
    var text = String((module && module.headline) || "").trim();
    if (!text) return "";
    var source = MODULE_SUMMARY_SOURCE_LABELS[String((module && module.headline_source) || "")] || "";
    return '<div class="graph-review-paper-note">' + esc(text) +
      (source ? ' <span class="graph-review-chip">' + esc(source) + "</span>" : "") + "</div>";
  }

  function moduleDetailHtml(module) {
    var g = gv();
    var backing = String(module.source_backing_status || "");
    var level = String(module.level || "outer") === "inner" ? "内側のまとまり" : MODULE_LAYER_LABEL;
    var stageLabels = [];
    (module.stage_keys || []).forEach(function (key) {
      var label = stageLabelJa(key);
      if (label && stageLabels.indexOf(label) < 0) stageLabels.push(label);
    });
    var html = '<div class="graph-review-detail-head">' +
      '<div class="graph-review-detail-title">' + richText(moduleShortTitle(module)) + "</div>" +
      (String(module.subtitle || "").trim()
        ? '<div class="graph-review-paper-note">' + richText(String(module.subtitle)) + "</div>" : "") +
      moduleHeadlineHtml(module) +
      '<div class="graph-review-detail-chips">' +
        '<span class="graph-review-chip">' + esc(level) + "</span>" +
        (backing ? '<span class="graph-review-chip">' + MODULE_BACKING_CHIP_PREFIX +
          esc(MODULE_BACKING_LABELS[backing] || g.sourceBackingLabel(backing)) + "</span>" : "") +
      "</div></div>";
    var isolated = MODULE_ISOLATED_TEXTS[String(module.isolated_reason || "")];
    if (isolated) html += paperFactLine(isolated);
    html += moduleBlock("工程", processStepsHtml(module.process_icons, module.process_verbs));
    var theoryObject = String(module.theory_object || "").trim();
    html += moduleBlock("理論対象", theoryObject ? '<div class="graph-review-paper-item-body">' + richText(theoryObject) + "</div>" : "");
    html += moduleBlock("含まれる段階", stageLabels.length
      ? paperStaticChips(stageLabels.map(function (label) { return { display_label: label }; }))
      : "");
    html += moduleBlock("外から受ける式", moduleEquationChips(module.inputs));
    html += moduleBlock("外へ出す式", moduleEquationChips(module.outputs));
    html += moduleBlock("共通に使う式", moduleEquationChips(module.foundation));
    html += memberEquationsHtml(module.member_equations);
    html += moduleBlock(SHARED_PARTS_HEADING, sharedPartsHtml(moduleEquationIds(module)) + moduleLinkListHtml(module));
    var claims = (module.required_claims || []).filter(function (claim) {
      return claim && String(claim.text || "").trim();
    });
    // DTO の assumption_ids は名前に反して前提の本文（derivation_chain の記録を200字で
    // 丸めたもの）なので、主張と並べて本文として出す（ID ではないので TM10 に触れない）。
    // 出所の種別（本文の主張 / 式から組んだ文 / 図の注記 / 推測で補った前提）をサーバの
    // origin_label のまま添える（第 14 周: 合成文・推測文が本文の前提と区別なく並んでいた）。
    var premiseItems = claims.map(function (claim) {
      return { text: String(claim.text), origin: String(claim.origin_label || "") };
    });
    var seenPremise = premiseItems.map(function (item) { return item.text; });
    var assumptionRows = Array.isArray(module.assumptions) ? module.assumptions
      : (module.assumption_ids || []).map(function (text) { return { text: text, origin_label: "" }; });
    assumptionRows.forEach(function (row) {
      var value = String((row && row.text) || "").trim();
      if (value && seenPremise.indexOf(value) < 0) {
        seenPremise.push(value);
        premiseItems.push({ text: value, origin: String((row && row.origin_label) || "") });
      }
    });
    html += moduleBlock("要求される前提", premiseItems.length
      ? "<ul>" + premiseItems.map(function (item) {
          return "<li>" + richText(item.text) +
            (item.origin ? ' <span class="graph-review-chip">' + esc(item.origin) + "</span>" : "") + "</li>";
        }).join("") + "</ul>"
      : "");
    var components = (module.components_for_comparison || []).filter(function (item) {
      return item && String(item.name || "").trim();
    });
    html += moduleBlock(MODULE_COMPARISON_HEADING, components.length
      ? '<div class="graph-review-paper-note">部品の原案との照合用に並べています（一致の判定はしていません）。</div>' +
        "<ul>" + components.map(function (item) { return "<li>" + richText(String(item.name)) + "</li>"; }).join("") + "</ul>"
      : "");
    html += moduleBlock("内側のまとまり", moduleInnerHtml(module.module_key));
    html += moduleBlock("中の手順（押すと式の詳細でそのノードへ移ります）", moduleMembersHtml(module.members));
    var memberNodeIds = [];
    (module.members || []).forEach(function (member) {
      ((member && member.node_ids) || []).forEach(function (id) {
        if (String(id || "").trim() && memberNodeIds.indexOf(id) < 0) memberNodeIds.push(id);
      });
    });
    // 成員の手順がグラフのノードと対応づかない教材でも所在を出せるよう、成員の式からも章を引く
    // （式の所在は論文層 paper.sections[].equations が解決した値だけ = AD5）。
    html += moduleLocationBlock({ nodeIds: memberNodeIds, equations: module.member_equations || [] });
    return html;
  }

  // 水色の札は論文の結論として読まれるので、論文層の「導いたこと」を先頭に置く（再構成した文なので出所を添える）。
  function sinkThesisHtml() {
    var data = paperData();
    var paper = (data && data.available !== false && data.paper) || null;
    var text = String((paper && paper.central_thesis && (paper.central_thesis.full_text || paper.central_thesis.text)) || "").trim();
    if (!text) return "";
    return '<div class="graph-review-paper-block"><div class="graph-review-paper-subtitle">' + esc(MODULE_SINK_THESIS_HEADING) +
      ' <span class="graph-review-chip">' + esc(MODULE_SUMMARY_SOURCE_LABEL) + "</span></div>" +
      '<div class="graph-review-paper-item-body">' + richText(text) + "</div></div>";
  }

  function sinkDetailHtml(sink) {
    var html = '<div class="graph-review-detail-head">' +
      '<div class="graph-review-detail-title">' + richText(sinkDisplayLabel(sink)) + "</div>" +
      '<div class="graph-review-detail-chips"><span class="graph-review-chip">結果の吸い込み口</span></div>' +
      "</div>";
    html += paperFactLine("論文全体の結果をまとめる手順です。まとまりの境目を広げないよう、モジュールの中には入れていません。");
    html += sinkThesisHtml();
    if (sink && sink.family) {
      html += moduleBlock("工程", processStepsHtml([{ family: sink.family, label: sink.operation_label,
        method_card: sink.method_card || null }], []));
    }
    var inputChips = paperStaticChips(((sink && sink.input_labels) || []).map(function (label) {
      return { display_label: label };
    }));
    if (inputChips) {
      html += '<details class="graph-review-notes graph-review-sink-inputs"><summary>' + esc(MODULE_SINK_INPUTS_SUMMARY) +
        "</summary>" + inputChips + "</details>";
    }
    html += moduleBlock("結果の式", paperStaticChips(((sink && sink.output_labels) || []).map(function (label) {
      return { display_label: label };
    })));
    html += moduleLocationBlock({ equations: (sink && sink.output_equations) || [] });
    return html;
  }

  // 母線（共通に使う式）の詳細（§6.1）。式の表示ラベル・本文の断片・定義する記号・
  // 使う / 導くモジュールの表示名・論文での該当箇所。内部 ID は描かない。
  function busDetailHtml(foundation) {
    function symbolChip(symbol) {
      var value = String(symbol || "").replace(/\$/g, "").trim();
      return value ? { display_label: "$" + value + "$" } : null;
    }
    function moduleChips(keys) {
      var items = [];
      (keys || []).forEach(function (moduleKey) {
        var module = moduleByKey(moduleKey);
        if (module) items.push({ display_label: moduleDisplayLabel(module) });
      });
      return paperStaticChips(items);
    }
    var label = String((foundation && foundation.display_label) || "").trim();
    var html = '<div class="graph-review-detail-head">' +
      '<div class="graph-review-detail-title">' + MODULE_BUS_HEADING_PREFIX + ": " + richText(label) + "</div>" +
      '<div class="graph-review-detail-chips"><span class="graph-review-chip">共通に使う式</span></div></div>';
    var latex = String((foundation && foundation.latex_snippet) || "").replace(/\$/g, "").trim();
    html += moduleBlock("式", latex ? '<div class="graph-review-paper-item-body">' + richText("$" + latex + "$") + "</div>" : "");
    html += moduleBlock("定義する記号", paperStaticChips(
      ((foundation && foundation.defined_symbols) || []).map(symbolChip).filter(Boolean)));
    html += moduleBlock("導くモジュール", moduleChips(foundation && foundation.producer_module_keys));
    html += moduleBlock("使うモジュール", moduleChips(foundation && foundation.consumer_module_keys));
    html += moduleLocationBlock({
      equations: [{ equation_id: foundation && foundation.equation_id, display_label: label }]
    });
    return html;
  }

  // --- 部品の短い名前（候補 → 確定）---------------------------------------------------

  // 選択中の部品に付いている live な名前（無ければ null）と、サーバが使う part_key。
  function selectedPartInfo(selected) {
    var picked = String(selected || "");
    if (picked.indexOf(MODULE_SINK_PREFIX) === 0) {
      var sink = moduleSinks()[parseInt(picked.slice(MODULE_SINK_PREFIX.length), 10)];
      if (!sink) return null;
      var ids = ((sink.output_equations) || []).map(function (item) { return String((item && item.equation_id) || ""); })
        .filter(Boolean).sort();
      return { name: sink.name || null, partKey: "sink:" + ids.join(",") };
    }
    if (picked.indexOf(MODULE_BUS_PREFIX) === 0) {
      var bus = busFoundationList()[parseInt(picked.slice(MODULE_BUS_PREFIX.length), 10)];
      if (!bus) return null;
      return { name: bus.name || null, partKey: "eq:" + String(bus.equation_id || "") };
    }
    var module = moduleByKey(picked);
    if (!module) return null;
    return { name: module.name || null, partKey: String(module.module_key || "") };
  }

  function partNameStatusLabel(name) {
    if (String(name.origin || "") === "teacher") return PART_NAME_STATUS_LABELS.teacher;
    return PART_NAME_STATUS_LABELS[String(name.status || "")] || "";
  }

  // 詳細ペインの見出しの上の名前の区画。名前が無い部品には [名前を付ける]。
  function moduleNameHtml(selected) {
    var info = selectedPartInfo(selected);
    if (!info) return "";
    var name = info.name;
    var head = "";
    var buttons = "";
    if (name && String(name.text || "").trim()) {
      head = '<span class="graph-review-name-text">' + esc(String(name.text)) + "</span>" +
        ' <span class="graph-review-chip">' + esc(partNameStatusLabel(name)) + "</span>";
      if (String(name.status || "") === "candidate") {
        buttons += '<button type="button" class="admin-action-btn" data-graph-review-name-action="approve">この名前で確定</button>';
      }
      buttons += '<button type="button" class="admin-action-btn" data-graph-review-name-action="rename">直す</button>';
      buttons += '<button type="button" class="admin-action-btn" data-graph-review-name-action="dismiss">見送る</button>';
    } else {
      buttons += '<button type="button" class="admin-action-btn" data-graph-review-name-action="create">名前を付ける</button>';
    }
    return '<div class="graph-review-name-block" data-ui-anchor="graph-review.module-name-edit">' +
      (head ? '<div class="graph-review-name-head">' + head + "</div>" : "") +
      '<div class="graph-review-name-actions">' + buttons + "</div>" +
      '<div class="graph-review-name-form" hidden>' +
        '<input type="text" class="graph-review-name-input" maxlength="40" aria-label="部品の名前">' +
        '<button type="button" class="admin-action-btn" data-graph-review-name-action="save">保存</button>' +
        '<button type="button" class="admin-action-btn" data-graph-review-name-action="cancel">やめる</button>' +
      "</div>" +
      '<div class="graph-review-name-status" role="status"></div></div>';
  }

  function nameBlockStatus(block, message, kind) {
    var el = block && block.querySelector(".graph-review-name-status");
    if (!el) return;
    el.textContent = message || "";
    el.className = "graph-review-name-status" + (kind ? " is-" + kind : "");
  }

  function errorDetailText(res, fallback) {
    return res.json().then(function (body) {
      var detail = body && body.detail;
      return typeof detail === "string" && detail ? detail : fallback;
    }, function () { return fallback; });
  }

  // 名前の操作の後は理論モジュール DTO を取り直し、選択中の部品と視点を保ったまま描き直す。
  function reloadTheoryModulesKeepingView() {
    var documentId = state.documentId;
    return deps.apiFetch("/admin/documents/" + encodeURIComponent(documentId) + "/theory-modules")
      .then(function (res) {
        if (!res.ok) throw new Error(MODULE_ERROR_TEXT);
        return res.json();
      })
      .then(function (data) {
        if (state.documentId !== documentId) return;
        state.theoryModules = data || {};
        state.theoryModulesError = null;
        state.preserveViewOnce = true;
        renderNetwork();
        renderDetail();
      });
  }

  function submitPartName(block, mode, value) {
    var info = selectedPartInfo(state.selectedModuleKey);
    if (!info || state.namesBusy) return;
    var request;
    if (mode === "create") {
      request = deps.apiFetch("/admin/documents/" + encodeURIComponent(state.documentId) + "/theory-modules/names", {
        method: "POST", body: JSON.stringify({ part_key: info.partKey, name: value })
      });
    } else {
      if (!info.name || !info.name.id) return;
      var payload = { action: mode };
      if (mode === "rename") payload.name = value;
      request = deps.apiFetch("/admin/theory-part-names/" + encodeURIComponent(info.name.id), {
        method: "PATCH", body: JSON.stringify(payload)
      });
    }
    state.namesBusy = true;
    nameBlockStatus(block, "送信中…", "info");
    request.then(function (res) {
      if (res.ok) return reloadTheoryModulesKeepingView();
      if (res.status === 403 || res.status === 404) throw new Error(PART_NAME_FORBIDDEN_TEXT);
      return errorDetailText(res, "操作できませんでした。").then(function (message) { throw new Error(message); });
    }).then(function () {
      state.namesBusy = false;
    }).catch(function (err) {
      state.namesBusy = false;
      nameBlockStatus(block, (err && err.message) || "操作できませんでした。", "error");
    });
  }

  function wireNameControls(container) {
    var block = container.querySelector(".graph-review-name-block");
    if (!block) return;
    var form = block.querySelector(".graph-review-name-form");
    var input = block.querySelector(".graph-review-name-input");
    var pending = "";
    function openForm(mode) {
      pending = mode;
      form.hidden = false;
      var info = selectedPartInfo(state.selectedModuleKey);
      input.value = mode === "rename" && info && info.name ? String(info.name.text || "") : "";
      nameBlockStatus(block, "", "");
      try { input.focus(); } catch (e) { /* noop */ }
    }
    block.querySelectorAll("[data-graph-review-name-action]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var action = this.getAttribute("data-graph-review-name-action");
        if (action === "create" || action === "rename") { openForm(action); return; }
        if (action === "cancel") { form.hidden = true; nameBlockStatus(block, "", ""); return; }
        if (action === "save") {
          var text = String(input.value || "").trim();
          if (!text) { nameBlockStatus(block, PART_NAME_EMPTY_TEXT, "error"); return; }
          if (text.length > PART_NAME_MAX_CHARS) { nameBlockStatus(block, PART_NAME_TOO_LONG_TEXT, "error"); return; }
          submitPartName(block, pending, text);
          return;
        }
        submitPartName(block, action, "");
      });
    });
    input.addEventListener("input", function () {
      nameBlockStatus(block, String(input.value || "").trim().length > PART_NAME_MAX_CHARS ? PART_NAME_TOO_LONG_TEXT : "",
        "error");
    });
  }

  // ツールバーの「名前の候補を作る」は理論モジュール図を見ているときだけ出す。
  function renderNamesButton() {
    var btn = document.getElementById("graph-review-module-names-propose");
    if (!btn) return;
    btn.hidden = !(state.moduleView && state.view === "graph" && moduleMapAvailable());
    btn.disabled = !!state.namesBusy;
    renderMethodKindsButton();
  }

  // 「手法の型を読み取る」は「名前の候補を作る」と同じ条件で出す（理論モジュール図を見ているときだけ）。
  function renderMethodKindsButton() {
    var btn = document.getElementById("graph-review-method-kinds-propose");
    if (!btn) return;
    btn.hidden = !(state.moduleView && state.view === "graph" && moduleMapAvailable());
    btn.disabled = !!state.kindsBusy;
    renderMethodCatalogButton();
  }

  // 「手法の一覧」は「手法の型を読み取る」と同じ条件で出す。MethodCard が無ければ出さない（MC11）。
  function renderMethodCatalogButton() {
    var btn = document.getElementById("graph-review-method-catalog");
    if (!btn) return;
    btn.hidden = !(state.moduleView && state.view === "graph" && moduleMapAvailable() &&
      window.MethodCard && window.MethodCard.openCatalog);
  }

  function openMethodCatalog() {
    if (!window.MethodCard || !window.MethodCard.openCatalog) return;
    window.MethodCard.openCatalog();
  }

  // 結果は応答の facts（事実文）だけを出す。件数・coverage の数値は画面に出さない（MC7）。
  function proposeMethodKinds() {
    if (state.kindsBusy || !state.documentId) return;
    if (!window.confirm(METHOD_KINDS_PROPOSE_CONFIRM)) return;
    var documentId = state.documentId;
    state.kindsBusy = true;
    renderMethodKindsButton();
    setStatus("graph-review-graph-status", METHOD_KINDS_PROPOSING_TEXT, "info");
    deps.apiFetch("/admin/documents/" + encodeURIComponent(documentId) + "/method-kinds/propose", {
      method: "POST", body: "{}"
    }).then(function (res) {
      if (res.ok) {
        return res.json().then(function (body) {
          var facts = ((body && body.facts) || []).filter(function (fact) { return String(fact || "").trim(); });
          var status = String((body && body.status) || "");
          var kind = status === "failed" ? "error" : (status === "skipped" ? "info" : "success");
          var message = facts.length ? facts.join(" ") : (status === "failed" ? METHOD_KINDS_FAILED_TEXT : METHOD_KINDS_DONE_TEXT);
          return reloadTheoryModulesKeepingView().then(function () {
            setStatus("graph-review-graph-status", message, kind);
          });
        });
      }
      if (res.status === 403 || res.status === 404) throw new Error(METHOD_KIND_FORBIDDEN_TEXT);
      return errorDetailText(res, METHOD_KINDS_FAILED_TEXT).then(function (message) { throw new Error(message); });
    }).then(function () {
      state.kindsBusy = false;
      renderMethodKindsButton();
    }).catch(function (err) {
      state.kindsBusy = false;
      renderMethodKindsButton();
      setStatus("graph-review-graph-status", (err && err.message) || METHOD_KINDS_FAILED_TEXT, "error");
    });
  }

  function kindStatus(block, message, kind) {
    var el = block && block.querySelector(".graph-review-kind-status");
    if (!el) return;
    el.textContent = message || "";
    el.className = "graph-review-kind-status" + (kind ? " is-" + kind : "");
  }

  // 確定・見送り・手で付ける の共通の後始末: 成功なら DTO を取り直し、失敗は detail の事実文を行の下に出す。
  function submitMethodKind(block, request) {
    if (state.kindsBusy) return;
    state.kindsBusy = true;
    renderMethodKindsButton();
    kindStatus(block, "送信中…", "info");
    request.then(function (res) {
      if (res.ok) return reloadTheoryModulesKeepingView();
      if (res.status === 403) throw new Error(METHOD_KIND_FORBIDDEN_TEXT);
      return errorDetailText(res, METHOD_KIND_DECIDE_FAILED_TEXT).then(function (message) { throw new Error(message); });
    }).then(function () {
      state.kindsBusy = false;
      renderMethodKindsButton();
    }).catch(function (err) {
      state.kindsBusy = false;
      renderMethodKindsButton();
      kindStatus(block, (err && err.message) || METHOD_KIND_DECIDE_FAILED_TEXT, "error");
    });
  }

  function decideMethodKind(block, readingId, action) {
    if (!readingId) return;
    submitMethodKind(block, deps.apiFetch("/admin/method-step-kinds/" + encodeURIComponent(readingId), {
      method: "PATCH", body: JSON.stringify({ action: action })
    }));
  }

  function pickMethodKind(block, stepRef, cardKey) {
    if (!stepRef || !cardKey || !state.documentId) return;
    submitMethodKind(block, deps.apiFetch("/admin/documents/" + encodeURIComponent(state.documentId) + "/method-kinds", {
      method: "POST", body: JSON.stringify({ step: stepRef, card_key: cardKey })
    }));
  }

  function loadMethodCatalog() {
    if (state.methodCatalog) return Promise.resolve(state.methodCatalog);
    return deps.apiFetch("/admin/method-cards").then(function (res) {
      if (!res.ok) throw new Error(METHOD_KIND_CATALOG_FAILED_TEXT);
      return res.json();
    }).then(function (data) {
      state.methodCatalog = data || {};
      return state.methodCatalog;
    });
  }

  // 族 → 型の select（optgroup = 族。先頭は族だけで付ける項目）。名前・印は一望の DTO の文字列。
  function methodKindSelect(catalog) {
    var select = document.createElement("select");
    select.className = "graph-review-kind-select";
    select.setAttribute("data-ui-anchor", "graph-review.method-kind-pick");
    var placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = METHOD_KIND_PICK_PLACEHOLDER;
    select.appendChild(placeholder);
    ((catalog && catalog.groups) || []).forEach(function (group) {
      ((group && group.families) || []).forEach(function (family) {
        var ref = family && family.card_ref;
        if (!ref || !String(ref.card_key || "")) return;
        var optgroup = document.createElement("optgroup");
        optgroup.label = String(ref.name || "");
        var familyOption = document.createElement("option");
        familyOption.value = String(ref.card_key);
        familyOption.textContent = String(ref.name || "") + " " + METHOD_KIND_PICK_FAMILY_ONLY;
        optgroup.appendChild(familyOption);
        ((family && family.kinds) || []).forEach(function (kind) {
          if (!kind || !String(kind.card_key || "")) return;
          var option = document.createElement("option");
          option.value = String(kind.card_key);
          var mark = String(kind.mark || "").trim();
          option.textContent = (mark ? mark + " " : "") + String(kind.name || "");
          optgroup.appendChild(option);
        });
        select.appendChild(optgroup);
      });
    });
    return select;
  }

  function wireMethodKindControls(container) {
    container.querySelectorAll("[data-graph-review-kind-decide]").forEach(function (btn) {
      btn.addEventListener("click", function (e) {
        e.stopPropagation();
        decideMethodKind(this.closest(".graph-review-kind-reading"),
          this.getAttribute("data-graph-review-kind-reading"), this.getAttribute("data-graph-review-kind-decide"));
      });
    });
    container.querySelectorAll("[data-graph-review-kind-pick]").forEach(function (btn) {
      btn.addEventListener("click", function (e) {
        e.stopPropagation();
        var block = this.closest(".graph-review-kind-reading");
        var slot = block && block.querySelector(".graph-review-kind-pick-slot");
        var stepRef = this.getAttribute("data-graph-review-kind-pick");
        if (!slot) return;
        if (slot.firstChild) { slot.innerHTML = ""; return; } // 2 度押すと閉じる
        kindStatus(block, "", "");
        loadMethodCatalog().then(function (catalog) {
          var select = methodKindSelect(catalog);
          select.addEventListener("change", function () {
            if (this.value) pickMethodKind(block, stepRef, this.value);
          });
          slot.innerHTML = "";
          slot.appendChild(select);
          try { select.focus(); } catch (e2) { /* noop */ }
        }).catch(function (err) {
          kindStatus(block, (err && err.message) || METHOD_KIND_CATALOG_FAILED_TEXT, "error");
        });
      });
    });
  }

  // --- 名前のある手法（method_cards_design.md §22.6） ------------------------------------

  function nameStatus(block, message, kind) {
    var el = block && block.querySelector(".graph-review-name-status");
    if (!el) return;
    el.textContent = message || "";
    el.className = "graph-review-name-status" + (kind ? " is-" + kind : "");
  }

  // 結ぶ・原案・確定・見送り の共通の後始末: 成功なら DTO を取り直して同じ手順の行に事実文を戻し、
  // 失敗はサーバの detail を素通しで行の下に出す（409・422・429 も同じ）。
  function submitMethodName(block, stepRef, request, onOk, pendingText) {
    if (state.methodNameBusy) return;
    state.methodNameBusy = true;
    nameStatus(block, pendingText || "送信中…", "info");
    request.then(function (res) {
      if (res.ok) {
        return res.json().then(function (body) { return body; }, function () { return {}; }).then(function (body) {
          var notice = onOk ? onOk(body || {}) : null;
          state.methodNameNotice = notice ? { step: stepRef, text: notice.text, kind: notice.kind } : null;
          return reloadTheoryModulesKeepingView();
        });
      }
      if (res.status === 403) throw new Error(METHOD_KIND_FORBIDDEN_TEXT);
      return errorDetailText(res, METHOD_NAME_DECIDE_FAILED_TEXT).then(function (message) { throw new Error(message); });
    }).then(function () {
      state.methodNameBusy = false;
      state.methodNameNotice = null;
    }).catch(function (err) {
      state.methodNameBusy = false;
      state.methodNameNotice = null;
      nameStatus(block, (err && err.message) || METHOD_NAME_DECIDE_FAILED_TEXT, "error");
    });
  }

  // 判断は既存の同一性リンクの API（確定 = confirm / 見送り = reject・理由必須）。
  function decideMethodName(block, linkId, action) {
    if (!linkId || (action !== "confirm" && action !== "reject")) return;
    var stepRef = (block && block.getAttribute("data-graph-review-name-step")) || "";
    var payload = {};
    if (action === "reject") {
      var reason = window.prompt(METHOD_NAME_REJECT_PROMPT, "");
      if (reason === null) return;
      reason = String(reason || "").trim();
      if (!reason) { nameStatus(block, METHOD_NAME_REJECT_EMPTY_TEXT, "error"); return; }
      payload.reason = reason;
    }
    submitMethodName(block, stepRef, deps.apiFetch(
      "/admin/deliberation/identity-links/" + encodeURIComponent(linkId) + "/" + action, {
        method: "POST", body: JSON.stringify(payload)
      }), null);
  }

  // 教員が手で結ぶ（サーバ側で確定で入る）。card_key は named: のカードだけ。
  function pickMethodName(block, stepRef, cardKey) {
    if (!stepRef || !cardKey || !state.documentId) return;
    submitMethodName(block, stepRef, deps.apiFetch(
      "/admin/documents/" + encodeURIComponent(state.documentId) + "/method-names", {
        method: "POST", body: JSON.stringify({ step: stepRef, card_key: cardKey })
      }), null);
  }

  // AI の原案（手順 1 つ = AI 1 回）。結果は応答の facts（事実文）だけを出す。
  function draftMethodName(block, stepRef) {
    if (!stepRef || !state.documentId || state.methodNameBusy) return;
    if (!window.confirm(METHOD_NAME_DRAFT_CONFIRM)) return;
    submitMethodName(block, stepRef, deps.apiFetch(
      "/admin/documents/" + encodeURIComponent(state.documentId) + "/method-names/draft", {
        method: "POST", body: JSON.stringify({ step: stepRef })
      }), function (body) {
        var facts = ((body && body.facts) || []).filter(function (fact) { return String(fact || "").trim(); });
        var status = String((body && body.status) || "");
        if (status === "saved") state.methodCatalog = null; // 新しい原案のカードが一望に増える
        var kind = status === "failed" ? "error" : (status === "saved" ? "success" : "info");
        var text = facts.length ? facts.join(" ") : (status === "failed" ? METHOD_NAME_DRAFT_FAILED_TEXT : "");
        return text ? { text: text, kind: kind } : null;
      }, METHOD_NAME_DRAFTING_TEXT);
  }

  // その手順の族の名前のある手法を型ごとに並べた select（optgroup = 型、族直下の手法は族の名前の optgroup）。
  // 名前・印は一望の DTO の文字列。1 つも無ければ null。
  function methodNameSelect(catalog, family) {
    var familyKey = "family:" + String(family || "");
    var famRow = null;
    ((catalog && catalog.groups) || []).forEach(function (group) {
      ((group && group.families) || []).forEach(function (row) {
        if (row && row.card_ref && String(row.card_ref.card_key || "") === familyKey) famRow = row;
      });
    });
    if (!famRow) return null;
    var select = document.createElement("select");
    select.className = "graph-review-name-select";
    select.setAttribute("data-ui-anchor", "graph-review.method-name-pick");
    var placeholder = document.createElement("option");
    placeholder.value = "";
    placeholder.textContent = METHOD_NAME_PICK_PLACEHOLDER;
    select.appendChild(placeholder);
    var any = false;
    function addGroup(label, named) {
      var list = (named || []).filter(function (item) {
        return item && String(item.card_key || "") && item.available !== false;
      });
      if (!list.length) return;
      var optgroup = document.createElement("optgroup");
      optgroup.label = label;
      list.forEach(function (item) {
        var option = document.createElement("option");
        option.value = String(item.card_key);
        var status = String(item.status_label || "").trim();
        option.textContent = String(item.name || "") + (status ? "（" + status + "）" : "");
        optgroup.appendChild(option);
      });
      select.appendChild(optgroup);
      any = true;
    }
    ((famRow.kinds) || []).forEach(function (kind) {
      if (!kind) return;
      var mark = String(kind.mark || "").trim();
      addGroup((mark ? mark + " " : "") + String(kind.name || ""), kind.named);
    });
    addGroup(String(famRow.card_ref.name || ""), famRow.named);
    return any ? select : null;
  }

  function wireMethodNameControls(container) {
    container.querySelectorAll("[data-graph-review-name-decide]").forEach(function (btn) {
      btn.addEventListener("click", function (e) {
        e.stopPropagation();
        decideMethodName(this.closest(".graph-review-name-link"),
          this.getAttribute("data-graph-review-name-link"), this.getAttribute("data-graph-review-name-decide"));
      });
    });
    container.querySelectorAll("[data-graph-review-name-draft]").forEach(function (btn) {
      btn.addEventListener("click", function (e) {
        e.stopPropagation();
        draftMethodName(this.closest(".graph-review-name-link"), this.getAttribute("data-graph-review-name-draft"));
      });
    });
    container.querySelectorAll("[data-graph-review-name-pick]").forEach(function (btn) {
      btn.addEventListener("click", function (e) {
        e.stopPropagation();
        var block = this.closest(".graph-review-name-link");
        var slot = block && block.querySelector(".graph-review-name-pick-slot");
        var stepRef = this.getAttribute("data-graph-review-name-pick");
        var family = this.getAttribute("data-graph-review-name-family");
        if (!slot) return;
        if (slot.firstChild) { slot.innerHTML = ""; return; } // 2 度押すと閉じる
        nameStatus(block, "", "");
        loadMethodCatalog().then(function (catalog) {
          var select = methodNameSelect(catalog, family);
          slot.innerHTML = "";
          if (!select) {
            nameStatus(block, METHOD_NAME_PICK_NONE_TEXT, "info");
            return;
          }
          select.addEventListener("change", function () {
            if (this.value) pickMethodName(block, stepRef, this.value);
          });
          slot.appendChild(select);
          try { select.focus(); } catch (e2) { /* noop */ }
        }).catch(function (err) {
          nameStatus(block, (err && err.message) || METHOD_KIND_CATALOG_FAILED_TEXT, "error");
        });
      });
    });
  }

  function proposePartNames() {
    if (state.namesBusy || !state.documentId) return;
    if (!window.confirm(PART_NAMES_PROPOSE_CONFIRM)) return;
    var documentId = state.documentId;
    state.namesBusy = true;
    renderNamesButton();
    setStatus("graph-review-graph-status", PART_NAMES_PROPOSING_TEXT, "info");
    deps.apiFetch("/admin/documents/" + encodeURIComponent(documentId) + "/theory-modules/names/propose", {
      method: "POST", body: "{}"
    }).then(function (res) {
      if (res.ok) {
        return res.json().then(function (body) {
          var facts = ((body && body.facts) || []).filter(function (fact) { return String(fact || "").trim(); });
          return reloadTheoryModulesKeepingView().then(function () {
            setStatus("graph-review-graph-status", facts.length ? facts.join(" ") : PART_NAMES_DONE_TEXT, "success");
          });
        });
      }
      if (res.status === 403 || res.status === 404) throw new Error(PART_NAME_FORBIDDEN_TEXT);
      return errorDetailText(res, "名前の候補を作れませんでした。").then(function (message) { throw new Error(message); });
    }).then(function () {
      state.namesBusy = false;
      renderNamesButton();
    }).catch(function (err) {
      state.namesBusy = false;
      renderNamesButton();
      setStatus("graph-review-graph-status", (err && err.message) || "名前の候補を作れませんでした。", "error");
    });
  }

  // 何も選んでいないときの「図の読み方」。
  function moduleGuideHtml() {
    return '<div class="graph-review-guide"><div class="graph-review-paper-block-title">' + esc(MODULE_GUIDE_HEADING) +
      "</div><ul>" + MODULE_GUIDE_LINES.map(function (line) { return "<li>" + esc(line) + "</li>"; }).join("") +
      "</ul></div>";
  }

  // 解析上の事実文（件数なし）は畳みの中へ。中身が無ければ何も出さない。
  function moduleNotesHtml(parts) {
    var inner = (parts || []).join("");
    if (!inner) return "";
    return '<details class="graph-review-notes"><summary>' + esc(MODULE_NOTES_SUMMARY) + "</summary>" + inner + "</details>";
  }

  function renderModuleDetail(container) {
    if (state.theoryModulesError) {
      container.innerHTML = paperFactLine(state.theoryModulesError);
      return;
    }
    if (!theoryModulesData()) {
      container.innerHTML = paperFactLine(MODULE_LOADING_TEXT);
      return;
    }
    var facts = moduleFacts();
    if (!moduleMapAvailable()) {
      container.innerHTML = paperFactLines([MODULE_UNAVAILABLE_TEXT].concat(facts), "");
      return;
    }
    var notes = [paperFactLines(facts, "")];
    var key = String(state.selectedModuleKey || "");
    var body = "";
    state.paperLocations = [];
    if (key.indexOf(MODULE_SINK_PREFIX) === 0) {
      var sink = moduleSinks()[parseInt(key.slice(MODULE_SINK_PREFIX.length), 10)];
      if (sink) body = sinkDetailHtml(sink);
    } else if (key.indexOf(MODULE_BUS_PREFIX) === 0) {
      var bus = busFoundationList()[parseInt(key.slice(MODULE_BUS_PREFIX.length), 10)];
      if (bus) body = busDetailHtml(bus);
    } else if (key) {
      var module = moduleByKey(key);
      if (module) body = moduleDetailHtml(module) + relatedModulesHtml(module, notes);
    }
    var notesHtml = moduleNotesHtml(notes);
    if (body) body = moduleNameHtml(key) + body;
    if (!body) {
      container.innerHTML = moduleGuideHtml() + notesHtml;
      return;
    }
    container.innerHTML = body + notesHtml;
    wireNameControls(container);
    wireMethodCardButtons(container);
    wireMethodKindControls(container);
    wireMethodNameControls(container);
    container.querySelectorAll("[data-graph-review-module-member]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        focusModuleMemberStep(this.getAttribute("data-graph-review-module-member"));
      });
    });
    container.querySelectorAll("[data-graph-review-paper-loc]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        openPaperLocation(parseInt(this.getAttribute("data-graph-review-paper-loc"), 10));
      });
    });
  }

  // -------------------------------------------------------------------------
  // ノード詳細ペイン（レビュー専用の投影。語彙は graphView から引く）
  // -------------------------------------------------------------------------

  // 説明（二層説明の contextual）の状態チップ。生の status コードは出さない。
  function explanationChipsHtml(explanation) {
    if (!explanation) return "";
    var statusLabel = EXPLANATION_STATUS_LABELS[String(explanation.status || "")] || "";
    return statusLabel ? '<span class="graph-review-chip">' + esc(statusLabel) + "</span>" : "";
  }

  // 説明の出所（どの要素に付いた説明か）。要素種別の表示名は element-vocab.js が正本で、
  // 引けない種別は出所行ごと出さない（内部 ID・生の element_type を漏らさない）。
  function explanationSourceHtml(element) {
    if (!element || !element.element_type) return "";
    var vocab = window.ElementVocab;
    var typeLabel = vocab && vocab.elementTypeLabel ? vocab.elementTypeLabel(String(element.element_type)) : "";
    if (!typeLabel) return "";
    return '<div class="graph-review-paper-note graph-review-paper-explanation-source">' +
      esc("出所: " + typeLabel + "に付いた説明") + "</div>";
  }

  // 論文側の主張・式の行に付く、その要素自身の説明（DTO の claims[].explanation /
  // equations[].explanation）。ノード全体の「この論文での説明」とは別に、行単位で出す。
  function itemExplanationHtml(explanation) {
    if (!explanation || !String(explanation.body || "").trim()) return "";
    return '<div class="graph-review-paper-item-explanation">' +
      explanationChipsHtml(explanation) +
      '<span class="graph-review-paper-explanation-lead">説明: </span>' +
      richText(String(explanation.body)) + "</div>";
  }

  function collectClaimRefs(node) {
    var ids = [].concat(node.linked_claim_ids || [])
      .concat(node.input_claim_ids || [])
      .concat(node.output_claim_ids || [])
      .concat(node.required_claim_ids || []);
    var seen = {};
    var unique = [];
    ids.forEach(function (id) {
      var key = String(id || "").trim();
      if (key && !seen[key]) { seen[key] = true; unique.push(key); }
    });
    var claimIndex = (state.graph && state.graph.reference_index && state.graph.reference_index.claims) || {};
    return unique.map(function (agentId) {
      var resolved = claimIndex[agentId];
      if (!resolved) {
        // 参照インデックスに無い＝本当に解決できない参照（新契約では稀）。
        return { agent_id: agentId, resolution: "", claim_id: "", text: "", review_status: "" };
      }
      var claimId = String(resolved.claim_id || "");
      // 旧グラフ・旧バックエンドは resolution を持たない。claim_id があれば DB 由来。
      var resolution = String(resolved.resolution || (claimId ? "db" : ""));
      return {
        agent_id: agentId,
        resolution: resolution,
        claim_id: claimId,
        text: resolved.text || "",
        // DB 行を持たない解析由来の claim は review_status を持たない（既定を捏造しない）。
        review_status: claimId ? (resolved.review_status || "teacher_review_required") : "",
        origin: String(resolved.origin || ""),
        support_status: String(resolved.support_status || ""),
        is_atomic: !!resolved.is_atomic,
        parent_claim_id: String(resolved.parent_claim_id || ""),
        parent_review_status: String(resolved.parent_review_status || ""),
      };
    });
  }

  // 根拠 claim 1行分の HTML。
  //
  // 参照インデックスの解決元は2種類ある（設計書 §11 / backend の reference_index）:
  //   - resolution="db"       … theory_claims の行がある。従来どおり承認できる。
  //   - resolution="artifact" … 解析結果（atomic rewrite の細分化 claim / 式から合成した
  //                             claim）にしか存在せず、承認行を持たない。本文は出したうえで
  //                             「未承認（解析結果）」と明示し、元の主張がある場合だけ
  //                             そちらの承認へ導く（GR1: 確定は教員の明示操作のみ）。
  // どちらでも内部 ID（agent_id）は教員 UI に出さない。
  function claimRowHtml(claim) {
    var artifact = claim.resolution === "artifact";
    var chips = [];
    var button = "";
    var note = "";

    if (artifact) {
      chips.push("未承認（解析結果）");
      var originLabel = CLAIM_ORIGIN_LABELS[claim.origin] || "";
      if (originLabel) chips.push(originLabel);
      if (claim.parent_claim_id) {
        chips.push("元の主張: " + reviewStatusLabel(claim.parent_review_status));
        button = '<button type="button" class="admin-action-btn graph-review-claim-approve" data-graph-review-claim="' +
          esc(claim.parent_claim_id) + '" data-ui-anchor="graph-review.claim-approve"' +
          (isApproved(claim.parent_review_status) ? " disabled" : "") + ">元の主張を承認</button>";
      } else {
        note = "解析結果のみの根拠で、承認対象の行はありません。";
      }
    } else if (claim.claim_id) {
      chips.push(reviewStatusLabel(claim.review_status));
      button = '<button type="button" class="admin-action-btn graph-review-claim-approve" data-graph-review-claim="' +
        esc(claim.claim_id) + '" data-ui-anchor="graph-review.claim-approve"' +
        (isApproved(claim.review_status) ? " disabled" : "") + ">承認</button>";
    } else {
      chips.push("未解決");
    }

    var claimText = String(claim.text || "").trim()
      ? richText(claim.text)
      : "未解決の根拠（本文を取得できません）";
    return '<div class="graph-review-claim-row">' +
      '<div class="graph-review-claim-text">' + claimText + "</div>" +
      (note ? '<div class="graph-review-claim-note">' + esc(note) + "</div>" : "") +
      '<div class="graph-review-claim-meta">' +
        chips.map(function (chip) {
          return '<span class="graph-review-chip">' + esc(chip) + "</span>";
        }).join("") +
        button +
      "</div>" +
      "</div>";
  }

  function renderDetail() {
    var container = document.getElementById("graph-review-detail");
    if (!container) return;
    if (state.selectedEquationId && paperEquationBody(state.selectedEquationId)) {
      renderEquationDetail(container);
      return;
    }
    if (!state.graph || (!graphNodes().length && !state.moduleView)) {
      container.innerHTML = '<div class="graph-review-empty">' +
        (state.graph && moduleMapAvailable() ? "「理論モジュール」を押すと、構成図と部品の詳細を見られます。" : "グラフがありません。") +
        "</div>";
      state.detailNotice = null; // 表示先が無くなったので持ち越さない
      return;
    }
    if (state.moduleView) {
      state.detailNotice = null; // モジュールにはレビュー操作が無い
      renderModuleDetail(container);
      return;
    }
    var node = state.selectedNodeId ? nodeById(state.selectedNodeId) : null;
    if (!node) {
      state.detailNotice = null; // 対象ノードが無いので持ち越さない
      var pending = unreviewedNodesInView().length;
      container.innerHTML = '<div class="graph-review-empty">' +
        'ノードを選ぶと、論文側の対応（章・式・引用・図表）と対話が使えます。' +
        '<br>詳細とレビュー操作（承認・却下）も同じ場所に表示されます。' +
        (pending ? "<br>この層の未レビューは " + pending + " 件です。「次の未レビューへ」で順に確認できます。" : "") +
        "</div>";
      return;
    }
    var g = gv();
    var nodeId = g.nodeId(node);
    var status = reviewStatus(node);
    var backing = String(node.source_backing_status || "");
    var reasons = (node.review_reasons || []).map(function (reason) {
      return g.reviewReasonLabel(reason);
    }).filter(Boolean);
    // サーバの読み時射影（theory_components.py）: 承認済みノードの理由は
    // review_reasons_at_analysis へ移り、source_backed の warning は advisory 宣言される。
    // 「要確認の理由」の見出しはレビュー要求のときだけ使う（承認済み・参考メモに使わない）。
    var reasonsAdvisory = !!node.review_reasons_advisory;
    var archivedReasons = (node.review_reasons_at_analysis || []).map(function (reason) {
      return g.reviewReasonLabel(reason);
    }).filter(Boolean);
    // 是正 F6（2026-09-10）: 解析時の警告（出典の欠落など）は承認しても消えない
    // （サーバが退避する）。承認ボタンの隣に事実文として並置し、押す前に「疑う材料」
    // が目に入るようにする。件数バッジは作らない（GR3: 数値を出さない）。承認は
    // 止めない（警告があっても承認ボタンは活性のまま = 弁を増やさない）。
    var analysisWarnings = (node.validation_warnings || []).map(function (w) {
      return String((w && w.message) || "").trim();
    }).filter(Boolean);
    var claims = collectClaimRefs(node);

    var html = "" +
      '<div class="graph-review-detail-head">' +
        '<div class="graph-review-detail-title">' + richText(g.detailHeading(node, nodeId)) + "</div>" +
        '<div class="graph-review-detail-chips">' +
          '<span class="graph-review-chip">' + esc(g.roleLabel(node)) + "</span>" +
          (backing ? '<span class="graph-review-chip">裏付け: ' + esc(g.sourceBackingLabel(backing)) + "</span>" : "") +
          '<span class="graph-review-chip graph-review-chip-status">' + esc(reviewStatusLabel(status)) + "</span>" +
        "</div>" +
      "</div>" +
      (String(node.description || "").trim()
        ? '<div class="graph-review-detail-desc">' + richText(node.description) + "</div>"
        : "") +
      (reasons.length
        ? '<div class="graph-review-detail-reasons' + (reasonsAdvisory ? " graph-review-detail-reasons-advisory" : "") + '">' +
          (reasonsAdvisory ? "解析メモ（参考）: " : "要確認の理由: ") + esc(reasons.join(" / ")) + "</div>"
        : "") +
      (archivedReasons.length
        ? '<div class="graph-review-detail-reasons graph-review-detail-reasons-archived">解析時点のメモ（承認済みのため確認は不要です）: ' +
          esc(archivedReasons.join(" / ")) + "</div>"
        : "") +
      // 是正 F6: 解析時の警告を承認操作の直前に並置する（承認は止めない）。
      (analysisWarnings.length
        ? '<div class="graph-review-detail-reasons graph-review-detail-analysis-warnings">' +
          esc(ANALYSIS_WARNING_HEADING) +
          analysisWarnings.map(function (message) {
            return '<div class="graph-review-detail-analysis-warning">・' + esc(message) + "</div>";
          }).join("") +
          "</div>"
        : "") +
      // 論文での対応（読み時射影。承認状態は変えない — PL1/PL5）。
      paperFacingHtml(nodeId);

    // component 承認・却下（server が最終判定。GR1: 教員の明示操作のみ）。
    // 集約 main ノード（DB UUID でない graph-native ID）は theory_components の行を
    // 持たないため、承認・却下ボタン自体を出さない。
    var reviewable = isDbUuid(nodeId);
    // 「深く検討」は実体要素に解決できるときだけ出す（解決できないノードで押させて
    // サーバ 422 を見せない）。集約ノードでは代表要素を開くことを事実文で明示する。
    var deliberationTarget = deliberationTargetId(node);
    var deliberateBtn = deliberationTarget
      ? '<button type="button" class="admin-action-btn" data-graph-review-action="deliberate" data-ui-anchor="graph-review.open-deliberation">深く検討</button>'
      : "";
    if (reviewable) {
      var approveDisabled = isApproved(status) ? " disabled" : "";
      var rejectDisabled = isRejected(status) ? " disabled" : "";
      html += '<div class="graph-review-detail-actions">' +
        '<button type="button" class="admin-action-btn" data-graph-review-action="approve" data-ui-anchor="graph-review.approve"' + approveDisabled + ">承認</button>" +
        '<button type="button" class="admin-action-btn" data-graph-review-action="reject" data-ui-anchor="graph-review.reject"' + rejectDisabled + ">却下</button>" +
        deliberateBtn +
        "</div>";
    } else {
      html += '<div class="graph-review-empty">このノードは複数の要素を集約した表示用ノードのため、承認・却下は集約元の各要素（式の詳細層のノードや根拠 claim）で行います。' +
        (deliberationTarget
          ? "「深く検討」は集約元の代表要素を開きます。"
          : "集約元の要素を特定できないため、このノードでは「深く検討」を開けません。式の詳細層のノードや根拠 claim から確認してください。") +
        "</div>" +
        (deliberateBtn ? '<div class="graph-review-detail-actions">' + deliberateBtn + "</div>" : "");
    }
    html += '<div id="graph-review-detail-status" class="graph-review-status"></div>';

    if (claims.length) {
      html += '<div class="graph-review-claims"><div class="graph-review-claims-title">根拠 claim</div>' +
        claims.map(claimRowHtml).join("") +
        "</div>";
    }

    container.innerHTML = html;

    container.querySelectorAll("[data-graph-review-action]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var action = this.getAttribute("data-graph-review-action");
        if (action === "approve") reviewComponent(node, "approve");
        else if (action === "reject") reviewComponent(node, "reject");
        else if (action === "deliberate") openDeliberation(node);
      });
    });
    container.querySelectorAll("[data-graph-review-claim]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        approveClaim(this.getAttribute("data-graph-review-claim"));
      });
    });

    // 操作結果は再読み込み後の再描画で消えるため、ここで一度だけ再表示する。
    if (state.detailNotice) {
      setStatus("graph-review-detail-status", state.detailNotice.message, state.detailNotice.kind);
      state.detailNotice = null;
    }
  }

  function openDeliberation(node) {
    if (!window.Deliberation || !window.Deliberation.openElement) return;
    var g = gv();
    var targetId = deliberationTargetId(node);
    if (!targetId) {
      // ボタン自体を出していない経路だが、状態変化と競合した場合も 422 を見せない。
      setStatus("graph-review-detail-status",
        "このノードは実体要素に解決できないため、深く検討を開けません。", "info");
      return;
    }
    window.Deliberation.openElement("theory_component", targetId, {
      documentId: state.documentId,
      title: g.detailHeading(node, g.nodeId(node)),
    });
  }

  // -------------------------------------------------------------------------
  // レビュー確定（既存 API の呼び出しのみ。成功後はサーバの状態で再描画）
  // -------------------------------------------------------------------------

  function reviewComponent(node, action) {
    var componentId = gv().nodeId(node);
    if (!componentId) return;
    setStatus("graph-review-detail-status", action === "approve" ? "承認中..." : "却下中...", "info");
    deps.apiFetch("/admin/theory-components/" + encodeURIComponent(componentId) + "/" + action, {
      method: "POST",
      body: "{}",
    })
      .then(function (res) {
        if (res.ok) return res.json();
        return res.json().then(function (body) {
          var detail = body && body.detail;
          throw new Error(typeof detail === "string" ? detail :
            (action === "approve" ? "承認できませんでした" : "却下できませんでした"));
        }, function () {
          throw new Error(res.status === 404
            ? "このノードは論理要素の行を持たないため、ここでは承認・却下できません。"
            : (action === "approve" ? "承認できませんでした" : "却下できませんでした"));
        });
      })
      .then(function () {
        var message = action === "approve" ? "承認しました" : "却下しました";
        setStatus("graph-review-detail-status", message, "success");
        // 直後の再読み込み → renderDetail() で消えないよう、再表示用に積む。
        state.detailNotice = { message: message, kind: "success" };
        loadGraph(true);
      })
      .catch(function (err) {
        setStatus("graph-review-detail-status", (err && err.message) || "操作に失敗しました", "error");
      });
  }

  function approveClaim(claimId) {
    if (!claimId) return;
    setStatus("graph-review-detail-status", "claim を承認中...", "info");
    deps.apiFetch("/admin/claims/" + encodeURIComponent(claimId) + "/review", {
      method: "POST",
      body: JSON.stringify({ review_status: "teacher_approved" }),
    })
      .then(function (res) {
        if (res.ok) return res.json();
        return res.json().then(function (body) {
          var detail = body && body.detail;
          throw new Error(typeof detail === "string" ? detail : "claim の承認に失敗しました");
        }, function () {
          throw new Error("claim の承認に失敗しました");
        });
      })
      .then(function () {
        setStatus("graph-review-detail-status", "claim を承認しました", "success");
        state.detailNotice = { message: "claim を承認しました", kind: "success" };
        loadGraph(true);
      })
      .catch(function (err) {
        setStatus("graph-review-detail-status", (err && err.message) || "claim の承認に失敗しました", "error");
      });
  }

  // -------------------------------------------------------------------------
  // AI 対話（ノード = W層 sessions API / グラフ全体 = graph-sessions API）
  // -------------------------------------------------------------------------

  function switchChatMode(mode) {
    state.chatMode = mode;
    state.chatMessages = [];
    state.chatAnnotations = [];
    clearNewChatButton();
    renderChatShell();
    // 履歴の復元: セッションが既にあればそのメッセージを流し込む。
    var session = activeSession();
    if (session) {
      state.chatMessages = sessionMessages(session);
      renderChatLog();
    }
  }

  function activeSession() {
    if (state.chatMode === "graph") return state.graphSession;
    return state.nodeSessions[state.selectedNodeId] || null;
  }

  function sessionMessages(session) {
    return ((session && session.messages) || []).filter(function (m) {
      return m && typeof m === "object";
    }).map(function (m) {
      return {
        role: String(m.role || "user"),
        content: String(m.content || ""),
        stance: m.stance ? String(m.stance) : "",
      };
    });
  }

  function renderChatShell() {
    var tabGraph = document.getElementById("graph-review-chat-tab-graph");
    var tabNode = document.getElementById("graph-review-chat-tab-node");
    if (!tabGraph || !tabNode) return;
    tabGraph.className = "graph-review-chat-tab" + (state.chatMode === "graph" ? " is-active" : "");
    tabNode.className = "graph-review-chat-tab" + (state.chatMode === "node" ? " is-active" : "");
    tabNode.disabled = !state.selectedNodeId;
    var input = document.getElementById("graph-review-chat-input");
    if (input) {
      input.placeholder = state.chatMode === "graph"
        ? "このグラフについて質問（例: 裏付けが弱いのはどこですか）"
        : "選択中のノードについて質問（例: この段の根拠は本文のどこですか）";
    }
    renderChatLog();
    renderChatAnnotations();
  }

  function renderChatLog() {
    var log = document.getElementById("graph-review-chat-log");
    if (!log) return;
    if (!state.chatMessages.length) {
      log.innerHTML = '<div class="graph-review-empty">' +
        (state.chatMode === "graph"
          ? "グラフ全体を文脈に AI と検討できます。応答は仮説であり、承認・却下の判断は教員が行います。"
          : "選択中のノードについて AI と検討できます。応答は仮説であり、確定は教員の操作のみです。") +
        "</div>";
      return;
    }
    var bubbles = state.chatMessages.map(function (m) {
      var isAssistant = m.role === "assistant";
      var roleClass = isAssistant ? "assistant" : "user";
      // 学習者の発話は素のエスケープ、AI 応答は本文の数式を数式として出す
      // （生の $\Lambda$ を教員に読ませない。描画は richText = graphView.inlineMathHtml 一本）。
      var body = isAssistant ? richText(m.content) : esc(m.content);
      // 立場ラベルは操作要素ではなく事実の1行（クリックできる要素を増やさない）。
      var stance = isAssistant
        ? '<div class="graph-review-chat-stance">' +
            esc(m.stance || state.chatStanceLabel || STANCE_LABEL_FALLBACK) + "</div>"
        : "";
      return '<div class="graph-review-chat-msg is-' + roleClass + '">' + stance + body + "</div>";
    }).join("");
    // 網羅性の但し書きは本文に書かせず（プロンプト側で禁止）、会話の最後に1枚の
    // ラベルとして置く。承認が進めば自動的に消える（状態からの導出・保存しない）。
    var notes = state.chatMode === "graph" && hasPendingReviewElements()
      ? '<div class="graph-review-chat-notes">' + esc(REVIEW_PENDING_LABEL) + "</div>"
      : "";
    log.innerHTML = bubbles + notes;
    log.scrollTop = log.scrollHeight;
  }

  function renderChatAnnotations() {
    var container = document.getElementById("graph-review-chat-annotations");
    if (!container) return;
    if (!state.chatAnnotations.length) {
      container.innerHTML = "";
      return;
    }
    container.innerHTML = state.chatAnnotations.map(function (annotation) {
      var body = annotation.body || {};
      var bodyText = typeof body === "string" ? body : (body.text || body.summary || JSON.stringify(body));
      var decided = annotation.status !== "candidate";
      var commitBtn = annotation.commit_supported && !decided
        ? '<button type="button" class="admin-action-btn" data-graph-review-annotation-commit="' + esc(annotation.id) + '">確定</button>'
        : "";
      var dismissBtn = !decided
        ? '<button type="button" class="admin-action-btn" data-graph-review-annotation-dismiss="' + esc(annotation.id) + '">却下</button>'
        : "";
      return '<div class="graph-review-annotation">' +
        '<div class="graph-review-annotation-head">AI候補注釈（' + esc(annotation.kind || "") + " / " + esc(annotation.confidence_label || "") + "）</div>" +
        '<div class="graph-review-annotation-body">' + esc(bodyText) + "</div>" +
        (annotation.reason ? '<div class="graph-review-annotation-reason">理由: ' + esc(annotation.reason) + "</div>" : "") +
        '<div class="graph-review-annotation-actions">' + commitBtn + dismissBtn +
          (decided ? '<span class="graph-review-chip">' + esc(annotation.status) + "</span>" : "") +
        "</div>" +
      "</div>";
    }).join("");
    container.querySelectorAll("[data-graph-review-annotation-commit]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        decideAnnotation(this.getAttribute("data-graph-review-annotation-commit"), "commit");
      });
    });
    container.querySelectorAll("[data-graph-review-annotation-dismiss]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        decideAnnotation(this.getAttribute("data-graph-review-annotation-dismiss"), "dismiss");
      });
    });
  }

  function decideAnnotation(annotationId, action) {
    if (!annotationId) return;
    deps.apiFetch("/admin/deliberation/annotations/" + encodeURIComponent(annotationId) + "/" + action, {
      method: "POST",
      body: "{}",
    })
      .then(function (res) {
        if (!res.ok) throw new Error(action === "commit" ? "確定に失敗しました" : "却下に失敗しました");
        return res.json();
      })
      .then(function (data) {
        var updated = data.annotation || {};
        state.chatAnnotations = state.chatAnnotations.map(function (annotation) {
          return annotation.id === annotationId ? Object.assign({}, annotation, updated) : annotation;
        });
        renderChatAnnotations();
      })
      .catch(function (err) {
        setStatus("graph-review-chat-status", (err && err.message) || "操作に失敗しました", "error");
      });
  }

  // mode / nodeKey は呼び出し時にキャプチャした値を使う（セッション作成中にモードや
  // ノードを切り替えても、応答は必ず開始時の対象へ紐づける）。
  function ensureSession(mode, nodeKey, cb) {
    var called = false;
    function done(session) {
      // 二重コールバック防止（cb 内の同期例外が失敗経路を再び呼ばないようにする）。
      if (called) return;
      called = true;
      cb(session);
    }
    var existing = mode === "graph" ? state.graphSession : (state.nodeSessions[nodeKey] || null);
    if (existing) { done(existing); return; }
    if (mode === "graph") {
      var documentId = state.documentId;
      deps.apiFetch("/admin/deliberation/documents/" + encodeURIComponent(documentId) + "/graph-sessions", {
        method: "POST",
        body: "{}",
      })
        .then(function (res) {
          if (res.ok) return res.json();
          return res.json().then(function (body) {
            throw new Error((body && typeof body.detail === "string" && body.detail) || "対話を開始できませんでした");
          }, function () { throw new Error("対話を開始できませんでした"); });
        })
        .then(function (data) {
          state.graphSession = data.session;
          if (isCurrentContext(mode, nodeKey)) {
            state.chatMessages = sessionMessages(data.session);
            renderChatLog();
          }
          done(data.session);
        }, function (err) {
          setStatus("graph-review-chat-status", (err && err.message) || "対話を開始できませんでした", "error");
          done(null);
        });
      return;
    }
    var node = nodeById(nodeKey);
    if (!node) { done(null); return; }
    // 「深く検討」と同じ解決規則（DB UUID → 代表要素の agent 側 ID）。解決できない
    // ノードはリクエストせずに事実文だけ出す（サーバの 422 を待たない）。
    var componentId = deliberationTargetId(node);
    if (!componentId) {
      setStatus("graph-review-chat-status",
        "このノードは論理要素として解決できないため、ノード対話は開始できません。グラフ全体との対話をご利用ください。",
        "info");
      done(null);
      return;
    }
    deps.apiFetch("/admin/deliberation/sessions", {
      method: "POST",
      body: JSON.stringify({
        scope: "document",
        element_type: "theory_component",
        element_id: componentId,
        document_id: state.documentId,
        title: gv().detailHeading(node, gv().nodeId(node)),
      }),
    })
      .then(function (res) {
        if (res.ok) return res.json();
        // 404 / 422 はいずれも「論理要素として解決できない」縮退（サーバの内部文言を素通ししない）。
        var unresolvable = res.status === 404 || res.status === 422;
        return res.json().then(function (body) {
          throw new Error(unresolvable
            ? "このノードは論理要素として解決できないため、ノード対話は開始できません。グラフ全体との対話をご利用ください。"
            : ((body && typeof body.detail === "string" && body.detail) || "対話を開始できませんでした"));
        }, function () {
          throw new Error(unresolvable
            ? "このノードは論理要素として解決できないため、ノード対話は開始できません。グラフ全体との対話をご利用ください。"
            : "対話を開始できませんでした");
        });
      })
      .then(function (data) {
        state.nodeSessions[nodeKey] = data.session;
        done(data.session);
      }, function (err) {
        setStatus("graph-review-chat-status", (err && err.message) || "対話を開始できませんでした", "error");
        done(null);
      });
  }

  // グラフ全体対話の上限（429）に達したときだけ出す再開ボタン。
  function clearNewChatButton() {
    var container = document.getElementById("graph-review-chat-newchat");
    if (container) container.innerHTML = "";
  }

  function renderNewChatButton() {
    var container = document.getElementById("graph-review-chat-newchat");
    if (!container || container.innerHTML) return; // 一度だけ
    container.innerHTML = '<button type="button" class="admin-action-btn" id="graph-review-new-chat" data-ui-anchor="graph-review.new-chat">新しい対話を開始</button>';
    var button = document.getElementById("graph-review-new-chat");
    if (button) button.addEventListener("click", startNewGraphChat);
  }

  function startNewGraphChat() {
    var documentId = state.documentId;
    setStatus("graph-review-chat-status", "新しい対話を開始しています...", "info");
    deps.apiFetch("/admin/deliberation/documents/" + encodeURIComponent(documentId) + "/graph-sessions?force_new=true", {
      method: "POST",
      body: "{}",
    })
      .then(function (res) {
        if (res.ok) return res.json();
        return res.json().then(function (body) {
          throw new Error((body && typeof body.detail === "string" && body.detail) || "新しい対話を開始できませんでした");
        }, function () { throw new Error("新しい対話を開始できませんでした"); });
      })
      .then(function (data) {
        if (state.documentId !== documentId) return; // 別教材へ切替済みの遅延応答は破棄
        state.graphSession = data.session;
        state.chatMessages = [];
        state.chatAnnotations = [];
        clearNewChatButton();
        setStatus("graph-review-chat-status", "", "");
        renderChatLog();
        renderChatAnnotations();
      }, function (err) {
        setStatus("graph-review-chat-status", (err && err.message) || "新しい対話を開始できませんでした", "error");
      });
  }

  // -------------------------------------------------------------------------
  // 画面文脈（assistant_screen_adapter_design.md §4.1 / §5.1）
  //
  // AI 対話へ渡すのは**参照だけ**（SA1）: 選択中の要素の ID・表示モード・見えている
  // ノードの ID と短い題名まで。描画されたテキスト・論文層 DTO の本体（式・引用・
  // 説明の文字列）は渡さない。解決はサーバ側が権限ゲート付きの経路で行う（SA2）。
  // -------------------------------------------------------------------------

  function screenContextTitle(text) {
    var value = String(text == null ? "" : text).trim();
    if (value.length <= SCREEN_CONTEXT_MAX_TITLE_CHARS) return value;
    return value.slice(0, SCREEN_CONTEXT_MAX_TITLE_CHARS);
  }

  // 表示中の層トグル（main / equation_detail / all）→ 契約の語彙（main / detail / all）。
  function screenContextLayer() {
    var layer = String(state.layer || "main");
    if (layer === "equation_detail") return "detail";
    if (layer === "all") return "all";
    return "main";
  }

  function screenContextEntities() {
    if (!state.graph || !gv()) return [];
    var view = gv().filterByLayer(state.graph, state.layer);
    var nodes = (view.nodes || []).slice(0, SCREEN_CONTEXT_MAX_ENTITIES);
    var entities = [];
    nodes.forEach(function (node) {
      var nodeId = gv().nodeId(node);
      if (!nodeId) return;
      entities.push({
        type: "node",
        id: nodeId,
        title: screenContextTitle(gv().detailHeading(node, nodeId)),
      });
    });
    return entities;
  }

  function getScreenContext() {
    var node = state.selectedNodeId ? nodeById(state.selectedNodeId) : null;
    var selection = {
      document_id: String(state.documentId || ""),
      node_id: String(state.selectedNodeId || ""),
      component_id: node ? (deliberationTargetId(node) || null) : null,
      graph_layer: node ? String(node.graph_layer || "main") : "",
    };
    // 手法のカード Phase 4（method_cards_design.md §8.2）: カードを開いていればそのキー（参照）だけを載せる。
    // 本文・DTO は送らない（SA1）。
    var methodCardKey = (window.MethodCard && typeof window.MethodCard.currentCardKey === "function")
      ? String(window.MethodCard.currentCardKey() || "") : "";
    if (methodCardKey) selection.method_card_key = methodCardKey.slice(0, 160);
    return {
      screen: SCREEN_CONTEXT_SCREEN,
      selection: selection,
      view: {
        mode: state.view === "paper" ? "paper" : "graph",
        layer: screenContextLayer(),
      },
      visible_entities: screenContextEntities(),
    };
  }

  function sendChat() {
    var input = document.getElementById("graph-review-chat-input");
    var content = (input && input.value || "").trim();
    if (!content) return;
    sendChatText(content);
  }

  // テキスト送信の中核。入力欄からもハンズフリー音声からも同じ経路を通す。
  // cb(err, replyText) — err.httpStatus は呼び出し側の分岐（429 等）に使う。
  // opts.responseMode = "spoken" のとき、サーバへ読み上げ向けの応答も併せて求め、
  // cb には読み上げ用テキストを渡す（画面のバブルは常に書き言葉の reply）。
  function sendChatText(content, cb, opts) {
    opts = opts || {};
    var responseMode = opts.responseMode ? String(opts.responseMode) : "";
    var finished = false;
    function finish(err, reply) {
      if (finished) return;
      finished = true;
      // 呼び出し側（音声ループ）の失敗を送信経路のエラー扱いにしない。
      try {
        if (typeof cb === "function") cb(err || null, reply || "");
      } catch (e) { /* noop */ }
    }
    if (state.chatBusy) { finish(new Error("応答を作成中です。")); return; }
    content = String(content == null ? "" : content).trim();
    if (!content) { finish(new Error("送信する内容がありません。")); return; }
    var input = document.getElementById("graph-review-chat-input");
    // 送信時点の表示コンテキストを固定する（応答到着までに切り替わっても混線させない）。
    var mode = state.chatMode;
    var nodeKey = state.selectedNodeId;
    var documentId = state.documentId;
    if (mode === "node" && !nodeKey) {
      setStatus("graph-review-chat-status", "ノードが選択されていません。", "error");
      finish(new Error("ノードが選択されていません。"));
      return;
    }
    state.chatBusy = true;
    setStatus("graph-review-chat-status", "AI が応答を作成中...", "info");
    ensureSession(mode, nodeKey, function (session) {
      if (!session) {
        state.chatBusy = false;
        finish(new Error("対話を開始できませんでした"));
        return;
      }
      var path = mode === "graph"
        ? "/admin/deliberation/documents/" + encodeURIComponent(documentId) + "/graph-sessions/" + encodeURIComponent(session.id) + "/messages"
        : "/admin/deliberation/sessions/" + encodeURIComponent(session.id) + "/messages";
      // セッションキャッシュにも積む（タブ往復で表示上の会話が消えないように）。
      session.messages = session.messages || [];
      var userMessage = { role: "user", content: content };
      session.messages.push(userMessage);
      if (isCurrentContext(mode, nodeKey)) {
        state.chatMessages.push(userMessage);
        renderChatLog();
      }
      // 入力欄から送った分だけを消す（音声経路や入力し直しの途中文字を消さない）。
      if (input && input.value.trim() === content) input.value = "";
      // 画面文脈は参照だけを足す（SA1）。ノード対話・グラフ全体対話とも同じボディで、
      // 音声経路もこの関数を通るため自動的に同じものが載る。サーバ側で解決できない・
      // 権限外の参照は静かに落とされる（SA2）ので、送信の成否には影響しない。
      var requestBody = { content: content, screen_context: getScreenContext() };
      // 既定（テキスト送信）はキー自体を載せない。音声ループのときだけ "spoken" を足す。
      if (responseMode) requestBody.response_mode = responseMode;
      deps.apiFetch(path, { method: "POST", body: JSON.stringify(requestBody) })
        .then(function (res) {
          if (res.ok) return res.json();
          var httpStatus = res.status;
          return res.json().then(function (body) {
            var error = new Error((body && typeof body.detail === "string" && body.detail) || "応答の取得に失敗しました");
            error.httpStatus = httpStatus;
            throw error;
          }, function () {
            var error = new Error("応答の取得に失敗しました");
            error.httpStatus = httpStatus;
            throw error;
          });
        })
        .then(function (data) {
          var stanceLabel = data.stance_label ? String(data.stance_label) : "";
          var replyMessage = { role: "assistant", content: data.reply || "", stance: stanceLabel };
          session.messages.push(replyMessage);
          // 表示コンテキストが変わっていたら書き戻しだけで終える（再描画しない）。
          if (isCurrentContext(mode, nodeKey)) {
            if (stanceLabel) state.chatStanceLabel = stanceLabel;
            state.chatMessages.push(replyMessage);
            state.chatAnnotations = (data.annotations || []).concat(state.chatAnnotations);
            renderChatLog();
            renderChatAnnotations();
            setStatus("graph-review-chat-status", data.degraded ? "AI 応答を生成できなかったため縮退応答を表示しています。" : "", data.degraded ? "info" : "");
          }
          // 読み上げには話し言葉版があればそれを渡す（バブルは書き言葉のまま）。
          // 立場ラベルは読み上げない（画面のチップが引き受ける）。
          finish(null, data.spoken || replyMessage.content);
        })
        .catch(function (err) {
          setStatus("graph-review-chat-status", (err && err.message) || "応答の取得に失敗しました", "error");
          // グラフ全体対話が上限に達したときのみ、新しい対話を始める手段を出す
          // （ノード対話は別ノードを選べば別セッションになるため出さない）。
          if (err && err.httpStatus === 429 && mode === "graph" && isCurrentContext(mode, nodeKey)) {
            renderNewChatButton();
          }
          finish(err || new Error("応答の取得に失敗しました"));
        })
        .finally(function () {
          state.chatBusy = false;
        });
    });
  }

  // -------------------------------------------------------------------------
  // ハンズフリー音声対話（エンジンは AdminVoiceChat。ここは配線のみ）
  // 音声からは対話しか行わない。承認・却下は教員のボタン操作だけ（GR1）。
  // -------------------------------------------------------------------------

  function setVoiceStatus(kind, label) {
    var el = document.getElementById("graph-review-voice-status");
    if (!el) return;
    el.textContent = label || "";
    el.className = "graph-review-voice-status" + (kind && kind !== "off" ? " is-" + kind : "");
  }

  function updateVoiceButton() {
    var btn = document.getElementById("graph-review-voice-btn");
    if (!btn) return;
    var active = !!(state.voiceLoop && state.voiceLoop.isActive());
    btn.textContent = active ? "⏹ 音声停止" : "🎤 音声";
    btn.className = "admin-action-btn graph-review-voice-btn" + (active ? " is-active" : "");
  }

  function toggleVoice() {
    if (state.voiceLoop && state.voiceLoop.isActive()) {
      stopVoice("音声対話を終了しました。");
      return;
    }
    startVoice();
  }

  function startVoice() {
    if (!window.AdminVoiceChat || !window.AdminVoiceChat.createLoop) {
      setVoiceStatus("error", "音声対話モジュールを読み込めていないため開始できません。ページを再読み込みしてください。");
      return;
    }
    state.voiceLoop = window.AdminVoiceChat.createLoop({
      transcribe: voiceTranscribe,
      speak: voiceSpeak,
      onUtterance: voiceUtterance,
      onStatus: function (kind, label) {
        setVoiceStatus(kind, label);
        updateVoiceButton();
      },
      onStopped: function () {
        state.voiceLoop = null;
        updateVoiceButton();
      },
    });
    state.voiceLoop.start();
    updateVoiceButton();
  }

  function stopVoice(message) {
    if (state.voicePlayer) {
      try { state.voicePlayer.pause(); } catch (e) { /* noop */ }
      state.voicePlayer = null;
    }
    if (state.voiceLoop) {
      var loop = state.voiceLoop;
      state.voiceLoop = null;
      try { loop.stop(); } catch (e) { /* noop */ }
    }
    updateVoiceButton();
    setVoiceStatus(message ? "error" : "off", message || "");
  }

  // 発話 → 既存のテキスト送信経路（表示・セッション・上限の扱いはテキストと同一）。
  // 音声のときだけ response_mode="spoken" を足し、読み上げには話し言葉版を使う。
  function voiceUtterance(text, done) {
    sendChatText(text, function (err, reply) {
      if (err && err.httpStatus === 429) {
        // 上限に達したら回し続けない（事実文だけを残して終了する）。
        stopVoice("利用の上限に達したため音声対話を終了しました。テキストで続けるか、新しい対話を開始してください。");
        return;
      }
      done(err, reply);
    }, { responseMode: "spoken" });
  }

  // multipart は JSON 前提の apiFetch を通せないため、素の fetch で送る。
  function voiceTranscribe(blob, done) {
    var token = deps.getToken ? deps.getToken() : null;
    var headers = {};
    if (token) headers["Authorization"] = "Bearer " + token;
    var ext = String(blob && blob.type || "").indexOf("mp4") >= 0 ? "mp4" : "webm";
    var form = new FormData();
    form.append("audio", blob, "speech." + ext);
    fetch("/api/admin/deliberation/voice/transcribe?language=ja", {
      method: "POST",
      headers: headers,
      body: form,
    })
      .then(function (res) {
        if (res.ok) return res.json();
        var error = new Error("音声を文字起こしできませんでした");
        error.httpStatus = res.status;
        throw error;
      })
      .then(function (data) { done(null, (data && data.text) || ""); })
      .catch(function (err) { done(err || new Error("音声を文字起こしできませんでした")); });
  }

  function voiceSpeak(text, done) {
    var called = false;
    function finish(err, played) {
      if (called) return;
      called = true;
      state.voicePlayer = null;
      done(err || null, !!played);
    }
    deps.apiFetch("/admin/deliberation/voice/speak", {
      method: "POST",
      body: JSON.stringify({ text: text }),
    })
      .then(function (res) {
        if (res.ok) return res.json();
        var error = new Error("音声を再生できませんでした");
        error.httpStatus = res.status;
        throw error;
      })
      .then(function (data) {
        var audioB64 = (data && data.audio_base64) || "";
        if (!audioB64) { finish(null, false); return; }
        var player = new Audio("data:audio/mp3;base64," + audioB64);
        state.voicePlayer = player;
        player.onended = function () { finish(null, true); };
        player.onerror = function () { finish(null, false); };
        var playing = player.play();
        if (playing && playing.catch) {
          playing.catch(function () { finish(null, false); });
        }
      })
      .catch(function (err) { finish(err || new Error("音声を再生できませんでした"), false); });
  }

  // -------------------------------------------------------------------------
  // この論文の攻略（attack_pattern_library_design.md §7.5 / §8 / §10）
  //
  // - 筋（確定した読み取り）・候補（AI の読み取り・未確認）・手法からの逆引き（出所ラベル付き）を
  //   区画を分けて並べる。逆引きは読み取りの行と混ぜない（completion-defined-by-proxy）。
  // - 文はすべて DTO の文字列。主張の文は逐語の引用で、数式の混ざる文字列は richText だけを通す。
  // - 行を押すと、使った手順（step_ref）を成員に持つ外枠モジュールを構成図で強調する。
  // - ポーリングしない。取り直しは操作の成功後だけ。
  // -------------------------------------------------------------------------

  function resetAttackSection() {
    var details = document.getElementById("graph-review-attack");
    if (details) details.open = false;
    var body = document.getElementById("graph-review-attack-body");
    if (body) body.innerHTML = "";
    renderAttackProposeButton();
  }

  function attackPath(suffix) {
    return "/admin/documents/" + encodeURIComponent(state.documentId) + "/attack-readings" + (suffix || "");
  }

  function loadAttackReadings(force) {
    var documentId = state.documentId;
    if (!documentId) return Promise.resolve(null);
    if (state.attackRequested && !force) return Promise.resolve(state.attack);
    state.attackRequested = true;
    if (!state.attack) renderAttackSection();
    return deps.apiFetch(attackPath("")).then(function (res) {
      if (!res.ok) throw new Error(ATTACK_LOAD_FAILED_TEXT);
      return res.json();
    }).then(function (data) {
      if (state.documentId !== documentId) return null; // 別教材へ切替済みの遅延応答は破棄
      state.attack = data || {};
      state.attackError = "";
      // 編集権限は DTO の can_edit で先に知る（押してから 403 で知るのではなく、事前に無効にして理由を出す）。
      if (state.attack.can_edit === false) state.attackForbidden = true;
      renderAttackSection();
      return state.attack;
    }).catch(function () {
      if (state.documentId !== documentId) return null;
      state.attackError = ATTACK_LOAD_FAILED_TEXT;
      state.attackRequested = false; // 開き直したら取り直す
      renderAttackSection();
      return null;
    });
  }

  // ツールバーの「攻略を読み取る」。編集権限が無いと分かったら無効にして理由を title とラベルに出す。
  function renderAttackProposeButton() {
    var btn = document.getElementById("graph-review-attack-propose");
    if (!btn) return;
    btn.disabled = !!(state.attackBusy || state.attackForbidden);
    btn.title = state.attackForbidden ? ATTACK_FORBIDDEN_TEXT : "";
  }

  function attackFactsHtml(list) {
    var items = (list || []).filter(function (f) { return String(f || "").trim(); });
    if (!items.length) return "";
    return '<ul class="graph-review-attack-facts">' + items.map(function (f) {
      return "<li>" + esc(f) + "</li>";
    }).join("") + "</ul>";
  }

  // 攻略の型のカード・手法のカードを開くボタン（MethodCard へ渡すだけ。カードの描画はここで書かない）。
  function attackStrategyButtonHtml(cardKey, name) {
    if (!String(cardKey || "") || !String(name || "").trim()) return "";
    if (!window.MethodCard) return '<span class="graph-review-attack-name">' + esc(name) + "</span>";
    return '<button type="button" class="graph-review-attack-card-btn" data-method-card-key="' + esc(String(cardKey)) +
      '" data-ui-anchor="method-card.strategy-open">' + esc(name) + "</button>";
  }

  function attackMethodButtonHtml(method, stepRef) {
    if (!method || !String(method.card_key || "") || !String(method.name || "").trim()) return "";
    var mark = methodCardMarkHtml(method);
    if (!window.MethodCard) return '<span class="graph-review-attack-name">' + mark + esc(method.name) + "</span>";
    return '<button type="button" class="graph-review-attack-card-btn" data-method-card-key="' +
      esc(String(method.card_key)) + '"' + (stepRef ? ' data-method-card-step="' + esc(String(stepRef)) + '"' : "") +
      ' data-ui-anchor="graph-review.method-card">' + mark + esc(method.name) + "</button>";
  }

  function attackQuotesHtml(claims) {
    var list = (claims || []).filter(function (c) { return c && String(c.text || "").trim(); });
    if (!list.length) return "";
    return list.map(function (c) {
      return '<q class="graph-review-attack-quote">' + richText(c.text) + "</q>" + attackSourceHtml(c);
    }).join("");
  }

  // 主張の原文（論文の逐語）と在りか。原文が引けない主張には何も足さない（推測しない）。
  // 章の名前は論文層が届いていれば添え、「論文の順でこの章を開く」で左ペインをその章へ送る。
  function attackSourceHtml(claim) {
    var quote = String((claim && claim.source_quote) || "").trim();
    var sectionId = String((claim && claim.section_id) || "").trim();
    if (!quote && !sectionId) return "";
    var label = String((claim && claim.source_quote_label) || "").trim();
    var sectionTitle = sectionId ? String(paperSectionTitles()[sectionId] || "").trim() : "";
    var html = '<details class="graph-review-attack-source" data-ui-anchor="graph-review.attack-source">' +
      "<summary>" + esc(label || ATTACK_SOURCE_LOCATE_LABEL) + (sectionTitle ? "（" + esc(sectionTitle) + "）" : "") +
      "</summary>";
    if (quote) html += '<blockquote class="graph-review-paper-quote">' + richText(quote) + "</blockquote>";
    if (sectionId) {
      html += '<button type="button" class="admin-action-btn graph-review-paper-loc-open" ' +
        'data-graph-review-attack-locate="' + esc(sectionId) + '" data-ui-anchor="graph-review.attack-source">' +
        esc(ATTACK_SOURCE_LOCATE_LABEL) + "</button>";
    }
    return html + "</details>";
  }

  // 左ペインを「論文の順」へ切り替えてその章へ送る。論文層がまだ届いていなければ届いた時点で送る
  // （openAt と同じ保留の仕組み）。該当の章が無ければ黙って何もしない（推測で別の場所へ飛ばない）。
  function openAttackSourceSection(sectionId) {
    if (!sectionId) return;
    state.layerChosenByUser = true;
    state.pendingOpenAt = { view: "paper", sectionId: String(sectionId), equationId: "", nodeId: "" };
    setView("paper");
    applyPendingOpenAt();
  }

  function attackPart(label, body) {
    if (!body) return "";
    return '<div class="graph-review-attack-part"><span class="graph-review-attack-part-label">' + esc(label) +
      "</span>" + body + "</div>";
  }

  // 読み取り 1 行の中身: 妨げ（型の名前）— 論文の文 → 攻略の型 → 使った手法 → 手放したもの（型の名前 + 論文の文）。
  function attackReadingBodyHtml(reading) {
    var r = reading || {};
    var html = "";
    var obstacle = (String(r.obstacle_name || "").trim()
      ? '<span class="graph-review-attack-kind">' + esc(r.obstacle_name) + "</span>" : "") +
      attackQuotesHtml(r.obstacle_claims);
    html += attackPart(ATTACK_PART_LABELS.obstacle, obstacle);
    var strategy = r.strategy || null;
    html += attackPart(ATTACK_PART_LABELS.strategy,
      strategy ? attackStrategyButtonHtml(strategy.card_key, strategy.name) : "");
    var steps = r.steps || [];
    var methods = [];
    var seen = {};
    steps.forEach(function (s) {
      var m = s && s.method;
      if (!m || !String(m.card_key || "") || seen[m.card_key]) return;
      seen[m.card_key] = true;
      methods.push(attackMethodButtonHtml(m, s.step_ref));
    });
    html += attackPart(ATTACK_PART_LABELS.methods, methods.join(""));
    // 手放すものの言い方は DTO の 1 句（concession_text = vocab.concession_phrase。§19.8 Y2）。
    // 手放すものの型が nothing（語彙のキー）なのに文が結ばれているときは、食い違いの事実文（DTO）を文の前に置く（文は消さない — Y8）。
    var concessionText = String(r.concession_text || r.concession_name || "").trim();
    var conflict = String(r.concession_conflict_fact || "").trim();
    var concession = (concessionText
      ? '<span class="graph-review-attack-kind">' + esc(concessionText) + "</span>" : "") +
      (conflict ? attackFactsHtml([conflict]) : "") +
      attackQuotesHtml(r.concession_claims);
    html += attackPart(ATTACK_PART_LABELS.concession, concession);
    // 妨げと手放したものに同じ文が結ばれていれば 1 行にまとめ、役割の名前（DTO の shared_claims_label）で示す（Y8）。
    var sharedLabel = String(r.shared_claims_label || "").trim();
    if (sharedLabel) html += attackPart(sharedLabel, attackQuotesHtml(r.shared_claims));
    var stepLabels = steps.filter(function (s) { return s && String(s.operation_label || "").trim(); })
      .map(function (s) {
        var stage = String(s.stage_label || "").trim();
        return '<span class="graph-review-attack-step">' + esc(s.operation_label) +
          (stage ? '<span class="graph-review-attack-stage">' + esc(stage) + "</span>" : "") + "</span>";
      });
    html += attackPart(ATTACK_PART_LABELS.steps, stepLabels.join(""));
    return html;
  }

  // 確定の理由（監査の記録から・教員の面だけ。理由が無ければ何も出さない — §19.8 Y7）。
  function attackConfirmReasonHtml(reading) {
    var reason = String((reading && reading.confirm_reason) || "").trim();
    var label = String((reading && reading.confirm_reason_label) || "").trim();
    if (!reason || !label) return "";
    return '<details class="graph-review-attack-source graph-review-attack-confirm-reason" ' +
      'data-ui-anchor="graph-review.attack-confirm-reason"><summary>' + esc(label) + "</summary>" +
      '<p class="graph-review-attack-reason-text">' + esc(reason) + "</p></details>";
  }

  function attackReadingById(id) {
    var data = state.attack || {};
    var all = (data.readings || []).concat(data.candidates || []);
    for (var i = 0; i < all.length; i++) {
      if (all[i] && String(all[i].id || "") === String(id || "")) return all[i];
    }
    return null;
  }

  // 筋（確定した読み取り）。ordered が偽の行は末尾に置き、DTO の事実文（順は決められません）を添える。
  function attackStorylineHtml(data) {
    var items = (data.storyline || []).filter(function (item) { return item && String(item.reading_id || ""); });
    var ordered = items.filter(function (item) { return !!item.ordered; });
    var unordered = items.filter(function (item) { return !item.ordered; });
    var rows = ordered.concat(unordered).map(function (item) {
      var reading = attackReadingById(item.reading_id) || {};
      var stage = String(item.stage_label || "").trim();
      var facts = (item.facts || []).concat(reading.facts || []);
      return '<li class="graph-review-attack-row' + (item.ordered ? "" : " is-unordered") + '" role="button" tabindex="0" ' +
        'data-graph-review-attack-row="' + esc(String(item.reading_id)) + '" data-ui-anchor="graph-review.attack-row">' +
        (stage ? '<div class="graph-review-attack-stage-head">' + esc(stage) + "</div>" : "") +
        attackReadingBodyHtml(reading) + attackFactsHtml(facts) + attackConfirmReasonHtml(reading) + "</li>";
    }).join("");
    return '<section class="graph-review-attack-story"><h4>' + esc(ATTACK_STORY_HEADING) + "</h4>" +
      (rows ? '<ol class="graph-review-attack-list">' + rows + "</ol>" : "") +
      attackFactsHtml(data.storyline_facts) + "</section>";
  }

  function attackStrategyOptionsHtml(data, selectedKey) {
    var material = data.material || {};
    var html = '<option value="">' + esc(ATTACK_UNDECIDED_OPTION) + "</option>";
    (material.strategies || []).forEach(function (s) {
      if (!s || !String(s.card_key || "") || !String(s.name || "").trim()) return;
      var concession = String(s.concession_name || "").trim();
      html += '<option value="' + esc(String(s.card_key)) + '"' + (String(s.card_key) === selectedKey ? " selected" : "") +
        ">" + esc(s.name) + (concession ? "（" + esc(concession) + "）" : "") + "</option>";
    });
    return html;
  }

  // 候補（AI の読み取り・未確認）。確定 / 見送り（理由必須）/ 攻略の型の付け替え。
  function attackCandidatesHtml(data) {
    var list = (data.candidates || []).filter(function (r) { return r && String(r.id || ""); });
    if (!list.length) return "";
    var disabled = state.attackBusy || state.attackForbidden ? " disabled" : "";
    var rows = list.map(function (r) {
      var id = esc(String(r.id));
      var labels = [String(r.status_label || "").trim(), String(r.origin_label || "").trim()]
        .filter(function (t) { return t; });
      var chips = labels.map(function (t) {
        return '<span class="graph-review-attack-status">' + esc(t) + "</span>";
      }).join("");
      return '<li class="graph-review-attack-row is-candidate" data-graph-review-attack-candidate="' + id + '">' +
        '<div class="graph-review-attack-chips">' + chips + "</div>" +
        '<div class="graph-review-attack-pick" role="button" tabindex="0" data-graph-review-attack-row="' + id +
          '" data-ui-anchor="graph-review.attack-row">' + attackReadingBodyHtml(r) + "</div>" +
        attackFactsHtml(r.facts) +
        '<div class="graph-review-attack-actions">' +
          '<input type="text" class="graph-review-attack-approve-reason" maxlength="500" placeholder="' +
            esc(ATTACK_APPROVE_REASON_PLACEHOLDER) + '" data-ui-anchor="graph-review.attack-decide"' + disabled + ">" +
          '<button type="button" class="admin-action-btn" data-graph-review-attack-approve="' + id +
            '" data-ui-anchor="graph-review.attack-decide"' + disabled + ">" + esc(ATTACK_APPROVE_LABEL) + "</button>" +
          '<button type="button" class="admin-action-btn" data-graph-review-attack-dismiss-open="' + id +
            '" data-ui-anchor="graph-review.attack-decide"' + disabled + ">" + esc(ATTACK_DISMISS_LABEL) + "</button>" +
          '<label class="graph-review-attack-reassign">' + esc(ATTACK_REASSIGN_LABEL) +
            ' <select data-graph-review-attack-reassign="' + id + '" data-ui-anchor="graph-review.attack-reassign"' +
            disabled + '><option value="__keep__">' + esc(ATTACK_REASSIGN_PLACEHOLDER) + "</option>" +
            attackStrategyOptionsHtml(data, "") + "</select></label>" +
        "</div>" +
        '<div class="graph-review-attack-dismiss" hidden>' +
          '<input type="text" class="graph-review-attack-dismiss-reason" maxlength="500" placeholder="' +
            esc(ATTACK_DISMISS_PLACEHOLDER) + '">' +
          '<button type="button" class="admin-action-btn" data-graph-review-attack-dismiss="' + id +
            '" data-ui-anchor="graph-review.attack-decide"' + disabled + ">" + esc(ATTACK_DISMISS_SEND_LABEL) + "</button>" +
        "</div>" +
        '<div class="graph-review-attack-status-line"></div>' +
        "</li>";
    }).join("");
    return '<section class="graph-review-attack-candidates"><h4>' + esc(ATTACK_CANDIDATES_HEADING) + "</h4>" +
      '<ol class="graph-review-attack-list">' + rows + "</ol></section>";
  }

  // 手法からの逆引き（読み取りの行と区画を分け、出所ラベルを必ず添える）。
  function attackReverseHtml(data) {
    var list = (data.reverse_lookup || []).filter(function (g) { return g && g.strategy && String(g.strategy.card_key || ""); });
    var label = String(data.reverse_lookup_label || "").trim();
    if (!list.length) return "";
    var rows = list.map(function (g) {
      var methods = (g.methods || []).map(function (m) { return attackMethodButtonHtml(m, ""); }).join("");
      var concession = String(g.strategy.concession_name || "").trim();
      return "<li>" + attackStrategyButtonHtml(g.strategy.card_key, g.strategy.name) +
        (concession ? '<span class="graph-review-attack-kind">' + esc(concession) + "</span>" : "") +
        (methods ? '<span class="graph-review-attack-via">' + methods + "</span>" : "") + "</li>";
    }).join("");
    return '<section class="graph-review-attack-reverse" data-ui-anchor="graph-review.attack-reverse"><h4>' +
      esc(ATTACK_REVERSE_HEADING) + "</h4>" +
      (label ? '<p class="graph-review-attack-source">' + esc(label) + "</p>" : "") +
      '<ul class="graph-review-attack-list">' + rows + "</ul></section>";
  }

  function attackCheckboxesHtml(name, items, render) {
    var list = (items || []).filter(function (it) { return it && String(it.stable_key || ""); });
    if (!list.length) return '<p class="graph-review-attack-none">' + esc(ATTACK_MANUAL_NONE_TEXT) + "</p>";
    return '<ul class="graph-review-attack-choices">' + list.map(function (it) {
      return '<li><label><input type="checkbox" name="' + name + '" value="' + esc(String(it.stable_key)) + '"> ' +
        render(it) + "</label></li>";
    }).join("") + "</ul>";
  }

  // 「手で 1 行作る」: 新しいモーダルを作らず区画内のフォームにする。その場で確定で入る（§7.5）。
  function attackManualHtml(data) {
    var material = data.material || {};
    var kinds = (material.obstacle_kinds || []).filter(function (k) { return k && String(k.key || "") && String(k.name || "").trim(); });
    if (!kinds.length) return "";
    var disabled = state.attackBusy || state.attackForbidden ? " disabled" : "";
    var kindOptions = kinds.map(function (k) {
      return '<option value="' + esc(String(k.key)) + '">' + esc(k.name) + "</option>";
    }).join("");
    var claimText = function (c) { return richText(c.text || ""); };
    var stepText = function (s) {
      var method = String(s.method_name || "").trim();
      return esc(s.operation_label || "") + (method ? '<span class="graph-review-attack-stage">' + esc(method) + "</span>" : "");
    };
    return '<details class="graph-review-attack-manual" data-ui-anchor="graph-review.attack-manual">' +
      "<summary>" + esc(ATTACK_MANUAL_HEADING) + "</summary>" +
      '<div class="graph-review-attack-form">' +
        '<label class="graph-review-attack-field">' + esc(ATTACK_MANUAL_OBSTACLE_LABEL) +
          ' <select name="attack-obstacle-kind">' + kindOptions + "</select></label>" +
        '<fieldset class="graph-review-attack-field"><legend>' + esc(ATTACK_MANUAL_OBSTACLE_CLAIMS_LABEL) + "</legend>" +
          attackCheckboxesHtml("attack-obstacle-claim", material.obstacle_claims, claimText) + "</fieldset>" +
        '<label class="graph-review-attack-field">' + esc(ATTACK_MANUAL_STRATEGY_LABEL) +
          ' <select name="attack-strategy">' + attackStrategyOptionsHtml(data, "") + "</select></label>" +
        '<fieldset class="graph-review-attack-field"><legend>' + esc(ATTACK_MANUAL_STEPS_LABEL) + "</legend>" +
          attackCheckboxesHtml("attack-step", material.steps, stepText) + "</fieldset>" +
        '<fieldset class="graph-review-attack-field"><legend>' + esc(ATTACK_MANUAL_CONCESSION_CLAIMS_LABEL) + "</legend>" +
          attackCheckboxesHtml("attack-concession-claim", material.concession_claims, claimText) + "</fieldset>" +
        // 材料の切り詰めの事実文はサーバの文（material.facts）を素通しする（JS に文を持たない）。
        attackFactsHtml(material.facts) +
        '<button type="button" class="admin-action-btn" id="graph-review-attack-manual-submit" ' +
          'data-ui-anchor="graph-review.attack-manual-submit"' + disabled + ">" + esc(ATTACK_MANUAL_SUBMIT_LABEL) + "</button>" +
        '<div class="graph-review-attack-manual-status"></div>' +
      "</div></details>";
  }

  function renderAttackSection() {
    var body = document.getElementById("graph-review-attack-body");
    if (!body) return;
    renderAttackProposeButton();
    // 事実文は描き直しでは消さない（取り直しの途中と後で 2 回描くため）。次の操作の始めに消す。
    var notice = state.attackNotice;
    var noticeHtml = notice && notice.text
      ? '<div class="graph-review-attack-notice is-' + esc(notice.kind || "info") + '">' + esc(notice.text) + "</div>" : "";
    var forbiddenHtml = state.attackForbidden
      ? '<p class="graph-review-attack-none">' + esc(ATTACK_FORBIDDEN_TEXT) + "</p>" : "";
    if (state.attackError) {
      body.innerHTML = noticeHtml + '<p class="graph-review-attack-none">' + esc(state.attackError) + "</p>";
      return;
    }
    var data = state.attack;
    if (!data) {
      body.innerHTML = noticeHtml + '<p class="graph-review-attack-none">' + esc(ATTACK_LOADING_TEXT) + "</p>";
      return;
    }
    var keepManualOpen = !!body.querySelector(".graph-review-attack-manual[open]");
    body.innerHTML = noticeHtml + forbiddenHtml + attackFactsHtml(data.facts) +
      attackStorylineHtml(data) + attackCandidatesHtml(data) + attackReverseHtml(data) + attackManualHtml(data) +
      '<div class="graph-review-attack-highlight-status"></div>';
    if (keepManualOpen) {
      var manual = body.querySelector(".graph-review-attack-manual");
      if (manual) manual.open = true;
    }
    wireMethodCardButtons(body);
    wireAttackControls(body);
  }

  function attackRowStatus(row, message, kind) {
    var el = row && row.querySelector(".graph-review-attack-status-line");
    if (!el) return;
    el.textContent = message || "";
    el.className = "graph-review-attack-status-line" + (kind ? " is-" + kind : "");
  }

  function attackHighlightStatus(message, kind) {
    var el = document.querySelector("#graph-review-attack-body .graph-review-attack-highlight-status");
    if (!el) return;
    el.textContent = message || "";
    el.className = "graph-review-attack-highlight-status" + (kind ? " is-" + kind : "");
  }

  function wireAttackControls(body) {
    body.querySelectorAll("[data-graph-review-attack-row]").forEach(function (row) {
      var handler = function (e) {
        // 原文の折りたたみ（summary / 本文）を開く操作では構成図へ切り替えない。
        if (e.target && e.target.closest && e.target.closest("button, select, input, a, summary, .graph-review-attack-source")) return;
        highlightAttackReading(row.getAttribute("data-graph-review-attack-row"));
      };
      row.addEventListener("click", handler);
      row.addEventListener("keydown", function (e) {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); handler(e); }
      });
    });
    body.querySelectorAll("[data-graph-review-attack-approve]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var row = this.closest("[data-graph-review-attack-candidate]");
        var input = row && row.querySelector(".graph-review-attack-approve-reason");
        var reason = String((input && input.value) || "").trim();
        var payload = { action: "approve" };
        if (reason) payload.reason = reason; // 任意（監査の記録にだけ残る）
        patchAttackReading(row, this.getAttribute("data-graph-review-attack-approve"), payload);
      });
    });
    body.querySelectorAll("[data-graph-review-attack-dismiss-open]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var row = this.closest("[data-graph-review-attack-candidate]");
        var box = row && row.querySelector(".graph-review-attack-dismiss");
        if (!box) return;
        box.hidden = !box.hidden;
        var input = box.querySelector("input");
        if (!box.hidden && input) { try { input.focus(); } catch (e) { /* noop */ } }
      });
    });
    body.querySelectorAll("[data-graph-review-attack-dismiss]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var row = this.closest("[data-graph-review-attack-candidate]");
        var input = row && row.querySelector(".graph-review-attack-dismiss-reason");
        var reason = String((input && input.value) || "").trim();
        if (!reason) { attackRowStatus(row, ATTACK_DISMISS_EMPTY_TEXT, "error"); return; }
        patchAttackReading(row, this.getAttribute("data-graph-review-attack-dismiss"), { action: "dismiss", reason: reason });
      });
    });
    body.querySelectorAll("[data-graph-review-attack-reassign]").forEach(function (select) {
      select.addEventListener("change", function () {
        if (this.value === "__keep__") return;
        var row = this.closest("[data-graph-review-attack-candidate]");
        patchAttackReading(row, this.getAttribute("data-graph-review-attack-reassign"),
          { action: "reassign", strategy_key: this.value });
      });
    });
    body.querySelectorAll("[data-graph-review-attack-locate]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        openAttackSourceSection(this.getAttribute("data-graph-review-attack-locate"));
      });
    });
    var submit = body.querySelector("#graph-review-attack-manual-submit");
    if (submit) submit.addEventListener("click", function () { createAttackReading(body); });
  }

  // 409（状態の衝突）・422（入力の不備）はサーバの detail をそのまま行の下に出す。403/404 は権限の事実文。
  function attackWriteFailure(res, fallback) {
    if (res.status === 403 || res.status === 404) {
      state.attackForbidden = true;
      return Promise.reject(new Error(ATTACK_FORBIDDEN_TEXT));
    }
    return errorDetailText(res, fallback).then(function (message) { throw new Error(message); });
  }

  function patchAttackReading(row, readingId, payload) {
    if (state.attackBusy || !readingId) return;
    state.attackNotice = null;
    state.attackBusy = true;
    renderAttackProposeButton();
    attackRowStatus(row, "送信中…", "info");
    deps.apiFetch("/admin/attack-readings/" + encodeURIComponent(readingId), {
      method: "PATCH", body: JSON.stringify(payload)
    }).then(function (res) {
      if (res.ok) return loadAttackReadings(true);
      return attackWriteFailure(res, ATTACK_DECIDE_FAILED_TEXT);
    }).then(function () {
      state.attackBusy = false;
      renderAttackSection();
    }).catch(function (err) {
      state.attackBusy = false;
      renderAttackProposeButton();
      if (state.attackForbidden) renderAttackSection();
      var again = document.querySelector('[data-graph-review-attack-candidate="' + String(readingId).replace(/"/g, "") + '"]');
      attackRowStatus(again || row, (err && err.message) || ATTACK_DECIDE_FAILED_TEXT, "error");
    });
  }

  function checkedValues(body, name) {
    var out = [];
    body.querySelectorAll('input[name="' + name + '"]').forEach(function (input) {
      if (input.checked) out.push(String(input.value));
    });
    return out;
  }

  function createAttackReading(body) {
    if (state.attackBusy || !state.documentId) return;
    state.attackNotice = null;
    var form = body.querySelector(".graph-review-attack-form");
    var status = body.querySelector(".graph-review-attack-manual-status");
    if (!form) return;
    var kind = form.querySelector('select[name="attack-obstacle-kind"]');
    var strategy = form.querySelector('select[name="attack-strategy"]');
    var payload = {
      obstacle_kind: String((kind && kind.value) || ""),
      obstacle_claim_keys: checkedValues(form, "attack-obstacle-claim"),
      strategy_key: String((strategy && strategy.value) || ""),
      step_keys: checkedValues(form, "attack-step"),
      concession_claim_keys: checkedValues(form, "attack-concession-claim")
    };
    state.attackBusy = true;
    renderAttackProposeButton();
    if (status) { status.textContent = "送信中…"; status.className = "graph-review-attack-manual-status is-info"; }
    deps.apiFetch(attackPath(""), { method: "POST", body: JSON.stringify(payload) }).then(function (res) {
      if (res.ok) {
        state.attackNotice = { text: ATTACK_MANUAL_DONE_TEXT, kind: "success" };
        return loadAttackReadings(true);
      }
      return attackWriteFailure(res, ATTACK_DECIDE_FAILED_TEXT);
    }).then(function () {
      state.attackBusy = false;
      renderAttackSection();
    }).catch(function (err) {
      state.attackBusy = false;
      renderAttackProposeButton();
      var current = document.querySelector("#graph-review-attack-body .graph-review-attack-manual-status") || status;
      if (current) {
        current.textContent = (err && err.message) || ATTACK_DECIDE_FAILED_TEXT;
        current.className = "graph-review-attack-manual-status is-error";
      }
    });
  }

  // ツールバーの「攻略を読み取る」。押す前に事実文で確かめる（AI を 1 回呼ぶ）。結果は応答の facts だけを出す
  // （件数・coverage の数値は描かない。取りこぼしは facts の事実文で示される）。
  function proposeAttackReadings() {
    if (state.attackBusy || state.attackForbidden || !state.documentId) return;
    if (!window.confirm(ATTACK_PROPOSE_CONFIRM)) return;
    state.attackNotice = null;
    var documentId = state.documentId;
    state.attackBusy = true;
    renderAttackProposeButton();
    setStatus("graph-review-graph-status", ATTACK_PROPOSING_TEXT, "info");
    deps.apiFetch(attackPath("/propose"), { method: "POST", body: "{}" }).then(function (res) {
      if (res.ok) {
        return res.json().then(function (data) {
          var facts = ((data && data.facts) || []).filter(function (f) { return String(f || "").trim(); });
          var status = String((data && data.status) || "");
          var kind = status === "failed" ? "error" : (status === "skipped" ? "info" : "success");
          var message = facts.length ? facts.join(" ") : (status === "failed" ? ATTACK_PROPOSE_FAILED_TEXT : "");
          if (state.documentId !== documentId) return null;
          state.attackNotice = message ? { text: message, kind: kind } : null;
          setStatus("graph-review-graph-status", message, kind);
          var details = document.getElementById("graph-review-attack");
          if (details && !details.open) { details.open = true; state.attackOpen = true; }
          return loadAttackReadings(true);
        });
      }
      return attackWriteFailure(res, ATTACK_PROPOSE_FAILED_TEXT);
    }).then(function () {
      state.attackBusy = false;
      renderAttackSection();
    }).catch(function (err) {
      state.attackBusy = false;
      renderAttackProposeButton();
      if (state.attackForbidden && state.attack) renderAttackSection();
      setStatus("graph-review-graph-status", (err && err.message) || ATTACK_PROPOSE_FAILED_TEXT, "error");
    });
  }

  // 行を押すと、使った手順（step_ref）を成員に持つ外枠モジュールを構成図で強調する。
  // 1 つなら既存の selectModule（詳細と結線も出る）、複数なら描画ライブラリの複数選択で強調する。
  function highlightAttackReading(readingId) {
    var reading = attackReadingById(readingId);
    if (!reading) return;
    var refs = {};
    var any = false;
    (reading.steps || []).forEach(function (s) {
      var ref = String((s && s.step_ref) || "");
      if (ref) { refs[ref] = true; any = true; }
    });
    if (!any) { attackHighlightStatus(ATTACK_HIGHLIGHT_NO_STEPS_TEXT, "info"); return; }
    if (!moduleMapAvailable()) { attackHighlightStatus(ATTACK_HIGHLIGHT_NO_MAP_TEXT, "info"); return; }
    var keys = [];
    outerModules().forEach(function (module) {
      var hit = (module.members || []).some(function (member) {
        return (member && member.step_refs || []).some(function (ref) { return !!refs[String(ref || "")]; });
      });
      if (hit) keys.push(String(module.module_key));
    });
    if (!keys.length) { attackHighlightStatus(ATTACK_HIGHLIGHT_NO_MODULE_TEXT, "info"); return; }
    if (state.view !== "graph") setView("graph");
    if (!state.moduleView) enterModuleView();
    setTimeout(function () {
      if (keys.length === 1) {
        selectModule(keys[0]);
      } else if (state.network) {
        try {
          state.network.selectNodes(keys);
          state.network.fit({ nodes: keys, animation: false });
        } catch (e) { /* noop */ }
      }
      attackHighlightStatus(ATTACK_HIGHLIGHT_DONE_TEXT, "success");
    }, 0);
  }

  // -------------------------------------------------------------------------
  // 公開 API
  // -------------------------------------------------------------------------

  window.GraphReview = {
    init: function (options) {
      deps.apiFetch = options.apiFetch;
      deps.escHtml = options.escHtml;
      // multipart（音声の文字起こし）だけは素の fetch を使うため、認証トークンの
      // 取得関数を受け取る（トークンの保持は admin.js 側の責務のまま）。
      deps.getToken = options.getToken || null;
    },
    open: open,
    openAt: openAt,
    close: close,
    // 画面文脈アダプター（assistant_screen_adapter_design.md §4.1）。参照だけを返す。
    getScreenContext: getScreenContext,
  };
})();
