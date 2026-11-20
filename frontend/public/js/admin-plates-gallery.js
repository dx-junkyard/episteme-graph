/**
 * 絵の部品ライブラリ — 部品ギャラリー（管理画面）
 * 正本: docs/features/paper_visual_explainer_design.md §20（絵の部品ライブラリ）・pv_library 契約 §3
 *
 * 図解のモーダルの「部品の一覧」から開くオーバーレイ。目録 API（GET /api/admin/visual-plates/catalog）を 1 回だけ読み、
 * グループごとに各型の見本の絵（共有レンダラ window.PaperPlates.renderPicture）・名前・描かれるもの・いつ使うか・
 * 部品キー・「仕様をコピー」を並べる。札（scope / pins）の見本も 1 区画。
 *
 * - ES5 / IIFE。window.PlatesGallery を公開。admin.js の initApp() から init({ apiFetch }) で DI（admin-visual-explainer.js と同じ作法）。
 * - 文言は目録（サーバ）の値をそのまま出す。型の日本語の表をこのファイルに持たない。
 * - 文字は textContent で置く（innerHTML を使わない）。絵の中身はレンダラに任せる。
 * - 読み取り専用・ポーリングなし・数値や点数は出さない。
 */
(function () {
  "use strict";

  var deps = { apiFetch: null };
  var CATALOG_PATH = "/api/admin/visual-plates/catalog";
  // グループの見出し（目録に groups が無いときの既定。型の表ではない）。
  var GROUP_ORDER = ["text", "chart", "space", "matter"];
  var GROUP_LABELS_FALLBACK = { text: "文の箱", chart: "量の模式図", space: "空間・宇宙", matter: "粒子・装置・立体の面" };
  var COPY_DONE = "コピーしました";
  var COPY_FAIL = "コピーできませんでした。仕様の欄から選んでコピーしてください。";

  var state = { catalog: null, loading: false, error: "", group: "all", theme: "light" };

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

  function groupLabel(g) {
    var cat = state.catalog || {};
    var groups = cat.groups instanceof Array ? cat.groups : [];
    for (var i = 0; i < groups.length; i++) if (groups[i] && groups[i].group === g) return str(groups[i].label);
    return GROUP_LABELS_FALLBACK[g] || g;
  }

  // -------------------------------------------------------------------------
  // 骨格
  // -------------------------------------------------------------------------

  function ensureModal() {
    var modal = document.getElementById("plates-gallery-modal");
    if (modal) return modal;
    modal = el("div", "graph-review-modal plates-gallery-modal");
    modal.id = "plates-gallery-modal";
    modal.hidden = true;
    var frame = el("div", "graph-review-frame pg-frame");
    frame.setAttribute("role", "dialog");
    frame.setAttribute("aria-label", "絵の部品の一覧");

    var header = el("div", "graph-review-header");
    header.appendChild(el("div", "graph-review-title", "絵の部品の一覧"));
    var toolbar = el("div", "graph-review-toolbar");
    var filter = el("div", "pg-filter");
    filter.id = "plates-gallery-filter";
    filter.setAttribute("role", "group");
    filter.setAttribute("aria-label", "グループ");
    filter.setAttribute("data-ui-anchor", "visual-explainer.parts-gallery-filter");
    toolbar.appendChild(filter);
    var themeBtn = button("ダークで見る", "", "pg-theme-btn");
    themeBtn.id = "plates-gallery-theme";
    themeBtn.addEventListener("click", function () {
      state.theme = state.theme === "dark" ? "light" : "dark";
      renderBody();
    });
    toolbar.appendChild(themeBtn);
    var closeBtn = button("閉じる", "");
    closeBtn.addEventListener("click", close);
    toolbar.appendChild(closeBtn);
    header.appendChild(toolbar);
    frame.appendChild(header);

    var body = el("div", "pg-body");
    body.id = "plates-gallery-body";
    frame.appendChild(body);
    modal.appendChild(frame);
    modal.addEventListener("click", function (e) { if (e.target === modal) close(); });
    document.addEventListener("keydown", function (e) {
      if ((e.key === "Escape" || e.key === "Esc") && !modal.hidden) close();
    });
    document.body.appendChild(modal);
    return modal;
  }

  function init(d) {
    d = d || {};
    deps.apiFetch = d.apiFetch || null;
  }

  function open() {
    if (!deps.apiFetch) {
      window.alert("部品の一覧を初期化できていません。ページを再読み込みしてください。");
      return;
    }
    var modal = ensureModal();
    modal.hidden = false;
    if (state.catalog) { renderBody(); return; }
    load();
  }

  function close() {
    var modal = document.getElementById("plates-gallery-modal");
    if (modal) modal.hidden = true;
  }

  // 目録は開いたときに 1 回だけ読む（以後は手元の写しを使う。ポーリングしない）。
  function load() {
    if (state.loading) return;
    state.loading = true;
    state.error = "";
    renderBody();
    deps.apiFetch(CATALOG_PATH)
      .then(function (res) {
        return res.json().catch(function () { return {}; }).then(function (data) {
          if (!res.ok) throw new Error("部品の一覧を読み込めませんでした。");
          return data || {};
        });
      })
      .then(function (data) {
        state.catalog = data;
        state.loading = false;
        renderBody();
      })
      .catch(function (err) {
        state.loading = false;
        state.error = (err && err.message) || "部品の一覧を読み込めませんでした。";
        renderBody();
      });
  }

  // -------------------------------------------------------------------------
  // 描画
  // -------------------------------------------------------------------------

  function renderFilter() {
    var filter = document.getElementById("plates-gallery-filter");
    if (!filter) return;
    clear(filter);
    var opts = ["all"].concat(GROUP_ORDER);
    for (var i = 0; i < opts.length; i++) {
      (function (g) {
        var b = el("button", "graph-review-layer-btn" + (state.group === g ? " is-active" : ""), g === "all" ? "すべて" : groupLabel(g));
        b.type = "button";
        b.setAttribute("aria-pressed", state.group === g ? "true" : "false");
        b.addEventListener("click", function () { state.group = g; renderBody(); });
        filter.appendChild(b);
      })(opts[i]);
    }
    var themeBtn = document.getElementById("plates-gallery-theme");
    if (themeBtn) themeBtn.textContent = state.theme === "dark" ? "ライトで見る" : "ダークで見る";
  }

  function renderBody() {
    var body = document.getElementById("plates-gallery-body");
    if (!body) return;
    renderFilter();
    clear(body);
    if (state.loading) { body.appendChild(el("p", "pg-status", "読み込んでいます…")); return; }
    if (state.error) { body.appendChild(el("p", "pg-status pg-error", state.error)); return; }
    var cat = state.catalog || {};
    var types = cat.types instanceof Array ? cat.types : [];
    if (cat.overlay && (state.group === "all")) body.appendChild(overlaySection(cat, types));
    for (var g = 0; g < GROUP_ORDER.length; g++) {
      var grp = GROUP_ORDER[g];
      if (state.group !== "all" && state.group !== grp) continue;
      var list = [];
      for (var i = 0; i < types.length; i++) if (types[i] && types[i].group === grp) list.push(types[i]);
      if (!list.length) continue;
      var sec = el("section", "pg-group");
      sec.appendChild(el("h3", "pg-group-title", groupLabel(grp)));
      var grid = el("div", "pg-grid");
      sec.appendChild(grid);
      body.appendChild(sec);
      for (var j = 0; j < list.length; j++) grid.appendChild(typeCard(list[j]));
    }
    drawPictures(body);
  }

  // 1 型の札: 見本の絵・名前・描かれるもの・いつ使うか・部品キー・仕様をコピー。
  function typeCard(t) {
    var card = el("article", "pg-card");
    var head = el("div", "pg-card-head");
    head.appendChild(el("h4", "pg-card-name", str(t.label)));
    head.appendChild(el("code", "pg-card-type", str(t.plate_type)));
    card.appendChild(head);
    var sample = t.sample || {};
    var pic = el("div", "pg-pic" + (state.theme === "dark" ? " pg-pic-dark" : ""));
    pic._pgPicture = { plate_type: t.plate_type, spec: sample.spec, title: sample.title };
    card.appendChild(pic);
    var dl = el("dl", "pg-facts");
    if (t.drawn) { dl.appendChild(el("dt", "", "描かれるもの")); dl.appendChild(el("dd", "", str(t.drawn))); }
    if (t.use_when) { dl.appendChild(el("dt", "", "いつ使うか")); dl.appendChild(el("dd", "", str(t.use_when))); }
    var keys = t.keys instanceof Array ? t.keys : [];
    if (keys.length) {
      dl.appendChild(el("dt", "", "部品キー"));
      var dd = el("dd", "pg-keys");
      for (var k = 0; k < keys.length; k++) dd.appendChild(el("code", "pg-key", str(keys[k])));
      dl.appendChild(dd);
    }
    card.appendChild(dl);
    var actions = el("div", "pg-actions");
    var copy = button("仕様をコピー", "visual-explainer.parts-gallery-copy", "pg-copy");
    var done = el("span", "pg-copy-note");
    done.setAttribute("aria-live", "polite");
    copy.addEventListener("click", function () {
      copyText(JSON.stringify(sample.spec || {}, null, 2), function (ok) { done.textContent = ok ? COPY_DONE : COPY_FAIL; });
    });
    actions.appendChild(copy);
    actions.appendChild(done);
    card.appendChild(actions);
    return card;
  }

  // 札（scope / pins）の見本: 目録で札の見本を持つ型を、種類ごとに 1 枚ずつ。
  function overlaySection(cat, types) {
    var ov = cat.overlay || {};
    var sec = el("section", "pg-group pg-overlay");
    sec.appendChild(el("h3", "pg-group-title", "絵に重ねる札"));
    if (ov.note) sec.appendChild(el("p", "pg-note", str(ov.note)));
    var tags = ov.tags instanceof Array ? ov.tags : [];
    if (tags.length) {
      var ul = el("ul", "pg-tags");
      for (var i = 0; i < tags.length; i++) {
        var li = el("li", "pg-tag");
        li.appendChild(el("code", "", str(tags[i].tag)));
        li.appendChild(el("span", "", str(tags[i].label)));
        ul.appendChild(li);
      }
      sec.appendChild(ul);
    }
    var grid = el("div", "pg-grid");
    // 札の見本は目録の overlay.samples（無ければ型の見本に付いた overlay）から、種類ごとに描く。
    var samples = ov.samples instanceof Array ? ov.samples.slice() : [];
    if (!samples.length) {
      for (var j = 0; j < types.length; j++) {
        var s0 = types[j] && types[j].sample;
        if (s0 && s0.overlay) samples.push({ plate_type: types[j].plate_type, title: s0.title, spec: s0.spec, overlay: s0.overlay });
      }
    }
    for (var k = 0; k < samples.length; k++) {
      var s = samples[k];
      if (!s || !s.overlay || !s.spec) continue;
      var card = el("article", "pg-card");
      var head = el("div", "pg-card-head");
      head.appendChild(el("h4", "pg-card-name", str(s.title) || typeLabel(types, s.plate_type)));
      head.appendChild(el("code", "pg-card-type", str(s.overlay.kind) + " · " + str(s.plate_type)));
      card.appendChild(head);
      var pic = el("div", "pg-pic" + (state.theme === "dark" ? " pg-pic-dark" : ""));
      pic._pgPicture = { plate_type: s.plate_type, spec: s.spec, title: s.title, overlay: s.overlay };
      card.appendChild(pic);
      grid.appendChild(card);
    }
    if (grid.childNodes.length) sec.appendChild(grid);
    return sec;
  }

  function typeLabel(types, plateType) {
    for (var i = 0; i < types.length; i++) if (types[i] && types[i].plate_type === plateType) return str(types[i].label);
    return str(plateType);
  }

  // 見本の絵は文書に付いてから描く（札の位置は付いてから測る）。
  function drawPictures(body) {
    var PP = window.PaperPlates;
    var pics = body.querySelectorAll(".pg-pic");
    for (var i = 0; i < pics.length; i++) {
      var spec = pics[i]._pgPicture;
      if (!PP || typeof PP.renderPicture !== "function" || !spec || !spec.spec) {
        pics[i].appendChild(el("p", "pg-status", "見本を描けませんでした。"));
        continue;
      }
      var drawn = null;
      var notice = state.catalog && state.catalog.schematic_notice ? String(state.catalog.schematic_notice) : "";
      try { drawn = PP.renderPicture(pics[i], spec, { theme: state.theme, noticeText: notice }); } catch (e) { drawn = null; }
      if (!drawn) pics[i].appendChild(el("p", "pg-status", "見本を描けませんでした。"));
    }
  }

  function copyText(text, done) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      navigator.clipboard.writeText(text).then(function () { done(true); }, function () { done(fallbackCopy(text)); });
      return;
    }
    done(fallbackCopy(text));
  }

  function fallbackCopy(text) {
    var ta = el("textarea", "pg-copy-buffer");
    ta.value = text;
    ta.setAttribute("readonly", "readonly");
    document.body.appendChild(ta);
    ta.select();
    var ok = false;
    try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
    document.body.removeChild(ta);
    return ok;
  }

  window.PlatesGallery = {
    init: init,
    open: open,
    close: close
  };
})();
