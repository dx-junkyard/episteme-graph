/**
 * 論文の図解（Paper Visual Explainer, PV層）— 教員の確認画面
 * 正本: docs/features/paper_visual_explainer_design.md（§7.3〜7.4・§8・§9・§10.1・§11、PV1/PV5/PV7/PV9）
 *
 * 教材管理「アップロード済み教材」の各行の「⋯」メニュー「図解…」から開くモーダル。
 * 図は並びの順に 1 枚ずつ、共有レンダラ window.PaperPlates.render で学習者と同じ見た目に描き、
 * 各図の横（狭い幅では下）に確認の欄（状態・事実文・出所・照合の指摘・読み上げ原稿・操作）を置く。
 *
 * - ES5 / IIFE。window.VisualExplainer を公開。admin.js の initApp() から init({ apiFetch }) で DI。
 * - 文字は必ず textContent で置く（DTO の文字列を innerHTML に入れない。図の中身はレンダラに任せる）。
 * - 事実文（前の解析結果から作られている・数え上げ・照合なし・音声なし・復元由来）は DTO にあるものだけを描く
 *   （このファイルに事実文を持たない）。confidence・点数・件数のバッジは出さない（PV7）。
 * - 承認は教員のボタン操作だけ（PV1）。AI の応答（propose の結果・照合の指摘）から承認・見送りを呼ぶ経路は無い。
 * - ポーリングしない。再読込は操作の成功後だけ。音声の「まとめて生成」も 1 枚ずつ順に呼ぶだけ。
 * - 図の型の日本語は core/label_vocab.py::PLATE_TYPE_LABELS の逐語ミラー（テストが一致を固定する）。
 */
