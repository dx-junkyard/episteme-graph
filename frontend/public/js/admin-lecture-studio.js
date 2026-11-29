/*
 * Lecture Script Studio — 原稿スタジオ（Issue #70）。
 * admin.js（13,066行）から分離（アーキテクチャ整理 Tier 3-17b）。
 *
 * ES5 / IIFE。window.LectureStudio を公開。admin.js の initApp() から
 * LectureStudio.init({apiFetch, apiFetchRaw, escHtml, onTabActivate, state}) を呼んで起動する。
 * 内部ロジックは admin.js からの逐語移設（関数名・DOM ID・挙動は変更していない）。
 *
 * 依存の注入パターンは admin-assistant.js と同型（deps オブジェクト + window フォールバック）。
 * admin.js 側の呼び出し箇所:
 *   - initApp(): window.LectureStudio.init({...})
 *   - 教材管理タブのエクスポートボタン: window.LectureStudio.openExportModal(state.exportContext)
 *   - registerAssistantHooks(): window.LectureStudio.getScreenContext()（Admin Copilot 画面コンテキスト）
 */
(function () {
  "use strict";

  // 注入される依存（疎結合）。未注入なら window グローバルへフォールバック
  // （admin-assistant.js 等と同型。実運用では admin.js の initApp() が必ず実値を注入するため
  // window フォールバックは防御的なものに留まる）。
  var deps = { apiFetch: null, apiFetchRaw: null, escHtml: null, onTabActivate: null, state: null };
  var initialized = false;

  function apiFetch(path, opts) {
    var fn = deps.apiFetch || window.apiFetch;
    return fn(path, opts);
  }

  function apiFetchRaw(path, opts) {
    var fn = deps.apiFetchRaw || window.apiFetchRaw;
    return fn(path, opts);
  }

  function escHtml(s) {
    var fn = deps.escHtml || window.escHtml;
    return fn(s);
  }

  function onTabActivate(tabName, fn) {
    var f = deps.onTabActivate || window.onTabActivate;
    return f(tabName, fn);
  }

  // admin.js 側の共有 state オブジェクト（state.exportContext の読み書きに使う）。
  // init() で注入される（同一オブジェクト参照を保持するので admin.js 側からも変更が見える）。
  var state = null;

  // ============================================================================
  // ↓↓↓ ここから admin.js L5029-L11321 の逐語移設（ロジック・DOM ID・関数名は無変更） ↓↓↓
  // ============================================================================

  // ── Lecture Script Studio (Issue #70) ───────────────────────────────
  var lsState = {
    courseId: null,
    chunks: [],
    selectedChunkId: null,
    generating: false,
    view: "edit",
    evidenceView: "pdf",
    displayView: "preview",
    courseDraftView: "preview",
    pdfObjectUrl: null,
    pdfUrl: null,
    settings: {
      narration_persona: "",
      response_persona: "",
      lecture_language: "ja",
    },
    // レクチャースライド同期 (migration 040 Phase 3): スライド試聴中の Audio ハンドル
    slideAudioPlayer: null,
    componentsByChunk: {},
    claimsByChunk: {},
    claimMetaByChunk: {},
    componentsBySection: {},
    graphByDocument: {},
    // Issue #306: 表示するグラフ層 ("main" | "equation_detail" | "all")。
    graphLayerFilter: "main",
    selectedScope: null,
    selectedTheoryComponentId: null,
    analysisStatus: null,
    pipelineTask: null,
    theoryLoading: false,
    claimsLoading: false,
    graphLoading: false,
    // Issue #232: 左ペインタブ
    leftTab: "course",
    rightPaneVisible: true,
    courseStructure: null,
    courseComponents: null,
    // 音声準備確認フロー (Issue #491) §2-2: コース選択後の非同期ロード完了フラグ。
    // lecture-scripts（scriptsLoaded）とコース構造（structureLoaded）の両方が現在の
    // コース分だけ揃うまで音声生成を有効化しない（それまでは「読み込み中」扱い）。
    scriptsLoaded: false,
    structureLoaded: false,
    // 再構成ループ (R層): コーストピック右ペインの表示
    // ("evidence" | "stumble" | "figures"。figures = 教材図スタジオの「図の提案」)
    rightPaneMode: "evidence",
    stumbleByDocument: {},
    // 教材図スタジオ（teaching_figure_studio_design.md §7.3）: コース単位の
    // figure_id → {caption, image_url, document_id, teaching} マップ。
    // course-structure レスポンスの figures_index をそのまま保持し、
    // ![[figure:id]] プレビューの 2段目フォールバックに使う。コース切替でクリアする。
    figuresIndex: {},
    // 図の提案（同 §5.3）の取得キャッシュ。キーは topic_id。コース切替でクリアする。
    figureSuggestionsByTopic: {},
    // 根拠リンクカードの上位/下位コンテキスト（W層 context lens）の遅延取得キャッシュ。
    // キーは "<element_type>:<正規化id>@<document_id>"。コース切替でクリアする。
    evidenceContextByKey: {},
    // 再構成ループ (R層, G4-R): レビューキュー直行ボタンの件数バッジ。
    // null = 未取得（ボタンは件数無しで表示）。教員自身の作業件数であり、
    // 学習者統計の k-匿名レンジ表示原則とは別物（内部運用カウント）。
    reconReviewCount: null,
  };

  var lsPersonaOptions = [
    { id: "", label: "標準" },
    { id: "general_friendly", label: "サイエンス・コミュニケーター（一般 × フレンドリー）" },
    { id: "general_formal", label: "科学ジャーナリスト（一般 × フォーマル）" },
    { id: "expert_friendly", label: "研究室の共同研究者（専門 × フレンドリー）" },
    { id: "expert_formal", label: "学会発表／査読者（専門 × フォーマル）" },
  ];

  function lsBindMenu(triggerId, menuId) {
    var trigger = document.getElementById(triggerId);
    var menu = document.getElementById(menuId);
    if (!trigger || !menu) return;
    trigger.addEventListener("click", function (e) {
      e.stopPropagation();
      var willOpen = menu.hidden;
      document.querySelectorAll(".ls-menu").forEach(function (m) { m.hidden = true; });
      menu.hidden = !willOpen;
    });
    menu.addEventListener("click", function (e) { e.stopPropagation(); });
    document.addEventListener("click", function () {
      menu.hidden = true;
    });
  }

  function lsCloseMenus() {
    document.querySelectorAll(".ls-menu").forEach(function (menu) {
      menu.hidden = true;
    });
  }

  function lsSelectedCourseTitle() {
    var select = document.getElementById("ls-course-select");
    if (!select || !lsState.courseId) return "";
    var opt = select.options[select.selectedIndex];
    return opt ? opt.textContent : "";
  }

  function lsUpdateCourseShell() {
    var selected = Boolean(lsState.courseId);
    var select = document.getElementById("ls-course-select");
    var label = document.getElementById("ls-course-select-label");
    var current = document.getElementById("ls-course-current");
    var resetBtn = document.getElementById("ls-course-reset-btn");
    var empty = document.getElementById("ls-empty-course");
    var workarea = document.getElementById("ls-studio-workarea");
    if (select) select.hidden = selected;
    if (label) label.hidden = selected;
    if (resetBtn) resetBtn.hidden = !selected;
    if (current) {
      current.hidden = !selected;
      current.textContent = selected ? "コース: " + (lsSelectedCourseTitle() || lsState.courseId) : "コース: -";
    }
    if (empty) empty.hidden = selected;
    if (workarea) workarea.hidden = !selected;
    lsUpdateRightPaneToggle();
    lsUpdateAssistantOpenButton();
  }

  // M層 Phase 3（§6.3）: 「AIアシスタント」モーダル共通のモデルチップ（rewrite 系2経路が共有）。
  var _lsRewriteModelChip = null;
  function _lsInitRewriteModelChip() {
    var mount = document.getElementById("ls-rewrite-model-chip");
    if (!mount || !window.AdminLlmModels) return;
    _lsRewriteModelChip = window.AdminLlmModels.createModelChip({
      sceneKey: "lecture_studio",
      mountEl: mount,
      compact: true,
      onChange: function () {}
    });
  }
  function _lsRewriteModel() {
    return _lsRewriteModelChip ? _lsRewriteModelChip.getSelected() : null;
  }

  function lsUpdateAssistantOpenButton() {
    var btn = document.getElementById("ls-ai-assistant-btn");
    var promptEl = document.getElementById("ls-rewrite-prompt");
    if (!btn) return;
    btn.disabled = !lsState.courseId || !promptEl || promptEl.disabled;
  }

  function lsOpenAssistantModal() {
    var modal = document.getElementById("ls-assistant-modal");
    var promptEl = document.getElementById("ls-rewrite-prompt");
    if (!modal || !promptEl || promptEl.disabled) return;
    lsUpdateAssistantContext();
    modal.hidden = false;
    setTimeout(function () { promptEl.focus(); }, 0);
  }

  function lsCloseAssistantModal() {
    var modal = document.getElementById("ls-assistant-modal");
    if (modal) modal.hidden = true;
  }

  function lsUpdateRightPaneToggle() {
    var btn = document.getElementById("ls-right-pane-toggle");
    if (!btn) return;
    btn.disabled = !lsState.courseId || !document.getElementById("ls-right-pane");
    btn.textContent = lsState.rightPaneVisible ? "右ペインを隠す" : "右ペインを表示";
  }

  function lsApplyRightPaneVisibility() {
    var splitEl = document.querySelector("#ls-workspace .ls-split");
    if (splitEl) splitEl.classList.toggle("ls-right-pane-collapsed", !lsState.rightPaneVisible);
    lsUpdateRightPaneToggle();
  }

  function lsSetRightPaneVisible(visible) {
    lsState.rightPaneVisible = visible !== false;
    lsApplyRightPaneVisibility();
  }

  function lsIsTheoryGraphView(view) {
    return view === "claims" || view === "theory" || view === "graph";
  }

  function lsTopWorkViewsForCurrentMode() {
    if (lsState.leftTab === "course") return ["edit"];
    if (lsState.leftTab === "document") return ["edit", "structure", "graph"];
    return [];
  }

  function lsNormalizeViewForCurrentMode(view) {
    if (lsState.leftTab === "course") return "edit";
    if (lsState.leftTab === "components") return "theory";
    if (view === "audio") return "edit";
    if (!view) return "edit";
    return view;
  }

  function lsUpdateWorkTabActive() {
    var view = lsNormalizeViewForCurrentMode(lsState.view || "edit");
    lsState.view = view;
    var isCourseTopic = lsState.selectedScope && lsState.selectedScope.type === "course_topic";
    if (isCourseTopic) {
      view = "edit";
      lsState.view = view;
    }
    var topView = lsIsTheoryGraphView(view) ? "graph" : view;
    var topTabs = document.getElementById("ls-work-tabs");
    var topViews = lsTopWorkViewsForCurrentMode();
    if (topTabs) {
      topTabs.hidden = topViews.length === 0;
      topTabs.querySelectorAll(".ls-work-tab").forEach(function (b) {
        var tabView = b.getAttribute("data-ls-view");
        b.hidden = topViews.indexOf(tabView) === -1;
        b.classList.toggle("active", tabView === topView);
      });
    }
    var theoryTabs = document.getElementById("ls-theory-graph-tabs");
    if (theoryTabs) {
      theoryTabs.hidden = lsState.leftTab !== "document" || !lsIsTheoryGraphView(view);
      theoryTabs.querySelectorAll(".ls-work-tab").forEach(function (b) {
        b.classList.toggle("active", b.getAttribute("data-ls-view") === view);
      });
    }
  }

  function initLectureStudio() {
    var courseSelect = document.getElementById("ls-course-select");
    var audioAllBtn = document.getElementById("ls-audio-all-btn");
    var settingsBtn = document.getElementById("ls-settings-btn");
    var courseContentBtn = document.getElementById("ls-course-content-btn");
    var moreMenuBtn = document.getElementById("ls-more-menu-btn");
    var saveBtn = document.getElementById("ls-save-btn");
    var rewriteBtn = document.getElementById("ls-rewrite-btn");
    var resetCourseBtn = document.getElementById("ls-course-reset-btn");
    var assistantBtn = document.getElementById("ls-ai-assistant-btn");
    var assistantCloseBtn = document.getElementById("ls-assistant-close");
    var assistantModal = document.getElementById("ls-assistant-modal");
    var rightPaneToggle = document.getElementById("ls-right-pane-toggle");

    lsBindMenu("ls-more-menu-btn", "ls-more-menu");

    courseSelect.addEventListener("change", function () {
      var courseId = this.value;
      if (courseId) {
        lsState.courseId = courseId;
        // 音声準備確認フロー (Issue #491) §2-2: コース切替の開始時に前コースの
        // chunks・構造・分析状態・音声準備状態（ロード完了フラグ）をクリアし、
        // 音声言語モーダルを必ず閉じる（前コースの状態で音声生成が有効になったり、
        // モーダルが漏れ出すのを防ぐ。以降の非同期ロードが揃うまで readiness=読み込み中）。
        lsState.chunks = [];
        lsState.courseStructure = null;
        lsState.courseComponents = null;
        lsState.analysisStatus = null;
        lsState.pipelineTask = null;
        lsState.scriptsLoaded = false;
        lsState.structureLoaded = false;
        lsState.reconReviewCount = null;
        lsState.stumbleByDocument = {};
        lsState.evidenceContextByKey = {};
        // 教材図スタジオ: コース単位のキャッシュ（figures_index / 図の提案）もクリアする。
        lsState.figuresIndex = {};
        lsState.figureSuggestionsByTopic = {};
        lsCloseAudioLangModal();
        // ボタンはチャンク読み込み完了後に lsRenderChunkList で制御するため
        // ここでは一旦無効化して読み込みを待つ
        if (audioAllBtn) audioAllBtn.disabled = true;
        settingsBtn.disabled = false;
        if (courseContentBtn) courseContentBtn.disabled = false;
        moreMenuBtn.disabled = false;
        lsState.rightPaneVisible = true;
        lsUpdateCourseShell();
        lsUpdateCourseControls();
        lsLoadSettings(courseId);
        lsLoadScripts(courseId);
      } else {
        lsState.courseId = null;
        lsState.chunks = [];
        lsState.selectedChunkId = null;
        lsState.componentsByChunk = {};
        lsState.claimsByChunk = {};
        lsState.claimMetaByChunk = {};
        lsState.componentsBySection = {};
        lsState.graphByDocument = {};
        lsState.selectedScope = null;
        lsState.selectedTheoryComponentId = null;
        lsState.analysisStatus = null;
        lsState.pipelineTask = null;
        lsState.settings = { narration_persona: "", response_persona: "", lecture_language: "ja" };
        lsState.courseStructure = null;
        lsState.courseComponents = null;
        // 音声準備確認フロー (Issue #491): コース未選択に戻したらロード完了フラグを
        // リセットし、音声言語モーダルを閉じる（§2-1）。
        lsState.scriptsLoaded = false;
        lsState.structureLoaded = false;
        lsState.reconReviewCount = null;
        lsState.stumbleByDocument = {};
        lsState.evidenceContextByKey = {};
        // 教材図スタジオ: コース単位のキャッシュ（figures_index / 図の提案）もクリアする。
        lsState.figuresIndex = {};
        lsState.figureSuggestionsByTopic = {};
        lsCloseAudioLangModal();
        if (audioAllBtn) audioAllBtn.disabled = true;
        settingsBtn.disabled = true;
        if (courseContentBtn) courseContentBtn.disabled = true;
        moreMenuBtn.disabled = true;
        lsRenderChunkList();
        lsRenderLeftPanel();
        lsClearEditor();
        lsCloseAssistantModal();
        lsUpdateCourseShell();
      }
    });

    if (resetCourseBtn) resetCourseBtn.addEventListener("click", function () {
      courseSelect.value = "";
      courseSelect.dispatchEvent(new Event("change"));
    });

    if (assistantBtn) assistantBtn.addEventListener("click", function () {
      lsOpenAssistantModal();
    });

    if (assistantCloseBtn) assistantCloseBtn.addEventListener("click", function () {
      lsCloseAssistantModal();
    });

    if (assistantModal) assistantModal.addEventListener("click", function (e) {
      if (e.target === assistantModal) lsCloseAssistantModal();
    });

    if (rightPaneToggle) rightPaneToggle.addEventListener("click", function () {
      lsSetRightPaneVisible(!lsState.rightPaneVisible);
    });

    if (audioAllBtn) audioAllBtn.addEventListener("click", function () {
      // 音声準備確認フロー (Issue #491) §3-1: モーダルを開けるのは音声生成が
      // 有効な（全条件を満たす）ときだけ。fail-closed。
      if (!lsCanGenerateAudio()) return;
      lsCloseMenus();
      lsOpenAudioLangModal();
    });

    lsInitAudioLangModal();

    settingsBtn.addEventListener("click", function () {
      if (!lsState.courseId) return;
      lsCloseMenus();
      lsOpenSettingsModal();
    });

    if (courseContentBtn) courseContentBtn.addEventListener("click", function () {
      if (!lsState.courseId) return;
      lsCloseMenus();
      lsConfirmCourseContentGeneration();
    });

    document.getElementById("export-cancel-btn").addEventListener("click", function () {
      lsCloseExportModal();
    });

    document.getElementById("export-modal-overlay").addEventListener("click", function (e) {
      if (e.target === this) lsCloseExportModal();
    });

    document.getElementById("export-run-btn").addEventListener("click", function () {
      lsRunExport();
    });

    saveBtn.addEventListener("click", function () {
      lsSaveScript();
    });

    var rewriteCopyBtn = document.getElementById("ls-rewrite-copy-btn");
    if (rewriteCopyBtn) rewriteCopyBtn.addEventListener("click", lsCopyRewriteProposal);
    rewriteBtn.addEventListener("click", function () {
      lsRewriteScript();
    });

    // Issue #232: 左ペインタブ切り替え
    document.querySelectorAll(".ls-nav-tab").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var tab = btn.getAttribute("data-ls-nav");
        if (tab) lsSwitchNavTab(tab);
      });
    });

    document.getElementById("ls-work-tabs").addEventListener("click", function (e) {
      var btn = e.target.closest("[data-ls-view]");
      if (!btn || btn.hidden) return;
      lsState.view = btn.getAttribute("data-ls-view") || "edit";
      lsUpdateWorkTabActive();
      lsRenderWorkspace();
    });

    document.getElementById("ls-theory-graph-tabs").addEventListener("click", function (e) {
      var btn = e.target.closest("[data-ls-view]");
      if (!btn || btn.hidden) return;
      lsState.view = btn.getAttribute("data-ls-view") || "claims";
      lsUpdateWorkTabActive();
      lsRenderWorkspace();
    });

    // Load courses on tab activation
    onTabActivate("lecture-studio", function () {
      lsLoadCourses();
    });

    lsUpdateWorkTabActive();
    lsUpdateCourseShell();
    lsLoadCourses();
  }

  function lsLoadSettings(courseId) {
    apiFetch("/admin/courses/" + courseId + "/lecture-studio/settings")
      .then(function (res) {
        if (!res.ok) throw new Error("Failed to load settings");
        return res.json();
      })
      .then(function (settings) {
        if (lsState.courseId !== courseId) return;
        lsState.settings = {
          narration_persona: settings.narration_persona || "",
          response_persona: settings.response_persona || "",
          // レクチャースライド同期 + 音声言語切替 (migration 040): バックエンドが未対応でも
          // 既定 "ja" にフォールバックする（Phase 4 実装待ちでも動作するよう防御的に）。
          lecture_language: settings.lecture_language || "ja",
        };
      })
      .catch(function () {
        lsState.settings = { narration_persona: "", response_persona: "", lecture_language: "ja" };
      });
  }

  // レクチャースライド同期 + 音声言語切替 (migration 040): コースの現在の読み上げ言語。
  function lsCourseLectureLanguage() {
    return (lsState.settings && lsState.settings.lecture_language) || "ja";
  }

  function lsPersonaSelectHtml(id, selected) {
    var html = '<select id="' + escHtml(id) + '" class="ls-settings-select">';
    lsPersonaOptions.forEach(function (opt) {
      html += '<option value="' + escHtml(opt.id) + '"' + (opt.id === selected ? " selected" : "") + '>' + escHtml(opt.label) + '</option>';
    });
    html += '</select>';
    return html;
  }

  function lsOpenExportModal(context) {
    state.exportContext = context || null;
    var overlay = document.getElementById("export-modal-overlay");
    document.getElementById("export-status").textContent = "";
    var courseOpt = document.querySelector('input[name="export-scope"][value="course"]');
    var docOpt = document.querySelector('input[name="export-scope"][value="document"]');
    if (courseOpt && docOpt) {
      if (state.exportContext && state.exportContext.scope === "document") {
        docOpt.checked = true;
        courseOpt.disabled = true;
      } else {
        courseOpt.disabled = false;
      }
    }
    overlay.style.display = "flex";
  }

  function lsCloseExportModal() {
    state.exportContext = null;
    document.getElementById("export-modal-overlay").style.display = "none";
  }

  function lsRunExport() {
    var scope = document.querySelector('input[name="export-scope"]:checked');
    var scopeVal = scope ? scope.value : "course";
    var includeSnippets = document.getElementById("export-opt-snippets").checked;
    var includeReview = document.getElementById("export-opt-review").checked;
    var includeNdjson = document.getElementById("export-opt-ndjson").checked;
    var includeDebug = document.getElementById("export-opt-debug").checked;

    var endpoint, scopeId;
    if (state.exportContext && state.exportContext.scope === "document") {
      scopeVal = "document";
      scopeId = state.exportContext.documentId || state.exportContext.materialId || "";
      endpoint = "/documents/" + scopeId + "/export-bundle";
    } else if (scopeVal === "course") {
      scopeId = lsState.courseId;
      endpoint = "/courses/" + scopeId + "/export-bundle";
    } else {
      var sel = lsState.selectedScope;
      scopeId = sel && sel.documentId ? sel.documentId : lsState.courseId;
      endpoint = scopeId && scopeVal === "document"
        ? "/documents/" + scopeId + "/export-bundle"
        : "/courses/" + lsState.courseId + "/export-bundle";
    }

    var statusEl = document.getElementById("export-status");
    var runBtn = document.getElementById("export-run-btn");
    statusEl.textContent = "生成中...";
    runBtn.disabled = true;

    var body = JSON.stringify({
      scope: scopeVal,
      include_source_snippets: includeSnippets,
      include_review_fields: includeReview,
      include_ndjson: includeNdjson,
      include_debug_data: includeDebug,
      include_llm_raw_outputs: false,
    });

    apiFetch(endpoint, { method: "POST", body: body })
      .then(function (res) {
        if (!res.ok) {
          return res.json().then(function (d) { throw new Error(d.detail || "エラーが発生しました"); });
        }
        var cd = res.headers.get("Content-Disposition") || "";
        var match = cd.match(/filename="?([^";\n]+)"?/);
        var filename = match ? match[1] : "episteme_export.zip";
        return res.blob().then(function (blob) {
          var url = URL.createObjectURL(blob);
          var a = document.createElement("a");
          a.href = url;
          a.download = filename;
          document.body.appendChild(a);
          a.click();
          setTimeout(function () { URL.revokeObjectURL(url); a.remove(); }, 1000);
        });
      })
      .then(function () {
        statusEl.textContent = "ダウンロードを開始しました";
        runBtn.disabled = false;
      })
      .catch(function (err) {
        statusEl.textContent = "エラー: " + (err.message || "不明なエラー");
        runBtn.disabled = false;
      });
  }

  function lsOpenSettingsModal() {
    var existing = document.getElementById("ls-settings-modal");
    if (existing) existing.remove();

    var overlay = document.createElement("div");
    overlay.id = "ls-settings-modal";
    overlay.className = "ls-settings-modal";
    overlay.innerHTML =
      '<div class="ls-settings-dialog">' +
        '<div class="ls-settings-head">' +
          '<h3>原稿スタジオ設定</h3>' +
          '<button id="ls-settings-close" class="lecture-chat-close" type="button">&times;</button>' +
        '</div>' +
        '<label class="ls-settings-field">' +
          '<span>読み上げテキストの解説モード</span>' +
          lsPersonaSelectHtml("ls-narration-persona", lsState.settings.narration_persona || "") +
        '</label>' +
        '<label class="ls-settings-field">' +
          '<span>質問への応答の解説モード</span>' +
          lsPersonaSelectHtml("ls-response-persona", lsState.settings.response_persona || "") +
        '</label>' +
        '<div id="ls-settings-status" class="upload-status" style="display:none"></div>' +
        '<div class="ls-settings-actions">' +
          '<button id="ls-settings-cancel" class="admin-action-btn" type="button">キャンセル</button>' +
          '<button id="ls-settings-save" class="admin-action-btn" type="button" style="background:var(--color-text-success);color:#fff">保存</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(overlay);

    function close() { overlay.remove(); }
    document.getElementById("ls-settings-close").addEventListener("click", close);
    document.getElementById("ls-settings-cancel").addEventListener("click", close);
    overlay.addEventListener("click", function (e) {
      if (e.target === overlay) close();
    });
    document.getElementById("ls-settings-save").addEventListener("click", function () {
      lsSaveSettings(overlay);
    });
  }

  function lsSaveSettings(modal) {
    var statusEl = document.getElementById("ls-settings-status");
    var saveBtn = document.getElementById("ls-settings-save");
    // lecture_language を明示的に含めて送信する。バックエンドは省略 (undefined/null)
    // を「変更しない」として前回値を保持するが、このモーダルは口調しか編集しない
    // ため、省略に頼らず現在のコース言語を毎回明示送信して事故を二重に防ぐ
    // （設定保存で既存の言語設定が無警告で ja に巻き戻る事故の再発防止）。
    var settings = {
      narration_persona: document.getElementById("ls-narration-persona").value,
      response_persona: document.getElementById("ls-response-persona").value,
      lecture_language: lsCourseLectureLanguage(),
    };
    statusEl.textContent = "保存中...";
    statusEl.className = "upload-status upload-status-info";
    statusEl.style.display = "block";
    saveBtn.disabled = true;

    apiFetch("/admin/courses/" + lsState.courseId + "/lecture-studio/settings", {
      method: "PUT",
      body: JSON.stringify(settings),
    })
      .then(function (res) {
        if (!res.ok) throw new Error("Save failed");
        return res.json();
      })
      .then(function (saved) {
        lsState.settings = {
          narration_persona: saved.narration_persona || "",
          response_persona: saved.response_persona || "",
          lecture_language: saved.lecture_language || lsCourseLectureLanguage(),
        };
        modal.remove();
        lsShowProgress("原稿スタジオ設定を保存しました", "success");
      })
      .catch(function () {
        statusEl.textContent = "保存に失敗しました";
        statusEl.className = "upload-status upload-status-error";
        saveBtn.disabled = false;
      });
  }

  // レクチャースライド同期 + 音声言語切替 (migration 040 Phase 3/4): 音声一括生成の言語選択モーダル。
  // #ls-audio-all-btn は即実行せずこのモーダルを開き、[生成を開始] で lsBatchAudio(language) を呼ぶ。
  function lsAudioStatusForLanguage(language) {
    var chunks = lsState.chunks || [];
    var total = 0;
    var ready = 0;
    var sawField = false;
    chunks.forEach(function (c) {
      if (typeof c.slide_count !== "number") return;
      sawField = true;
      total += c.slide_count;
      var chunkLang = c.spoken_language || "ja";
      if (chunkLang === language && typeof c.audio_ready_slides === "number") {
        ready += c.audio_ready_slides;
      }
    });
    return sawField ? { total: total, ready: ready } : null;
  }

  function lsAudioLangLabel(language) {
    return language === "en" ? "English" : "日本語";
  }

  function lsRenderAudioLangModalStatus(language) {
    var statusEl = document.getElementById("ls-audio-lang-status");
    if (!statusEl) return;
    var stat = lsAudioStatusForLanguage(language);
    if (!stat) {
      // フィールド欠落時（Phase 4 バックエンド未反映時）は表示を省略する（防御的）。
      statusEl.textContent = "";
      return;
    }
    statusEl.textContent = "現状: " + lsAudioLangLabel(language) + "音声 " + stat.ready + "/" + stat.total + " スライド生成済み";
  }

  // 選択言語と実際に生成済みの原稿言語 (chunk.spoken_language) が食い違うチャンク数を返す。
  // spoken_language 未設定（原稿未生成 or 旧データ）のチャンクはここでは数えない
  // （生成前のチャンクは「言語が食い違っている」わけではないため）。
  function lsChunksWithMismatchedSpokenLanguage(language) {
    var chunks = lsState.chunks || [];
    var mismatched = 0;
    chunks.forEach(function (c) {
      if (c && c.spoken_language && c.spoken_language !== language) mismatched += 1;
    });
    return mismatched;
  }

  function lsUpdateAudioLangWarning(selectedLanguage) {
    var warnEl = document.getElementById("ls-audio-lang-warning");
    if (!warnEl) return;
    var currentLanguage = lsCourseLectureLanguage();
    if (selectedLanguage !== currentLanguage) {
      warnEl.textContent = "⚠ 読み上げ原稿を " + lsAudioLangLabel(selectedLanguage) + " で再生成し、音声を作り直します。" +
        "既存の " + lsAudioLangLabel(currentLanguage) + " 音声は使われなくなります。";
      warnEl.style.display = "block";
      return;
    }
    // コース設定言語とは一致していても、一部チャンクの原稿が別言語のまま生成済み
    // なことがある（言語切替の途中経過・旧データ等）。lsCanGenerateAudio() 自体は
    // ブロックしないため、ここで気づけるよう警告文だけ出す。
    var mismatched = lsChunksWithMismatchedSpokenLanguage(selectedLanguage);
    if (mismatched > 0) {
      warnEl.textContent = "⚠ " + mismatched + " 件のスライドの読み上げ原稿が " +
        lsAudioLangLabel(selectedLanguage) + " ではありません。生成前に原稿の言語をご確認ください。";
      warnEl.style.display = "block";
    } else {
      warnEl.style.display = "none";
    }
  }

  function lsSelectedAudioLangValue() {
    var checked = document.querySelector('input[name="ls-audio-lang"]:checked');
    return checked ? checked.value : lsCourseLectureLanguage();
  }

  function lsOpenAudioLangModal() {
    // 音声準備確認フロー (Issue #491) §3-1: モーダルを開けるのは音声生成が有効なとき
    // だけ（fail-closed）。ボタンの click 経路以外からの誤呼び出しでも準備未完了なら開かない。
    if (!lsCanGenerateAudio()) return;
    var modal = document.getElementById("ls-audio-lang-modal");
    if (!modal) {
      // モーダルDOMが無い場合でも音声生成自体は現在の設定言語でブロックしない（fail-safe）。
      lsBatchAudio(lsCourseLectureLanguage());
      return;
    }
    var currentLanguage = lsCourseLectureLanguage();
    var jaRadio = document.getElementById("ls-audio-lang-ja");
    var enRadio = document.getElementById("ls-audio-lang-en");
    if (jaRadio) jaRadio.checked = currentLanguage !== "en";
    if (enRadio) enRadio.checked = currentLanguage === "en";
    lsRenderAudioLangSummary();
    lsRenderAudioLangModalStatus(currentLanguage);
    lsUpdateAudioLangWarning(currentLanguage);
    var startBtn = document.getElementById("ls-audio-lang-start");
    if (startBtn) startBtn.disabled = false;
    modal.hidden = false;
  }

  // 音声準備確認フロー (Issue #491) §3-1: モーダル上部に選択中コース名と対象スライド数を表示する。
  function lsRenderAudioLangSummary() {
    var el = document.getElementById("ls-audio-lang-summary");
    if (!el) return;
    var title = lsSelectedCourseTitle() || lsState.courseId || "";
    var totalSlides = 0;
    (lsState.chunks || []).forEach(function (c) {
      if (typeof c.slide_count === "number") totalSlides += c.slide_count;
    });
    var html = "コース: <strong>" + escHtml(title) + "</strong>";
    if (totalSlides > 0) {
      html += "<br>対象スライド数: <strong>" + totalSlides + "</strong> 枚";
    }
    el.innerHTML = html;
  }

  function lsCloseAudioLangModal() {
    var modal = document.getElementById("ls-audio-lang-modal");
    if (modal) modal.hidden = true;
  }

  function lsInitAudioLangModal() {
    var modal = document.getElementById("ls-audio-lang-modal");
    if (!modal || modal.getAttribute("data-ls-bound") === "1") return;
    modal.setAttribute("data-ls-bound", "1");
    var closeBtn = document.getElementById("ls-audio-lang-close");
    var cancelBtn = document.getElementById("ls-audio-lang-cancel");
    var startBtn = document.getElementById("ls-audio-lang-start");
    if (closeBtn) closeBtn.addEventListener("click", lsCloseAudioLangModal);
    if (cancelBtn) cancelBtn.addEventListener("click", lsCloseAudioLangModal);
    modal.addEventListener("click", function (e) {
      if (e.target === modal) lsCloseAudioLangModal();
    });
    ["ls-audio-lang-ja", "ls-audio-lang-en"].forEach(function (id) {
      var radio = document.getElementById(id);
      if (!radio) return;
      radio.addEventListener("change", function () {
        var lang = this.value;
        lsRenderAudioLangModalStatus(lang);
        lsUpdateAudioLangWarning(lang);
      });
    });
    if (startBtn) startBtn.addEventListener("click", function () {
      var lang = lsSelectedAudioLangValue();
      lsCloseAudioLangModal();
      lsBatchAudio(lang);
    });
  }

  function lsLoadCourses() {
    var select = document.getElementById("ls-course-select");
    var currentVal = select.value;
    // Keep first placeholder option, remove the rest
    while (select.options.length > 1) select.remove(1);

    apiFetch("/admin/courses")
      .then(function (res) { return res.json(); })
      .then(function (courses) {
        courses.forEach(function (c) {
          var opt = document.createElement("option");
          opt.value = c.id;
          opt.textContent = c.title;
          select.appendChild(opt);
        });
        if (currentVal) select.value = currentVal;
        lsUpdateCourseShell();
      })
      .catch(function () {});
  }

  function lsLoadScripts(courseId) {
    var listEl = document.getElementById("ls-chunk-list");
    listEl.innerHTML = '<div style="padding:16px;color:var(--color-text-tertiary);font-size:13px">読み込み中...</div>';

    apiFetch("/admin/courses/" + courseId + "/lecture-scripts")
      .then(function (res) {
        if (!res.ok) throw new Error("Failed to load scripts");
        return res.json();
      })
      .then(function (chunks) {
        // 音声準備確認フロー (Issue #491) §2-2: 選択が切り替わっていたら遅れて届いた
        // 応答は破棄する（前コースの chunks で音声生成が有効化されるのを防ぐ）。
        if (lsState.courseId !== courseId) return;
        lsState.chunks = chunks;
        lsState.scriptsLoaded = true;
        lsState.selectedChunkId = null;
        lsState.componentsByChunk = {};
        lsState.claimsByChunk = {};
        lsState.claimMetaByChunk = {};
        lsState.componentsBySection = {};
        lsState.graphByDocument = {};
        lsState.selectedScope = null;
        lsState.selectedTheoryComponentId = null;
        lsState.analysisStatus = null;
        lsState.pipelineTask = null;
        lsRenderChunkList();
        lsRenderLeftPanel();
        lsClearEditor();
        lsRefreshAnalysisStatus(courseId);
        // Issue #139: 進行中タスクがあればポーリング状態に復帰
        lsCheckActiveTask(courseId);
        // Issue #232: コース構造とコンポーネントを非同期ロード
        lsLoadCourseStructure(courseId);
        lsLoadCourseComponents(courseId);
        // 再構成ループ (R層, G4-R): レビューキュー直行ボタンの件数バッジを更新
        lsRefreshReconReviewBadge(courseId);
      })
      .catch(function () {
        // 音声準備確認フロー (Issue #491): 読み込み失敗も「読み込み完了（結果は空）」
        // として扱い、音声生成を fail-closed で無効のままにする。scripts の失敗時は
        // 後続の lsLoadCourseStructure が走らないため、両フラグをここで確定させて
        // readiness が「読み込み中」のまま固まらないようにする。
        if (lsState.courseId !== courseId) return;
        lsState.scriptsLoaded = true;
        lsState.structureLoaded = true;
        listEl.innerHTML = '<div style="padding:16px;color:var(--color-text-danger);font-size:13px">読み込みに失敗しました</div>';
        lsUpdateCourseControls();
      });
  }

  // ── Issue #232: 左ペインタブ管理 ───────────────────────────────────────

  function lsResetWorkspaceForNavTab(tab) {
    lsState.selectedChunkId = null;
    lsState.selectedScope = null;
    lsState.selectedTheoryComponentId = null;
    lsState.displayView = "preview";
    if (tab === "course") {
      lsState.view = "edit";
      lsClearEditor("コースのトピックを選択すると授業用ドラフトが表示されます", "トピックを選択してください");
    } else if (tab === "document") {
      lsState.view = "edit";
      lsClearEditor("チャンクを選択すると編集ワークベンチが表示されます", "チャンクを選択してください");
    } else if (tab === "components") {
      lsState.view = "theory";
      lsClearEditor("コンポーネントを選択すると詳細が表示されます", "コンポーネントを選択してください");
    }
    lsUpdateAssistantContext();
  }

  function lsSwitchNavTab(tab) {
    var changed = lsState.leftTab !== tab;
    lsState.leftTab = tab;
    if (changed) lsResetWorkspaceForNavTab(tab);
    document.querySelectorAll(".ls-nav-tab").forEach(function (btn) {
      btn.classList.toggle("active", btn.getAttribute("data-ls-nav") === tab);
    });
    var courseList = document.getElementById("ls-course-list");
    var chunkList = document.getElementById("ls-chunk-list");
    var componentsList = document.getElementById("ls-components-list");
    if (courseList) courseList.hidden = tab !== "course";
    if (chunkList) chunkList.hidden = tab !== "document";
    if (componentsList) componentsList.hidden = tab !== "components";
    lsUpdateWorkTabActive();
    if (tab === "course") lsRenderCourseStructure();
    if (tab === "document") lsRenderChunkList();
    if (tab === "components") lsRenderComponentsTab();
  }

  function lsRenderLeftPanel() {
    lsSwitchNavTab(lsState.leftTab || "course");
  }

  function lsLoadCourseStructure(courseId) {
    var el = document.getElementById("ls-course-list");
    if (!el) return;
    if (lsState.leftTab === "course") {
      el.innerHTML = '<div style="padding:16px;color:var(--color-text-tertiary);font-size:13px">読み込み中...</div>';
    }
    apiFetch("/admin/courses/" + courseId + "/lecture-studio/course-structure")
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) {
        // 音声準備確認フロー (Issue #491) §2-2: 遅れて届いた応答は破棄。courseId が
        // 一致する場合はデータの有無に関わらず「構造ロード完了」とし、chunks 側と
        // 合わせて readiness を確定させる（構造無し＝コース内容未完了として無効化）。
        if (lsState.courseId !== courseId) return;
        lsState.structureLoaded = true;
        lsState.courseStructure = data || null;
        // IK-0873: 注意点の表示用投影（cautions_display）が対応する保存時の値を控える
        // （編集で topic.cautions が変わったら投影は使わず入力のまま見せる）。
        ((data && data.chapters) || []).forEach(function (chapter) {
          ((chapter && chapter.topics) || []).forEach(function (t) {
            if (t) t.cautions_saved = (t.cautions || []).slice();
          });
        });
        // 教材図スタジオ（§7.3）: コース単位の figures_index を保持する。
        // 未対応バックエンドでは空オブジェクトに縮退する（プレビューは従来どおり
        // evidence_links 由来の図のみ解決する）。
        lsState.figuresIndex = (data && data.figures_index) || {};
        lsUpdateCourseControls();
        if (lsState.leftTab === "course") lsRenderCourseStructure();
      })
      .catch(function () {
        if (lsState.courseId !== courseId) return;
        lsState.structureLoaded = true;
        lsState.courseStructure = null;
        lsUpdateCourseControls();
        if (lsState.leftTab === "course") lsRenderCourseStructure();
      });
  }

  // IK-0908: 閲覧者がトピックを保存できるか（正本はサーバの course-structure.can_save —
  // 保存 API と同じ所有者判定。値が無い旧応答では従来どおり保存を試せる）。
  function lsCourseCanSave() {
    var cs = lsState.courseStructure || {};
    return cs.can_save !== false;
  }

  function lsCourseSaveNotice() {
    return (lsState.courseStructure || {}).save_notice || "";
  }

  // FastAPI の detail（文字列 or 配列）を画面に出せる文にする。
  function lsApiDetailText(body) {
    var detail = body && body.detail;
    if (!detail) return "";
    if (typeof detail === "string") return detail;
    if (detail.message) return String(detail.message);
    return "";
  }

  // IK-0910: 当該トピックのサーバ派生の値（根拠リンク・根拠の状態・付録の状態・音声）だけを
  // course-structure から取り直す。options.keepDraft のときは編集中の本文に触れず、右ペインと
  // 根拠のチップだけ描き直す（採用直後 = 保存前）。それ以外（保存後）はトピックを描き直す。
  var LS_TOPIC_SERVER_KEYS = [
    "evidence_items", "evidence_state", "cautions_display", "document_ids", "has_topic_audio",
    "uses_topic_material", "evidence_links", "linked_figure_ids", "appendix_state", "coverage",
    "work_note_state"
  ];
  function lsRefreshTopicServerFacts(topic, options) {
    var courseId = lsState.courseId;
    if (!courseId || !topic) return;
    var keepDraft = !!(options && options.keepDraft);
    apiFetch("/admin/courses/" + courseId + "/lecture-studio/course-structure")
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) {
        if (!data || lsState.courseId !== courseId) return;
        var fresh = null;
        ((data.chapters) || []).forEach(function (chapter) {
          ((chapter && chapter.topics) || []).forEach(function (t) {
            if (t && t.id === topic.id) fresh = t;
          });
        });
        if (!fresh) return;
        LS_TOPIC_SERVER_KEYS.forEach(function (key) {
          if (Object.prototype.hasOwnProperty.call(fresh, key)) topic[key] = fresh[key];
          else if (key === "appendix_state" || key === "work_note_state") topic[key] = null;
        });
        if (!keepDraft) topic.cautions_saved = (fresh.cautions || []).slice();
        // コース単位の値（保存の可否・届き方・図マップ）も新しい応答に揃える。
        if (lsState.courseStructure) {
          ["can_save", "save_notice", "share_mark", "owner_notice", "owner_display_name",
            "proposal_copy_notice", "figure_adopt_notice_parts", "delivery", "figures_index",
            "unpublished_changes_note", "versions_entry", "audio_generate_notice", "audio_request"].forEach(function (key) {
            if (Object.prototype.hasOwnProperty.call(data, key)) lsState.courseStructure[key] = data[key];
            else delete lsState.courseStructure[key];
          });
        }
        lsState.figuresIndex = data.figures_index || lsState.figuresIndex || {};
        var selected = lsGetSelectedCourseTopic();
        if (!selected || selected.id !== topic.id) return;
        if (keepDraft) {
          var chips = document.querySelector(".ls-course-draft .ls-course-evidence-chips");
          if (chips) chips.innerHTML = lsCourseEvidenceChipsHtml(topic);
          lsUpdateTopicDeliveryBlock();
          lsRenderRightPaneForTopic(topic);
        } else {
          lsRenderSelectedCourseTopic(topic);
        }
      })
      .catch(function () { /* 取り直せなくても保存・採用の結果は変わらない（fail-soft） */ });
  }

  function lsLoadCourseComponents(courseId) {
    var el = document.getElementById("ls-components-list");
    if (!el) return;
    if (lsState.leftTab === "components") {
      el.innerHTML = '<div style="padding:16px;color:var(--color-text-tertiary);font-size:13px">読み込み中...</div>';
    }
    apiFetch("/admin/courses/" + courseId + "/lecture-studio/components")
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) {
        if (!data || lsState.courseId !== courseId) return;
        lsState.courseComponents = data;
        if (lsState.leftTab === "components") lsRenderComponentsTab();
      })
      .catch(function () {
        lsState.courseComponents = null;
        if (lsState.leftTab === "components") lsRenderComponentsTab();
      });
  }

  // IK-0952: 章題が既に「第N章」で始まるなら番号を重ねない（「第1章: 第1章 …」にしない）。
  function lsChapterHeading(index, title) {
    var t = String(title || "").trim();
    if (/^第\s*[0-9０-９一二三四五六七八九十]+\s*章/.test(t)) return t;
    return "第" + (index + 1) + "章: " + t;
  }

  function lsRenderCourseStructure() {
    var el = document.getElementById("ls-course-list");
    if (!el) return;
    if (!lsState.courseId) {
      el.innerHTML = '<div style="padding:16px;color:var(--color-text-tertiary);font-size:13px">コースを選択してください</div>';
      return;
    }
    if (!lsState.courseStructure) {
      el.innerHTML = '<div style="padding:16px;color:var(--color-text-tertiary);font-size:13px">読み込み中...</div>';
      return;
    }
    var s = lsState.courseStructure;
    // IK-0952: 内部語「チャンク」を見出しに出さない（旧い状態語の落ち先）。
    var statusLabel = { draft: "未着手", partial: "一部生成", generated: "生成済み", audio_generated: "音声生成済み", no_chunks: "教材がまだありません" };
    // IK-0877: トピック教材で配信するコースでは、チャンクの数ではなくトピックの音声の
    // 揃い方を事実文で出す（サーバの topic_audio_status = core/lecture_studio_state）。
    // IK-0952: トピック教材がまだ無い（no_topics）ときもサーバの事実文を出す。
    var topicAudio = s.topic_audio_status || null;
    var metaHtml = (topicAudio && topicAudio.status && topicAudio.message)
      ? '<div class="ls-doc-meta">' + escHtml(topicAudio.message) + '</div>'
      : '<div class="ls-doc-meta">' + escHtml(statusLabel[s.course_status] || s.course_status || "") +
        (s.total_chunks > 0 ? ' (' + (s.generated_chunks || 0) + '/' + s.total_chunks + ')' : '') + '</div>';
    // IK-0950: 保存できない閲覧者（editor 共有）にはトピックを開く前に共有の印を出す（サーバの語）。
    var shareMarkHtml = s.share_mark
      ? '<div class="ls-doc-meta" data-share-mark="1">' + escHtml(s.share_mark) +
        // IK-0978: 案を渡す相手（所有者の表示名。サーバの事実文をそのまま描く）。
        (s.owner_notice ? ' <span data-owner-notice="1">' + escHtml(s.owner_notice) + '</span>' : '') +
        '</div>'
      : '';
    // IK-0951: 題名に生の TeX 記法が残るならサーバの事実文と該当の題名を出す。
    var titleNoticeHtml = s.title_notice
      ? '<div class="ls-doc-meta" data-title-notice="1">' + escHtml(s.title_notice) +
        ((s.raw_tex_titles || []).length ? '（' + escHtml((s.raw_tex_titles || []).join(" / ")) + '）' : '') + '</div>'
      : '';
    // 第 25 周 第 6 波（オーナー判断 1）: 付録がいまの根拠と違うトピックを題名で知らせ、所有者の
    // 明示操作［付録をまとめて付け直す］を出す（システムは保存済みの付録を書き直さない。文はサーバ）。
    // 第 25 周 第 7 波（IK-1054）: 対象のトピックは文の括弧に連結せず、折りたたみの一覧（1 行 1 題名・
    // 「章.トピック」番号付き）で並べ、各項目からそのトピックを開ける。
    var staleAppendixTopics = s.appendix_stale_topics || [];
    var appendixStaleHtml = (staleAppendixTopics.length && s.appendix_stale_course_notice)
      ? '<div class="ls-doc-meta ls-course-appendix-stale-all" data-appendix-stale-all="1">' +
          escHtml(s.appendix_stale_course_notice) +
          lsAppendixStaleListHtml(s, staleAppendixTopics) +
          ' <button type="button" id="ls-course-reattach-all-btn" class="ls-mini-tab" data-ui-anchor="lecture-studio.reattach-appendix-all"' +
            (s.appendix_reattach_all_notice ? ' disabled title="' + escHtml(s.appendix_reattach_all_notice) + '"' : '') +
          '>付録をまとめて付け直す</button>' +
          (s.appendix_reattach_all_notice
            ? '<div class="ls-course-muted" data-appendix-reattach-all-notice="1">' + escHtml(s.appendix_reattach_all_notice) + '</div>'
            : '') +
        '</div>'
      : '';
    // 第 25 周 第 9 波（IK-1079）: 所有者には、発行の後に保存した変更があればコースの見出しにも
    // 事実文と［版の管理を開く］（トピックの区画と同じ部品）。
    var unpublishedHtml = lsCourseCanSave() ? lsUnpublishedChangesHtml(s.delivery, true) : "";
    if (unpublishedHtml) unpublishedHtml = '<div class="ls-doc-meta" data-course-unpublished-changes="1">' + unpublishedHtml + '</div>';
    // 第 25 周 第 9 波（IK-1081）: 古い生成規則の作業メモが残るトピックを題名の一覧で（文はサーバ）。
    var workNoteTopics = s.work_note_topics || [];
    // 第 10 波（IK-1081 の残り）: 一覧を残っている場所（本文の注 / 注意点だけ）で分ける（件数なし）。
    var workNoteSummaries = s.work_note_list_summaries || {};
    var workNoteBody = workNoteTopics.filter(function (t) { return t && (t.places || []).indexOf("body") >= 0; });
    var workNoteCautions = workNoteTopics.filter(function (t) { return t && (t.places || []).indexOf("body") < 0; });
    var workNoteListsHtml = (workNoteSummaries.body
      ? lsAppendixStaleListHtml(s, workNoteBody, workNoteSummaries.body) +
        lsAppendixStaleListHtml(s, workNoteCautions, workNoteSummaries.cautions)
      : lsAppendixStaleListHtml(s, workNoteTopics, s.work_note_list_summary));
    var workNoteHtml = (workNoteTopics.length && s.work_note_course_notice)
      ? '<div class="ls-doc-meta" data-work-note-course-notice="1">' + escHtml(s.work_note_course_notice) +
          workNoteListsHtml + '</div>'
      : '';
    var html = '<div class="ls-course-header">' +
      '<div class="ls-doc-title">' + escHtml(s.title || "コース") + '</div>' +
      shareMarkHtml +
      metaHtml +
      unpublishedHtml +
      titleNoticeHtml +
      appendixStaleHtml +
      workNoteHtml +
      // 第 25 周 第 7 波（IK-1051）: 再解析で置き換わり後継の決まらない部品を指す ⚓ があることと、
      // 凍結し直しの案内（文はサーバ。自動では凍結し直さない）。
      (s.frozen_anchor_notice
        ? '<div class="ls-doc-meta" data-frozen-anchor-notice="1">' + escHtml(s.frozen_anchor_notice) + '</div>'
        : '') +
      lsReconReviewBadgeHtml() +
      lsCourseInventoryButtonHtml() +
      '</div>';

    if (!s.chapters || !s.chapters.length) {
      html += '<div style="padding:12px 16px;color:var(--color-text-tertiary);font-size:12px">章構造がありません。<br>コースビルダーでコース設計を完了してください。</div>';
      el.innerHTML = html;
      lsBindReconReviewButtons();
      lsBindCourseInventoryButtons();
      return;
    }

    s.chapters.forEach(function (chapter, ci) {
      html += '<div class="ls-course-chapter">' +
        '<span class="ls-doc-title">' + escHtml(lsChapterHeading(ci, chapter.title)) + '</span>' +
        '</div>';
      (chapter.topics || []).forEach(function (topic, ti) {
        var statusCls = "ls-topic-status-" + (topic.status || "draft");
        html += '<div class="ls-course-topic" data-chapter="' + ci + '" data-topic="' + ti + '">' +
          '<span class="ls-topic-dot ' + statusCls + '"></span>' +
          '<span class="ls-topic-label">' + (ci + 1) + '.' + (ti + 1) + ' ' + escHtml(topic.title || "") + '</span>' +
          '</div>';
      });
    });

    el.innerHTML = html;
    lsBindReconReviewButtons();
    lsBindCourseInventoryButtons();
    lsBindReattachAllAppendicesButton();
    lsBindAppendixStaleList(el);
    var unpublishedRow = el.querySelector("[data-course-unpublished-changes]");
    if (unpublishedRow) lsBindOpenVersionsButton(unpublishedRow);

    el.querySelectorAll(".ls-course-topic").forEach(function (item) {
      item.addEventListener("click", function () {
        el.querySelectorAll(".ls-course-topic").forEach(function (t) { t.classList.remove("active"); });
        item.classList.add("active");
        var ci = parseInt(item.getAttribute("data-chapter") || "0", 10);
        var ti = parseInt(item.getAttribute("data-topic") || "0", 10);
        var chapter = (lsState.courseStructure && lsState.courseStructure.chapters || [])[ci];
        var topic = chapter && (chapter.topics || [])[ti];
        if (topic) {
          lsState.selectedScope = { type: "course_topic", chapterIndex: ci, topicIndex: ti, topicId: topic.id || "" };
          lsState.selectedChunkId = null;
          lsState.selectedTheoryComponentId = null;
          lsState.view = "edit";
          lsRenderWorkspace();
        }
      });
    });
  }

  // 要素インベントリ（検出要素の一覧）: コース構造タブのコースヘッダに置く入口
  // （設計書 element_inventory_design.md §9-3）。sources の読み方は
  // lsCoursePrimaryDocumentId() と同じ（course.sources || course.data.sources）。
  function lsCourseInventorySources() {
    var course = lsState.courseStructure || {};
    var sources = course.sources || (course.data && course.data.sources) || [];
    var result = [];
    sources.forEach(function (src) {
      if (src && src.material_id) {
        result.push({ materialId: src.material_id, title: src.title || src.material_id });
      }
    });
    return result;
  }

  // 0件はボタン自体を描画しない。window.Deliberation が無い場合も同様（fail-soft）。
  function lsCourseInventoryButtonHtml() {
    if (!window.Deliberation) return "";
    var sources = lsCourseInventorySources();
    if (!sources.length) return "";
    if (sources.length === 1) {
      return '<button type="button" class="admin-action-btn ls-course-inventory-btn" ' +
        'data-ls-inventory-material-id="' + escHtml(sources[0].materialId) + '" ' +
        'data-ls-inventory-title="' + escHtml(sources[0].title) + '">検出要素</button>';
    }
    var menuItems = sources.map(function (src) {
      return '<button type="button" class="ls-menu-item ls-course-inventory-item" ' +
        'data-ls-inventory-material-id="' + escHtml(src.materialId) + '" ' +
        'data-ls-inventory-title="' + escHtml(src.title) + '"><span>' + escHtml(src.title) + '</span></button>';
    }).join("");
    return '<div class="ls-course-inventory-menu-wrap" style="position:relative;display:inline-block">' +
      '<button type="button" class="admin-action-btn ls-menu-trigger ls-course-inventory-trigger">検出要素 ▼</button>' +
      '<div class="ls-menu ls-course-inventory-menu" hidden>' + menuItems + '</div>' +
    '</div>';
  }

  // 第 25 周 第 7 波（IK-1054）: 付録が古いトピックの一覧（折りたたみ・1 行 1 題名）。番号は
  // 左のトピック一覧と同じ「章.トピック」。各項目は左の一覧の該当トピックを開く（同じ選択の経路）。
  // IK-1081: 作業メモの一覧も同じ部品（summary だけ差し替え・アンカーは付録の一覧のときだけ）。
  function lsAppendixStaleListHtml(s, staleTopics, summaryText) {
    var pos = {};
    (s.chapters || []).forEach(function (chapter, ci) {
      (chapter.topics || []).forEach(function (topic, ti) {
        if (topic && topic.id) pos[topic.id] = { ci: ci, ti: ti };
      });
    });
    var items = staleTopics.map(function (t) {
      if (!t) return "";
      var p = pos[t.id];
      var label = (p ? (p.ci + 1) + "." + (p.ti + 1) + " " : "") + (t.title || "");
      return '<li>' + (p
        ? '<button type="button" class="ls-link-btn" style="background:none;border:none;padding:0;color:var(--color-text-info,#06c);cursor:pointer;text-align:left;font-size:inherit" data-ls-stale-topic-chapter="' + p.ci +
            '" data-ls-stale-topic-index="' + p.ti + '">' + escHtml(label) + '</button>'
        : escHtml(label)) + '</li>';
    }).filter(Boolean).join("");
    if (!items) return "";
    return '<details class="ls-course-appendix-stale-list"' +
      (summaryText ? '' : ' data-ui-anchor="lecture-studio.appendix-stale-list"') + '>' +
      '<summary>' + escHtml(summaryText || s.appendix_stale_list_summary || "付録が古いトピックの一覧") + '</summary>' +
      '<ul style="margin:4px 0 4px 18px;padding:0">' + items + '</ul>' +
    '</details>';
  }

  function lsBindAppendixStaleList(el) {
    if (!el) return;
    el.querySelectorAll("[data-ls-stale-topic-chapter]").forEach(function (btn) {
      btn.onclick = function () {
        var ci = btn.getAttribute("data-ls-stale-topic-chapter");
        var ti = btn.getAttribute("data-ls-stale-topic-index");
        var row = el.querySelector('.ls-course-topic[data-chapter="' + ci + '"][data-topic="' + ti + '"]');
        if (row) {
          row.click();
          if (row.scrollIntoView) row.scrollIntoView({ block: "nearest" });
        }
      };
    });
  }

  // 第 25 周 第 7 波（IK-1053・オーナー判断: 発行は所有者の明示操作のまま）: 保存の届き方の文に、
  // 未発行の変更があるかの事実（サーバの文）と、所有者には［版の管理を開く］（V層の版の管理
  // モーダル）への入口だけを添える。自動発行・督促はしない。
  function lsTopicDeliveryInnerHtml() {
    var cs = lsState.courseStructure || {};
    var delivery = cs.delivery || {};
    if (!lsCourseCanSave() || !delivery.message) return "";
    return '<p class="ls-course-muted" data-topic-delivery-notice="1">' + escHtml(delivery.message) + '</p>' +
      lsUnpublishedChangesHtml(delivery, false);
  }

  // 第 25 周 第 9 波（IK-1079）: 未発行の変更の事実文（サーバの delivery.unpublished_changes_note）と
  // ［版の管理を開く］を描く部品は 1 つ。トピックの区画・コースの見出し（所有者・変更ありのとき）が
  // これを通す（一括付け直しの後もトピックを開かずに発行が要るかが読める）。
  function lsUnpublishedChangesHtml(delivery, onlyWhenChanged) {
    delivery = delivery || {};
    if (onlyWhenChanged && delivery.unpublished_changes !== true) return "";
    var entry = delivery.versions_entry || null;
    return (delivery.unpublished_changes_note
        ? '<p class="ls-course-muted" data-topic-unpublished-changes="' + (delivery.unpublished_changes ? "1" : "0") + '">' +
            escHtml(delivery.unpublished_changes_note) + '</p>'
        : '') +
      (entry && window.Versioning && window.Versioning.openModal
        ? '<button type="button" class="ls-mini-tab" data-ls-open-versions="1" data-ui-anchor="lecture-studio.open-versions">' +
            escHtml(entry.label || "版の管理を開く") + '</button>'
        : '');
  }

  function lsUpdateTopicDeliveryBlock() {
    var block = document.querySelector("[data-topic-delivery-block]");
    if (!block) return;
    block.innerHTML = lsTopicDeliveryInnerHtml();
    lsBindOpenVersionsButton(block);
  }

  function lsBindOpenVersionsButton(root) {
    var btn = (root || document).querySelector("[data-ls-open-versions]");
    if (!btn) return;
    btn.onclick = function () {
      var courseId = lsState.courseId;
      var cs = lsState.courseStructure || {};
      if (!courseId || !window.Versioning) return;
      window.Versioning.openModal("course", courseId, cs.title || "", {
        // 閉じた後に、未発行の変更の事実を取り直す（発行したかはサーバが比べる）。
        onClose: function () {
          if (lsState.courseId !== courseId) return;
          var topic = lsGetSelectedCourseTopic();
          if (topic) lsRefreshTopicServerFacts(topic, { keepDraft: true });
          else lsLoadCourseStructure(courseId);
        }
      });
    };
  }

  // 第 25 周 第 6 波（オーナー判断 1）: ［付録をまとめて付け直す］— 一覧（サーバの
  // appendix_stale_topics）を提示した集合として送り、所有者の 1 操作で付け直して保存する
  // （サーバが decision_context を記帳）。押す前に音声・区切りが動くことをサーバの文で確かめる。
  function lsBindReattachAllAppendicesButton() {
    var btn = document.getElementById("ls-course-reattach-all-btn");
    if (!btn) return;
    btn.onclick = function () {
      if (btn.disabled) return;
      var s = lsState.courseStructure || {};
      var confirmText = s.appendix_reattach_all_confirm || "";
      if (confirmText && !window.confirm(confirmText)) return;
      var courseId = lsState.courseId;
      btn.disabled = true;
      apiFetch("/admin/courses/" + encodeURIComponent(courseId) + "/lecture-studio/appendix/reattach-all", {
        method: "POST",
        body: JSON.stringify({
          topic_ids: (s.appendix_stale_topics || []).map(function (t) { return (t && t.id) || ""; }).filter(Boolean)
        })
      })
        .then(function (res) {
          return res.json().catch(function () { return {}; }).then(function (body) {
            if (!res.ok) throw new Error(lsApiDetailText(body) || "付録を付け直せませんでした");
            return body;
          });
        })
        .then(function (data) {
          var parts = [(data && data.notice) || ""];
          if (data && data.audio_notice) parts.push(data.audio_notice);
          if (data && data.delivery && data.delivery.message) parts.push(data.delivery.message);
          // IK-1079: 未発行の変更の事実もトピックの区画と同じサーバの文で添える（入口はコースの見出し）。
          if (data && data.delivery && data.delivery.unpublished_changes_note) parts.push(data.delivery.unpublished_changes_note);
          lsShowActionStatus(parts.filter(Boolean).join(" "), data && data.changed ? "success" : "info");
          if (courseId) lsLoadCourseStructure(courseId);
        })
        .catch(function (err) {
          lsShowActionStatus((err && err.message) || "付録を付け直せませんでした", "error");
          btn.disabled = false;
        });
    };
  }

  function lsBindCourseInventoryButtons() {
    document.querySelectorAll(".ls-course-inventory-btn").forEach(function (btn) {
      btn.onclick = function () {
        if (window.Deliberation) {
          window.Deliberation.openInventory(btn.getAttribute("data-ls-inventory-material-id"), {
            title: btn.getAttribute("data-ls-inventory-title")
          });
        }
      };
    });
    document.querySelectorAll(".ls-course-inventory-trigger").forEach(function (btn) {
      btn.onclick = function (e) {
        e.stopPropagation();
        var wrap = btn.closest(".ls-course-inventory-menu-wrap");
        var menu = wrap && wrap.querySelector(".ls-course-inventory-menu");
        if (!menu) return;
        var willOpen = menu.hidden;
        document.querySelectorAll(".ls-menu").forEach(function (m) { m.hidden = true; });
        menu.hidden = !willOpen;
      };
    });
    document.querySelectorAll(".ls-course-inventory-menu").forEach(function (menu) {
      menu.onclick = function (e) { e.stopPropagation(); };
    });
    document.querySelectorAll(".ls-course-inventory-item").forEach(function (btn) {
      btn.onclick = function () {
        var menu = btn.closest(".ls-menu");
        if (menu) menu.hidden = true;
        if (window.Deliberation) {
          window.Deliberation.openInventory(btn.getAttribute("data-ls-inventory-material-id"), {
            title: btn.getAttribute("data-ls-inventory-title")
          });
        }
      };
    });
  }

  function lsRenderComponentsTab() {
    var el = document.getElementById("ls-components-list");
    if (!el) return;
    if (!lsState.courseId) {
      el.innerHTML = '<div style="padding:16px;color:var(--color-text-tertiary);font-size:13px">コースを選択してください</div>';
      return;
    }
    var data = lsState.courseComponents;
    if (!data) {
      el.innerHTML = '<div style="padding:16px;color:var(--color-text-tertiary);font-size:13px">読み込み中...</div>';
      return;
    }
    var analysisLabel = {
      not_started: "未解析",
      pending: "解析待ち",
      running: "解析中",
      completed: "解析済み",
      failed: "解析失敗",
    };
    var html = '<div class="ls-course-header">' +
      '<div class="ls-doc-title">理論コンポーネント</div>' +
      '<div class="ls-doc-meta">' + escHtml(analysisLabel[data.analysis_status] || data.analysis_status || "") +
      ' / ' + (data.components ? data.components.length : 0) + '件</div>' +
      lsReconReviewBadgeHtml() +
      '</div>';

    if (data.analysis_status !== "completed" && (!data.components || !data.components.length)) {
      html += '<div style="padding:12px 16px;color:var(--color-text-tertiary);font-size:12px">' +
        (data.analysis_status === "running" ? "Agent解析実行中です..." :
         data.analysis_status === "pending" ? "Agent解析待ちです..." :
         "Agent解析が未完了です。<br>パイプラインを実行してコンポーネントを生成してください。") +
        '</div>';
      el.innerHTML = html;
      lsBindReconReviewButtons();
      return;
    }

    var statusLabel = { teacher_reviewed: "承認済み", rejected: "却下", draft: "下書き", candidate: "候補" };
    var reviewLabel = { teacher_review_required: "要確認", approved: "承認済み", rejected: "却下" };

    (data.components || []).forEach(function (c) {
      var depEdges = (data.all_edges || []).filter(function (e) {
        return e.target === c.id || e.from === c.id;
      });
      var depCount = depEdges.length;
      html +=
        '<div class="ls-component-item" data-component-id="' + escHtml(c.id) + '">' +
          '<div class="ls-component-head">' +
            '<span class="ls-component-name">' + escHtml(c.name || "無題") + '</span>' +
            '<span class="ls-theory-badge">' + escHtml(statusLabel[c.status] || c.status || "") + '</span>' +
          '</div>' +
          '<div class="ls-component-type">' + escHtml(c.component_type || "") + '</div>' +
          '<div class="ls-component-summary">' + escHtml((c.summary || "").substring(0, 80) + (c.summary && c.summary.length > 80 ? "..." : "")) + '</div>' +
          '<div class="ls-component-meta">' +
            'inputs: ' + (c.inputs ? c.inputs.length : 0) +
            ' / outputs: ' + (c.outputs ? c.outputs.length : 0) +
            ' / precond: ' + (c.preconditions ? c.preconditions.length : 0) +
            (depCount > 0 ? ' / 依存: ' + depCount : '') +
          '</div>' +
          '<div class="ls-component-meta">' +
            escHtml(reviewLabel[c.review_status] || c.review_status || "") +
            ' / ' + escHtml(c.maturity_level || "") +
          '</div>' +
        '</div>';
    });

    if (data.all_edges && data.all_edges.length) {
      html += '<div class="ls-course-header" style="margin-top:8px">' +
        '<div class="ls-doc-title">依存関係</div>' +
        '<div class="ls-doc-meta">' + data.all_edges.length + '件</div>' +
        '</div>';
      (data.all_edges || []).forEach(function (edge) {
        var rel = edge.relation_type || edge.edge_type || edge.type || "depends_on";
        var src = edge.source_name || edge.from || (edge.source || "").substring(0, 8);
        var tgt = edge.target_name || edge.to || (edge.target || "").substring(0, 8);
        html += '<div class="ls-component-edge">' +
          '<span class="ls-theory-ref">' + escHtml(rel) + '</span>' +
          ' ' + escHtml(src) + ' → ' + escHtml(tgt) +
          '</div>';
      });
    }

    el.innerHTML = html;
    lsBindReconReviewButtons();

    el.querySelectorAll(".ls-component-item").forEach(function (item) {
      item.addEventListener("click", function () {
        var componentId = item.getAttribute("data-component-id");
        var component = (lsState.courseComponents && lsState.courseComponents.components || []).find(function (c) { return c.id === componentId; });
        if (component) lsSelectCourseComponent(component);
      });
    });
  }

  // ────────────────────────────────────────────────────────────────────────────

  function lsRefreshAnalysisStatus(courseId) {
    if (!courseId) return;
    apiFetch("/admin/courses/" + courseId + "/analysis-status")
      .then(function (res) {
        if (!res.ok) throw new Error("Failed to load analysis status");
        return res.json();
      })
      .then(function (status) {
        if (lsState.courseId !== courseId) return;
        lsState.analysisStatus = status || null;
        lsUpdateCourseControls();
      })
      .catch(function () {
        lsState.analysisStatus = null;
        lsUpdateCourseControls();
      });
  }

  // Issue #139: コースに進行中のタスクがあれば、ボタンを無効化しポーリングを復帰させる
  function lsCheckActiveTask(courseId) {
    apiFetch("/admin/courses/" + courseId + "/tasks/active")
      .then(function (res) {
        if (!res.ok) return null;
        return res.json();
      })
      .then(function (task) {
        if (!task || !task.task_id) return;
        // コース選択が切り替わっていたら無視
        if (lsState.courseId !== courseId) return;

        var rd = task.result_data || {};
        var totalChunks = rd.total_chunks || 0;

        if (task.task_type === "audio_generation") {
          lsState.pipelineTask = { step: "audio", status: "running" };
          lsSetCourseTaskBusy(true);
          lsShowProgress(
            "音声生成が進行中です... (進捗: " + (rd.progress || 0) + "%)",
            "info"
          );
          _lsPollAudioTask(task.task_id, totalChunks);
        } else if (task.task_type === "script_generation") {
          lsState.pipelineTask = { step: "script", status: "running" };
          lsSetCourseTaskBusy(true);
          lsShowProgress(
            "スクリプト生成が進行中です... (進捗: " + (rd.progress || 0) + "%)",
            "info"
          );
          _lsPollGenerateTask(task.task_id, totalChunks);
        } else if (task.task_type === "structure_reanalysis") {
          lsState.pipelineTask = { step: "structure", status: "running" };
          lsSetCourseTaskBusy(true);
          lsShowProgress(
            "構造の再解析が進行中です... (進捗: " + (rd.progress || 0) + "%)",
            "info"
          );
          _lsPollStructureTask(task.task_id, rd.total_materials || 0);
        } else if (task.task_type === "document_pipeline") {
          var targetStage = rd.start_stage || rd.target_stage || "";
          // ステージ表示名の正本はバックエンド（lecture_studio/pipeline.py の
          // DOCUMENT_PIPELINE_STAGE_LABELS）で、document_pipeline タスクの
          // result_data には全 publish で `label` が入る。フロントに訳語表の
          // コピーを持たない（かつての lsAgentStageLabels は英語 Agent クラス名
          // のまま取り残され、「DocumentStructureAgentが進行中です...」と表示していた）。
          // 全実行（targetStage 空）はバックエンド側ラベルが "Agent Pipeline" に
          // なるため、従来どおりフロントの日本語文言を使う。
          var label = targetStage ? (rd.label || targetStage) : "パイプライン全実行";
          lsState.pipelineTask = targetStage
            ? { step: "document_pipeline", stage: targetStage, status: "running" }
            : { step: "document_pipeline", status: "running" };
          lsSetCourseTaskBusy(true);
          lsShowProgress(label + "が進行中です... (進捗: " + (rd.progress || 0) + "%)", "info");
          lsPollGenericCourseTask(task.task_id, label, "document_pipeline", targetStage);
        } else if (task.task_type === "course_content_generation") {
          lsState.pipelineTask = { step: "course_content", status: "running" };
          lsSetCourseTaskBusy(true);
          lsShowProgress("コース内容生成が進行中です... (進捗: " + (rd.progress || 0) + "%)", "info");
          lsPollCourseContentTask(task.task_id);
        } else if (
          task.task_type === "claim_extraction" ||
          task.task_type === "component_assembly" ||
          task.task_type === "component_graph_update" ||
          task.task_type === "analysis_pipeline"
        ) {
          lsSetCourseTaskBusy(true);
          var label = task.task_type === "claim_extraction" ? "構成要素の抽出" :
            task.task_type === "component_assembly" ? "論理要素の抽出" :
            task.task_type === "component_graph_update" ? "グラフ更新" : "解析パイプライン";
          var step = task.task_type === "claim_extraction" ? "claims" :
            task.task_type === "component_assembly" ? "components" :
            task.task_type === "component_graph_update" ? "graph" : "structure";
          lsState.pipelineTask = { step: step, status: "running" };
          lsShowProgress(label + "が進行中です... (進捗: " + (rd.progress || 0) + "%)", "info");
          lsPollGenericCourseTask(task.task_id, label, step);
        }
      })
      .catch(function () { /* ignore */ });
  }

  function lsCurrentDocumentId() {
    var chunk = lsGetSelectedChunk();
    if (chunk && (chunk.document_id || chunk.material_id)) return chunk.document_id || chunk.material_id;
    if (lsState.chunks && lsState.chunks.length) return lsState.chunks[0].document_id || lsState.chunks[0].material_id || "";
    return "";
  }

  function lsSectionIdForChunk(chunk) {
    if (chunk && chunk.section_id) return chunk.section_id;
    var docId = (chunk && (chunk.document_id || chunk.material_id)) || "document";
    if (chunk && chunk.page_start) return docId + ":page_" + chunk.page_start;
    var idx = chunk && chunk.chunk_index ? Number(chunk.chunk_index) : 0;
    return docId + ":section_" + (Math.floor(idx / 4) + 1);
  }

  function lsDocumentStructure() {
    var docs = {};
    (lsState.chunks || []).forEach(function (chunk, i) {
      var docId = chunk.document_id || chunk.material_id || "document";
      if (!docs[docId]) docs[docId] = { id: docId, label: chunk.material_id || "論文", sections: {} };
      var sid = lsSectionIdForChunk(chunk);
      if (!docs[docId].sections[sid]) {
        docs[docId].sections[sid] = {
          id: sid,
          label: chunk.section_title || (chunk.page_start ? "p." + chunk.page_start : "section " + (Object.keys(docs[docId].sections).length + 1)),
          level: chunk.section_level || 0,
          order: chunk.section_order || Object.keys(docs[docId].sections).length + 1,
          chunks: [],
        };
      }
      docs[docId].sections[sid].chunks.push(Object.assign({ _position: i }, chunk));
    });
    return docs;
  }

  function lsSectionState(section) {
    var key = section.id;
    var components = lsState.componentsBySection[key] || [];
    var warnings = components.filter(function (c) {
      return c.validation_warnings && c.validation_warnings.length;
    }).length;
    if (!components.length) return "論理要素: 0";
    return "論理要素: " + components.length + (warnings ? " / 警告: " + warnings : "");
  }

  function lsClaimState(chunkId) {
    var claims = lsState.claimsByChunk[chunkId] || [];
    if (!claims.length) return "";
    var unreviewed = claims.filter(function (claim) {
      return claim.review_status !== "teacher_approved";
    }).length;
    return ' <span class="ls-chunk-theory-state">主張: ' + claims.length + " / 未レビュー: " + unreviewed + "</span>";
  }

  function lsRenderChunkList() {
    var listEl = document.getElementById("ls-chunk-list");
    var audioAllBtn = document.getElementById("ls-audio-all-btn");
    var settingsBtn = document.getElementById("ls-settings-btn");

    if (!lsState.chunks || lsState.chunks.length === 0) {
      listEl.innerHTML = '<div style="padding:16px;color:var(--color-text-tertiary);font-size:13px">' +
        '教材のチャンクが見つかりません。<br>' +
        '教材がコースに紐づけられているか、PDF解析が完了しているかを確認してください。</div>';
      if (audioAllBtn) audioAllBtn.disabled = true;
      if (settingsBtn) settingsBtn.disabled = !lsState.courseId;
      lsUpdateCourseControls();
      return;
    }

    lsUpdateCourseControls();
    var html = "";
    var docs = lsDocumentStructure();
    Object.keys(docs).forEach(function (docId) {
      var docActive = lsState.selectedScope && lsState.selectedScope.type === "paper" && lsState.selectedScope.documentId === docId ? " active" : "";
      var graph = lsState.graphByDocument[docId];
      var graphState = graph && graph.validation_results ? "グラフ警告: " + graph.validation_results.length : "グラフ警告: -";
      html += '<div class="ls-doc-node' + docActive + '" data-doc-id="' + escHtml(docId) + '">' +
        '<span class="ls-doc-title">' + escHtml(docs[docId].label || "論文") + '</span>' +
        '<span class="ls-doc-meta">' + escHtml(graphState) + '</span>' +
        '</div>';
      Object.keys(docs[docId].sections).forEach(function (sid) {
        var section = docs[docId].sections[sid];
        var sectionActive = lsState.selectedScope && lsState.selectedScope.type === "section" && lsState.selectedScope.sectionId === sid ? " active" : "";
        html += '<div class="ls-section-node' + sectionActive + '" data-section-id="' + escHtml(sid) + '" data-doc-id="' + escHtml(docId) + '">' +
          '<span class="ls-doc-title">' + escHtml(section.label) + '</span>' +
          '<span class="ls-doc-meta">' + escHtml(lsSectionState(section)) + '</span>' +
          '</div>';
        section.chunks.forEach(function (c, i) {
          var active = c.chunk_id === lsState.selectedChunkId && (!lsState.selectedScope || lsState.selectedScope.type === "chunk") ? " active" : "";
          var preview = (c.text || "").substring(0, 40).replace(/\n/g, " ");
          if (c.text && c.text.length > 40) preview += "...";
          var theoryState = lsChunkTheoryState(c.chunk_id) + lsClaimState(c.chunk_id);
          // レクチャースライド同期 (migration 040 Phase 3): 表示/読み上げのスライド分割数が
          // 一致しないチャンクに ⚠ を添える（既存の status 表示は壊さない）。
          var slideMismatchBadge = lsChunkSlideMismatch(c)
            ? '<span class="ls-slide-mismatch-badge" title="表示テキストと読み上げテキストのスライド区切り数が一致していません">⚠</span>'
            : "";
          html +=
            '<div class="ls-chunk-item ls-chunk-child' + active + '" data-chunk-id="' + escHtml(c.chunk_id) + '">' +
              '<span class="ls-chunk-status ' + escHtml(c.status) + '"></span>' +
              '<span class="ls-chunk-label">chunk ' + (c.chunk_index || i) + " " + escHtml(preview) + theoryState + slideMismatchBadge + '</span>' +
            '</div>';
        });
      });
    });
    listEl.innerHTML = html;

    // Bind click handlers
    listEl.querySelectorAll(".ls-doc-node").forEach(function (item) {
      item.addEventListener("click", function () {
        lsSelectPaper(this.getAttribute("data-doc-id"));
      });
    });
    listEl.querySelectorAll(".ls-section-node").forEach(function (item) {
      item.addEventListener("click", function () {
        lsSelectSection(this.getAttribute("data-doc-id"), this.getAttribute("data-section-id"));
      });
    });
    listEl.querySelectorAll(".ls-chunk-item").forEach(function (item) {
      item.addEventListener("click", function () {
        var chunkId = this.getAttribute("data-chunk-id");
        lsSelectChunk(chunkId);
      });
    });
  }

  function lsSelectChunk(chunkId) {
    lsStopSlideAudioPlayback();
    lsState.selectedChunkId = chunkId;
    lsState.selectedScope = { type: "chunk", chunkId: chunkId };
    lsState.selectedTheoryComponentId = null;
    var chunk = lsGetSelectedChunk();
    if (!chunk) return;

    // Update active class
    document.querySelectorAll(".ls-chunk-item").forEach(function (el) {
      el.classList.remove("active");
      if (el.getAttribute("data-chunk-id") === chunkId) el.classList.add("active");
    });

    lsState.displayView = "preview";
    lsRenderWorkspace();
    lsLoadTheoryComponentsForChunk(chunkId);
    lsLoadClaimsForChunk(chunk);

    document.getElementById("ls-rewrite-prompt").disabled = false;
    document.getElementById("ls-rewrite-btn").disabled = false;
    document.getElementById("ls-save-btn").disabled = false;

    // Show formulas
    lsRenderFormulas(chunk.formulas || []);
  }

  function lsSelectSection(documentId, sectionId) {
    lsStopSlideAudioPlayback();
    var first = null;
    (lsState.chunks || []).some(function (chunk) {
      if ((chunk.document_id || chunk.material_id) === documentId && lsSectionIdForChunk(chunk) === sectionId) {
        first = chunk;
        return true;
      }
      return false;
    });
    if (first) lsState.selectedChunkId = first.chunk_id;
    lsState.selectedScope = { type: "section", documentId: documentId, sectionId: sectionId };
    lsState.selectedTheoryComponentId = null;
    lsState.view = "theory";
    lsUpdateWorkTabActive();
    lsLoadSectionComponents(documentId, sectionId);
    lsRenderChunkList();
    lsRenderWorkspace();
  }

  function lsSelectPaper(documentId) {
    lsStopSlideAudioPlayback();
    var first = (lsState.chunks || []).find(function (chunk) {
      return (chunk.document_id || chunk.material_id) === documentId;
    });
    if (first) lsState.selectedChunkId = first.chunk_id;
    lsState.selectedScope = { type: "paper", documentId: documentId };
    lsState.selectedTheoryComponentId = null;
    lsState.view = "graph";
    lsUpdateWorkTabActive();
    lsLoadComponentGraph(documentId, false);
    lsRenderChunkList();
    lsRenderWorkspace();
  }

  function lsGetSelectedCourseComponent() {
    var componentId = lsState.selectedTheoryComponentId;
    if (!componentId || !lsState.courseComponents || !lsState.courseComponents.components) return null;
    return lsState.courseComponents.components.find(function (component) {
      return component.id === componentId;
    }) || null;
  }

  function lsSelectCourseComponent(component) {
    if (!component) return;
    lsState.selectedTheoryComponentId = component.id;
    lsState.selectedScope = { type: "component", componentId: component.id };
    lsState.view = "theory";
    lsUpdateWorkTabActive();
    document.querySelectorAll(".ls-component-item").forEach(function (el) {
      el.classList.toggle("active", el.getAttribute("data-component-id") === component.id);
    });
    lsRenderWorkspace();
  }

  function lsGetSelectedChunk() {
    for (var i = 0; i < lsState.chunks.length; i++) {
      if (lsState.chunks[i].chunk_id === lsState.selectedChunkId) return lsState.chunks[i];
    }
    return null;
  }

  function lsGetSelectedCourseTopic() {
    if (!lsState.selectedScope || lsState.selectedScope.type !== "course_topic") return null;
    var chapter = (lsState.courseStructure && lsState.courseStructure.chapters || [])[lsState.selectedScope.chapterIndex];
    if (!chapter) return null;
    return (chapter.topics || [])[lsState.selectedScope.topicIndex] || null;
  }

  function lsScopeHasDocumentContext(scope) {
    if (!scope) return false;
    return scope.type === "paper" || scope.type === "section" || scope.type === "chunk";
  }

  function lsEnsureWorkspace() {
    var workspace = document.getElementById("ls-workspace");
    if (document.getElementById("ls-display-text")) return workspace;
    var tpl = document.getElementById("ls-workspace-template");
    workspace.innerHTML = "";
    workspace.appendChild(tpl.content.cloneNode(true));

    document.getElementById("ls-evidence-tabs").addEventListener("click", function (e) {
      var btn = e.target.closest("[data-ls-evidence]");
      if (!btn) return;
      lsState.evidenceView = btn.getAttribute("data-ls-evidence") || "pdf";
      lsRenderWorkspace();
    });
    document.getElementById("ls-display-tabs").addEventListener("click", function (e) {
      var btn = e.target.closest("[data-ls-display]");
      if (!btn) return;
      if (lsState.displayView === "slides" && btn.getAttribute("data-ls-display") !== "slides") {
        lsStopSlideAudioPlayback();
      }
      lsState.displayView = btn.getAttribute("data-ls-display") || "preview";
      lsRenderWorkspace();
    });
    document.getElementById("ls-display-text").addEventListener("input", function () {
      var chunk = lsGetSelectedChunk();
      if (chunk) {
        chunk.display_text = this.value;
        chunk.text = this.value;
      }
      // チャンクの読み上げ文は表示テキストに追随する。かつては #ls-sync-spoken で
      // 切り替えられる想定だったが、そのチェックボックスは到達不能（表示条件の
      // view === "audio" に入る経路が無い）で既定 ON のままだったため、2026-09-05 に
      // 撤去して従来の実挙動をそのまま定数化した。
      document.getElementById("ls-spoken-text").value = this.value;
      if (chunk) chunk.spoken_text = this.value;
      lsRenderDisplayPreview();
    });
    document.getElementById("ls-spoken-text").addEventListener("input", function () {
      var chunk = lsGetSelectedChunk();
      if (chunk) chunk.spoken_text = this.value;
    });
    // レクチャースライド同期 (migration 040 Phase 3): どちらの textarea に最後に
    // フォーカスしていたかを覚えておく（「スライド区切りを挿入」の挿入先判定に使う）。
    document.getElementById("ls-display-text").addEventListener("focus", function () {
      lsSlideToolsLastFocus = "ls-display-text";
    });
    document.getElementById("ls-spoken-text").addEventListener("focus", function () {
      lsSlideToolsLastFocus = "ls-spoken-text";
    });
    // 整合インジケータ・スライドタブのライブ更新（描画は debounce 300ms）。
    document.getElementById("ls-display-text").addEventListener("input", function () {
      lsUpdateSlideIndicatorsDebounced();
    });
    document.getElementById("ls-spoken-text").addEventListener("input", function () {
      lsUpdateSlideIndicatorsDebounced();
    });
    var insertSlideMarkerBtn = document.getElementById("ls-insert-slide-marker-btn");
    if (insertSlideMarkerBtn) {
      insertSlideMarkerBtn.addEventListener("click", function () {
        lsInsertSlideMarker();
      });
    }
    var extractBtn = document.getElementById("ls-extract-theory-btn");
    if (extractBtn) {
      extractBtn.addEventListener("click", function () {
        var chunk = lsGetSelectedChunk();
        if (!chunk || lsState.theoryLoading) return;
        if (lsState.selectedScope && lsState.selectedScope.type === "section") {
          lsAssembleSectionComponents(lsState.selectedScope.documentId, lsState.selectedScope.sectionId);
        } else {
          lsExtractTheoryComponents(chunk.chunk_id);
        }
      });
    }
    var claimsBtn = document.getElementById("ls-extract-claims-btn");
    if (claimsBtn) {
      claimsBtn.addEventListener("click", function () {
        var chunk = lsGetSelectedChunk();
        if (!chunk || lsState.claimsLoading) return;
        lsExtractClaims(chunk);
      });
    }
    var graphBtn = document.getElementById("ls-refresh-graph-btn");
    if (graphBtn) {
      graphBtn.addEventListener("click", function () {
        var docId = lsCurrentDocumentId();
        if (!docId || lsState.graphLoading) return;
        lsLoadComponentGraph(docId, true);
      });
    }
    lsApplyRightPaneVisibility();
    return workspace;
  }

  function lsBindTheoryCardActions(container) {
    if (!container) return;
    container.querySelectorAll("[data-theory-action]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var card = this.closest(".ls-theory-card");
        var component = lsFindTheoryComponent(card.getAttribute("data-component-id")) || lsGetSelectedCourseComponent();
        var action = this.getAttribute("data-theory-action");
        if (!component) return;
        if (action === "open") lsOpenTheoryDetail(component);
        if (action === "insert") lsInsertTheoryChip(component);
        if (action === "approve") lsSaveTheoryComponent(component, { status: "teacher_reviewed" });
        if (action === "reject") lsRejectTheoryComponent(component);
        if (action === "endorse") lsOpenEndorsementModal(component);
        if (action === "deliberate") {
          if (window.Deliberation) {
            window.Deliberation.openElement("theory_component", component.id, {
              documentId: lsTheoryElementDocumentId(component),
              title: component.name || "",
            });
          }
        }
      });
    });
  }

  function lsRenderSelectedCourseComponent(component) {
    lsEnsureWorkspace();
    var metaEl = document.getElementById("ls-chunk-meta");
    if (metaEl) metaEl.textContent = "論理コンポーネント: " + (component.name || "無題");

    var sourceEl = document.getElementById("ls-source-text");
    var displayEl = document.getElementById("ls-display-text");
    var spokenEl = document.getElementById("ls-spoken-text");
    var formulasEl = document.getElementById("ls-formulas");
    if (sourceEl) sourceEl.textContent = "";
    if (displayEl) {
      displayEl.value = "";
      displayEl.disabled = true;
      displayEl.hidden = true;
    }
    if (spokenEl) {
      spokenEl.value = "";
      spokenEl.disabled = true;
      spokenEl.hidden = true;
    }

    document.getElementById("ls-display-tabs").hidden = true;
    document.getElementById("ls-evidence-tabs").hidden = true;
    document.getElementById("ls-left-pane").hidden = true;
    document.getElementById("ls-right-pane").hidden = true;
    var splitEl = document.querySelector("#ls-workspace .ls-split");
    if (splitEl) splitEl.hidden = true;
    document.getElementById("ls-structure-panel").hidden = true;
    document.getElementById("ls-theory-panel").hidden = false;
    document.getElementById("ls-claims-panel").hidden = true;
    document.getElementById("ls-graph-panel").hidden = true;
    document.getElementById("ls-display-preview").hidden = true;
    document.getElementById("ls-pdf-view").hidden = true;
    if (formulasEl) formulasEl.hidden = true;

    var extractBtn = document.getElementById("ls-extract-theory-btn");
    if (extractBtn) {
      extractBtn.textContent = "論理要素候補を抽出";
      extractBtn.disabled = true;
    }
    var container = document.getElementById("ls-theory-components");
    if (!container) return;
    container.innerHTML =
      '<div class="ls-theory-current">選択中コンポーネント</div>' +
      lsTheoryCardHtml(component);
    lsBindTheoryCardActions(container);
  }

  function lsRenderSelectedCourseTopic(topic) {
    lsEnsureWorkspace();
    lsState.view = "edit";
    lsUpdateWorkTabActive();
    var metaEl = document.getElementById("ls-chunk-meta");
    if (metaEl) {
      var confidence = topic.content_confidence && topic.content_confidence !== "none"
        ? " / " + topic.content_confidence
        : "";
      metaEl.textContent = "コーストピック: " + (topic.title || "無題") + confidence;
    }

    var sourceEl = document.getElementById("ls-source-text");
    var displayEl = document.getElementById("ls-display-text");
    var spokenEl = document.getElementById("ls-spoken-text");
    var leftTitle = document.getElementById("ls-left-title");
    var rightTitle = document.getElementById("ls-right-title");
    if (leftTitle) leftTitle.textContent = "授業用ドラフト";
    if (rightTitle) rightTitle.textContent = "根拠リンク";
    if (sourceEl) {
      sourceEl.innerHTML = lsCourseDraftHtml(topic);
      sourceEl.hidden = false;
      lsBindCourseDraftControls(topic);
      lsHydrateFigureEmbeds(sourceEl);
    }
    if (displayEl) {
      displayEl.value = lsTopicStudentMaterialSource(topic);
      displayEl.disabled = true;
      displayEl.hidden = true;
    }
    if (spokenEl) {
      spokenEl.value = topic.spoken_script || topic.content || topic.summary || "";
      spokenEl.disabled = true;
      spokenEl.hidden = true;
    }

    document.getElementById("ls-display-tabs").hidden = true;
    document.getElementById("ls-evidence-tabs").hidden = true;
    // 再構成ループ (R層): コーストピックでは根拠リンク⇄つまづきトグルを出す
    var stumbleTabs = document.getElementById("ls-stumble-tabs");
    if (stumbleTabs) stumbleTabs.hidden = false;
    document.getElementById("ls-left-pane").hidden = false;
    document.getElementById("ls-right-pane").hidden = false;
    var splitEl = document.querySelector("#ls-workspace .ls-split");
    if (splitEl) splitEl.hidden = false;
    document.getElementById("ls-structure-panel").hidden = true;
    document.getElementById("ls-theory-panel").hidden = true;
    document.getElementById("ls-claims-panel").hidden = true;
    document.getElementById("ls-graph-panel").hidden = true;
    document.getElementById("ls-pdf-view").hidden = true;
    document.getElementById("ls-source-text").hidden = false;
    document.getElementById("ls-display-preview").hidden = false;

    lsRenderRightPaneForTopic(topic);
    var saveBtn = document.getElementById("ls-save-btn");
    // IK-0908: 保存は所有者だけ。editor 共有では押せないことと理由を、押す前に示す。
    if (saveBtn) {
      saveBtn.disabled = !lsCourseCanSave();
      saveBtn.title = lsCourseCanSave() ? "" : lsCourseSaveNotice();
    }
    var rewriteBtn = document.getElementById("ls-rewrite-btn");
    if (rewriteBtn) rewriteBtn.disabled = true;
    lsApplyRightPaneVisibility();
    lsUpdateAssistantContext();
  }

  // 再構成ループ (R層): 右ペインを現在のモード（根拠リンク / つまづき）で描画する。
  function lsRenderRightPaneForTopic(topic) {
    var rightTitle = document.getElementById("ls-right-title");
    var preview = document.getElementById("ls-display-preview");
    var tabs = document.getElementById("ls-stumble-tabs");
    if (tabs) {
      tabs.querySelectorAll("[data-ls-rightmode]").forEach(function (btn) {
        var active = btn.getAttribute("data-ls-rightmode") === lsState.rightPaneMode;
        btn.classList.toggle("active", active);
        btn.onclick = function () {
          lsState.rightPaneMode = btn.getAttribute("data-ls-rightmode") || "evidence";
          lsRenderRightPaneForTopic(topic);
        };
      });
    }
    if (!preview) return;
    if (lsState.rightPaneMode === "figures") {
      // 教材図スタジオ（teaching_figure_studio_design.md §5.3）: 図の提案ペイン。
      if (rightTitle) rightTitle.textContent = "図の提案";
      lsRenderFigureSuggestionsPane(topic, preview);
    } else if (lsState.rightPaneMode === "stumble") {
      if (rightTitle) rightTitle.textContent = "つまづき";
      preview.innerHTML = '<div class="ls-course-muted">つまづきの集計を読み込み中…</div>';
      lsLoadStumbleSummary(topic, preview);
    } else {
      if (rightTitle) rightTitle.textContent = "根拠リンク";
      preview.innerHTML = lsCourseEvidenceHtml(topic);
      lsBindCourseEvidenceCards(topic, preview);
    }
  }

  // ── 図の提案（教材図スタジオ, teaching_figure_studio_design.md §5.3）─────────
  // 右ペイン第3トグル。保存済み候補の一覧 + [提案を生成] + カードごとの
  // [この図を作る] / [却下]。confidence は API が返す段階ラベルのみ描画する（FG8）。
  // 取得はトグルを開いた最初の1回だけ（ポーリングしない・FG6）。

  function lsFigureSuggestionsBasePath(topicId) {
    return "/admin/courses/" + encodeURIComponent(lsState.courseId) +
      "/topics/" + encodeURIComponent(topicId) + "/figure-suggestions";
  }

  function lsRenderFigureSuggestionsPane(topic, container) {
    var topicId = topic.id || "";
    if (!lsState.courseId || !topicId) {
      container.innerHTML = '<div class="ls-course-muted">トピックを選ぶと図の提案を確認できます。</div>';
      return;
    }
    var cached = lsState.figureSuggestionsByTopic[topicId];
    if (!cached) {
      container.innerHTML = '<div class="ls-course-muted">図の提案を読み込み中…</div>';
      lsLoadFigureSuggestions(topic, container);
      return;
    }
    container.innerHTML = lsFigureSuggestionsHtml(cached);
    lsBindFigureSuggestions(topic, container);
  }

  function lsLoadFigureSuggestions(topic, container) {
    var topicId = topic.id || "";
    apiFetch(lsFigureSuggestionsBasePath(topicId))
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) {
        if (lsState.rightPaneMode !== "figures") return;
        lsState.figureSuggestionsByTopic[topicId] = data || { suggestions: [] };
        lsRenderFigureSuggestionsPane(topic, container);
      })
      .catch(function () {
        container.innerHTML = lsFigureSuggestionsWrapperHtml(
          lsFigureSuggestionsToolbarHtml() +
          '<div class="ls-course-muted">図の提案を取得できませんでした。' +
          '<br>[提案を生成] で作成できます。</div>'
        );
        lsBindFigureSuggestions(topic, container);
      });
  }

  // ペイン全体を包む担体（インスペクト・モードのアンカー）。
  function lsFigureSuggestionsWrapperHtml(inner) {
    return '<div class="ls-figure-suggestions" data-ui-anchor="lecture-studio.figure-suggestions">' +
      inner +
    '</div>';
  }

  // サーバが note を返さなかった場合の控えの事実文（数値・原因の推測を書かない）。
  var LS_FIGURE_SUGGEST_DEGRADED_FALLBACK =
    "AIによる提案の生成に失敗しました。時間をおいて再度お試しください。";

  function lsFigureSuggestionsToolbarHtml() {
    return '<div class="ls-figure-suggestions-toolbar">' +
      '<button type="button" class="ls-mini-tab" id="ls-figure-suggest-generate" ' +
        'data-ui-anchor="lecture-studio.figure-suggestions-generate">提案を生成</button>' +
    '</div>';
  }

  function lsFigureSuggestionStatusLabel(status) {
    var labels = { candidate: "候補", accepted: "作成中", dismissed: "却下", superseded: "差し替え済み" };
    return labels[status] || status || "";
  }

  function lsFigureSuggestionCardHtml(suggestion) {
    var kindLabel = suggestion.figure_kind_label ||
      (window.FigureStudio && window.FigureStudio.FIGURE_KIND_LABELS
        ? (window.FigureStudio.FIGURE_KIND_LABELS[suggestion.figure_kind] || suggestion.figure_kind || "")
        : (suggestion.figure_kind || ""));
    var status = suggestion.status || "candidate";
    // [この図を作る] は候補・作成中の両方で押せる。[却下] は候補のみ
    // （accepted / dismissed への再判断はサーバが 409 を返すため、押せる形にしない）。
    var buildable = status === "candidate" || status === "accepted";
    var dismissable = status === "candidate";
    return '<div class="ls-figure-suggestion-card" data-figure-suggestion-id="' + escHtml(suggestion.id) + '">' +
      '<div class="ls-figure-suggestion-head">' +
        '<span class="ls-figure-suggestion-kind">' + escHtml(kindLabel) + '</span>' +
        (status !== "candidate"
          ? '<span class="ls-figure-suggestion-status">' + escHtml(lsFigureSuggestionStatusLabel(status)) + '</span>'
          : '') +
        (suggestion.confidence_label
          ? '<span class="ls-figure-suggestion-confidence">' + escHtml(suggestion.confidence_label) + '</span>'
          : '') +
      '</div>' +
      (suggestion.gap_reason
        ? '<div class="ls-figure-suggestion-reason">' + escHtml(suggestion.gap_reason) + '</div>'
        : '') +
      (suggestion.figure_brief
        ? '<div class="ls-figure-suggestion-brief">' + escHtml(suggestion.figure_brief) + '</div>'
        : '') +
      (suggestion.anchor_excerpt
        ? '<button type="button" class="ls-figure-suggestion-anchor" data-figure-suggestion-anchor="' +
            escHtml(suggestion.anchor_excerpt) + '" title="教材の該当箇所へ移動します">' +
            '「' + escHtml(lsShortSummary(suggestion.anchor_excerpt, 120)) + '」' +
          '</button>'
        : '') +
      (suggestion.signal_basis
        ? '<div class="ls-figure-suggestion-basis">' + escHtml(lsFigureSignalBasisLabel(suggestion.signal_basis)) + '</div>'
        : '') +
      (buildable || dismissable
        ? '<div class="ls-figure-suggestion-actions">' +
            (buildable
              ? '<button type="button" class="admin-action-btn" data-figure-suggestion-build="' +
                  escHtml(suggestion.id) + '">この図を作る</button>'
              : '') +
            (dismissable
              ? '<button type="button" class="admin-action-btn" data-figure-suggestion-dismiss="' +
                  escHtml(suggestion.id) + '">却下</button>'
              : '') +
          '</div>'
        : '') +
    '</div>';
  }

  function lsFigureSignalBasisLabel(basis) {
    var labels = {
      text_analysis: "根拠: 教材本文の解析",
      learner_signals: "根拠: 学習者の記録の集計",
      both: "根拠: 教材本文の解析と学習者の記録の集計"
    };
    return labels[basis] || basis || "";
  }

  function lsFigureSuggestionsHtml(data) {
    var suggestions = (data && data.suggestions) || [];
    var visible = suggestions.filter(function (s) {
      return s && s.status !== "superseded";
    });
    var html = lsFigureSuggestionsToolbarHtml();
    // 生成失敗（degraded）は「候補ゼロ」と区別して、サーバの事実文をそのまま出す。
    // 黙って空一覧にすると「この教材に提案は無い」と誤読される（レビュー M4）。
    if (data && data.degraded) {
      html += '<div class="ls-course-muted ls-figure-suggestions-degraded">' +
        escHtml(data.note || LS_FIGURE_SUGGEST_DEGRADED_FALLBACK) +
        '</div>';
    }
    if (!visible.length) {
      if (!(data && data.degraded)) {
        html += '<div class="ls-course-muted">このトピックの図の提案はまだありません。' +
          '<br>[提案を生成] を押すと、教材本文と学習者の記録の集計から候補を作ります。</div>';
      }
      return lsFigureSuggestionsWrapperHtml(html);
    }
    html += '<div class="ls-figure-suggestions-list">' +
      visible.map(function (s) { return lsFigureSuggestionCardHtml(s); }).join("") +
    '</div>';
    return lsFigureSuggestionsWrapperHtml(html);
  }

  function lsBindFigureSuggestions(topic, container) {
    var generateBtn = container.querySelector("#ls-figure-suggest-generate");
    if (generateBtn) {
      generateBtn.addEventListener("click", function () {
        lsGenerateFigureSuggestions(topic, container, generateBtn);
      });
    }
    container.querySelectorAll("[data-figure-suggestion-anchor]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        lsFocusDraftText(btn.getAttribute("data-figure-suggestion-anchor"));
      });
    });
    container.querySelectorAll("[data-figure-suggestion-build]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var id = btn.getAttribute("data-figure-suggestion-build");
        lsOpenFigureStudioForSuggestion(topic, id);
      });
    });
    container.querySelectorAll("[data-figure-suggestion-dismiss]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var id = btn.getAttribute("data-figure-suggestion-dismiss");
        btn.disabled = true;
        apiFetch("/admin/courses/" + encodeURIComponent(lsState.courseId) +
          "/figure-suggestions/" + encodeURIComponent(id) + "/dismiss", { method: "POST" })
          .then(function (res) {
            if (res.ok) {
              lsState.figureSuggestionsByTopic[topic.id || ""] = null;
              lsRenderRightPaneForTopic(topic);
              return null;
            }
            // 409 = 右ペインのキャッシュが古く、既に判断済み（サーバの事実文を見せて
            // 一覧を再取得する。エラー扱いにしない）
            return res.json().catch(function () { return null; }).then(function (body) {
              var detail = body && body.detail;
              if (res.status === 409) {
                lsShowActionStatus(detail || "この提案はすでに判断済みです。", "info");
                lsState.figureSuggestionsByTopic[topic.id || ""] = null;
                lsRenderRightPaneForTopic(topic);
                return null;
              }
              var err = new Error(detail || ("status " + res.status));
              err.detail = detail;
              throw err;
            });
          })
          .catch(function (err) {
            btn.disabled = false;
            lsShowActionStatus((err && err.detail) || "提案の却下に失敗しました", "error");
          });
      });
    });
  }

  function lsGenerateFigureSuggestions(topic, container, btn) {
    var topicId = topic.id || "";
    var cached = lsState.figureSuggestionsByTopic[topicId];
    var hasCandidate = ((cached && cached.suggestions) || []).some(function (s) {
      return s && s.status === "candidate";
    });

    function doGenerate() {
      btn.disabled = true;
      btn.textContent = "生成中…";
      apiFetch(lsFigureSuggestionsBasePath(topicId) + "/generate", { method: "POST" })
        .then(function (res) {
          return res.json().catch(function () { return {}; }).then(function (body) {
            if (!res.ok) {
              var err = new Error((body && body.detail) || ("status " + res.status));
              err.detail = body && body.detail;
              throw err;
            }
            return body;
          });
        })
        .then(function (data) {
          var degraded = !!(data && data.degraded);
          lsState.figureSuggestionsByTopic[topicId] = {
            suggestions: (data && data.suggestions) || [],
            // degraded = 生成そのものが失敗（候補ゼロではない）。ペインにも残す。
            degraded: degraded,
            note: (data && data.note) || ""
          };
          if (degraded) {
            lsShowActionStatus(
              (data && data.note) || LS_FIGURE_SUGGEST_DEGRADED_FALLBACK, "error",
            );
          } else if (data && data.dropped) {
            lsShowActionStatus("提案を生成しました（本文と対応が取れなかった候補は保存していません）", "info");
          } else {
            lsShowActionStatus("提案を生成しました", "success");
          }
          lsRenderRightPaneForTopic(topic);
        })
        .catch(function (err) {
          btn.disabled = false;
          btn.textContent = "提案を生成";
          lsShowActionStatus((err && err.detail) || "提案の生成に失敗しました", "error");
        });
    }

    if (!hasCandidate) {
      doGenerate();
      return;
    }
    // 再生成は既存の候補を差し替える（判断済みの accepted / dismissed は変わらない）。
    // 事実文の確認は admin.js の共通2段確認モーダルに委ね、無ければ window.confirm へ
    // フォールバックする（deliberation.js の一括承認と同型）。
    var confirmMessage = "提案を作り直すと、まだ判断していない候補は差し替え済みになります。" +
      "作成済みの図と、却下した候補はそのまま残ります。";
    if (window.AdminDangerConfirm && typeof window.AdminDangerConfirm.open === "function") {
      window.AdminDangerConfirm.open({
        title: "図の提案の作り直し",
        message: confirmMessage,
        confirmLabel: "作り直す"
      }, doGenerate);
    } else {
      if (!window.confirm(confirmMessage)) return;
      doGenerate();
    }
  }

  function lsFindFigureSuggestion(topicId, suggestionId) {
    var cached = lsState.figureSuggestionsByTopic[topicId];
    var suggestions = (cached && cached.suggestions) || [];
    for (var i = 0; i < suggestions.length; i++) {
      if (suggestions[i] && suggestions[i].id === suggestionId) return suggestions[i];
    }
    return null;
  }

  // 提案カードの [この図を作る]: brief をプリセットにスタジオを起動する（§6.2-2）。
  // 挿入先は教材欄で、anchor_excerpt が本文にあればその位置を既定のカーソル位置にする。
  function lsOpenFigureStudioForSuggestion(topic, suggestionId) {
    if (!window.FigureStudio) return;
    var topicId = topic.id || "";
    var suggestion = lsFindFigureSuggestion(topicId, suggestionId) || {};
    var materialEl = document.getElementById("ls-course-material-text");
    var recorded = null;
    if (materialEl) {
      var pos = lsDraftOffsetForExcerpt(materialEl.value || "", suggestion.anchor_excerpt);
      if (pos < 0) {
        pos = typeof materialEl.selectionStart === "number"
          ? materialEl.selectionStart : (materialEl.value || "").length;
      }
      recorded = { selectionStart: pos, selectionEnd: pos, consumed: false };
    }
    window.FigureStudio.open({
      courseId: lsState.courseId,
      topicId: topicId,
      insertTarget: materialEl
        ? { textarea: materialEl, selectionStart: recorded.selectionStart, selectionEnd: recorded.selectionEnd }
        : null,
      preset: {
        figureBrief: suggestion.figure_brief || "",
        figureKind: suggestion.figure_kind || "",
        anchorExcerpt: suggestion.anchor_excerpt || "",
        suggestionId: suggestionId
      },
      existingOnly: false,
      figuresIndex: lsState.figuresIndex,
      documentIds: lsCourseDocumentIds(),
      countTopicReferences: lsCountTopicsReferencingFigure,
      // IK-0979: 採用の知らせは保存側と同じ値（音声の有無・届き方）から組む。
      adoptNoticeParts: (lsState.courseStructure || {}).figure_adopt_notice_parts || null,
      hasTopicAudio: !!(topic && topic.has_topic_audio),
      onInsert: function (figureId, embedText, result) {
        if (!materialEl) return;
        lsApplyFigureInsert(topic, materialEl, recorded, figureId, embedText, result);
        lsState.figureSuggestionsByTopic[topicId] = null;
      },
      onClose: lsRestoreDeferredTextareaFocus
    });
    // 提案の accepted 遷移（監査記帳はサーバ側）。失敗しても図の作成は続行できるが、
    // 409（すでに判断済み = 右ペインのキャッシュが古い）は却下側と同型に扱う:
    // サーバの事実文を表示し、一覧を取り直す（黙って握り潰さない）。
    apiFetch("/admin/courses/" + encodeURIComponent(lsState.courseId) +
      "/figure-suggestions/" + encodeURIComponent(suggestionId) + "/accept", { method: "POST" })
      .then(function (res) {
        lsState.figureSuggestionsByTopic[topicId] = null;
        if (res.ok) return null;
        return res.json().catch(function () { return null; }).then(function (body) {
          var detail = body && body.detail;
          if (res.status === 409) {
            lsShowActionStatus(detail || "この提案はすでに判断済みです。", "info");
          } else {
            lsShowActionStatus(detail || "提案の状態を更新できませんでした", "error");
          }
          if (lsState.rightPaneMode === "figures") lsRenderRightPaneForTopic(topic);
          return null;
        });
      })
      .catch(function () { /* 通信失敗は図の作成を止めない（記録のみ） */ });
  }

  // 本文中の逐語引用の位置（見つからなければ先頭40字で再試行 → -1）。
  function lsDraftOffsetForExcerpt(text, excerpt) {
    var needle = String(excerpt || "").trim();
    if (!needle || !text) return -1;
    var idx = text.indexOf(needle);
    if (idx >= 0) return idx;
    var head = needle.slice(0, 40);
    return head ? text.indexOf(head) : -1;
  }

  // 提案の anchor_excerpt → 左ドラフトの該当箇所へジャンプする
  // （lsFocusDraftEvidence と同型。編集タブでは textarea のカーソル移動、
  //  プレビュー表示中は該当要素のハイライト + スクロール）。
  function lsFocusDraftText(excerpt) {
    var needle = String(excerpt || "").trim();
    if (!needle) return false;
    var materialEl = document.getElementById("ls-course-material-text");
    if (materialEl && !materialEl.hidden) {
      var idx = lsDraftOffsetForExcerpt(materialEl.value || "", needle);
      if (idx < 0) return false;
      materialEl.focus();
      materialEl.selectionStart = idx;
      materialEl.selectionEnd = Math.min(idx + needle.length, (materialEl.value || "").length);
      // textarea は scrollIntoView が効かないため、行数から概算スクロールする。
      var before = (materialEl.value || "").slice(0, idx).split("\n").length - 1;
      var lineHeight = 20;
      try {
        var computed = window.getComputedStyle(materialEl);
        var parsed = parseFloat(computed.lineHeight);
        if (parsed > 0) lineHeight = parsed;
      } catch (e) { /* 既定値を使う */ }
      materialEl.scrollTop = Math.max(0, (before * lineHeight) - (materialEl.clientHeight / 3));
      return true;
    }
    var preview = document.getElementById("ls-course-material-preview");
    if (!preview) return false;
    preview.querySelectorAll(".ls-draft-evidence-focus").forEach(function (el) {
      el.classList.remove("ls-draft-evidence-focus");
    });
    var head = needle.slice(0, 40);
    var target = null;
    preview.querySelectorAll("p, li, div, td, h1, h2, h3, h4").forEach(function (el) {
      if (target) return;
      var text = el.textContent || "";
      if (text.indexOf(needle) >= 0 || (head && text.indexOf(head) >= 0)) target = el;
    });
    if (!target) return false;
    target.classList.add("ls-draft-evidence-focus");
    target.scrollIntoView({ block: "center", behavior: "smooth" });
    return true;
  }

  // つまづきサマリーを document 単位で取得（キャッシュ）し、トピックの claim に絞って描画。
  function lsLoadStumbleSummary(topic, container) {
    // IK-0876: トピックの論文（course-structure の topic.document_ids）を使う。選択中の
    // チャンクや原稿一覧の先頭の論文には頼らない（トピックと無関係な論文を集計しない）。
    var documentId = lsTopicDocumentId(topic) || lsCoursePrimaryDocumentId();
    if (!documentId) {
      container.innerHTML = '<div class="ls-course-muted">' +
        escHtml((lsState.courseStructure || {}).topic_document_unresolved_notice ||
          "このトピックの論文が決まっていません。") + '</div>';
      return;
    }
    var cached = lsState.stumbleByDocument[documentId];
    if (cached) { lsRenderStumbleSummary(topic, container, cached); return; }
    apiFetch("/admin/documents/" + encodeURIComponent(documentId) + "/claims/stumble-summary")
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) {
        if (!data) {
          container.innerHTML = '<div class="ls-course-muted">つまづき集計を取得できませんでした。</div>';
          return;
        }
        lsState.stumbleByDocument[documentId] = data;
        lsRenderStumbleSummary(topic, container, data);
      })
      .catch(function () {
        container.innerHTML = '<div class="ls-course-muted">つまづき集計の取得に失敗しました。</div>';
      });
  }

  // トピックの論文（サーバが units / 部品 / 教材チャンクから決めた topic.document_ids の先頭）。
  function lsTopicDocumentId(topic) {
    var ids = (topic && topic.document_ids) || [];
    return ids.length ? String(ids[0] || "") : "";
  }

  // コースの主ドキュメント id。①選択中のコーストピックの論文 ②コースの論文が 1 本だけなら
  // その 1 本（course-structure の documents。IK-0876）③旧応答の sources[].material_id。
  // 応答に無い sources を読んで空になる契約の片側（IK-0876）を作らない。
  function lsCoursePrimaryDocumentId() {
    var course = lsState.courseStructure || {};
    var selected = (lsState.selectedScope && lsState.selectedScope.type === "course_topic")
      ? lsGetSelectedCourseTopic() : null;
    var fromTopic = lsTopicDocumentId(selected);
    if (fromTopic) return fromTopic;
    var documents = course.documents || [];
    if (documents.length === 1 && documents[0] && documents[0].document_id) return documents[0].document_id;
    var sources = course.sources || (course.data && course.data.sources) || [];
    for (var i = 0; i < sources.length; i++) {
      if (sources[i] && sources[i].material_id) return sources[i].material_id;
    }
    return "";
  }

  // トピックに紐づく claim id（evidence_links kind='claim'）の集合を返す。
  function lsStumbleClaimIdsForTopic(topic) {
    var ids = {};
    (topic.evidence_links || []).forEach(function (link) {
      if (link && link.kind === "claim") {
        var id = link.target_id || link.id || "";
        if (id) ids[id] = true;
      }
    });
    return ids;
  }

  function lsRenderStumbleSummary(topic, container, data) {
    var claims = (data && data.claims) || [];
    var topicIds = lsStumbleClaimIdsForTopic(topic);
    var hasFilter = Object.keys(topicIds).length > 0;
    var filtered = hasFilter
      ? claims.filter(function (c) { return topicIds[c.claim_id]; })
      : claims;
    if (!filtered.length) {
      container.innerHTML = '<div class="ls-course-muted">' +
        (hasFilter
          ? 'このトピックの claim には、まだ再構成の記録がありません。'
          : 'このドキュメントには、まだ再構成の記録がありません。') +
        '<br>学習者が再構成に挑戦すると、ここに難所が集計されます（k=3 未満は「まだデータなし」）。</div>';
      return;
    }
    var html = '<div class="ls-stumble-list">';
    filtered.forEach(function (c) {
      var axes = c.axes || {};
      var faq = axes.faq || {};
      html += '<article class="ls-stumble-card" data-claim-id="' + escHtml(c.claim_id) + '">' +
        '<div class="ls-stumble-label">' + escHtml(c.label || c.claim_type || c.claim_id) + '</div>' +
        '<div class="ls-stumble-axes">' +
          lsStumbleAxis("誤り率", axes.error_rate) +
          lsStumbleAxis("記号降下", axes.symbol_descent) +
          lsStumbleAxis("判定の乖離", axes.verdict_self_check_divergence) +
          lsStumbleAxis("質問・誤解", faq.questions) +
        '</div>' +
        '<div class="ls-stumble-actions">' +
          '<button type="button" class="ls-stumble-link" data-stumble-review="' + escHtml(c.claim_id) + '">この claim の問いを確認</button>' +
          '<button type="button" class="ls-stumble-link" data-stumble-draft="' + escHtml(c.claim_id) + '">ドラフトの該当箇所へ</button>' +
        '</div>' +
        '<div class="ls-stumble-review" id="ls-stumble-review-' + escHtml(c.claim_id) + '" hidden></div>' +
      '</article>';
    });
    html += '</div>';
    html += '<div class="ls-course-muted ls-stumble-note">段階ラベルとレンジのみを表示します（k=3 の匿名化。個人は特定されません）。</div>';
    container.innerHTML = html;

    container.querySelectorAll("[data-stumble-review]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        lsToggleReviewQueueForClaim(this.getAttribute("data-stumble-review"));
      });
    });
    container.querySelectorAll("[data-stumble-draft]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        // 既存の根拠リンク⇄ドラフト対応を再利用（claim の evidence key へフォーカス）。
        lsFocusEvidence(lsCourseEvidenceKey("claim", this.getAttribute("data-stumble-draft")));
      });
    });
  }

  function lsStumbleAxis(label, value) {
    var v = value || "まだデータなし";
    var cls = "ls-stumble-axis";
    if (v === "高") cls += " ls-stumble-high";
    else if (v === "中") cls += " ls-stumble-mid";
    else if (v === "まだデータなし") cls += " ls-stumble-nodata";
    return '<span class="' + cls + '"><span class="ls-stumble-axis-label">' + escHtml(label) +
      '</span><span class="ls-stumble-axis-value">' + escHtml(v) + '</span></span>';
  }

  // review キュー（該当 claim の item のみ）をインラインで開閉する。
  function lsToggleReviewQueueForClaim(claimId) {
    var box = document.getElementById("ls-stumble-review-" + claimId);
    if (!box) return;
    if (!box.hidden) { box.hidden = true; box.innerHTML = ""; return; }
    box.hidden = false;
    box.innerHTML = '<div class="ls-course-muted">問いを読み込み中…</div>';
    var documentId = lsCurrentDocumentId() || lsCoursePrimaryDocumentId();
    apiFetch("/admin/reconstruction/items/review-queue?document_id=" + encodeURIComponent(documentId))
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) {
        var items = ((data && data.items) || []).filter(function (it) { return it.claim_id === claimId; });
        if (!items.length) {
          box.innerHTML = '<div class="ls-course-muted">この claim に紐づく再構成課題はありません。</div>';
          return;
        }
        box.innerHTML = items.map(function (it) {
          var sig = it.signals || {};
          return '<div class="ls-stumble-item" data-recon-item="' + escHtml(it.item_id) + '">' +
            '<div class="ls-stumble-item-tier">' + escHtml(it.rank_tier || "") + ' · ' + escHtml(it.elicit_mode || "") + '</div>' +
            '<div class="ls-stumble-item-prompt">' + escHtml(it.prompt || "") + '</div>' +
            '<div class="ls-stumble-item-sig">回答 ' + escHtml(sig.responses || "-") +
              ' / 誤り ' + escHtml(sig.mismatch_level || "-") +
              (sig.verdict_dissent ? ' / 判定への異議あり' : '') + '</div>' +
            '<div class="ls-course-muted ls-recon-item-error" data-recon-item-error="' + escHtml(it.item_id) + '" hidden></div>' +
            '<div class="ls-stumble-item-actions">' +
              '<button type="button" class="ls-stumble-mini" data-item-status="retired" data-item-id="' + escHtml(it.item_id) + '">配信停止（retire）</button>' +
              '<button type="button" class="ls-stumble-mini" data-item-status="confirmed" data-item-id="' + escHtml(it.item_id) + '">追認（confirm）</button>' +
            '</div>' +
          '</div>';
        }).join("");
        box.querySelectorAll("[data-item-id]").forEach(function (b) {
          b.addEventListener("click", function () {
            lsPatchReconItem(this.getAttribute("data-item-id"), this.getAttribute("data-item-status"), box, claimId, this);
          });
        });
      })
      .catch(function () { box.innerHTML = '<div class="ls-course-muted">読み込みに失敗しました。</div>'; });
  }

  // 対象 item カード（[data-recon-item]）内のボタンを一括で有効/無効化する共通ヘルパー。
  // claim 別インラインパネル（data-item-id）とレビューキューモーダル（data-recon-item-id）
  // の両方の markup を対象にする（レビュー指摘5）。
  function lsSetReconItemBusy(card, busy) {
    if (!card) return;
    card.querySelectorAll("[data-item-id], [data-recon-item-id]").forEach(function (b) {
      b.disabled = busy;
    });
  }

  function lsShowReconItemError(card, message) {
    if (!card) return;
    var errorBox = card.querySelector("[data-recon-item-error]");
    if (!errorBox) return;
    errorBox.hidden = false;
    errorBox.textContent = message;
  }

  function lsClearReconItemError(card) {
    if (!card) return;
    var errorBox = card.querySelector("[data-recon-item-error]");
    if (!errorBox) return;
    errorBox.hidden = true;
    errorBox.textContent = "";
  }

  // 既存 PATCH API（教員向け status 遷移。削除 API は無い・retire のみ）の共通呼び出し。
  // claim 別インライン確認パネル（lsToggleReviewQueueForClaim）とレビューキュー直行
  // モーダル（G4-R, lsOpenReconReviewModal）の双方から再利用する。
  // 非 2xx は resolve せず reject する（レビュー指摘5: PATCH 失敗が成功扱いになっていた）。
  // sortOrder は負荷順トリアージ（teacher_triage_instruments_design.md §2, TT3）:
  // どの並び順の下で確定したかを監査 metadata に残す（未指定＝従来順）。
  function lsPatchReconItemStatus(itemId, status, sortOrder) {
    return apiFetch("/admin/reconstruction/items/" + encodeURIComponent(itemId), {
      method: "PATCH",
      body: JSON.stringify({ status: status, sort_order: sortOrder || "default" }),
    }).then(function (res) {
      if (res.ok) return res.json();
      return res.json()
        .catch(function () { return null; })
        .then(function (body) {
          var detail = (body && body.detail) || "更新に失敗しました。";
          throw new Error(detail);
        });
    });
  }

  function lsPatchReconItem(itemId, status, box, claimId, triggerBtn) {
    var card = (triggerBtn && triggerBtn.closest) ? triggerBtn.closest("[data-recon-item]") : null;
    lsClearReconItemError(card);
    lsSetReconItemBusy(card, true);
    lsPatchReconItemStatus(itemId, status)
      .then(function () {
        // review キューを再取得して反映（成功時のみ。再取得後は DOM が置換されるため
        // ボタンの再有効化は不要）
        box.hidden = true;
        lsToggleReviewQueueForClaim(claimId);
      })
      .catch(function (err) {
        lsSetReconItemBusy(card, false);
        lsShowReconItemError(card, (err && err.message) || "更新に失敗しました。");
      });
  }

  // ── G4-R: R層レビューキューへの直行導線 ──────────────────────────────
  // 原稿スタジオは「コース→トピック→右ペイン切替→claim カード展開」の5段階の奥に
  // レビューキューが埋もれている（到達前にバッジも無い）。コース選択直後のコース/
  // コンポーネントビュー付近に件数バッジ付きボタンを出し、押下でレビューキューを
  // フラットに一覧するモーダルを開き、その場で confirm/retire まで行えるようにする。
  // 既存の5段階の経路（lsToggleReviewQueueForClaim 経由）はそのまま残す。

  // クエリ構築の共通ヘルパー（レビュー指摘2）: コース選択中は course_id を優先する
  // （バックエンドがコース内の全 source 教材の item を集約するため、複数教材コースで
  // 先頭教材以外の項目が欠落する問題を解消する）。コース未選択時（コンポーネント
  // ビュー単体等）は従来どおり document_id にフォールバックする。バッジ
  // （lsRefreshReconReviewBadge）とモーダル一覧（lsLoadReconReviewModalList）の
  // 両方がこのヘルパーを使うことで、常に同じスコープを見る。
  function lsReconReviewQueryString() {
    if (lsState.courseId) return "course_id=" + encodeURIComponent(lsState.courseId);
    var documentId = lsCurrentDocumentId() || lsCoursePrimaryDocumentId();
    return documentId ? "document_id=" + encodeURIComponent(documentId) : "";
  }

  // 「要レビュー」判定の共通述語（レビュー指摘2）: status='auto'（教員未確認）かつ
  // rank_tier が付いた（人数 k=3 以上で疑わしさランクが算出された）item のみを
  // 「教員が今日やること」として数える。「情報不足」（k未満）は教員の作業対象では
  // ないため数えない。バッジの件数とモーダルの「要レビュー」セクションの母数を
  // 一致させるため、両方がこの述語を使う。
  function lsReconItemNeedsReview(it) {
    return !!it && it.status === "auto" && !!it.rank_tier && it.rank_tier !== "情報不足";
  }

  function lsReconReviewBadgeHtml() {
    var label = "再構成の確認";
    if (typeof lsState.reconReviewCount === "number") {
      label += "（要レビュー " + lsState.reconReviewCount + "件）";
    }
    return '<button type="button" class="ls-recon-review-btn" data-ls-recon-review="1" data-ui-anchor="lecture-studio.recon-review-btn">' +
      escHtml(label) + '</button>';
  }

  function lsUpdateReconReviewBadgeText() {
    var label = "再構成の確認";
    if (typeof lsState.reconReviewCount === "number") {
      label += "（要レビュー " + lsState.reconReviewCount + "件）";
    }
    document.querySelectorAll("[data-ls-recon-review]").forEach(function (btn) {
      btn.textContent = label;
    });
  }

  function lsBindReconReviewButtons() {
    document.querySelectorAll("[data-ls-recon-review]").forEach(function (btn) {
      btn.onclick = function () { lsOpenReconReviewModal(); };
    });
  }

  // 件数バッジの母数: lsReconItemNeedsReview を満たす item のみを「教員が今日
  // やること」として数える。これは学習者統計の k-匿名レンジ表示（3-5/6-10/11+）とは
  // 別物の内部運用カウントであり、生数値のまま表示してよい（教員自身の作業件数。
  // 学習者個別データは一切含まない）。
  function lsRefreshReconReviewBadge(courseId) {
    var qs = lsReconReviewQueryString();
    if (!qs) {
      lsState.reconReviewCount = null;
      lsUpdateReconReviewBadgeText();
      return;
    }
    apiFetch("/admin/reconstruction/items/review-queue?" + qs)
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) {
        if (courseId && lsState.courseId !== courseId) return;
        var items = (data && data.items) || [];
        lsState.reconReviewCount = items.filter(lsReconItemNeedsReview).length;
        lsUpdateReconReviewBadgeText();
      })
      .catch(function () {
        lsState.reconReviewCount = null;
        lsUpdateReconReviewBadgeText();
      });
  }

  // 負荷順トリアージ（teacher_triage_instruments_design.md §2, TT1）: 並び順は
  // モーダルを開くたびに既定（従来順）へ戻す。localStorage 等へは保存しない。
  var lsReconReviewSortOrder = "default";

  function lsOpenReconReviewModal() {
    var existing = document.getElementById("ls-recon-review-modal");
    if (existing) existing.remove();
    lsReconReviewSortOrder = "default";

    var overlay = document.createElement("div");
    overlay.id = "ls-recon-review-modal";
    overlay.className = "ls-settings-modal";
    overlay.innerHTML =
      '<div class="ls-settings-dialog ls-recon-review-dialog">' +
        '<div class="ls-settings-head">' +
          '<h3>再構成の確認</h3>' +
          '<button id="ls-recon-review-close" class="lecture-chat-close" type="button">&times;</button>' +
        '</div>' +
        '<p class="ls-course-muted">疑わしさランク順の一覧です。教員は事後の監査役であり、' +
          'AI が自動生成した問いをその場で追認（confirm）・配信停止（retire）できます。</p>' +
        // 負荷順トリアージ（§2）: 明示トグル + 適用中の並び順の宣言一行（TT1）。
        // 宣言行は load 適用中のみ表示する（既定＝従来順のときは並べ替えをして
        // いないので宣言しない）。
        '<div class="ls-recon-review-sort">' +
          '<button type="button" id="ls-recon-review-sort-toggle" class="ls-stumble-mini" data-ui-anchor="lecture-studio.recon-review-sort">並び順: 負荷の高い順</button>' +
        '</div>' +
        '<div id="ls-recon-review-sort-note" class="ls-course-muted" hidden>基盤への影響が大きい順に並んでいます</div>' +
        '<div id="ls-recon-review-list"><div class="ls-course-muted">読み込み中…</div></div>' +
      '</div>';
    document.body.appendChild(overlay);

    function close() { overlay.remove(); }
    document.getElementById("ls-recon-review-close").addEventListener("click", close);
    overlay.addEventListener("click", function (e) { if (e.target === overlay) close(); });

    var sortToggle = document.getElementById("ls-recon-review-sort-toggle");
    if (sortToggle) {
      sortToggle.addEventListener("click", function () {
        lsReconReviewSortOrder = lsReconReviewSortOrder === "load" ? "default" : "load";
        sortToggle.textContent = lsReconReviewSortOrder === "load"
          ? "並び順: 従来の順に戻す"
          : "並び順: 負荷の高い順";
        var note = document.getElementById("ls-recon-review-sort-note");
        if (note) note.hidden = lsReconReviewSortOrder !== "load";
        lsLoadReconReviewModalList();
      });
    }

    lsLoadReconReviewModalList();
  }

  function lsLoadReconReviewModalList() {
    var list = document.getElementById("ls-recon-review-list");
    if (!list) return;
    var qs = lsReconReviewQueryString();
    // 並び順パラメータは load のときのみ付ける（既定は従来順でパラメータ自体を
    // 送らない, TT1。並び替え・導出不能候補の末尾配置はサーバの責務）。
    if (lsReconReviewSortOrder === "load") qs = qs ? qs + "&sort=load" : "sort=load";
    apiFetch("/admin/reconstruction/items/review-queue" + (qs ? "?" + qs : ""))
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) {
        lsRenderReconReviewModalList((data && data.items) || []);
      })
      .catch(function () {
        list.innerHTML = '<div class="ls-course-muted">読み込みに失敗しました。</div>';
      });
  }

  // レビュー対象母数（バッジ件数）と一覧の食い違い解消（レビュー指摘2）: API の全項目
  // （confirmed/retired/情報不足含む）を一律に描画するのではなく、「要レビュー」
  // （lsReconItemNeedsReview を満たす item・確認操作可）と「その他」（情報不足は
  // 操作可のまま残す・処理済みは履歴表示のみ）にセクション分離する。
  function lsRenderReconReviewModalList(items) {
    var list = document.getElementById("ls-recon-review-list");
    if (!list) return;
    if (!items.length) {
      list.innerHTML = '<div class="ls-course-muted">現在レビュー対象の再構成課題はありません。</div>';
      return;
    }
    var needsReview = items.filter(lsReconItemNeedsReview);
    var others = items.filter(function (it) { return !lsReconItemNeedsReview(it); });

    function itemCardHtml(it, withActions) {
      var sig = it.signals || {};
      // 負荷順トリアージ（§2, TT2）: サーバが返す段階ラベル（低/中/高/最高位）を
      // そのまま小ラベルで出す（JS 側に閾値・語彙表を持たない）。load 並び替え中に
      // ラベルが空の item は「影響度を導出できない候補」と正直にラベルする
      // （末尾配置はサーバ側の責務）。
      var loadLabel = "";
      if (it.load_level_label) {
        loadLabel = ' · 基盤への影響: ' + escHtml(it.load_level_label);
      } else if (lsReconReviewSortOrder === "load") {
        loadLabel = ' · 影響度を導出できない候補';
      }
      // status 遷移ボタン。auto（未処理）は [配信停止][追認]、処理済み
      // （confirmed / retired / flagged）は [自動配信に戻す] を出す。API は
      // PATCH の status で auto への遷移も受けるが、UI に戻し口が無く「一度
      // retire したら二度と戻せない」ように見えていた（2026-09-05 是正）。
      // 行は削除されず状態遷移だけで動く（P4）ので、戻す操作も同じ経路でよい。
      var actions = "";
      if (withActions && it.status === "auto") {
        actions = '<div class="ls-stumble-item-actions">' +
          '<button type="button" class="ls-stumble-mini" data-recon-item-status="retired" data-recon-item-id="' + escHtml(it.item_id) + '">配信停止（retire）</button>' +
          '<button type="button" class="ls-stumble-mini" data-recon-item-status="confirmed" data-recon-item-id="' + escHtml(it.item_id) + '">追認（confirm）</button>' +
          '</div>';
      } else if (withActions) {
        actions = '<div class="ls-stumble-item-actions">' +
          '<button type="button" class="ls-stumble-mini" data-recon-item-status="auto" data-recon-item-id="' + escHtml(it.item_id) + '"' +
            ' data-ui-anchor="lecture-studio.recon-item-restore">自動配信に戻す（auto）</button>' +
          '</div>';
      }
      return '<div class="ls-stumble-item" data-recon-item="' + escHtml(it.item_id) + '">' +
        '<div class="ls-stumble-item-tier">' + escHtml(it.rank_tier || "") + ' · ' + escHtml(it.elicit_mode || "") +
          (it.status ? ' · ' + escHtml(it.status) : '') + loadLabel + '</div>' +
        '<div class="ls-stumble-item-prompt">' + escHtml(it.prompt || "") + '</div>' +
        '<div class="ls-stumble-item-sig">回答 ' + escHtml(sig.responses || "-") +
          ' / 誤り ' + escHtml(sig.mismatch_level || "-") +
          (sig.verdict_dissent ? ' / 判定への異議あり' : '') + '</div>' +
        '<div class="ls-course-muted ls-recon-item-error" data-recon-item-error="' + escHtml(it.item_id) + '" hidden></div>' +
        actions +
      '</div>';
    }

    var html = '<div class="ls-recon-review-section">' +
      '<h4 class="ls-recon-review-section-title">要レビュー</h4>' +
      (needsReview.length
        ? needsReview.map(function (it) { return itemCardHtml(it, true); }).join("")
        : '<div class="ls-course-muted">現在レビュー対象の再構成課題はありません。</div>') +
      '</div>';
    html += '<div class="ls-recon-review-section">' +
      '<h4 class="ls-recon-review-section-title">その他（情報不足・処理済み）</h4>' +
      // 情報不足の auto は従来どおり [配信停止][追認]、処理済みは [自動配信に戻す]。
      // どちらも操作可（履歴表示のみの行き止まりにしない）。
      (others.length
        ? others.map(function (it) { return itemCardHtml(it, true); }).join("")
        : '<div class="ls-course-muted">該当する item はありません。</div>') +
      '</div>';
    list.innerHTML = html;

    list.querySelectorAll("[data-recon-item-id]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        lsPatchReconItemInModal(btn.getAttribute("data-recon-item-id"), btn.getAttribute("data-recon-item-status"), btn);
      });
    });
  }

  function lsPatchReconItemInModal(itemId, status, triggerBtn) {
    var card = (triggerBtn && triggerBtn.closest) ? triggerBtn.closest("[data-recon-item]") : null;
    lsClearReconItemError(card);
    lsSetReconItemBusy(card, true);
    lsPatchReconItemStatus(itemId, status, lsReconReviewSortOrder)
      .then(function () {
        // 成功時のみ一覧・バッジ・キャッシュを更新する（一覧再取得で DOM が置換される
        // ため、ボタンの再有効化は不要）
        lsLoadReconReviewModalList();
        lsRefreshReconReviewBadge();
        // claim 別つまづきパネルのキャッシュも古くなるため破棄する（次回開いたときに再取得）
        lsState.stumbleByDocument = {};
        lsState.evidenceContextByKey = {};
      })
      .catch(function (err) {
        lsSetReconItemBusy(card, false);
        lsShowReconItemError(card, (err && err.message) || "更新に失敗しました。");
      });
  }

  // 根拠の状態の正本はサーバ（course-structure の topic.evidence_state =
  // core/lecture_studio_state.topic_evidence_state。IK-0875）。中央の見出し・一覧の見出し・
  // 書き換えの事前判定が同じ値を読む。判定と文言をここに再実装しない（何も無いときに
  // 「根拠候補はあります」と言っていた既定の分裂を作らない）。
  function lsTopicEvidenceState(topic) {
    var state = (topic && topic.evidence_state) || null;
    if (state && state.status) return state;
    return { status: "none", label: "", message: "" };
  }

  function lsTopicCoverageStatus(topic) {
    return lsTopicEvidenceState(topic).status;
  }

  function lsTopicCoverageMessage(topic) {
    return lsTopicEvidenceState(topic).message || "";
  }

  // 注意点の表示用テキスト（読み取り専用）。編集欄の値が保存時の値と同じときだけ、
  // サーバの cautions_display（教員向け投影済み）を使う。編集中は教員の入力をそのまま見せる。
  function lsCautionsDisplayText(topic, cautionsText) {
    var display = topic && topic.cautions_display;
    if (!Array.isArray(display)) return cautionsText;
    if (lsListText(topic.cautions_saved || topic.cautions) !== cautionsText) return cautionsText;
    return lsListText(display);
  }

  function lsTopicStudentMaterialSource(topic) {
    var material = topic.student_material || {};
    if (material.source_text) return material.source_text;
    var lines = [];
    if (topic.title) lines.push("## " + topic.title);
    if (topic.summary) lines.push("", topic.summary);
    var formulas = lsTopicFormulas(topic);
    formulas.forEach(function (formula) {
      if (formula.id) lines.push("", "![[" + "equation:" + formula.id + "]]");
    });
    return lines.join("\n").trim();
  }

  function lsListText(value) {
    if (Array.isArray(value)) return value.map(function (item) {
      return typeof item === "object" && item ? (item.question || item.text || "") : item;
    }).filter(Boolean).join("\n");
    if (typeof value === "string") return value;
    return "";
  }

  function lsSplitLines(value) {
    return String(value || "").split(/\r?\n/).map(function (line) {
      return line.trim();
    }).filter(Boolean);
  }

  function lsNormalizeCheckQuestions(value) {
    var items = Array.isArray(value) ? value : (value ? [value] : []);
    return items.map(function (item) {
      if (typeof item === "string") {
        return { question: item, model_answer: "", answer_requirements: [], explanation: "" };
      }
      item = item || {};
      return {
        question: item.question || item.text || "",
        model_answer: item.model_answer || item.answer || "",
        answer_requirements: Array.isArray(item.answer_requirements || item.required_elements)
          ? (item.answer_requirements || item.required_elements)
          : lsSplitLines(item.answer_requirements || item.required_elements || ""),
        explanation: item.explanation || item.rationale || "",
      };
    }).filter(function (item) { return String(item.question || "").trim(); });
  }

  function lsPrimaryCheckQuestion(topic) {
    var questions = lsNormalizeCheckQuestions(topic.check_questions || topic.assessment_prompts || []);
    return questions[0] || { question: "", model_answer: "", answer_requirements: [], explanation: "" };
  }

  function lsCollectCheckQuestions() {
    var question = ((document.getElementById("ls-course-check-question") || {}).value || "").trim();
    if (!question) return [];
    return [{
      question: question,
      model_answer: ((document.getElementById("ls-course-check-model-answer") || {}).value || "").trim(),
      answer_requirements: lsSplitLines((document.getElementById("ls-course-check-requirements") || {}).value),
      explanation: ((document.getElementById("ls-course-check-explanation") || {}).value || "").trim(),
    }];
  }

  function lsCourseDraftHtml(topic) {
    var materialText = lsTopicStudentMaterialSource(topic);
    var isPreview = lsState.courseDraftView !== "edit";
    var previewHidden = isPreview ? "" : " hidden";
    var editHidden = isPreview ? " hidden" : "";
    var spokenText = topic.spoken_script || topic.content || "";
    var cautionsText = lsListText(topic.cautions);
    var checkQuestion = lsPrimaryCheckQuestion(topic);
    var requirementsText = lsListText(checkQuestion.answer_requirements);
    var conceptsText = lsListText(topic.key_concepts);
    var status = lsTopicCoverageStatus(topic);
    return '' +
      '<div class="ls-course-draft" data-ui-anchor="lecture-studio.course-draft" data-topic-id="' + escHtml(topic.id || "") + '">' +
        '<section class="ls-course-draft-section">' +
          '<div class="ls-course-draft-label">トピック</div>' +
          '<div class="ls-course-topic-title">' + escHtml(topic.title || "無題") + '</div>' +
          '<textarea id="ls-course-key-concepts" class="ls-course-small-textarea"' + editHidden + ' placeholder="重要な概念を1行ずつ入力">' + escHtml(conceptsText) + '</textarea>' +
          '<div class="ls-course-field-preview"' + previewHidden + '>' + lsRenderCourseListPreview(conceptsText, topic, "重要な概念はまだ入力されていません。") + '</div>' +
        '</section>' +
        '<section class="ls-course-draft-section">' +
          '<div class="ls-course-draft-label">教材</div>' +
          '<textarea id="ls-course-material-text" class="ls-course-material-textarea"' + editHidden + ' placeholder="例: $w = v_B \\\\cdot v_D$&#10;&#10;![[equation:eq_001]]">' + escHtml(materialText) + '</textarea>' +
          '<div id="ls-course-material-preview" class="ls-course-material-preview"' + previewHidden + '>' + lsRenderCourseMaterialPreview(materialText, topic) + '</div>' +
        '</section>' +
        '<section class="ls-course-draft-section">' +
          '<div class="ls-course-draft-label">本文説明</div>' +
          '<textarea id="ls-course-spoken-script" class="ls-course-script-textarea"' + editHidden + ' placeholder="教員が話せる自然文。音声読み上げ対象です。">' + escHtml(spokenText) + '</textarea>' +
          '<div id="ls-course-spoken-preview" class="ls-course-field-preview"' + previewHidden + '>' + lsRenderCourseMaterialPreview(spokenText, topic) + '</div>' +
        '</section>' +
        // レクチャースライド同期 (migration 040 Phase 3): 教材/本文説明にも同じ
        // 区切り挿入ボタンと整合インジケータを付ける（編集タブでのみ表示）。
        '<div class="ls-course-slide-tools-row"' + editHidden + '>' +
          '<button type="button" id="ls-course-insert-slide-marker-btn" class="ls-mini-tab" data-ui-anchor="lecture-studio.insert-slide-marker-btn" ' +
            'title="最後にフォーカスしていた入力欄（教材 or 本文説明）のカーソル位置に区切りを挿入します。もう一方には自動挿入されないため、対応する位置には手動で追加してください。">+ スライド区切りを挿入</button>' +
          // 第 25 周 第 5 波（IK-0878）: 教材欄のカーソル位置に区切りを入れ、読み上げ欄にも
          // 同じ数の区切りを（教材欄での位置に近い段落の境目へ）入れる 1 操作。
          '<button type="button" id="ls-course-insert-slide-marker-both-btn" class="ls-mini-tab" data-ui-anchor="lecture-studio.insert-slide-marker-both" ' +
            'title="教材欄のカーソル位置に区切りを入れ、読み上げ欄にも同じ数の区切りを段落の境目に入れます（位置は保存の前に確かめてください）。">+ 両方の欄に区切りを挿入</button>' +
          // IK-0878: 区切りの数が合わず 1 枚に統合されるときだけ出す「揃える」導線。
          '<button type="button" id="ls-course-align-slide-markers-btn" class="ls-mini-tab" data-ui-anchor="lecture-studio.align-slide-markers" hidden ' +
            'title="読み上げ欄の区切りを外し、教材欄の区切りと同じ数を、教材欄での位置に近い段落の境目へ入れ直します。">読み上げ欄の区切りを教材欄に揃える</button>' +
          // 教材図スタジオ（teaching_figure_studio_design.md §6.2-1）: 教材欄の
          // カーソル位置に図を挿入する。読み上げ原稿にフォーカス中は無効化する
          // （図は読み上げから除去されるため、入口で無意味な操作を塞ぐ）。
          '<button type="button" id="ls-course-insert-figure-btn" class="ls-mini-tab" data-ui-anchor="lecture-studio.insert-figure">🖼 図を挿入</button>' +
          '<span id="ls-course-slides-indicator" class="ls-slides-indicator ls-slides-indicator-inline" data-ui-anchor="lecture-studio.slides-indicator"></span>' +
        '</div>' +
        '<section class="ls-course-draft-section">' +
          '<div class="ls-course-draft-label">注意点</div>' +
          '<textarea id="ls-course-cautions" class="ls-course-small-textarea"' + editHidden + ' placeholder="誤解しやすい点や適用条件を1行ずつ入力">' + escHtml(cautionsText) + '</textarea>' +
          // 注意点のプレビュー（読み取り専用の区画）は、編集前の値なら教員向け投影を通した
          // cautions_display（内部 ID を式の名前へ写したもの・IK-0873）を描く。編集欄は原文のまま。
          '<div id="ls-course-cautions-preview" class="ls-course-field-preview"' + previewHidden + '>' + lsRenderCourseListPreview(lsCautionsDisplayText(topic, cautionsText), topic, "注意点はまだ入力されていません。") + '</div>' +
        '</section>' +
        '<section class="ls-course-draft-section">' +
          '<div class="ls-course-draft-label">確認問題</div>' +
          '<textarea id="ls-course-check-question" class="ls-course-small-textarea"' + editHidden + ' placeholder="確認問題">' + escHtml(checkQuestion.question || "") + '</textarea>' +
          '<textarea id="ls-course-check-model-answer" class="ls-course-small-textarea"' + editHidden + ' placeholder="模範解答">' + escHtml(checkQuestion.model_answer || "") + '</textarea>' +
          '<textarea id="ls-course-check-requirements" class="ls-course-small-textarea"' + editHidden + ' placeholder="回答に含めるべき要素を1行ずつ入力">' + escHtml(requirementsText) + '</textarea>' +
          '<textarea id="ls-course-check-explanation" class="ls-course-small-textarea"' + editHidden + ' placeholder="難しい問題の場合、なぜそうなるかの解説">' + escHtml(checkQuestion.explanation || "") + '</textarea>' +
          '<div id="ls-course-check-questions-preview" class="ls-course-field-preview"' + previewHidden + '>' + lsRenderCheckQuestionPreview(checkQuestion, topic) + '</div>' +
        '</section>' +
        '<section class="ls-course-draft-section">' +
          '<div class="ls-course-draft-label">根拠リンク</div>' +
          // pill は内部の英語の状態名ではなくサーバが返す短いラベル（IK-0875）。
          (lsTopicEvidenceState(topic).label
            ? '<div class="ls-coverage-pill ls-coverage-' + escHtml(status) + '">' + escHtml(lsTopicEvidenceState(topic).label) + '</div>'
            : '') +
          '<p class="ls-course-muted">' + escHtml(lsTopicCoverageMessage(topic)) + '</p>' +
          // IK-1010: 教員が加えた資料（教材図）と解析が拾った候補を区画で分ける。見出しは
          // それぞれの区画にだけ掛ける（解析の候補の見出しを教員の図に掛けない）。
          lsCourseEvidenceChipsHtml(topic) +
        '</section>' +
        // 第 25 周 第 9 波（IK-1081）: 古い生成規則の作業メモが保存済みの本文・注意点に残るときの
        // 事実文（文はサーバの work_note_state.message。保存物は書き直さない — 外すのは教員の編集）。
        (topic.work_note_state && topic.work_note_state.message
          ? '<p class="ls-course-muted" data-work-note-state="1">' + escHtml(topic.work_note_state.message) + '</p>' +
            // 第 10 波（IK-1081）: 注意点の「埋め込んでいません」がいまの本文の埋め込みと食い違うときの事実文。
            (topic.work_note_state.embed_conflict_note
              ? '<p class="ls-course-muted" data-work-note-embed-conflict="1">' + escHtml(topic.work_note_state.embed_conflict_note) + '</p>'
              : '')
          : '') +
        // IK-0872 / IK-0880: 保存済みの付録がいまの根拠から作る形と違うときだけ、事実文と
        // 明示の操作を出す（読み時には付け直さない。文はサーバの appendix_state.message）。
        (topic.appendix_state && topic.appendix_state.message
          ? '<div class="ls-course-appendix-state" data-appendix-stale="1">' +
              '<p class="ls-course-muted">' + escHtml(topic.appendix_state.message) + '</p>' +
              '<button type="button" id="ls-course-reattach-appendix-btn" class="ls-mini-tab" data-ui-anchor="lecture-studio.reattach-appendix"' +
                (lsCourseCanSave() ? '' : ' disabled title="' + escHtml(lsCourseSaveNotice()) + '"') +
              '>付録を付け直す</button>' +
            '</div>'
          : '') +
        // IK-0908: 保存できない閲覧者（editor 共有）には、保存の前から理由と出口を言う。
        (!lsCourseCanSave()
          ? '<p class="ls-course-muted" data-topic-save-notice="1">' + escHtml(lsCourseSaveNotice()) + '</p>'
          : '') +
        // IK-0915: 保存がいつ受講者に届くか（版なし = すぐ / 版あり = 発行するまで届かない）。
        // 第 25 周 第 7 波（IK-1053）: 未発行の変更の事実と［版の管理を開く］も同じ区画に。
        '<div data-topic-delivery-block="1">' + lsTopicDeliveryInnerHtml() + '</div>' +
        // IK-0877: 音声のあるトピックでは、保存で音声が作り直しになることを保存の前から常に言う。
        (topic.has_topic_audio && (lsState.courseStructure || {}).topic_audio_save_notice
          ? '<p class="ls-course-muted" data-topic-audio-save-notice="1">' + escHtml(lsState.courseStructure.topic_audio_save_notice) + '</p>'
          : '') +
        '<div class="ls-course-draft-toolbar">' +
          '<div class="ls-course-help">数式は $...$ / $$...$$、埋め込みは ![[equation:id]]・![[figure:id]]・![[source:id]]・![[claim:id]]・![[component:id]] で記述できます。</div>' +
          '<div class="ls-course-draft-tabs">' +
            '<button type="button" class="ls-mini-tab' + (isPreview ? " active" : "") + '" data-course-draft-view="preview">プレビュー</button>' +
            '<button type="button" class="ls-mini-tab' + (!isPreview ? " active" : "") + '" data-course-draft-view="edit">編集</button>' +
          '</div>' +
        '</div>' +
      '</div>';
  }

  function lsBindCourseDraftControls(topic) {
    var root = document.querySelector(".ls-course-draft");
    if (!root) return;
    root.querySelectorAll("[data-course-draft-view]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        lsState.courseDraftView = btn.getAttribute("data-course-draft-view") || "preview";
        lsRenderSelectedCourseTopic(topic);
      });
    });
    var materialEl = document.getElementById("ls-course-material-text");
    function updateTopic() {
      topic.key_concepts = lsSplitLines((document.getElementById("ls-course-key-concepts") || {}).value);
      topic.student_material = {
        source_format: "eg-markdown-v1",
        source_text: (materialEl && materialEl.value) || "",
      };
      topic.spoken_script = (document.getElementById("ls-course-spoken-script") || {}).value || "";
      topic.cautions = lsSplitLines((document.getElementById("ls-course-cautions") || {}).value);
      topic.check_questions = lsCollectCheckQuestions();
    }
    root.querySelectorAll("textarea").forEach(function (area) {
      area.addEventListener("input", updateTopic);
    });
    root.querySelectorAll("[data-evidence-ref]").forEach(function (link) {
      link.addEventListener("click", function () {
        lsFocusEvidence(link.getAttribute("data-evidence-ref"));
      });
    });

    // レクチャースライド同期 (migration 040 Phase 3): コーストピックドラフトの
    // 「スライド区切りを挿入」ボタン + 整合インジケータ。
    var spokenScriptEl = document.getElementById("ls-course-spoken-script");
    var courseSlideLastFocus = "ls-course-material-text";

    // 教材図スタジオ（§6.2-1）: [🖼 図を挿入] は教材欄のみが対象。読み上げ原稿に
    // フォーカス中は disabled + title で理由を出す（図は読み上げから除去される）。
    var insertFigureBtn = document.getElementById("ls-course-insert-figure-btn");
    function updateInsertFigureBtnState() {
      if (!insertFigureBtn) return;
      var onSpoken = courseSlideLastFocus === "ls-course-spoken-script";
      insertFigureBtn.disabled = onSpoken;
      insertFigureBtn.title = onSpoken
        ? "読み上げ原稿には図を挿入できません（図は読み上げから除去されます）"
        : "教材欄のカーソル位置に図の埋め込み（![[figure:id]]）を挿入します。";
    }
    updateInsertFigureBtnState();

    if (materialEl) materialEl.addEventListener("focus", function () {
      courseSlideLastFocus = "ls-course-material-text";
      updateInsertFigureBtnState();
    });
    if (spokenScriptEl) spokenScriptEl.addEventListener("focus", function () {
      courseSlideLastFocus = "ls-course-spoken-script";
      updateInsertFigureBtnState();
    });

    // サーバへの分割問い合わせは非同期になるため、連続入力時に古いレスポンスが
    // 新しい入力内容を上書きしないよう世代を振って捨てる（lsUpdateSlideIndicatorsNow と同型）。
    var courseSlideRequestSeq = 0;
    function updateCourseSlideIndicator() {
      var indicatorEl = document.getElementById("ls-course-slides-indicator");
      if (!indicatorEl) return;
      var dText = materialEl ? materialEl.value : lsTopicStudentMaterialSource(topic);
      var sText = spokenScriptEl ? spokenScriptEl.value : (topic.spoken_script || topic.content || "");
      var seq = ++courseSlideRequestSeq;
      // コーストピックは受講側と同じ自動ページ分割で数える（教材図スタジオ §7.5:
      // 図1個=200字換算でページ境界が動くため、`===` 無しのトピックでも実際の枚数を出す）。
      lsFetchSplitSlides(dText, sText, [], true, null, {
        courseId: lsState.courseId,
        topicId: topic.id || "",
        chapterIndex: (lsState.selectedScope || {}).chapterIndex,
        topicIndex: (lsState.selectedScope || {}).topicIndex,
      }).then(function (split) {
        if (seq !== courseSlideRequestSeq) return; // 古いレスポンスは無視
        lsRenderSlideIndicatorEl(indicatorEl, split);
        // IK-0878: 統合の告知には「揃える」導線を添える（数が合っていれば隠す）。
        var alignBtnEl = document.getElementById("ls-course-align-slide-markers-btn");
        if (alignBtnEl) alignBtnEl.hidden = !(split.mismatch && !split.error);
        // IK-0878: 統合で配信される状態のまま保存するときに 1 回だけ確かめるための控え。
        lsState.courseSlideSplit = {
          topicId: topic.id || "",
          signature: String(dText || "") + "\u0000" + String(sText || ""),
          mismatch: !!split.mismatch,
          notes: split.notes || [],
        };
      });
    }
    var courseSlideIndicatorTimer = null;
    function scheduleCourseSlideIndicatorUpdate() {
      if (courseSlideIndicatorTimer) clearTimeout(courseSlideIndicatorTimer);
      courseSlideIndicatorTimer = setTimeout(function () {
        courseSlideIndicatorTimer = null;
        updateCourseSlideIndicator();
      }, 300);
    }
    if (materialEl) materialEl.addEventListener("input", scheduleCourseSlideIndicatorUpdate);
    if (spokenScriptEl) spokenScriptEl.addEventListener("input", scheduleCourseSlideIndicatorUpdate);
    updateCourseSlideIndicator();

    // IK-1053: ［版の管理を開く］（所有者・版ありのときだけ描かれる）。
    lsBindOpenVersionsButton(document.querySelector("[data-topic-delivery-block]"));

    // IK-0872 / IK-0880: [付録を付け直す] — サーバが付け直した本文を編集欄に入れる（保存は
    // 既存の [原稿を保存] だけ）。音声と区切りが動くことを押す前に確かめる（文はサーバの正本）。
    var reattachBtn = document.getElementById("ls-course-reattach-appendix-btn");
    if (reattachBtn) {
      reattachBtn.addEventListener("click", function () {
        if (reattachBtn.disabled) return;
        var confirmText = (lsState.courseStructure || {}).appendix_reattach_confirm || "";
        if (confirmText && !window.confirm(confirmText)) return;
        reattachBtn.disabled = true;
        apiFetch("/admin/courses/" + encodeURIComponent(lsState.courseId) +
          "/lecture-studio/course-topics/" + encodeURIComponent(topic.id || "") + "/appendix/reattach", {
          method: "POST",
          body: JSON.stringify({
            chapter_index: lsState.selectedScope.chapterIndex,
            topic_index: lsState.selectedScope.topicIndex,
            student_material: {
              source_format: "eg-markdown-v1",
              source_text: materialEl ? materialEl.value : lsTopicStudentMaterialSource(topic)
            },
            cautions: lsSplitLines((document.getElementById("ls-course-cautions") || {}).value)
          })
        })
          .then(function (res) {
            return res.json().catch(function () { return {}; }).then(function (body) {
              if (!res.ok) throw new Error(lsApiDetailText(body) || "付録を付け直せませんでした");
              return body;
            });
          })
          .then(function (data) {
            if (data && data.changed && data.student_material) {
              topic.student_material = data.student_material;
              topic.appendix_state = null;
              lsRenderSelectedCourseTopic(topic);
            }
            lsShowActionStatus((data && data.notice) || "", data && data.changed ? "success" : "info");
          })
          .catch(function (err) {
            lsShowActionStatus((err && err.message) || "付録を付け直せませんでした", "error");
            reattachBtn.disabled = false;
          });
      });
    }

    // 第 25 周 第 5 波（IK-0878）: 両方の欄に区切り / 読み上げ欄を教材欄に揃える。
    function applyAlignedSpoken() {
      if (!materialEl || !spokenScriptEl) return null;
      var aligned = lsAlignSpokenSlideMarkers(materialEl.value || "", spokenScriptEl.value || "");
      spokenScriptEl.value = aligned.text;
      spokenScriptEl.dispatchEvent(new Event("input"));
      updateTopic();
      updateCourseSlideIndicator();
      if (aligned.placed < aligned.wanted) {
        lsShowActionStatus(
          "読み上げ欄に区切りを入れられる段落の境目が足りないため、" +
          "一部の区切りを入れられませんでした。読み上げ欄に段落を分けてから、もう一度揃えてください。",
          "error"
        );
      }
      return aligned;
    }
    var courseInsertBothBtn = document.getElementById("ls-course-insert-slide-marker-both-btn");
    if (courseInsertBothBtn) {
      courseInsertBothBtn.addEventListener("click", function () {
        if (!materialEl) return;
        lsInsertSlideMarkerIntoTextarea(materialEl);
        applyAlignedSpoken();
      });
    }
    var courseAlignBtn = document.getElementById("ls-course-align-slide-markers-btn");
    if (courseAlignBtn) {
      courseAlignBtn.addEventListener("click", function () {
        applyAlignedSpoken();
      });
    }

    var courseInsertMarkerBtn = document.getElementById("ls-course-insert-slide-marker-btn");
    if (courseInsertMarkerBtn) {
      courseInsertMarkerBtn.addEventListener("click", function () {
        var target = document.getElementById(courseSlideLastFocus) || materialEl;
        lsInsertSlideMarkerIntoTextarea(target);
        updateTopic();
        updateCourseSlideIndicator();
      });
    }

    // 教材図スタジオの起動（§6.2-1）。挿入位置は押下時点の教材欄の選択範囲を記憶し、
    // 最初の挿入でだけそれを復元する（2件目以降は直前の挿入で進んだ位置を使う）。
    if (insertFigureBtn) {
      insertFigureBtn.addEventListener("click", function () {
        if (insertFigureBtn.disabled) return;
        if (!materialEl || !window.FigureStudio) return;
        var recorded = {
          selectionStart: typeof materialEl.selectionStart === "number"
            ? materialEl.selectionStart : (materialEl.value || "").length,
          selectionEnd: typeof materialEl.selectionEnd === "number"
            ? materialEl.selectionEnd : (materialEl.value || "").length,
          consumed: false
        };
        window.FigureStudio.open({
          courseId: lsState.courseId,
          topicId: topic.id || "",
          insertTarget: {
            textarea: materialEl,
            selectionStart: recorded.selectionStart,
            selectionEnd: recorded.selectionEnd
          },
          preset: null,
          existingOnly: false,
          figuresIndex: lsState.figuresIndex,
          documentIds: lsCourseDocumentIds(),
          countTopicReferences: lsCountTopicsReferencingFigure,
          // IK-0979: 採用の知らせは保存側と同じ値（音声の有無・届き方）から組む。
          adoptNoticeParts: (lsState.courseStructure || {}).figure_adopt_notice_parts || null,
          hasTopicAudio: !!(topic && topic.has_topic_audio),
          onInsert: function (figureId, embedText, result) {
            lsApplyFigureInsert(topic, materialEl, recorded, figureId, embedText, result);
            updateTopic();
            updateCourseSlideIndicator();
            // IK-0910: 採用はサーバ側でトピックの根拠（evidence_links）に図を登録する。根拠リンクの
            // 一覧はサーバの派生（evidence_items）なので、編集中の本文は残したまま取り直す。
            lsRefreshTopicServerFacts(topic, { keepDraft: true });
          },
          onClose: lsRestoreDeferredTextareaFocus
        });
      });
    }
  }

  // 図の挿入（教材図スタジオ / 既存図の選択に共通）。本文へ埋め込みを差し込み、
  // サーバが返した topic 側登録（evidence_link / linked_figure_ids）と figures_index を
  // ローカルにも反映して、その場のプレビューで画像が引けるようにする。
  // トピック本体の保存は既存の [原稿を保存] のみが行う（ここでは PUT しない）。
  function lsApplyFigureInsert(topic, materialEl, recorded, figureId, embedText, result) {
    if (!materialEl || !figureId) return;
    if (recorded && !recorded.consumed) {
      if (typeof recorded.selectionStart === "number") {
        materialEl.selectionStart = recorded.selectionStart;
        materialEl.selectionEnd = typeof recorded.selectionEnd === "number"
          ? recorded.selectionEnd : recorded.selectionStart;
      }
      recorded.consumed = true;
    }
    lsMoveCursorBeforeGeneratedAppendix(materialEl);
    lsInsertTextAtCursor(materialEl, lsAsParagraph(materialEl, embedText || ("![[figure:" + figureId + "]]")));

    if (result) {
      if (result.evidence_link) {
        topic.evidence_links = (topic.evidence_links || []).concat([result.evidence_link]);
      }
      if (result.linked_figure_ids) topic.linked_figure_ids = result.linked_figure_ids;
      // 生成図はコース単位の figures_index にも載る（サーバ側は次回の
      // course-structure 取得で返す）。挿入直後のプレビュー用に先行登録する。
      if (!lsState.figuresIndex) lsState.figuresIndex = {};
      if (!lsState.figuresIndex[figureId]) {
        lsState.figuresIndex[figureId] = {
          caption: (result.evidence_link && result.evidence_link.caption) || "",
          teaching: true
        };
      }
    }
    lsRefreshCourseMaterialPreview(topic, materialEl);
  }

  // IK-0880: 図の埋め込みは段落として差し込む（前後が改行でなければ空行を補う）。
  // 付録の最後の式と同じ行に連結されると、付録の付け直し・判定が外れる。
  function lsAsParagraph(el, text) {
    var value = (el && el.value) || "";
    var start = typeof el.selectionStart === "number" ? el.selectionStart : value.length;
    var end = typeof el.selectionEnd === "number" ? el.selectionEnd : start;
    var before = value.slice(0, start);
    var after = value.slice(end);
    var lead = !before ? "" : (/\n\n$/.test(before) ? "" : (/\n$/.test(before) ? "\n" : "\n\n"));
    var trail = !after ? "\n" : (/^\n\n/.test(after) ? "" : (/^\n/.test(after) ? "\n" : "\n\n"));
    return lead + String(text || "") + trail;
  }

  // IK-0880: カーソルが決定論付録（見出しはサーバの generated_appendix_headings）の中・末尾に
  // あるときは、付録の見出しの直前へ寄せる（図を付録の中に置かない）。
  function lsMoveCursorBeforeGeneratedAppendix(el) {
    if (!el) return;
    var headings = (lsState.courseStructure || {}).generated_appendix_headings || [];
    var value = el.value || "";
    var pos = typeof el.selectionStart === "number" ? el.selectionStart : value.length;
    var first = -1;
    headings.forEach(function (heading) {
      if (!heading) return;
      var re = new RegExp("(^|\n)" + heading.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + "[ \t]*(\n|$)");
      var m = re.exec(value);
      if (!m) return;
      var at = m.index + m[1].length;
      if (first < 0 || at < first) first = at;
    });
    if (first < 0 || pos < first) return;
    el.selectionStart = el.selectionEnd = first;
  }

  // 教材プレビュー区画だけを再描画する（ドラフト全体を作り直すと textarea の
  // イベント配線・カーソル位置が失われるため、対象を preview 要素に限定する）。
  function lsRefreshCourseMaterialPreview(topic, materialEl) {
    var previewEl = document.getElementById("ls-course-material-preview");
    if (!previewEl) return;
    var text = materialEl ? materialEl.value : lsTopicStudentMaterialSource(topic);
    previewEl.innerHTML = lsRenderCourseMaterialPreview(text, topic);
    lsHydrateFigureEmbeds(previewEl);
  }

  // 図の参照数（教材図スタジオ §7.4: 回収前の事実文用）。コース構造の各トピックが
  // その図を参照しているかを、①linked_figure_ids ②evidence_links(kind=figure)
  // ③教材本文の ![[figure:id]] 埋め込み の3経路で数える（学習者配信ゲート
  // `_course_references_figure` と同じ観点）。構造が未取得なら 0 を返し、
  // 呼び出し側（FigureStudio）は件数を書かない文面に落とす。
  function lsTopicReferencesFigure(topic, figureId) {
    if (!topic) return false;
    var linked = topic.linked_figure_ids || [];
    for (var i = 0; i < linked.length; i++) {
      if (String(linked[i]) === figureId) return true;
    }
    var links = topic.evidence_links || [];
    for (var j = 0; j < links.length; j++) {
      var link = links[j] || {};
      if (link.kind !== "figure") continue;
      var extra = link.extra || {};
      var target = String(link.figure_id || link.target_id || extra.figure_id || "");
      if (target === figureId) return true;
    }
    var text = lsTopicStudentMaterialSource(topic) || "";
    return text.indexOf("![[figure:" + figureId + "]]") >= 0;
  }

  function lsCountTopicsReferencingFigure(figureId) {
    var id = String(figureId || "");
    if (!id) return 0;
    var chapters = (lsState.courseStructure && lsState.courseStructure.chapters) || [];
    var count = 0;
    chapters.forEach(function (chapter) {
      var topics = (chapter && chapter.topics) || [];
      topics.forEach(function (topic) {
        if (lsTopicReferencesFigure(topic, id)) count += 1;
      });
    });
    return count;
  }

  // コースの source document id 群（既存図タブのフォールバック取得に使う）。
  function lsCourseDocumentIds() {
    var course = lsState.courseStructure || {};
    var sources = course.sources || (course.data && course.data.sources) || [];
    var ids = [];
    var seen = {};
    // IK-0876: トピックの論文を先頭に、コースの論文（course-structure の documents）を続ける。
    var selected = (lsState.selectedScope && lsState.selectedScope.type === "course_topic")
      ? lsGetSelectedCourseTopic() : null;
    ((selected && selected.document_ids) || []).forEach(function (id) {
      if (!id || seen[id]) return;
      seen[id] = true;
      ids.push(id);
    });
    (course.documents || []).forEach(function (doc) {
      var id = doc && doc.document_id;
      if (!id || seen[id]) return;
      seen[id] = true;
      ids.push(id);
    });
    sources.forEach(function (source) {
      var id = source && (source.material_id || source.document_id);
      if (!id || seen[id]) return;
      seen[id] = true;
      ids.push(id);
    });
    var current = lsCurrentDocumentId();
    if (current && !seen[current]) ids.push(current);
    return ids;
  }

  function lsNormalizeEvidenceId(id) {
    var value = String(id || "").trim();
    value = value.replace(/^\[\[/, "").replace(/\]\]$/, "");
    value = value.replace(/^\[\[/, "").replace(/\]\]$/, "");
    value = value.trim();
    // Collapse a duplicated "eq_" prefix from the legacy double-prefix bug
    // ("eq_eq_F2" → "eq_F2") so legacy and corrected ids resolve to the same key.
    value = value.replace(/^(?:eq_){2,}/i, "eq_");
    return value;
  }

  function lsCourseEvidenceKey(kind, id) {
    return kind + ":" + lsNormalizeEvidenceId(id);
  }

  // 根拠リンクの表示語彙（component_evidence_redesign.md）。パイプライン由来の
  // 内部語彙（kind / support_role / confidence 手法名）をそのまま画面に出さず、
  // 日本語ラベルに変換する。未知の値は原文へフォールバックする（情報を落とさない）。
  // 種別（kind / element_type）の表示名は element-vocab.js（window.ElementVocab）が正本で、
  // ここに独自辞書は持たない（admin_ux_issues_2026-08-01.md §3.3 Phase 0）。
  var LS_EVIDENCE_ROLE_LABELS = {
    support: "根拠",
    equation: "数式",
    equation_quote: "数式引用",
    figure: "図",
  };
  // 引用の意図（CiTO の最小語彙。knowledge_transfer_design.md §8 / X-7）。
  // 正本は backend/core/label_vocab.py::CITATION_INTENT_LABELS（逐語ミラー）。
  // NULL（未選択）= 記録なしなので、この表に「記録しない」は入れない。
  var LS_CITATION_INTENT_LABELS = {
    uses_as_evidence: "根拠として使う",
    extends: "発展させる",
    qualifies: "条件を付ける",
    contrasts_with: "対比する",
    cites_for_background: "背景として引く",
  };
  //: select の並び順（Object.keys の順序に依存しない明示の順序）。
  var LS_CITATION_INTENT_ORDER = [
    "uses_as_evidence", "extends", "qualifies", "contrasts_with", "cites_for_background",
  ];
  // トピック↔CourseMapping の**照合来歴**（course_content_builder._best_mapping）。
  // CP9（element_context_presentation_redesign.md §3.2）: これは要素の性質ではなく
  // トピックの属性なので、各根拠カードのメタ行には出さず（誤読の原因）、
  // 根拠リンクペインの見出し行に1回だけ出す（lsTopicMappingNoteHtml）。
  var LS_EVIDENCE_CONFIDENCE_LABELS = {
    exact_title: "タイトル一致",
    title_similarity: "タイトル類似（教員確認を推奨）",
    none: "対応付けなし",
  };

  // kind / element_type の表示名は正本（element-vocab.js）へ委譲する。未読み込み時は
  // 原文へフォールバックする（fail-soft）。
  function lsEvidenceKindLabel(kind) {
    var vocab = window.ElementVocab;
    if (vocab && vocab.kindLabel) return vocab.kindLabel(kind);
    return kind;
  }

  function lsElementTypeLabel(elementType) {
    var vocab = window.ElementVocab;
    if (vocab && vocab.elementTypeLabel) return vocab.elementTypeLabel(elementType);
    return elementType;
  }

  // 根拠カードのメタ行は「この根拠がトピックに対して果たす役割」だけを出す。
  // CP9: トピック↔論文の照合来歴（content_confidence）はここに転写しない
  // — 全カードに「対応付け: 対応付けなし」が並び、要素側の欠陥に見える誤読を生む。
  // 来歴はペイン見出しの lsTopicMappingNoteHtml が1回だけ出す。
  function lsEvidenceMetaLabel(role) {
    if (!role) return "";
    return LS_EVIDENCE_ROLE_LABELS[role] || role;
  }

  // 根拠リンクペインの見出し注記（CP9 の移設先）。content_confidence が無ければ
  // 何も出さない（旧コースデータでは欄ごと非表示 = 事実を捏造しない）。
  function lsTopicMappingNoteHtml(topic) {
    var confidence = String((topic && topic.content_confidence) || "");
    if (!confidence) return "";
    var label = LS_EVIDENCE_CONFIDENCE_LABELS[confidence] || confidence;
    return '<div class="ls-course-muted ls-evidence-mapping-note">' +
      escHtml("このトピックと論文の対応付け: " + label) + '</div>';
  }

  function lsCourseComponentById(componentId) {
    var normalizedId = lsNormalizeEvidenceId(componentId);
    var components = (lsState.courseComponents && lsState.courseComponents.components) || [];
    return components.find(function (component) {
      return lsNormalizeEvidenceId(component.id) === normalizedId ||
        lsNormalizeEvidenceId(component.component_id) === normalizedId;
    }) || null;
  }

  function lsTopicComponentById(topic, componentId) {
    var normalizedId = lsNormalizeEvidenceId(componentId);
    var found = null;
    ((topic && topic.content_blocks) || []).forEach(function (block) {
      if (found || !block || block.type !== "components") return;
      (block.items || []).forEach(function (item) {
        if (found || !item) return;
        if (lsNormalizeEvidenceId(item.component_id) === normalizedId) found = item;
      });
    });
    return found;
  }

  function lsShortSummary(text, limit) {
    text = String(text || "").replace(/\s+/g, " ").trim();
    limit = limit || 180;
    if (!text) return "";
    return text.length > limit ? text.slice(0, limit).trim() + "..." : text;
  }

  function lsTopicEvidenceItems(topic) {
    topic = topic || {};
    var items = [];

    // ── 種別ごとの一般ラベル・数式見出し（生の内部 ID を見出しに出さない, EH2）─────
    // サーバ（core/course_content_builder._equation_display_title）と同じ規則:
    // ラベルがあればそれ、無ければ論文の式番号形（eq_2_7）のときだけ ID を出し、
    // 合成 ID（eq_tex_b14 等）は一般ラベル「数式」に落とす。
    // 本関数だけを抽出して評価する node harness
    // （tests/test_learning_material_embed_resolution.py）の契約を保つため、
    // ヘルパーはトップレベル関数ではなくローカル関数式として持つ。
    var genericTitles = {
      component: "論理要素",
      claim: "主張",
      equation: "数式",
      figure: "図",
      source: "出典",
      evidence: "根拠箇所"
    };
    var genericTitle = function (kind) { return genericTitles[kind] || "根拠"; };
    var equationTitle = function (label, normId) {
      var text = String(label || "").trim();
      if (text) return text;
      var norm = String(normId || "").trim();
      if (norm && /^eq[_\-.]?[0-9]/i.test(norm)) return norm;
      return genericTitles.equation;
    };
    // 読み下し（plain_text）として使える値だけを返す。生 TeX は表示候補にしない
    // （サーバ _spoken_plain_text と同規則・EH1/EH2）。
    var spokenText = function (value) {
      var text = String(value || "");
      return lsLooksLikeTexMath(text) ? "" : text;
    };

    // ── サーバ正本の evidence_items を最優先で使う（設計書 §6 S3-1 / RC8）─────────
    // 正本は core/course_content_builder.build_topic_evidence_items（学習画面と同一の
    // 純関数）で、course-structure DTO の各トピックに同梱されている。**以降の
    // ローカル合成は、evidence_items を返さない旧応答向けのフォールバック**であり、
    // 同じ根拠が画面ごとに別の見出し・別の欠落で表示される並行実装には戻さないこと。
    var serverItems = topic.evidence_items;
    if (serverItems && serverItems.length) {
      var mapped = [];
      var seenServerKey = {};
      var sourceBySignature = {};
      for (var si = 0; si < serverItems.length; si++) {
        var raw = serverItems[si];
        if (!raw) continue;
        var sKind = String(raw.kind || "source");
        var sId = String((sKind === "figure" ? (raw.figure_id || raw.id) : raw.id) || "");
        var sKey = lsCourseEvidenceKey(sKind, sId);
        if (seenServerKey[sKey]) continue;
        seenServerKey[sKey] = true;
        var sLatex = String(raw.latex || "");
        var sSummary = String(raw.summary || "");
        var sTitle = String(raw.title || "");
        if (!sTitle || sTitle === sId) {
          sTitle = sKind === "equation"
            ? equationTitle("", lsNormalizeEvidenceId(sId))
            : genericTitle(sKind);
        }
        // サーバは本文（summary）をそのまま title に流用することがある（claim / source）。
        // チップ用に短い抜粋へ落とし、カードの太字ヘッダは抑止する（重複表示の解消）。
        var sIsExcerpt = false;
        if (!sLatex && sSummary && sTitle === sSummary) {
          sTitle = lsShortSummary(sSummary, 60);
          sIsExcerpt = true;
        }
        var sItem = {
          key: sKey,
          kind: sKind,
          id: sId,
          title: sTitle,
          title_is_excerpt: sIsExcerpt,
          summary: sSummary,
          latex: sLatex,
          plain_text: spokenText(raw.plain_text),
          // 第 25 周 第 6 波（IK-1034）: サーバが別名を alt_ids に畳んで返す（項目は 1 つ）。
          alt_ids: (raw.alt_ids || []).map(function (a) { return String(a || ""); }).filter(Boolean),
          document_id: String(raw.document_id || ""),
          role: String(raw.role || ""),
          teaching: !!raw.teaching || String(raw.role || "") === "teaching_figure",
          confidence: String(raw.confidence || ""),
          server_item: true
        };
        if (sKind === "figure") {
          sItem.figure_id = String(raw.figure_id || sId);
          sItem.figure_key = String(raw.figure_key || "");
          sItem.caption = String(raw.caption || "");
        }
        // 同内容の別名 ID（source:topic_summary / source:summary）はカードを2枚作らず、
        // 別名を alt_ids に畳む（参照解決は lsEvidenceItemByRef が alt_ids も引く）。
        if (sKind === "source" && sSummary) {
          var sig = sTitle + "\x00" + sSummary;
          if (sourceBySignature[sig]) {
            var host = sourceBySignature[sig];
            host.alt_ids = (host.alt_ids || []).concat([sId]);
            continue;
          }
          sourceBySignature[sig] = sItem;
        }
        mapped.push(sItem);
      }
      if (mapped.length) return mapped;
    }

    // 数式は content_blocks 由来の formula（latex を持つ）で本文をレンダリングする。
    // evidence_links 由来の数式アイテムにも latex / label を引き当てて、根拠リンク
    // カード・チップが生 LaTeX 文字列ではなく数式・ラベルとして表示されるようにする。
    var formulaByNorm = {};
    lsTopicFormulas(topic).forEach(function (f) {
      formulaByNorm[lsNormalizeEvidenceId(f.id)] = f;
    });
    (topic.evidence_links || []).forEach(function (link) {
      if (!link) return;
      var kind = link.kind || "source";
      var id = link.target_id || link.id || "";
      if (kind === "equation") {
        var f = formulaByNorm[lsNormalizeEvidenceId(id)];
        var eqLatex = link.latex || (f && f.latex) || "";
        // タイトルに生 LaTeX も裸の内部 ID も出さない（EH2）。合成 ID は一般ラベルへ。
        var eqLabel = equationTitle(link.label || (f && f.label), lsNormalizeEvidenceId(id));
        // 旧 freeze データは summary / plain_text に生 TeX を持ちうる。意味の一行と
        // 読み下しの欄に TeX を出さない（サーバ側の同名ガードと同規則）。
        var eqSummary = link.summary || "";
        if (lsLooksLikeTexMath(eqSummary)) eqSummary = "";
        items.push({
          key: lsCourseEvidenceKey(kind, id),
          kind: kind,
          id: id,
          title: eqLabel,
          summary: eqSummary,
          latex: eqLatex,
          plain_text: spokenText(link.plain_text || (f && f.plain_text)),
          role: link.support_role || "equation",
          confidence: link.confidence || "",
        });
        return;
      }
      // 図（Figure のコース流通, 設計書 Phase4 §7.1）: course_content_builder が
      // linked_component_ids / linked_claim_ids から決定論導出した evidence item。
      // フィールドは figure_id / figure_key / document_id / caption（他 kind の
      // target_id/id 方式とは別立て）。ref は figure:<figure_id>。
      if (kind === "figure") {
        var figId = link.figure_id || id;
        items.push({
          key: lsCourseEvidenceKey(kind, figId),
          kind: kind,
          id: figId,
          figure_id: link.figure_id || figId,
          figure_key: link.figure_key || "",
          document_id: link.document_id || "",
          // IK-0949: 種類の印は描く側（lsEvidenceItemKindText）が 1 箇所で付ける。
          title: lsShortSummary(link.caption || figId || "図", 40),
          summary: link.caption || "",
          caption: link.caption || "",
          teaching: !!((link.extra && link.extra.teaching) || link.teaching),
          role: ((link.extra && link.extra.teaching) || link.teaching) ? "teaching_figure" : (link.support_role || "figure"),
          confidence: link.confidence || "",
        });
        return;
      }
      // equation 以外（source の equation_quote 等）でも latex を持てる。
      // 旧データ互換: summary に生 TeX が入っている場合は latex に移し、
      // タイトル・本文に生 LaTeX 文字列を出さず数式として描画する。
      var srcLatex = link.latex || "";
      var srcSummary = link.summary || "";
      if (!srcLatex && lsLooksLikeTexMath(srcSummary)) {
        srcLatex = srcSummary;
        srcSummary = "";
      }
      // 重複表示の解消: 旧実装は title に summary 全文をそのまま入れていたため、
      // カード描画（太字ヘッダ=title / 本文=summary）で同じ文が2回並んでいた。
      // title は「チップの見出し」として必要なので空にはせず、短い抜粋にして
      // title_is_excerpt を立てる（カード側は抜粋ヘッダを描かず本文のみ出す）。
      var srcTitle;
      var srcTitleIsExcerpt = false;
      if (srcLatex) {
        srcTitle = link.label || (link.support_role === "equation_quote" ? "数式引用" : "数式");
      } else if (link.label) {
        // component 等、builder が明示ラベルを持つリンクはラベルを見出しにする
        // （summary 本文とは別物なので抜粋扱いにしない。同一文なら
        // lsEvidenceCardShowsTitle の等値ガードが見出しを抑止する）。
        srcTitle = link.label;
      } else if (srcSummary) {
        srcTitle = lsShortSummary(srcSummary, 60);
        srcTitleIsExcerpt = true;
      } else {
        // 見出しに裸の内部 ID を出さない（EH2）。種別の一般ラベルへ落とす。
        srcTitle = genericTitle(kind);
      }
      items.push({
        key: lsCourseEvidenceKey(kind, id),
        kind: kind,
        id: id,
        title: srcTitle,
        title_is_excerpt: srcTitleIsExcerpt,
        summary: srcSummary,
        latex: srcLatex,
        role: link.support_role || "",
        confidence: link.confidence || "",
      });
    });
    (topic.linked_component_ids || []).forEach(function (id) {
      var blockComponent = lsTopicComponentById(topic, id);
      var component = lsCourseComponentById(id);
      var title = (blockComponent && (blockComponent.label || blockComponent.component_id)) ||
        (component && (component.name || component.label || component.id));
      var summary = (blockComponent && (blockComponent.teaching_takeaway || blockComponent.summary || "")) ||
        (component && (component.summary || component.teacher_notes || ""));
      items.push({
        key: lsCourseEvidenceKey("component", id),
        kind: "component",
        id: lsNormalizeEvidenceId(id),
        title: title || genericTitle("component"),
        summary: summary || "このトピックに関連付けられた論理コンポーネントです。要約はまだ生成されていません。",
        role: "support",
        confidence: topic.content_confidence || "",
      });
    });
    lsTopicFormulas(topic).forEach(function (formula) {
      items.push({
        key: lsCourseEvidenceKey("equation", formula.id),
        kind: "equation",
        id: lsNormalizeEvidenceId(formula.id),
        title: equationTitle(formula.label, lsNormalizeEvidenceId(formula.id)),
        // summary に生 TeX を入れない（EH1: 数式の再掲を作らない。かつてここの
        // `plain_text || latex` が生 TeX の供給源だった）。読み下しだけを使う。
        summary: spokenText(formula.plain_text),
        latex: formula.latex || "",
        role: "equation",
        confidence: topic.content_confidence || "",
      });
    });
    if (topic.source_excerpt) {
      items.push({
        key: lsCourseEvidenceKey("source", topic.linked_chunk_ids && topic.linked_chunk_ids[0] || "excerpt"),
        kind: "source",
        id: topic.linked_chunk_ids && topic.linked_chunk_ids[0] || "excerpt",
        title: "原文抜粋",
        summary: topic.source_excerpt,
        role: "source_span",
        confidence: topic.content_confidence || "",
      });
    }
    var seen = {};
    return items.filter(function (item) {
      if (seen[item.key]) return false;
      seen[item.key] = true;
      return true;
    });
  }

  // 同内容の別名 ID（サーバ DTO の source:topic_summary / source:summary）で畳んだ
  // アイテムを、別名側の参照からも解決できるようにする（カードは1枚のまま）。
  function lsEvidenceItemHasAltId(item, normalizedId) {
    var alts = (item && item.alt_ids) || [];
    for (var i = 0; i < alts.length; i++) {
      if (lsNormalizeEvidenceId(alts[i]) === normalizedId) return true;
    }
    return false;
  }

  function lsEvidenceItemByRef(topic, kind, id) {
    var key = lsCourseEvidenceKey(kind, id);
    var normalizedId = lsNormalizeEvidenceId(id);
    var items = lsTopicEvidenceItems(topic);
    var exact = items.find(function (item) {
      return item.key === key ||
        (item.kind === kind && lsNormalizeEvidenceId(item.id) === normalizedId) ||
        (item.kind === kind && lsEvidenceItemHasAltId(item, normalizedId));
    });
    if (exact) return exact;
    // kind フォールバック: 本文の埋め込みが kind を取り違えていても（例: 実体は
    // component なのに `claim:comp_001` と書かれている場合）、同一IDの根拠アイテムが
    // あれば解決する。これにより誤った kind 接頭辞による「未解決」表示を防ぐ。
    return items.find(function (item) {
      return lsNormalizeEvidenceId(item.id) === normalizedId;
    }) || null;
  }

  // IK-0949: 種類の印の 1 箇所。教員が作った説明図はサーバの印（origin_label）で区別する。
  function lsEvidenceItemKindText(item) {
    return (item && item.origin_label) || lsEvidenceKindLabel(item && item.kind);
  }

  // 第 25 周 第 5 波（IK-1010）: 教員が加えた資料（教材図スタジオで採用した図）か。
  function lsEvidenceItemIsTeacherAdded(item) {
    return !!(item && (item.teaching || item.role === "teaching_figure"));
  }

  // 根拠の項目を「教員が加えた資料」と「解析が拾った候補」に分ける。教員の資料は教材欄に
  // 埋め込んだ順（本文の位置）に並べ、埋め込みの無いものは末尾（元の並びを保つ）。
  function lsSplitTeacherAddedEvidence(topic, items) {
    var teacher = [];
    var machine = [];
    (items || []).forEach(function (item) {
      if (lsEvidenceItemIsTeacherAdded(item)) teacher.push(item);
      else machine.push(item);
    });
    var text = String(lsTopicStudentMaterialSource(topic) || "");
    var positioned = teacher.map(function (item, idx) {
      var figId = String(item.figure_id || item.id || "");
      var pos = figId ? text.indexOf("![[figure:" + figId) : -1;
      return { item: item, pos: pos < 0 ? Number.MAX_VALUE : pos, idx: idx };
    });
    positioned.sort(function (a, b) { return (a.pos - b.pos) || (a.idx - b.idx); });
    return { teacher: positioned.map(function (p) { return p.item; }), machine: machine };
  }

  function lsCourseEvidenceChipsHtml(topic) {
    var items = lsTopicEvidenceItems(topic);
    if (!items.length) {
      return '<div class="ls-course-evidence-chips"><span class="ls-course-muted">根拠リンク候補はまだありません。</span></div>';
    }
    var state = lsTopicEvidenceState(topic);
    var split = lsSplitTeacherAddedEvidence(topic, items);
    function lsCourseEvidenceChipButtons(list) {
      return list.map(function (item) {
        return '<button type="button" class="ls-evidence-chip" data-evidence-ref="' + escHtml(item.key) + '">' +
          escHtml(lsEvidenceItemKindText(item)) + ': ' + escHtml(item.title) +
        '</button>';
      }).join("");
    }
    var html = "";
    if (split.teacher.length) {
      html += '<div class="ls-course-draft-label" data-evidence-section="teacher_added">' +
        escHtml(state.teacher_added_heading || "") + '</div>' +
        '<div class="ls-course-evidence-chips" data-evidence-section-body="teacher_added">' +
        lsCourseEvidenceChipButtons(split.teacher) + '</div>';
    }
    if (split.machine.length) {
      // 第 25 周 第 6 波（IK-1010 の残り）: 根拠ありのトピックでも、教員の資料の区画があれば
      // 解析の候補の区画にサーバの見出し（analysis_heading）を付けて区別する。
      html += (state.unmapped_heading
          ? '<div class="ls-course-draft-label" data-evidence-section="unmapped">' + escHtml(state.unmapped_heading) + '</div>'
          : (split.teacher.length && state.analysis_heading
            ? '<div class="ls-course-draft-label" data-evidence-section="analysis">' + escHtml(state.analysis_heading) + '</div>'
            : '')) +
        '<div class="ls-course-evidence-chips">' + lsCourseEvidenceChipButtons(split.machine) + '</div>';
    }
    return html;
  }

  // 太字ヘッダ（title）を描くかどうか。title が本文（summary）の抜粋・同一文の場合は
  // 描かない（同じ文が2回並ぶのを防ぐ）。title_is_excerpt が無い旧保存データにも
  // 効くよう、title === summary の等値判定も併用する（後方互換ガード）。
  function lsEvidenceCardShowsTitle(item) {
    if (!item || !item.title) return false;
    if (item.title_is_excerpt) return false;
    var title = String(item.title).replace(/\s+/g, " ").trim();
    var summary = String(item.summary || "").replace(/\s+/g, " ").trim();
    return !(title && title === summary);
  }

  function lsCourseEvidenceHtml(topic) {
    var items = lsTopicEvidenceItems(topic);
    // CP9: トピック↔論文の対応付け来歴はペインの見出し行に1回だけ（カードには出さない）。
    var mappingNote = lsTopicMappingNoteHtml(topic);
    if (!items.length) {
      // IK-0875: 右ペインも中央と同じ根拠の状態（サーバの evidence_state）の文で言う。
      return mappingNote +
        '<div class="ls-course-evidence-empty">' +
        escHtml(lsTopicCoverageMessage(topic) || "このトピックに対応する根拠リンク候補はまだありません。") +
        '</div>';
    }
    // Phase 2: 論理要素（component）が1つ以上あるトピックは、その配下に主張・数式を
    // 束ねた構造アウトラインで描く。component アイテムが無いトピックは
    // 従来どおりフラットなカードリスト（グループバーなし）。
    // IK-1010: 教員が加えた資料は先頭の区画に（見出しはサーバの teacher_added_heading）、
    // 解析が拾った候補はその後ろに従来どおり。
    var split = lsSplitTeacherAddedEvidence(topic, items);
    var teacherHtml = split.teacher.length
      ? '<div class="ls-course-evidence-teacher" data-evidence-section="teacher_added">' +
          '<div class="ls-course-draft-label">' + escHtml(lsTopicEvidenceState(topic).teacher_added_heading || "") + '</div>' +
          split.teacher.map(function (item) { return lsCourseEvidenceCardHtml(topic, item); }).join("") +
        '</div>'
      : "";
    items = split.machine;
    // 第 6 波（IK-1010 の残り）: 右ペインも、教員の区画があるとき解析の区画に見出しを付ける。
    var analysisHeading = lsTopicEvidenceState(topic).analysis_heading;
    if (split.teacher.length && items.length && analysisHeading) {
      teacherHtml += '<div class="ls-course-draft-label" data-evidence-section="analysis">' + escHtml(analysisHeading) + '</div>';
    }
    mappingNote = [mappingNote, teacherHtml].join("");
    if (!items.length) return mappingNote;
    var groups = lsGroupCourseEvidenceItems(topic, items);
    if (!groups) {
      return mappingNote + '<div class="ls-course-evidence-list">' + items.map(function (item) {
        return lsCourseEvidenceCardHtml(topic, item);
      }).join("") + '</div>';
    }
    return mappingNote + '<div class="ls-course-evidence-list ls-course-evidence-outline">' +
      groups.map(function (group) {
        return lsEvidenceGroupHtml(topic, group);
      }).join("") +
    '</div>';
  }

  // 根拠リンクカード1枚。Phase 0/1 の DOM 契約（data-evidence-key /
  // data-evidence-toggle / data-evidence-context / フッター操作）はそのまま。
  // グループ化はこのカードを包む DOM を足すだけで、カード自身は変えない。
  function lsCourseEvidenceCardHtml(topic, item) {
      var metaLabel = lsEvidenceMetaLabel(item.role);
      return '<article class="ls-course-evidence-card" data-evidence-key="' + escHtml(item.key) + '">' +
        // ヘッダは開閉トグル（クリックで文脈の遅延読み込み + 左ドラフトの該当箇所へ）。
        '<button type="button" class="ls-course-evidence-head" data-evidence-toggle="' + escHtml(item.key) + '"' +
          ' data-ui-anchor="lecture-studio.evidence-context" aria-expanded="false">' +
          '<span class="ls-evidence-kind">' + escHtml(lsEvidenceItemKindText(item)) + '</span>' +
          (lsEvidenceCardShowsTitle(item) ? '<strong>' + escHtml(item.title) + '</strong>' : '') +
          '<span class="ls-course-evidence-caret" aria-hidden="true">▸</span>' +
        '</button>' +
        (item.latex
          ? '<div class="ls-course-evidence-formula">' + lsRenderKatex(item.latex, true) + '</div>'
          : (item.summary ? '<div class="ls-course-evidence-summary">' + lsRenderTextWithFormulas(item.summary, lsTopicFormulas(topic)) + '</div>' : '')) +
        (metaLabel ? '<div class="ls-course-evidence-meta"><span>' + escHtml(metaLabel) + '</span></div>' : '') +
        '<div class="ls-course-evidence-context-body" data-evidence-context="' + escHtml(item.key) + '" hidden></div>' +
        // 「深く検討」は文脈カード（ElementCard の操作行 = opts.onDeliberate）側に置く。
        // 解決済み element_id が取れたときだけ描かれる fail-closed なので、外殻に
        // hidden ボタンを置いて後から見せる必要は無くなった（§3.3 Phase 3）。
        '<div class="ls-course-evidence-actions">' +
          '<button type="button" class="ls-course-evidence-link" data-evidence-draft="' + escHtml(item.key) + '">ドラフトの該当箇所へ</button>' +
        '</div>' +
      '</article>';
  }

  // ── Phase 2: 根拠リンクの構造アウトライン（論理要素ごとのグループ）────────────
  // データ側の階層の正本は content_blocks の components ブロック item（rich 投影,
  // course_content_builder._content_blocks）:
  //   claims:    ["<claim_id>", ...]                                  — ID 文字列の配列
  //   equations: [{ id: "<equation_id>", role: "input|output|... " }]  — 役割付きオブジェクト
  // rich 投影を持たない旧データでは、コース components API 側の claim 参照
  // （evidence_claims / linked_claim_ids / claim_ids のいずれか。数式参照はこの API に
  // 無い）をフォールバックに使う。どちらも解決できない component はグループバー +
  // 自身のカードだけになり、子アイテムは「その他の根拠」に必ず現れる（情報を落とさない）。
  function lsEvidenceRefId(value) {
    if (!value) return "";
    if (typeof value === "string") return lsNormalizeEvidenceId(value);
    return lsNormalizeEvidenceId(
      value.id || value.claim_id || value.equation_id || value.target_id || "");
  }

  function lsComponentChildRefs(topic, componentId) {
    var refs = { claims: {}, equations: {} };
    var rich = lsTopicComponentById(topic, componentId) || {};
    (rich.claims || []).forEach(function (value) {
      var id = lsEvidenceRefId(value);
      if (id) refs.claims[id] = true;
    });
    (rich.equations || []).forEach(function (value) {
      var id = lsEvidenceRefId(value);
      if (id) refs.equations[id] = true;
    });
    var component = lsCourseComponentById(componentId) || {};
    ["evidence_claims", "linked_claim_ids", "claim_ids"].forEach(function (field) {
      (component[field] || []).forEach(function (value) {
        var id = lsEvidenceRefId(value);
        if (id) refs.claims[id] = true;
      });
    });
    return refs;
  }

  // 根拠アイテム列 → グループ列。component アイテムが無ければ null（＝フラット表示）。
  // 同じ claim / equation が複数 component に属す場合は最初の component のグループに
  // だけ置く（first-wins。重複表示に戻さない）。どのグループにも属さないアイテムは
  // 末尾の「その他の根拠」に集める（全アイテムが必ずどこかに1回だけ現れる）。
  function lsGroupCourseEvidenceItems(topic, items) {
    var componentItems = [];
    items.forEach(function (item) {
      if (item.kind === "component") componentItems.push(item);
    });
    if (!componentItems.length) return null;
    var placed = {};
    var groups = [];
    componentItems.forEach(function (comp) {
      placed[comp.key] = true;
      var refs = lsComponentChildRefs(topic, comp.id);
      var children = [];
      items.forEach(function (item) {
        if (placed[item.key]) return;
        if (item.kind !== "claim" && item.kind !== "equation") return;
        var norm = lsNormalizeEvidenceId(item.id);
        var owned = item.kind === "claim" ? refs.claims[norm] : refs.equations[norm];
        if (!owned) return;
        placed[item.key] = true;
        children.push(item);
      });
      groups.push({ component: comp, children: children });
    });
    var others = [];
    items.forEach(function (item) {
      if (!placed[item.key]) others.push(item);
    });
    if (others.length) groups.push({ component: null, children: others });
    return groups;
  }

  // グループバーの内訳は構成の件数だけ（評価数値ではない）。種別は固定順で並べる。
  var LS_EVIDENCE_GROUP_KIND_ORDER = ["claim", "equation", "figure", "source", "component"];

  function lsEvidenceGroupCountsLabel(children) {
    var counts = {};
    (children || []).forEach(function (item) {
      counts[item.kind] = (counts[item.kind] || 0) + 1;
    });
    var parts = [];
    LS_EVIDENCE_GROUP_KIND_ORDER.forEach(function (kind) {
      if (counts[kind]) parts.push(lsEvidenceKindLabel(kind) + " " + counts[kind]);
    });
    return parts.join("・");
  }

  // グループバーはカードヘッダ（文脈の開閉トグル）とは別コントロール。折りたたみ
  // だけを担当し、クリック責務を混ぜない。既定は展開（collapsed クラス無し）。
  function lsEvidenceGroupHtml(topic, group) {
    var isOthers = !group.component;
    var groupKey = isOthers ? "others" : group.component.key;
    var title = isOthers
      ? "その他の根拠"
      : lsEvidenceKindLabel("component") + ": " + (group.component.title || "無題");
    var detail = lsEvidenceGroupCountsLabel(group.children) ||
      (isOthers ? "" : "紐づく主張・数式はありません");
    var childrenHtml = group.children.map(function (child) {
      return lsCourseEvidenceCardHtml(topic, child);
    }).join("");
    var body;
    if (isOthers) {
      body = childrenHtml;
    } else {
      body = lsCourseEvidenceCardHtml(topic, group.component) +
        (childrenHtml
          ? '<div class="ls-evidence-group-children">' + childrenHtml + '</div>'
          : "");
    }
    return '<section class="ls-evidence-group" data-evidence-group="' + escHtml(groupKey) + '">' +
      '<button type="button" class="ls-evidence-group-bar"' +
        ' data-evidence-group-toggle="' + escHtml(groupKey) + '"' +
        ' data-ui-anchor="lecture-studio.evidence-group" aria-expanded="true">' +
        '<span class="ls-evidence-group-title">' + escHtml(title) + '</span>' +
        (detail ? '<span class="ls-evidence-group-detail">' + escHtml(detail) + '</span>' : '') +
        '<span class="ls-evidence-group-caret" aria-hidden="true">▾</span>' +
      '</button>' +
      '<div class="ls-evidence-group-body" data-evidence-group-body="' + escHtml(groupKey) + '">' +
        body +
      '</div>' +
    '</section>';
  }

  // フォーカス先が折りたたまれたグループ内にあるときは、先にグループを開く
  // （左ドラフトチップ・つまづきタブ・ペイン内ジャンプの全経路で効く）。
  function lsExpandEvidenceGroupFor(target) {
    var group = target && target.closest ? target.closest(".ls-evidence-group") : null;
    if (!group || !group.classList.contains("collapsed")) return;
    group.classList.remove("collapsed");
    var bar = group.querySelector("[data-evidence-group-toggle]");
    if (bar) bar.setAttribute("aria-expanded", "true");
    var body = group.querySelector("[data-evidence-group-body]");
    if (body) body.hidden = false;
  }

  function lsFocusEvidence(key) {
    var preview = document.getElementById("ls-display-preview");
    if (!preview || !key) return;
    preview.querySelectorAll(".ls-course-evidence-card").forEach(function (card) {
      card.classList.toggle("active", card.getAttribute("data-evidence-key") === key);
    });
    var target = preview.querySelector('[data-evidence-key="' + CSS.escape(key) + '"]');
    if (!target) return;
    lsExpandEvidenceGroupFor(target);
    target.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }

  // 右ペインの根拠カード → 左ドラフトの対応埋め込みへの逆リンク（双方向化）。
  // 左ドラフト側の埋め込み・チップは既存の [data-evidence-ref] を担体にしているので、
  // 同じキー（lsCourseEvidenceKey）で引き当てる。ドラフト末尾の根拠チップより本文中の
  // 埋め込みを優先する（本文の該当箇所を見せるのが目的）。見つからなければ false。
  function lsFocusDraftEvidence(key) {
    var draft = document.getElementById("ls-source-text");
    if (!draft || !key) return false;
    draft.querySelectorAll(".ls-draft-evidence-focus").forEach(function (el) {
      el.classList.remove("ls-draft-evidence-focus");
    });
    var targets = draft.querySelectorAll('[data-evidence-ref="' + CSS.escape(key) + '"]');
    if (!targets.length) return false;
    var target = null;
    targets.forEach(function (el) {
      if (target) return;
      if (!el.classList.contains("ls-evidence-chip")) target = el;
    });
    if (!target) target = targets[0];
    target.classList.add("ls-draft-evidence-focus");
    target.scrollIntoView({ block: "center", behavior: "smooth" });
    return true;
  }

  // ── 根拠リンクカードの上位/下位コンテキスト（W層 context lens の遅延取得）─────
  // 正本: docs/features/element_context_lens_design.md（W層の要素中心コンテキスト）。
  // 根拠リンクの kind → W層 element_type の写像。source は問い合わせ対象にしない
  // （出典抜粋は原文そのもので、上位/下位構造を持つ「要素」ではない）。
  var LS_EVIDENCE_CONTEXT_ELEMENT_TYPES = {
    component: "theory_component",
    claim: "theory_claim",
    equation: "equation",
    figure: "figure",
  };
  // 逆写像（W層 element_type → 根拠リンクの kind）。ペイン内ジャンプの対応判定に使う。
  // evidence → source: 根拠リンクの kind='source' の target_id は evidence_registry の
  // evidence_id（course_content_builder が linked_evidence_ids から起こす）なので、
  // W層が返す evidence ITEM は同一トピックの出典カードと突合できる（§16）。
  // 逆向き（kind='source' → 文脈フェッチ）は足さない — source カードには
  // トピック概要・原文抜粋のような evidence_id でない ID も混ざるため。
  var LS_EVIDENCE_CONTEXT_KINDS = {
    theory_component: "component",
    theory_claim: "claim",
    equation: "equation",
    figure: "figure",
    evidence: "source",
  };
  // 関係の裏付け状態バッジ（段階ラベルのみ・数値は出さない, W8）は統一パーツカードが
  // element-vocab.js（window.ElementVocab.statusLabel）経由で描く。原稿スタジオ側の
  // 独自バッジ関数（lsContextStatusLabel / lsContextStatusBadgeHtml）は §3.3 Phase 3 で
  // 撤去した — ここに再実装しないこと。

  function lsEvidenceContextElementType(kind) {
    return LS_EVIDENCE_CONTEXT_ELEMENT_TYPES[kind] || "";
  }

  function lsEvidenceContextDocumentId(item) {
    if (item && item.kind === "figure") return item.document_id || "";
    return lsCurrentDocumentId() || lsCoursePrimaryDocumentId();
  }

  function lsEvidenceContextFactHtml(text) {
    return '<div class="ls-course-muted">' + escHtml(text) + '</div>';
  }

  // カード展開時に一度だけ文脈を取得する。トピック/コース切替のステイル応答は
  // courseId 照合 + 描画先コンテナが右ペインに残っているかで破棄する
  // （lsLoadStumbleSummary と同型のキャッシュ・縮退方針）。
  function lsLoadEvidenceContext(topic, item, container) {
    if (!item || !container) return;
    lsLoadEvidenceContextAt(topic, item, container, {
      elementType: lsEvidenceContextElementType(item.kind),
      elementId: String(item.id || ""),
      documentId: lsEvidenceContextDocumentId(item),
      label: String(item.title || "")
    }, []);
  }

  // 中心（focusRef）を差し替えながら同じ枠へ描き直せる再入可能版。trail は
  // ここまで辿ってきた中心の配列（パンくず。先頭が最初の中心）。取得・キャッシュ・
  // ステイル破棄の方針は初回描画と中心移動で共通にする（経路が2つに分かれない）。
  function lsLoadEvidenceContextAt(topic, item, container, focusRef, trail) {
    if (!container || !focusRef) return;
    var nav = { container: container, focusRef: focusRef, trail: trail || [] };
    var elementType = String(focusRef.elementType || "");
    if (!elementType) {
      lsRenderEvidenceContextFact(topic, item, nav,
        "出典の抜粋です。上位・下位の構造の問い合わせは行いません。");
      return;
    }
    var documentId = String(focusRef.documentId || "");
    if (!documentId) {
      lsRenderEvidenceContextFact(topic, item, nav,
        "この要素に紐づく解析済みドキュメントが見つかりません。");
      return;
    }
    var elementId = String(focusRef.elementId || "");
    var cacheKey = elementType + ":" + lsNormalizeEvidenceId(elementId) + "@" + documentId;
    var cached = lsState.evidenceContextByKey[cacheKey];
    if (cached) { lsRenderEvidenceContext(topic, item, container, cached, nav); return; }
    lsRenderEvidenceContextFact(topic, item, nav, "文脈を読み込み中…");
    var courseId = lsState.courseId;
    apiFetch("/admin/deliberation/elements/" + encodeURIComponent(elementType) + "/" +
      encodeURIComponent(elementId) + "/context?document_id=" + encodeURIComponent(documentId))
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) {
        if (courseId !== lsState.courseId) return; // コース切替後の古い応答は捨てる
        if (!lsEvidenceContextStillVisible(container)) return; // トピック/タブ切替で破棄
        if (!data) {
          lsRenderEvidenceContextFact(topic, item, nav, "コンテキストを取得できませんでした。");
          return;
        }
        lsState.evidenceContextByKey[cacheKey] = data;
        lsRenderEvidenceContext(topic, item, container, data, nav);
      })
      .catch(function () {
        if (!lsEvidenceContextStillVisible(container)) return;
        lsRenderEvidenceContextFact(topic, item, nav, "コンテキストを取得できませんでした。");
      });
  }

  function lsEvidenceContextStillVisible(container) {
    var preview = document.getElementById("ls-display-preview");
    return !!(preview && container && preview.contains(container));
  }

  // ── 文脈の描画は統一パーツカード（element-card.js）に委譲する ────────────────
  // 正本: docs/architecture/admin_ux_issues_2026-08-01.md §3.2 / §3.3 Phase 3。
  // かつてここには根拠リンク専用のレーン HTML（ls-evidence-context-lane 系）があったが、
  // 「パーツ1個の描き方は出現箇所によらず同一」（P2）に寄せるため撤去した。
  // **独自のレーン HTML をここに再実装しないこと。**
  //
  // 外殻カード（lsCourseEvidenceCardHtml）の DOM 契約（data-evidence-key /
  // data-evidence-toggle / data-evidence-context / data-evidence-draft）は不変で、
  // 差し替えたのは data-evidence-context の中身だけ。
  //
  // ITEM 行の操作は itemActions に載せる（従来の2択をそのまま保つ）:
  //   - 同一トピックの根拠リンクに対応がある ITEM → 「この根拠リンク内で見る」
  //   - 対応が無く W層で中心に据えられる ITEM     → 「深く検討」
  // カード自身（focus）の「深く検討」は opts.onDeliberate。解決済み element_id が
  // 取れたときだけ渡す fail-closed なので、外殻の hidden ボタンは不要になった。

  // ── カード内の中心移動（パンくず）─────────────────────────────────────────
  // 文脈カードの ITEM 見出しをクリックすると、その要素を中心に据え直して同じ枠へ
  // 描き直す（モーダルを開かずに近傍を辿れる）。辿ってきた中心は trail に積み、
  // 「← 戻る」で1つずつ戻す。推測でジャンプ先は作らない（navigable の ITEM のみ）。
  //
  // ElementCard.mount は渡されたコンテナの innerHTML を全置換するため、パンくずを
  // 残すにはコンテナ内にホスト div を作ってそこへ mount する（外殻カードの DOM 契約
  // = data-evidence-context のコンテナ自体は変えない）。
  function lsEvidenceTrailLabel(ref) {
    var label = String((ref && ref.label) || "").replace(/\s+/g, " ").trim();
    if (label) return lsShortSummary(label, 24);
    var typeLabel = lsElementTypeLabel(String((ref && ref.elementType) || ""));
    return typeLabel || "要素";
  }

  function lsEvidenceTrailHtml(trail) {
    if (!trail || !trail.length) return "";
    var parts = [];
    for (var i = 0; i < trail.length; i++) {
      parts.push(escHtml(lsEvidenceTrailLabel(trail[i])));
    }
    return '<div class="ls-course-muted ls-evidence-context-trail">' +
      '<button type="button" class="ls-evidence-context-back" data-evidence-context-back="1">' +
        '← 戻る' +
      '</button>' +
      '<span>' + escHtml("たどった経路: ") + parts.join(escHtml(" › ")) + '</span>' +
    '</div>';
  }

  function lsBindEvidenceTrail(topic, item, nav) {
    var back = nav.container.querySelector("[data-evidence-context-back]");
    if (!back) return;
    back.addEventListener("click", function (e) {
      e.stopPropagation();
      var trail = (nav.trail || []).slice();
      var prev = trail.pop();
      if (!prev) return;
      lsLoadEvidenceContextAt(topic, item, nav.container, prev, trail);
    });
  }

  // パンくず + カードのホストを用意して、mount 先（内側の div）を返す。
  function lsEvidenceContextHost(topic, item, nav) {
    nav.container.innerHTML = lsEvidenceTrailHtml(nav.trail) +
      '<div class="ls-evidence-context-host"></div>';
    lsBindEvidenceTrail(topic, item, nav);
    return nav.container.querySelector(".ls-evidence-context-host") || nav.container;
  }

  function lsRenderEvidenceContextFact(topic, item, nav, text) {
    lsEvidenceContextHost(topic, item, nav).innerHTML = lsEvidenceContextFactHtml(text);
  }

  function lsEvidenceCenterOnItem(topic, item, nav, ctxItem) {
    if (!ctxItem || !ctxItem.navigable) return;
    var elementType = String(ctxItem.element_type || "");
    var elementId = String(ctxItem.element_id || ctxItem.id || "");
    if (!elementType || !elementId) return;
    var next = {
      elementType: elementType,
      elementId: elementId,
      documentId: String(ctxItem.document_id || "") ||
        String((nav.focusRef && nav.focusRef.documentId) || "") ||
        lsEvidenceContextDocumentId(item),
      label: String(ctxItem.label || "")
    };
    lsLoadEvidenceContextAt(topic, item, nav.container, next,
      (nav.trail || []).concat([nav.focusRef]));
  }

  // ローカル対応判定の memo（when / onClick から同じ ITEM で何度も引かれるため）。
  function lsEvidenceContextMatcher(topic) {
    var cache = {};
    return function (ctxItem) {
      ctxItem = ctxItem || {};
      var key = String(ctxItem.element_type || "") + "|" +
        String(ctxItem.element_id || ctxItem.id || "") + "|" + String(ctxItem.label || "");
      if (!Object.prototype.hasOwnProperty.call(cache, key)) {
        cache[key] = lsEvidenceContextLocalMatch(topic, ctxItem) || null;
      }
      return cache[key];
    };
  }

  function lsEvidenceContextCardOpts(topic, item, focus, nav) {
    var matchOf = lsEvidenceContextMatcher(topic);
    var opts = {
      variant: window.ElementCard ? window.ElementCard.VARIANT_EDITABLE : "editable",
      escapeHtml: escHtml,
      renderMath: lsRenderKatex,
      className: "ls-evidence-context-card",
      // 中心の状態バッジと要確認事項は統一パーツカードが element-vocab.js 経由で描く
      // （段階ラベルのみ・生数値は渡さない, W8）。未知・空の status は
      // ElementCard 側の statusBadgeHtml が "" に落として行ごと出さない。
      metaBadges: [{ status: (focus && focus.contextual_role_status) || "" }],
      reviewNotes: (focus && focus.review_notes) || [],
      // ITEM 見出しのクリックで中心を移す（パンくず付き）。現在の中心（nav.focusRef）が
      // 無い呼び出しでは戻り先を作れないので中心移動を出さない（fail-closed）。
      onCenter: nav && nav.focusRef ? function (ctxItem) {
        lsEvidenceCenterOnItem(topic, item, nav, ctxItem);
      } : null,
      // 外殻カード（lsCourseEvidenceCardHtml）が既に種別チップ・タイトル・要約/数式を
      // 表示しているため、内側カードの頭と本文は出さない（同じ内容の再掲を防ぐ）。
      hideHead: true,
      hideBody: true,
      // document スコープの画面なので、役割見出しは既存文言「この論文での役割」を使う。
      roleLabel: "この論文での役割",
      // cardId は付けない。1つの data-evidence-context コンテナに1枚しか mount しない
      // ので不要で、根拠キー（任意文字列）を属性セレクタに混ぜることも避けられる。
      // 主語が根拠リンクの要素であることを示す既存文言をそのまま維持する。
      laneTitles: {
        upper: "上位（この要素が支えるもの）",
        lower: "下位（この要素を支えるもの）"
      },
      itemActions: [
        {
          label: "この根拠リンク内で見る",
          className: "ls-evidence-context-jump",
          when: function (ctxItem) { return !!matchOf(ctxItem); },
          onClick: function (ctxItem) {
            var match = matchOf(ctxItem);
            if (match) lsFocusEvidence(match.key);
          }
        },
        {
          label: "深く検討",
          anchor: "lecture-studio.component-deliberate",
          when: function (ctxItem) {
            if (matchOf(ctxItem)) return false;
            return !!(ctxItem && ctxItem.navigable && ctxItem.element_id && window.Deliberation);
          },
          onClick: function (ctxItem) {
            if (window.Deliberation) {
              window.Deliberation.openElement(
                String(ctxItem.element_type || ""), String(ctxItem.element_id || ""), {
                  documentId: ctxItem.document_id || "",
                  title: String(ctxItem.label || "")
                });
            }
          }
        }
      ]
    };
    // カード自身の「深く検討」は、解決済みの element_id が取れたときだけ渡す
    // （旧 lsRevealEvidenceDeliberateButton の fail-closed をそのまま引き継ぐ）。
    var elementType = (focus && focus.element_type) || lsEvidenceContextElementType(item.kind);
    var elementId = (focus && focus.element_id) || "";
    if (!elementType || !elementId) return opts;
    if (window.Deliberation) {
      opts.deliberateAnchor = "lecture-studio.component-deliberate";
      opts.onDeliberate = function () {
        window.Deliberation.openElement(String(elementType), String(elementId), {
          documentId: (focus && focus.document_id) || lsEvidenceContextDocumentId(item) || "",
          // 中心移動後は外殻カードの item ではなく現在の中心の見出しを渡す。
          title: String((focus && (focus.headline || focus.label)) || item.title || "")
        });
      };
    }
    return opts;
  }

  function lsRenderEvidenceContext(topic, item, container, data, nav) {
    nav = nav || { container: container, focusRef: null, trail: [] };
    if (!data || data.available === false) {
      lsRenderEvidenceContextFact(topic, item, nav,
        (data && data.note) || "この要素の文脈情報はまだありません。");
      return;
    }
    if (!window.ElementCard) {
      // 部品未読み込みは事実文へ縮退する（独自レーン HTML の二重実装は持たない）。
      lsRenderEvidenceContextFact(topic, item, nav, "文脈の表示部品を読み込めませんでした。");
      return;
    }
    window.ElementCard.mount(lsEvidenceContextHost(topic, item, nav), data,
      lsEvidenceContextCardOpts(topic, item, data.focus || {}, nav));
  }

  // 同一トピックの根拠リンクに対応アイテムがあるか。(1) ID 一致 → (2) 同 kind の
  // タイトル/サマリ先頭一致（ITEM.label はサーバ側で切り詰められるため前方一致）。
  function lsEvidenceContextLocalMatch(topic, ctxItem) {
    var kind = LS_EVIDENCE_CONTEXT_KINDS[ctxItem && ctxItem.element_type];
    if (!kind) return null;
    if (ctxItem.element_id) {
      var byId = lsEvidenceItemByRef(topic, kind, ctxItem.element_id);
      if (byId) return byId;
    }
    var label = String(ctxItem.label || "").replace(/\s+/g, " ").trim();
    label = label.replace(/\.\.\.$/, "").replace(/…$/, "").trim();
    if (label.length < 8) return null;
    var found = null;
    lsTopicEvidenceItems(topic).forEach(function (evi) {
      if (found || evi.kind !== kind) return;
      var summary = String(evi.summary || "").replace(/\s+/g, " ").trim();
      var title = String(evi.title || "").replace(/\s+/g, " ").trim();
      if ((summary && summary.indexOf(label) === 0) || (title && title.indexOf(label) === 0)) {
        found = evi;
      }
    });
    return found;
  }

  // 右ペイン根拠カードの配線（開閉トグル + 双方向リンク + フッター操作）。
  function lsBindCourseEvidenceCards(topic, container) {
    if (!container) return;
    var itemsByKey = {};
    lsTopicEvidenceItems(topic).forEach(function (item) { itemsByKey[item.key] = item; });
    // Phase 2 のグループバー（構造アウトラインの折りたたみ）。カードヘッダとは別
    // コントロールで、文脈の遅延ロード・ドラフト移動は行わない。
    container.querySelectorAll("[data-evidence-group-toggle]").forEach(function (bar) {
      bar.addEventListener("click", function () {
        var group = this.closest(".ls-evidence-group");
        if (!group) return;
        var collapsed = group.classList.toggle("collapsed");
        this.setAttribute("aria-expanded", collapsed ? "false" : "true");
        var body = group.querySelector("[data-evidence-group-body]");
        if (body) body.hidden = collapsed;
      });
    });
    container.querySelectorAll("[data-evidence-toggle]").forEach(function (head) {
      head.addEventListener("click", function () {
        var card = this.closest(".ls-course-evidence-card");
        if (!card) return;
        var key = card.getAttribute("data-evidence-key");
        var body = card.querySelector("[data-evidence-context]");
        if (card.classList.contains("expanded")) {
          card.classList.remove("expanded");
          this.setAttribute("aria-expanded", "false");
          if (body) body.hidden = true;
          return;
        }
        card.classList.add("expanded");
        this.setAttribute("aria-expanded", "true");
        if (body) {
          body.hidden = false;
          lsLoadEvidenceContext(topic, itemsByKey[key], body);
        }
        // 展開時に左ドラフトの対応箇所へスクロール + ハイライト（Phase 0 の双方向化）。
        lsFocusDraftEvidence(key);
      });
    });
    container.querySelectorAll("[data-evidence-draft]").forEach(function (btn) {
      btn.addEventListener("click", function (e) {
        e.stopPropagation();
        lsFocusDraftEvidence(this.getAttribute("data-evidence-draft"));
      });
    });
  }

  function lsRenderCourseListPreview(text, topic, emptyMessage) {
    var items = lsSplitLines(text);
    if (!items.length) return '<div class="ls-course-muted">' + escHtml(emptyMessage || "未入力です。") + '</div>';
    return '<ul class="ls-course-preview-list">' + items.map(function (item) {
      return '<li>' + lsRenderCourseMaterialPreview(item, topic) + '</li>';
    }).join("") + '</ul>';
  }

  function lsRenderCheckQuestionPreview(item, topic) {
    item = item || {};
    if (!item.question) return '<div class="ls-course-muted">確認問題はまだ入力されていません。</div>';
    var html = '<div class="ls-course-check-preview">';
    html += '<div><strong>問題</strong><br>' + lsRenderCourseMaterialPreview(item.question, topic) + '</div>';
    if (item.model_answer) {
      html += '<div><strong>模範解答</strong><br>' + lsRenderCourseMaterialPreview(item.model_answer, topic) + '</div>';
    }
    if (item.answer_requirements && item.answer_requirements.length) {
      html += '<div><strong>回答に必要な要素</strong>' +
        '<ul class="ls-course-preview-list">' + item.answer_requirements.map(function (req) {
          return '<li>' + escHtml(req) + '</li>';
        }).join("") + '</ul></div>';
    }
    if (item.explanation) {
      html += '<div><strong>解説</strong><br>' + lsRenderCourseMaterialPreview(item.explanation, topic) + '</div>';
    }
    html += '</div>';
    return html;
  }

  // 行内装飾（太字）。教材プレビュー各所で共通利用する。
  function lsInlineMd(s) {
    return s.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
  }

  // Markdown のブロック変換（見出し #..###### / 箇条書き - * + / 番号付き 1. 1)）。
  // 授業用ドラフト・スライド・トピック教材プレビューで共通利用し、受講画面(app.js の
  // mdBlocksToHtml)と表示規則を揃える。入力は escHtml 済み + 数式/チップのプレースホルダ
  // 置換済みであること。inline は行内装飾コールバック、headingBase は見出しレベルの
  // シフト量（教材は 1 = "#"→h2、上限 h6）。空行が段落/リストの区切り、行内改行は <br>。
  function lsMdBlocksToHtml(escaped, inline, headingBase) {
    var lines = String(escaped).split("\n");
    var out = [];
    var listType = null; // "ul" | "ol"
    var para = [];
    var base = headingBase || 0;
    function closeList() { if (listType) { out.push("</" + listType + ">"); listType = null; } }
    function flushPara() { if (para.length) { out.push("<p>" + para.join("<br>") + "</p>"); para = []; } }
    for (var i = 0; i < lines.length; i++) {
      var line = lines[i].replace(/\s+$/, "");
      if (line === "") { flushPara(); closeList(); continue; }
      var h = /^(#{1,6})\s+(.*)$/.exec(line);
      if (h) {
        flushPara(); closeList();
        var lvl = Math.min(6, h[1].length + base);
        out.push("<h" + lvl + ">" + inline(h[2]) + "</h" + lvl + ">");
        continue;
      }
      var ul = /^\s*[-*+]\s+(.*)$/.exec(line);
      if (ul) {
        flushPara();
        if (listType !== "ul") { closeList(); out.push("<ul>"); listType = "ul"; }
        out.push("<li>" + inline(ul[1]) + "</li>");
        continue;
      }
      var ol = /^\s*(\d+)[.)]\s+(.*)$/.exec(line);
      if (ol) {
        flushPara();
        if (listType !== "ol") {
          closeList();
          var start = parseInt(ol[1], 10);
          out.push(start > 1 ? '<ol start="' + start + '">' : "<ol>");
          listType = "ol";
        }
        out.push("<li>" + inline(ol[2]) + "</li>");
        continue;
      }
      closeList();
      para.push(inline(line));
    }
    flushPara(); closeList();
    return out.join("");
  }

  function lsRenderCourseMaterialPreview(text, topic) {
    var formulas = lsTopicFormulas(topic);
    var formulaById = {};
    // IK-0944: id の鍵を優先し、並び順の鍵（FORMULA_i）は空いているときだけ（学習画面と同じ規則）。
    formulas.forEach(function (formula) {
      if (!formula || !formula.id) return;
      var normalizedId = lsNormalizeEvidenceId(formula.id);
      formulaById[String(formula.id)] = formula;
      formulaById[normalizedId] = formula;
      formulaById["[[" + normalizedId + "]]"] = formula;
    });
    formulas.forEach(function (formula, idx) {
      if (!formula) return;
      if (!Object.prototype.hasOwnProperty.call(formulaById, "FORMULA_" + idx)) formulaById["FORMULA_" + idx] = formula;
      if (!Object.prototype.hasOwnProperty.call(formulaById, "[[FORMULA_" + idx + "]]")) formulaById["[[FORMULA_" + idx + "]]"] = formula;
    });
    var embedBlocks = [];
    var mathBlocks = [];
    function preserveMath(expr, display) {
      var idx = mathBlocks.length;
      mathBlocks.push({ expr: expr, display: display });
      return "@@EG_COURSE_MATH_" + idx + "@@";
    }
    function preserveEmbed(kind, id, inline) {
      var idx = embedBlocks.length;
      embedBlocks.push({ kind: kind, id: id, inline: inline });
      return "@@EG_COURSE_EMBED_" + idx + "@@";
    }
    var preserved = lsNormalizePreviewLineBreaks(text || "");
    preserved = preserved.replace(/!\[\[equation:\s*\[\[([^\]]+)\]\]\s*\]\]/g, "![[equation:$1]]");
    preserved = preserved.replace(/\[\[equation:\s*\[\[([^\]]+)\]\]\s*\]\]/g, "[[equation:$1]]");
    preserved = preserved.replace(/!\[\[([a-z_]+):([^\]]+)\]\]/g, function (_m, kind, id) {
      return preserveEmbed(kind, id, false);
    });
    preserved = preserved.replace(/\[\[([a-z_]+):([^\]]+)\]\]/g, function (_m, kind, id) {
      return preserveEmbed(kind, id, true);
    });
    preserved = preserved.replace(/\[\[([^\[\]:]+)\]\]/g, function (m, id) {
      var formula = formulaById[m] || formulaById[id] || formulaById[lsNormalizeEvidenceId(id)];
      if (!formula) return m;
      return preserveMath(formula.latex || formula.summary || id, true);
    });
    preserved = preserved.replace(/\\\[([\s\S]+?)\\\]/g, function (_m, expr) {
      return preserveMath(expr, true);
    });
    preserved = preserved.replace(/\$\$([\s\S]+?)\$\$/g, function (_m, expr) {
      return preserveMath(expr, true);
    });
    preserved = preserved.replace(/\\\(([\s\S]+?)\\\)/g, function (_m, expr) {
      return preserveMath(expr, false);
    });
    preserved = preserved.replace(/\$([^\$\n]+?)\$/g, function (_m, expr) {
      return preserveMath(expr, false);
    });
    var html = lsMdBlocksToHtml(escHtml(preserved), lsInlineMd, 1);
    html = html.replace(/@@EG_COURSE_MATH_(\d+)@@/g, function (_m, idx) {
      var block = mathBlocks[parseInt(idx, 10)];
      return block ? lsRenderKatex(block.expr, block.display) : "";
    });
    html = html.replace(/@@EG_COURSE_EMBED_(\d+)@@/g, function (_m, idx) {
      var embed = embedBlocks[parseInt(idx, 10)];
      if (!embed) return "";
      var embedId = lsNormalizeEvidenceId(embed.id);
      var key = lsCourseEvidenceKey(embed.kind, embedId);
      var evidenceItem = lsEvidenceItemByRef(topic, embed.kind, embedId);
      if (embed.kind === "equation") {
        var formula = formulaById[String(embed.id)] || formulaById[embedId] ||
          (evidenceItem && (evidenceItem.latex || evidenceItem.plain_text || evidenceItem.raw_text) ? evidenceItem : null);
        var body = lsEquationEmbedBody(formula);
        if (body) {
          return '<button type="button" class="ls-material-embed ls-material-formula-only" data-evidence-ref="' + escHtml(key) + '">' +
            body +
          '</button>';
        }
        return '<button type="button" class="ls-material-embed ls-material-missing" data-evidence-ref="' + escHtml(key) + '">' +
          '<span class="ls-material-embed-kind">未解決の数式</span>' +
          '<strong>' + escHtml(embedId || "数式") + '</strong>' +
          '<span class="ls-material-embed-summary">この数式IDに対応する数式本文を取得できませんでした。</span>' +
        '</button>';
      }
      // 図（Figure のコース流通, 設計書 Phase4 §7.2）: ![[figure:id]] の解決。
      // 画像は Authorization ヘッダ必須の admin endpoint（/admin/documents/{document_id}/
      // figures/{figure_id}/image）からしか取得できないため、ここでは fetch 用パスを
      // data-figure-fetch-path に仕込んだ <img> を描くだけに留め、実体は
      // lsHydrateFigureEmbeds() が DOM 挿入後に apiFetchRaw + blob で取得する
      // （admin.js の図サムネイル読込 loadFigureThumbnail と同じ方式）。
      if (embed.kind === "figure") {
        var figureItem = evidenceItem && evidenceItem.kind === "figure" ? evidenceItem : null;
        // 教材図スタジオ（teaching_figure_studio_design.md §7.3）: 2段フォールバック。
        // ① evidence_links 由来 item（document_id 付き）→ ② コース構造の figures_index
        // （教員が手で挿入した図・採用済みの生成図もここで解決する。学習画面との整合）。
        var figureFetchPath = "";
        var figureCaption = (figureItem && figureItem.caption) || "";
        if (figureItem && figureItem.figure_id && figureItem.document_id) {
          figureFetchPath = "/admin/documents/" + encodeURIComponent(figureItem.document_id) +
            "/figures/" + encodeURIComponent(figureItem.figure_id) + "/image";
        } else {
          var indexed = lsFigureIndexFetch(
            (figureItem && figureItem.figure_id) ? figureItem.figure_id : embedId
          );
          if (indexed) {
            figureFetchPath = indexed.path;
            if (!figureCaption) figureCaption = indexed.caption;
          }
        }
        if (figureFetchPath) {
          return '<figure class="material-figure ls-material-figure" data-evidence-ref="' + escHtml(key) + '">' +
            '<span class="material-figure-frame">' +
              '<img class="material-figure-img ls-figure-embed-img" data-figure-fetch-path="' + escHtml(figureFetchPath) + '" style="display:none" alt="' + escHtml(figureCaption || "図") + '">' +
              '<span class="material-figure-placeholder">画像を読み込み中…</span>' +
            '</span>' +
            (figureCaption ? '<figcaption class="material-figure-caption">' + escHtml(lsShortSummary(figureCaption, 200)) + '</figcaption>' : "") +
          '</figure>';
        }
        return '<button type="button" class="ls-material-embed ls-material-missing" data-evidence-ref="' + escHtml(key) + '">' +
          '<span class="ls-material-embed-kind">未解決の図</span>' +
          '<strong>' + escHtml(embedId || "図") + '</strong>' +
          '<span class="ls-material-embed-summary">この図IDに対応する画像情報を取得できませんでした。</span>' +
        '</button>';
      }
      if (embed.kind === "source" && (embedId === "summary" || embedId === "topic_summary")) {
        return '<button type="button" class="ls-material-embed ls-material-evidence-card ls-material-source" data-evidence-ref="' + escHtml(key) + '">' +
          '<span class="ls-material-embed-kind">概要</span>' +
          '<strong>トピック概要</strong>' +
          '<span class="ls-material-embed-summary">' + escHtml(lsShortSummary(topic.summary || "", 260) || "このトピックの概要はまだ生成されていません。") + '</span>' +
        '</button>';
      }
      // 特定の根拠アイテム（source span / claim / component 等）が解決できる場合は、
      // 汎用のトピック原文抜粋フォールバックより優先して、そのアイテム自身を表示する。
      if (evidenceItem) {
        // component / claim は引用チップへ格下げする（design:
        // docs/features/component_evidence_redesign.md 方向A）。教科書の主役は
        // 本文の説明であり、これらは grounding アンカーに徹する。クリックすると
        // 既存の data-evidence-ref 配線経由で右ペインの根拠カードへフォーカスする。
        if (evidenceItem.kind === "component" || evidenceItem.kind === "claim") {
          return '<button type="button" class="ls-material-evidence-chip" data-evidence-ref="' + escHtml(key) + '" data-evidence-kind="' + escHtml(evidenceItem.kind) + '">' +
            '<span class="ls-material-evidence-chip-icon">⚓</span>' +
            // 第 25 周 第 7 波（IK-0571）: 受講画面と同じく表示名を優先し、原文のままならサーバの印。
            '<span class="ls-material-evidence-chip-label">' + escHtml(evidenceItem.display_label || evidenceItem.title || evidenceItem.id) + '</span>' +
            (evidenceItem.title_original_mark
              ? '<span class="original-text-mark" style="margin-left:4px;font-size:0.85em;opacity:0.75">' + escHtml(evidenceItem.title_original_mark) + '</span>'
              : '') +
          '</button>';
        }
        // 数式（equation_quote の source 等）は生 LaTeX 文字列を切り詰めて出さず、
        // KaTeX で数式として描画する。
        var embedBody = evidenceItem.latex
          ? '<span class="ls-material-embed-summary ls-material-embed-formula">' + lsRenderKatex(evidenceItem.latex, true) + '</span>'
          : '<span class="ls-material-embed-summary">' + escHtml(lsShortSummary(evidenceItem.summary, 260) || "この教材要素に紐づく根拠リンクです。右ペインで詳細を確認できます。") + '</span>';
        // admin ドラフト画面では grounding 情報（この根拠が果たす役割）を維持する
        // （学習UI側は ls-material-embed-meta を出さない方針。§受け入れ基準）。
        // CP9: 照合来歴（対応付け）はここには出さない — ペイン見出しに1回だけ。
        return '<button type="button" class="ls-material-embed ls-material-evidence-card" data-evidence-ref="' + escHtml(key) + '">' +
          '<span class="ls-material-embed-kind">' + escHtml(lsEvidenceKindLabel(evidenceItem.kind)) + '</span>' +
          '<strong>' + escHtml(evidenceItem.title || evidenceItem.id) + '</strong>' +
          embedBody +
          '<span class="ls-material-embed-meta">' + escHtml(lsEvidenceMetaLabel(evidenceItem.role)) + '</span>' +
        '</button>';
      }
      if (embed.kind === "source" && topic.source_excerpt) {
        return '<button type="button" class="ls-material-embed ls-material-evidence-card ls-material-source" data-evidence-ref="' + escHtml(key) + '">' +
          '<span class="ls-material-embed-kind">原文抜粋</span>' +
          '<strong>参照抜粋</strong>' +
          '<span class="ls-material-embed-summary">' + escHtml(lsShortSummary(topic.source_excerpt, 260)) + '</span>' +
        '</button>';
      }
      return '<button type="button" class="ls-material-embed ls-material-evidence-card ls-material-missing" data-evidence-ref="' + escHtml(key) + '">' +
        '<span class="ls-material-embed-kind">未解決</span>' +
        '<strong>' + escHtml(embed.kind + ":" + embed.id) + '</strong>' +
        '<span class="ls-material-embed-summary">このIDに対応する根拠サマリを取得できませんでした。根拠リンクの対応付けを確認してください。</span>' +
      '</button>';
    });
    return html || '<div class="ls-course-muted">教材プレビューは空です。</div>';
  }

  // 教材図スタジオ（§7.3）: コース構造の figures_index から画像取得パスを引く
  // （プレビュー解決の2段目）。抽出図は document 経路、生成図（teaching）はコース経路。
  // image_url が返っていればそれを使う（"/api" プレフィックスは apiFetchRaw と
  // 整合させるため剥がす。admin.js の loadFigureThumbnail と同じ流儀）。
  function lsFigureIndexFetch(figureId) {
    var id = lsNormalizeEvidenceId(figureId);
    var index = lsState.figuresIndex || {};
    var entry = index[id] || index[figureId];
    if (!entry) return null;
    var path = entry.image_url || "";
    if (path && path.indexOf("/api/") === 0) path = path.substring(4);
    if (!path && entry.teaching && lsState.courseId) {
      path = "/admin/courses/" + encodeURIComponent(lsState.courseId) +
        "/teaching-figures/" + encodeURIComponent(id) + "/image";
    }
    if (!path && entry.document_id) {
      path = "/admin/documents/" + encodeURIComponent(entry.document_id) +
        "/figures/" + encodeURIComponent(id) + "/image";
    }
    if (!path) return null;
    return { path: path, caption: entry.caption || "" };
  }

  // lsCourseDraftHtml(topic) の innerHTML 差し替え後に呼ぶ。container 内の未取得
  // <img data-figure-fetch-path>（![[figure:id]] の解決先）を apiFetchRaw + blob で
  // 取得して差し替える（admin.js の loadFigureThumbnail と同じ方式。学習者向け同様
  // Authorization ヘッダ必須のため <img src> を直接指定できない）。図が無い/未解決の
  // ドラフトでは querySelectorAll が空になり何もしない（防御的スキップ）。
  function lsHydrateFigureEmbeds(container) {
    if (!container || !container.querySelectorAll) return;
    if (container._lsFigureObjectUrls) {
      container._lsFigureObjectUrls.forEach(function (u) {
        try { URL.revokeObjectURL(u); } catch (e) { /* noop */ }
      });
    }
    container._lsFigureObjectUrls = [];
    container.querySelectorAll("img.ls-figure-embed-img[data-figure-fetch-path]").forEach(function (img) {
      var path = img.getAttribute("data-figure-fetch-path");
      img.removeAttribute("data-figure-fetch-path");
      if (!path) { lsMarkFigureEmbedFailed(img); return; }
      apiFetchRaw(path, { _noJson: true })
        .then(function (res) {
          if (!res.ok) throw new Error("figure image fetch failed");
          return res.blob();
        })
        .then(function (blob) {
          var url = URL.createObjectURL(blob);
          container._lsFigureObjectUrls.push(url);
          img.src = url;
          img.style.display = "";
          var placeholder = img.parentNode && img.parentNode.querySelector(".material-figure-placeholder");
          if (placeholder) placeholder.remove();
        })
        .catch(function () {
          lsMarkFigureEmbedFailed(img);
        });
    });
  }

  function lsMarkFigureEmbedFailed(img) {
    img.style.display = "none";
    var placeholder = img.parentNode && img.parentNode.querySelector(".material-figure-placeholder");
    if (placeholder) {
      placeholder.textContent = "画像を表示できません";
      placeholder.classList.add("material-figure-missing");
    }
  }

  function lsRenderWorkspace() {
    var chunk = lsGetSelectedChunk();
    var metaEl = document.getElementById("ls-chunk-meta");
    lsUpdateWorkTabActive();
    var currentView = lsState.view || "edit";
    if (lsState.selectedScope && lsState.selectedScope.type === "course_topic" && !lsIsTheoryGraphView(currentView)) {
      var selectedTopic = lsGetSelectedCourseTopic();
      if (selectedTopic) {
        lsRenderSelectedCourseTopic(selectedTopic);
        lsUpdateAssistantContext();
        return;
      }
    }
    if (lsState.selectedScope && lsState.selectedScope.type === "component" && currentView === "theory") {
      var selectedComponent = lsGetSelectedCourseComponent();
      if (selectedComponent) {
        lsRenderSelectedCourseComponent(selectedComponent);
        lsUpdateAssistantContext();
        return;
      }
    }
    if (!chunk && lsState.view === "graph" && lsState.chunks && lsState.chunks.length) {
      chunk = lsState.chunks[0];
      lsState.selectedChunkId = chunk.chunk_id;
      if (!lsScopeHasDocumentContext(lsState.selectedScope)) {
        lsState.selectedScope = {
          type: "paper",
          documentId: chunk.document_id || chunk.material_id || "",
        };
      }
    }
    if (!chunk) {
      document.getElementById("ls-workspace").innerHTML = '<div class="ls-empty-state">チャンクを選択すると編集ワークベンチが表示されます</div>';
      metaEl.textContent = "チャンクを選択してください";
      lsUpdateAssistantContext();
      return;
    }

    lsEnsureWorkspace();
    metaEl.textContent = "チャンク #" + (chunk.chunk_index || 0) +
      (chunk.page_start ? " / PDF p." + chunk.page_start : "") +
      (chunk.material_id ? " / " + chunk.material_id : "");

    var sourceEl = document.getElementById("ls-source-text");
    var displayEl = document.getElementById("ls-display-text");
    var spokenEl = document.getElementById("ls-spoken-text");
    var formulasEl = document.getElementById("ls-formulas");
    // レクチャースライド同期 (migration 040 Phase 3)
    var slidesEl = document.getElementById("ls-slides-panel");
    var slideToolsRow = document.getElementById("ls-slide-tools-row");
    sourceEl.textContent = chunk.raw_text || chunk.text || "(抽出テキストなし)";
    if (displayEl.value !== (chunk.display_text || chunk.text || "")) displayEl.value = chunk.display_text || chunk.text || "";
    if (spokenEl.value !== (chunk.spoken_text || displayEl.value || "")) spokenEl.value = chunk.spoken_text || displayEl.value || "";
    displayEl.disabled = false;
    spokenEl.disabled = false;

    var isStructure = lsState.view === "structure";
    // 2026-09-05 の調査メモ: isAudio / isCompare は現状どちらも常に false。
    // lsRenderWorkspace() は冒頭で lsUpdateWorkTabActive() を呼び、そこで
    // lsNormalizeViewForCurrentMode() が "audio" を "edit" に畳む。"compare" は
    // どの data-ls-view にも無い。以下の分岐は残置（削除は別途の整理で）。
    var isAudio = lsState.view === "audio";
    var isCompare = lsState.view === "compare";
    var isTheory = lsState.view === "theory";
    var isClaims = lsState.view === "claims";
    var isGraph = lsState.view === "graph";
    var splitEl = document.querySelector("#ls-workspace .ls-split");
    if (splitEl) splitEl.hidden = isStructure || isTheory || isClaims || isGraph;
    document.getElementById("ls-structure-panel").hidden = !isStructure;
    document.getElementById("ls-theory-panel").hidden = !isTheory;
    document.getElementById("ls-claims-panel").hidden = !isClaims;
    document.getElementById("ls-graph-panel").hidden = !isGraph;

    document.getElementById("ls-left-pane").hidden = isStructure || isAudio || isTheory || isClaims || isGraph;
    document.getElementById("ls-right-pane").hidden = isStructure || isTheory || isClaims || isGraph;
    // 再構成ループ (R層): つまづきトグルはコーストピック専用。チャンク編集ビューでは隠す。
    var stumbleTabsEl = document.getElementById("ls-stumble-tabs");
    if (stumbleTabsEl) stumbleTabsEl.hidden = true;

    document.getElementById("ls-evidence-tabs").querySelectorAll(".ls-mini-tab").forEach(function (b) {
      b.classList.toggle("active", b.getAttribute("data-ls-evidence") === lsState.evidenceView);
    });
    document.getElementById("ls-display-tabs").querySelectorAll(".ls-mini-tab").forEach(function (b) {
      b.classList.toggle("active", b.getAttribute("data-ls-display") === lsState.displayView);
    });

    if (isTheory) {
      document.getElementById("ls-display-tabs").hidden = true;
      spokenEl.hidden = true;
      displayEl.hidden = true;
      if (formulasEl) formulasEl.hidden = true;
      if (slidesEl) slidesEl.hidden = true;
      if (slideToolsRow) slideToolsRow.hidden = true;
      document.getElementById("ls-display-preview").hidden = true;
      lsRenderTheoryPanel(chunk);
    } else if (isClaims) {
      document.getElementById("ls-display-tabs").hidden = true;
      spokenEl.hidden = true;
      displayEl.hidden = true;
      if (formulasEl) formulasEl.hidden = true;
      if (slidesEl) slidesEl.hidden = true;
      if (slideToolsRow) slideToolsRow.hidden = true;
      document.getElementById("ls-display-preview").hidden = true;
      lsRenderClaimsPanel(chunk);
    } else if (isGraph) {
      document.getElementById("ls-display-tabs").hidden = true;
      spokenEl.hidden = true;
      displayEl.hidden = true;
      if (formulasEl) formulasEl.hidden = true;
      if (slidesEl) slidesEl.hidden = true;
      if (slideToolsRow) slideToolsRow.hidden = true;
      document.getElementById("ls-display-preview").hidden = true;
      var graphDocumentId = lsCurrentDocumentId();
      if (graphDocumentId && !lsState.graphByDocument[graphDocumentId] && !lsState.graphLoading) {
        lsLoadComponentGraph(graphDocumentId, false);
      }
      lsRenderGraphPanel(graphDocumentId);
    } else if (isAudio) {
      document.getElementById("ls-right-title").textContent = "読み上げテキスト";
      document.getElementById("ls-display-tabs").hidden = true;
      document.getElementById("ls-display-preview").hidden = true;
      displayEl.hidden = true;
      if (formulasEl) formulasEl.hidden = true;
      if (slidesEl) slidesEl.hidden = true;
      if (slideToolsRow) slideToolsRow.hidden = false;
      spokenEl.hidden = false;
      spokenEl.disabled = true;  // 読み上げ文は表示テキストに追随する（同期の切り替えは無い）
    } else {
      document.getElementById("ls-right-title").textContent = lsState.displayView === "formulas" ? "数式一覧" :
        lsState.displayView === "slides" ? "スライド" : "表示テキスト";
      document.getElementById("ls-display-tabs").hidden = false;
      spokenEl.hidden = true;
      displayEl.hidden = lsState.displayView !== "script";
      document.getElementById("ls-display-preview").hidden = lsState.displayView !== "preview";
      if (formulasEl) {
        formulasEl.hidden = lsState.displayView !== "formulas";
        if (lsState.displayView === "formulas") lsRenderFormulas(chunk.formulas || []);
      }
      if (slidesEl) {
        // 描画自体は末尾の lsUpdateSlideIndicatorsNow() が担う（分割問い合わせが
        // 非同期になったため、ここで二重にリクエストしない）。
        slidesEl.hidden = lsState.displayView !== "slides";
      }
      if (slideToolsRow) slideToolsRow.hidden = lsState.displayView !== "script";
      lsRenderDisplayPreview();
    }

    sourceEl.hidden = lsState.evidenceView !== "extract";
    document.getElementById("ls-pdf-view").hidden = lsState.evidenceView !== "pdf";
    if (!isStructure && !isAudio && !isTheory && !isClaims && !isGraph && lsState.evidenceView === "pdf") lsLoadPdfForChunk(chunk);
    if (isCompare) {
      lsState.displayView = "preview";
      document.getElementById("ls-display-tabs").querySelectorAll(".ls-mini-tab").forEach(function (b) {
        b.classList.toggle("active", b.getAttribute("data-ls-display") === "preview");
      });
      displayEl.hidden = true;
      document.getElementById("ls-display-preview").hidden = false;
      if (formulasEl) formulasEl.hidden = true;
      if (slidesEl) slidesEl.hidden = true;
      if (slideToolsRow) slideToolsRow.hidden = true;
    }
    if (isStructure) lsRenderStructure(chunk);
    lsApplyRightPaneVisibility();
    lsUpdateSlideIndicatorsNow();
    lsUpdateAssistantContext();
  }

  function lsUpdateAssistantContext() {
    var label = document.getElementById("ls-assistant-label");
    var promptEl = document.getElementById("ls-rewrite-prompt");
    var btn = document.getElementById("ls-rewrite-btn");
    if (!label || !promptEl || !btn) return;
    var copyBtn = document.getElementById("ls-rewrite-copy-btn");
    if (lsState.selectedScope && lsState.selectedScope.type === "course_topic") {
      label.textContent = "授業用ドラフトへの提案:";
      promptEl.placeholder = "例: 根拠リンクを踏まえて教材欄に数式を追加して";
      promptEl.disabled = false;
      btn.textContent = "AIで提案";
      btn.disabled = false;
      // IK-0950: 保存できない閲覧者（editor 共有）には、試した案を所有者に渡す［案をコピー］。
      if (copyBtn) copyBtn.hidden = lsCourseCanSave();
      lsUpdateAssistantOpenButton();
      return;
    }
    if (copyBtn) copyBtn.hidden = true;
    var view = lsState.view || "edit";
    var config = {
      compare: {
        label: "表示テキスト・数式への提案:",
        placeholder: "例: 原典と照合して、数式プレースホルダーと表示文を整えて",
        button: "表示・数式を提案",
      },
      edit: {
        label: "表示テキスト・数式への提案:",
        placeholder: "例: 前提知識の説明を1文追加し、数式をプレースホルダー化して",
        button: "表示・数式を書き換え",
      },
      structure: {
        label: "構造への提案:",
        placeholder: "例: このチャンクのDSL・変数・関係の見落としを指摘して",
        button: "構造を提案",
      },
      theory: {
        label: "論理要素への提案:",
        placeholder: "例: 成立条件、制約、禁止条件、依存概念を一般知識も使って補って",
        button: "論理要素を提案",
      },
      claims: {
        label: "主張への提案:",
        placeholder: "例: 原文に基づく主張、仮定、式、注意条件を見直して",
        button: "主張を提案",
      },
      graph: {
        label: "構造グラフへの提案:",
        placeholder: "例: 論理要素間の接続不足や未レビュー箇所を指摘して",
        button: "グラフを提案",
      },
      audio: {
        label: "読み上げ文言への提案:",
        placeholder: "例: 音声で自然に聞こえるように数式と専門語を読み下して",
        button: "読み上げ文を提案",
      },
    }[view] || {
      label: "AIへの指示:",
      placeholder: "改善指示を入力してください",
      button: "AIで提案",
    };
    label.textContent = config.label;
    promptEl.placeholder = config.placeholder;
    btn.textContent = config.button;
    btn.disabled = !lsState.courseId || !lsState.selectedChunkId;
    promptEl.disabled = btn.disabled;
    lsUpdateAssistantOpenButton();
  }

  function lsChunkTheoryState(chunkId) {
    var components = lsState.componentsByChunk[chunkId] || [];
    if (!components.length) return "";
    var warnings = components.filter(function (c) {
      return c.validation_warnings && c.validation_warnings.length;
    }).length;
    var reviewed = components.filter(function (c) { return c.status === "teacher_reviewed"; }).length;
    var blackbox = components.filter(function (c) {
      return c.blackbox_policy && c.blackbox_policy.default_level === "io_only";
    }).length;
    var label = warnings ? " 警告 " + warnings :
      reviewed ? " 承認済み " + components.length + " 論理要素" :
      blackbox ? " IOのみで利用可" :
      " レビュー待ち";
    return '<span class="ls-chunk-theory-state">' + escHtml(label) + '</span>';
  }

  function lsFindTheoryComponent(componentId) {
    var keys = Object.keys(lsState.componentsByChunk || {});
    for (var i = 0; i < keys.length; i++) {
      var list = lsState.componentsByChunk[keys[i]] || [];
      for (var j = 0; j < list.length; j++) {
        if (String(list[j].id) === String(componentId)) return list[j];
      }
    }
    keys = Object.keys(lsState.componentsBySection || {});
    for (i = 0; i < keys.length; i++) {
      list = lsState.componentsBySection[keys[i]] || [];
      for (j = 0; j < list.length; j++) {
        if (String(list[j].id) === String(componentId)) return list[j];
      }
    }
    return null;
  }

  function lsSetTheoryStatus(message, type) {
    var el = document.getElementById("ls-theory-status");
    if (!el) return;
    el.textContent = message || "";
    el.className = "ls-theory-status " + (type ? "upload-status-" + type : "");
  }

  function lsSetPanelStatus(id, message, type) {
    var el = document.getElementById(id);
    if (!el) return;
    el.textContent = message || "";
    el.className = "ls-theory-status " + (type ? "upload-status-" + type : "");
  }

  function lsClaimCardHtml(claim) {
    var scope = claim.source_scope || {};
    var source = (scope.page_start || (scope.pages && scope.pages[0])) ? "p." + (scope.page_start || scope.pages[0]) : (scope.chunk_id || "");
    var review = claim.review_status === "teacher_approved" ? "承認済み" : claim.review_status || "teacher_review_required";
    var concepts = (claim.concepts || []).map(function (concept) {
      var normalized = concept.normalized ? ' → ' + concept.normalized : "";
      return '<span class="ls-theory-ref">' + escHtml(concept.raw || concept.name || "") + normalized + ': ' + escHtml(concept.concept_type || "Concept") + '</span>';
    }).join(" ");
    var scopeText = [
      scope.level || "",
      scope.section_title || scope.section_id || "",
      source,
    ].filter(Boolean).join(" / ");
    return '' +
      '<div class="ls-theory-card" data-claim-id="' + escHtml(claim.claim_id) + '">' +
        '<div class="ls-theory-card-head">' +
          '<div><strong>' + escHtml(claim.claim_id || "claim") + '</strong><div class="ls-theory-type">type: ' + escHtml(claim.claim_type || "") + '</div></div>' +
          '<span class="ls-theory-badge">' + escHtml(review) + '</span>' +
        '</div>' +
        '<div class="ls-theory-summary">' + escHtml(claim.text || "") + '</div>' +
        (claim.normalized_text && claim.normalized_text !== claim.text ? '<div class="ls-theory-section"><b>normalized</b><div class="ls-theory-muted">' + escHtml(claim.normalized_text) + '</div></div>' : '') +
        '<div class="ls-theory-section"><b>concepts</b><div>' + (concepts || '<span class="ls-theory-source-warn">未抽出</span>') + '</div></div>' +
        (claim.equation && Object.keys(claim.equation).length ? '<div class="ls-theory-section"><b>equation</b><div class="ls-theory-muted">' + escHtml((claim.equation.label || claim.equation.equation_id || "") + " " + (claim.equation.latex || "")) + '</div></div>' : '') +
        '<div class="ls-theory-section"><b>support</b> ' + escHtml(claim.support_status || "source_backed") + '</div>' +
        '<div class="ls-theory-section"><b>source_scope</b> <span class="ls-theory-ref">' + escHtml(scopeText) + '</span></div>' +
        '<div class="ls-theory-section"><b>evidence</b><div class="ls-theory-muted">' + escHtml(claim.evidence_text || "") + '</div></div>' +
        '<div class="ls-theory-actions">' +
          '<button class="admin-action-btn ls-claim-deliberate-btn" type="button" data-ui-anchor="lecture-studio.component-deliberate" data-claim-id="' + escHtml(claim.claim_id) + '" data-document-id="' + escHtml(claim.document_id || "") + '">深く検討</button>' +
        '</div>' +
      '</div>';
  }

  function lsRenderClaimsPanel(chunk) {
    var container = document.getElementById("ls-claims-list");
    var btn = document.getElementById("ls-extract-claims-btn");
    if (!container) return;
    if (btn) btn.disabled = !chunk || lsState.claimsLoading;
    if (!chunk) {
      container.innerHTML = '<div class="ls-empty-state">チャンクを選択すると主張一覧が表示されます。</div>';
      return;
    }
    var claims = lsState.claimsByChunk[chunk.chunk_id] || [];
    var meta = lsState.claimMetaByChunk[chunk.chunk_id] || {};
    if (!claims.length) {
      var reason = meta.skip_reason || "";
      var role = meta.chunk_role || "";
      container.innerHTML = '<div class="ls-empty-state">' +
        (reason ? 'このチャンクは ' + escHtml(role || "metadata") + ' のため、主張抽出対象外です。' : '主張はまだありません。主張を抽出してください。') +
        '</div>';
      return;
    }
    container.innerHTML =
      '<div class="ls-theory-current">Chunk #' + escHtml(chunk.chunk_index || "") + ' / 主張ビュー</div>' +
      claims.map(lsClaimCardHtml).join("");
    // W層（要素検討ワークスペース, Phase 0）— theory_claim 要素の「深く検討」導線。
    container.querySelectorAll(".ls-claim-deliberate-btn").forEach(function (btn) {
      btn.addEventListener("click", function (e) {
        e.stopPropagation();
        var claimId = this.getAttribute("data-claim-id");
        var documentId = this.getAttribute("data-document-id");
        if (window.Deliberation) {
          window.Deliberation.openElement("theory_claim", claimId, {
            documentId: documentId,
            title: claimId,
          });
        }
      });
    });
  }

  function lsLoadClaimsForChunk(chunk) {
    var docId = chunk && (chunk.document_id || chunk.material_id);
    if (!chunk || !docId || !chunk.chunk_id) return;
    apiFetch("/admin/documents/" + encodeURIComponent(docId) + "/chunks/" + encodeURIComponent(chunk.chunk_id) + "/claims")
      .then(function (res) {
        if (!res.ok) throw new Error("Failed to load claims");
        return res.json();
      })
      .then(function (claims) {
        lsState.claimsByChunk[chunk.chunk_id] = claims || [];
        if (lsState.view === "claims") lsRenderWorkspace();
        lsRenderChunkList();
      })
      .catch(function () {});
  }

  function lsExtractClaims(chunk) {
    var docId = chunk && (chunk.document_id || chunk.material_id);
    if (!chunk || !docId) return;
    lsState.claimsLoading = true;
    lsSetPanelStatus("ls-claims-status", "抽出中...", "info");
    lsRenderClaimsPanel(chunk);
    apiFetch("/admin/documents/" + encodeURIComponent(docId) + "/chunks/" + encodeURIComponent(chunk.chunk_id) + "/claims/extract", {
      method: "POST",
      body: "{}",
    })
      .then(function (res) {
        if (!res.ok) {
          return res.json().then(function (body) {
            throw new Error(lsApiErrorMessage(body, "主張抽出に失敗しました"));
          }, function () {
            throw new Error("主張抽出に失敗しました");
          });
        }
        return res.json();
      })
      .then(function (data) {
        lsState.claimsByChunk[chunk.chunk_id] = data.claims || [];
        lsState.claimMetaByChunk[chunk.chunk_id] = { chunk_role: data.chunk_role || "", skip_reason: data.skip_reason || "" };
        lsSetPanelStatus("ls-claims-status", (data.claims && data.claims.length) ? "抽出しました" : "主張は見つかりませんでした", "success");
        lsRenderWorkspace();
        lsRenderChunkList();
      })
      .catch(function (err) {
        lsSetPanelStatus("ls-claims-status", err.message || "抽出に失敗しました", "error");
      })
      .finally(function () {
        lsState.claimsLoading = false;
        lsRenderClaimsPanel(lsGetSelectedChunk());
      });
  }

  function lsTheoryItemsHtml(items) {
    if (!items || !items.length) return '<div class="ls-theory-muted">未設定</div>';
    var html = '<ul class="ls-theory-items">';
    items.forEach(function (item) {
      var evidenceClaims = item.evidence_claims || [];
      var hasSource = evidenceClaims.length || (item.source_refs && item.source_refs.length);
      html += '<li>' + escHtml(item.name || item.label || item.condition || "") +
        (hasSource ? ' <span class="ls-theory-source-ok">根拠あり</span>' : ' <span class="ls-theory-source-warn">要根拠</span>') +
        (evidenceClaims.length ? '<div>' + evidenceClaims.map(function (id) { return '<span class="ls-theory-ref">' + escHtml(id) + '</span>'; }).join(" ") + '</div>' : '') +
        '</li>';
    });
    html += '</ul>';
    return html;
  }

  function lsTheorySourceHtml(component) {
    var refs = component.source_chunks || [];
    if (!refs.length) return '<div class="ls-theory-warning">このコンポーネントには出典チャンクがありません。</div>';
    return refs.map(function (ref) {
      var page = ref.page_start ? " / p." + ref.page_start : "";
      return '<span class="ls-theory-ref">chunk #' + escHtml(ref.chunk_id || "") + escHtml(page) + '</span>';
    }).join(" ");
  }

  function lsTheoryCanApprove(component) {
    if (!component || !component.name || !component.source_chunks || !component.source_chunks.length) return false;
    if (!component.inputs || !component.inputs.length || !component.outputs || !component.outputs.length) return false;
    var fields = ["inputs", "outputs", "preconditions", "constraints", "invalid_conditions"];
    for (var i = 0; i < fields.length; i++) {
      var items = component[fields[i]] || [];
      for (var j = 0; j < items.length; j++) {
        if (items[j].needs_source) return false;
        if ((!items[j].source_refs || !items[j].source_refs.length) && (!items[j].evidence_claims || !items[j].evidence_claims.length)) return false;
      }
    }
    return true;
  }

  function lsTheoryCardHtml(c) {
    var statusLabel = c.status === "teacher_reviewed" ? "承認済み" : c.status === "rejected" ? "却下" : c.status === "draft" ? "下書き" : "候補";
    var warning = c.validation_warnings && c.validation_warnings.length ? " ⚠" : "";
    var level = c.blackbox_policy && c.blackbox_policy.default_level ? c.blackbox_policy.default_level : "summary";
    var evidence = (c.evidence_claims || []).map(function (id) { return '<span class="ls-theory-ref">' + escHtml(id) + '</span>'; }).join(" ");
    var duplicates = (c.duplicate_candidates || []).map(function (d) {
      return '<li>' + escHtml(d.possible_duplicate_of || "") + ' <span class="ls-theory-badge">score ' + escHtml(String(d.score || "")) + '</span><div class="ls-theory-muted">' + escHtml((d.reasons || []).join(" / ")) + '</div></li>';
    }).join("");
    var flow = (c.internal_flow || []).map(function (f) {
      return '<li>' + escHtml((f.from || "") + " → " + (f.to || "")) + '</li>';
    }).join("");
    var approveDisabled = lsTheoryCanApprove(c) ? "" : " disabled";
    return '' +
      '<div class="ls-theory-card" data-component-id="' + escHtml(c.id) + '">' +
        '<div class="ls-theory-card-head">' +
          '<div><strong>' + escHtml(c.name || "無題の理論") + '</strong><div class="ls-theory-type">type: ' + escHtml(c.component_type || "theory") + ' / origin: ' + escHtml(c.origin || "paper") + '</div></div>' +
          '<span class="ls-theory-badge">' + escHtml(statusLabel) + warning + '</span>' +
        '</div>' +
        '<div class="ls-theory-summary">' + escHtml(c.summary || "") + '</div>' +
        '<div class="ls-theory-section"><b>maturity</b> ' + escHtml(c.maturity_level || "") + ' / ' + escHtml(c.maturity_source || "") + '</div>' +
        '<div class="ls-theory-section"><b>review</b> ' + escHtml(c.review_status || "") + '</div>' +
        '<div class="ls-theory-section"><b>入力</b>' + lsTheoryItemsHtml(c.inputs) + '</div>' +
        '<div class="ls-theory-section"><b>出力</b>' + lsTheoryItemsHtml(c.outputs) + '</div>' +
        '<div class="ls-theory-section"><b>成立条件</b>' + lsTheoryItemsHtml(c.preconditions) + '</div>' +
        '<div class="ls-theory-section"><b>注意条件</b>' + lsTheoryItemsHtml(c.cautions || c.invalid_conditions) + '</div>' +
        '<div class="ls-theory-section"><b>internal_flow</b>' + (flow ? '<ul class="ls-theory-items">' + flow + '</ul>' : '<div class="ls-theory-muted">未設定</div>') + '</div>' +
        '<div class="ls-theory-section"><b>evidence_claims</b><div>' + (evidence || '<span class="ls-theory-source-warn">未設定</span>') + '</div></div>' +
        '<div class="ls-theory-section"><b>duplicate candidates</b>' + (duplicates ? '<ul class="ls-theory-items">' + duplicates + '</ul>' : '<div class="ls-theory-muted">候補なし</div>') + '</div>' +
        '<div class="ls-theory-section"><b>出典</b><div>' + lsTheorySourceHtml(c) + '</div></div>' +
        '<div class="ls-theory-section"><b>表示</b> ' + escHtml(level) + '</div>' +
        '<div class="ls-theory-actions">' +
          '<button class="admin-action-btn" data-theory-action="open" data-ui-anchor="lecture-studio.component-open">開く</button>' +
          '<button class="admin-action-btn" data-theory-action="insert" data-ui-anchor="lecture-studio.component-insert">原稿に挿入</button>' +
          '<button class="admin-action-btn" data-theory-action="approve" data-ui-anchor="lecture-studio.component-approve"' + approveDisabled + '>承認</button>' +
          '<button class="admin-action-btn" data-theory-action="reject" data-ui-anchor="lecture-studio.component-reject">却下</button>' +
          '<button class="admin-action-btn" data-theory-action="endorse" data-ui-anchor="lecture-studio.component-endorse">説明・承認の共有</button>' +
          '<button class="admin-action-btn" data-theory-action="deliberate" data-ui-anchor="lecture-studio.component-deliberate">深く検討</button>' +
        '</div>' +
      '</div>';
  }

  // W層（要素検討ワークスペース, Phase 0）— theory_component 要素の「深く検討」導線で
  // 使う document_id の解決。TheoryComponentOut.source_scope.document_id
  // （backend/api/schemas.py の TheorySourceScope）は chunk 由来・section 由来・
  // 「選択中コンポーネント」経路のいずれでも共通して埋まっているフィールドなので、
  // 呼び出し元の表示スコープ（チャンク/セクション/単体）に依存せずここから直接読む。
  function lsTheoryElementDocumentId(component) {
    var scope = (component && component.source_scope) || {};
    return scope.document_id || "";
  }

  function lsRenderTheoryPanel(chunk) {
    var container = document.getElementById("ls-theory-components");
    var extractBtn = document.getElementById("ls-extract-theory-btn");
    if (!container) return;
    if (extractBtn) extractBtn.disabled = !chunk || lsState.theoryLoading;
    if (lsState.selectedScope && lsState.selectedScope.type === "section") {
      var sectionComponents = lsState.componentsBySection[lsState.selectedScope.sectionId] || [];
      if (extractBtn) extractBtn.textContent = "節の論理要素を抽出";
      if (!sectionComponents.length) {
        container.innerHTML = '<div class="ls-empty-state">Section ' + escHtml(lsState.selectedScope.sectionId) + '<br><br>論理要素候補はまだありません。</div>';
        return;
      }
      container.innerHTML =
        '<div class="ls-theory-current">セクション論理要素ビュー: ' + escHtml(lsState.selectedScope.sectionId) + '</div>' +
        sectionComponents.map(lsTheoryCardHtml).join("");
      container.querySelectorAll("[data-theory-action]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          var card = this.closest(".ls-theory-card");
          var component = lsFindTheoryComponent(card.getAttribute("data-component-id"));
          var action = this.getAttribute("data-theory-action");
          if (!component) return;
          if (action === "open") lsOpenTheoryDetail(component);
          if (action === "insert") lsInsertTheoryChip(component);
          if (action === "approve") lsSaveTheoryComponent(component, { status: "teacher_reviewed" });
          if (action === "reject") lsRejectTheoryComponent(component);
          if (action === "endorse") lsOpenEndorsementModal(component);
          if (action === "deliberate") {
            if (window.Deliberation) {
              window.Deliberation.openElement("theory_component", component.id, {
                documentId: lsTheoryElementDocumentId(component),
                title: component.name || "",
              });
            }
          }
        });
      });
      return;
    }
    if (extractBtn) extractBtn.textContent = "論理要素候補を抽出";
    if (!chunk) {
      container.innerHTML = '<div class="ls-empty-state">チャンクを選択すると、論理要素候補が表示されます。</div>';
      return;
    }
    var components = lsState.componentsByChunk[chunk.chunk_id] || [];
    if (!components.length) {
      container.innerHTML =
        '<div class="ls-empty-state">選択中チャンク: #' + escHtml(chunk.chunk_index || "") +
        (chunk.page_start ? " / PDF p." + escHtml(chunk.page_start) : "") + '<br><br>' +
        'このチャンクには論理要素がまだありません。<br>' +
        '「論理要素候補を抽出」を押してください。</div>';
      return;
    }
    container.innerHTML =
      '<div class="ls-theory-current">選択中チャンク: #' + escHtml(chunk.chunk_index || "") +
      (chunk.page_start ? " / PDF p." + escHtml(chunk.page_start) : "") + '</div>' +
      components.map(lsTheoryCardHtml).join("");
    container.querySelectorAll("[data-theory-action]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var card = this.closest(".ls-theory-card");
        var component = lsFindTheoryComponent(card.getAttribute("data-component-id"));
        var action = this.getAttribute("data-theory-action");
        if (!component) return;
        if (action === "open") lsOpenTheoryDetail(component);
        if (action === "insert") lsInsertTheoryChip(component);
        if (action === "approve") lsSaveTheoryComponent(component, { status: "teacher_reviewed" });
        if (action === "reject") lsRejectTheoryComponent(component);
        if (action === "endorse") lsOpenEndorsementModal(component);
        if (action === "deliberate") {
          if (window.Deliberation) {
            window.Deliberation.openElement("theory_component", component.id, {
              documentId: lsTheoryElementDocumentId(component),
              title: component.name || "",
            });
          }
        }
      });
    });
  }

  function lsLoadTheoryComponentsForChunk(chunkId) {
    if (!lsState.courseId || !chunkId) return;
    apiFetch("/admin/courses/" + lsState.courseId + "/theory-components?chunk_id=" + encodeURIComponent(chunkId))
      .then(function (res) {
        if (!res.ok) throw new Error("Failed to load theory components");
        return res.json();
      })
      .then(function (components) {
        lsState.componentsByChunk[chunkId] = components || [];
        if (lsState.view === "theory") lsRenderWorkspace();
        lsRenderChunkList();
      })
      .catch(function () {});
  }

  function lsLoadSectionComponents(documentId, sectionId) {
    if (!documentId || !sectionId) return;
    apiFetch("/admin/documents/" + encodeURIComponent(documentId) + "/sections/" + encodeURIComponent(sectionId) + "/components")
      .then(function (res) {
        if (!res.ok) throw new Error("Failed to load section components");
        return res.json();
      })
      .then(function (components) {
        lsState.componentsBySection[sectionId] = components || [];
        (components || []).forEach(function (component) {
          lsUpdateTheoryInState(component);
        });
        if (lsState.view === "theory") lsRenderWorkspace();
        lsRenderChunkList();
      })
      .catch(function () {});
  }

  function lsAssembleSectionComponents(documentId, sectionId) {
    if (!documentId || !sectionId) return;
    lsState.theoryLoading = true;
    lsSetTheoryStatus("組み立て中...", "info");
    lsRenderTheoryPanel(lsGetSelectedChunk());
    apiFetch("/admin/documents/" + encodeURIComponent(documentId) + "/sections/" + encodeURIComponent(sectionId) + "/components/assemble", {
      method: "POST",
      body: JSON.stringify({ force: true }),
    })
      .then(function (res) {
        if (!res.ok) {
          return res.json().then(function (body) {
            throw new Error(lsApiErrorMessage(body, "節の論理要素抽出に失敗しました"));
          }, function () {
            throw new Error("節の論理要素抽出に失敗しました");
          });
        }
        return res.json();
      })
      .then(function (data) {
        lsState.componentsBySection[sectionId] = data.components || [];
        (data.components || []).forEach(function (component) {
          lsUpdateTheoryInState(component);
        });
        lsSetTheoryStatus((data.components && data.components.length) ? "組み立てました" : "候補は見つかりませんでした", "success");
        lsRenderWorkspace();
        lsRenderChunkList();
      })
      .catch(function (err) {
        lsSetTheoryStatus(err.message || "組み立てに失敗しました", "error");
      })
      .finally(function () {
        lsState.theoryLoading = false;
        lsRenderTheoryPanel(lsGetSelectedChunk());
      });
  }

  function lsRenderGraphPanel(documentId) {
    var container = document.getElementById("ls-component-graph");
    if (!container) return;
    lsActiveComponentGraphDocumentId = documentId || "";
    lsGraphSelectedNodeId = "";
    if (!documentId) {
      container.innerHTML = '<div class="ls-empty-state">論文を選択すると論理グラフが表示されます。</div>';
      return;
    }
    var graph = lsState.graphByDocument[documentId];
    if (!graph) {
      container.innerHTML = '<div class="ls-empty-state">グラフを読み込み中、または未作成です。</div>';
      return;
    }
    var nodes = graph.nodes || [];
    var edges = graph.edges || [];
    var validations = graph.validation_results || [];
    if (!nodes.length) {
      container.innerHTML = '<div class="ls-empty-state">論理要素がまだありません。節ビューで論理要素を抽出してください。</div>';
      return;
    }

    var view = lsGraphForCurrentLayer(graph);
    var readingPath = lsGraphComputeReadingPath(view);
    var html =
      lsGraphNarrativeSummaryHtml(graph) +
      lsGraphReadingPathBannerHtml(view, readingPath) +
      '<div class="ls-component-graph-shell">' +
        '<div class="ls-component-graph-main">' +
          lsGraphLayerToolbarHtml(nodes) +
          lsGraphReadingPathToggleHtml(readingPath.length) +
          // D層 (D3-4): 反実仮想モードのトグル（可逆・非破壊。doubt-atlas.js が本体）
          (window.DoubtAtlas ? window.DoubtAtlas.counterfactualToolbarHtml() : "") +
          '<div id="ls-component-network" class="ls-component-network" tabindex="0"></div>' +
          '<div class="ls-component-legend">' +
            '<div class="ls-component-legend-title">論理コンポーネント</div>' +
            '<div><span class="ls-legend-swatch ls-legend-assumption"></span>前提・定義</div>' +
            '<div><span class="ls-legend-swatch ls-legend-method"></span>手法・構成</div>' +
            '<div><span class="ls-legend-swatch ls-legend-relation"></span>推論・関係</div>' +
            '<div><span class="ls-legend-swatch ls-legend-diagnostic"></span>検証・制約</div>' +
            '<div><span class="ls-legend-swatch ls-legend-conclusion"></span>結論・出力</div>' +
            '<div><span class="ls-legend-swatch ls-legend-uncertainty"></span>注意・不確実性</div>' +
            '<div><span class="ls-legend-anchor">★</span>主張の到達点（アンカー）</div>' +
            '<div><span class="ls-legend-line ls-legend-line-negative"></span>負の関係（抑制・否定）</div>' +
            '<div><span class="ls-legend-line ls-legend-line-positive"></span>正・非極性の関係</div>' +
            (readingPath.length ? '<div><span class="ls-legend-path-num">①</span>推奨経路（順序）</div>' : '') +
          '</div>' +
          '<button id="ls-component-graph-fit" class="ls-component-graph-fit" type="button" title="全体を表示">⤢</button>' +
        '</div>' +
        '<aside id="ls-component-graph-detail" class="ls-component-graph-detail">' +
          lsGraphEmptyDetailHtml(view.nodes.length, view.edges.length) +
        '</aside>' +
      '</div>' +
      lsGraphValidationHtml(validations);
    container.innerHTML = html;

    lsBindGraphLayerToolbar(documentId);
    lsBindGraphReadingPathToggle(documentId);
    if (window.DoubtAtlas) {
      // courseId を渡す — 「観測を仮に倒す」は course 単位の observation-targets API を叩く
      // （未渡しだと URL が /courses//observation-targets になり常に失敗する。2026-09-05 是正）。
      window.DoubtAtlas.bindCounterfactualToolbar(container, { documentId: documentId, courseId: lsState.courseId || "" });
    }

    if (!window.vis || !window.vis.Network) {
      lsRenderGraphFallback(container, view);
      return;
    }

    lsInitComponentGraphNetwork(view, lsState.graphReadingPath ? readingPath : []);
  }

  // Issue #360: NarrativeAnnotator の graph_summary をグラフ上部に表示する。
  // 注釈は LLM 提案 (provisional) なのでラベルで明示する。
  function lsGraphNarrativeSummaryHtml(graph) {
    var narrative = (graph && graph.narrative) || {};
    var summary = String(narrative.graph_summary || "").trim();
    if (!summary) return "";
    return '<div class="ls-graph-narrative-summary">' +
      '<div class="ls-graph-narrative-title">この論文のグラフの読み方' +
      '<span class="ls-graph-narrative-badge">AI提案</span></div>' +
      '<p>' + escHtml(summary) + '</p>' +
    '</div>';
  }

  // Issue #306: グラフは main（上位理論構成）と equation_detail（式単位）の
  // 2層を持つ。デフォルトは main を優先表示し、トグルで詳細層を展開できる。
  function lsGraphLayerOptions(nodes) {
    var counts = { main: 0, equation_detail: 0, debug: 0, other: 0 };
    (nodes || []).forEach(function (node) {
      var layer = String((node && node.graph_layer) || "main").toLowerCase();
      if (counts[layer] === undefined) counts.other += 1;
      else counts[layer] += 1;
    });
    // Only a layered graph (with equation_detail / debug nodes) needs a toggle.
    if (!counts.equation_detail && !counts.debug && !counts.other) return [];
    var options = [{ value: "main", label: "主グラフ", count: counts.main }];
    if (counts.equation_detail) {
      options.push({ value: "equation_detail", label: "式の詳細", count: counts.equation_detail });
    }
    options.push({
      value: "all",
      label: "すべて（デバッグ）",
      count: counts.main + counts.equation_detail + counts.debug + counts.other,
    });
    return options;
  }

  function lsGraphLayerToolbarHtml(nodes) {
    var options = lsGraphLayerOptions(nodes);
    if (options.length <= 1) return "";
    var current = lsState.graphLayerFilter || "main";
    var buttons = options.map(function (opt) {
      var active = opt.value === current ? " is-active" : "";
      return '<button type="button" class="ls-graph-layer-btn' + active + '" data-graph-layer="' +
        escHtml(opt.value) + '">' + escHtml(opt.label) +
        ' <span class="ls-graph-layer-count">' + escHtml(String(opt.count)) + '</span></button>';
    }).join("");
    return '<div class="ls-graph-layer-toolbar" role="group" aria-label="グラフ層の切り替え">' +
      buttons + '</div>';
  }

  function lsBindGraphLayerToolbar(documentId) {
    var buttons = document.querySelectorAll(".ls-graph-layer-btn");
    Array.prototype.forEach.call(buttons, function (btn) {
      btn.addEventListener("click", function () {
        var layer = btn.getAttribute("data-graph-layer") || "main";
        if (layer === lsState.graphLayerFilter) return;
        lsState.graphLayerFilter = layer;
        lsRenderGraphPanel(documentId);
      });
    });
  }

  // Return a graph filtered to the currently selected layer. Edges are kept
  // only when both endpoints remain visible.
  function lsGraphForCurrentLayer(graph) {
    return lsGraphFilterByLayer(graph, lsState.graphLayerFilter || "main");
  }

  // 純粋な層フィルタ（graph_dialogue_review_design.md §6 / GR8: グラフレビュー画面と
  // 共有するため lsState 非依存に分離。window.LectureStudio.graphView から公開）。
  function lsGraphFilterByLayer(graph, filter) {
    filter = filter || "main";
    var nodes = graph.nodes || [];
    var edges = graph.edges || [];
    if (filter === "all") return graph;
    var visible = nodes.filter(function (node) {
      var layer = String((node && node.graph_layer) || "main").toLowerCase();
      if (filter === "main") return layer === "main";
      // equation_detail view shows the detailed trace plus its debug steps.
      return layer === "equation_detail" || layer === "debug";
    });
    // Never show an empty canvas: fall back to all nodes if the filter is empty.
    if (!visible.length) visible = nodes;
    var visibleIds = {};
    visible.forEach(function (node) { visibleIds[lsGraphNodeId(node)] = true; });
    var visibleEdges = edges.filter(function (edge) {
      var source = edge.source_component_id || edge.source || edge.from;
      var target = edge.target_component_id || edge.target || edge.to;
      if (!(visibleIds[source] && visibleIds[target])) return false;
      // 辺自身の層（2026-09-19 再現性レビュー E-8 で辺に graph_layer が付いた）。層を
      // 持つ辺はその層で判定し、持たない旧グラフの辺は端点の可視性だけで判定する。
      var edgeLayer = String((edge && edge.graph_layer) || "").toLowerCase();
      if (!edgeLayer) return true;
      if (filter === "main") return edgeLayer === "main";
      return edgeLayer === "equation_detail" || edgeLayer === "debug";
    });
    return Object.assign({}, graph, { nodes: visible, edges: visibleEdges });
  }

  // Issue #452: recommended reading path on the main graph. Domain-agnostic — nodes
  // are ordered by theory stage (the support-structure-derived canonical order in
  // LS_MAIN_STAGE_LABELS), the destination is the thesis anchor (node flag), and
  // only nodes on a reachable root→anchor route are kept. No node IDs hardcoded.
  function lsCircledNumber(n) {
    if (n >= 1 && n <= 20) return String.fromCharCode(0x2460 + (n - 1));
    return "(" + n + ")";
  }

  function lsGraphStageIndex(node) {
    return LS_MAIN_STAGE_LABELS.indexOf(lsGraphMainStageLabel(node));
  }

  function lsGraphComputeReadingPath(view) {
    var nodes = (view && view.nodes) || [];
    var edges = (view && view.edges) || [];
    var main = nodes.filter(function (n) {
      return String((n && n.graph_layer) || "main").toLowerCase() === "main";
    });
    if (!main.length) main = nodes.slice();
    if (main.length < 2) return [];
    var idOf = function (n) { return lsGraphNodeId(n); };
    var ordered = main.slice().sort(function (a, b) {
      var ia = lsGraphStageIndex(a), ib = lsGraphStageIndex(b);
      var ra = ia < 0 ? 999 : ia, rb = ib < 0 ? 999 : ib;
      if (ra !== rb) return ra - rb;
      return (Number(a.display_order || 0)) - (Number(b.display_order || 0));
    });
    var mainIds = {};
    main.forEach(function (n) { mainIds[idOf(n)] = true; });
    var adj = {}, radj = {};
    edges.forEach(function (e) {
      var s = e.source_component_id || e.source || e.from;
      var t = e.target_component_id || e.target || e.to;
      if (!mainIds[s] || !mainIds[t] || s === t) return;
      (adj[s] = adj[s] || []).push(t);
      (radj[t] = radj[t] || []).push(s);
    });
    // anchor: prefer the flagged thesis anchor (issue #449); else latest stage.
    var anchorNode = null;
    for (var i = ordered.length - 1; i >= 0; i--) {
      if (ordered[i].is_thesis_anchor) { anchorNode = ordered[i]; break; }
    }
    if (!anchorNode) anchorNode = ordered[ordered.length - 1];
    var anchorId = idOf(anchorNode);
    function reach(startId, g) {
      var seen = {}, stack = [startId]; seen[startId] = true;
      while (stack.length) {
        var cur = stack.pop();
        (g[cur] || []).forEach(function (nx) { if (!seen[nx]) { seen[nx] = true; stack.push(nx); } });
      }
      return seen;
    }
    var canReachAnchor = reach(anchorId, radj); // nodes with a forward route to anchor
    var rootId = null;
    for (var j = 0; j < ordered.length; j++) {
      var oid = idOf(ordered[j]);
      if (canReachAnchor[oid]) { rootId = oid; break; }
    }
    if (!rootId) return [];
    var reachableFromRoot = reach(rootId, adj);
    var pathSet = {};
    Object.keys(reachableFromRoot).forEach(function (id) {
      if (canReachAnchor[id]) pathSet[id] = true;
    });
    pathSet[anchorId] = true;
    var path = [];
    ordered.forEach(function (n) { var id = idOf(n); if (pathSet[id]) path.push(id); });
    if (path.indexOf(anchorId) < 0) path.push(anchorId);
    return path.length >= 2 ? path : [];
  }

  function lsGraphReadingPathToggleHtml(hasPath) {
    if (!hasPath) return "";
    var active = lsState.graphReadingPath ? " is-active" : "";
    return '<button type="button" id="ls-graph-path-btn" class="ls-graph-layer-btn ls-graph-path-btn' + active +
      '" aria-pressed="' + (lsState.graphReadingPath ? "true" : "false") + '">推奨経路</button>';
  }

  function lsGraphReadingPathBannerHtml(view, path) {
    if (!lsState.graphReadingPath || !path.length) return "";
    var byId = {};
    (view.nodes || []).forEach(function (n) { byId[lsGraphNodeId(n)] = n; });
    var items = path.map(function (id, i) {
      var n = byId[id];
      var label = n ? (lsGraphSemanticLabel(n) || id).replace(/\n/g, " ") : id;
      return '<li><span class="ls-graph-path-num">' + escHtml(lsCircledNumber(i + 1)) + '</span> ' + escHtml(label) + '</li>';
    }).join("");
    return '<div class="ls-graph-reading-path">' +
      '<div class="ls-graph-reading-path-title">推奨読解経路（前提 → 主張アンカー）' +
      '<span class="ls-graph-narrative-badge">AI提案</span></div>' +
      '<ol class="ls-graph-reading-path-list">' + items + '</ol></div>';
  }

  function lsBindGraphReadingPathToggle(documentId) {
    var btn = document.getElementById("ls-graph-path-btn");
    if (!btn) return;
    btn.addEventListener("click", function () {
      lsState.graphReadingPath = !lsState.graphReadingPath;
      lsRenderGraphPanel(documentId);
    });
  }

  function lsGraphEmptyDetailHtml(nodeCount, edgeCount) {
    return '<div class="ls-graph-detail-empty">' +
      '<div class="ls-graph-detail-icon">⌖</div>' +
      '<p>ノードを選択すると、論理ステップの詳細が表示されます。</p>' +
      '<div class="ls-graph-detail-counts">' +
        '<span>' + escHtml(String(nodeCount)) + ' nodes</span>' +
        '<span>' + escHtml(String(edgeCount)) + ' edges</span>' +
      '</div>' +
    '</div>';
  }

  function lsGraphValidationHtml(validations) {
    var html = '<div class="ls-theory-section ls-graph-validation"><b>検証結果</b>';
    if (!validations || !validations.length) {
      html += '<div class="ls-theory-source-ok">警告はありません</div>';
    } else {
      html += '<ul class="ls-theory-items">';
      validations.forEach(function (v) {
        html += '<li><span class="ls-theory-source-warn">' + escHtml(v.severity || "warning") + '</span> ' + escHtml(v.message || "") + '</li>';
      });
      html += '</ul>';
    }
    return html + '</div>';
  }

  // Issue #450: keep the live network + graph so detail-panel reference links can
  // navigate (select + focus) to neighbouring / referenced nodes.
  var lsActiveComponentNetwork = null;
  var lsActiveComponentGraph = null;
  // 表示中グラフのドキュメント（詳細ペインのサーバ文脈問い合わせに使う）。
  var lsActiveComponentGraphDocumentId = "";

  // 現在のグラフ内でノードを選択・フォーカスする。グラフ内に無ければ false を返し、
  // 呼び出し側（lsGraphCenterOnItem）が別の中心移動手段へ委ねる。
  function lsGraphNavigateToNode(nodeId) {
    var graph = lsActiveComponentGraph;
    if (!graph || !nodeId) return false;
    var target = null;
    (graph.nodes || []).some(function (n) {
      if (lsGraphNodeId(n) === nodeId) { target = n; return true; }
      return false;
    });
    if (!target) return false;
    if (lsActiveComponentNetwork) {
      try {
        lsActiveComponentNetwork.selectNodes([nodeId]);
        lsActiveComponentNetwork.focus(nodeId, { scale: 1.05, animation: { duration: 350, easingFunction: "easeInOutQuad" } });
      } catch (e) { /* node may be filtered out of the current layer */ }
    }
    lsRenderGraphNodeDetail(target, graph);
    return true;
  }

  // vis-network のノード/エッジ仕様とオプションの正本（graph_dialogue_review_design.md
  // §6 / GR8）。スタジオのグラフパネルとグラフレビュー画面（admin-graph-review.js）の
  // 両方がここを通る — 描画スタイルを二重実装しない。
  function lsGraphVisNodeSpec(node, index, layoutPositions, pathOrder) {
    pathOrder = pathOrder || {};
    var id = lsGraphNodeId(node) || ("node-" + index);
    var group = lsGraphNodeGroup(node);
    var pos = (layoutPositions || {})[id] || { x: 0, y: index * 160 };
    var backing = String((node && node.source_backing_status) || "").toLowerCase();
    var visNode = {
      id: id,
      label: lsGraphNodeDisplayLabel(node, id),
      x: pos.x,
      y: pos.y,
      group: group,
      title: lsGraphNodeTooltip(node),
    };
    if (lsGraphNodeDashed(node, group) || backing === "review_required") {
      visNode.shapeProperties = { borderDashes: [6, 5] };
    }
    if (backing === "partially_source_backed") {
      visNode.borderWidth = 1;
    }
    if (lsGraphNodeFaded(node, backing)) {
      visNode.opacity = 0.55;
    }
    // Issue #449: thesis-anchor nodes (the goal of the argument) must always be
    // visually distinguishable. Emphasis comes from the node's own
    // is_thesis_anchor flag — never from ID string matching — so it works
    // regardless of any prefix mismatch between artifacts (#443 is separate).
    if (node && node.is_thesis_anchor) {
      visNode.label = "★ " + visNode.label;
      visNode.borderWidth = 4;
      visNode.borderWidthSelected = 5;
      visNode.font = { multi: true, color: "#b45309" };
      visNode.shadow = { enabled: true, color: "rgba(245, 158, 11, 0.45)", size: 16, x: 0, y: 0 };
    }
    // Issue #452: number path nodes in reading order and emphasise their border.
    if (pathOrder[id]) {
      visNode.label = lsCircledNumber(pathOrder[id]) + " " + visNode.label;
      if (!(node && node.is_thesis_anchor)) {
        visNode.borderWidth = Math.max(visNode.borderWidth || 2, 3);
      }
    }
    return visNode;
  }

  function lsGraphVisEdgeSpec(edge, index, pathOrder) {
    pathOrder = pathOrder || {};
    var from = edge.source_component_id || edge.source || edge.from;
    var to = edge.target_component_id || edge.target || edge.to;
    var relation = edge.relation || edge.edge_type || edge.type || "RELATED_TO";
    var visEdge = {
      id: edge.edge_id || ("edge-" + index),
      from: from,
      to: to,
      label: lsGraphEdgeLabel(relation),
      arrows: "to",
      dashes: lsGraphEdgeDashed(edge),
      width: Math.max(1, Math.min(4, Number(edge.confidence || 0.7) * 4)),
      color: { color: lsGraphEdgeColor(edge) },
    };
    // Issue #452: highlight forward edges that lie on the recommended path.
    if (pathOrder[from] && pathOrder[to] && pathOrder[to] > pathOrder[from]) {
      visEdge.color = { color: "#4f46e5", highlight: "#4338ca" };
      visEdge.width = 4;
      visEdge.dashes = false;
    }
    return visEdge;
  }

  function lsGraphNetworkOptions() {
    return {
      layout: {
        hierarchical: false,
      },
      physics: false,
      nodes: {
        shape: "box",
        margin: { top: 11, right: 14, bottom: 11, left: 14 },
        borderWidth: 2,
        borderWidthSelected: 3,
        font: { size: 13, face: "-apple-system, BlinkMacSystemFont, Segoe UI, sans-serif", multi: true },
        shadow: { enabled: true, color: "rgba(15, 23, 42, 0.08)", size: 10, x: 0, y: 4 },
      },
      edges: {
        font: { size: 12, align: "middle", color: "#64748b", strokeWidth: 5, strokeColor: "#ffffff" },
        smooth: { type: "cubicBezier", forceDirection: "vertical", roundness: 0.42 },
      },
      groups: {
        assumption: { color: { background: "#f0fdf4", border: "#22c55e", highlight: { background: "#dcfce7", border: "#16a34a" } } },
        method: { color: { background: "#eff6ff", border: "#3b82f6", highlight: { background: "#dbeafe", border: "#2563eb" } } },
        relation: { color: { background: "#faf5ff", border: "#a855f7", highlight: { background: "#f3e8ff", border: "#9333ea" } } },
        diagnostic: { color: { background: "#f7fee7", border: "#84cc16", highlight: { background: "#ecfccb", border: "#65a30d" } } },
        conclusion: { color: { background: "#fef2f2", border: "#ef4444", highlight: { background: "#fee2e2", border: "#dc2626" } } },
        uncertainty: { color: { background: "#fff7ed", border: "#f97316", highlight: { background: "#ffedd5", border: "#ea580c" } }, shape: "ellipse" },
      },
      interaction: { hover: true, tooltipDelay: 180 },
    };
  }

  function lsInitComponentGraphNetwork(graph, readingPath) {
    var networkEl = document.getElementById("ls-component-network");
    if (!networkEl) return;
    lsActiveComponentGraph = graph;
    // Issue #452: ordered reading-path overlay (id -> 1-based step).
    var pathOrder = {};
    (readingPath || []).forEach(function (id, i) { pathOrder[id] = i + 1; });

    var nodes = graph.nodes || [];
    var edges = graph.edges || [];
    var graphEdges = lsGraphDisplayEdges(edges);
    var layoutPositions = lsGraphLayoutPositions(nodes, graphEdges);
    var nodeById = {};
    nodes.forEach(function (node) {
      var id = lsGraphNodeId(node);
      if (id) nodeById[id] = node;
    });
    // Issue #450: map vis edge id -> edge so edge selection can render its detail.
    var edgeById = {};
    graphEdges.forEach(function (edge, index) {
      edgeById[edge.edge_id || ("edge-" + index)] = edge;
    });

    var visNodes = new window.vis.DataSet(nodes.map(function (node, index) {
      return lsGraphVisNodeSpec(node, index, layoutPositions, pathOrder);
    }));

    var visEdges = new window.vis.DataSet(graphEdges.map(function (edge, index) {
      return lsGraphVisEdgeSpec(edge, index, pathOrder);
    }).filter(function (edge) {
      return edge.from && edge.to;
    }));

    var network = new window.vis.Network(networkEl, { nodes: visNodes, edges: visEdges }, lsGraphNetworkOptions());
    lsActiveComponentNetwork = network;

    var fitBtn = document.getElementById("ls-component-graph-fit");
    if (fitBtn) {
      fitBtn.addEventListener("click", function () {
        network.fit({ animation: { duration: 450, easingFunction: "easeInOutQuad" } });
      });
    }
    network.once("afterDrawing", function () {
      network.fit({ animation: false });
    });
    // Issue #450: a single click handler renders the detail panel for ANY selected
    // element — node (priority) or edge — and resets on background click.
    network.on("click", function (params) {
      var detail = document.getElementById("ls-component-graph-detail");
      // D層 (D3-4): 反実仮想モード中はノードタップを「仮に偽」トグルとして扱う
      if (params.nodes && params.nodes.length &&
          window.DoubtAtlas && window.DoubtAtlas.isCounterfactualActive()) {
        window.DoubtAtlas.toggleCounterfactualNode(params.nodes[0], visNodes);
        return;
      }
      if (params.nodes && params.nodes.length) {
        var node = nodeById[params.nodes[0]];
        if (node) { lsRenderGraphNodeDetail(node, graph); return; }
      }
      if (params.edges && params.edges.length) {
        var edge = edgeById[params.edges[0]];
        if (edge) { lsRenderGraphEdgeDetail(edge, graph); return; }
      }
      lsGraphSelectedNodeId = "";
      if (detail) detail.innerHTML = lsGraphEmptyDetailHtml(nodes.length, edges.length);
    });
  }

  // Issue #448: map an internal component_type/node_type to the user-facing role
  // name shown in the legend. Implementation-derived type names (e.g. *Node) must
  // never reach the UI; only these role names do. Domain-agnostic — derived from
  // the node's group (keyword-based), not from paper-specific vocabulary.
  var LS_GRAPH_ROLE_LABELS = {
    assumption: "前提・定義",
    method: "手法・構成",
    relation: "推論・関係",
    diagnostic: "検証・制約",
    conclusion: "結論・出力",
    uncertainty: "注意・不確実性",
  };

  function lsGraphRoleLabel(node) {
    return LS_GRAPH_ROLE_LABELS[lsGraphNodeGroup(node)] || LS_GRAPH_ROLE_LABELS.relation;
  }

  // Issue #450: common reference resolution. Resolve an id against the actual
  // sets present in the view — graph nodes (always), and claims/equations
  // (best-effort, from loaded chunk state). Unresolvable references are reported
  // explicitly, never silently dropped.
  function lsGraphBuildResolver(graph) {
    var nodeMap = {};
    ((graph && graph.nodes) || []).forEach(function (n) {
      var id = lsGraphNodeId(n);
      if (id) nodeMap[id] = n;
    });
    var claimMap = {};
    var equationMap = {};
    var byChunk = lsState.claimsByChunk || {};
    Object.keys(byChunk).forEach(function (cid) {
      (byChunk[cid] || []).forEach(function (claim) {
        if (!claim) return;
        var clid = claim.claim_id || claim.id;
        if (clid && !claimMap[clid]) claimMap[clid] = claim;
        var eq = claim.equation;
        if (eq) {
          var eqid = eq.equation_id || eq.label;
          if (eqid && !equationMap[eqid]) equationMap[eqid] = eq;
        }
      });
    });
    var refIndex = (graph && graph.reference_index) || {};
    var refClaims = refIndex.claims || {};
    var refEvidence = refIndex.evidence || {};
    var refDerivations = refIndex.derivations || {};
    return {
      nodeMap: nodeMap,
      claimMap: claimMap,
      equationMap: equationMap,
      refClaims: refClaims,
      refEvidence: refEvidence,
      refDerivations: refDerivations
    };
  }

  function lsGraphSnippet(text, max) {
    var s = String(text || "").replace(/\s+/g, " ").trim();
    var limit = max || 90;
    return s.length > limit ? s.slice(0, limit - 1) + "…" : s;
  }

  // claim 本文には数式が $…$ / \(…\) 付きで入る。ElementCard のラベルは
  // 記号（element_type=symbol）以外は数式レンダリングしない仕様なので、
  // ラベルに使うときは **区切り記号だけ**を外して TeX ソースを残す
  // （$P_{\rm L}(k)$ → P_{\rm L}(k)）。ElementCard 側に数式描画を足さない。
  function lsGraphStripMathDelimiters(text) {
    return String(text || "")
      .replace(/\$\$([\s\S]+?)\$\$/g, "$1")
      .replace(/\\\(([\s\S]+?)\\\)/g, "$1")
      .replace(/\$([^\$\n]+?)\$/g, "$1");
  }

  // kind: "component" | "equation" | "claim" | "evidence" | "derivation"
  function lsGraphResolveRef(resolver, kind, id) {
    var ref = { id: id, kind: kind, resolved: false, label: id, navNodeId: "", latex: "" };
    if (!id) return ref;
    if (kind === "component") {
      var node = resolver.nodeMap[id];
      if (node) {
        ref.resolved = true;
        ref.navNodeId = id;
        ref.label = (lsGraphSemanticLabel(node) || id).replace(/\n/g, " ");
      }
    } else if (kind === "equation") {
      var eq = resolver.equationMap[id];
      if (eq) {
        ref.resolved = true;
        ref.latex = eq.latex || "";
        ref.label = eq.label || id;
      }
    } else if (kind === "claim") {
      var claim = resolver.claimMap[id];
      if (claim) {
        ref.resolved = true;
        ref.label = lsGraphSnippet(lsGraphStripMathDelimiters(claim.text || claim.normalized_text || id));
      } else {
        var refClaim = (resolver.refClaims || {})[id];
        if (refClaim) {
          ref.resolved = true;
          ref.label = lsGraphSnippet(lsGraphStripMathDelimiters(refClaim.text || id));
        }
      }
    } else if (kind === "evidence") {
      var refEvidence = (resolver.refEvidence || {})[id];
      if (refEvidence) {
        ref.resolved = true;
        ref.label = lsGraphSnippet(refEvidence.text || id);
      }
    } else if (kind === "derivation") {
      var refDerivation = (resolver.refDerivations || {})[id];
      if (refDerivation) {
        ref.resolved = true;
        ref.label = lsGraphSnippet(refDerivation.label || refDerivation.operation || id);
      }
    }
    return ref;
  }

  // ══ 統一パーツカードへのローカルアダプタ（admin_ux_issues_2026-08-01.md §3.3 Phase 2）══
  //
  // 詳細ペインは「ローカル即時表示 → サーバ文脈の遅延マージ」の2段構え。
  //   1. ノード/エッジ選択時、その場で持っている情報（node オブジェクト + graph.edges +
  //      lsGraphResolveRef）から **context_lens と同じ DTO 形** を合成し ElementCard で即時描画。
  //   2. ノードは続けて GET /api/admin/deliberation/elements/theory_component/{id}/context を
  //      引き、upper / lower を高品質版（サーバ側で解決済みのラベル・関係名）へ差し替える。
  //      404・エラー時はローカル版のまま（fail-soft）。main 層の stage 集約ノードは
  //      theory_components に実体が無く解決できないことがあり、それが正常系。
  // エッジはサーバ側の要素ではないため（refs.py の element_type に edge は無い）
  // フェッチせずローカル DTO のみで描く。
  //
  // 旧実装（lsGraphRefChipHtml / lsGraphRefRowHtml / lsGraphNeighborListHtml による
  // 独自 HTML 組み立て）は撤去済み。パーツ1個の描き方は ElementCard に一本化する（P2）。

  var LS_GRAPH_CARD_HOST_ID = "ls-graph-detail-card";

  // kind（lsGraphResolveRef の語彙）→ backend element_type（表示名は element-vocab.js）。
  var LS_GRAPH_REF_ELEMENT_TYPES = {
    component: "theory_component",
    equation: "equation",
    claim: "theory_claim",
    evidence: "evidence",
    derivation: "derivation"
  };

  // W層「深く検討」で中心に据えられる要素種別（core/deliberation/refs.py の解決対象）。
  // evidence / derivation は W層設計書 §16 で解決対象に加わった（グラフ詳細の根拠リンク
  // から、その根拠箇所・導出そのものを中心に据えられる）。
  var LS_GRAPH_DELIBERABLE_ELEMENT_TYPES = [
    "theory_component", "theory_claim", "equation", "figure", "evidence", "derivation"
  ];
  // うち document_id が必須の種別（独立テーブルを持たず artifact 内 ID で一意化する）。
  // openElement は documentId 無しでは何もしないため、必ず添えて渡す。
  var LS_GRAPH_DOCUMENT_SCOPED_ELEMENT_TYPES = ["equation", "evidence", "derivation"];

  // 選択中の要素（サーバ応答の競合ガードに使う）。ノード切替・連打では
  // 「現在選択中の nodeId と応答の nodeId が一致するときだけ反映」する。
  var lsGraphSelectedNodeId = "";
  // 文脈 DTO のキャッシュ（キーは element_type:id@document_id）。
  var lsGraphNodeContextCache = {};

  function lsGraphUniqueIds(ids) {
    var unique = [];
    var seen = {};
    (ids || []).forEach(function (id) {
      var key = String(id == null ? "" : id);
      if (!key || seen[key]) return;
      seen[key] = true;
      unique.push(key);
    });
    return unique;
  }

  // 1件の参照 → ITEM。解決できたものだけラベルを置換し、解決できないものは ID の
  // まま出して unresolved に積む（情報を落とさない — 事実文で後から告知する）。
  // navigable は「グラフ内ノードとして解決できた component」または「W層が中心に
  // 据えられる種別として参照インデックスで解決できたもの」（§16 の evidence /
  // derivation がこれに当たる）。解決できなかった参照は navigable にしない
  // （押しても開けない導線を作らない = 推測でジャンプ先を作らない）。
  function lsGraphRefItem(resolver, kind, id, relationLabel, unresolved) {
    var ref = lsGraphResolveRef(resolver, kind, id);
    if (!ref.resolved && unresolved) unresolved.push(id);
    var elementType = LS_GRAPH_REF_ELEMENT_TYPES[kind] || kind;
    var deliberable = ref.resolved &&
      LS_GRAPH_DELIBERABLE_ELEMENT_TYPES.indexOf(elementType) >= 0 &&
      LS_GRAPH_DOCUMENT_SCOPED_ELEMENT_TYPES.indexOf(elementType) >= 0 &&
      !!lsGraphActiveDocumentId();
    return {
      element_type: elementType,
      element_id: id,
      label: ref.resolved ? ref.label : id,
      relation_label: relationLabel || "",
      navigable: !!ref.navNodeId || deliberable
    };
  }

  function lsGraphPushRefItems(out, resolver, kind, ids, relationLabel, unresolved) {
    lsGraphUniqueIds(ids).forEach(function (id) {
      out.push(lsGraphRefItem(resolver, kind, id, relationLabel, unresolved));
    });
  }

  function lsGraphUnresolvedNote(unresolved) {
    var unique = lsGraphUniqueIds(unresolved);
    if (!unique.length) return "";
    return "参照先の名称を解決できませんでした（ID のまま表示しています）: " + unique.join(" / ");
  }

  // ノード → context_lens 形の DTO。
  //   upper = このノードが支えるもの（出ていくエッジの先 + 所属先）
  //   lower = このノードを支えるもの（入ってくるエッジの元 + 根拠リンク）
  function lsGraphNodeToCardDto(node, graph) {
    var nodeId = lsGraphNodeId(node);
    var resolver = lsGraphBuildResolver(graph);
    var graphNarrative = (graph && graph.narrative) || {};
    var unresolved = [];
    var upper = [];
    var lower = [];

    ((graph && graph.edges) || []).forEach(function (edge) {
      var source = edge.source_component_id || edge.source || edge.from;
      var target = edge.target_component_id || edge.target || edge.to;
      var relation = edge.relation || edge.edge_type || edge.type || "RELATED_TO";
      if (source === nodeId) {
        upper.push(lsGraphRefItem(resolver, "component", target, lsGraphEdgeLabel(relation), unresolved));
      } else if (target === nodeId) {
        lower.push(lsGraphRefItem(resolver, "component", source, lsGraphEdgeLabel(relation), unresolved));
      }
    });

    if (node.parent_component_id) {
      lsGraphPushRefItems(upper, resolver, "component", [node.parent_component_id], "所属先", unresolved);
    }

    // 根拠リンク（何に支えられるか）。かつて行ラベルを引数直書きしていた箇所は
    // element_type に置き換わり、表示名は element-vocab.js が一手に引く（P1）。
    lsGraphPushRefItems(lower, resolver, "equation", []
      .concat(node.linked_equation_ids || [])
      .concat(node.input_equation_ids || [])
      .concat(node.output_equation_ids || []), "根拠", unresolved);
    lsGraphPushRefItems(lower, resolver, "claim", []
      .concat(node.linked_claim_ids || [])
      .concat(node.input_claim_ids || [])
      .concat(node.output_claim_ids || [])
      .concat(node.required_claim_ids || []), "根拠", unresolved);
    lsGraphPushRefItems(lower, resolver, "evidence", node.linked_evidence_ids, "根拠", unresolved);
    lsGraphPushRefItems(lower, resolver, "derivation", []
      .concat(node.linked_derivation_ids || [])
      .concat(node.supporting_derivation_ids || []), "根拠", unresolved);
    lsGraphPushRefItems(lower, resolver, "component",
      node.representative_component_id ? [node.representative_component_id] : [], "代表", unresolved);
    lsGraphPushRefItems(lower, resolver, "component", node.member_component_ids, "集約", unresolved);
    lsGraphPushRefItems(lower, resolver, "component", node.linked_component_ids, "関連", unresolved);

    var notes = [];
    var nodeNarrative = (graphNarrative.node_narratives || {})[nodeId];
    if (nodeNarrative && String(nodeNarrative.narrative_role || "").trim()) {
      notes.push("議論での役割: " + String(nodeNarrative.narrative_role).trim() + "（AI提案）");
    }
    var reviewReason = String(node.review_reason || "").trim();
    if (reviewReason) notes.push(reviewReason);
    var unresolvedNote = lsGraphUnresolvedNote(unresolved);
    if (unresolvedNote) notes.push(unresolvedNote);

    return {
      focus: {
        element_type: "theory_component",
        element_id: nodeId,
        document_id: lsGraphActiveDocumentId(),
        label: lsGraphDetailHeading(node, nodeId),
        // §3.1(4)(d): description が空でも見出しの再掲はしない。空のまま渡して
        // カード側の事実文（「説明文はありません。」）に任せる。
        intrinsic_summary: String(node.description || "").trim()
      },
      upper: upper,
      lower: lower,
      notes: notes
    };
  }

  // エッジ → context_lens 形の DTO。始点がこの関係を支え、この関係が終点を支える。
  function lsGraphEdgeToCardDto(edge, graph) {
    var resolver = lsGraphBuildResolver(graph);
    var graphNarrative = (graph && graph.narrative) || {};
    var relation = edge.relation || edge.edge_type || edge.type || "RELATED_TO";
    var sourceId = edge.source_component_id || edge.source || edge.from;
    var targetId = edge.target_component_id || edge.target || edge.to;
    var evidence = edge.evidence || {};
    var unresolved = [];
    var upper = [];
    var lower = [];

    lsGraphPushRefItems(upper, resolver, "component", targetId ? [targetId] : [], "終点", unresolved);
    lsGraphPushRefItems(lower, resolver, "component", sourceId ? [sourceId] : [], "始点", unresolved);
    lsGraphPushRefItems(lower, resolver, "equation", evidence.evidence_equation_ids, "根拠", unresolved);
    lsGraphPushRefItems(lower, resolver, "claim", []
      .concat(evidence.evidence_claim_ids || [])
      .concat(evidence.evidence_claims || []), "根拠", unresolved);
    lsGraphPushRefItems(lower, resolver, "derivation", evidence.evidence_derivation_ids, "根拠", unresolved);
    lsGraphPushRefItems(lower, resolver, "evidence", evidence.source_evidence_ids, "根拠", unresolved);
    lsGraphPushRefItems(lower, resolver, "component", evidence.thesis_refs, lsElementTypeLabel("thesis"), unresolved);

    var notes = [];
    var domainVerb = String(edge.domain_verb || "").trim();
    if (domainVerb) notes.push("動詞: " + domainVerb);
    var edgeNarrative = (graphNarrative.edge_narratives || {})[edge.edge_id];
    var transition = edgeNarrative ? String(edgeNarrative.transition_text || "").trim() : "";
    if (transition) notes.push("遷移: " + transition + "（AI提案）");
    var unresolvedNote = lsGraphUnresolvedNote(unresolved);
    if (unresolvedNote) notes.push(unresolvedNote);

    return {
      focus: {
        // 関係は W層の要素種別（refs.py の element_type）ではないので element_type は
        // 空にする。内部語彙（"edge" 等）を種別チップに出さないため（fail-soft）。
        element_type: "",
        element_id: edge.edge_id || "",
        label: lsGraphEdgeLabel(relation),
        intrinsic_summary: String(evidence.reason || edge.reasoning || "").trim()
      },
      upper: upper,
      lower: lower,
      notes: notes
    };
  }

  // サーバ文脈（context_lens の DTO）をローカル DTO へマージする。
  // 見出しラベルはローカルの日本語 stage ラベルを優先維持し、upper / lower は
  // サーバ側の解決済み ITEM へ差し替える。ローカルだけが持つ notes は残す。
  function lsGraphMergeServerContext(localDto, serverDto) {
    if (!serverDto || serverDto.available === false) return localDto;
    var localFocus = localDto.focus || {};
    var serverFocus = serverDto.focus || {};
    var focus = {
      element_type: localFocus.element_type,
      element_id: localFocus.element_id,
      document_id: localFocus.document_id,
      label: localFocus.label || serverFocus.label || "",
      intrinsic_summary: localFocus.intrinsic_summary || serverFocus.intrinsic_summary || "",
      contextual_role: serverFocus.contextual_role,
      contextual_role_status: serverFocus.contextual_role_status,
      generic: serverFocus.generic
    };
    var upper = (serverDto.upper || []).length ? serverDto.upper : (localDto.upper || []);
    var lower = (serverDto.lower || []).length ? serverDto.lower : (localDto.lower || []);
    var notes = (localDto.notes || []).concat(serverDto.notes || []);
    return { focus: focus, upper: upper, lower: lower, notes: notes };
  }

  // 詳細ペイン見出し。内部 ID は lsGraphSemanticLabel が除去し、theory stage は
  // §3.4(b) の日本語ラベルになっている。改行（ネットワーク表示用の折り返し）は畳む。
  function lsGraphDetailHeading(node, nodeId) {
    var label = String(lsGraphNodeDisplayLabel(node, nodeId) || nodeId || "無題");
    return label.replace(/\s*\n\s*/g, " ").trim() || "無題";
  }

  // 現在グラフを表示しているドキュメント。サーバ文脈の問い合わせに使う。
  function lsGraphActiveDocumentId() {
    return lsActiveComponentGraphDocumentId || lsCurrentDocumentId() || "";
  }

  // 近傍 ITEM のクリック（P3「どこに出してもグラフ近傍が辿れる」）。まず現在のグラフ内で
  // ノード選択を試み、グラフ内に無い要素は W層「深く検討」で中心に据える。ローカル DTO の
  // component は agent の component_id なのでグラフ内で解決でき、サーバ文脈が返す
  // DB UUID の主張・数式・別層のコンポーネントは後者の経路に落ちる。
  // どちらもできない項目は何もしない（推測でジャンプ先を作らない）。
  function lsGraphCenterOnItem(item) {
    var targetId = item && (item.element_id || item.id);
    if (!targetId) return;
    if (lsGraphNavigateToNode(String(targetId))) return;
    if (!item.navigable) return;
    var elementType = String(item.element_type || "");
    if (LS_GRAPH_DELIBERABLE_ELEMENT_TYPES.indexOf(elementType) < 0) return;
    if (window.Deliberation) {
      window.Deliberation.openElement(elementType, String(targetId), {
        documentId: item.document_id || lsGraphActiveDocumentId(),
        title: String(item.label || "")
      });
    }
  }

  // meta 行のバッジ（§3.4(c) 出所バッジは上部・段階ラベルのみで数値は出さない）。
  // ElementVocab.statusLabel が持たない partially_source_backed / inferred /
  // review_required は既存の段階ラベル（lsGraphSourceBackingLabel）を label で渡す。
  function lsGraphBackingBadge(status) {
    var raw = String(status || "").toLowerCase();
    if (!raw) return null;
    return { status: raw, label: lsGraphSourceBackingLabel(raw) };
  }

  function lsGraphNodeSystemInfoHtml(node, nodeId) {
    // 情報を落とさないため、内部 type / レイヤー / ステータスは折りたたみで残す
    // （ユーザー向けの主表示には出さない — issue #448）。
    var html = '<div class="ls-graph-detail-section ls-graph-detail-system">' +
      '<details><summary>システム情報</summary>' +
      '<div class="ls-graph-detail-link"><b>ID</b> <code>' + escHtml(nodeId || "") + '</code></div>' +
      '<div class="ls-graph-detail-link"><b>内部type</b> <code>' + escHtml(node.component_type || node.type || "") + '</code></div>' +
      '<div class="ls-graph-detail-link"><b>レイヤー</b> ' + escHtml(lsGraphLayerLabel(node.graph_layer)) + '</div>' +
      '<div class="ls-graph-detail-link"><b>ステータス</b> ' + escHtml(node.review_status || node.origin || "paper") + '</div>';
    var linkage = lsGraphLayerLinkageHtml(node);
    if (linkage) html += linkage;
    return html + '</details></div>';
  }

  // カードのマウント。ElementCard 未読み込み時は事実文へ縮退する（fail-soft）。
  function lsGraphMountCard(dto, opts) {
    var host = document.getElementById(LS_GRAPH_CARD_HOST_ID);
    if (!host) return;
    if (!window.ElementCard) {
      var focus = (dto && dto.focus) || {};
      host.innerHTML = '<div class="ls-graph-detail-section"><b>' +
        escHtml(String(focus.label || "無題")) + '</b><p>' +
        escHtml(String(focus.intrinsic_summary || "説明文はありません。")) + '</p></div>';
      return;
    }
    window.ElementCard.mount(host, dto, opts);
  }

  function lsGraphNodeCardOpts(node, nodeId) {
    var metaBadges = [];
    var backingBadge = lsGraphBackingBadge(node.source_backing_status);
    if (backingBadge) metaBadges.push(backingBadge);
    // §3.1(4)(c): ロールバッジに一本化し「役割: 〇〇」行は出さない。
    metaBadges.push({ label: lsGraphRoleLabel(node) });
    if (node.is_thesis_anchor) metaBadges.push({ label: "★ 主張の到達点" });
    var opts = {
      variant: window.ElementCard ? window.ElementCard.VARIANT_EDITABLE : "editable",
      escapeHtml: escHtml,
      renderMath: lsRenderKatex,
      className: "ls-graph-detail-card-body",
      cardId: "graph-node",
      headerNote: "選択中の要素",
      metaBadges: metaBadges,
      reviewNotes: (node.review_reasons || []).map(lsGraphReviewReasonLabel),
      onCenter: lsGraphCenterOnItem
    };
    // 「深く検討」の対象は実体要素へ解決する（admin-graph-review.js の
    // deliberationTargetId と同じ規則）。main / equation_detail の graph-native
    // ノード ID（theory_op_* / eq_op_*）は theory_components の行を持たず、
    // そのまま渡すとサーバ 422 になるため、代表要素に解決できないノードでは
    // ボタン自体を出さない。
    var deliberationTarget = lsGraphDeliberationTargetId(node, nodeId);
    if (window.Deliberation) {
      if (deliberationTarget) {
        opts.deliberateAnchor = "lecture-studio.component-deliberate";
        opts.onDeliberate = function () {
          window.Deliberation.openElement("theory_component", deliberationTarget, {
            documentId: lsGraphActiveDocumentId(),
            title: lsGraphDetailHeading(node, nodeId)
          });
        };
      }
    }
    return opts;
  }

  // 「深く検討」が指す実体要素の ID（DB UUID → 代表 component → linked 先頭）。
  function lsGraphDeliberationTargetId(node, nodeId) {
    if (!node) return "";
    if (/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(String(nodeId || ""))) {
      return String(nodeId);
    }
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

  function lsRenderGraphNodeDetail(node, graph) {
    var detail = document.getElementById("ls-component-graph-detail");
    if (!detail) return;
    var nodeId = lsGraphNodeId(node);
    lsGraphSelectedNodeId = String(nodeId || "");
    detail.innerHTML = '<div id="' + LS_GRAPH_CARD_HOST_ID + '" class="ls-graph-detail-card"></div>' +
      lsGraphNodeSystemInfoHtml(node, nodeId);
    var localDto = lsGraphNodeToCardDto(node, graph);
    lsGraphMountCard(localDto, lsGraphNodeCardOpts(node, nodeId));
    // D層 (D1-4/D1-5/D3-1): 認識的地位台帳セクションを静かに追記する。
    // fail-closed — 取得失敗時はセクション自体を出さず既存表示を壊さない。
    if (window.DoubtAtlas && nodeId) {
      // IK-0899: ノード id は論文の中でしか一意でない — 開いているグラフの論文を添える。
      window.DoubtAtlas.renderNodeLedgerSection(detail, "component", nodeId, lsGraphActiveDocumentId() || "");
    }
    lsGraphLoadNodeContext(node, graph, localDto);
  }

  // サーバ文脈（W層 context_lens）を遅延取得して upper / lower を差し替える。
  // 競合ガード: 応答時点で選択中のノードが変わっていたら破棄する。
  function lsGraphLoadNodeContext(node, graph, localDto) {
    var nodeId = String(lsGraphNodeId(node) || "");
    var documentId = lsGraphActiveDocumentId();
    if (!nodeId || !documentId) return;
    var cacheKey = "theory_component:" + nodeId + "@" + documentId;
    var cached = lsGraphNodeContextCache[cacheKey];
    if (cached) {
      lsGraphMountCard(lsGraphMergeServerContext(localDto, cached), lsGraphNodeCardOpts(node, nodeId));
      return;
    }
    apiFetch("/admin/deliberation/elements/theory_component/" + encodeURIComponent(nodeId) +
      "/context?document_id=" + encodeURIComponent(documentId))
      .then(function (res) { return res.ok ? res.json() : null; })
      .then(function (data) {
        if (lsGraphSelectedNodeId !== nodeId) return; // ノード切替後の古い応答は捨てる
        if (!data || data.available === false) return; // 解決できないのは正常系（fail-soft）
        lsGraphNodeContextCache[cacheKey] = data;
        lsGraphMountCard(lsGraphMergeServerContext(localDto, data), lsGraphNodeCardOpts(node, nodeId));
      })
      .catch(function () { /* ローカル版のまま維持（fail-soft） */ });
  }

  // Issue #450 / §3.3 Phase 2: エッジ詳細もノードと同じ統一パーツカードで描く。
  // エッジは W層の解決対象（refs.py の element_type）ではないためサーバ文脈は引かず、
  // ローカル DTO だけで完結する（「深く検討」も出さない）。
  function lsGraphEdgeSystemInfoHtml(edge) {
    // 内部 relation 名はここにのみ残す（issue #448）。
    // 確信度の生数値は表示しない（段階ラベルのみの原則。W8 と同旨）。
    return '<div class="ls-graph-detail-section ls-graph-detail-system"><details><summary>システム情報</summary>' +
      '<div class="ls-graph-detail-link"><b>edge ID</b> <code>' + escHtml(edge.edge_id || "") + '</code></div>' +
      '<div class="ls-graph-detail-link"><b>内部relation</b> <code>' + escHtml(edge.edge_type || edge.relation || "") + '</code></div>' +
      '</details></div>';
  }

  function lsRenderGraphEdgeDetail(edge, graph) {
    var detail = document.getElementById("ls-component-graph-detail");
    if (!detail) return;
    lsGraphSelectedNodeId = ""; // エッジ選択中はノード文脈の遅延応答を反映させない
    var metaBadges = [{ label: "関係" }];
    var backingBadge = lsGraphBackingBadge(edge.source_backing_status);
    if (backingBadge) metaBadges.push(backingBadge);
    detail.innerHTML = '<div id="' + LS_GRAPH_CARD_HOST_ID + '" class="ls-graph-detail-card"></div>' +
      lsGraphEdgeSystemInfoHtml(edge);
    lsGraphMountCard(lsGraphEdgeToCardDto(edge, graph), {
      variant: window.ElementCard ? window.ElementCard.VARIANT_EDITABLE : "editable",
      escapeHtml: escHtml,
      renderMath: lsRenderKatex,
      className: "ls-graph-detail-card-body",
      cardId: "graph-edge",
      headerNote: "選択中の関係",
      metaBadges: metaBadges,
      reviewNotes: (edge.review_reasons || []).map(lsGraphReviewReasonLabel),
      onCenter: lsGraphCenterOnItem
    });
  }

  function lsRenderGraphFallback(container, graph) {
    var nodes = graph.nodes || [];
    var edges = graph.edges || [];
    var nodeById = {};
    nodes.forEach(function (node) { nodeById[lsGraphNodeId(node)] = node; });
    var html = '<div class="ls-empty-state">ネットワーク描画ライブラリを読み込めませんでした。テキスト表示に切り替えます。</div><div class="ls-graph-flow">';
    nodes.forEach(function (node) {
      var fallbackAnchor = node && node.is_thesis_anchor ? "★ " : "";
      html += '<div class="ls-graph-node' + (node && node.is_thesis_anchor ? ' ls-graph-node-anchor' : '') + '">' + escHtml(fallbackAnchor + (lsGraphSemanticLabel(node) || lsGraphNodeId(node))) + '<div class="ls-theory-muted">' + escHtml(node.origin || "paper") + ' / ' + escHtml(lsGraphRoleLabel(node)) + '</div></div>';
    });
    edges.forEach(function (edge) {
      var sourceId = edge.source_component_id || edge.source || edge.from;
      var targetId = edge.target_component_id || edge.target || edge.to;
      var source = nodeById[sourceId] || {};
      var target = nodeById[targetId] || {};
      html += '<details class="ls-graph-edge"><summary><span class="ls-graph-node-inline">' + escHtml(lsGraphSemanticLabel(source) || sourceId || "") + '</span>' +
        '<span class="ls-graph-edge-label"> -- ' + escHtml(edge.relation || edge.edge_type || edge.type || "RELATED_TO") + ' → </span>' +
        '<span class="ls-graph-node-inline">' + escHtml(lsGraphSemanticLabel(target) || targetId || "") + '</span></summary></details>';
    });
    html += '</div>' + lsGraphValidationHtml(graph.validation_results || []);
    container.innerHTML = html;
  }

  function lsGraphNodeId(node) {
    return node && (node.component_id || node.id || node.node_id);
  }

  function lsWrapGraphLabel(label) {
    var text = String(label || "");
    text = text
      .replace(/^Completeness condition$/i, "完全性条件\n(Completeness)")
      .replace(/^Reality criterion$/i, "実在性の基準\n(Reality criterion)")
      .replace(/^No-real-change after separation$/i, "分離後の無影響\n(No-real-change)")
      .replace(/^Remote alternative-measurement assignment$/i, "遠隔の代替測定\n(Remote assignment)")
      .replace(/^Reality attribution for noncommuting observables$/i, "非可換量の同時実在\n(ルートB)")
      .replace(/^Alternative-to-incompleteness inference$/i, "波動関数の不完全性\n(最終結論)")
      .replace(/^Argument uncertainty from criterion scope and degraded equations$/i, "論証の不確実性")
      .replace(/^Uniform-coordinate unpredictability from interval probability$/i, "単一粒子座標の\n予測不可能性")
      .replace(/^Incompleteness diagnosis from many-to-one wave-function assignment$/i, "不完全性の診断\n(ルートA)");
    if (text.indexOf("\n") >= 0 || text.length <= 18) return text;
    if (!/\s/.test(text)) {
      var chunks = [];
      for (var i = 0; i < text.length; i += 14) chunks.push(text.slice(i, i + 14));
      return chunks.join("\n");
    }
    return text.split(/\s+/).reduce(function (lines, word) {
      var current = lines[lines.length - 1] || "";
      if ((current + " " + word).trim().length > 18) lines.push(word);
      else lines[lines.length - 1] = (current + " " + word).trim();
      return lines;
    }, [""]).join("\n");
  }

  function lsGraphNodeGroup(node) {
    var type = String((node && (node.component_type_text || node.component_type || node.type)) || "").toLowerCase();
    var label = String((node && (node.label || node.name)) || "").toLowerCase();
    var haystack = type + " " + label;
    if (/uncertain|risk|caution|注意|不確実/.test(haystack)) return "uncertainty";
    if (/assumption|premise|definition|axiom|criterion|no-real-change|completeness|前提|定義|基準|無影響/.test(haystack)) return "assumption";
    if (/method|setup|experiment|procedure|assignment|unpredictability|手法|構成|実験|代替測定|予測不可能/.test(haystack)) return "method";
    if (/diagnostic|constraint|law|check|diagnosis|検証|制約|診断/.test(haystack)) return "diagnostic";
    if (/conclusion|result|output|claim|incompleteness inference|final|結論|出力|主張|最終/.test(haystack)) return "conclusion";
    return "relation";
  }

  function lsGraphNodeDashed(node, group) {
    var label = String((node && (node.label || node.name)) || "").toLowerCase();
    var layer = String((node && node.graph_layer) || "").toLowerCase();
    var maturity = String((node && node.maturity_source) || "").toLowerCase();
    return layer === "debug" || maturity === "deterministic_fallback" ||
      /uniform-coordinate|単一粒子/.test(label) || (group === "method" && /unpredictability/.test(label));
  }

  function lsGraphNodeFaded(node, backing) {
    var layer = String((node && node.graph_layer) || "").toLowerCase();
    var maturity = String((node && node.maturity_source) || "").toLowerCase();
    return backing === "inferred" || layer === "debug" || maturity === "deterministic_fallback";
  }

  function lsGraphNodeIsFallback(node) {
    var maturity = String((node && node.maturity_source) || "").toLowerCase();
    var backing = String((node && node.source_backing_status) || "").toLowerCase();
    return maturity === "deterministic_fallback" || backing === "inferred";
  }

  // Issue #337: Japanese operation verb mapping for graph node display.
  var LS_OPERATION_VERB_JA = {
    "Apply definition": "定義を適用",
    "Apply criterion": "基準を適用",
    "Apply constraint": "制約を適用",
    "Apply equation": "式を適用",
    "Apply measurement": "測定を適用",
    "Apply independence": "独立性を適用",
    "Infer conclusion": "結論を導出",
    "Infer intermediate claim": "中間主張を導出",
    "Derive result": "結果を導出",
    "Derive consistency relation": "整合関係を導出",
    "Compare": "比較・検証",
    "Flag limitation": "制約を確認",
    "Eliminate parameter": "パラメータを消去",
    "Solve linear system": "連立方程式を求解",
    "State assumption": "仮定を提示",
    "Branch on condition": "条件分岐",
    "Introduce observable": "観測量を導入",
    "Define": "定義",
    "Construct": "構成",
    "Linearize": "線形化",
    "Normalize": "正規化",
    "Approximate": "近似",
    "Substitute": "代入",
    "Eliminate": "消去",
    "Derive": "導出",
    "Constrain": "制約",
    "Diagnose": "診断",
    "Solve": "求解",
    "Infer": "推論",
    "Apply": "適用",
    "Flag": "確認",
    "State": "提示",
    "Introduce": "導入",
  };

  // Issue #337 / admin_ux_issues_2026-08-01.md §3.4(b): theory stage の日本語表示名。
  // **訳語の正本は element-vocab.js（ElementVocab.theoryStageLabel）+ その Python ミラー
  // core/element_vocab.py の1組**で、原稿スタジオは辞書を持たない（かつてここに
  // LS_THEORY_STAGE_LABELS_JA があり、正本と別訳（"理論的前提" / "式系"）で分裂していた —
  // element_context_presentation_redesign.md RC10。再定義しないこと）。
  // **変換は表示層のみ** — backend（src/episteme_graph/agents/component_graph/schema.py の
  // THEORY_STAGE_LABELS）・API・agent 出力は英語のままで、CLAUDE.md の
  // 「main label は短い stage label」原則も保つ。
  //
  // colon 形（"<Stage>: <対象>"）は呼び出し側が先に分解してから渡す。正本の
  // theoryStageKey は colon 形も stage キーへ解決するため、そのまま渡すと
  // ": <対象>" 側が落ちる（情報を落とさない, P4）。未知・正本未読み込みは "" を返す。
  function lsTheoryStageLabelJa(text) {
    var raw = String(text == null ? "" : text).trim();
    if (!raw || raw.indexOf(":") >= 0) return "";
    var vocab = window.ElementVocab;
    if (!vocab || !vocab.theoryStageLabel) return "";
    return vocab.theoryStageLabel(raw) || "";
  }

  // 英語 stage ラベル（単体 or "<Stage>: <対象>" 形）を日本語化する。未知のラベルは
  // そのまま返す（fail-soft・情報を落とさない）。
  function lsGraphStageLabelJa(text) {
    var raw = String(text == null ? "" : text).trim();
    if (!raw) return raw;
    var colon = raw.indexOf(":");
    if (colon > 0) {
      var headLabel = lsTheoryStageLabelJa(raw.slice(0, colon));
      if (headLabel) {
        var rest = raw.slice(colon + 1).trim();
        return rest ? headLabel + ": " + rest : headLabel;
      }
    }
    var label = lsTheoryStageLabelJa(raw);
    if (label) return label;
    return raw;
  }

  function lsGraphOperationLabelJa(verb) {
    var label = String(verb || "").trim();
    if (LS_OPERATION_VERB_JA[label]) return LS_OPERATION_VERB_JA[label];
    var stageLabel = lsTheoryStageLabelJa(label);
    if (stageLabel) return stageLabel;
    var parts = label.split(" ");
    if (parts.length >= 2 && LS_OPERATION_VERB_JA[parts[0]]) {
      return LS_OPERATION_VERB_JA[parts[0]] + ": " + parts.slice(1).join(" ");
    }
    return label;
  }

  // Issue #447: a node's primary label must contain only human-readable
  // semantic terms — never internal identifiers (equation IDs, parser/operation
  // node IDs, claim IDs, etc.). These are domain-agnostic machine tokens:
  // snake_case runs that carry a digit (eq_2_7, theory_op_0001, claim_12),
  // "eq.(2.7)"-style equation references, or bare dotted/parenthesised numerics.
  function lsGraphLooksLikeInternalId(token) {
    var t = String(token || "").replace(/^[(\[]+|[)\].,;:]+$/g, "").trim();
    if (!t) return false;
    // snake_case machine id carrying a digit: eq_2_7 / theory_op_0001 / claim_12.
    if (t.indexOf("_") >= 0 && /\d/.test(t) && !/\s/.test(t)) return true;
    // equation reference: eq2, eq.2.7, eq(2.7), eq 2.7.
    if (/^eq[\s._-]*\(?\d/i.test(t)) return true;
    // dotted / parenthesised numeric ref: (2.7), 2.7, (3).
    if (/^\(?\d+(?:[._]\d+)+\)?$/.test(t)) return true;
    if (/^\(\d+\)$/.test(t)) return true;
    return false;
  }

  // Issue #447: remove internal-ID tokens (and the separators left dangling
  // around them, e.g. "Derive result — eq_2_7 → eq_2_9") so labels stay readable.
  function lsGraphStripInternalIds(text) {
    var s = String(text || "");
    if (!s.trim()) return "";
    // Pre-remove inline equation references that may be glued to other words.
    s = s.replace(/\beq[\s._-]*\(?\d+(?:[._]\d+)*\)?/gi, " ");
    var SEP = /^[—–→←\-<>|,:;./]+$/; // — – → ← - etc.
    var kept = [];
    s.split(/\s+/).forEach(function (tok) {
      if (!tok || lsGraphLooksLikeInternalId(tok)) return;
      kept.push(tok);
    });
    var out = [];
    kept.forEach(function (tok) {
      var isSep = SEP.test(tok);
      if (isSep && (out.length === 0 || SEP.test(out[out.length - 1]))) return;
      out.push(tok);
    });
    while (out.length && SEP.test(out[out.length - 1])) out.pop();
    // Trim separator punctuation left dangling on a word after ID removal
    // ("Theory basis: " once the equation ID is gone -> "Theory basis").
    return out.join(" ")
      .replace(/\s{2,}/g, " ")
      .replace(/^[\s—–→←<>|,:;]+|[\s—–→←<>|,:;]+$/g, "")
      .trim();
  }

  // "derive_result" -> "Derive result" so the English->Japanese verb map matches.
  function lsGraphHumanizeOperation(op) {
    var s = String(op || "").replace(/_/g, " ").trim();
    if (!s) return "";
    return s.charAt(0).toUpperCase() + s.slice(1);
  }

  // Issue #447: concise operation label = readable verb + readable target,
  // sourced from semantic fields (operation + theory_object), never from IDs.
  function lsGraphOperationSemanticLabel(node) {
    var operation = String((node && node.operation) || "").trim();
    if (!operation) return "";
    var verb = lsGraphStripInternalIds(lsGraphOperationLabelJa(lsGraphHumanizeOperation(operation)));
    var target = lsGraphStripInternalIds(String((node && node.theory_object) || "").trim());
    if (verb && target && target.toLowerCase() !== verb.toLowerCase()) {
      return verb + ": " + target;
    }
    return verb || target || "";
  }

  // Issue #447: resolve a node's human-readable label without ever leaking an
  // internal ID. Priority: visual_label -> display_label -> operation semantic
  // -> stage/theory_object -> stage -> generic. Every branch is ID-stripped.
  // §3.4(b): 表示層のみで theory stage を日本語化する。ネットワークのノードラベル
  // （lsGraphNodeDisplayLabel）・詳細ペインの見出し・推奨読解経路バナーはすべて
  // この関数を通るため、1箇所の変換で表示の一貫性が取れる。
  function lsGraphSemanticLabel(node) {
    return lsGraphStageLabelJa(lsGraphSemanticLabelRaw(node));
  }

  function lsGraphSemanticLabelRaw(node) {
    if (!node) return "";
    var cand;
    var visualLabel = String(node.visual_label || "").trim();
    if (visualLabel) {
      cand = lsGraphStripInternalIds(lsGraphOperationLabelJa(visualLabel));
      if (cand) return cand;
    }
    var explicit = String(node.display_label || "").trim();
    if (explicit) {
      cand = lsGraphStripInternalIds(explicit);
      if (cand) return cand;
    }
    cand = lsGraphOperationSemanticLabel(node);
    if (cand) return cand;
    cand = lsGraphStripInternalIds(lsGraphFullDisplayLabel(node));
    if (cand) return cand;
    cand = lsGraphStripInternalIds(lsGraphMainStageLabel(node));
    if (cand) return cand;
    cand = lsGraphStripInternalIds(lsGraphOperationLabelJa(lsGraphHumanizeOperation(node.operation)));
    return cand || "（無題）";
  }

  // Prefix a warning icon for fallback / inferred nodes so they are not mistaken
  // for confirmed, source-backed theory operations (issue #302).
  // Issue #337: prefer visual_label (short), translate to Japanese.
  // Issue #447: route through lsGraphSemanticLabel so no internal ID can leak.
  function lsGraphNodeDisplayLabel(node, id) {
    var label = lsWrapGraphLabel(lsGraphSemanticLabel(node) || id);
    return lsGraphNodeIsFallback(node) ? "⚠ " + label : label;
  }

  function lsGraphLayerLabel(layer) {
    var labels = {
      main: "主グラフ（上位理論構成）",
      equation_detail: "式の詳細",
      debug: "要確認 / 推論層",
    };
    return labels[String(layer || "main").toLowerCase()] || layer || "主グラフ";
  }

  function lsGraphLayerLinkageHtml(node) {
    var html = "";
    if (node.representative_component_id) {
      html += '<div class="ls-graph-detail-link"><span>代表Component</span> ' +
        escHtml(node.representative_component_id) + '</div>';
    }
    var linkedComponents = node.linked_component_ids || [];
    if (linkedComponents.length) {
      html += '<div class="ls-graph-detail-link"><span>関連Component</span> ' +
        escHtml(String(linkedComponents.length)) + ' 件</div>';
    }
    var members = node.member_component_ids || [];
    if (members.length) {
      html += '<div class="ls-graph-detail-link"><span>式ステップ</span> ' +
        escHtml(String(members.length)) + ' 件を集約</div>';
    }
    if (node.parent_component_id) {
      html += '<div class="ls-graph-detail-link"><span>所属</span> ' +
        escHtml(node.parent_component_id) + '</div>';
    }
    return html;
  }

  function lsGraphSourceBackingLabel(status) {
    var labels = {
      source_backed: "出典あり",
      partially_source_backed: "部分的に出典あり",
      inferred: "推論",
      review_required: "要確認",
    };
    return labels[String(status || "").toLowerCase()] || status || "";
  }

  // review_reasons 語彙の日本語表示（正本の語彙は
  // src/episteme_graph/agents/component_graph/schema.py::REVIEW_REASONS）。
  // 「未紐付け」系の内部語（atomic claim / evidence / equation）をそのまま出すと、
  // 解析が何を取れていないかの事実が「結線に失敗した不具合」に読めるため、何が
  // 特定できていないかを平易に述べる（学習者向けの平易化は
  // backend/core/discuss/opening.py 側が別に持つ）。未知コードはコードのまま出す
  // （情報を落とさない）。
  function lsGraphReviewReasonLabel(reason) {
    var labels = {
      missing_atomic_claim: "根拠となる最小の主張が未特定",
      missing_evidence_link: "原文の該当箇所が未特定",
      missing_equation_link: "関係する式が未特定",
      missing_derivation_link: "導出の過程が未特定",
      equation_needs_math_review: "数式の確認が必要",
      edge_not_source_backed: "関係の出典が未確認",
      fallback_or_inferred_node: "解析が推定で補った箇所",
      source_span_missing: "原文の位置が未特定",
      generic_operation: "操作の種類が一般的なまま",
      orphan_detail_node: "主グラフの集約先が未対応",
      empty_main_node: "集約された式ステップがない",
    };
    return labels[String(reason || "")] || reason || "";
  }

  // Issue #319: main-layer TheoryOperationNode labels must be short stage names
  // only. Backend re-normalizes stored graphs, but guard client-side too so a
  // stale graph never shows "Theory basis: Eq. (2.7) ..." as a visual label.
  var LS_MAIN_STAGE_LABELS = [
    "Theory basis",
    "Observation model",
    "Observable construction",
    "Equation system",
    "Elimination",
    "Consistency relation",
    "Diagnostic / application",
  ];

  function lsGraphMainStageLabel(node) {
    var label = String((node && (node.label || node.name)) || "");
    var ctype = String((node && (node.component_type || node.type)) || "");
    // Issue #447: shorten "<Stage>: <long text>" -> "<Stage>" for ALL operation
    // nodes (TheoryOperationNode / EquationOperationNode, or any node carrying an
    // operation), not just the main layer.
    var isOperationNode = /OperationNode$/.test(ctype) ||
      String((node && node.operation) || "").trim() !== "";
    if (!isOperationNode) return label;
    // "<Stage>: <long text>" -> "<Stage>".
    var colon = label.indexOf(":");
    if (colon >= 0) {
      var head = label.slice(0, colon).trim();
      for (var i = 0; i < LS_MAIN_STAGE_LABELS.length; i++) {
        if (head.toLowerCase() === LS_MAIN_STAGE_LABELS[i].toLowerCase()) return LS_MAIN_STAGE_LABELS[i];
      }
    }
    for (var j = 0; j < LS_MAIN_STAGE_LABELS.length; j++) {
      if (label.toLowerCase() === LS_MAIN_STAGE_LABELS[j].toLowerCase()) return LS_MAIN_STAGE_LABELS[j];
    }
    return label;
  }

  function lsGraphFullDisplayLabel(node) {
    if (!node) return "";
    var explicit = String(node.display_label || "").trim();
    if (explicit) return explicit;
    var stage = lsGraphMainStageLabel(node);
    var object = String(node.theory_object || "").trim();
    if (!object) return stage || node.label || node.name || "";
    if (!stage || object.toLowerCase() === String(stage).toLowerCase()) return object;
    return stage + ": " + object;
  }

  function lsGraphNodeTooltip(node) {
    var parts = [];
    // Issue #448: show the user-facing role name, never the internal *Node type.
    parts.push(lsGraphRoleLabel(node));
    if (node.is_thesis_anchor) parts.push("★ 主張の到達点");
    var backing = lsGraphSourceBackingLabel(node.source_backing_status);
    if (backing) parts.push(backing);
    var reasons = (node.review_reasons || []).map(lsGraphReviewReasonLabel);
    if (reasons.length) parts.push(reasons.join(" / "));
    return parts.join("\n");
  }

  function lsGraphDisplayEdges(edges) {
    var byPair = {};
    (edges || []).forEach(function (edge, index) {
      var source = edge.source_component_id || edge.source || edge.from;
      var target = edge.target_component_id || edge.target || edge.to;
      if (!source || !target) return;
      var key = source + "->" + target;
      var current = byPair[key];
      if (!current || lsGraphRelationPriority(edge) > lsGraphRelationPriority(current)) {
        byPair[key] = Object.assign({}, edge, { edge_id: edge.edge_id || ("edge-" + index) });
      }
    });
    return Object.keys(byPair).map(function (key) { return byPair[key]; });
  }

  // ---------------------------------------------------------------------------
  // 層状レイアウト（graph_dialogue_review_design.md GR8 — グラフレビューと共有）
  //
  // 旧実装は「ラベルの語彙から初期段を決め、辺で伝播させる段に Math.min(4, …) の
  // 上限を掛ける」方式だった。上位理論構成のラベルは語彙上ほとんどが relation に
  // 落ちて全ノードが同じ段から始まり、さらに深さが 4 で頭打ちになるため、数十個の
  // ノードが一段に横並びになって構造が読めなくなっていた（= 一直線に並ぶ）。
  //
  // 現実装は構造（辺）だけから段を決める:
  //   1. 弱い辺（UNCERTAIN_DUE_TO / RELATED_TO）は段の決定に使わず、並び順にだけ使う
  //   2. 後退辺を落として DAG にし、最長路で段を決める（深さに上限を置かない）
  //   3. 段内の並びはバリセンタ法で辺の交差を減らす（初期順は display_order / 出現順）
  //   4. 連結成分ごとにまとめ、成分は横に並べる（別々の導出チェーンを重ねない）
  //   5. 辺を持たないノードは格子状にまとめる（横一列に伸ばさない）
  // 特定分野・特定論文の語彙は使わない（domain-independent）。
  // ---------------------------------------------------------------------------
  var LS_GRAPH_LAYOUT = {
    rowGap: 190,       // 段の間隔（ノード高 + 辺ラベルの余白）
    nodeGap: 48,       // 同じ段のノード間の余白
    componentGap: 150, // 連結成分の間の余白
    charWidth: 8.4,    // ラベル1文字あたりの概算幅（幅の見積りにだけ使う）
    minWidth: 120,
    maxWidth: 260,
    sweeps: 4,         // バリセンタ法の往復回数
  };

  // 段の決定に使わない辺（向きが構造の前後関係を表さない関係）。
  function lsGraphWeakRelation(edge) {
    var relation = String((edge && (edge.relation || edge.edge_type || edge.type)) || "").toUpperCase();
    return relation === "UNCERTAIN_DUE_TO" || relation === "RELATED_TO";
  }

  // ノード幅の概算（vis の box はラベルに合わせて伸びる）。重なりを避けるためだけの
  // 見積りで、描画そのものには使わない。
  function lsGraphNodeWidthHint(node, id) {
    var label = String(lsGraphNodeDisplayLabel(node, id) || id || "");
    var longest = label.split("\n").reduce(function (max, line) {
      return Math.max(max, line.length);
    }, 0);
    return Math.min(
      LS_GRAPH_LAYOUT.maxWidth,
      Math.max(LS_GRAPH_LAYOUT.minWidth, (longest * LS_GRAPH_LAYOUT.charWidth) + 40)
    );
  }

  // 後退辺を落として DAG にし、最長路で段を決める。循環があっても止まらない。
  // 返り値: { ranks: {id: 段}, edges: [{from, to}] }（edges は後退辺を除いたもの）
  function lsGraphRankNodes(ids, strongEdges) {
    var outgoing = {};
    ids.forEach(function (id) { outgoing[id] = []; });
    strongEdges.forEach(function (edge) { outgoing[edge.from].push(edge.to); });

    // 反復 DFS（再帰しない = 深いチェーンでもスタックを溢れさせない）。
    // 探索中（state=1）のノードへ戻る辺が後退辺で、これだけを落とす。
    var visitState = {};  // 未訪問 = undefined / 1 = 探索中 / 2 = 完了
    var acyclic = [];
    ids.forEach(function (root) {
      if (visitState[root]) return;
      visitState[root] = 1;
      var stack = [{ id: root, next: 0 }];
      while (stack.length) {
        var frame = stack[stack.length - 1];
        var children = outgoing[frame.id];
        if (frame.next >= children.length) {
          visitState[frame.id] = 2;
          stack.pop();
          continue;
        }
        var child = children[frame.next];
        frame.next += 1;
        if (visitState[child] === 1) continue; // 後退辺
        acyclic.push({ from: frame.id, to: child });
        if (!visitState[child]) {
          visitState[child] = 1;
          stack.push({ id: child, next: 0 });
        }
      }
    });

    var indegree = {};
    var dag = {};
    ids.forEach(function (id) { indegree[id] = 0; dag[id] = []; });
    acyclic.forEach(function (edge) {
      dag[edge.from].push(edge.to);
      indegree[edge.to] += 1;
    });

    var ranks = {};
    var queue = [];
    ids.forEach(function (id) {
      ranks[id] = 0;
      if (!indegree[id]) queue.push(id);
    });
    for (var head = 0; head < queue.length; head += 1) {
      var id = queue[head];
      dag[id].forEach(function (child) {
        if (ranks[child] < ranks[id] + 1) ranks[child] = ranks[id] + 1;
        indegree[child] -= 1;
        if (!indegree[child]) queue.push(child);
      });
    }
    return { ranks: ranks, edges: acyclic };
  }

  // 連結成分（弱い辺も含めた無向の連結）。成分ごとに離して置く。
  function lsGraphConnectedComponents(ids, adjacency) {
    var seen = {};
    var components = [];
    ids.forEach(function (root) {
      if (seen[root]) return;
      seen[root] = true;
      var queue = [root];
      var members = [];
      for (var head = 0; head < queue.length; head += 1) {
        var id = queue[head];
        members.push(id);
        (adjacency[id] || []).forEach(function (next) {
          if (seen[next]) return;
          seen[next] = true;
          queue.push(next);
        });
      }
      components.push(members);
    });
    return components;
  }

  // バリセンタ法の1掃き。隣接段の相手の平均位置で並べ替える（相手がいないノードは
  // 現在の位置を保つ = 並びを壊さない）。
  function lsGraphSweepLayers(layers, neighbors, downward) {
    var indexOf = {};
    layers.forEach(function (layer) {
      layer.forEach(function (id, i) { indexOf[id] = i; });
    });
    var order = [];
    for (var i = 0; i < layers.length; i += 1) order.push(i);
    if (!downward) order.reverse();
    order.forEach(function (li) {
      var decorated = layers[li].map(function (id, i) {
        var linked = (neighbors[id] || []).filter(function (other) {
          return indexOf[other] !== undefined;
        });
        var key = i;
        if (linked.length) {
          key = linked.reduce(function (sum, other) { return sum + indexOf[other]; }, 0) / linked.length;
        }
        return { id: id, key: key, seq: i };
      });
      decorated.sort(function (a, b) { return (a.key - b.key) || (a.seq - b.seq); });
      layers[li] = decorated.map(function (d) { return d.id; });
      layers[li].forEach(function (id, i) { indexOf[id] = i; });
    });
  }

  function lsGraphLayoutPositions(nodes, edges) {
    var ids = [];
    var nodeById = {};
    var orderIndex = {};
    (nodes || []).forEach(function (node, index) {
      var id = lsGraphNodeId(node) || ("node-" + index);
      if (nodeById[id]) return; // 同じ id は先勝ち（重複で段が壊れない）
      ids.push(id);
      nodeById[id] = node;
      var declared = Number(node && node.display_order);
      orderIndex[id] = isFinite(declared) ? declared : index;
    });
    if (!ids.length) return {};

    var strongEdges = [];
    var adjacency = {};
    var linked = {};
    ids.forEach(function (id) { adjacency[id] = []; });
    (edges || []).forEach(function (edge) {
      var source = edge.source_component_id || edge.source || edge.from;
      var target = edge.target_component_id || edge.target || edge.to;
      if (!nodeById[source] || !nodeById[target] || source === target) return;
      adjacency[source].push(target);
      adjacency[target].push(source);
      linked[source] = true;
      linked[target] = true;
      if (!lsGraphWeakRelation(edge)) strongEdges.push({ from: source, to: target });
    });

    var ranked = lsGraphRankNodes(ids, strongEdges);
    var ranks = ranked.ranks;
    var predecessors = {};
    var successors = {};
    ids.forEach(function (id) { predecessors[id] = []; successors[id] = []; });
    ranked.edges.forEach(function (edge) {
      successors[edge.from].push(edge.to);
      predecessors[edge.to].push(edge.from);
    });

    var positions = {};
    var components = lsGraphConnectedComponents(ids, adjacency).filter(function (members) {
      return members.length > 1 || linked[members[0]];
    });
    var isolated = ids.filter(function (id) { return !linked[id]; });
    // 成分は「最初に現れたノード」の順に左から並べる（決定論的）。
    var firstIndexOf = function (members) {
      return members.reduce(function (min, id) { return Math.min(min, orderIndex[id]); }, Infinity);
    };
    components.sort(function (a, b) { return firstIndexOf(a) - firstIndexOf(b); });

    var offsetX = 0;
    components.forEach(function (members) {
      var layers = [];
      var depth = 0;
      members.forEach(function (id) { depth = Math.max(depth, ranks[id] || 0); });
      for (var r = 0; r <= depth; r += 1) layers.push([]);
      members.forEach(function (id) { layers[ranks[id] || 0].push(id); });
      layers.forEach(function (layer) {
        layer.sort(function (a, b) { return orderIndex[a] - orderIndex[b]; });
      });
      for (var pass = 0; pass < LS_GRAPH_LAYOUT.sweeps; pass += 1) {
        lsGraphSweepLayers(layers, predecessors, true);
        lsGraphSweepLayers(layers, successors, false);
      }
      var widths = layers.map(function (layer) {
        return layer.reduce(function (sum, id, i) {
          return sum + lsGraphNodeWidthHint(nodeById[id], id) + (i ? LS_GRAPH_LAYOUT.nodeGap : 0);
        }, 0);
      });
      var componentWidth = widths.reduce(function (max, w) { return Math.max(max, w); }, 0);
      layers.forEach(function (layer, r) {
        var cursor = offsetX + ((componentWidth - widths[r]) / 2);
        layer.forEach(function (id) {
          var width = lsGraphNodeWidthHint(nodeById[id], id);
          positions[id] = {
            x: Math.round(cursor + (width / 2)),
            y: r * LS_GRAPH_LAYOUT.rowGap,
          };
          cursor += width + LS_GRAPH_LAYOUT.nodeGap;
        });
      });
      offsetX += componentWidth + LS_GRAPH_LAYOUT.componentGap;
    });

    // 辺を持たないノードは格子に畳む（横一列に伸ばして「一直線」に戻さない）。
    if (isolated.length) {
      isolated.sort(function (a, b) { return orderIndex[a] - orderIndex[b]; });
      var columns = Math.max(1, Math.ceil(Math.sqrt(isolated.length)));
      var cellWidth = isolated.reduce(function (max, id) {
        return Math.max(max, lsGraphNodeWidthHint(nodeById[id], id));
      }, 0) + LS_GRAPH_LAYOUT.nodeGap;
      isolated.forEach(function (id, i) {
        positions[id] = {
          x: Math.round(offsetX + ((i % columns) * cellWidth) + (cellWidth / 2)),
          y: Math.floor(i / columns) * LS_GRAPH_LAYOUT.rowGap,
        };
      });
      offsetX += (columns * cellWidth) + LS_GRAPH_LAYOUT.componentGap;
    }

    // 全体を原点まわりへ寄せる（初期の fit が偏らない）。
    var shift = Math.round((offsetX - LS_GRAPH_LAYOUT.componentGap) / 2);
    ids.forEach(function (id) {
      if (positions[id]) positions[id].x -= shift;
    });
    return positions;
  }

  function lsGraphRelationPriority(edge) {
    var relation = String((edge && (edge.relation || edge.edge_type || edge.type)) || "").toUpperCase();
    if (relation === "DIAGNOSES" || relation === "COMPARES") return 6;
    if (relation === "DERIVES" || relation === "ELIMINATES_BIAS" || relation === "ELIMINATES" || relation === "SOLVES") return 5;
    if (relation === "FEEDS_EQUATION_SYSTEM" || relation === "LINEARIZES" || relation === "DEFINES" || relation === "CONSTRUCTS" || relation === "NORMALIZES") return 4;
    if (relation === "REQUIRES") return 5;
    if (relation === "PRODUCES_FOR" || relation === "ENABLES" || relation === "SUPPORTS" || relation === "SUBSTITUTES" || relation === "APPROXIMATES") return 4;
    if (relation === "UNCERTAIN_DUE_TO") return 3;
    if (relation === "QUALIFIES" || relation === "CHECKED_BY" || relation === "CONSTRAINS") return 2;
    if (relation === "TRANSFORMS" || relation === "FEEDS" || relation === "REQUIRES_REVIEW") return 1;
    return 1;
  }

  function lsGraphEdgeLabel(relation) {
    var key = String(relation || "").toUpperCase();
    var labels = {
      REQUIRES: "依存",
      PRODUCES_FOR: "生成",
      ENABLES: "支持",
      SUPPORTS: "支持",
      UNCERTAIN_DUE_TO: "不確実性",
      RELATED_TO: "関連",
      QUALIFIES: "限定",
      CHECKED_BY: "検証",
      CONFLICTS_WITH: "矛盾",
      INHIBITS: "抑制",
      DEFINES: "定義",
      FEEDS_EQUATION_SYSTEM: "式系へ",
      LINEARIZES: "線形化",
      ELIMINATES_BIAS: "バイアス消去",
      DERIVES: "導出",
      CONSTRAINS: "制約",
      DIAGNOSES: "診断",
      REQUIRES_REVIEW: "要確認",
      CONSTRUCTS: "構成",
      NORMALIZES: "正規化",
      SOLVES: "求解",
      SUBSTITUTES: "代入",
      ELIMINATES: "消去",
      APPROXIMATES: "近似",
      TRANSFORMS: "変換",
      COMPARES: "比較",
      FEEDS: "入力",
    };
    return labels[key] || key;
  }

  // Issue #451: normalised edge polarity from the `polarity` field (not the label).
  // "-" = inhibits/negates, "+" = promotes/holds, "" = non-polar.
  function lsGraphEdgePolarity(edge) {
    var p = String((edge && edge.polarity) || "").trim();
    if (p === "-") return "-";
    if (p === "+") return "+";
    return "";
  }

  function lsGraphEdgeDashed(edge) {
    var status = String((edge && edge.support_status) || "").toLowerCase();
    var relation = String((edge && (edge.relation || edge.edge_type || edge.type)) || "").toLowerCase();
    var review = String((edge && edge.review_status) || "").toLowerCase();
    var backing = String((edge && edge.source_backing_status) || "").toLowerCase();
    // Negative polarity is always rendered dashed so it reads differently from
    // positive / non-polar edges (issue #451).
    if (lsGraphEdgePolarity(edge) === "-") return true;
    if (review === "review_required") return true;
    if (backing === "review_required" || backing === "inferred") return true;
    return /llm|related|qualifies|conflicts|inhibits|uncertain/.test(status + " " + relation);
  }

  function lsGraphEdgeColor(edge) {
    // Issue #451: negative-polarity edges take a distinct crimson hue so they are
    // visually separable from positive / non-polar relations, based on the field.
    if (lsGraphEdgePolarity(edge) === "-") return "#dc2626";
    var relation = String((edge && (edge.relation || edge.edge_type || edge.type)) || "").toUpperCase();
    if (relation === "DIAGNOSES" || relation === "COMPARES") return "#7c3aed";
    if (relation === "DERIVES" || relation === "ELIMINATES_BIAS" || relation === "ELIMINATES" || relation === "SOLVES") return "#2563eb";
    if (relation === "FEEDS_EQUATION_SYSTEM" || relation === "LINEARIZES" || relation === "CONSTRUCTS" || relation === "NORMALIZES" || relation === "SUBSTITUTES" || relation === "APPROXIMATES") return "#0891b2";
    if (relation === "UNCERTAIN_DUE_TO") return "#f97316";
    if (relation === "CONFLICTS_WITH" || relation === "INHIBITS") return "#ef4444";
    if (relation === "CHECKED_BY" || relation === "QUALIFIES" || relation === "CONSTRAINS") return "#84cc16";
    if (relation === "DEFINES") return "#22c55e";
    if (relation === "RELATED_TO") return "#f97316";
    if (relation === "TRANSFORMS" || relation === "FEEDS" || relation === "REQUIRES_REVIEW") return "#94a3b8";
    return "#94a3b8";
  }

  function lsLoadComponentGraph(documentId, forceRender) {
    if (!documentId) return;
    lsState.graphLoading = true;
    lsSetPanelStatus("ls-graph-status", "読み込み中...", "info");
    apiFetch("/admin/documents/" + encodeURIComponent(documentId) + "/component-graph")
      .then(function (res) {
        if (!res.ok) throw new Error("Graphの読み込みに失敗しました");
        return res.json();
      })
      .then(function (graph) {
        lsState.graphByDocument[documentId] = graph;
        lsGraphNodeContextCache = {}; // 再読込でノード文脈のキャッシュを捨てる
        lsSetPanelStatus("ls-graph-status", "更新しました", "success");
        if (forceRender || lsState.view === "graph") lsRenderWorkspace();
        lsRenderChunkList();
      })
      .catch(function (err) {
        lsSetPanelStatus("ls-graph-status", err.message || "読み込みに失敗しました", "error");
      })
      .finally(function () {
        lsState.graphLoading = false;
      });
  }

  function lsExtractTheoryComponents(chunkId) {
    lsState.theoryLoading = true;
    lsSetTheoryStatus("抽出中...", "info");
    lsRenderTheoryPanel(lsGetSelectedChunk());
    apiFetch("/admin/chunks/" + chunkId + "/theory-components/extract", {
      method: "POST",
      body: JSON.stringify({ force: true, use_llm: true }),
    })
      .then(function (res) {
        if (!res.ok) throw new Error("論理要素候補の抽出に失敗しました");
        return res.json();
      })
      .then(function (data) {
        lsState.componentsByChunk[chunkId] = data.components || [];
        lsSetTheoryStatus((data.components && data.components.length) ? "抽出しました" : "候補は見つかりませんでした", "success");
        lsRenderWorkspace();
        lsRenderChunkList();
      })
      .catch(function (err) {
        lsSetTheoryStatus(err.message || "抽出に失敗しました", "error");
      })
      .finally(function () {
        lsState.theoryLoading = false;
        lsRenderTheoryPanel(lsGetSelectedChunk());
      });
  }

  function lsUpdateTheoryInState(component) {
    var chunkId = component.primary_chunk_id || lsState.selectedChunkId;
    if (!chunkId) return;
    var list = lsState.componentsByChunk[chunkId] || [];
    var found = false;
    for (var i = 0; i < list.length; i++) {
      if (list[i].id === component.id) {
        list[i] = component;
        found = true;
        break;
      }
    }
    if (!found) list.unshift(component);
    lsState.componentsByChunk[chunkId] = list;
  }

  function lsSaveTheoryComponent(component, patch) {
    var payload = Object.assign({}, component, patch || {});
    delete payload.id;
    delete payload.course_id;
    delete payload.primary_chunk_id;
    delete payload.validation_warnings;
    delete payload.created_at;
    delete payload.updated_at;
    lsSetTheoryStatus("保存中...", "info");
    apiFetch("/admin/theory-components/" + component.id, {
      method: "PUT",
      body: JSON.stringify(payload),
    })
      .then(function (res) {
        if (!res.ok) {
          return res.json().then(function (body) {
            throw new Error(body && body.detail ? JSON.stringify(body.detail) : "保存に失敗しました");
          }, function () {
            throw new Error("保存に失敗しました");
          });
        }
        return res.json();
      })
      .then(function (saved) {
        lsUpdateTheoryInState(saved);
        lsSetTheoryStatus(saved.status === "teacher_reviewed" ? "承認しました" : "保存しました", "success");
        lsRenderWorkspace();
        lsRenderChunkList();
      })
      .catch(function (err) {
        lsSetTheoryStatus(err.message || "保存に失敗しました", "error");
      });
  }

  function lsPersistTheoryComponent(component) {
    var payload = lsNormalizeTheoryRefs(Object.assign({}, component));
    delete payload.id;
    delete payload.course_id;
    delete payload.primary_chunk_id;
    delete payload.validation_warnings;
    delete payload.created_at;
    delete payload.updated_at;
    return apiFetch("/admin/theory-components/" + component.id, {
      method: "PUT",
      body: JSON.stringify(payload),
    })
      .then(function (res) {
        if (!res.ok) {
          return res.json().then(function (body) {
            throw new Error(body && body.detail ? JSON.stringify(body.detail) : "保存に失敗しました");
          }, function () {
            throw new Error("保存に失敗しました");
          });
        }
        return res.json();
      });
  }

  function lsNormalizeTheoryRefs(component) {
    var chunk = lsGetSelectedChunk();
    var chunkId = (chunk && chunk.chunk_id) || lsState.selectedChunkId || "";
    function normalizeRef(ref) {
      ref = Object.assign({}, ref || {});
      if (!ref.chunk_id && chunkId) ref.chunk_id = chunkId;
      if (ref.page_start === undefined && chunk && chunk.page_start) ref.page_start = chunk.page_start;
      if (ref.page_end === undefined && chunk && chunk.page_end) ref.page_end = chunk.page_end;
      return ref;
    }
    function normalizeItems(items) {
      return (items || []).map(function (item) {
        item = Object.assign({}, item || {});
        if (item.source_refs && item.source_refs.length) {
          item.source_refs = item.source_refs.map(normalizeRef);
        }
        return item;
      });
    }
    component.source_chunks = (component.source_chunks || []).map(normalizeRef);
    ["inputs", "outputs", "preconditions", "constraints", "invalid_conditions", "dependencies"].forEach(function (field) {
      component[field] = normalizeItems(component[field]);
    });
    return component;
  }

  function lsRejectTheoryComponent(component) {
    lsSetTheoryStatus("却下中...", "info");
    apiFetch("/admin/theory-components/" + component.id + "/reject", {
      method: "POST",
      body: "{}",
    })
      .then(function (res) {
        if (!res.ok) throw new Error("却下に失敗しました");
        return res.json();
      })
      .then(function (saved) {
        lsUpdateTheoryInState(saved);
        lsSetTheoryStatus("却下しました", "success");
        lsRenderWorkspace();
        lsRenderChunkList();
      })
      .catch(function (err) {
        lsSetTheoryStatus(err.message || "却下に失敗しました", "error");
      });
  }

  // === 承認・共有レイヤー(C層) UI ==========================================

  function lsEnsureEndorseStyles() {
    if (document.getElementById("ls-endorse-styles")) return;
    var style = document.createElement("style");
    style.id = "ls-endorse-styles";
    style.textContent =
      ".ls-endorse-overlay{position:fixed;inset:0;background:rgba(0,0,0,.45);z-index:9999;display:flex;align-items:flex-start;justify-content:center;overflow:auto;padding:32px 12px;}" +
      ".ls-endorse-modal{background:#fff;max-width:820px;width:100%;border-radius:8px;padding:20px;box-shadow:0 8px 32px rgba(0,0,0,.3);}" +
      ".ls-endorse-modal h3{margin:0 0 4px;} .ls-endorse-modal .ls-endorse-sub{color:#666;font-size:12px;margin-bottom:12px;}" +
      ".ls-exp-card{border:1px solid #ddd;border-radius:6px;padding:12px;margin-bottom:10px;}" +
      ".ls-exp-card.kind-standard{border-left:4px solid #3b82f6;} .ls-exp-card.kind-personal{border-left:4px solid #10b981;}" +
      ".ls-exp-head{display:flex;justify-content:space-between;align-items:center;gap:8px;}" +
      ".ls-exp-badge{font-size:11px;padding:2px 8px;border-radius:10px;background:#eef;}" +
      ".ls-exp-label{font-size:12px;color:#0a7;} .ls-exp-body{white-space:pre-wrap;margin:6px 0;font-size:13px;}" +
      ".ls-exp-controls{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin-top:8px;}" +
      ".ls-exp-controls input,.ls-exp-controls select{font-size:12px;padding:3px 6px;}" +
      ".ls-endorse-form{border-top:1px solid #eee;margin-top:12px;padding-top:12px;}" +
      ".ls-endorse-form textarea,.ls-endorse-form input{width:100%;margin:3px 0;font-size:13px;padding:4px;box-sizing:border-box;}" +
      ".ls-endorse-status{font-size:12px;margin:6px 0;min-height:16px;}" +
      ".ls-exp-backing{margin-top:6px;font-size:12px;}" +
      ".ls-exp-claim-row{display:flex;align-items:center;gap:6px;margin:3px 0;flex-wrap:wrap;}" +
      ".ls-exp-claim-row .admin-action-btn{font-size:11px;padding:2px 8px;}" +
      ".ls-exp-claim-state{font-size:11px;color:#666;}" +
      ".ls-exp-claim-confirmed .ls-exp-claim-state{color:#0a7;}" +
      ".ls-exp-claim-rejected{opacity:.7;}" +
      ".ls-exp-endorsers{margin-top:6px;font-size:12px;}" +
      ".ls-exp-endorsers summary{cursor:pointer;color:#555;}" +
      ".ls-exp-endorser-row{margin:2px 0 2px 12px;}" +
      // ls-settings-modal と同じ罠 (Issue #491): display:flex が [hidden] を上書きするため
      // [hidden] 時の display:none を明示する。
      ".ls-exp-cite-area{margin-top:6px;font-size:12px;display:flex;align-items:center;gap:6px;flex-wrap:wrap;}" +
      ".ls-exp-cite-area[hidden]{display:none;}";
    document.head.appendChild(style);
  }

  function lsCloseEndorseModal() {
    var ov = document.getElementById("ls-endorse-overlay");
    if (ov && ov.parentNode) ov.parentNode.removeChild(ov);
  }

  function lsSetEndorseStatus(msg, kind) {
    var el = document.getElementById("ls-endorse-status");
    if (!el) return;
    el.textContent = msg || "";
    el.style.color = kind === "error" ? "#c00" : kind === "success" ? "#0a7" : "#666";
  }

  // IK-0924: 説明カードの 2 軸（学生への公開 = 査読 / 教員の支持）を別の語で言う。
  // 正本は backend/core/label_vocab.py の EXPLANATION_* 表（逐語ミラー。
  // test_share_round25_explanations.py が一致を固定）。
  var EXPLANATION_AXIS_LABELS = {
    review: "学生への公開",
    support: "教員の支持",
    citation: "引用"
  };
  var EXPLANATION_REVIEW_STATUS_LABELS = {
    teacher_approved: "公開可（査読済み）",
    teacher_review_required: "査読待ち",
    needs_revision: "要修正（公開しない）",
    rejected: "却下（公開しない）"
  };
  var EXPLANATION_ACTION_LABELS = {
    approve: "学生に公開してよいと査読する",
    endorse: "支持する",
    revoke: "支持を取り消す",
    second_review: "もう一人の査読者として査読する"
  };
  var EXPLANATION_SUPPORT_LEVEL_LABELS = {
    provisional: "暫定の支持",
    endorsed: "支持",
    strong: "強い支持"
  };

  function lsExpLevelSelect(id) {
    return '<select data-exp-level="' + escHtml(id) + '">' +
      '<option value="provisional">' + escHtml(EXPLANATION_SUPPORT_LEVEL_LABELS.provisional) + '</option>' +
      '<option value="endorsed" selected>' + escHtml(EXPLANATION_SUPPORT_LEVEL_LABELS.endorsed) + '</option>' +
      '<option value="strong">' + escHtml(EXPLANATION_SUPPORT_LEVEL_LABELS.strong) + '</option>' +
      '</select>';
  }

  // IK-0924: 引用は件数ではなく、引用先コースの題名・意図・引用者・日時を列挙する。
  function lsRenderExplanationCitations(exp) {
    var items = exp.citations || [];
    if (!items.length) return "";
    var rows = items.map(function (c) {
      var course = c.course_title ? "『" + c.course_title + "』" : "";
      var intent = c.citation_intent_label ? "（" + c.citation_intent_label + "）" : "";
      var who = [c.citer_name || "", (c.cited_at || "").slice(0, 10)].filter(function (v) { return v; }).join("・");
      return '<li>' + escHtml(course + intent) + (who ? ' <span class="ls-theory-muted">' + escHtml(who) + '</span>' : "") + '</li>';
    }).join("");
    return '<div class="ls-exp-citations"><span class="ls-theory-muted">' + escHtml(EXPLANATION_AXIS_LABELS.citation) + ':</span><ul>' + rows + '</ul></div>';
  }

  // 直近に読み込んだ説明バージョンのキャッシュ（claim 紐づけ更新時に
  // 現在の backing_claims 配列を組み立て直すために使う）。
  var lsExplanationCache = {};

  // backing_claims の各要素は dict（claim_id/reason/confidence/confirmed[/status]）
  // または素の claim_id 文字列（後方互換）。dict に正規化する。
  function lsBackingClaimEntry(b) {
    if (typeof b === "string") return { claim_id: b };
    return b || {};
  }

  // claim 紐づけの3状態: confirmed（教員が確定）/ rejected（教員が却下・記録は保持, P4）/
  // candidate（AI候補のまま）。
  function lsBackingClaimState(b) {
    var entry = lsBackingClaimEntry(b);
    if (entry.confirmed) return "confirmed";
    if (entry.status === "rejected") return "rejected";
    return "candidate";
  }

  // N3: claim 紐づけの確定/却下ボタン付き表示。
  // 「claim 紐づけの最終確定は必ず教員」(C層設計原則2) の確定操作を担う。
  function lsRenderBackingClaims(exp) {
    var items = exp.backing_claims || [];
    if (!items.length) return "";
    var rows = items.map(function (b) {
      var entry = lsBackingClaimEntry(b);
      var cid = String(entry.claim_id || "");
      if (!cid) return "";
      var st = lsBackingClaimState(entry);
      var stateLabel = st === "confirmed" ? "✓ 確定" : st === "rejected" ? "却下" : "候補";
      var buttons;
      if (st === "candidate") {
        buttons =
          '<button class="admin-action-btn" data-claim-action="confirm" data-claim-id="' + escHtml(cid) + '">確定</button>' +
          '<button class="admin-action-btn" data-claim-action="reject" data-claim-id="' + escHtml(cid) + '">却下</button>';
      } else {
        // 確定・却下とも可逆（記録は保持したまま候補状態に戻せる）。
        buttons = '<button class="admin-action-btn" data-claim-action="reset" data-claim-id="' + escHtml(cid) + '">候補に戻す</button>';
      }
      var reasonAttr = entry.reason ? ' title="' + escHtml(String(entry.reason)) + '"' : "";
      return '<div class="ls-exp-claim-row ls-exp-claim-' + st + '">' +
        '<span class="ls-theory-ref"' + reasonAttr + '>' + escHtml(cid) + '</span>' +
        '<span class="ls-exp-claim-state">[' + stateLabel + ']</span>' +
        buttons +
        '</div>';
    }).join("");
    return '<div class="ls-exp-backing">' +
      '<div class="ls-theory-muted">根拠claim（AI候補。確定・却下は教員のみ。却下しても記録は保持されます）:</div>' +
      rows +
      '</div>';
  }

  // IK-0960: 標準の説明（部品の要約）の根拠の主張と［根拠を開く］（既存の要素文脈＝深く検討へ）。
  function lsRenderStandardEvidence(exp) {
    if (exp.kind !== "standard") return "";
    var items = exp.evidence_claims || [];
    if (!items.length) {
      return exp.evidence_note ? '<div class="ls-theory-muted ls-exp-evidence-note">' + escHtml(exp.evidence_note) + '</div>' : "";
    }
    var rows = items.map(function (c) {
      return '<li class="ls-exp-evidence-row">' + escHtml(c.text || "") +
        (window.Deliberation
          ? ' <button class="admin-action-btn" data-exp-evidence-open="' + escHtml(c.claim_id || "") + '"' +
            ' data-exp-evidence-doc="' + escHtml(exp.evidence_document_id || "") + '"' +
            ' data-ui-anchor="lecture-studio.explanation-evidence-open">根拠を開く</button>'
          : '') +
        '</li>';
    }).join("");
    return '<div class="ls-exp-evidence"><span class="ls-theory-muted">この説明（部品の要約）の根拠の主張:</span><ul>' + rows + '</ul></div>';
  }

  function lsRenderExplanationCard(exp) {
    var kindLabel = exp.kind === "standard" ? "標準の説明" : ("教員: " + (exp.author_name || "不明"));
    // IK-0924: 学生への公開（査読）と教員の支持を別の語で並べる。
    var reviewLabel = EXPLANATION_REVIEW_STATUS_LABELS[exp.review_status] || EXPLANATION_REVIEW_STATUS_LABELS.teacher_review_required;
    // サーバの事実文（著者だけが変えられる / 著者の支持は数えない / 届く先 / 前の本文への査読）は素通しする。
    // IK-1023 の残り（第 7 波）: 誰がいつ査読したか（サーバの review_line）を届く先の前に出す。
    var notes = [exp.body_note, exp.review_line, exp.delivery_note, exp.support_note].filter(function (v) { return v; });
    var notesHtml = notes.map(function (n) { return '<div class="ls-theory-muted ls-exp-note">' + escHtml(n) + '</div>'; }).join("");
    // IK-0925: 公開・共有の設定は著者（と管理者）だけ。押せない操作を出さない。
    // IK-0984: 標準の説明（著者なし）は論文を編集できる教員も査読できる（can_review）。
    // IK-0985: 査読済みには査読ボタンを出さない。標準の説明は共有の ON / OFF を届く範囲に
    // 使わない（査読者の人数で決まる）ので共有の切り替えを出さない。
    var canReview = exp.can_edit || exp.can_review;
    var editControls = canReview
      ? (exp.review_status !== "teacher_approved"
          ? '<button class="admin-action-btn" data-exp-action="approve">' + escHtml(EXPLANATION_ACTION_LABELS.approve) + '</button>'
          : '') +
        (exp.second_review_available
          ? '<button class="admin-action-btn" data-exp-action="second-review" data-ui-anchor="lecture-studio.explanation-second-review">' + escHtml(EXPLANATION_ACTION_LABELS.second_review) + '</button>'
          : '') +
        // IK-1023: もう一人の査読者（著者以外）には共有の切り替えを出さない（共有は著者だけ）。
        (exp.kind !== "standard" && exp.can_edit
          ? '<button class="admin-action-btn" data-exp-action="share">' + (exp.shared ? "共有OFF" : "共有ON") + '</button>'
          : '')
      : "";
    // サーバが出した事実文はそのまま出す（もう一人の査読者にも「公開・共有の設定は著者だけ」を言う）。
    var editNote = exp.edit_note ? '<div class="ls-theory-muted ls-exp-edit-note">' + escHtml(exp.edit_note) + '</div>' : "";
    return '<div class="ls-exp-card kind-' + escHtml(exp.kind) + '" data-exp-id="' + escHtml(exp.id) + '">' +
      '<div class="ls-exp-head">' +
        '<div><span class="ls-exp-badge">' + escHtml(kindLabel) + '</span> <strong>' + escHtml(exp.title || "(無題)") + '</strong></div>' +
        '<span class="ls-exp-label">' + escHtml(EXPLANATION_AXIS_LABELS.support) + ': ' + escHtml(exp.endorsement_label || "") + '</span>' +
      '</div>' +
      '<div class="ls-exp-body">' + escHtml(exp.body || "") + '</div>' +
      '<div class="ls-theory-muted">' + escHtml(EXPLANATION_AXIS_LABELS.review) + ': ' + escHtml(reviewLabel) + ' / 共有: ' + (exp.shared ? "ON" : "OFF") + '</div>' +
      notesHtml +
      lsRenderExplanationCitations(exp) +
      lsRenderStandardEvidence(exp) +
      lsRenderBackingClaims(exp) +
      // N30: 支持した教員の一覧（名前+専門タグ+段階ラベルのみ。数値スコアは出さない）。
      '<details class="ls-exp-endorsers" data-exp-endorsers="' + escHtml(exp.id) + '">' +
        '<summary>支持した教員の一覧</summary>' +
        '<div class="ls-exp-endorsers-body ls-theory-muted">開くと読み込みます...</div>' +
      '</details>' +
      editNote +
      '<div class="ls-exp-controls">' +
        lsExpLevelSelect(exp.id) +
        '<input type="text" data-exp-tag="' + escHtml(exp.id) + '" placeholder="専門タグ (例: 統計物理)" />' +
        '<button class="admin-action-btn" data-exp-action="endorse">' + escHtml(EXPLANATION_ACTION_LABELS.endorse) + '</button>' +
        // IK-0925: ［支持を取り消す］は本人の有効な支持があるときだけ。
        (exp.my_support
          ? '<button class="admin-action-btn" data-exp-action="revoke">' + escHtml(EXPLANATION_ACTION_LABELS.revoke) + '</button>'
          : '') +
        editControls +
        // IK-1077: 引用できない説明（共有 OFF・著者でない）にはボタンを出さず、サーバの事実文を出す。
        (exp.can_cite === false
          ? ''
          : '<button class="admin-action-btn" data-exp-action="cite">別コースで引用</button>') +
      '</div>' +
      (exp.can_cite === false && exp.cite_note
        ? '<div class="ls-theory-muted ls-exp-cite-note" data-exp-cite-note>' + escHtml(exp.cite_note) + '</div>'
        : '') +
      // N35: 引用先コースのインライン選択エリア（window.prompt の置換）。
      '<div class="ls-exp-cite-area" data-cite-area="' + escHtml(exp.id) + '" hidden></div>' +
      '</div>';
  }

  function lsBindExplanationActions(component) {
    var list = document.getElementById("ls-endorse-list");
    if (!list) return;
    list.querySelectorAll("[data-exp-action]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var card = this.closest(".ls-exp-card");
        var expId = card.getAttribute("data-exp-id");
        var action = this.getAttribute("data-exp-action");
        if (action === "endorse") {
          var level = (card.querySelector("[data-exp-level]") || {}).value || "endorsed";
          var tag = (card.querySelector("[data-exp-tag]") || {}).value || "";
          lsEndorseExplanation(component, expId, { level: level, expertise_tag: tag, note: "" });
        } else if (action === "revoke") {
          lsCallExplanation(component, "/admin/explanations/" + expId + "/endorse", "DELETE", null, "支持を取り消しました");
        } else if (action === "approve" || action === "second-review") {
          // IK-0985: 知らせはサーバの outcome_fact（何が変わり、どこへ届くか）を優先する。
          lsCallExplanation(component, "/admin/explanations/" + expId, "PATCH", { review_status: "teacher_approved" }, "学生に公開してよいと査読しました");
        } else if (action === "share") {
          var turnOn = this.textContent.indexOf("ON") >= 0;
          lsCallExplanation(component, "/admin/explanations/" + expId, "PATCH", { shared: turnOn }, turnOn ? "共有を ON にしました" : "共有を OFF にしました");
        } else if (action === "cite") {
          // N35: コースIDの手入力(window.prompt)ではなく、管理コース一覧からの選択。
          lsOpenCiteSelector(component, expId, card);
        }
      });
    });
    // IK-0960: 根拠の主張を要素文脈（深く検討）で開く。
    list.querySelectorAll("[data-exp-evidence-open]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        if (window.Deliberation) {
          window.Deliberation.openElement("theory_claim", this.getAttribute("data-exp-evidence-open"), {
            documentId: this.getAttribute("data-exp-evidence-doc") || "",
            title: ""
          });
        }
      });
    });
    // N3: claim 紐づけの確定/却下/候補に戻す。
    list.querySelectorAll("[data-claim-action]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var card = this.closest(".ls-exp-card");
        var expId = card.getAttribute("data-exp-id");
        lsSetBackingClaimState(component, expId, this.getAttribute("data-claim-id"), this.getAttribute("data-claim-action"));
      });
    });
    // N30: 承認者一覧は開いたときに一度だけ読み込む。
    list.querySelectorAll("[data-exp-endorsers]").forEach(function (det) {
      det.addEventListener("toggle", function () {
        if (this.open && !this.getAttribute("data-endorsers-loaded")) {
          lsLoadEndorsers(this.getAttribute("data-exp-endorsers"), this);
        }
      });
    });
  }

  // N3: backing_claims 内の1件の状態を更新して PATCH /admin/explanations/{id} を呼ぶ。
  // 却下は行削除ではなく status='rejected' で保持する（P4: 情報を落とさない）。
  function lsSetBackingClaimState(component, expId, claimId, action) {
    var exp = lsExplanationCache[expId];
    if (!exp) {
      lsSetEndorseStatus("説明データが読み込まれていません。再読み込みしてください", "error");
      return;
    }
    var changed = false;
    var updated = (exp.backing_claims || []).map(function (b) {
      var entry = Object.assign({}, lsBackingClaimEntry(b));
      if (String(entry.claim_id || "") !== String(claimId)) return entry;
      changed = true;
      if (action === "confirm") {
        entry.confirmed = true;
        entry.status = "confirmed";
      } else if (action === "reject") {
        entry.confirmed = false;
        entry.status = "rejected";
      } else {
        entry.confirmed = false;
        entry.status = "candidate";
      }
      return entry;
    });
    if (!changed) {
      lsSetEndorseStatus("対象のclaim紐づけが見つかりませんでした", "error");
      return;
    }
    var okMsg = action === "confirm" ? "claim紐づけを確定しました" :
      action === "reject" ? "claim紐づけを却下しました(記録は保持されます)" :
      "claim紐づけを候補に戻しました";
    lsCallExplanation(component, "/admin/explanations/" + expId, "PATCH", { backing_claims: updated }, okMsg);
  }

  function lsEndorseLevelLabel(level) {
    return EXPLANATION_SUPPORT_LEVEL_LABELS[level] || EXPLANATION_SUPPORT_LEVEL_LABELS.endorsed;
  }

  // N30: 個別承認者リスト（名前 + 専門タグ + 段階ラベル）。数値スコアは表示しない。
  function lsLoadEndorsers(expId, detailsEl) {
    var body = detailsEl.querySelector(".ls-exp-endorsers-body");
    if (!body) return;
    body.textContent = "読み込み中...";
    apiFetch("/admin/explanations/" + expId + "/endorsements")
      .then(function (res) {
        if (!res.ok) throw new Error("支持した教員の一覧の取得に失敗しました");
        return res.json();
      })
      .then(function (data) {
        detailsEl.setAttribute("data-endorsers-loaded", "1");
        var items = (data && data.endorsements) || [];
        if (!items.length) {
          body.innerHTML = '<div class="ls-theory-muted">支持した教員はまだいません。</div>';
          return;
        }
        body.innerHTML = items.map(function (en) {
          var name = en.endorser_name || "不明";
          var tag = en.expertise_tag ? "（専門: " + en.expertise_tag + "）" : "";
          // IK-0926: 著者自身の支持はサーバの語（role_label）で印を付ける（人数には数えない）。
          var role = en.role_label ? ' <span class="ls-theory-muted">' + escHtml(en.role_label) + '</span>' : "";
          return '<div class="ls-exp-endorser-row">' + escHtml(name) + escHtml(tag) +
            ' <span class="ls-exp-badge">' + escHtml(lsEndorseLevelLabel(en.level)) + '</span>' + role + '</div>';
        }).join("") + (data.support_note ? '<div class="ls-theory-muted">' + escHtml(data.support_note) + '</div>' : "");
      })
      .catch(function (err) {
        body.textContent = err.message || "支持した教員の一覧の取得に失敗しました";
      });
  }

  // N35: 引用先コースを管理コース一覧から選ぶインラインセレクタ。
  // 引用APIは編集権限(_ensure_editable)を要求するため、owner/editor のコースに絞る。
  function lsOpenCiteSelector(component, expId, card) {
    var area = card.querySelector("[data-cite-area]");
    if (!area) return;
    if (!area.hidden) {
      area.hidden = true;
      area.innerHTML = "";
      return;
    }
    area.hidden = false;
    area.innerHTML = '<span class="ls-theory-muted">コース一覧を読み込み中...</span>';
    apiFetch("/admin/courses")
      .then(function (res) {
        if (!res.ok) throw new Error("コース一覧の取得に失敗しました");
        return res.json();
      })
      .then(function (courses) {
        var options = (courses || []).filter(function (c) {
          if (String(c.id) === String(component.course_id)) return false; // 引用元と同じコースは除外
          return c.role === "owner" || c.role === "editor"; // 引用は編集権限が必要
        });
        if (!options.length) {
          area.innerHTML = '<span class="ls-theory-muted">引用先にできる編集可能な別コースがありません。</span>';
          return;
        }
        // P4-5（knowledge_transfer_design.md §8 / X-7）: 引用の意図（任意）。
        // 既定は「記録しない」— 選ばなければ citation_intent を送らない（NULL = 記録なし）。
        var intentOptions = '<option value="">記録しない</option>' +
          LS_CITATION_INTENT_ORDER.map(function (k) {
            return '<option value="' + escHtml(k) + '">' + escHtml(LS_CITATION_INTENT_LABELS[k]) + '</option>';
          }).join("");
        area.innerHTML = '<span>引用先コース:</span>' +
          '<select data-cite-select>' + options.map(function (c) {
            return '<option value="' + escHtml(c.id) + '">' + escHtml(c.title || c.id) + '</option>';
          }).join("") + '</select>' +
          '<span>引用の意図（任意）:</span>' +
          '<select data-cite-intent data-ui-anchor="lecture-studio.cite-intent">' + intentOptions + '</select>' +
          '<button class="admin-action-btn" data-cite-run>引用する</button>' +
          '<button class="admin-action-btn" data-cite-cancel>キャンセル</button>';
        area.querySelector("[data-cite-run]").addEventListener("click", function () {
          var sel = area.querySelector("[data-cite-select]");
          var target = sel ? sel.value : "";
          if (!target) return;
          var intentSel = area.querySelector("[data-cite-intent]");
          var intent = intentSel ? intentSel.value : "";
          var body = { citing_course_id: target };
          if (intent) body.citation_intent = intent;
          lsCallExplanation(component, "/admin/explanations/" + expId + "/cite", "POST", body, "引用しました");
        });
        area.querySelector("[data-cite-cancel]").addEventListener("click", function () {
          area.hidden = true;
          area.innerHTML = "";
        });
      })
      .catch(function (err) {
        area.innerHTML = '<span class="ls-theory-muted">' + escHtml(err.message || "コース一覧の取得に失敗しました") + '</span>';
      });
  }

  function lsEndorseExplanation(component, expId, payload) {
    lsCallExplanation(component, "/admin/explanations/" + expId + "/endorse", "POST", payload, "支持しました");
  }

  function lsCallExplanation(component, path, method, body, okMsg) {
    lsSetEndorseStatus("処理中...", "info");
    var opts = { method: method };
    if (body) opts.body = JSON.stringify(body);
    apiFetch(path, opts)
      .then(function (res) {
        if (!res.ok) {
          return res.json().then(function (b) { throw new Error(b && b.detail ? (typeof b.detail === "string" ? b.detail : JSON.stringify(b.detail)) : "処理に失敗しました"); }, function () { throw new Error("処理に失敗しました"); });
        }
        return res.json();
      })
      .then(function (data) {
        // IK-0985: サーバの知らせ（方向と届く先）があればそれを出す。
        lsSetEndorseStatus((data && data.outcome_fact) || okMsg || "完了しました", "success");
        lsReloadExplanations(component);
      })
      .catch(function (err) { lsSetEndorseStatus(err.message || "処理に失敗しました", "error"); });
  }

  // IK-0891: 説明 API の応答を読む。失敗時はサーバの detail（日本語の事実文）を投げる。
  // 一覧の X-Explanation-Fact ヘッダ（標準の説明を用意できなかった事実）も控える。
  var lsLastExplanationFact = "";
  function lsResponseJsonOrDetail(res) {
    lsLastExplanationFact = "";
    try {
      var raw = res.headers && res.headers.get ? res.headers.get("X-Explanation-Fact") : "";
      if (raw) lsLastExplanationFact = decodeURIComponent(raw);
    } catch (e) { lsLastExplanationFact = ""; }
    if (res.ok) return res.json();
    return res.json().catch(function () { return {}; }).then(function (body) {
      var detail = body && typeof body.detail === "string" ? body.detail : "";
      throw new Error(detail || "処理に失敗しました");
    });
  }

  function lsReloadExplanations(component) {
    var list = document.getElementById("ls-endorse-list");
    if (!list) return;
    var standardFact = "";
    apiFetch("/admin/theory-components/" + component.id + "/explanations")
      .then(lsResponseJsonOrDetail)
      .then(function (data) {
        var items = data || [];
        lsExplanationCache = {};
        items.forEach(function (it) {
          if (it && it.id) lsExplanationCache[it.id] = it;
        });
        // IK-0891: 標準の説明を用意できなかった事実はサーバの文（X-Explanation-Fact）をそのまま描く。
        standardFact = lsLastExplanationFact;
        var factHtml = standardFact ? '<div class="ls-empty-state">' + escHtml(standardFact) + '</div>' : "";
        // IK-1012 の残り（第 7 波）: 再解析前の部品に付いたままの説明を読み取り専用で開く手。
        if (standardFact && standardFact.indexOf("再解析前の部品に付いたままの説明") !== -1) {
          factHtml += '<div class="ls-exp-stranded">' +
            '<button type="button" class="admin-action-btn" id="ls-exp-stranded-open" data-ui-anchor="lecture-studio.explanation-stranded-open">再解析前の説明を開く（読み取り専用）</button>' +
            '<div id="ls-exp-stranded-list" hidden></div>' +
          '</div>';
        }
        list.innerHTML = factHtml + (items.length ? items.map(lsRenderExplanationCard).join("") : '<div class="ls-empty-state">説明バージョンがありません。</div>');
        lsBindExplanationActions(component);
        lsBindStrandedExplanations(component);
      })
      .catch(function (err) { list.innerHTML = '<div class="ls-empty-state">' + escHtml(err.message || "読み込みに失敗しました") + '</div>'; });
  }

  // IK-1012 の残り: 再解析前の部品に付いたままの説明を読み取り専用で並べる（編集・査読の操作は出さない）。
  // 事実文・案内の文はサーバ（GET .../stranded-explanations の facts と各行の rewrite_note）。
  function lsBindStrandedExplanations(component) {
    var btn = document.getElementById("ls-exp-stranded-open");
    var box = document.getElementById("ls-exp-stranded-list");
    if (!btn || !box) return;
    btn.addEventListener("click", function () {
      if (!box.hidden) { box.hidden = true; return; }
      box.hidden = false;
      box.innerHTML = '<div class="ls-theory-muted">読み込み中...</div>';
      apiFetch("/admin/theory-components/" + component.id + "/stranded-explanations")
        .then(lsResponseJsonOrDetail)
        .then(function (data) {
          var facts = (data && data.facts) || [];
          var items = (data && data.items) || [];
          var html = facts.map(function (f) { return '<div class="ls-theory-muted ls-exp-note">' + escHtml(f) + '</div>'; }).join("");
          html += items.map(function (it) {
            return '<div class="ls-exp-card ls-exp-card-readonly" data-exp-stranded="1">' +
              '<div class="ls-exp-head"><strong>' + escHtml(it.kind_label || "") + '</strong>' +
                (it.title ? ' — ' + escHtml(it.title) : '') + '</div>' +
              '<div class="ls-theory-muted">' + escHtml(it.origin_line || "") + '</div>' +
              '<div class="ls-exp-body">' + escHtml(it.body || "") + '</div>' +
              (it.rewrite_note ? '<div class="ls-theory-muted ls-exp-note">' + escHtml(it.rewrite_note) + '</div>' : '') +
            '</div>';
          }).join("");
          box.innerHTML = html || '<div class="ls-theory-muted">再解析前の部品に付いたままの説明はありません。</div>';
        })
        .catch(function (err) { box.innerHTML = '<div class="ls-theory-muted">' + escHtml(err.message || "読み込みに失敗しました") + '</div>'; });
    });
  }

  function lsAddExplanation(component) {
    var title = (document.getElementById("ls-new-exp-title") || {}).value || "";
    var body = (document.getElementById("ls-new-exp-body") || {}).value || "";
    if (!body.trim()) { lsSetEndorseStatus("説明本文を入力してください", "error"); return; }
    lsSetEndorseStatus("追加中...", "info");
    apiFetch("/admin/theory-components/" + component.id + "/explanations", {
      method: "POST",
      // course_id は書いたコースの出所（IK-0861）。共有 OFF の説明はこのコースの学生にだけ届く。
      body: JSON.stringify({ title: title, body: body, shared: false, course_id: lsState.courseId || "" }),
    })
      .then(lsResponseJsonOrDetail)
      .then(function () {
        document.getElementById("ls-new-exp-title").value = "";
        document.getElementById("ls-new-exp-body").value = "";
        lsSetEndorseStatus("独自解釈を追加しました", "success");
        lsReloadExplanations(component);
      })
      .catch(function (err) { lsSetEndorseStatus(err.message || "追加に失敗しました", "error"); });
  }

  function lsGenerateCandidatesFromQuery(component) {
    var question = (document.getElementById("ls-cand-question") || {}).value || "";
    var answer = (document.getElementById("ls-cand-answer") || {}).value || "";
    if (!answer.trim()) { lsSetEndorseStatus("AI回答本文を入力してください", "error"); return; }
    lsSetEndorseStatus("候補生成中...(AIが理論・概念とclaim候補を抽出します)", "info");
    apiFetch("/admin/theory-components/candidates/from-query", {
      method: "POST",
      body: JSON.stringify({ course_id: component.course_id, question: question, answer_text: answer }),
    })
      .then(function (res) { if (!res.ok) throw new Error("候補生成に失敗しました"); return res.json(); })
      .then(function (data) {
        var n = (data.candidates || []).length;
        lsSetEndorseStatus(n + " 件の候補を生成しました(査読待ち)。claim紐づけは教員が確定してください。", "success");
      })
      .catch(function (err) { lsSetEndorseStatus(err.message || "候補生成に失敗しました", "error"); });
  }

  function lsOpenEndorsementModal(component) {
    lsEnsureEndorseStyles();
    lsCloseEndorseModal();
    var overlay = document.createElement("div");
    overlay.id = "ls-endorse-overlay";
    overlay.className = "ls-endorse-overlay";
    overlay.innerHTML =
      '<div class="ls-endorse-modal">' +
        '<div class="ls-exp-head">' +
          // IK-0924: 見出し・説明文もカードと同じ 2 軸（学生への公開 = 査読 / 教員の支持）で言う。
          '<h3>説明と、その支持・学生への公開 — ' + escHtml(component.name || "無題") + '</h3>' +
          '<button class="admin-action-btn" id="ls-endorse-close">閉じる</button>' +
        '</div>' +
        '<div class="ls-endorse-sub">説明ごとに、学生に公開してよいかの査読（著者が設定）と、ほかの教員の支持を別々に記録します。支持の厚みは段階ラベルで表示します（点数化しません）。</div>' +
        '<div id="ls-endorse-status" class="ls-endorse-status"></div>' +
        '<div id="ls-endorse-list"><div class="ls-empty-state">読み込み中...</div></div>' +
        '<div class="ls-endorse-form">' +
          '<strong>独自解釈を追加</strong>' +
          '<input type="text" id="ls-new-exp-title" placeholder="タイトル (例: 私ならこう説明する)" />' +
          '<textarea id="ls-new-exp-body" rows="3" placeholder="説明本文"></textarea>' +
          '<button class="admin-action-btn" id="ls-add-exp-btn">この説明を追加</button>' +
        '</div>' +
        '<div class="ls-endorse-form">' +
          '<strong>受講者質問からコンポーネント候補を生成 (AI候補→教員確定)</strong>' +
          '<input type="text" id="ls-cand-question" placeholder="受講者の質問" />' +
          '<textarea id="ls-cand-answer" rows="3" placeholder="AI回答本文"></textarea>' +
          '<button class="admin-action-btn" id="ls-gen-cand-btn">候補を生成</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(overlay);
    document.getElementById("ls-endorse-close").addEventListener("click", lsCloseEndorseModal);
    overlay.addEventListener("click", function (e) { if (e.target === overlay) lsCloseEndorseModal(); });
    document.getElementById("ls-add-exp-btn").addEventListener("click", function () { lsAddExplanation(component); });
    document.getElementById("ls-gen-cand-btn").addEventListener("click", function () { lsGenerateCandidatesFromQuery(component); });
    lsReloadExplanations(component);
  }

  function lsInsertTheoryChip(component) {
    var displayEl = document.getElementById("ls-display-text");
    if (!displayEl) return;
    var chip = "[[THEORY:" + component.id + "|" + component.name + "]]";
    var start = displayEl.selectionStart || 0;
    var end = displayEl.selectionEnd || 0;
    var value = displayEl.value || "";
    displayEl.value = value.slice(0, start) + chip + value.slice(end);
    displayEl.selectionStart = displayEl.selectionEnd = start + chip.length;
    displayEl.dispatchEvent(new Event("input"));
    lsState.displayView = "script";
    lsSetTheoryStatus("原稿に挿入しました", "success");
  }

  function lsOpenTheoryDetail(component) {
    var existing = document.getElementById("ls-theory-detail-modal");
    if (existing) existing.remove();
    var policy = component.blackbox_policy || { default_level: "summary", expand_if_unlearned: true };
    var overlay = document.createElement("div");
    overlay.id = "ls-theory-detail-modal";
    overlay.className = "ls-settings-modal";
    overlay.innerHTML =
      '<div class="ls-theory-dialog">' +
        '<div class="ls-settings-head">' +
          '<h3>論理要素</h3>' +
          '<button id="ls-theory-close" class="lecture-chat-close" type="button">&times;</button>' +
        '</div>' +
        '<label class="ls-settings-field"><span>name</span><input id="ls-theory-name" class="ls-settings-select" value="' + escHtml(component.name || "") + '"></label>' +
        '<label class="ls-settings-field"><span>summary</span><textarea id="ls-theory-summary-edit" class="ls-theory-jsonarea">' + escHtml(component.summary || "") + '</textarea></label>' +
        '<label class="ls-settings-field"><span>teacher_notes</span><textarea id="ls-theory-notes-edit" class="ls-theory-jsonarea">' + escHtml(component.teacher_notes || "") + '</textarea></label>' +
        '<div class="ls-settings-field"><span>表示レベル</span><div class="ls-theory-levels">' +
          lsTheoryLevelButton("io_only", "入出力だけ", policy.default_level) +
          lsTheoryLevelButton("summary", "要点", policy.default_level) +
          lsTheoryLevelButton("derivation", "導出", policy.default_level) +
          lsTheoryLevelButton("source", "原典", policy.default_level) +
        '</div></div>' +
        lsTheoryJsonField("inputs", component.inputs) +
        lsTheoryJsonField("outputs", component.outputs) +
        lsTheoryJsonField("preconditions", component.preconditions) +
        lsTheoryJsonField("constraints", component.constraints) +
        lsTheoryJsonField("invalid_conditions", component.invalid_conditions) +
        lsTheoryJsonField("dependencies", component.dependencies) +
        lsTheoryJsonField("source_chunks", component.source_chunks) +
        '<div id="ls-theory-detail-status" class="upload-status" style="display:none"></div>' +
        '<div class="ls-settings-actions">' +
          '<button id="ls-theory-save-draft" class="admin-action-btn" type="button">下書き保存</button>' +
          '<button id="ls-theory-save-candidate" class="admin-action-btn" type="button">候補保存</button>' +
          '<button id="ls-theory-approve-detail" class="admin-action-btn" type="button">承認</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(overlay);
    function close() { overlay.remove(); }
    document.getElementById("ls-theory-close").addEventListener("click", close);
    overlay.addEventListener("click", function (e) { if (e.target === overlay) close(); });
    overlay.querySelectorAll("[data-theory-level]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        overlay.querySelectorAll("[data-theory-level]").forEach(function (b) { b.classList.remove("active"); });
        this.classList.add("active");
      });
    });
    document.getElementById("ls-theory-save-draft").addEventListener("click", function () {
      lsSaveTheoryFromDetail(component, "draft", overlay);
    });
    document.getElementById("ls-theory-save-candidate").addEventListener("click", function () {
      lsSaveTheoryFromDetail(component, "candidate", overlay);
    });
    document.getElementById("ls-theory-approve-detail").addEventListener("click", function () {
      lsSaveTheoryFromDetail(component, "teacher_reviewed", overlay);
    });
  }

  function lsTheoryLevelButton(level, label, current) {
    return '<button class="ls-mini-tab' + (level === current ? " active" : "") + '" type="button" data-theory-level="' + escHtml(level) + '">' + escHtml(label) + '</button>';
  }

  function lsTheoryJsonField(name, value) {
    return '<label class="ls-settings-field"><span>' + escHtml(name) + '</span>' +
      '<textarea class="ls-theory-jsonarea" data-theory-json="' + escHtml(name) + '">' +
      escHtml(JSON.stringify(value || [], null, 2)) + '</textarea></label>';
  }

  function lsSaveTheoryFromDetail(component, status, overlay) {
    var detailStatus = document.getElementById("ls-theory-detail-status");
    function show(msg, type) {
      detailStatus.textContent = msg;
      detailStatus.className = "upload-status upload-status-" + type;
      detailStatus.style.display = "block";
    }
    var payload = Object.assign({}, component);
    payload.name = document.getElementById("ls-theory-name").value.trim();
    payload.summary = document.getElementById("ls-theory-summary-edit").value;
    payload.teacher_notes = document.getElementById("ls-theory-notes-edit").value;
    payload.status = status;
    var activeLevel = overlay.querySelector("[data-theory-level].active");
    payload.blackbox_policy = {
      default_level: activeLevel ? activeLevel.getAttribute("data-theory-level") : "summary",
      expand_if_unlearned: true,
    };
    var failed = false;
    overlay.querySelectorAll("[data-theory-json]").forEach(function (area) {
      if (failed) return;
      try {
        payload[area.getAttribute("data-theory-json")] = JSON.parse(area.value || "[]");
      } catch (e) {
        failed = true;
        show(area.getAttribute("data-theory-json") + " のJSON形式を確認してください", "error");
      }
    });
    if (failed) return;
    show("保存中...", "info");
    lsSaveTheoryComponent(component, payload);
    overlay.remove();
  }

  function lsRenderDisplayPreview() {
    var chunk = lsGetSelectedChunk();
    var selectedTopic = lsGetSelectedCourseTopic();
    var preview = document.getElementById("ls-display-preview");
    if (!preview || (!chunk && !selectedTopic)) return;
    var text = lsNormalizePreviewLineBreaks(document.getElementById("ls-display-text").value || "");
    var formulasSource = chunk ? (chunk.formulas || []) : lsTopicFormulas(selectedTopic);
    var formulaById = {};
    var usedFormulas = new Set();
    // IK-0944: id の鍵を優先し、並び順の鍵は空いているときだけ埋める。
    formulasSource.forEach(function (f) {
      if (!f || !f.id) return;
      var bareId = String(f.id).replace(/^\[\[/, "").replace(/\]\]$/, "");
      formulaById[f.id] = f;
      formulaById[bareId] = f;
      formulaById[("[[" + bareId + "]]")] = f;
    });
    formulasSource.forEach(function (f, idx) {
      if (!f) return;
      [("FORMULA_" + idx), ("[[FORMULA_" + idx + "]]"), ("LS_MATH_" + idx)].forEach(function (key) {
        if (!Object.prototype.hasOwnProperty.call(formulaById, key)) formulaById[key] = f;
      });
    });
    var mathBlocks = [];
    var theoryChips = [];
    var preserved = text;
    function preserveMath(expr, display) {
      var idx = mathBlocks.length;
      mathBlocks.push({ expr: expr, display: display });
      return "@@EG_PREVIEW_MATH_" + idx + "@@";
    }
    preserved = preserved.replace(/\[\[THEORY:([^|\]]+)\|([^\]]+)\]\]/g, function (_m, id, label) {
      var idx = theoryChips.length;
      theoryChips.push({ id: id, label: label });
      return "@@EG_PREVIEW_THEORY_" + idx + "@@";
    });
    preserved = preserved.replace(/\[\[([^\[\]]+)\]\]/g, function (m, id) {
      var formula = formulaById[m] || formulaById[id];
      if (!formula) return m;
      usedFormulas.add(formula);
      return preserveMath(formula.latex || formula.id || m, formula.is_display === true);
    });
    preserved = preserved.replace(/\bLS_MATH_(\d+)\b/g, function (m) {
      var formula = formulaById[m];
      if (!formula) return m;
      usedFormulas.add(formula);
      return preserveMath(formula.latex || formula.id || m, formula.is_display === true);
    });
    preserved = preserved.replace(/\$\$([\s\S]+?)\$\$/g, function (_m, expr) {
      return preserveMath(expr, true);
    });
    preserved = preserved.replace(/\\\[([\s\S]+?)\\\]/g, function (_m, expr) {
      return preserveMath(expr, true);
    });
    preserved = preserved.replace(/\\\(([\s\S]+?)\\\)/g, function (_m, expr) {
      return preserveMath(expr, false);
    });
    preserved = preserved.replace(/\$([^\$\n]+?)\$/g, function (_m, expr) {
      return preserveMath(expr, false);
    });
    var html = escHtml(preserved);
    html = html.replace(/@@EG_PREVIEW_THEORY_(\d+)@@/g, function (_m, idx) {
      var chip = theoryChips[parseInt(idx, 10)] || {};
      var component = lsFindTheoryComponent(chip.id);
      var marker = "?";
      if (component && component.status === "teacher_reviewed") marker = "✓";
      if (component && component.validation_warnings && component.validation_warnings.length) marker = "⚠";
      if (component && component.blackbox_policy && component.blackbox_policy.default_level === "io_only") marker = "🔒";
      return '<span class="ls-theory-chip" data-component-id="' + escHtml(chip.id) + '">' + escHtml(chip.label) + ' ' + marker + '</span>';
    });
    preview.innerHTML = lsMdBlocksToHtml(html, lsInlineMd, 1);
    preview.innerHTML = preview.innerHTML.replace(/@@EG_PREVIEW_MATH_(\d+)@@/g, function (_m, idx) {
      var block = mathBlocks[parseInt(idx, 10)];
      return lsRenderKatex(block.expr, block.display);
    });
    var extractedHtml = lsRenderUnplacedExtractedFormulas(formulasSource, usedFormulas);
    if (extractedHtml) preview.insertAdjacentHTML("beforeend", extractedHtml);
  }

  function lsRenderTextWithFormulas(text, formulas) {
    var formulaById = {};
    // IK-0944: id の鍵を優先し、並び順の鍵は空いているときだけ埋める。
    (formulas || []).forEach(function (f) {
      if (!f || !f.id) return;
      var bareId = String(f.id).replace(/^\[\[/, "").replace(/\]\]$/, "");
      formulaById[f.id] = f;
      formulaById[bareId] = f;
      formulaById[("[[" + bareId + "]]")] = f;
    });
    (formulas || []).forEach(function (f, idx) {
      if (!f) return;
      [("FORMULA_" + idx), ("[[FORMULA_" + idx + "]]")].forEach(function (key) {
        if (!Object.prototype.hasOwnProperty.call(formulaById, key)) formulaById[key] = f;
      });
    });
    var mathBlocks = [];
    function preserveMath(expr, display) {
      var idx = mathBlocks.length;
      mathBlocks.push({ expr: expr, display: display });
      return "@@EG_TOPIC_MATH_" + idx + "@@";
    }
    var preserved = lsNormalizePreviewLineBreaks(text || "");
    preserved = preserved.replace(/\[\[([^\[\]]+)\]\]/g, function (m, id) {
      var formula = formulaById[m] || formulaById[id];
      if (!formula) return m;
      return preserveMath(formula.latex || formula.id || m, formula.is_display === true);
    });
    preserved = preserved.replace(/\$\$([\s\S]+?)\$\$/g, function (_m, expr) {
      return preserveMath(expr, true);
    });
    preserved = preserved.replace(/\\\[([\s\S]+?)\\\]/g, function (_m, expr) {
      return preserveMath(expr, true);
    });
    preserved = preserved.replace(/\\\(([\s\S]+?)\\\)/g, function (_m, expr) {
      return preserveMath(expr, false);
    });
    preserved = preserved.replace(/\$([^\$\n]+?)\$/g, function (_m, expr) {
      return preserveMath(expr, false);
    });
    var html = lsMdBlocksToHtml(escHtml(preserved), lsInlineMd, 1);
    return html.replace(/@@EG_TOPIC_MATH_(\d+)@@/g, function (_m, idx) {
      var block = mathBlocks[parseInt(idx, 10)];
      return block ? lsRenderKatex(block.expr, block.display) : "";
    });
  }

  function lsTopicFormulas(topic) {
    var formulas = [];
    ((topic && topic.content_blocks) || []).forEach(function (block) {
      if (!block || block.type !== "equations") return;
      (block.items || []).forEach(function (item) {
        // Keep an equation as long as ANY renderable form exists (latex,
        // reading, or raw text). Previously items without latex were dropped,
        // which left their `![[equation:...]]` embeds "未解決" (issue 未解決の数式).
        if (!item || (!item.latex && !item.plain_text && !item.raw_text)) return;
        formulas.push({
          id: item.equation_id || ("TOPIC_FORMULA_" + formulas.length),
          label: item.label || "",
          latex: item.latex || "",
          plain_text: item.plain_text || "",
          raw_text: item.raw_text || "",
          is_display: true,
        });
      });
    });
    return formulas;
  }

  // Render the best available representation of an equation embed: rendered math
  // when LaTeX exists, else its reading (plain_text), else the raw extracted text.
  // Returns "" only when nothing renderable is available (issue 未解決の数式).
  function lsEquationEmbedBody(formula) {
    if (!formula) return "";
    var latex = formula.latex || formula.summary || "";
    if (latex) return lsRenderKatex(latex, true);
    var plain = formula.plain_text || "";
    if (plain) return '<span class="ls-material-formula-plain">' + escHtml(plain) + '</span>';
    var raw = formula.raw_text || "";
    if (raw) return '<span class="ls-material-formula-raw" title="原文（未整形・要確認）">' + escHtml(raw) + '</span>';
    return "";
  }

  function lsNormalizePreviewLineBreaks(text) {
    return String(text || "").replace(/([A-Za-z0-9,;:)\]])\n(?=[A-Za-z0-9([“"'])/g, "$1 ");
  }

  function lsRenderUnplacedExtractedFormulas(formulas, usedFormulas) {
    var items = [];
    (formulas || []).forEach(function (f) {
      if (!f || usedFormulas.has(f)) return;
      if (!f.source_image && !f.needs_math_review && !f.source_location) return;
      var expr = f.latex || f.id || "";
      if (!expr) return;
      items.push(
        '<div class="ls-extracted-formula-in-preview">' +
          (f.label ? '<div class="ls-extracted-formula-label">(' + escHtml(f.label) + ')</div>' : '') +
          lsRenderKatex(expr, true) +
        '</div>'
      );
    });
    if (!items.length) return "";
    return '<div class="ls-extracted-formulas-block">' + items.join("") + '</div>';
  }

  // 「地の文に TeX が混ざる短い文字列」（claim 本文・ノードの説明など）を HTML にする。
  //
  // - 地の文は必ず escHtml でエスケープする（数式区切りの外は常に平文扱い）
  // - $$…$$ はブロック、$…$（改行を挟まない）と \(…\) はインラインとして
  //   lsRenderKatex に渡す（window.katex 不在時は同関数が <code> チップへ縮退する）
  // - 閉じない $ は数式にせず、そのまま文字として出す（勝手に食わない）
  //
  // 教材本文のプレビュー系（lsRenderMaterialPreview 等）は [[FORMULA]] 埋め込みや
  // markdown も解決する別パイプラインなので、この関数はそちらを置き換えない。
  // グラフレビュー画面（admin-graph-review.js）は graphView.inlineMathHtml として
  // **この1本だけ**を使う（GR8: 数式描画の実装を画面ごとに増やさない）。
  function lsInlineMathHtml(text) {
    var source = String(text === null || text === undefined ? "" : text);
    if (!source) return "";
    var mathBlocks = [];
    function hold(expr, display) {
      var idx = mathBlocks.length;
      mathBlocks.push({ expr: expr, display: display });
      return "@@EG_INLINE_MATH_" + idx + "@@";
    }
    var preserved = source.replace(/\$\$([\s\S]+?)\$\$/g, function (_m, expr) {
      return hold(expr, true);
    });
    preserved = preserved.replace(/\\\(([\s\S]+?)\\\)/g, function (_m, expr) {
      return hold(expr, false);
    });
    preserved = preserved.replace(/\$([^\$\n]+?)\$/g, function (_m, expr) {
      return hold(expr, false);
    });
    var html = escHtml(preserved);
    return html.replace(/@@EG_INLINE_MATH_(\d+)@@/g, function (marker, idx) {
      var block = mathBlocks[parseInt(idx, 10)];
      if (!block) return marker;
      var rendered = lsRenderKatex(block.expr, block.display);
      // 空式など描画できないものは記述を落とさず元の区切り付きで平文表示する。
      if (rendered) return rendered;
      var delimiter = block.display ? "$$" : "$";
      return escHtml(delimiter + block.expr + delimiter);
    });
  }

  function lsRenderKatex(expr, display) {
    var formula = lsNormalizeKatexFormula(expr, display);
    if (!formula) return "";
    var cls = display ? "lecture-formula-block visible" : "lecture-formula visible";
    if (window.katex && window.EGMath) {
      try {
        var rendered = window.EGMath.renderToString(formula, {
          displayMode: !!display,
          throwOnError: false,
          strict: "ignore",
          trust: false,
        });
        return '<span class="' + cls + '">' + rendered + '</span>';
      } catch (e) {
        // Fall through to escaped fallback.
      }
    }
    return '<span class="' + cls + '"><code class="ls-formula-chip">' + escHtml(formula) + '</code></span>';
  }

  function lsNormalizeKatexFormula(expr, display) {
    var formula = String(expr || "").trim();
    if (!formula) return "";
    formula = formula.replace(/\\(?:nonumber|notag)\b/g, "").trim();
    var hasEnv = /\\begin\{[^{}]+\}/.test(formula);
    var hasAlignment = /(^|[^\\])&/.test(formula) || /\\\\/.test(formula);
    if (display && hasAlignment && !hasEnv) {
      formula = "\\begin{aligned} " + formula + " \\end{aligned}";
    }
    return formula;
  }

  // テキストが散文ではなく生の TeX 数式かどうかのヒューリスティック判定。
  // 数式環境（\begin{aligned} 等）があれば即 TeX、それ以外は TeX コマンドの
  // 占有率で判定する（散文に数式コマンドが少し混ざる程度では true にしない）。
  // course_content_builder.py の _looks_like_tex_math と同じ基準を使う。
  function lsLooksLikeTexMath(text) {
    var t = String(text || "").trim();
    if (!t) return false;
    if (/\\begin\{[A-Za-z]+\*?\}/.test(t)) return true;
    var commands = t.match(/\\[a-zA-Z]+/g) || [];
    if (commands.length < 2) return false;
    var covered = 0;
    for (var i = 0; i < commands.length; i++) covered += commands[i].length + 1;
    return covered >= Math.max(10, Math.floor(t.length * 0.2));
  }

  // ── レクチャースライド同期 (migration 040 Phase 3) ──────────────────────
  // スライド = 表示と音声の同期最小単位。分割ロジックは backend core/lecture.py の
  // split_slides() を唯一の正本とする（Tier2-11: 講義系の判定共通化 提案11）。
  // 以前はここに split_slides() と同じ意味論をクライアント側で再現するローカル実装
  // （マーカー正規表現・空セグメント除去・分割数不一致時の1枚縮退）があったが、
  // 「プレビューと配信で分割ロジックを共有すること」という設計原則
  // （docs/features/lecture_slide_sync_design.md）に反する手動同期の並行実装だった
  // ため廃止し、教員ゲート付きプレビュー専用エンドポイントに一本化した。
  //
  // (displayText, spokenText, formulas) -> Promise<{ slides: [{slide_index, display, spoken}],
  //   mismatch, displayCount, spokenCount, error }>
  // autoPaginate=true のときは、受講画面と同じ自動ページ分割（core/lecture.py の
  // auto_paginate_slides）を通した結果を返す（教材図スタジオ設計書 §7.5: 図を入れると
  // ページ境界が動くため、コーストピックのスライド枚数インジケータは実際の配信と
  // 一致させる）。既定 false で従来の呼び出し（チャンク編集）は不変。
  function lsFetchSplitSlides(displayText, spokenText, formulas, autoPaginate, documentId, topicContext) {
    // WMレンズ（teacher_triage_instruments_design.md §3.2）: 現在編集中チャンクの
    // 文書 ID が取れる場合のみ optional で渡す（サーバ側は既定 None・既存呼び出し不変）。
    var payload = {
      display_text: displayText || "",
      spoken_text: spokenText || null,
      formulas: formulas || [],
      auto_paginate: !!autoPaginate,
    };
    if (documentId) payload.document_id = documentId;
    // IK-0975: コーストピックは配信と同じ入力の正規化（式・図の埋め込みの解決）をサーバで通す
    // ための番地を渡す（本文は編集欄の未保存の値のまま。分割はサーバの正本だけ）。
    if (topicContext && topicContext.courseId) {
      payload.course_id = topicContext.courseId;
      if (topicContext.topicId) payload.topic_id = topicContext.topicId;
      if (topicContext.chapterIndex !== undefined && topicContext.chapterIndex !== null) {
        payload.chapter_index = topicContext.chapterIndex;
      }
      if (topicContext.topicIndex !== undefined && topicContext.topicIndex !== null) {
        payload.topic_index = topicContext.topicIndex;
      }
    }
    return apiFetch("/admin/lecture-studio/preview-split", {
      method: "POST",
      body: JSON.stringify(payload),
    })
      .then(function (res) {
        if (!res.ok) throw new Error("preview-split failed: " + res.status);
        return res.json();
      })
      .then(function (data) {
        var slides = (data.slides || []).map(function (sd) {
          // wm はWMレンズの段階ラベル + 事実文（高負荷スライドにのみ付く。最低段は
          // キーなし）。数値・生スコアは含まれない（TT2）。
          return { slide_index: sd.slide_index, display: sd.display_text, spoken: sd.spoken_text, wm: sd.wm || null };
        });
        return {
          slides: slides,
          mismatch: !!data.mismatch,
          displayCount: data.display_segment_count || 0,
          spokenCount: data.spoken_segment_count || 0,
          autoPaginated: !!data.auto_paginated,
          spokenDegraded: !!data.spoken_degraded,
          // IK-0878: 区切りが自動ページ分割を止めた事実と、理由・揃え方の事実文（サーバの文）。
          autoPaginateSuppressed: !!data.auto_paginate_suppressed,
          notes: Array.isArray(data.notes) ? data.notes : [],
        };
      })
      .catch(function (err) {
        // fail-soft: 通信失敗時は「分割数不一致は1枚に縮退」の既定原則に合わせ、
        // クラッシュせず1スライド表示に縮退した上で警告を出す。
        console.warn("lsFetchSplitSlides failed, falling back to a single slide", err);
        return {
          slides: [{ slide_index: 0, display: displayText || "", spoken: spokenText || null }],
          mismatch: false,
          displayCount: 1,
          spokenCount: spokenText ? 1 : 0,
          error: true,
        };
      });
  }

  // display_text の実効長（長さ警告の判定用）。文字数 + [[FORMULA_N]] 1個 = 60文字換算。
  function lsSlideEffectiveLength(displayText) {
    var text = String(displayText || "");
    var placeholderRe = /\[\[FORMULA_\d+\]\]/g;
    var placeholders = text.match(placeholderRe) || [];
    var withoutPlaceholders = text.replace(placeholderRe, "");
    return withoutPlaceholders.length + placeholders.length * 60;
  }

  // 整合インジケータの見た目を1箇所に集約（チャンク編集用・コーストピック用で共有）。
  function lsRenderSlideIndicatorEl(el, split) {
    if (!el) return;
    el.classList.remove("ls-slides-indicator-ok", "ls-slides-indicator-warn");
    if (split.error) {
      el.textContent = "⚠ 分割プレビューの取得に失敗しました — 1枚に統合して表示しています";
      el.classList.add("ls-slides-indicator-warn");
    } else if (split.mismatch) {
      el.textContent = "⚠ 表示 " + split.displayCount + " / 読み上げ " + split.spokenCount +
        " — 1枚に統合して配信されます" +
        (split.notes && split.notes.length ? "。" + split.notes.join(" ") : "");
      el.classList.add("ls-slides-indicator-warn");
    } else if (split.spokenDegraded) {
      // 教材図スタジオ設計書 §7.5 の事実文（自動ページ分割で読み上げが同数に割れない）。
      el.textContent = "⚠ 表示 " + split.displayCount +
        " 枚に対し読み上げが分割できないため、このトピックの読み上げはタイマー送りになります" +
        "（=== で明示分割すると解消できます）";
      el.classList.add("ls-slides-indicator-warn");
    } else if (split.spokenCount === 0) {
      // IK-0914（第 3 波）: 読み上げ欄が空でも、区切りの説明（先頭・末尾の区切りは数えない等）は描く。
      el.textContent = "表示 " + split.displayCount + " 枚 / 読み上げ未入力" +
        (split.notes && split.notes.length ? " — " + split.notes.join(" ") : "");
    } else {
      el.textContent = "表示 " + split.displayCount + " 枚" +
        (split.autoPaginated ? "（自動ページ分割）" : "") +
        " / 読み上げ " + split.spokenCount + " 区切り ✓" +
        (split.notes && split.notes.length ? " — " + split.notes.join(" ") : "");
      el.classList.add("ls-slides-indicator-ok");
    }
  }

  // チャンク一覧 (§4 表示上の整合): slide_mismatch はバックエンド (get_course_scripts) が
  // 保存済みテキストから確定させた値をそのまま使う。一覧描画は多数チャンクを同期的に
  // 処理するため、ここでクライアント側の分割を再実行しない（Tier2-11: サーバ実装への
  // 一本化）。値が無い場合は「不一致なし」とみなすフェイルセーフ。
  function lsChunkSlideMismatch(chunk) {
    return chunk.slide_mismatch === true;
  }

  // 音声バッジ: 言語不一致 > 音声あり > 音声未生成 の優先順位で判定する。
  // audio_ready_slides はバックエンド未反映時は 0 とみなす（過大表示を避ける防御的デフォルト）。
  function lsSlideAudioBadgeHtml(chunk, slideIndex) {
    var courseLanguage = lsCourseLectureLanguage();
    var chunkLanguage = chunk.spoken_language || "ja";
    if (chunkLanguage !== courseLanguage) {
      return '<span class="ls-slide-badge ls-slide-badge-warn">言語不一致 ⚠</span>';
    }
    var ready = typeof chunk.audio_ready_slides === "number" ? chunk.audio_ready_slides : 0;
    if (ready > slideIndex) {
      return '<span class="ls-slide-badge ls-slide-badge-ready">音声あり (' + escHtml(chunkLanguage) + ')</span>';
    }
    return '<span class="ls-slide-badge ls-slide-badge-none">音声未生成</span>';
  }

  // スライド単位の試聴再生を停止する（カード/ボタンの見た目も元に戻す）。
  function lsStopSlideAudioPlayback() {
    var player = lsState.slideAudioPlayer;
    if (!player) return;
    try { player.audio.pause(); } catch (e) { /* noop */ }
    if (player.card) player.card.classList.remove("ls-slide-card-playing");
    if (player.btn) player.btn.textContent = "▶ 試聴";
    var statusEl = player.card ? player.card.querySelector(".ls-slide-play-status") : null;
    if (statusEl) statusEl.textContent = "";
    lsState.slideAudioPlayer = null;
  }

  // ▶ 試聴ボタン: GET /api/admin/chunks/{chunk_id}/lecture-audio（キャッシュ配信のみ・
  // 404 = 音声未生成）。同じスライドを再クリックすると停止する。
  function lsToggleSlideAudio(chunk, slideIndex, btnEl) {
    var card = btnEl.closest(".ls-slide-card");
    var statusEl = card ? card.querySelector(".ls-slide-play-status") : null;
    var current = lsState.slideAudioPlayer;
    if (current && current.chunkId === chunk.chunk_id && current.slideIndex === slideIndex) {
      lsStopSlideAudioPlayback();
      return;
    }
    lsStopSlideAudioPlayback();
    if (statusEl) statusEl.textContent = "読み込み中...";
    apiFetch("/admin/chunks/" + encodeURIComponent(chunk.chunk_id) + "/lecture-audio?slide_index=" + slideIndex + "&voice=alloy")
      .then(function (res) {
        if (res.status === 404) {
          var notFound = new Error("no_audio");
          notFound.noAudio = true;
          throw notFound;
        }
        if (!res.ok) throw new Error("failed");
        return res.json();
      })
      .then(function (data) {
        var audio = new Audio("data:" + (data.content_type || "audio/mpeg") + ";base64," + data.audio_base64);
        lsState.slideAudioPlayer = { chunkId: chunk.chunk_id, slideIndex: slideIndex, audio: audio, card: card, btn: btnEl };
        if (card) card.classList.add("ls-slide-card-playing");
        btnEl.textContent = "■ 停止";
        if (statusEl) statusEl.textContent = "再生中...";
        audio.addEventListener("ended", function () {
          lsStopSlideAudioPlayback();
        });
        audio.play();
      })
      .catch(function (err) {
        if (statusEl) statusEl.textContent = err && err.noAudio ? "音声未生成です" : "再生に失敗しました";
        lsShowActionStatus(
          err && err.noAudio ? "このスライドの音声はまだ生成されていません" : "音声の再生に失敗しました",
          err && err.noAudio ? "info" : "error"
        );
      });
  }

  // 「スライド」タブ本体: チャンクを split して1枚ずつカード描画する。
  // 表示テキストは受講画面と同じレンダラ lsRenderTextWithFormulas を再利用する。
  // 分割はサーバ（POST /admin/lecture-studio/preview-split）に問い合わせる非同期処理。
  // precomputedSplit を渡すと再フェッチしない（lsUpdateSlideIndicatorsNow が既に取得した
  // 結果を使い回し、同一テキストへの二重リクエストを避けるため）。
  function lsRenderSlidesPanel(chunk, precomputedSplit) {
    var indicatorEl = document.getElementById("ls-slides-indicator");
    var listEl = document.getElementById("ls-slides-list");
    if (!listEl) return;

    function renderWithSplit(split) {
      lsRenderSlideIndicatorEl(indicatorEl, split);

      var formulas = chunk.formulas || [];
      var html = "";
      split.slides.forEach(function (slide, idx) {
        var effLen = lsSlideEffectiveLength(slide.display);
        var lengthWarn = effLen > 600
          ? '<div class="ls-slide-warn">⚠ 受講画面で縮小表示されます。=== で分割を検討してください</div>'
          : "";
        var badge = lsSlideAudioBadgeHtml(chunk, idx);
        // WMレンズ（teacher_triage_instruments_design.md §3.2）: サーバが返す段階
        // ラベルをそのまま表示する（JS 側に閾値・語彙表を持たない, TT2）。wm キーは
        // 高負荷スライドにのみ付く。事実文の提示までで、分割マーカー === を挿すのは
        // 常に教員の手（TT6 — 自動挿入・点線提示はしない）。
        var wm = slide.wm || null;
        var wmLabel = (wm && wm.level_label)
          ? '<span class="ls-slide-badge ls-slide-wm-label" data-ui-anchor="lecture-studio.slide-wm-label">要素の相互作用: ' +
              escHtml(wm.level_label) + '</span>'
          : "";
        // 縮退（textual 照合）の事実文はサーバの fact 一文に含まれて届く
        // （lecture_wm.py WM_DEGRADED_NOTICE）。JS 側で縮退文を作文しない
        // （二重表示の防止 — レビュー是正。fact 素通しのみ）。
        var wmFact = (wm && wm.fact)
          ? '<div class="ls-slide-warn ls-slide-wm-fact">' + escHtml(wm.fact) + '</div>'
          : "";
        var notesHtml = slide.spoken
          ? lsRenderTextWithFormulas(slide.spoken, formulas)
          : '<span class="ls-course-muted">読み上げ原稿がありません</span>';
        html +=
          '<div class="ls-slide-card" data-slide-index="' + idx + '">' +
            '<div class="ls-slide-card-head">' +
              '<span class="ls-slide-card-index">スライド ' + (idx + 1) + ' / ' + split.slides.length + '</span>' +
              badge +
              wmLabel +
            '</div>' +
            '<div class="ls-slide-card-body">' + lsRenderTextWithFormulas(slide.display, formulas) + '</div>' +
            lengthWarn +
            wmFact +
            '<div class="ls-slide-card-notes">' + notesHtml + '</div>' +
            '<div class="ls-slide-card-actions">' +
              '<button type="button" class="ls-slide-play-btn admin-action-btn" data-slide-index="' + idx + '">▶ 試聴</button>' +
              '<span class="ls-slide-play-status"></span>' +
            '</div>' +
          '</div>';
      });
      listEl.innerHTML = html || '<div class="ls-empty-state">スライドがありません</div>';
      listEl.querySelectorAll(".ls-slide-play-btn").forEach(function (btn) {
        btn.addEventListener("click", function () {
          var slideIndex = parseInt(this.getAttribute("data-slide-index"), 10) || 0;
          lsToggleSlideAudio(chunk, slideIndex, this);
        });
      });
    }

    if (precomputedSplit) {
      renderWithSplit(precomputedSplit);
      return;
    }

    var displayEl = document.getElementById("ls-display-text");
    var spokenEl = document.getElementById("ls-spoken-text");
    // displayEl/spokenEl の value は現在の編集内容の正本（hidden でも input リスナーで
    // chunk.display_text / spoken_text と常に同期している）。
    var displayText = (displayEl && displayEl.value) || chunk.display_text || chunk.text || "";
    var spokenText = (spokenEl && spokenEl.value) || chunk.spoken_text || "";
    listEl.innerHTML = '<div class="ls-empty-state">読み込み中...</div>';
    // WMレンズ（§3.2）: チャンク経路は文書 ID を渡す（取れない場合は送らない）。
    lsFetchSplitSlides(displayText, spokenText, chunk.formulas || [], false,
      chunk.document_id || chunk.material_id || null).then(renderWithSplit);
  }

  var lsSlideToolsLastFocus = "ls-display-text";
  var lsSlideIndicatorDebounceTimer = null;
  // サーバへの分割問い合わせは非同期になるため、連続入力時に古いレスポンスが後から
  // 返って新しい入力内容を上書きしないよう、リクエストごとに世代を振って捨てる。
  var lsSlideIndicatorRequestSeq = 0;

  function lsUpdateSlideIndicatorsNow() {
    var chunk = lsGetSelectedChunk();
    if (!chunk) return;
    var displayEl = document.getElementById("ls-display-text");
    var spokenEl = document.getElementById("ls-spoken-text");
    var displayText = (displayEl && displayEl.value) || chunk.display_text || chunk.text || "";
    var spokenText = (spokenEl && spokenEl.value) || chunk.spoken_text || "";
    var seq = ++lsSlideIndicatorRequestSeq;
    // WMレンズ（§3.2）: チャンク経路は文書 ID を渡す（取れない場合は送らない）。
    lsFetchSplitSlides(displayText, spokenText, chunk.formulas || [], false,
      chunk.document_id || chunk.material_id || null).then(function (split) {
      if (seq !== lsSlideIndicatorRequestSeq) return; // 古いレスポンスは無視
      lsRenderSlideIndicatorEl(document.getElementById("ls-slide-tools-indicator"), split);
      if (lsState.displayView === "slides") lsRenderSlidesPanel(chunk, split);
    });
  }

  // textarea の input イベントでライブ更新するが、描画は debounce 300ms にする（§4-1）。
  function lsUpdateSlideIndicatorsDebounced() {
    if (lsSlideIndicatorDebounceTimer) clearTimeout(lsSlideIndicatorDebounceTimer);
    lsSlideIndicatorDebounceTimer = setTimeout(function () {
      lsSlideIndicatorDebounceTimer = null;
      lsUpdateSlideIndicatorsNow();
    }, 300);
  }

  // textarea のカーソル位置に任意のテキストを挿入する汎用ユーティリティ。
  // スライド区切り（`===`）と教材図スタジオの `![[figure:id]]` 挿入が共有する
  // （teaching_figure_studio_design.md §6.1: lsInsertSlideMarkerIntoTextarea の汎用化）。
  // input イベントを発火させることで既存の updateTopic / インジケータ更新に届ける。
  function lsInsertTextAtCursor(el, text) {
    if (!el) return;
    var insert = String(text === null || text === undefined ? "" : text);
    var start = typeof el.selectionStart === "number" ? el.selectionStart : (el.value || "").length;
    var end = typeof el.selectionEnd === "number" ? el.selectionEnd : start;
    var value = el.value || "";
    el.value = value.slice(0, start) + insert + value.slice(end);
    var newPos = start + insert.length;
    el.selectionStart = el.selectionEnd = newPos;
    // モーダル（教材図スタジオ）が開いている間は、背後に隠れた textarea へフォーカスを
    // 移さない（以降のキー入力が見えない欄に入ってしまう）。閉じたときに復元する。
    if (lsModalBlocksTextareaFocus()) {
      lsDeferredTextareaFocus = { el: el, pos: newPos };
    } else {
      el.focus();
    }
    el.dispatchEvent(new Event("input"));
  }

  // 図スタジオのモーダル表示中に発生したフォーカス移動の保留・復元。
  var lsDeferredTextareaFocus = null;

  function lsModalBlocksTextareaFocus() {
    return !!(window.FigureStudio && typeof window.FigureStudio.isOpen === "function" &&
      window.FigureStudio.isOpen());
  }

  function lsRestoreDeferredTextareaFocus() {
    var pending = lsDeferredTextareaFocus;
    lsDeferredTextareaFocus = null;
    if (!pending || !pending.el) return;
    try {
      pending.el.focus();
      pending.el.selectionStart = pending.el.selectionEnd = pending.pos;
    } catch (e) { /* noop */ }
  }

  // 「スライド区切りを挿入」ボタン: 最後にフォーカスしていた textarea のカーソル位置に
  // \n===\n を挿入する。もう一方の textarea には挿入しない（対応位置の自動推定は不確実）。
  function lsInsertSlideMarkerIntoTextarea(el) {
    lsInsertTextAtCursor(el, "\n===\n");
  }

  // 第 25 周 第 5 波（IK-0878）: 単独行の区切り（===）の位置（区切りを除いた本文での文字位置）。
  function lsSlideMarkerOffsets(text) {
    var offsets = [];
    var plainLength = 0;
    String(text || "").split("\n").forEach(function (line) {
      if (line.trim() === "===") {
        offsets.push(plainLength);
        return;
      }
      plainLength += line.length + 1;
    });
    return { offsets: offsets, length: Math.max(plainLength - 1, 0) };
  }

  // 読み上げ欄の区切りを外し、教材欄の区切りと同じ数を、教材欄での相対位置に近い段落の
  // 境目（無ければ文の境目）へ入れ直す。先頭・末尾は区切りにならないので使わない。
  // 戻り値 {text, wanted, placed}（数は画面に出さない — 足りないときの事実文の判定だけ）。
  function lsAlignSpokenSlideMarkers(displayText, spokenText) {
    var display = lsSlideMarkerOffsets(displayText);
    var interior = display.offsets.filter(function (off) {
      return off > 0 && off < display.length;
    });
    var plain = String(spokenText || "").split("\n").filter(function (line) {
      return line.trim() !== "===";
    }).join("\n").replace(/\n{3,}/g, "\n\n");
    var wanted = interior.length;
    if (!wanted || !plain.trim()) return { text: plain, wanted: wanted, placed: 0 };
    var candidates = [];
    var re = /\n\s*\n/g;
    var m;
    while ((m = re.exec(plain)) !== null) {
      var at = m.index + m[0].length;
      if (at > 0 && at < plain.length && plain.slice(at).trim()) candidates.push(at);
    }
    if (candidates.length < wanted) {
      var sentenceRe = /[。．！？]\s*/g;
      while ((m = sentenceRe.exec(plain)) !== null) {
        var end = m.index + m[0].length;
        if (end > 0 && end < plain.length && plain.slice(end).trim() && candidates.indexOf(end) < 0) {
          candidates.push(end);
        }
      }
      candidates.sort(function (a, b) { return a - b; });
    }
    var chosen = [];
    var last = -1;
    interior.forEach(function (off) {
      var target = (off / Math.max(display.length, 1)) * plain.length;
      var best = -1;
      candidates.forEach(function (c) {
        if (c <= last) return;
        if (best < 0 || Math.abs(c - target) < Math.abs(best - target)) best = c;
      });
      if (best >= 0) {
        chosen.push(best);
        last = best;
      }
    });
    var out = plain;
    for (var i = chosen.length - 1; i >= 0; i--) {
      var pos = chosen[i];
      out = out.slice(0, pos).replace(/\s+$/, "") + "\n===\n" + out.slice(pos).replace(/^\s+/, "");
    }
    return { text: out, wanted: wanted, placed: chosen.length };
  }

  function lsInsertSlideMarker() {
    var id = lsSlideToolsLastFocus || "ls-display-text";
    var el = document.getElementById(id);
    if (!el || el.hidden || el.disabled) el = document.getElementById("ls-display-text");
    lsInsertSlideMarkerIntoTextarea(el);
    lsUpdateSlideIndicatorsNow();
  }

  function lsLoadPdfForChunk(chunk) {
    var pdfView = document.getElementById("ls-pdf-view");
    if (!chunk.pdf_url) {
      pdfView.innerHTML = '<div class="ls-empty-state">このチャンクにPDF参照がありません</div>';
      return;
    }
    var page = chunk.page_start ? "#page=" + encodeURIComponent(chunk.page_start) : "";
    // ページ情報があるチャンクは同一チャンクIDなら再描画スキップ
    if (chunk.page_start && pdfView.getAttribute("data-pdf-chunk") === chunk.chunk_id) return;
    pdfView.setAttribute("data-pdf-chunk", chunk.chunk_id);
    // 同じPDFが既に読み込み済みならBlobを再利用してiframeだけ差し替え
    if (lsState.pdfObjectUrl && lsState.pdfUrl === chunk.pdf_url) {
      pdfView.innerHTML = '<iframe class="ls-pdf-frame" src="' + escHtml(lsState.pdfObjectUrl + page) + '"></iframe>';
      return;
    }
    pdfView.innerHTML = '<div class="ls-empty-state">PDFを読み込み中...</div>';
    apiFetchRaw(chunk.pdf_url, { _noJson: true })
      .then(function (res) {
        if (!res.ok) throw new Error("PDF load failed");
        return res.blob();
      })
      .then(function (blob) {
        if (lsState.pdfObjectUrl) URL.revokeObjectURL(lsState.pdfObjectUrl);
        lsState.pdfObjectUrl = URL.createObjectURL(blob);
        lsState.pdfUrl = chunk.pdf_url;
        pdfView.innerHTML = '<iframe class="ls-pdf-frame" src="' + escHtml(lsState.pdfObjectUrl + page) + '"></iframe>';
      })
      .catch(function () {
        pdfView.innerHTML = '<div class="ls-empty-state">PDFを表示できませんでした</div>';
      });
  }

  function lsRenderStructure(chunk) {
    var dsl = chunk.smiles_dsl || "";
    var variables = chunk.variables ? JSON.stringify(chunk.variables, null, 2) : "";
    var ancestors = chunk.ancestors && chunk.ancestors.length ? JSON.stringify(chunk.ancestors, null, 2) : "";
    document.getElementById("ls-dsl-view").textContent =
      dsl || variables || ancestors
        ? [dsl, variables && "variables:\n" + variables, ancestors && "ancestors:\n" + ancestors].filter(Boolean).join("\n\n")
        : "このチャンクにDSL情報はまだ登録されていません。PDF全体の構造解析結果が空、またはチャンク別DSLが未生成です。";
    var graphEl = document.getElementById("ls-graph-elements");
    var elements = chunk.graph_elements || [];
    var html = "";
    if (!elements.length) {
      html += '<div class="ls-empty-state">このチャンクに対応するグラフ要素は見つかりませんでした。PDF全体の構造解析結果が空、または本文との紐付けが未生成です。</div>';
    } else {
      elements.forEach(function (g) {
        html += '<div class="ls-graph-row"><span class="ls-graph-badge">' + escHtml(g.type || "") + '</span><strong>' + escHtml(g.label || g.id || "") + '</strong>';
        if (g.status) html += '<div class="ls-graph-status">' + escHtml(g.status) + '</div>';
        if (g.description) html += '<div class="ls-graph-desc">' + escHtml(g.description) + '</div>';
        html += '</div>';
      });
    }
    graphEl.innerHTML = html;
  }

  function lsClearEditor(message, meta) {
    if (lsState.pdfObjectUrl) {
      URL.revokeObjectURL(lsState.pdfObjectUrl);
      lsState.pdfObjectUrl = null;
    }
    lsState.pdfUrl = null;
    document.getElementById("ls-workspace").innerHTML = '<div class="ls-empty-state">' + escHtml(message || "チャンクを選択すると編集ワークベンチが表示されます") + '</div>';
    document.getElementById("ls-chunk-meta").textContent = meta || "チャンクを選択してください";
    document.getElementById("ls-rewrite-prompt").disabled = true;
    document.getElementById("ls-rewrite-btn").disabled = true;
    document.getElementById("ls-save-btn").disabled = true;
    var formulasEl = document.getElementById("ls-formulas");
    if (formulasEl) formulasEl.innerHTML = "";
    lsUpdateWorkTabActive();
    lsHideActionStatus();
    lsUpdateAssistantOpenButton();
    lsUpdateRightPaneToggle();
  }

  function lsRenderFormulas(formulas) {
    var el = document.getElementById("ls-formulas");
    if (!el) return;
    if (!formulas || formulas.length === 0) {
      el.innerHTML = '<div class="ls-empty-state">この表示対象の数式一覧はありません。</div>';
      return;
    }
    var html = '<div style="font-size:11px;font-weight:600;color:var(--color-text-secondary);margin-bottom:6px">数式一覧</div>';
    formulas.forEach(function (f) {
      var label = f.label || f.equation_label || "";
      var sourceImage = lsFormulaSourceImageHtml(f);
      var review = (f.needs_math_review || (f.review_reason && f.review_reason.length))
        ? '<div class="ls-formula-review">要確認: ' + escHtml((f.review_reason || []).slice(0, 2).join(", ") || "復元式") + '</div>'
        : "";
      html +=
        '<div class="ls-formula-item">' +
          sourceImage +
          '<div class="ls-formula-rendered">' + lsRenderKatex(f.latex || f.id || "", f.is_display === true) + '</div>' +
          (label ? '<span class="ls-theory-badge">(' + escHtml(label) + ')</span><br>' : '') +
          '<span class="ls-formula-latex">' + escHtml(f.latex || f.id || "") + '</span><br>' +
          '<span class="ls-formula-spoken">' + escHtml(f.spoken || "") + '</span>' +
          review +
        '</div>';
    });
    el.innerHTML = html;
  }

  function lsFormulaSourceImageHtml(f) {
    var img = f && f.source_image;
    if (!img || !img.data_base64) return "";
    var mime = img.mime_type || "image/png";
    var page = img.page || (f.source_location && f.source_location.page) || "";
    var bbox = img.bbox || (f.source_location && f.source_location.bbox) || [];
    var meta = page ? "p." + page : "";
    if (bbox && bbox.length === 4) {
      meta += (meta ? " " : "") + "bbox " + bbox.map(function (v) { return Math.round(Number(v) || 0); }).join(",");
    }
    return '<div class="ls-formula-source-image-wrap">' +
      '<img class="ls-formula-source-image" src="data:' + escHtml(mime) + ';base64,' + escHtml(img.data_base64) + '" alt="PDFから切り出した数式画像">' +
      (meta ? '<div class="ls-formula-source-meta">' + escHtml(meta) + '</div>' : '') +
      '</div>';
  }

  function lsShowProgress(msg, type) {
    var el = document.getElementById("ls-progress");
    el.innerHTML = msg;
    el.className = "upload-status upload-status-" + (type || "info");
    el.style.display = "block";
  }

  function lsHideProgress() {
    var el = document.getElementById("ls-progress");
    el.style.display = "none";
  }

  function lsShowActionStatus(msg, type) {
    var el = document.getElementById("ls-action-status");
    el.textContent = msg;
    el.className = "upload-status upload-status-" + (type || "info");
    el.style.display = "block";
  }

  function lsHideActionStatus() {
    var el = document.getElementById("ls-action-status");
    el.style.display = "none";
  }

  function lsApiErrorMessage(body, fallback) {
    var detail = body && body.detail;
    if (!detail) return fallback;
    if (typeof detail === "string") return detail;
    if (detail.code === "claim_extraction_failed") {
      return "主張抽出に失敗しました。LLM応答が有効な主張JSONとして解釈できませんでした。再実行してください。";
    }
    if (detail.code === "component_assembly_failed") {
      return "論理要素の抽出に失敗しました。意味のある論理要素候補を生成できなかったため、保存しませんでした。";
    }
    return detail.message || fallback;
  }

  function lsHasUsableDsl() {
    var chunks = lsState.chunks || [];
    if (!chunks.length) return false;
    return chunks.some(function (chunk) {
      return Boolean((chunk.smiles_dsl && String(chunk.smiles_dsl).trim()) ||
        (chunk.graph_elements && chunk.graph_elements.length));
    });
  }

  // `lsAllChunksHaveSpokenText` と同じ判定に統一する。API の spoken_text は
  // display_text へフォールバックして返るため、その値の有無だけで判定すると
  // 原稿未生成でも常に真になってしまう（パイプライン状態表示が「原稿生成」を
  // 済み扱いしてしまうバグ）。サーバ由来の status（"ungenerated" は原稿未生成）
  // で判定する関数へ委譲する（呼び出し元 lsCoursePipelineState は every の
  // 全件一致セマンティクスのまま）。
  function lsHasScripts() {
    return lsAllChunksHaveSpokenText();
  }

  function lsHasAudio() {
    var chunks = lsState.chunks || [];
    if (!chunks.length) return false;
    return chunks.every(function (chunk) {
      return chunk.status === "audio_ready";
    });
  }

  function lsCoursePipelineState() {
    var status = lsState.analysisStatus || {};
    var claimsDone = Boolean(status.claims && status.claims.complete);
    var componentsDone = Boolean(status.components && status.components.complete);
    var graphDone = Boolean(status.graph && status.graph.complete);
    var claimsError = Boolean(status.claims && status.claims.failed);
    var componentsError = Boolean(status.components && status.components.failed);
    var graphError = Boolean(status.graph && status.graph.failed);
    var structureDone = lsHasUsableDsl() || claimsDone || componentsDone || graphDone;
    var scriptsDone = lsHasScripts();
    var audioDone = lsHasAudio();
    var next = "";
    if (!structureDone) next = "structure";
    else if (!claimsDone) next = "claims";
    else if (!componentsDone) next = "components";
    else if (!graphDone) next = "graph";
    else if (!scriptsDone) next = "script";
    else if (!audioDone) next = "audio";
    else next = "";
    return {
      structureDone: structureDone,
      claimsDone: claimsDone,
      componentsDone: componentsDone,
      graphDone: graphDone,
      scriptsDone: scriptsDone,
      audioDone: audioDone,
      claimsError: claimsError,
      componentsError: componentsError,
      graphError: graphError,
      next: next,
    };
  }

  function lsIsCourseContentComplete() {
    var status = lsState.courseStructure && lsState.courseStructure.course_content_status;
    return Boolean(status && status.status === "completed");
  }

  // 音声準備確認フロー (Issue #491) §2-3 条件4: 全対象チャンクに空でない読み上げ原稿
  // (spoken_text) があるか。API の spoken_text フィールドは display_text へフォールバック
  // するため信頼できないので、サーバ由来の status（"ungenerated" は原稿未生成）で判定する。
  function lsAllChunksHaveSpokenText() {
    var chunks = lsState.chunks || [];
    if (!chunks.length) return false;
    return chunks.every(function (c) {
      return c && c.status && c.status !== "ungenerated";
    });
  }

  // 音声準備確認フロー (Issue #491) §2-2/§2-3: 音声生成の準備状態を1つに集約して返す。
  // "no_course" / "loading" / "content_incomplete" / "script_incomplete" / "busy" / "ready"
  function lsAudioReadinessState() {
    if (!lsState.courseId) return "no_course";
    if (lsState.generating) return "busy";
    if (!lsState.scriptsLoaded || !lsState.structureLoaded) return "loading";
    // 第 25 周 第 6 波（オーナー判断 2）: 音声生成はトピックの保存と同じく所有者だけ（サーバも 403）。
    if (!lsCourseCanSave()) return "owner_only";
    if (!lsIsCourseContentComplete() || !(lsState.chunks && lsState.chunks.length)) return "content_incomplete";
    if (!lsAllChunksHaveSpokenText()) return "script_incomplete";
    return "ready";
  }

  // 音声準備確認フロー (Issue #491) §2-3: 上記条件をすべて満たすときだけ音声生成可能。
  function lsCanGenerateAudio() {
    return lsAudioReadinessState() === "ready";
  }

  // 音声準備確認フロー (Issue #491) §3-2: 未準備時に近傍へ出す「理由」と「次の操作」。
  function lsAudioReadinessGuidance(state) {
    switch (state) {
      case "no_course":
        return { reason: "音声化するコースを選択してください", action: "コースを選択" };
      case "loading":
        return { reason: "コースの音声準備状態を確認しています", action: "完了を待つ" };
      case "content_incomplete":
        return { reason: "スライドの準備が完了していません", action: "コース内容生成を行う" };
      case "script_incomplete":
        return { reason: "読み上げ原稿が未生成のスライドがあります", action: "原稿生成を行う" };
      case "owner_only":
        // 理由の文はサーバの正本（audio_generate_notice — 頼む相手の名前入り）。
        // 第 25 周 第 8 波（IK-1071）: 押せない「→ 所有者に依頼する」をやめ、頼む中身を写す
        // ［依頼の文をコピー］（［案をコピー］と同じ受け渡し・部品はサーバの audio_request）を置く。
        return {
          reason: (lsState.courseStructure || {}).audio_generate_notice || lsCourseSaveNotice(),
          action: "",
          request: (lsState.courseStructure || {}).audio_request || null
        };
      default:
        return null;
    }
  }

  // 音声準備確認フロー (Issue #491) §3-2: コース設定メニュー内の音声生成ボタン近傍に
  // 理由と次の操作を描画する（生成可能・タスク進行中は非表示）。
  function lsRenderAudioReadinessNote() {
    var note = document.getElementById("ls-audio-readiness-note");
    if (!note) return;
    var reasonEl = document.getElementById("ls-audio-readiness-reason");
    var actionEl = document.getElementById("ls-audio-readiness-action");
    var state = lsAudioReadinessState();
    var guidance = lsAudioReadinessGuidance(state);
    if (!guidance) {
      // "ready"（生成可能）や "busy"（進捗は #ls-progress が表示）では案内を出さない。
      note.hidden = true;
      if (reasonEl) reasonEl.textContent = "";
      if (actionEl) actionEl.textContent = "";
      return;
    }
    if (reasonEl) reasonEl.textContent = guidance.reason;
    if (actionEl) {
      actionEl.textContent = guidance.action ? "→ " + guidance.action : "";
      if (guidance.request && guidance.request.label) {
        var copyBtn = document.createElement("button");
        copyBtn.type = "button";
        copyBtn.className = "ls-mini-tab";
        copyBtn.setAttribute("data-ui-anchor", "lecture-studio.audio-request-copy");
        copyBtn.textContent = guidance.request.label;
        copyBtn.addEventListener("click", lsCopyAudioRequest);
        actionEl.appendChild(copyBtn);
      }
    }
    note.hidden = false;
  }

  // 第 25 周 第 8 波（IK-1071）: 共有教員が所有者に音声を頼む文をクリップボードへ写す（DB 非変更・
  // 通知は送らない）。中身はコース名・お願いの 1 文・読み上げの言語・音声の状態（サーバの事実文）・
  // 音声の無いトピックの題名。見出しの語・知らせ（宛先の名前入り）はサーバの audio_request。
  function lsCopyAudioRequest() {
    var cs = lsState.courseStructure || {};
    var req = cs.audio_request || null;
    if (!req) return;
    var labels = req.section_labels || {};
    var langLabels = req.language_labels || {};
    var lang = lsCourseLectureLanguage();
    var missing = [];
    (cs.chapters || []).forEach(function (chapter) {
      ((chapter && chapter.topics) || []).forEach(function (t) {
        if (t && t.uses_topic_material !== false && !t.has_topic_audio && t.title) missing.push("- " + t.title);
      });
    });
    var parts = [];
    function add(key, body) {
      if (!body) return;
      parts.push("【" + (labels[key] || key) + "】\n" + body);
    }
    add("course", cs.title || "");
    add("request", req.request_line || "");
    add("language", langLabels[lang] || lang);
    add("audio_state", (cs.topic_audio_status && cs.topic_audio_status.message) || "");
    add("topics", missing.join("\n"));
    var text = parts.join("\n\n");
    var done = function () { lsShowActionStatus(req.copy_notice || "", "success"); };
    var fail = function () { lsShowActionStatus("クリップボードに写せませんでした。", "error"); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, fail);
    } else {
      fail();
    }
  }

  function lsPipelineStepVisual(step, state) {
    var task = lsState.pipelineTask || {};
    if (task.step === step && task.status === "running") return "running";
    if (task.step === step && task.status === "failed") return "error";
    if (step === "claims" && state.claimsError) return "error";
    if (step === "components" && state.componentsError) return "error";
    if (step === "graph" && state.graphError) return "error";
    if (step === "structure" && state.structureDone) return "done";
    if (step === "claims" && state.claimsDone) return "done";
    if (step === "components" && state.componentsDone) return "done";
    if (step === "graph" && state.graphDone) return "done";
    if (step === "script" && state.scriptsDone) return "done";
    if (step === "audio" && state.audioDone) return "done";
    if (state.next === step) return "next";
    return "pending";
  }

  function lsSetMenuItemState(id, enabled, visual) {
    var btn = document.getElementById(id);
    if (!btn) return;
    btn.disabled = !enabled;
    ["done", "next", "running", "error", "pending"].forEach(function (name) {
      btn.classList.toggle("ls-menu-item-" + name, visual === name);
    });
  }

  function lsUpdateCourseControls() {
    var hasCourse = Boolean(lsState.courseId);
    var busy = Boolean(lsState.generating);
    var ready = hasCourse && !busy;
    var state = lsCoursePipelineState();

    var moreMenuBtn = document.getElementById("ls-more-menu-btn");
    if (moreMenuBtn) {
      moreMenuBtn.disabled = !hasCourse;
      moreMenuBtn.classList.toggle("ls-menu-trigger-busy", busy);
    }

    // 音声準備確認フロー (Issue #491) §2-3: 音声生成の有効化は lsCanGenerateAudio() の
    // 全条件（コース選択・読み込み完了・コース内容完了・チャンク存在・全チャンクに
    // spoken_text・タスク非進行中）を満たすときのみ。理由と次の操作も近傍に描画する。
    lsSetMenuItemState("ls-audio-all-btn", lsCanGenerateAudio(), lsPipelineStepVisual("audio", state));
    lsRenderAudioReadinessNote();

    var settingsBtn = document.getElementById("ls-settings-btn");
    var courseContentBtn = document.getElementById("ls-course-content-btn");
    if (settingsBtn) settingsBtn.disabled = !hasCourse;
    if (courseContentBtn) courseContentBtn.disabled = !ready;
  }

  function lsSetCourseTaskBusy(isBusy) {
    lsState.generating = isBusy;
    lsUpdateCourseControls();
  }

  function lsPollGenericCourseTask(taskId, label, step, targetStage) {
    var retryCount = 0;
    var maxRetries = 5;
    var intervalMs = 3000;
    function poll() {
      apiFetch("/admin/tasks/" + taskId)
        .then(function (res) {
          if (!res.ok) throw new Error("Status check failed");
          return res.json();
        })
        .then(function (task) {
          retryCount = 0;
          var rd = task.result_data || {};
          var progress = rd.progress || 0;
          var generated = rd.generated || 0;
          var skipped = rd.skipped || 0;
          var failed = rd.failed || 0;
          var total = rd.total_chunks || rd.total_sections || rd.total_documents || 0;
          if (task.status === "completed") {
            clearInterval(timer);
            var doneMessage = label + "が完了しました: " + generated + "件処理 / " + skipped + "件スキップ";
            if (failed) doneMessage += " / " + failed + "件エラー（該当箇所はスキップ）";
            lsShowProgress(doneMessage, failed ? "warning" : "success");
            lsState.pipelineTask = failed
              ? { step: step || "", stage: targetStage || "", status: "failed" }
              : null;
            lsSetCourseTaskBusy(false);
            lsLoadScripts(lsState.courseId);
          } else if (task.status === "failed") {
            clearInterval(timer);
            lsState.pipelineTask = { step: step || "", stage: targetStage || "", status: "failed" };
            lsShowProgress(label + "に失敗しました: " + (task.error_message || "不明なエラー"), "error");
            lsSetCourseTaskBusy(false);
          } else {
            if (targetStage) lsState.pipelineTask = { step: step || "", stage: targetStage, status: "running" };
            var progressMessage = label + "中... (" + generated + " / " + total + " — " + progress + "%)";
            if (failed) progressMessage += " / エラー " + failed + "件はスキップ";
            lsShowProgress(progressMessage, "info");
          }
        })
        .catch(function () {
          retryCount++;
          if (retryCount >= maxRetries) {
            clearInterval(timer);
            lsShowProgress(label + "の進捗確認に失敗しました。", "error");
            lsState.pipelineTask = { step: step || "", stage: targetStage || "", status: "failed" };
            lsSetCourseTaskBusy(false);
          }
        });
    }
    var timer = setInterval(poll, intervalMs);
    poll();
  }

  function lsReanalyzeStructure() {
    lsState.pipelineTask = { step: "structure", status: "running" };
    lsSetCourseTaskBusy(true);
    lsShowProgress("構造の再解析を開始しています...", "info");

    apiFetch("/admin/courses/" + lsState.courseId + "/structure/reanalyze", {
      method: "POST",
      body: "{}",
    })
      .then(function (res) {
        if (!res.ok) {
          return res.json().then(function (errBody) {
            var msg = (errBody && errBody.detail) || "構造の再解析を開始できませんでした";
            throw new Error(msg);
          }, function () {
            throw new Error("構造の再解析を開始できませんでした");
          });
        }
        return res.json();
      })
      .then(function (data) {
        _lsPollStructureTask(data.task_id, data.total_materials || 0);
      })
      .catch(function (err) {
        lsState.pipelineTask = { step: "structure", status: "failed" };
        lsShowProgress("構造の再解析に失敗しました: " + (err.message || "不明なエラー"), "error");
        lsSetCourseTaskBusy(false);
      });
  }

  function _lsPollStructureTask(taskId, totalMaterials) {
    var retryCount = 0;
    var maxRetries = 5;
    var intervalMs = 3000;

    function poll() {
      apiFetch("/admin/tasks/" + taskId)
        .then(function (res) {
          if (!res.ok) throw new Error("Status check failed");
          return res.json();
        })
        .then(function (task) {
          retryCount = 0;
          var rd = task.result_data || {};
          var processed = rd.processed_materials || 0;
          var updated = rd.updated_chunks || 0;
          var errors = rd.errors || 0;
          var progress = rd.progress || 0;
          var total = totalMaterials || rd.total_materials || 0;

          if (task.status === "completed") {
            clearInterval(timer);
            lsState.pipelineTask = null;
            lsShowProgress(
              "構造の再解析完了: " + processed + "件の教材 / " + updated + "件のチャンクを更新",
              "success"
            );
            lsSetCourseTaskBusy(false);
            lsLoadScripts(lsState.courseId);
          } else if (task.status === "failed") {
            clearInterval(timer);
            lsState.pipelineTask = { step: "structure", status: "failed" };
            lsShowProgress(
              "構造の再解析に失敗しました: " + (task.error_message || (errors + "件のエラー")),
              "error"
            );
            lsSetCourseTaskBusy(false);
            lsLoadScripts(lsState.courseId);
          } else {
            lsShowProgress(
              "構造の再解析中... (" + processed + " / " + total + "教材、更新チャンク " + updated + "件 — " + progress + "%)",
              "info"
            );
          }
        })
        .catch(function () {
          retryCount++;
          if (retryCount >= maxRetries) {
            clearInterval(timer);
            lsShowProgress("進捗確認に失敗しました。ページをリロードして状況を確認してください。", "error");
            lsState.pipelineTask = { step: "structure", status: "failed" };
            lsSetCourseTaskBusy(false);
          }
        });
    }

    var timer = setInterval(poll, intervalMs);
    poll();
  }

  function lsBatchGenerate() {
    lsState.pipelineTask = { step: "script", status: "running" };
    lsSetCourseTaskBusy(true);
    lsShowProgress("スクリプト生成を開始しています...", "info");

    apiFetch("/admin/courses/" + lsState.courseId + "/lecture-scripts/generate", {
      method: "POST",
      // M層 Phase 3（§6.3）: 現時点でこの一括生成関数を呼び出す UI 導線は無い
      // （原稿の一括生成は自動パイプライン kickAutoPipeline 経由のみが実運用経路。
      // admin.js 側に委譲）。将来この関数を呼ぶ導線を復活・追加する場合に備え、
      // 既存の「AIアシスタント」モデルチップの選択を here でも尊重しておく。
      body: JSON.stringify({ override: false, model: _lsRewriteModel() }),
    })
      .then(function (res) {
        if (!res.ok) {
          return res.json().then(function (errBody) {
            var msg = (errBody && errBody.detail) || "スクリプト生成を開始できませんでした";
            throw new Error(msg);
          }, function () {
            throw new Error("スクリプト生成を開始できませんでした");
          });
        }
        return res.json();
      })
      .then(function (data) {
        var taskId = data.task_id;
        var totalChunks = data.total_chunks || 0;
        lsShowProgress("スクリプト生成中... (0 / " + totalChunks + ")", "info");
        _lsPollGenerateTask(taskId, totalChunks);
      })
      .catch(function (err) {
        lsState.pipelineTask = { step: "script", status: "failed" };
        lsShowProgress("生成に失敗しました: " + (err.message || "不明なエラー"), "error");
        lsSetCourseTaskBusy(false);
      });
  }

  function _lsPollGenerateTask(taskId, totalChunks) {
    var retryCount = 0;
    var maxRetries = 5;
    var intervalMs = 3000;

    function poll() {
      apiFetch("/admin/tasks/" + taskId)
        .then(function (res) {
          if (!res.ok) throw new Error("Status check failed");
          return res.json();
        })
        .then(function (task) {
          retryCount = 0;

          var rd = task.result_data || {};
          var generated = rd.generated || 0;
          var skipped = rd.skipped || 0;
          var progress = rd.progress || 0;
          var processed = generated + skipped;

          if (task.status === "completed") {
            clearInterval(timer);
            // Issue #139: 自動パイプラインの場合は音声タスクへチェイン
            if (rd.next_task_id) {
              lsState.pipelineTask = { step: "audio", status: "running" };
              lsShowProgress(
                "原稿生成完了 (" + generated + "件生成 / " + skipped + "件スキップ)。続いて音声生成を開始します...",
                "info"
              );
              // チャンクリストを更新（spoken_text が埋まった状態を反映）
              apiFetch("/admin/courses/" + lsState.courseId + "/lecture-scripts")
                .then(function (res) { return res.ok ? res.json() : []; })
                .then(function (chunks) {
                  if (lsState.courseId) {
                    lsState.chunks = chunks;
                    lsRenderChunkList();
                    // ボタンは音声生成中のため再度無効化
                    lsSetCourseTaskBusy(true);
                  }
                })
                .catch(function () {});
              _lsPollAudioTask(rd.next_task_id, totalChunks);
              return;
            }
            lsShowProgress(
              "生成完了: " + generated + "件生成 / " + skipped + "件スキップ (全" + totalChunks + "件)",
              "success"
            );
            lsState.pipelineTask = null;
            lsSetCourseTaskBusy(false);
            lsLoadScripts(lsState.courseId);
          } else if (task.status === "failed") {
            clearInterval(timer);
            lsState.pipelineTask = { step: "script", status: "failed" };
            lsShowProgress("生成に失敗しました: " + (task.error_message || "不明なエラー"), "error");
            lsSetCourseTaskBusy(false);
          } else {
            // pending / processing
            lsShowProgress(
              "スクリプト生成中... (" + processed + " / " + totalChunks + " — " + progress + "%)",
              "info"
            );
          }
        })
        .catch(function () {
          retryCount++;
          if (retryCount >= maxRetries) {
            clearInterval(timer);
            lsShowProgress("進捗確認に失敗しました。ページをリロードして状況を確認してください。", "error");
            lsState.pipelineTask = { step: "script", status: "failed" };
            lsSetCourseTaskBusy(false);
          }
        });
    }

    var timer = setInterval(poll, intervalMs);
    poll();
  }

  function lsConfirmCourseContentGeneration() {
    var existing = document.getElementById("ls-course-content-confirm");
    if (existing) existing.remove();
    var overlay = document.createElement("div");
    overlay.id = "ls-course-content-confirm";
    overlay.className = "ls-settings-modal";
    overlay.innerHTML =
      '<div class="ls-settings-dialog" style="max-width:420px">' +
        '<div class="ls-settings-head">' +
          '<h3>コース内容生成</h3>' +
          '<button id="ls-course-content-confirm-close" class="lecture-chat-close" type="button">&times;</button>' +
        '</div>' +
        '<p style="font-size:13px;line-height:1.7;color:var(--color-text-secondary);margin:0 0 16px">コース内容を再作成します。既に作成済の内容は上書きされます。</p>' +
        '<div class="ls-settings-actions">' +
          '<button id="ls-course-content-cancel" class="admin-action-btn" type="button">キャンセル</button>' +
          '<button id="ls-course-content-run" class="admin-action-btn" type="button" style="background:var(--color-text-success);color:#fff">実行</button>' +
        '</div>' +
      '</div>';
    document.body.appendChild(overlay);
    function close() { overlay.remove(); }
    document.getElementById("ls-course-content-confirm-close").addEventListener("click", close);
    document.getElementById("ls-course-content-cancel").addEventListener("click", close);
    overlay.addEventListener("click", function (e) {
      if (e.target === overlay) close();
    });
    document.getElementById("ls-course-content-run").addEventListener("click", function () {
      close();
      lsGenerateCourseContent();
    });
  }

  function lsGenerateCourseContent() {
    lsState.pipelineTask = { step: "course_content", status: "running" };
    lsSetCourseTaskBusy(true);
    lsShowProgress("コース内容生成を開始しています...", "info");

    apiFetch("/admin/courses/" + lsState.courseId + "/course-content/generate", {
      method: "POST",
      body: "{}",
    })
      .then(function (res) {
        if (!res.ok) {
          return res.json().then(function (errBody) {
            throw new Error((errBody && errBody.detail) || "コース内容生成を開始できませんでした");
          }, function () {
            throw new Error("コース内容生成を開始できませんでした");
          });
        }
        return res.json();
      })
      .then(function (data) {
        lsShowProgress("コース内容生成中... (0%)", "info");
        lsPollCourseContentTask(data.task_id);
      })
      .catch(function (err) {
        lsState.pipelineTask = { step: "course_content", status: "failed" };
        lsShowProgress("コース内容生成に失敗しました: " + (err.message || "不明なエラー"), "error");
        lsSetCourseTaskBusy(false);
      });
  }

  function lsPollCourseContentTask(taskId) {
    var retryCount = 0;
    var maxRetries = 5;
    var intervalMs = 3000;

    function poll() {
      apiFetch("/admin/tasks/" + taskId)
        .then(function (res) {
          if (!res.ok) throw new Error("Status check failed");
          return res.json();
        })
        .then(function (task) {
          retryCount = 0;
          var rd = task.result_data || {};
          var progress = rd.progress || 0;
          if (task.status === "completed") {
            clearInterval(timer);
            lsState.pipelineTask = null;
            lsShowProgress("コース内容生成が完了しました", "success");
            lsSetCourseTaskBusy(false);
            if (lsState.courseId) {
              lsLoadScripts(lsState.courseId);
              lsLoadCourseStructure(lsState.courseId);
            }
          } else if (task.status === "failed") {
            clearInterval(timer);
            lsState.pipelineTask = { step: "course_content", status: "failed" };
            lsShowProgress("コース内容生成に失敗しました: " + (task.error_message || "不明なエラー"), "error");
            lsSetCourseTaskBusy(false);
            if (lsState.courseId) lsLoadCourseStructure(lsState.courseId);
          } else {
            lsShowProgress("コース内容生成中... (" + progress + "%)", "info");
          }
        })
        .catch(function () {
          retryCount++;
          if (retryCount >= maxRetries) {
            clearInterval(timer);
            lsShowProgress("コース内容生成の進捗確認に失敗しました。", "error");
            lsState.pipelineTask = { step: "course_content", status: "failed" };
            lsSetCourseTaskBusy(false);
          }
        });
    }

    var timer = setInterval(poll, intervalMs);
    poll();
  }

  function lsBatchAudio(language) {
    // レクチャースライド同期 + 音声言語切替 (migration 040 Phase 3/4): 言語は
    // #ls-audio-lang-modal で選択された値（省略時は現在のコース設定言語）を送る。
    // バックエンドが language を未対応でも body に余分なフィールドがあるだけで無害。
    var selectedLanguage = language || lsCourseLectureLanguage();
    lsState.pipelineTask = { step: "audio", status: "running" };
    lsSetCourseTaskBusy(true);
    lsShowProgress("音声生成を開始しています...", "info");

    apiFetch("/admin/courses/" + lsState.courseId + "/lecture-audio/generate", {
      method: "POST",
      body: JSON.stringify({ language: selectedLanguage }),
    })
      .then(function (res) {
        if (!res.ok) {
          return res.json().then(function (errBody) {
            var msg = (errBody && errBody.detail) || "音声生成を開始できませんでした";
            throw new Error(msg);
          }, function () {
            throw new Error("音声生成を開始できませんでした");
          });
        }
        return res.json();
      })
      .then(function (data) {
        var taskId = data.task_id;
        var totalChunks = data.total_chunks || 0;
        lsShowProgress("音声生成中... (0 / " + totalChunks + ")", "info");
        _lsPollAudioTask(taskId, totalChunks);
      })
      .catch(function (err) {
        lsState.pipelineTask = { step: "audio", status: "failed" };
        lsShowProgress("音声生成に失敗しました: " + (err.message || "不明なエラー"), "error");
        lsSetCourseTaskBusy(false);
      });
  }

  function _lsPollAudioTask(taskId, totalChunks) {
    var retryCount = 0;
    var maxRetries = 5;
    var intervalMs = 3000;

    function poll() {
      apiFetch("/admin/tasks/" + taskId)
        .then(function (res) {
          if (!res.ok) throw new Error("Status check failed");
          return res.json();
        })
        .then(function (task) {
          retryCount = 0;

          var rd = task.result_data || {};
          var generated = rd.generated || 0;
          var skipped = rd.skipped || 0;
          var errors = rd.errors || 0;
          var progress = rd.progress || 0;
          var processed = generated + skipped + errors;
          // レクチャースライド同期 + 音声言語切替 (migration 040 Phase 4): 言語切替時は
          // 「原稿再生成 → 音声生成」のチェーンが result_data.phase で進捗する
          // （フィールド未実装でも動くよう防御的に、無ければ従来表示のまま）。
          var phase = rd.phase;
          var phaseLabel = phase === "script" ? "原稿再生成中... " : "音声生成中... ";

          if (task.status === "completed") {
            clearInterval(timer);
            lsState.pipelineTask = errors > 0 ? { step: "audio", status: "failed" } : null;
            lsShowProgress(
              "音声生成完了: " + generated + "件生成 / " + skipped + "件スキップ" +
              (errors > 0 ? " / " + errors + "件エラー" : "") +
              " (全" + totalChunks + "件)",
              errors > 0 ? "error" : "success"
            );
            lsSetCourseTaskBusy(false);
            lsLoadScripts(lsState.courseId);
            if (lsState.courseId) lsLoadSettings(lsState.courseId);
          } else if (task.status === "failed") {
            clearInterval(timer);
            lsState.pipelineTask = { step: "audio", status: "failed" };
            lsShowProgress("音声生成に失敗しました: " + (task.error_message || "不明なエラー"), "error");
            lsSetCourseTaskBusy(false);
          } else {
            // pending / processing
            lsShowProgress(
              phaseLabel + "(" + processed + " / " + totalChunks + " — " + progress + "%)",
              "info"
            );
          }
        })
        .catch(function () {
          retryCount++;
          if (retryCount >= maxRetries) {
            clearInterval(timer);
            lsShowProgress("進捗確認に失敗しました。ページをリロードして状況を確認してください。", "error");
            lsState.pipelineTask = { step: "audio", status: "failed" };
            lsSetCourseTaskBusy(false);
          }
        });
    }

    var timer = setInterval(poll, intervalMs);
    poll();
  }

  function lsSaveScript() {
    if (lsState.selectedScope && lsState.selectedScope.type === "course_topic") {
      lsSaveCourseTopicDraft();
      return;
    }
    if (!lsState.selectedChunkId) return;

    var displayEl = document.getElementById("ls-display-text");
    var spokenEl = document.getElementById("ls-spoken-text");
    var chunk = lsGetSelectedChunk();
    var displayText = displayEl ? displayEl.value : "";
    var spokenText = spokenEl ? spokenEl.value : displayText;
    document.getElementById("ls-save-btn").disabled = true;
    lsShowActionStatus("保存中...", "info");

    apiFetch("/admin/chunks/" + lsState.selectedChunkId + "/lecture-script", {
      method: "PUT",
      body: JSON.stringify({ display_text: displayText, spoken_text: spokenText, formulas: (chunk && chunk.formulas) || [] }),
    })
      .then(function (res) {
        if (!res.ok) throw new Error("Save failed");
        return res.json();
      })
      .then(function () {
        lsShowActionStatus("保存しました", "success");
        // Update local state
        for (var i = 0; i < lsState.chunks.length; i++) {
          if (lsState.chunks[i].chunk_id === lsState.selectedChunkId) {
            lsState.chunks[i].display_text = displayText;
            lsState.chunks[i].text = displayText;
            lsState.chunks[i].spoken_text = spokenText;
            lsState.chunks[i].status = "edited";
            break;
          }
        }
        lsRenderChunkList();
      })
      .catch(function () {
        lsShowActionStatus("保存に失敗しました", "error");
      })
      .finally(function () {
        document.getElementById("ls-save-btn").disabled = false;
      });
  }

  function lsSaveCourseTopicDraft() {
    var topic = lsGetSelectedCourseTopic();
    if (!lsState.courseId || !topic) return;
    var materialEl = document.getElementById("ls-course-material-text");
    var payload = {
      chapter_index: lsState.selectedScope.chapterIndex,
      topic_index: lsState.selectedScope.topicIndex,
      key_concepts: lsSplitLines((document.getElementById("ls-course-key-concepts") || {}).value),
      student_material: {
        source_format: "eg-markdown-v1",
        source_text: materialEl ? materialEl.value : lsTopicStudentMaterialSource(topic),
      },
      spoken_script: (document.getElementById("ls-course-spoken-script") || {}).value || "",
      cautions: lsSplitLines((document.getElementById("ls-course-cautions") || {}).value),
      check_questions: lsCollectCheckQuestions(),
    };
    // IK-0878: 教材欄と読み上げ欄の区切りの数が合わず 1 枚に統合されて配信される状態なら、
    // 同じ内容につき 1 回だけ確かめる（文はプレビューの分割応答の事実文）。
    var splitState = lsState.courseSlideSplit;
    var signature = String(payload.student_material.source_text || "") + "\u0000" + String(payload.spoken_script || "");
    if (splitState && splitState.mismatch && splitState.topicId === (topic.id || "") &&
        splitState.signature === signature && lsState.courseSlideConfirmed !== signature) {
      if (!window.confirm((splitState.notes || []).join("\n") || "このまま保存すると 1 枚に統合して配信されます。")) return;
      lsState.courseSlideConfirmed = signature;
    }
    document.getElementById("ls-save-btn").disabled = true;
    lsShowActionStatus("保存中...", "info");
    apiFetch("/admin/courses/" + encodeURIComponent(lsState.courseId) +
      "/lecture-studio/course-topics/" + encodeURIComponent(topic.id || lsState.selectedScope.topicId || ""), {
      method: "PUT",
      body: JSON.stringify(payload),
    })
      .then(function (res) {
        // IK-0908: 失敗の理由（403 = 保存は所有者だけ 等）はサーバの detail をそのまま言う。
        return res.json().catch(function () { return {}; }).then(function (body) {
          if (!res.ok) throw new Error(lsApiDetailText(body) || "保存に失敗しました");
          return body;
        });
      })
      .then(function (data) {
        topic.key_concepts = payload.key_concepts;
        topic.student_material = payload.student_material;
        topic.spoken_script = payload.spoken_script;
        topic.cautions = payload.cautions;
        topic.check_questions = payload.check_questions;
        topic.status = "generated";
        // IK-0877: 保存がこのトピックの音声を消したときは、その事実（サーバの文）を告げる。
        if (data && data.audio_invalidated) topic.has_topic_audio = false;
        lsShowActionStatus(
          "授業用ドラフトを保存しました" + (data && data.notice ? "。" + data.notice : "") +
            // IK-0915: この保存がいつ受講者に届くか（サーバの事実文）。
            (data && data.delivery && data.delivery.message ? " " + data.delivery.message : "") +
            // IK-1053: 版ありなら、発行の後に保存した変更がある事実（サーバの文）。
            (data && data.delivery && data.delivery.unpublished_changes_note ? " " + data.delivery.unpublished_changes_note : ""),
          "success"
        );
        lsRenderCourseStructure();
        // IK-0910: 根拠リンク・付録の状態などサーバの派生を取り直す。
        lsRefreshTopicServerFacts(topic);
      })
      .catch(function (err) {
        lsShowActionStatus((err && err.message) || "保存に失敗しました", "error");
      })
      .finally(function () {
        document.getElementById("ls-save-btn").disabled = !lsCourseCanSave();
      });
  }

  function lsRewriteScript() {
    if (lsState.selectedScope && lsState.selectedScope.type === "course_topic") {
      lsRewriteCourseTopicDraft();
      return;
    }
    if (!lsState.selectedChunkId) return;

    var prompt = document.getElementById("ls-rewrite-prompt").value.trim();
    if (!prompt) {
      lsShowActionStatus("指示を入力してください", "error");
      return;
    }

    document.getElementById("ls-rewrite-btn").disabled = true;
    lsShowActionStatus("AIで提案中...", "info");
    var view = lsState.view || "edit";
    var theoryComponents = [];
    if (view === "theory") {
      theoryComponents = lsState.componentsByChunk[lsState.selectedChunkId] || [];
      if (!theoryComponents.length) {
        lsShowActionStatus("論理要素候補を先に抽出してください", "error");
        document.getElementById("ls-rewrite-btn").disabled = false;
        return;
      }
    }

    apiFetch("/admin/chunks/" + lsState.selectedChunkId + "/lecture-script/rewrite", {
      method: "POST",
      body: JSON.stringify({
        prompt: prompt,
        narration_persona: lsState.settings.narration_persona || "",
        studio_view: view,
        theory_components: theoryComponents,
        // M層 Phase 3（§6.3）: この実行だけのモデル上書き。未選択ならサーバ既定に委ねる。
        model: _lsRewriteModel(),
      }),
    })
      .then(function (res) {
        if (!res.ok) throw new Error("Rewrite failed");
        return res.json();
      })
      .then(function (data) {
        if (view === "theory") {
          lsApplyTheorySuggestions(data.theory_components || []);
          return;
        }
        // Update editor
        document.getElementById("ls-display-text").value = data.display_text || data.spoken_text;
        document.getElementById("ls-spoken-text").value = data.spoken_text;
        lsRenderDisplayPreview();
        lsRenderFormulas(data.formulas || []);
        lsShowActionStatus(view === "audio" ? "読み上げ文を更新しました" : "提案を反映しました", "success");
        // Update local state
        for (var i = 0; i < lsState.chunks.length; i++) {
          if (lsState.chunks[i].chunk_id === lsState.selectedChunkId) {
            lsState.chunks[i].display_text = data.display_text || data.spoken_text;
            lsState.chunks[i].text = data.display_text || data.spoken_text;
            lsState.chunks[i].spoken_text = data.spoken_text;
            lsState.chunks[i].formulas = data.formulas || [];
            lsState.chunks[i].status = "edited";
            break;
          }
        }
        lsRenderChunkList();
      })
      .catch(function () {
        lsShowActionStatus("AI提案に失敗しました", "error");
      })
      .finally(function () {
        document.getElementById("ls-rewrite-btn").disabled = false;
      });
  }

  function lsRewriteCourseTopicDraft() {
    var topic = lsGetSelectedCourseTopic();
    if (!lsState.courseId || !topic) return;
    var prompt = document.getElementById("ls-rewrite-prompt").value.trim();
    if (!prompt) {
      lsShowActionStatus("指示を入力してください", "error");
      return;
    }
    var payload = {
      prompt: prompt,
      chapter_index: lsState.selectedScope.chapterIndex,
      topic_index: lsState.selectedScope.topicIndex,
      key_concepts: lsSplitLines((document.getElementById("ls-course-key-concepts") || {}).value),
      student_material: {
        source_format: "eg-markdown-v1",
        source_text: (document.getElementById("ls-course-material-text") || {}).value || lsTopicStudentMaterialSource(topic),
      },
      spoken_script: (document.getElementById("ls-course-spoken-script") || {}).value || "",
      cautions: lsSplitLines((document.getElementById("ls-course-cautions") || {}).value),
      check_questions: lsCollectCheckQuestions(),
      // M層 Phase 3（§6.3）: この実行だけのモデル上書き。未選択ならサーバ既定に委ねる。
      model: _lsRewriteModel(),
    };
    document.getElementById("ls-rewrite-btn").disabled = true;
    lsShowActionStatus("AIで提案中...", "info");
    apiFetch("/admin/courses/" + encodeURIComponent(lsState.courseId) +
      "/lecture-studio/course-topics/" + encodeURIComponent(topic.id || lsState.selectedScope.topicId || "") + "/draft/rewrite", {
      method: "POST",
      body: JSON.stringify(payload),
    })
      .then(function (res) {
        if (!res.ok) throw new Error("Rewrite failed");
        return res.json();
      })
      .then(function (data) {
        // IK-0874: 根拠が無く AI を呼ばなかった（skipped）ときは下書きに触れず、事実文だけ出す。
        if (data && data.skipped) {
          lsShowActionStatus(data.notice || "AI提案を実行しませんでした", "info");
          return;
        }
        topic.key_concepts = data.key_concepts || [];
        topic.student_material = data.student_material || { source_format: "eg-markdown-v1", source_text: "" };
        topic.spoken_script = data.spoken_script || "";
        topic.cautions = data.cautions || [];
        topic.check_questions = lsNormalizeCheckQuestions(data.check_questions || []);
        // IK-0948: 教員宛ての申し送りは注意点に入れず、知らせに並べる（学生には見せない）。
        var handoff = (data.handoff_notes || []).filter(function (t) { return !!t; });
        // IK-0978: ［案をコピー］が申し送りも写せるよう、案と一緒に画面の状態に持っておく。
        lsState.rewriteHandoff = { topicId: topic.id || "", notes: handoff.slice() };
        // 応答が下書きを変えなかったときは「反映しました」と言わない（サーバの notice を出す）。
        // IK-0909: 根拠を省いて渡したときはその事実を添える。IK-0950: 保存できない閲覧者には
        // サーバが notice 自体を置き換えるので、保存不可の文（save_notice）は継ぎ足さない。
        var extra = [data.grounding_notice, data.can_save === false ? "" : data.save_notice]
          .concat(handoff.length ? ["申し送り: " + handoff.join(" / ")] : [])
          .filter(function (t) { return !!t; }).join(" ");
        lsShowActionStatus(
          (data.notice || "提案を反映しました。保存すると確定します。") + (extra ? " " + extra : ""),
          data.changed === false ? "info" : "success"
        );
        lsRenderSelectedCourseTopic(topic);
      })
      .catch(function () {
        lsShowActionStatus("AI提案に失敗しました", "error");
      })
      .finally(function () {
        document.getElementById("ls-rewrite-btn").disabled = false;
      });
  }

  // IK-0950: 保存できない閲覧者が試した案（編集欄の中身）をクリップボードへ写す（DB 非変更）。
  // IK-0978: 写す区画は教材欄・読み上げ原稿・注意点・確認問題・申し送り。知らせは写した区画の名前と
  // 渡す相手（所有者の表示名）を言う（文の正本はサーバの proposal_copy_notice）。
  function lsCopyRewriteProposal() {
    var parts = [];
    var names = [];
    var material = (document.getElementById("ls-course-material-text") || {}).value || "";
    var spoken = (document.getElementById("ls-course-spoken-script") || {}).value || "";
    var cautions = (document.getElementById("ls-course-cautions") || {}).value || "";
    var questions = [];
    try {
      questions = (lsCollectCheckQuestions() || []).map(function (q, i) {
        var text = (q && q.question) || "";
        var answer = (q && q.model_answer) || "";
        return text ? (i + 1) + ". " + text + (answer ? "\n   答えの要点: " + answer : "") : "";
      }).filter(function (t) { return !!t; });
    } catch (e) {
      questions = [];
    }
    var topic = lsGetSelectedCourseTopic() || {};
    var handoffState = lsState.rewriteHandoff || {};
    var handoff = handoffState.topicId === (topic.id || "") ? (handoffState.notes || []) : [];
    function add(name, body) {
      if (!body) return;
      parts.push("【" + name + "】\n" + body);
      names.push(name);
    }
    add("教材欄", material);
    add("読み上げ原稿", spoken);
    add("注意点", cautions);
    add("確認問題", questions.join("\n"));
    add("申し送り", handoff.join("\n"));
    var text = parts.join("\n\n");
    if (!text) {
      lsShowActionStatus("写す案がありません", "info");
      return;
    }
    var template = (lsState.courseStructure || {}).proposal_copy_notice ||
      "{sections}をクリップボードに写しました。所有者に渡してください。";
    var doneText = template.replace("{sections}", names.join("・"));
    var done = function () { lsShowActionStatus(doneText, "success"); };
    var fail = function () { lsShowActionStatus("クリップボードに写せませんでした。編集欄から選んで写してください。", "error"); };
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(done, fail);
    } else {
      fail();
    }
  }

  function lsApplyTheorySuggestions(components) {
    if (!components || !components.length) {
      lsShowActionStatus("論理要素の提案はありませんでした", "error");
      return;
    }
    var byId = {};
    (lsState.componentsByChunk[lsState.selectedChunkId] || []).forEach(function (c) {
      byId[c.id] = c;
    });
    var saves = components.map(function (suggested) {
      var current = byId[suggested.id] || suggested;
      var merged = lsMergeTheorySuggestion(current, suggested);
      merged.id = current.id || suggested.id;
      merged.course_id = current.course_id || suggested.course_id || lsState.courseId;
      merged.primary_chunk_id = current.primary_chunk_id || suggested.primary_chunk_id || lsState.selectedChunkId;
      merged.status = merged.status || "candidate";
      lsUpdateTheoryInState(merged);
      return lsPersistTheoryComponent(merged);
    });
    Promise.all(saves)
      .then(function (savedList) {
        savedList.forEach(function (saved) {
          if (saved) lsUpdateTheoryInState(saved);
        });
        lsShowActionStatus("論理要素の提案を反映しました", "success");
        lsRenderWorkspace();
        lsRenderChunkList();
      })
      .catch(function () {
        lsShowActionStatus("論理要素提案の保存に失敗しました", "error");
      });
  }

  function lsMergeTheorySuggestion(current, suggested) {
    var merged = Object.assign({}, current, suggested);
    // inputs / outputs are structural data derived from DSL. Never accept LLM edits.
    merged.inputs = current.inputs || [];
    merged.outputs = current.outputs || [];
    if ((!suggested.source_chunks || !suggested.source_chunks.length) && current.source_chunks) {
      merged.source_chunks = current.source_chunks;
    }
    return merged;
  }

  // ============================================================================
  // ↑↑↑ 移設ここまで ↑↑↑
  // ============================================================================

  // ── 公開 API ────────────────────────────────────────────────────────

  function init(options) {
    if (initialized) return;
    options = options || {};
    deps.apiFetch = options.apiFetch || null;
    deps.apiFetchRaw = options.apiFetchRaw || null;
    deps.escHtml = options.escHtml || null;
    deps.onTabActivate = options.onTabActivate || null;
    deps.state = options.state || null;
    state = deps.state;

    // 教材図スタジオ（teaching_figure_studio_design.md §6.1）: 呼び出し元は
    // 本モジュールだけなので、依存の注入もここで行う（admin.js から見た
    // 起動点を増やさない）。init は冪等。
    if (window.FigureStudio && window.FigureStudio.init) {
      window.FigureStudio.init({
        apiFetch: deps.apiFetch,
        apiFetchRaw: deps.apiFetchRaw,
        escHtml: deps.escHtml
      });
    }

    initLectureStudio();
    _lsInitRewriteModelChip();
    initialized = true;
  }

  // 教材管理タブのエクスポートボタンから呼ばれる（旧 lsOpenExportModal の公開ラッパ）。
  function openExportModal(context) {
    lsOpenExportModal(context);
  }

  // Admin Copilot の registerScreenContext("lecture-studio", ...) から呼ばれる。
  // lsState はモジュール読み込み時点で既定値を持つため、init() 前に呼ばれても安全に空を返す。
  function getScreenContext() {
    var chunks = (lsState && lsState.chunks) ? lsState.chunks : [];
    return {
      selection: {
        chunk_id: lsState ? lsState.selectedChunkId : null,
        course_id: lsState ? lsState.courseId : null
      },
      visible_entities: chunks.slice(0, 20).map(function (c) {
        return { type: "chunk", id: c.chunk_id, title: (c.display_text || "").slice(0, 40) };
      })
    };
  }

  window.LectureStudio = {
    init: init,
    openExportModal: openExportModal,
    getScreenContext: getScreenContext,
    // グラフ描画の正本の公開面（graph_dialogue_review_design.md §6 / GR8）。
    // グラフレビュー画面（admin-graph-review.js）が同じレイアウト・スタイル・語彙で
    // 描画するために使う。ここに列挙するのは lsState 非依存の純関数のみ。
    graphView: {
      nodeId: lsGraphNodeId,
      filterByLayer: lsGraphFilterByLayer,
      layerOptions: lsGraphLayerOptions,
      layoutPositions: lsGraphLayoutPositions,
      displayEdges: lsGraphDisplayEdges,
      visNodeSpec: lsGraphVisNodeSpec,
      visEdgeSpec: lsGraphVisEdgeSpec,
      networkOptions: lsGraphNetworkOptions,
      semanticLabel: lsGraphSemanticLabel,
      detailHeading: lsGraphDetailHeading,
      nodeTooltip: lsGraphNodeTooltip,
      roleLabel: lsGraphRoleLabel,
      sourceBackingLabel: lsGraphSourceBackingLabel,
      reviewReasonLabel: lsGraphReviewReasonLabel,
      edgeLabel: lsGraphEdgeLabel,
      // 地の文に混ざる TeX（$…$ / \(…\) / $$…$$）を数式として描画する共通口。
      inlineMathHtml: lsInlineMathHtml
    }
  };
})();
