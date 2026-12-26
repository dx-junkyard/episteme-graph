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
 * - 手法の下絵（method_cards_design.md §24 SK3・SK5・SK7）: 目録の sketches を「手法の下絵」のまとまりで並べる。
 *   絵は window.MCSketch.render で描く（labels は目録の [{slot, value}] を {slot: value} に組み直す。method-card.js と同じ）。
 *   型の名前・描かれるもの・いつ使うか・欄の説明・選択肢の説明・使っているカードは目録の値をそのまま出す（型の表を持たない）。
 *   選択肢の値を押すと目録の variants の絵に替わる。描けない型は絵の枠に事実文を出して他を描く（fail-soft）。
 */
(function () {
  "use strict";

  var deps = { apiFetch: null };
  // admin.js の apiFetch は "/api" を前に付ける（ここに /api を書くと /api/api/... になる）。
  var CATALOG_PATH = "/admin/visual-plates/catalog";
  var LOAD_FAIL = "部品の一覧を読み込めませんでした。";
  var LOAD_FAIL_SHAPE = "部品の一覧を読み込めませんでした（サーバの応答が部品の一覧の形ではありませんでした）。";
  // グループの見出し（目録に groups が無いときの既定。型の表ではない）。
  var GROUP_ORDER = ["text", "chart", "space", "matter"];
  var GROUP_LABELS_FALLBACK = { text: "文の箱", chart: "量の模式図", space: "空間・宇宙", matter: "粒子・装置・立体の面" };
  // 手法の下絵のまとまり（目録 sketches.group。見出しは目録の値）。
  var SKETCH_GROUP = "sketch";
  var SKETCH_FAIL = "この下絵を描けませんでした。";
  var SKETCH_NOT_USED = "同梱のカードでこの下絵を使っているものはまだありません。";
  var SLOT_KIND_NOTES = { list: "複数の値（配列）", integer: "整数" };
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
    if (g === SKETCH_GROUP && cat.sketches && cat.sketches.group_label) return str(cat.sketches.group_label);
    return GROUP_LABELS_FALLBACK[g] || g;
  }

  function sketchTypes() {
    var sk = (state.catalog || {}).sketches;
    return sk && sk.types instanceof Array ? sk.types : [];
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
        if (!res.ok) throw new Error(LOAD_FAIL);
        // JSON でない応答（SPA フォールバックの HTML 等）を空の目録として飲み込まない。
        return res.json().then(null, function () { throw new Error(LOAD_FAIL_SHAPE); }).then(function (data) {
          if (!data || typeof data !== "object" || !(data.types instanceof Array)) throw new Error(LOAD_FAIL_SHAPE);
          return data;
        });
      })
      .then(function (data) {
        state.catalog = data;
        state.loading = false;
        renderBody();
      })
      .catch(function (err) {
        state.loading = false;
        state.error = (err && err.message) || LOAD_FAIL;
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
    if (sketchTypes().length) opts.push(SKETCH_GROUP);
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
    if (state.group === "all" || state.group === SKETCH_GROUP) {
      var sketchSec = sketchSection();
      if (sketchSec) body.appendChild(sketchSec);
    }
    drawPictures(body);
    drawSketches(body);
  }

  // 選択肢 1 つの行（行ごとに閉じる: ボタンの強調はこの行の中だけで切り替える）。
  function optionRow(t, opt, chosen, current, pic) {
    var option = str(opt.option);
    var row = el("div", "pg-option-row");
    row.setAttribute("role", "group");
    row.setAttribute("aria-label", option);
    row.setAttribute("data-ui-anchor", "visual-explainer.parts-gallery-sketch-option");
    row.setAttribute("data-sketch-option-row", option);
    row.appendChild(el("code", "pg-key", option));
    var values = opt.values instanceof Array ? opt.values : [];
    var seen = {};
    for (var v = 0; v < values.length; v++) {
      var value = values[v];
      if (seen.hasOwnProperty(String(value))) continue;
      seen[String(value)] = true;
      row.appendChild(optionButton(t, option, value, chosen, row, current, pic));
    }
    return row;
  }

  function optionButton(t, option, value, chosen, row, current, pic) {
    var active = String(chosen[option]) === String(value);
    var b = el("button", "graph-review-layer-btn pg-option-btn" + (active ? " is-active" : ""), str(value));
    b.type = "button";
    b.setAttribute("aria-pressed", active ? "true" : "false");
    b.setAttribute("data-sketch-option", option);
    b.setAttribute("data-sketch-value", str(value));
    b.addEventListener("click", function () {
      chosen[option] = value;
      var sk = composeSketch(t, chosen);
      current.sketch = sk;
      var btns = row.querySelectorAll(".pg-option-btn");
      for (var q = 0; q < btns.length; q++) {
        var on = btns[q] === b;
        btns[q].className = "graph-review-layer-btn pg-option-btn" + (on ? " is-active" : "");
        btns[q].setAttribute("aria-pressed", on ? "true" : "false");
      }
      clear(pic);
      drawSketch(pic, sk);
    });
    return b;
  }

  // 見本の欄に、いま選んでいる各値の見本（variants）の欄を重ね、options は選んだ値の組み合わせにする。
  function composeSketch(t, chosen) {
    var base = t.sample || { type: t.type, labels: [], options: {} };
    var merged = sketchLabels(base.labels);
    var opts = {};
    var bo = base.options || {};
    for (var k in bo) if (Object.prototype.hasOwnProperty.call(bo, k)) opts[k] = bo[k];
    for (var opt in chosen) {
      if (!Object.prototype.hasOwnProperty.call(chosen, opt)) continue;
      opts[opt] = chosen[opt];
      var vs = findVariant(t, opt, chosen[opt]);
      if (vs) {
        var vl = sketchLabels(vs.labels);
        for (var s2 in vl) if (Object.prototype.hasOwnProperty.call(vl, s2)) merged[s2] = vl[s2];
      }
    }
    var list = [];
    for (var slot in merged) if (Object.prototype.hasOwnProperty.call(merged, slot)) list.push({ slot: slot, value: merged[slot] });
    return { type: str(base.type || t.type), labels: list, options: opts };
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
      if (pics[i]._pgSketch) continue;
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

  // -------------------------------------------------------------------------
  // 手法の下絵（§24）
  // -------------------------------------------------------------------------

  // 目録の文字の欄 [{slot, value}] → MCSketch に渡す {slot: value}（method-card.js の sketchLabels と同じ変換）。
  function sketchLabels(list) {
    var out = {};
    if (!(list instanceof Array)) return out;
    for (var i = 0; i < list.length; i++) {
      var it = list[i];
      if (it && str(it.slot)) out[str(it.slot)] = it.value;
    }
    return out;
  }

  // カードに保存する形 {type, labels: {…}, options}。
  function sketchSpec(sk) {
    sk = sk || {};
    var opts = {};
    var src = sk.options && typeof sk.options === "object" ? sk.options : {};
    for (var k in src) if (Object.prototype.hasOwnProperty.call(src, k)) opts[k] = src[k];
    return { type: str(sk.type), labels: sketchLabels(sk.labels), options: opts };
  }

  // 下絵の中の数式（method-card.js の sketchTex と同じ流儀 = window.EGMath）。描けなければ元の文字。
  function sketchTex(node, src, display) {
    var m = window.EGMath;
    var html = "";
    if (m && typeof m.renderToString === "function") {
      try { html = m.renderToString(String(src), { displayMode: !!display }); } catch (e) { html = ""; }
    }
    var failed = !html || (m && m.isFailed ? m.isFailed(html) : true);
    if (failed) { node.textContent = str(src); return false; }
    // EGMath（KaTeX）の出力だけを差し込む（資料由来の文字はここに来ない）。
    node.insertAdjacentHTML("beforeend", html);
    return true;
  }

  function sketchSection() {
    var types = sketchTypes();
    if (!types.length) return null;
    var sk = state.catalog.sketches || {};
    var sec = el("section", "pg-group pg-sketch-group");
    sec.appendChild(el("h3", "pg-group-title", groupLabel(SKETCH_GROUP)));
    if (sk.schematic_notice) sec.appendChild(el("p", "pg-note", str(sk.schematic_notice)));
    var grid = el("div", "pg-grid pg-sketch-grid");
    for (var i = 0; i < types.length; i++) if (types[i]) grid.appendChild(sketchCard(types[i]));
    sec.appendChild(grid);
    return sec;
  }

  function findVariant(t, option, value) {
    var vs = t.variants instanceof Array ? t.variants : [];
    for (var i = 0; i < vs.length; i++) {
      if (vs[i] && vs[i].option === option && String(vs[i].value) === String(value) && vs[i].sketch) return vs[i].sketch;
    }
    return null;
  }

  // 1 型の札: 名前・見本の絵・描かれるもの・いつ使うか・欄・選択肢・使っているカード・仕様をコピー。
  function sketchCard(t) {
    var card = el("article", "pg-card pg-sketch-card");
    card.setAttribute("data-sketch-type", str(t.type));
    var head = el("div", "pg-card-head");
    head.appendChild(el("h4", "pg-card-name", str(t.label)));
    head.appendChild(el("code", "pg-card-type", str(t.type)));
    card.appendChild(head);
    var current = { sketch: t.sample || { type: t.type, labels: [], options: {} } };
    var pic = el("div", "pg-pic pg-sketch-pic");
    pic._pgSketch = current.sketch;
    card.appendChild(pic);

    var dl = el("dl", "pg-facts");
    if (t.draws) { dl.appendChild(el("dt", "", "描かれるもの")); dl.appendChild(el("dd", "", str(t.draws))); }
    if (t.use_when) { dl.appendChild(el("dt", "", "いつ使うか")); dl.appendChild(el("dd", "", str(t.use_when))); }
    var slots = t.slots instanceof Array ? t.slots : [];
    if (slots.length) {
      dl.appendChild(el("dt", "", "欄"));
      var sdd = el("dd", "pg-slots");
      var ul = el("ul", "pg-slot-list");
      for (var i = 0; i < slots.length; i++) {
        var sl = slots[i] || {};
        var li = el("li", "pg-slot");
        li.appendChild(el("code", "pg-key", str(sl.slot)));
        li.appendChild(el("span", "", str(sl.description)));
        var kindNote = SLOT_KIND_NOTES[sl.is_list ? "list" : str(sl.kind)];
        if (kindNote) li.appendChild(el("span", "pg-slot-kind", kindNote));
        ul.appendChild(li);
      }
      sdd.appendChild(ul);
      dl.appendChild(sdd);
    }
    var options = t.options instanceof Array ? t.options : [];
    // いま選んでいる値（選択肢ごと）。押した値とほかの選択肢の現在値を組み合わせた絵を出す。
    var chosen = {};
    var sampleOpts = (t.sample && t.sample.options) || {};
    for (var so in sampleOpts) if (Object.prototype.hasOwnProperty.call(sampleOpts, so)) chosen[so] = sampleOpts[so];
    for (var o = 0; o < options.length; o++) {
      var opt0 = options[o] || {};
      var vals0 = opt0.values instanceof Array ? opt0.values : [];
      if (!Object.prototype.hasOwnProperty.call(chosen, str(opt0.option)) && vals0.length) chosen[str(opt0.option)] = vals0[0];
    }
    for (var o2 = 0; o2 < options.length; o2++) {
      var opt = options[o2] || {};
      dl.appendChild(el("dt", "", "選択肢"));
      var odd = el("dd", "pg-options");
      odd.appendChild(optionRow(t, opt, chosen, current, pic));
      if (opt.note) odd.appendChild(el("p", "pg-option-note", str(opt.note)));
      dl.appendChild(odd);
    }
    dl.appendChild(el("dt", "", "使っているカード"));
    var used = t.used_by instanceof Array ? t.used_by : [];
    if (t.in_use === false || !used.length) {
      dl.appendChild(el("dd", "pg-not-used", SKETCH_NOT_USED));
    } else {
      var udd = el("dd", "pg-used-by");
      for (var u = 0; u < used.length; u++) udd.appendChild(el("span", "pg-used-name", str(used[u])));
      dl.appendChild(udd);
    }
    card.appendChild(dl);

    var actions = el("div", "pg-actions");
    var copy = button("仕様をコピー", "visual-explainer.parts-gallery-copy", "pg-copy");
    var done = el("span", "pg-copy-note");
    done.setAttribute("aria-live", "polite");
    copy.addEventListener("click", function () {
      copyText(JSON.stringify(sketchSpec(current.sketch), null, 2), function (ok) { done.textContent = ok ? COPY_DONE : COPY_FAIL; });
    });
    actions.appendChild(copy);
    actions.appendChild(done);
    card.appendChild(actions);
    return card;
  }

  function drawSketch(pic, sk) {
    var MS = window.MCSketch;
    var drawn = null;
    if (MS && typeof MS.render === "function" && sk && sk.type) {
      try { drawn = MS.render(pic, sketchSpec(sk), { tex: sketchTex }); } catch (e) { drawn = null; }
    }
    if (!drawn) pic.appendChild(el("p", "pg-status", SKETCH_FAIL));
  }

  function drawSketches(body) {
    var pics = body.querySelectorAll(".pg-sketch-pic");
    for (var i = 0; i < pics.length; i++) drawSketch(pics[i], pics[i]._pgSketch);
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