(function () {
  "use strict";

  var deps = { apiFetch: null };

  // 図の型の日本語（正本 core/label_vocab.py::PLATE_TYPE_LABELS の逐語ミラー）。
  var PLATE_TYPE_LABELS = {
    "glance": "一枚で",
    "chain": "流れ",
    "lanes": "段取り",
    "comparison": "比較の表",
    "range": "数値の範囲",
    "premises": "前提",
    "scene": "舞台",
    "peaks": "山の比較",
    "plane_regions": "平面の領域",
    "elimination": "消える量と残る量",
    "scatter_pair": "場と選ばれた点",
    "dist_shape": "分布の形",
    "curve_window": "曲線の読みどころ",
    "fraction_bars": "割合の棒",
    "inflow": "流れ込み",
    "rescaled_ruler": "2 つの物差し",
    "mix_separate": "混ざりと分離",
    "scale_layers": "大小のスケール",
    "curved_space": "曲がった空間",
    "expanding_grid": "広がる空間",
    "structure_web": "網の目の構造",
    "sightline_distortion": "視線方向のずれ",
    "point_tuples": "点の組",
    "nested_zoom": "大きさの段階",
    "sky_shells": "距離ごとの殻",
    "clump_anatomy": "塊の内と外",
    "worldlines": "時間の中の軌跡",
    "mesh_scales": "網目の粗さごとの強さ",
    "fluid_response": "流れるものの性質",
    "structure_growth": "構造の育ち方",
    "field_map": "場の地図",
    "question_fork": "大きな問いの分かれ道",
    "particle_decay": "粒子の崩壊",
    "collision_event": "衝突と跡",
    "apparatus": "装置",
    "landscape_surface": "起伏の面",
    "projection_shadow": "押しつぶした影",
    "model_knobs": "模型のつまみ",
    "freeform": "自由に描いた図"
  };

  // 「図解を作る」「作り直す」「指摘を反映して作り直す」を押す前の確認（設計 §6.1・PV6）。
  var PROPOSE_CONFIRM = "AI を呼び出して図の候補を作ります。いまの候補は置き換わります。承認済みの図と見送った図は変わりません。";
  var PROPOSE_FINDINGS_NOTE = "照合の指摘を素材に加えて作り直します。";
  // 見送りの確認（PV6: 見送りは状態遷移で残る。作り直しで同じ図は復活しない）。
  var DISMISS_CONFIRM = "この図を見送ります。見送った図は学習者に出ません。作り直しても、同じ型・同じ題の図は候補に戻りません。";
  // 編集の前に伝える事実（store.update_plate_text: 新しい行の状態は旧行のまま・音声は行の ID に結び付く）。
  var EDIT_NOTE_APPROVED = "承認済みの図を編集すると、新しい版も承認済みのまま残り、学習者にはすぐ新しい文が届きます。";
  var EDIT_NOTE_CANDIDATE = "編集しても図は候補のままです。承認するまで学習者には出ません。";
  var EDIT_NOTE_AUDIO = "保存すると、この図の音声は作り直しになります（古い音声は配信されません）。";
  var DISMISSED_NOTE = "見送った図は学習者に出ません。作り直しても、同じ型・同じ題の図は候補に戻りません。";

  // ボタンが押せない理由（マニュアル teacher/28 の「ボタンが無効になっている場合」と同じ内容）。
  var REASON_AUDIO_NOT_APPROVED = "承認前の図には音声を作れません。先に承認してください。";
  var REASON_AUDIO_NO_NARRATION = "読み上げ原稿が空の図には音声を作れません。先に原稿を編集してください。";
  var REASON_PREVIEW_NO_AUDIO = "この図の音声はまだありません。";
  var REASON_NO_MATERIAL_FALLBACK = "この論文には図解の素材がまだありません。";
  var REASON_NO_FINDINGS = "照合の指摘がある図がありません。";
  var REASON_BULK_NONE = "音声が無い承認済みの図はありません。";
  var REASON_NO_PLATES = "表示できる図がありません。";
  var REASON_BUSY = "処理中です。終わるまでお待ちください。";
  // 閲覧だけの教員（応答の can_edit が false）。書き込みの操作だけを止め、確かめる操作は残す。
  var REASON_NO_EDIT = "この教材の編集権限が無いため、確かめることだけができます";

  // 音声解説つきの動画（設計 §17）。状態のラベル・事実文（notice / stale_notice）はサーバの値を素通しで描き、
  // このファイルに状態の日本語表を持たない。ここに置くのはボタン名・区画名・確認文・押せない理由だけ。
  var VIDEO_CONFIRM = "承認済みの図だけで、音声解説つきの動画を作ります。\n" +
    "音声の無い承認済みの図は、先に読み上げの音声を作ります。\n" +
    "でき上がるまで数分かかります（この画面を閉じても作成は続きます。終わったら「更新」で確かめてください）。\n" +
    "前の動画は新しい動画に置き換わります。";
  var VIDEO_SCOPE_NOTE = "動画に入るのは承認済みの図だけです。図を承認・見送り・編集すると、動画の作り直しが要ります。";
  var REASON_VIDEO_NO_APPROVED = "承認済みの図がありません。先に図を承認してください。";
  var REASON_VIDEO_NO_RENDERER = "動画を描く仕組みが設定されていません。システム管理者に確認してください。";
  var REASON_VIDEO_RENDERING = "動画を作成中です。終わったら「更新」で確かめてください。";
  var REASON_VIDEO_UNAVAILABLE = "いまは動画を作れません。";
  var REASON_VIDEO_NONE = "まだ動画がありません。";

  var state = {
    documentId: null,
    title: "",
    data: null,
    loading: false,
    loadError: "",
    busy: false,
    notice: "",
    noticeKind: "info",
    dropped: [],
    plateNotices: {}, // plate_id -> { text, kind }
    editing: null, // { plateId, field: "caption" | "narration" }
    bulk: null, // { current: title } 「まとめて生成」の進み具合（題で示す）
    model: null,
    modelChip: null,
    changed: false,
    onChanged: null,
    audio: null,
    videoBusy: false, // 動画の POST / 取得の最中
    videoNotice: "",
    videoNoticeKind: "info",
    videoUrl: "", // 試写用の blob URL（閉じる・作り直す・更新で revokeObjectURL）
    videoShown: false
  };

  // -------------------------------------------------------------------------
  // 小道具（DOM は createElement + textContent だけで組む）
  // -------------------------------------------------------------------------

  function arr(v) { return Object.prototype.toString.call(v) === "[object Array]" ? v : []; }
  function str(v) { return v == null ? "" : String(v); }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null && text !== "") n.textContent = String(text);
    return n;
  }

  function clear(node) {
    while (node && node.firstChild) node.removeChild(node.firstChild);
  }

  function button(label, anchor, cls) {
    var b = el("button", "admin-action-btn" + (cls ? " " + cls : ""), label);
    b.type = "button";
    if (anchor) b.setAttribute("data-ui-anchor", anchor);
    return b;
  }

  // 押せないボタン: 無効にし、理由を title と近くの文の両方に出す。
  function disableWithReason(btn, reason, reasons) {
    btn.disabled = true;
    if (reason) {
      btn.title = reason;
      if (reasons && reasons.indexOf(reason) < 0) reasons.push(reason);
    }
  }

  function reasonsNode(reasons) {
    if (!reasons.length) return null;
    var box = el("div", "ve-reasons");
    for (var i = 0; i < reasons.length; i++) box.appendChild(el("p", "ve-reason", reasons[i]));
    return box;
  }

  function typeLabel(plateType) {
    return Object.prototype.hasOwnProperty.call(PLATE_TYPE_LABELS, plateType) ? PLATE_TYPE_LABELS[plateType] : "";
  }

  function detailText(detail, fallback) {
    if (typeof detail === "string" && detail) return detail;
    if (detail && typeof detail === "object" && typeof detail.message === "string" && detail.message) {
      return detail.message;
    }
    return fallback;
  }

  // 応答を JSON に読み、失敗時は detail の事実文の Error にする。
  function readJson(res, fallback) {
    return res.json().catch(function () { return {}; }).then(function (data) {
      if (res.ok) return data || {};
      var msg;
      if (res.status === 429) {
        msg = detailText(data && data.detail, "本日の上限に達しました。明日以降にもう一度お試しください。");
      } else if (res.status === 422 || res.status === 409 || res.status === 502) {
        msg = detailText(data && data.detail, fallback);
      } else if (res.status === 403 || res.status === 404) {
        msg = detailText(data && data.detail, "この教材を操作する権限が無いか、図が見つかりません。");
      } else {
        msg = fallback;
      }
      var err = new Error(msg);
      err.status = res.status;
      throw err;
    });
  }

  function docPath(suffix) {
    return "/admin/documents/" + encodeURIComponent(state.documentId) + "/visual-explainer" + (suffix || "");
  }

  function platePath(plateId, suffix) {
    return "/admin/visual-plates/" + encodeURIComponent(plateId) + (suffix || "");
  }

  function explanationPath(plateId, action) {
    return "/admin/element-explanations/" + encodeURIComponent(plateId) + "/" + action;
  }

  function plates() {
    return arr(state.data && state.data.plates);
  }

  function activePlates() {
    return plates().filter(function (p) { return p && (p.status === "candidate" || p.status === "approved"); });
  }

  function dismissedPlates() {
    return plates().filter(function (p) { return p && p.status === "dismissed"; });
  }

  // 書き込みの操作を押せるか。can_edit が応答に無い（古い応答）ときは従来どおり押せる。
  function canEdit() {
    return !(state.data && state.data.can_edit === false);
  }

  function hasMaterial() {
    return !(state.data && state.data.has_material === false);
  }

  function setPlateNotice(plateId, text, kind) {
    if (text) state.plateNotices[plateId] = { text: text, kind: kind || "info" };
    else delete state.plateNotices[plateId];
  }

  function markChanged() {
    state.changed = true;
  }

  // -------------------------------------------------------------------------
  // モーダル骨格（グラフレビューの外枠 CSS を再利用）
  // -------------------------------------------------------------------------

  function ensureModal() {
    var modal = document.getElementById("visual-explainer-modal");
    if (modal) return modal;
    modal = el("div", "graph-review-modal visual-explainer-modal");
    modal.id = "visual-explainer-modal";
    modal.hidden = true;

    var frame = el("div", "graph-review-frame ve-frame");
    frame.setAttribute("role", "dialog");
    frame.setAttribute("aria-label", "論文の図解");
    frame.setAttribute("data-ui-anchor", "visual-explainer.modal");

    var header = el("div", "graph-review-header");
    var title = el("div", "graph-review-title");
    title.appendChild(document.createTextNode("論文の図解 — "));
    var titleText = el("span", "");
    titleText.id = "visual-explainer-title-text";
    title.appendChild(titleText);
    header.appendChild(title);
    var toolbar = el("div", "graph-review-toolbar");
    var reload = button("再読み込み", "");
    reload.id = "visual-explainer-reload";
    reload.addEventListener("click", function () { load(); });
    // 絵の部品の一覧（部品ライブラリのギャラリー・読み取り専用）。部品が無ければ置かない。
    if (window.PlatesGallery && typeof window.PlatesGallery.open === "function") {
      var partsBtn = button("部品の一覧", "visual-explainer.parts-gallery");
      partsBtn.id = "visual-explainer-parts-gallery";
      partsBtn.addEventListener("click", function () { window.PlatesGallery.open(); });
      toolbar.appendChild(partsBtn);
    }
    var closeBtn = button("閉じる", "");
    closeBtn.id = "visual-explainer-close";
    closeBtn.addEventListener("click", close);
    toolbar.appendChild(reload);
    toolbar.appendChild(closeBtn);
    header.appendChild(toolbar);
    frame.appendChild(header);

    var lead = el("div", "ve-lead");
    lead.id = "visual-explainer-lead";
    frame.appendChild(lead);
    var body = el("div", "ve-body");
    body.id = "visual-explainer-body";
    frame.appendChild(body);

    modal.appendChild(frame);
    modal.addEventListener("click", function (e) {
      if (e.target === modal) close();
    });
    document.body.appendChild(modal);
    return modal;
  }

  // AI 通過点の事実文（可視性 6 軸）。部品が無ければ何も出さない（fail-soft）。
  function mountDisclosure(container) {
    if (!window.DisclosureNote || typeof window.DisclosureNote.mount !== "function") return;
    try { window.DisclosureNote.mount(container, "course_materials"); } catch (e) { /* 事実文が出ないだけ */ }
  }

  // 生成のモデル選択（M層の汎用チップ・run-only）。部品が無ければ置かない（fail-closed）。
  function mountModelChip(mountEl) {
    if (!mountEl || !window.AdminLlmModels || typeof window.AdminLlmModels.createModelChip !== "function") return;
    try {
      state.modelChip = window.AdminLlmModels.createModelChip({
        sceneKey: "visual_explainer",
        mountEl: mountEl,
        compact: true,
        initialModel: state.model,
        onChange: function (model) { state.model = model || null; }
      });
    } catch (e) {
      state.modelChip = null;
    }
  }

  // -------------------------------------------------------------------------
  // 起動・読み込み
  // -------------------------------------------------------------------------

  function init(d) {
    d = d || {};
    deps.apiFetch = d.apiFetch || null;
  }

  /**
   * open(documentId, title, options?) — options.onChanged: 閉じたときに、この画面で図の状態を
   * 変えていれば 1 回呼ぶ（説明レビューキューが自分の一覧を読み直すため）。
   */
  function open(documentId, title, options) {
    if (!deps.apiFetch) {
      window.alert("論文の図解の画面を初期化できていません。ページを再読み込みしてください。");
      return;
    }
    var opt = options || {};
    state.documentId = documentId;
    state.title = title || "教材";
    state.data = null;
    state.loadError = "";
    state.busy = false;
    state.notice = "";
    state.dropped = [];
    state.plateNotices = {};
    state.editing = null;
    state.bulk = null;
    state.model = null;
    state.changed = false;
    releaseVideo();
    state.videoBusy = false;
    state.videoNotice = "";
    state.onChanged = typeof opt.onChanged === "function" ? opt.onChanged : null;
    var modal = ensureModal();
    modal.hidden = false;
    document.getElementById("visual-explainer-title-text").textContent = state.title;
    renderLead();
    load();
  }

  function stopAudio() {
    if (state.audio) {
      try { state.audio.pause(); } catch (e) { /* noop */ }
      state.audio = null;
    }
  }

  function releaseVideo() {
    if (state.videoUrl) {
      try { URL.revokeObjectURL(state.videoUrl); } catch (e) { /* noop */ }
    }
    state.videoUrl = "";
    state.videoShown = false;
  }

  function close() {
    stopAudio();
    releaseVideo();
    var modal = document.getElementById("visual-explainer-modal");
    if (modal) modal.hidden = true;
    var cb = state.onChanged;
    var changed = state.changed;
    state.onChanged = null;
    state.changed = false;
    if (changed && cb) {
      try { cb(); } catch (e) { /* 呼び出し側の再読込の失敗はここで止めない */ }
    }
  }

  function load() {
    if (!state.documentId) return Promise.resolve();
    state.loading = true;
    state.loadError = "";
    renderBody();
    return deps.apiFetch(docPath(""))
      .then(function (res) { return readJson(res, "図解を読み込めませんでした。"); })
      .then(function (data) {
        state.data = data || {};
        state.loading = false;
        renderBody();
      })
      .catch(function (err) {
        state.loading = false;
        state.loadError = (err && err.message) || "図解を読み込めませんでした。";
        renderBody();
      });
  }

  // -------------------------------------------------------------------------
  // 描画
  // -------------------------------------------------------------------------

  function renderLead() {
    var lead = document.getElementById("visual-explainer-lead");
    if (!lead) return;
    clear(lead);
    lead.appendChild(el("p", "ve-lead-text",
      "AI が論文の解析結果から作った図の候補です。原文の出所と照合の指摘を見ながら 1 枚ずつ確かめます。照合の指摘が付かなかった候補は、承認の前から「AI による図解（未確認）」の表示つきで学習者の「図で見る」に出ます。出したくない図は見送ってください。"));
    mountDisclosure(lead);
  }

  function renderBody() {
    var body = document.getElementById("visual-explainer-body");
    if (!body) return;
    stopAudio();
    clear(body);
    if (state.loading && !state.data) {
      body.appendChild(el("p", "ve-muted", "読み込み中…"));
      return;
    }
    if (state.loadError) {
      body.appendChild(el("p", "ve-notice is-error", state.loadError));
      return;
    }
    body.appendChild(renderToolbar());
    var noticeNode = renderNotice();
    if (noticeNode) body.appendChild(noticeNode);
    var videoNode = renderVideoSection();
    if (videoNode) body.appendChild(videoNode);

    var list = activePlates();
    if (!list.length) {
      body.appendChild(el("p", "ve-muted", hasMaterial()
        ? "この論文の図解はまだありません。「図解を作る」で候補を作れます。"
        : ""));
    } else {
      body.appendChild(renderPlateList(list));
    }
    var dismissed = renderDismissed();
    if (dismissed) body.appendChild(dismissed);
  }

  function renderNotice() {
    var hasNotice = !!state.notice;
    var dropped = arr(state.dropped);
    if (!hasNotice && !dropped.length && !(state.data && state.data.notice)) return null;
    var box = el("div", "ve-notice-box");
    if (state.data && state.data.notice && !hasNotice) {
      box.appendChild(el("p", "ve-notice", state.data.notice));
    }
    if (hasNotice) box.appendChild(el("p", "ve-notice is-" + state.noticeKind, state.notice));
    if (dropped.length) {
      box.appendChild(el("p", "ve-notice-sub", "保存しなかった図:"));
      var ul = el("ul", "ve-dropped");
      for (var i = 0; i < dropped.length; i++) {
        var d = dropped[i] || {};
        var li = el("li", "");
        li.appendChild(el("span", "ve-dropped-title", d.title || "（題なし）"));
        if (d.reason) li.appendChild(el("span", "ve-dropped-reason", "— " + d.reason));
        ul.appendChild(li);
      }
      box.appendChild(ul);
    }
    return box;
  }

  function renderToolbar() {
    var wrap = el("div", "ve-toolbar");
    var row = el("div", "ve-toolbar-row");
    var reasons = [];
    var active = activePlates();
    var material = hasMaterial();
    var noMaterialReason = (state.data && state.data.notice) || REASON_NO_MATERIAL_FALLBACK;
    var editable = canEdit();

    if (!active.length) {
      var create = button("図解を作る", "visual-explainer.create", "ve-primary");
      if (!editable) disableWithReason(create, REASON_NO_EDIT, reasons);
      else if (!material) disableWithReason(create, noMaterialReason, reasons);
      if (state.busy) disableWithReason(create, REASON_BUSY, reasons);
      create.addEventListener("click", function () { propose(false); });
      row.appendChild(create);
    } else {
      var regen = button("作り直す", "visual-explainer.regenerate", "");
      if (!editable) disableWithReason(regen, REASON_NO_EDIT, reasons);
      else if (!material) disableWithReason(regen, noMaterialReason, reasons);
      if (state.busy) disableWithReason(regen, REASON_BUSY, reasons);
      regen.addEventListener("click", function () { propose(false); });
      row.appendChild(regen);

      var withFindings = button("指摘を反映して作り直す", "visual-explainer.regenerate-with-findings", "");
      var anyFindings = active.some(function (p) { return arr(p.review_findings).length > 0; });
      if (!editable) disableWithReason(withFindings, REASON_NO_EDIT, reasons);
      else if (!material) disableWithReason(withFindings, noMaterialReason, reasons);
      else if (!anyFindings) disableWithReason(withFindings, REASON_NO_FINDINGS, reasons);
      if (state.busy) disableWithReason(withFindings, REASON_BUSY, reasons);
      withFindings.addEventListener("click", function () { propose(true); });
      row.appendChild(withFindings);
    }

    var chip = el("span", "ve-model-chip");
    row.appendChild(chip);
    mountModelChip(chip);

    var spacer = el("span", "ve-spacer");
    row.appendChild(spacer);

    var bulkTargets = bulkAudioTargets();
    var bulk = button("承認済みの図の音声をまとめて生成", "visual-explainer.audio-generate-all", "");
    if (!editable) disableWithReason(bulk, REASON_NO_EDIT, reasons);
    else if (!bulkTargets.length) disableWithReason(bulk, REASON_BULK_NONE, reasons);
    if (state.busy) disableWithReason(bulk, REASON_BUSY, reasons);
    bulk.addEventListener("click", function () { generateAllAudio(); });
    row.appendChild(bulk);

    var slides = button("スライドで試す", "visual-explainer.slideshow", "");
    if (!active.length || !window.PaperPlates) disableWithReason(slides, REASON_NO_PLATES, reasons);
    slides.addEventListener("click", function () { openSlides(slides); });
    row.appendChild(slides);

    wrap.appendChild(row);
    if (state.bulk && state.bulk.current) {
      wrap.appendChild(el("p", "ve-progress", "音声を生成しています: " + state.bulk.current));
    } else if (state.busy) {
      wrap.appendChild(el("p", "ve-progress", "AI が図の候補を作っています。しばらくお待ちください。"));
    }
    var r = reasonsNode(reasons);
    if (r) wrap.appendChild(r);
    return wrap;
  }

  function renderPlateList(list) {
    var container = el("div", "ve-list");
    var rendered = {};
    var legendNode = null;
    if (window.PaperPlates && typeof window.PaperPlates.render === "function") {
      var scratch = el("div", "");
      var nodes = [];
      try {
        // 出所は右の確認の欄に全部出すので、図の下には節の見出しだけ（学習者と同じ）を残す。
        nodes = window.PaperPlates.render(scratch, list, { labels: true, showSources: false });
      } catch (e) {
        nodes = [];
      }
      var wrapper = scratch.firstChild;
      if (wrapper && wrapper.firstChild && wrapper.firstChild.className &&
          String(wrapper.firstChild.className).indexOf("pp-legend") >= 0) {
        legendNode = wrapper.firstChild;
      }
      for (var i = 0; i < nodes.length; i++) {
        rendered[nodes[i].getAttribute("data-plate-id")] = nodes[i];
      }
    } else {
      container.appendChild(el("p", "ve-notice is-error",
        "図を描く部品を読み込めませんでした。ページを再読み込みしてください。"));
    }
    var plateWrap = el("div", "pp-plates ve-plates");
    if (legendNode) plateWrap.appendChild(legendNode);
    for (var j = 0; j < list.length; j++) {
      var plate = list[j];
      var rowNode = el("div", "ve-row");
      rowNode.setAttribute("data-plate-id", str(plate.plate_id));
      var figCol = el("div", "ve-figure");
      var node = rendered[str(plate.plate_id)];
      if (node) {
        figCol.appendChild(node);
      } else {
        figCol.appendChild(el("h3", "pp-title", plate.title || ""));
        figCol.appendChild(el("p", "ve-muted", "この図は描けませんでした（仕様が壊れているか、型が分かりません）。作り直すか見送ってください。"));
      }
      rowNode.appendChild(figCol);
      rowNode.appendChild(renderReviewPane(plate));
      plateWrap.appendChild(rowNode);
    }
    container.appendChild(plateWrap);
    return container;
  }

  // 1 枚ぶんの確認の欄。
  function renderReviewPane(plate) {
    var pane = el("aside", "ve-review");
    var plateId = str(plate.plate_id);

    var head = el("div", "ve-review-head");
    if (plate.status_label) head.appendChild(el("span", "ve-status ve-status-" + str(plate.status), plate.status_label));
    var tl = typeLabel(str(plate.plate_type));
    if (tl) head.appendChild(el("span", "ve-type", tl));
    pane.appendChild(head);

    // 事実文（DTO に在るものだけ）。
    var facts = [];
    var keys = ["stale_notice", "counts_notice", "verification_notice", "reconstructed_notice", "audio_notice"];
    for (var k = 0; k < keys.length; k++) {
      if (plate[keys[k]]) facts.push(str(plate[keys[k]]));
    }
    if (facts.length) {
      var ul = el("ul", "ve-facts");
      for (var f = 0; f < facts.length; f++) ul.appendChild(el("li", "", facts[f]));
      pane.appendChild(ul);
    }

    pane.appendChild(renderSourcesSection(plate));
    pane.appendChild(renderFindingsSection(plate));
    pane.appendChild(renderNarrationSection(plate));

    if (canEdit() && state.editing && state.editing.plateId === plateId) {
      pane.appendChild(renderEditor(plate, state.editing.field));
    }

    pane.appendChild(renderPlateActions(plate));

    var n = state.plateNotices[plateId];
    if (n && n.text) pane.appendChild(el("p", "ve-notice is-" + n.kind, n.text));
    return pane;
  }

  function renderSourcesSection(plate) {
    var sec = el("section", "ve-section ve-sources");
    sec.setAttribute("data-ui-anchor", "visual-explainer.sources");
    sec.appendChild(el("h4", "ve-section-title", "出所"));
    var sources = arr(plate.sources);
    var quotes = 0;
    for (var i = 0; i < sources.length; i++) {
      var s = sources[i] || {};
      var item = el("div", "ve-source");
      if (s.section_title) item.appendChild(el("p", "ve-source-line", "節: " + s.section_title));
      var labels = arr(s.equation_labels).filter(function (x) { return !!x; });
      if (labels.length) {
        var eq = [];
        for (var j = 0; j < labels.length; j++) eq.push("式 (" + str(labels[j]) + ")");
        item.appendChild(el("p", "ve-source-line", eq.join("、")));
      }
      if (s.evidence_quote) {
        quotes += 1;
        item.appendChild(el("blockquote", "ve-quote", s.evidence_quote));
      }
      if (item.firstChild) sec.appendChild(item);
    }
    if (!quotes) sec.appendChild(el("p", "ve-muted", "引用が残っていません"));
    return sec;
  }

  function renderFindingsSection(plate) {
    var sec = el("section", "ve-section ve-findings");
    sec.setAttribute("data-ui-anchor", "visual-explainer.findings");
    sec.appendChild(el("h4", "ve-section-title", "照合の指摘"));
    var findings = arr(plate.review_findings);
    if (!findings.length) {
      // 照合が行われていない図では「指摘はありません」と書かない（事実文は上に出ている）。
      if (plate.verification_notice) sec.appendChild(el("p", "ve-muted", plate.verification_notice));
      else sec.appendChild(el("p", "ve-muted", "指摘はありません"));
      return sec;
    }
    for (var i = 0; i < findings.length; i++) {
      var fd = findings[i] || {};
      var item = el("div", "ve-finding");
      if (fd.kind_label) item.appendChild(el("span", "ve-finding-kind", fd.kind_label));
      if (fd.quoted_text) item.appendChild(el("p", "ve-finding-line", "図の文言: 「" + fd.quoted_text + "」"));
      if (fd.source_quote) {
        item.appendChild(el("p", "ve-finding-line", "素材の引用:"));
        item.appendChild(el("blockquote", "ve-quote", fd.source_quote));
      }
      if (fd.suggestion) item.appendChild(el("p", "ve-finding-line", "直すなら: " + fd.suggestion));
      sec.appendChild(item);
    }
    sec.appendChild(el("p", "ve-muted", "指摘は AI の照合による候補です。図には自動で反映されません。"));
    return sec;
  }

  function renderNarrationSection(plate) {
    var det = el("details", "ve-section ve-narration");
    det.appendChild(el("summary", "ve-section-title", "読み上げ原稿"));
    if (plate.narration) det.appendChild(el("p", "ve-narration-text", plate.narration));
    else det.appendChild(el("p", "ve-muted", "読み上げ原稿がありません。"));
    return det;
  }

  function renderEditor(plate, field) {
    var box = el("div", "ve-editor");
    var isCaption = field === "caption";
    box.appendChild(el("p", "ve-editor-label", isCaption ? "説明文を編集" : "読み上げ原稿を編集"));
    box.appendChild(el("p", "ve-editor-note",
      plate.status === "approved" ? EDIT_NOTE_APPROVED : EDIT_NOTE_CANDIDATE));
    box.appendChild(el("p", "ve-editor-note", EDIT_NOTE_AUDIO));
    var ta = el("textarea", "ve-textarea");
    ta.rows = isCaption ? 3 : 6;
    ta.value = isCaption ? str(plate.caption) : str(plate.narration);
    box.appendChild(ta);
    var row = el("div", "ve-editor-actions");
    var save = button("保存", "", "ve-primary");
    save.addEventListener("click", function () { saveEdit(plate, field, ta.value, save); });
    var cancel = button("やめる", "", "");
    cancel.addEventListener("click", function () {
      state.editing = null;
      renderBody();
    });
    row.appendChild(save);
    row.appendChild(cancel);
    box.appendChild(row);
    return box;
  }

  function renderPlateActions(plate) {
    var wrap = el("div", "ve-actions");
    var row = el("div", "ve-actions-row");
    var reasons = [];
    var status = str(plate.status);
    var isCandidate = status === "candidate";
    var isApproved = status === "approved";
    var editable = canEdit();

    var approve = button("承認", "visual-explainer.approve", "ve-primary");
    if (!isCandidate) approve.disabled = true;
    if (!editable) disableWithReason(approve, REASON_NO_EDIT, reasons);
    if (state.busy) disableWithReason(approve, REASON_BUSY, reasons);
    approve.addEventListener("click", function () { approvePlate(plate, approve); });
    if (isCandidate) row.appendChild(approve);

    var dismiss = button("見送り", "visual-explainer.dismiss", "");
    if (!editable) disableWithReason(dismiss, REASON_NO_EDIT, reasons);
    if (state.busy) disableWithReason(dismiss, REASON_BUSY, reasons);
    dismiss.addEventListener("click", function () { dismissPlate(plate, dismiss); });
    if (isCandidate) row.appendChild(dismiss);

    var editCaption = button("説明文を編集", "visual-explainer.edit-caption", "");
    if (!editable) disableWithReason(editCaption, REASON_NO_EDIT, reasons);
    if (state.busy) disableWithReason(editCaption, REASON_BUSY, reasons);
    editCaption.addEventListener("click", function () {
      state.editing = { plateId: str(plate.plate_id), field: "caption" };
      renderBody();
    });
    row.appendChild(editCaption);

    var editNarration = button("原稿を編集", "visual-explainer.edit-narration", "");
    if (!editable) disableWithReason(editNarration, REASON_NO_EDIT, reasons);
    if (state.busy) disableWithReason(editNarration, REASON_BUSY, reasons);
    editNarration.addEventListener("click", function () {
      state.editing = { plateId: str(plate.plate_id), field: "narration" };
      renderBody();
    });
    row.appendChild(editNarration);

    if (!plate.has_audio) {
      var gen = button("音声を生成", "visual-explainer.audio-generate", "");
      if (!editable) disableWithReason(gen, REASON_NO_EDIT, reasons);
      else if (!isApproved) disableWithReason(gen, REASON_AUDIO_NOT_APPROVED, reasons);
      else if (!str(plate.narration).replace(/\s+/g, "")) disableWithReason(gen, REASON_AUDIO_NO_NARRATION, reasons);
      if (state.busy) disableWithReason(gen, REASON_BUSY, reasons);
      gen.addEventListener("click", function () { generateAudio(plate, gen); });
      row.appendChild(gen);
    }

    var preview = button("試聴", "visual-explainer.audio-preview", "");
    if (!plate.has_audio) disableWithReason(preview, REASON_PREVIEW_NO_AUDIO, reasons);
    preview.addEventListener("click", function () { previewAudio(plate, preview); });
    row.appendChild(preview);

    wrap.appendChild(row);
    var r = reasonsNode(reasons);
    if (r) wrap.appendChild(r);
    return wrap;
  }

  function renderDismissed() {
    var list = dismissedPlates();
    if (!list.length) return null;
    var det = el("details", "ve-dismissed");
    det.setAttribute("data-ui-anchor", "visual-explainer.dismissed");
    det.appendChild(el("summary", "ve-section-title", "見送った図"));
    det.appendChild(el("p", "ve-muted", DISMISSED_NOTE));
    var ul = el("ul", "ve-dismissed-list");
    for (var i = 0; i < list.length; i++) {
      var p = list[i];
      var li = el("li", "");
      li.appendChild(el("span", "ve-dismissed-title", p.title || "（題なし）"));
      var tl = typeLabel(str(p.plate_type));
      if (tl) li.appendChild(el("span", "ve-type", tl));
      ul.appendChild(li);
    }
    det.appendChild(ul);
    return det;
  }

  // -------------------------------------------------------------------------
  // 操作（すべて教員のボタン操作から 1 回ずつ呼ぶ）
  // -------------------------------------------------------------------------

  function propose(useFindings) {
    if (state.busy) return;
    var message = useFindings ? PROPOSE_FINDINGS_NOTE + "\n" + PROPOSE_CONFIRM : PROPOSE_CONFIRM;
    if (!window.confirm(message)) return;
    state.busy = true;
    state.notice = "";
    state.dropped = [];
    renderBody();
    var body = { use_findings: !!useFindings };
    if (state.model) body.model = state.model;
    deps.apiFetch(docPath("/propose"), { method: "POST", body: JSON.stringify(body) })
      .then(function (res) { return readJson(res, "図解を作れませんでした。"); })
      .then(function (data) {
        state.busy = false;
        data = data || {};
        state.notice = str(data.notice);
        state.noticeKind = data.status === "failed" ? "error" : "info";
        // 失敗（0 枚）でも、照合で落とした図の題と理由を成功時と同じ描き方で出す（renderNotice）。
        state.dropped = arr(data.dropped);
        if (data.status === "saved") {
          markChanged();
          state.plateNotices = {};
          state.editing = null;
          if (data.plates) {
            var prevCanEdit = state.data ? state.data.can_edit : undefined;
            state.data = { plates: data.plates, has_material: data.has_material };
            if (typeof data.can_edit === "boolean") state.data.can_edit = data.can_edit;
            else if (typeof prevCanEdit === "boolean") state.data.can_edit = prevCanEdit;
            if (data.has_material === false && data.notice) state.data.notice = data.notice;
          }
          renderBody();
          return;
        }
        renderBody();
      })
      .catch(function (err) {
        state.busy = false;
        state.notice = (err && err.message) || "図解を作れませんでした。";
        state.noticeKind = "error";
        renderBody();
      });
  }

  // 承認は「承認」ボタンのクリックハンドラからだけ呼ぶ（PV1）。
  function approvePlate(plate, btn) {
    if (state.busy || !plate || plate.status !== "candidate") return;
    var plateId = str(plate.plate_id);
    btn.disabled = true;
    deps.apiFetch(explanationPath(plateId, "approve"), { method: "POST", body: "{}" })
      .then(function (res) { return readJson(res, "承認できませんでした（既に処理済みの可能性があります）。"); })
      .then(function () {
        markChanged();
        setPlateNotice(plateId, "");
        return load();
      })
      .catch(function (err) {
        setPlateNotice(plateId, (err && err.message) || "承認できませんでした。", "error");
        renderBody();
      });
  }

  function dismissPlate(plate, btn) {
    if (state.busy || !plate || plate.status !== "candidate") return;
    if (!window.confirm(DISMISS_CONFIRM)) return;
    var plateId = str(plate.plate_id);
    btn.disabled = true;
    deps.apiFetch(explanationPath(plateId, "dismiss"), { method: "POST", body: "{}" })
      .then(function (res) { return readJson(res, "見送れませんでした（既に処理済みの可能性があります）。"); })
      .then(function () {
        markChanged();
        setPlateNotice(plateId, "");
        return load();
      })
      .catch(function (err) {
        setPlateNotice(plateId, (err && err.message) || "見送れませんでした。", "error");
        renderBody();
      });
  }

  function saveEdit(plate, field, value, btn) {
    var plateId = str(plate.plate_id);
    var text = str(value).replace(/^\s+|\s+$/g, "");
    var payload = {};
    if (field === "caption") payload.body = text;
    else payload.narration = text;
    btn.disabled = true;
    deps.apiFetch(platePath(plateId, ""), { method: "PATCH", body: JSON.stringify(payload) })
      .then(function (res) { return readJson(res, "保存できませんでした。"); })
      .then(function (data) {
        markChanged();
        state.editing = null;
        // 保存すると行の ID が変わる（旧行は置き換え済み）ので全体を読み直す。
        var newId = data && data.plate && data.plate.plate_id ? str(data.plate.plate_id) : "";
        if (newId) setPlateNotice(newId, "保存しました。", "info");
        return load();
      })
      .catch(function (err) {
        btn.disabled = false;
        setPlateNotice(plateId, (err && err.message) || "保存できませんでした。", "error");
        renderBody();
      });
  }

  function postAudio(plateId) {
    return deps.apiFetch(platePath(plateId, "/audio"), { method: "POST", body: "{}" })
      .then(function (res) { return readJson(res, "音声を作れませんでした。"); });
  }

  function generateAudio(plate, btn) {
    if (state.busy) return;
    var plateId = str(plate.plate_id);
    btn.disabled = true;
    state.busy = true;
    state.bulk = { current: str(plate.title) };
    renderBody();
    postAudio(plateId)
      .then(function (data) {
        state.busy = false;
        state.bulk = null;
        markChanged();
        setPlateNotice(plateId, (data && data.notice) ? str(data.notice) : "", "info");
        return load();
      })
      .catch(function (err) {
        state.busy = false;
        state.bulk = null;
        setPlateNotice(plateId, (err && err.message) || "音声を作れませんでした。", "error");
        renderBody();
      });
  }

  function bulkAudioTargets() {
    return activePlates().filter(function (p) {
      return p.status === "approved" && !p.has_audio && str(p.narration).replace(/\s+/g, "") !== "";
    });
  }

  // 音声が無い承認済みの図を 1 枚ずつ順に呼ぶ。途中の失敗はその図に事実文を出して次へ。429 で止める。
  function generateAllAudio() {
    if (state.busy) return;
    var targets = bulkAudioTargets().slice();
    if (!targets.length) return;
    state.busy = true;
    var made = false;

    function finish(stopNotice) {
      state.busy = false;
      state.bulk = null;
      if (stopNotice) {
        state.notice = stopNotice;
        state.noticeKind = "error";
      }
      if (made) markChanged();
      load();
    }

    function next(i) {
      if (i >= targets.length) { finish(""); return; }
      var plate = targets[i];
      var plateId = str(plate.plate_id);
      state.bulk = { current: str(plate.title) };
      renderBody();
      postAudio(plateId)
        .then(function () {
          made = true;
          setPlateNotice(plateId, "");
          next(i + 1);
        })
        .catch(function (err) {
          var msg = (err && err.message) || "音声を作れませんでした。";
          setPlateNotice(plateId, msg, "error");
          if (err && err.status === 429) { finish(msg); return; }
          next(i + 1);
        });
    }
    next(0);
  }

  function fetchPlateAudio(plateId) {
    return deps.apiFetch(platePath(plateId, "/audio"))
      .then(function (res) { return readJson(res, "音声を読み込めませんでした。"); });
  }

  function previewAudio(plate, btn) {
    var plateId = str(plate.plate_id);
    stopAudio();
    btn.disabled = true;
    fetchPlateAudio(plateId)
      .then(function (data) {
        btn.disabled = false;
        if (!data || !data.audio_base64) {
          setPlateNotice(plateId, REASON_PREVIEW_NO_AUDIO, "error");
          renderBody();
          return;
        }
        var audio = new Audio("data:" + (data.content_type || "audio/mpeg") + ";base64," + data.audio_base64);
        state.audio = audio;
        var played = audio.play();
        if (played && typeof played["catch"] === "function") {
          played["catch"](function () {
            setPlateNotice(plateId, "音声を再生できませんでした。", "error");
            renderBody();
          });
        }
      })
      .catch(function (err) {
        btn.disabled = false;
        setPlateNotice(plateId, (err && err.message) || "音声を読み込めませんでした。", "error");
        renderBody();
      });
  }

  // スライド再生（学習者と同じ再生。候補の図も含めて試せる）。音声は教員の試聴 API から取る。
  function openSlides(btn) {
    if (!window.PaperPlates || typeof window.PaperPlates.openPlayer !== "function") return;
    stopAudio();
    window.PaperPlates.openPlayer(activePlates(), {
      labels: true,
      showSources: true,
      returnFocus: btn,
      fetchAudio: function (plate) {
        if (!plate || !plate.has_audio) return Promise.resolve(null);
        return fetchPlateAudio(str(plate.plate_id))
          .then(function (data) {
            return data && data.audio_base64
              ? { audio_base64: data.audio_base64, content_type: data.content_type || "audio/mpeg" }
              : null;
          })
          ["catch"](function () { return null; });
      }
    });
  }

  // -------------------------------------------------------------------------
  // 音声解説つきの動画（設計 §17.5）。生成は「動画を作る」のクリックからだけ。ポーリングしない。
  // -------------------------------------------------------------------------

  function videoInfo() {
    var v = state.data && state.data.video;
    return v && typeof v === "object" ? v : null;
  }

  function videoPath() {
    return docPath("/video");
  }

  function approvedCount() {
    return activePlates().filter(function (p) { return p.status === "approved"; }).length;
  }

  // 「動画を作る」が押せない理由（can_generate が偽のとき）。応答の値から読み取れる順に当てる。
  function videoGenerateReason(v) {
    if (!canEdit()) return REASON_NO_EDIT;
    if (str(v.status) === "rendering") return REASON_VIDEO_RENDERING;
    if (v.renderer_configured === false) return REASON_VIDEO_NO_RENDERER;
    if (!approvedCount()) return REASON_VIDEO_NO_APPROVED;
    return REASON_VIDEO_UNAVAILABLE;
  }

  function downloadName() {
    var t = str(state.title).replace(/[\\\/:*?"<>|\r\n\t]+/g, " ").replace(/^\s+|\s+$/g, "");
    return (t ? t : "paper-visual-explainer") + ".mp4";
  }

  function renderVideoSection() {
    var v = videoInfo();
    if (!v) return null; // 動画の状態を返さない応答（古い API）では区画を出さない
    var sec = el("section", "ve-video");
    sec.setAttribute("data-ui-anchor", "visual-explainer.video");
    sec.appendChild(el("h4", "ve-section-title", "音声解説つきの動画"));
    if (v.status_label) {
      var line = el("p", "ve-video-status");
      line.appendChild(el("span", "ve-status ve-video-status-" + str(v.status), v.status_label));
      sec.appendChild(line);
    }
    var facts = [];
    if (v.notice) facts.push(str(v.notice));
    if (v.stale && v.stale_notice) facts.push(str(v.stale_notice));
    if (facts.length) {
      var ul = el("ul", "ve-facts");
      for (var i = 0; i < facts.length; i++) ul.appendChild(el("li", "", facts[i]));
      sec.appendChild(ul);
    }
    sec.appendChild(el("p", "ve-muted", VIDEO_SCOPE_NOTE));

    var row = el("div", "ve-actions-row");
    var reasons = [];
    var gen = button("動画を作る", "visual-explainer.video-generate", "ve-primary");
    if (v.can_generate !== true) disableWithReason(gen, videoGenerateReason(v), reasons);
    if (state.videoBusy || state.busy) disableWithReason(gen, REASON_BUSY, reasons);
    gen.addEventListener("click", function () { generateVideo(); });
    row.appendChild(gen);

    var refresh = button("更新", "visual-explainer.video-refresh", "");
    if (state.videoBusy) disableWithReason(refresh, REASON_BUSY, reasons);
    refresh.addEventListener("click", function () { refreshVideo(); });
    row.appendChild(refresh);

    var hasVideo = v.has_video === true;
    var watch = button(state.videoShown ? "動画を閉じる" : "動画を見る", "visual-explainer.video-preview", "");
    if (!hasVideo) disableWithReason(watch, REASON_VIDEO_NONE, reasons);
    else if (state.videoBusy) disableWithReason(watch, REASON_BUSY, reasons);
    watch.addEventListener("click", function () {
      if (state.videoShown) { releaseVideo(); renderBody(); return; }
      showVideo();
    });
    row.appendChild(watch);

    var dl = button("ダウンロード", "visual-explainer.video-download", "");
    if (!hasVideo) disableWithReason(dl, REASON_VIDEO_NONE, reasons);
    else if (state.videoBusy) disableWithReason(dl, REASON_BUSY, reasons);
    dl.addEventListener("click", function () { downloadVideo(); });
    row.appendChild(dl);

    sec.appendChild(row);
    var r = reasonsNode(reasons);
    if (r) sec.appendChild(r);
    if (state.videoNotice) sec.appendChild(el("p", "ve-notice is-" + state.videoNoticeKind, state.videoNotice));

    if (state.videoShown && state.videoUrl) {
      var player = el("video", "ve-video-player");
      player.controls = true;
      player.autoplay = false;
      player.preload = "metadata";
      player.setAttribute("playsinline", "");
      player.src = state.videoUrl;
      sec.appendChild(player);
    }
    return sec;
  }

  // 「動画を作る」のクリックからだけ呼ぶ。POST は 202 で受け付けるだけ。でき上がりは「更新」で読み直す。
  function generateVideo() {
    if (state.videoBusy || state.busy) return;
    if (!window.confirm(VIDEO_CONFIRM)) return;
    releaseVideo();
    state.videoBusy = true;
    state.videoNotice = "";
    renderBody();
    deps.apiFetch(videoPath(), { method: "POST", body: "{}" })
      .then(function (res) {
        if (res.status === 503) {
          return res.json().catch(function () { return {}; }).then(function (data) {
            var err = new Error(detailText(data && data.detail, REASON_VIDEO_NO_RENDERER));
            err.status = 503;
            throw err;
          });
        }
        return readJson(res, "動画の作成を始められませんでした。");
      })
      .then(function (data) {
        state.videoBusy = false;
        state.videoNotice = str(data && data.notice);
        state.videoNoticeKind = "info";
        return load();
      })
      .catch(function (err) {
        state.videoBusy = false;
        state.videoNotice = (err && err.message) || "動画の作成を始められませんでした。";
        state.videoNoticeKind = "error";
        renderBody();
      });
  }

  // 手動の読み直し（ポーリングしない）。試写中の動画は古い可能性があるので閉じる。
  function refreshVideo() {
    if (state.videoBusy) return;
    releaseVideo();
    state.videoNotice = "";
    load();
  }

  function fetchVideoBlob() {
    return deps.apiFetch(videoPath())
      .then(function (res) {
        if (!res.ok) {
          return res.json().catch(function () { return {}; }).then(function (data) {
            throw new Error(detailText(data && data.detail, "動画を読み込めませんでした。"));
          });
        }
        return res.blob();
      })
      .then(function (blob) {
        if (!blob || !blob.size) throw new Error("動画を読み込めませんでした。");
        return blob;
      });
  }

  function ensureVideoUrl() {
    if (state.videoUrl) return Promise.resolve(state.videoUrl);
    return fetchVideoBlob().then(function (blob) {
      state.videoUrl = URL.createObjectURL(blob);
      return state.videoUrl;
    });
  }

  function showVideo() {
    if (state.videoBusy) return;
    stopAudio();
    state.videoBusy = true;
    state.videoNotice = "";
    renderBody();
    ensureVideoUrl()
      .then(function () {
        state.videoBusy = false;
        state.videoShown = true;
        renderBody();
      })
      .catch(function (err) {
        state.videoBusy = false;
        state.videoNotice = (err && err.message) || "動画を読み込めませんでした。";
        state.videoNoticeKind = "error";
        renderBody();
      });
  }

  function downloadVideo() {
    if (state.videoBusy) return;
    state.videoBusy = true;
    state.videoNotice = "";
    renderBody();
    ensureVideoUrl()
      .then(function (url) {
        state.videoBusy = false;
        var a = document.createElement("a");
        a.href = url;
        a.download = downloadName();
        a.style.display = "none";
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        renderBody();
      })
      .catch(function (err) {
        state.videoBusy = false;
        state.videoNotice = (err && err.message) || "動画を読み込めませんでした。";
        state.videoNoticeKind = "error";
        renderBody();
      });
  }

  window.VisualExplainer = {
    init: init,
    open: open,
    close: close,
    PLATE_TYPE_LABELS: PLATE_TYPE_LABELS
  };
})();
