/*
 * 2 本の論文の部品を並べて比べる（docs/features/paper_pair_compare_design.md §7）。
 *
 * ES5・window.PaperCompare。admin.js から DI 注入（apiFetch / escHtml）。ポーリングしない。
 * - 入口 (a): 教材行の「⋯」→「ほかの論文と並べて比べる…」（.admin-paper-compare-btn）。
 *   相手の論文は、教材の一覧に既に出ている行（読める論文）から選ぶ（一覧 API を呼び直さない — PC7）。
 * - 入口 (b): window.PaperCompare.open(documentA, documentB, titleA?, titleB?)（グラフレビューの related・
 *   ライブラリのカードから結ぶための公開口）。
 * 画面: 3 区画（式・記号・手続き）× 3 列（A だけ / 両方 / B だけ）。既定は「両方」が主役で、片側だけは
 * 畳む。数値（一致度・件数）を出さない（PC4）。事実文・段の言葉はサーバの文をそのまま描く。
 * 数式の描画は共有の口 window.EGMath.renderToString に委ねる（KaTeX を直接呼ばない）。
 */
(function () {
  "use strict";

  var deps = { apiFetch: null, escHtml: null };
  var state = { a: "", b: "", titleA: "", titleB: "", data: null, loading: false, error: "", notices: {} };

  var SECTION_TITLES = { equations: "式の形", symbols: "記号", procedures: "手続き（理論モジュール）" };
  var ATTACKS_TITLE = "攻略";
  var PROPOSE_DONE = "共通ライブラリに下書きのエントリを作り、2 つの式からの同一性リンクを候補として付けました。" +
    "確定はナレッジライブラリで行います（この画面からは確定しません）。";

  function esc(text) {
    if (deps.escHtml) return deps.escHtml(text == null ? "" : String(text));
    return String(text == null ? "" : text).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  // 数式の描画は共有の口 window.EGMath（math-macros.js）だけを通す（KaTeX を直接呼ばない）。
  function renderTex(tex, display) {
    var body = String(tex == null ? "" : tex).trim();
    if (!body) return "";
    if (window.EGMath && window.EGMath.renderToString) {
      return window.EGMath.renderToString(body, { displayMode: !!display });
    }
    return '<code class="pc-raw-tex">' + esc(body) + "</code>";
  }

  // 地の文に $…$ が混ざる文字列（表示ラベル・定義の文）: $…$ の区間だけを数式として描く。
  function math(text) {
    var src = String(text == null ? "" : text);
    var out = "";
    var re = /\$([^$]+)\$/g;
    var last = 0;
    var m;
    while ((m = re.exec(src)) !== null) {
      out += esc(src.slice(last, m.index)) + renderTex(m[1], false);
      last = re.lastIndex;
    }
    return out + esc(src.slice(last));
  }

  function texBlock(latex) {
    var body = String(latex || "").trim();
    if (!body) return "";
    return '<div class="pc-tex">' + renderTex(body, true) + "</div>";
  }

  function symbolMath(name) {
    return renderTex(name, false);
  }

  // ---------------------------------------------------------------------------
  // 外枠
  // ---------------------------------------------------------------------------

  function ensureModal() {
    var modal = document.getElementById("paper-compare-modal");
    if (modal) return modal;
    modal = document.createElement("div");
    modal.id = "paper-compare-modal";
    modal.className = "graph-review-modal paper-compare-modal";
    modal.hidden = true;
    modal.innerHTML = "" +
      '<div class="graph-review-frame pc-frame" role="dialog" aria-label="論文を並べて比べる" data-ui-anchor="paper-compare.modal">' +
        '<div class="graph-review-header">' +
          '<div class="graph-review-title">論文を並べて比べる</div>' +
          '<div class="graph-review-toolbar">' +
            '<button type="button" id="pc-change-partner" class="admin-action-btn" data-ui-anchor="paper-compare.partner-select">比べる相手を選ぶ</button>' +
            '<button type="button" id="pc-close" class="admin-action-btn">閉じる</button>' +
          "</div>" +
        "</div>" +
        '<div id="pc-body" class="pc-body"></div>' +
      "</div>";
    document.body.appendChild(modal);
    modal.querySelector("#pc-close").addEventListener("click", close);
    modal.querySelector("#pc-change-partner").addEventListener("click", function () {
      openPicker(state.a, state.titleA);
    });
    modal.addEventListener("click", function (e) {
      if (e.target === modal) close();
    });
    modal.querySelector("#pc-body").addEventListener("click", onBodyClick);
    return modal;
  }

  function close() {
    var modal = document.getElementById("paper-compare-modal");
    if (modal) modal.hidden = true;
  }

  // ---------------------------------------------------------------------------
  // 相手の論文を選ぶ（教材の一覧に既に出ている行から）
  // ---------------------------------------------------------------------------

  function readableDocuments(exceptId) {
    var out = [];
    var seen = {};
    var nodes = document.querySelectorAll("#materials-tbody [data-document-id][data-title]");
    for (var i = 0; i < nodes.length; i++) {
      var id = nodes[i].getAttribute("data-document-id");
      if (!id || id === exceptId || seen[id]) continue;
      seen[id] = true;
      out.push({ id: id, title: nodes[i].getAttribute("data-title") || "教材" });
    }
    out.sort(function (x, y) { return x.title < y.title ? -1 : x.title > y.title ? 1 : 0; });
    return out;
  }

  function openPicker(documentId, title) {
    if (!documentId) return;
    state.a = documentId;
    state.titleA = title || "教材";
    var modal = ensureModal();
    modal.hidden = false;
    var docs = readableDocuments(documentId);
    var html = '<div class="pc-picker">' +
      '<p class="pc-lead">「' + esc(state.titleA) + "」と並べる論文を選んでください。教材の一覧に出ている、" +
      "あなたが読める論文から選べます。</p>" +
      '<input type="search" id="pc-picker-filter" class="pc-picker-filter" placeholder="題名で絞り込む" aria-label="題名で絞り込む">' +
      '<ul class="pc-picker-list" id="pc-picker-list">';
    if (!docs.length) {
      html += '<li class="pc-empty">教材の一覧に、ほかの論文が出ていません。教材管理の一覧を表示してから開いてください。</li>';
    }
    for (var i = 0; i < docs.length; i++) {
      html += '<li><button type="button" class="pc-picker-item" data-pc-action="pick" data-document-id="' +
        esc(docs[i].id) + '" data-title="' + esc(docs[i].title) + '">' + esc(docs[i].title) + "</button></li>";
    }
    html += "</ul></div>";
    document.getElementById("pc-body").innerHTML = html;
    var filter = document.getElementById("pc-picker-filter");
    if (filter) {
      filter.addEventListener("input", function () {
        var q = (filter.value || "").toLowerCase();
        var items = document.querySelectorAll("#pc-picker-list .pc-picker-item");
        for (var j = 0; j < items.length; j++) {
          var t = (items[j].getAttribute("data-title") || "").toLowerCase();
          items[j].parentNode.hidden = q && t.indexOf(q) < 0;
        }
      });
    }
  }

  // ---------------------------------------------------------------------------
  // 比較を開く
  // ---------------------------------------------------------------------------

  function open(documentA, documentB, titleA, titleB) {
    if (!deps.apiFetch) {
      window.alert("比較の画面を初期化できていません。ページを再読み込みしてください。");
      return;
    }
    if (!documentA || !documentB) return;
    state.a = documentA;
    state.b = documentB;
    state.titleA = titleA || state.titleA || "";
    state.titleB = titleB || "";
    state.data = null;
    state.error = "";
    state.notices = {};
    state.loading = true;
    var modal = ensureModal();
    modal.hidden = false;
    render();
    var path = "/admin/documents/" + encodeURIComponent(documentA) + "/compare/" + encodeURIComponent(documentB);
    deps.apiFetch(path)
      .then(function (res) {
        if (res.status === 404) throw new Error("どちらかの論文が見つからないか、閲覧できません。");
        if (!res.ok) throw new Error("比較を読み込めませんでした。");
        return res.json();
      })
      .then(function (data) {
        if (state.a !== documentA || state.b !== documentB) return;
        state.data = data;
        state.loading = false;
        render();
      })
      .catch(function (err) {
        if (state.a !== documentA || state.b !== documentB) return;
        state.loading = false;
        state.error = (err && err.message) || "比較を読み込めませんでした。";
        render();
      });
  }

  // ---------------------------------------------------------------------------
  // 描画
  // ---------------------------------------------------------------------------

  function facts(list) {
    if (!list || !list.length) return "";
    var html = '<ul class="pc-facts">';
    for (var i = 0; i < list.length; i++) html += "<li>" + esc(list[i]) + "</li>";
    return html + "</ul>";
  }

  function docTitle(side) {
    var d = state.data && state.data.documents && state.data.documents[side];
    return (d && d.title) || (side === "a" ? state.titleA : state.titleB) || (side === "a" ? "論文 A" : "論文 B");
  }

  function openGraphButton(side) {
    var d = state.data && state.data.documents && state.data.documents[side];
    if (!d || !d.document_id) return "";
    return '<button type="button" class="pc-link-btn" data-pc-action="open-graph" data-side="' + side +
      '" data-ui-anchor="paper-compare.open-graph">この論文のグラフレビューで開く</button>';
  }

  // 項目から、その論文のグラフレビュー「論文の順」の該当箇所へ（GraphReview.openAt）。比較は閉じずに隠し、
  // 「比較に戻る」で戻れるようにする。
  function paperLink(side, equationId, sectionId) {
    if (!equationId && !sectionId) return "";
    return '<button type="button" class="pc-link-btn pc-paper-link" data-pc-action="open-paper" data-side="' + side +
      '" data-eq="' + esc(equationId || "") + '" data-sec="' + esc(sectionId || "") +
      '" data-ui-anchor="paper-compare.open-graph">論文の順で開く</button>';
  }

  function showReturnButton() {
    var btn = document.getElementById("pc-return");
    if (!btn) {
      btn = document.createElement("button");
      btn.type = "button";
      btn.id = "pc-return";
      btn.className = "admin-action-btn pc-return";
      btn.textContent = "比較に戻る";
      btn.addEventListener("click", function () {
        var modal = ensureModal();
        modal.hidden = false;
        btn.hidden = true;
      });
      document.body.appendChild(btn);
    }
    btn.hidden = false;
  }

  function render() {
    var body = document.getElementById("pc-body");
    if (!body) return;
    if (state.loading) {
      body.innerHTML = '<p class="pc-lead">比べています…</p>';
      return;
    }
    if (state.error) {
      body.innerHTML = '<p class="pc-error">' + esc(state.error) + "</p>";
      return;
    }
    var data = state.data || {};
    if (!data.available) {
      body.innerHTML = facts(data.facts);
      return;
    }
    var html = '<div class="pc-heads">' +
      '<div class="pc-head pc-head-a"><span class="pc-side-tag">A</span>' + esc(docTitle("a")) + openGraphButton("a") + "</div>" +
      '<div class="pc-head pc-head-b"><span class="pc-side-tag">B</span>' + esc(docTitle("b")) + openGraphButton("b") + "</div>" +
      "</div>";
    html += facts(data.facts);
    html += renderLibrary(data.library || {});
    html += renderConcepts(data.concepts);
    html += renderSection("equations", data.equations || {}, renderEquationBoth, renderEquationOne);
    html += renderSection("symbols", data.symbols || {}, renderSymbolBoth, renderSymbolOne);
    html += renderSection("procedures", data.procedures || {}, renderProcedureBoth, renderProcedureOne);
    html += renderAttacks(data.attacks);
    body.innerHTML = html;
  }

  // 攻略（attack_pattern_library_design.md §10・§19.8）: 確定と候補を段で切らない（ks_loop 第 2 周 Y1・Y5）。
  // 行は「同じ攻略の型」（妨げの型が違っても並べる）→「同じ妨げに別の攻略」→「A だけ / B だけ」。
  // 行の中で左右それぞれの読み取りの確かさ（確定 / 候補（未確認））と、行全体の確かさ（両方とも確定 / 候補を含む）を言う。
  // 見出し・確かさ・手放すものの言い方・事実文はすべて DTO の文字列（JS に語彙を持たない）。attacks が無ければ区画を出さない。
  function renderAttacks(attacks) {
    if (!attacks) return "";
    var labels = attacks.group_labels || {};
    var label = String(attacks.label || "").trim();
    var html = '<section class="pc-section pc-section-attacks" data-ui-anchor="paper-compare.attacks">' +
      "<h3>" + esc(ATTACKS_TITLE) + "</h3>" +
      (label ? '<p class="pc-note">' + esc(label) + "</p>" : "") + facts(attacks.facts);
    var same = attacks.same_strategy || [];
    var sameObs = attacks.same_obstacle || [];
    if (same.length) {
      html += '<div class="pc-col-title">' + esc(labels.same_strategy || "") + "</div>";
      for (var i = 0; i < same.length; i++) html += renderAttackSameStrategy(same[i]);
    }
    if (sameObs.length) {
      html += '<div class="pc-col-title">' + esc(labels.same_obstacle || "") + "</div>";
      for (var j = 0; j < sameObs.length; j++) html += renderAttackSameObstacle(sameObs[j]);
    }
    var aOnly = attacks.a_only || [];
    var bOnly = attacks.b_only || [];
    if (aOnly.length || bOnly.length) {
      html += '<div class="pc-columns">' +
        '<div class="pc-col pc-col-a">' + oneColumn(labels.a_only || "", aOnly, renderAttackOne, "a") + "</div>" +
        '<div class="pc-col"></div>' +
        '<div class="pc-col pc-col-b">' + oneColumn(labels.b_only || "", bOnly, renderAttackOne, "b") + "</div>" +
        "</div>";
    }
    return html + "</section>";
  }

  function attackStrategyHtml(strategy) {
    if (!strategy || !String(strategy.card_key || "") || !String(strategy.name || "").trim()) return "";
    return window.MethodCard
      ? '<button type="button" class="pc-link-btn" data-pc-action="open-strategy" data-card-key="' +
        esc(String(strategy.card_key)) + '" data-ui-anchor="method-card.strategy-open">' + esc(strategy.name) + "</button>"
      : esc(strategy.name);
  }

  // 片側の 1 項目: 確かさの札・妨げ（または攻略の型）・手放すもの（1 句・DTO の concession_text）。
  function attackEntryHtml(entry, show) {
    var status = String(entry.status_label || "").trim();
    var concession = String(entry.concession_text || "").trim();
    var main = show === "strategy" ? attackStrategyHtml(entry.strategy) : esc(entry.obstacle_name || "");
    return '<div class="pc-attack-entry' + (entry.status === "candidate" ? " is-candidate" : "") + '">' +
      (status ? '<span class="pc-chip' + (entry.status === "candidate" ? " pc-chip-soft" : "") + '">' + esc(status) + "</span> " : "") +
      '<span class="pc-attack-strategy">' + main +
      (concession ? '<span class="pc-chip pc-chip-soft">' + esc(concession) + "</span>" : "") + "</span></div>";
  }

  function attackSidesHtml(item, show) {
    var sides = ["a", "b"];
    var html = '<div class="pc-pair">';
    for (var s = 0; s < sides.length; s++) {
      var list = item[sides[s]] || [];
      html += '<div class="pc-pair-side"><span class="pc-side-tag">' + sides[s].toUpperCase() + "</span>";
      for (var k = 0; k < list.length; k++) html += attackEntryHtml(list[k], show);
      html += "</div>";
    }
    return html + "</div>";
  }

  function sureHtml(item) {
    var sure = String(item.sure_label || "").trim();
    return sure ? '<span class="pc-tier' + (item.sure === "confirmed" ? "" : " pc-sure-candidate") + '">' + esc(sure) + "</span>" : "";
  }

  function renderAttackSameStrategy(item) {
    var strategy = item.strategy || {};
    var concession = String(strategy.concession_text || "").trim();
    return '<div class="pc-item pc-attack-pair" data-pc-attack-group="same_strategy">' +
      '<div class="pc-attack-obstacle">' + attackStrategyHtml(strategy) +
      (concession ? ' <span class="pc-chip pc-chip-soft">' + esc(concession) + "</span>" : "") + " " + sureHtml(item) + "</div>" +
      attackSidesHtml(item, "obstacle") + "</div>";
  }

  function renderAttackSameObstacle(item) {
    return '<div class="pc-item pc-attack-pair" data-pc-attack-group="same_obstacle">' +
      '<div class="pc-attack-obstacle">' + esc(item.obstacle_name || "") + " " + sureHtml(item) + "</div>" +
      attackSidesHtml(item, "strategy") + "</div>";
  }

  function renderAttackOne(entry) {
    return '<div class="pc-item pc-one-item"><div class="pc-attack-obstacle">' + esc(entry.obstacle_name || "") + "</div>" +
      attackEntryHtml(entry, "strategy") + "</div>";
  }

  function renderLibrary(lib) {
    var confirmed = lib.confirmed || [];
    var candidate = lib.candidate || [];
    if (!confirmed.length && !candidate.length && !(lib.facts || []).length) return "";
    var html = '<section class="pc-library">';
    if (confirmed.length) {
      html += "<h3>" + esc(lib.confirmed_label || "") + "</h3><ul class=\"pc-library-list\">";
      for (var i = 0; i < confirmed.length; i++) html += libraryItem(confirmed[i], true);
      html += "</ul>";
    }
    if (candidate.length) {
      html += '<details class="pc-library-candidates"><summary>' + esc(lib.candidate_label || "") +
        "</summary><ul class=\"pc-library-list\">";
      for (var j = 0; j < candidate.length; j++) html += libraryItem(candidate[j], false);
      html += "</ul></details>";
    }
    html += facts(lib.facts);
    return html + "</section>";
  }

  // 語（概念）の重なり（paper_pair_compare_design.md §9）: 分野の地図の同じ場所に置かれている組。
  // 見出し・出所・観点の言葉はサーバの文言をそのまま描く（数は描かない）。
  function renderConcepts(concepts) {
    if (!concepts) return "";
    var items = concepts.both || [];
    var html = '<section class="pc-concepts"><h3>' + esc(concepts.label || "") + "</h3>";
    if (items.length) {
      html += '<ul class="pc-library-list">';
      for (var i = 0; i < items.length; i++) html += conceptItem(items[i]);
      html += "</ul>";
    }
    html += facts(concepts.facts);
    return html + "</section>";
  }

  function conceptSide(side) {
    side = side || {};
    var text = (side.perspective_labels || []).join("・");
    var prov = (side.provenance_labels || []).join("・");
    return esc(text) + (prov ? '<span class="pc-chip pc-chip-soft">' + esc(prov) + "</span>" : "");
  }

  function conceptItem(item) {
    var where = [item.domain_label, item.region_label].filter(function (x) { return !!x; }).join(" ／ ");
    return '<li class="pc-library-item">' +
      '<span class="pc-library-name">' + esc(item.label) + "</span>" +
      (where ? '<span class="pc-chip">' + esc(where) + "</span>" : "") +
      '<div class="pc-library-sides"><span>A: ' + conceptSide(item.a) + "</span>" +
      "<span>B: " + conceptSide(item.b) + "</span></div></li>";
  }

  function libraryItem(item, confirmed) {
    return '<li class="pc-library-item' + (confirmed ? " is-confirmed" : "") + '">' +
      '<span class="pc-library-name">' + math(item.name) + "</span>" +
      '<span class="pc-chip">' + esc(item.entry_type_label) + "</span>" +
      (item.justification_label ? '<span class="pc-chip pc-chip-soft">' + esc(item.justification_label) + "</span>" : "") +
      '<div class="pc-library-sides"><span>A: ' + math((item.a_items || []).join("、")) + "</span>" +
      "<span>B: " + math((item.b_items || []).join("、")) + "</span></div></li>";
  }

  function renderSection(key, section, bothFn, oneFn) {
    var both = section.both || [];
    var html = '<section class="pc-section pc-section-' + key + '">' +
      "<h3>" + esc(SECTION_TITLES[key]) + "</h3>" + facts(section.facts) +
      '<div class="pc-columns">' +
        '<div class="pc-col pc-col-a">' + oneColumn("A だけ", section.a_only || [], oneFn, "a") + "</div>" +
        '<div class="pc-col pc-col-both"><div class="pc-col-title">両方にある</div>';
    if (!both.length) html += '<p class="pc-empty">（なし）</p>';
    for (var i = 0; i < both.length; i++) html += bothFn(both[i], i);
    if (key === "symbols" && (section.generic || []).length) {
      html += '<details class="pc-generic"><summary>汎用の記号（畳んでいます）</summary><p>';
      for (var g = 0; g < section.generic.length; g++) {
        html += '<span class="pc-symbol">' + symbolMath(section.generic[g].symbol) + "</span> ";
      }
      html += "</p></details>";
    }
    html += "</div>" +
        '<div class="pc-col pc-col-b">' + oneColumn("B だけ", section.b_only || [], oneFn, "b") + "</div>" +
      "</div></section>";
    return html;
  }

  function oneColumn(title, items, oneFn, side) {
    var html = '<details class="pc-one"><summary>' + esc(title) + "</summary>";
    if (!items.length) html += '<p class="pc-empty">（なし）</p>';
    for (var i = 0; i < items.length; i++) html += oneFn(items[i], side);
    return html + "</details>";
  }

  function eqHead(ref, side) {
    return '<div class="pc-eq-head">' + math(ref.display_label || "") +
      paperLink(side, ref.equation_id, ref.section_id) +
      (ref.section_title ? '<span class="pc-section-title">' + esc(ref.section_title) + "</span>" : "") +
      // 復元した式の印と文はサーバの正本（label_vocab）を描く（取り込みの経路を言わない — §19.8 Y9）。
      (ref.reconstructed_mark ? '<span class="pc-chip pc-chip-warn" title="' + esc(ref.reconstructed_note || "") + '">' +
        esc(ref.reconstructed_mark) + "</span>" : "") + "</div>";
  }

  function renderEquationBoth(item, index) {
    var partners = item.b || [];
    var html = '<div class="pc-item pc-eq-pair">' +
      '<div class="pc-tier">' + esc(item.match_tier_label) + "</div>" +
      '<p class="pc-reason">' + esc(item.match_reason) + "</p>" +
      '<div class="pc-pair"><div class="pc-pair-side"><span class="pc-side-tag">A</span>' + eqHead(item.a, "a") +
      texBlock(item.a.latex) +
      (item.a.subexpression ? '<div class="pc-sub">一致した部分: ' + renderTex(item.a.subexpression, false) + "</div>" : "") +
      "</div>";
    for (var i = 0; i < partners.length; i++) {
      var p = partners[i];
      html += '<div class="pc-pair-side"><span class="pc-side-tag">B</span>' + eqHead(p, "b") + texBlock(p.latex) +
        (p.subexpression ? '<div class="pc-sub">一致した部分: ' + renderTex(p.subexpression, false) + "</div>" : "") +
        symbolMap(p.symbol_map) +
        (p.numbers_match ? "" : '<p class="pc-note">形は同じですが、式の中の数値は一致していません。</p>') +
        (p.library_entry
          ? '<p class="pc-note">共通ライブラリ: ' + math(p.library_entry.name) + "（" + esc(p.library_entry.status_label) + "）</p>"
          : proposeButton(index, i)) +
        "</div>";
    }
    html += "</div>";
    var notice = state.notices["eq:" + index];
    if (notice) html += '<p class="pc-note pc-notice">' + esc(notice) + "</p>";
    return html + "</div>";
  }

  function proposeButton(index, partnerIndex) {
    return '<button type="button" class="admin-action-btn pc-propose" data-pc-action="propose" data-index="' + index +
      '" data-partner="' + partnerIndex + '" data-ui-anchor="paper-compare.library-propose"' +
      ' title="2 つの式を、共通ライブラリの候補として出します（確定はナレッジライブラリで行います）">' +
      "共通ライブラリに候補として出す</button>";
  }

  function symbolMap(rows) {
    if (!rows || !rows.length) return "";
    var html = '<table class="pc-symbol-map"><thead><tr><th>A の記号</th><th>B の記号</th></tr></thead><tbody>';
    for (var i = 0; i < rows.length; i++) {
      html += "<tr" + (rows[i].same ? "" : ' class="is-renamed"') + "><td>" + symbolMath(rows[i].a) +
        "</td><td>" + symbolMath(rows[i].b) + "</td></tr>";
    }
    return html + "</tbody></table>";
  }

  function renderEquationOne(ref, side) {
    return '<div class="pc-item pc-one-item">' + eqHead(ref, side) + texBlock(ref.latex) + "</div>";
  }

  // 定義の文。定義そのものが式のときは生の TeX を出さず、サーバの事実文（definition_note）だけ（§19.8 Y9）。
  function definitionHtml(side) {
    if (side && side.definition) return math(side.definition);
    if (side && side.definition_note) return '<span class="pc-note">' + esc(side.definition_note) + "</span>";
    return esc("（定義の文なし）");
  }

  // IK-1291: 族の記号（b_i）の定義の文を補ったときは、そのことを添える。
  function viaNote(side) {
    return side && side.definition_via
      ? '<span class="pc-tier">（' + symbolMath(side.definition_via) + " の定義の文）</span>"
      : "";
  }

  function renderSymbolBoth(item) {
    return '<div class="pc-item pc-symbol-pair pc-rel-' + esc(item.relation) + '">' +
      '<div class="pc-symbol-row"><span class="pc-symbol">' + symbolMath(item.a.symbol) + "</span>" +
      '<span class="pc-tier">' + esc(item.relation_label) + "</span></div>" +
      ((item.a.definition || item.b.definition || item.a.definition_note || item.b.definition_note)
        ? '<div class="pc-defs"><div><span class="pc-side-tag">A</span>' + definitionHtml(item.a) + viaNote(item.a) +
          paperLink("a", item.a.equation_id, "") + "</div>" +
          '<div><span class="pc-side-tag">B</span>' + definitionHtml(item.b) + viaNote(item.b) +
          paperLink("b", item.b.equation_id, "") + "</div></div>"
        : '<div class="pc-defs"><div>' + paperLink("a", item.a.equation_id, "") + "</div><div>" +
          paperLink("b", item.b.equation_id, "") + "</div></div>") +
      "</div>";
  }

  function renderSymbolOne(item, side) {
    return '<div class="pc-item pc-one-item"><span class="pc-symbol">' + symbolMath(item.symbol) + "</span>" +
      paperLink(side, item.equation_id, "") +
      ((item.definition || item.definition_note) ? '<div class="pc-def">' + definitionHtml(item) + viaNote(item) + "</div>" : "") + "</div>";
  }

  function moduleBlock(mod, tag) {
    return '<div class="pc-pair-side"><span class="pc-side-tag">' + tag + "</span>" +
      paperLink(tag.toLowerCase(), mod.equation_id, "") +
      '<div class="pc-module-label">' + math(mod.label || "") + "</div>" +
      (mod.process_label ? '<div class="pc-process">' + esc(mod.process_label) + "</div>" : "") +
      (mod.summary ? '<div class="pc-summary">' + math(mod.summary) + "</div>" : "") + "</div>";
  }

  function renderProcedureBoth(item) {
    var html = '<div class="pc-item pc-proc-pair"><div class="pc-pair">' + moduleBlock(item.a, "A") +
      moduleBlock(item.b, "B") + '</div><ul class="pc-basis">';
    var basis = item.basis || [];
    for (var i = 0; i < basis.length; i++) {
      var b = basis[i];
      html += "<li>" + esc(b.text);
      if (b.equations) {
        var parts = [];
        for (var j = 0; j < b.equations.length; j++) {
          parts.push(math(b.equations[j].a) + " ⇔ " + math(b.equations[j].b));
        }
        html += ": " + parts.join("、");
      }
      if (b.symbols) {
        var syms = [];
        for (var k = 0; k < b.symbols.length; k++) syms.push(symbolMath(b.symbols[k]));
        html += ": " + syms.join("、");
      }
      html += "</li>";
    }
    html += "</ul>";
    if ((item.shared_operations || []).length) {
      html += '<p class="pc-note">共通の工程（参考・共有の根拠には数えていません）: ' +
        esc(item.shared_operations.join("・")) + "</p>";
    }
    return html + "</div>";
  }

  function renderProcedureOne(mod, side) {
    return '<div class="pc-item pc-one-item"><div class="pc-module-label">' + math(mod.label || "") + "</div>" +
      paperLink(side, mod.equation_id, "") +
      (mod.process_label ? '<div class="pc-process">' + esc(mod.process_label) + "</div>" : "") + "</div>";
  }

  // ---------------------------------------------------------------------------
  // 操作
  // ---------------------------------------------------------------------------

  function onBodyClick(e) {
    var btn = e.target && e.target.closest ? e.target.closest("[data-pc-action]") : null;
    if (!btn) return;
    var action = btn.getAttribute("data-pc-action");
    if (action === "pick") {
      open(state.a, btn.getAttribute("data-document-id"), state.titleA, btn.getAttribute("data-title"));
    } else if (action === "open-graph") {
      var side = btn.getAttribute("data-side");
      var d = state.data && state.data.documents && state.data.documents[side];
      if (d && window.GraphReview && window.GraphReview.open) {
        close();
        window.GraphReview.open(d.document_id, d.title || "");
      }
    } else if (action === "open-paper") {
      var pside = btn.getAttribute("data-side");
      var pd = state.data && state.data.documents && state.data.documents[pside];
      if (pd && window.GraphReview && window.GraphReview.openAt) {
        var cmp = document.getElementById("paper-compare-modal");
        if (cmp) cmp.hidden = true;
        showReturnButton();
        window.GraphReview.openAt(pd.document_id, pd.title || "", {
          view: "paper",
          equationId: btn.getAttribute("data-eq") || "",
          sectionId: btn.getAttribute("data-sec") || ""
        });
      }
    } else if (action === "open-strategy") {
      var key = btn.getAttribute("data-card-key") || "";
      if (key && window.MethodCard && window.MethodCard.open) window.MethodCard.open({ card_key: key }, null);
    } else if (action === "propose") {
      propose(parseInt(btn.getAttribute("data-index"), 10), parseInt(btn.getAttribute("data-partner"), 10), btn);
    }
  }

  // 既存の API を呼ぶだけ（新しい書き込み経路を作らない — PC8）:
  // ①POST /api/admin/library/entries（下書きのエントリ）②POST /api/admin/deliberation/identity-links を 2 回（候補）。
  function propose(index, partnerIndex, btn) {
    var item = state.data && state.data.equations && state.data.equations.both && state.data.equations.both[index];
    if (!item) return;
    var partner = (item.b || [])[partnerIndex];
    if (!partner) return;
    var docs = state.data.documents || {};
    var name = window.prompt(
      "共通ライブラリに出す部品の名前（何を定める式かが分かる名前）。確定はナレッジライブラリで行います。",
      "同じ形の式（" + docTitle("a").slice(0, 20) + " / " + docTitle("b").slice(0, 20) + "）"
    );
    if (!name) return;
    btn.disabled = true;
    var entryBody = {
      domain_key: "unassigned",
      entry_type: "equation",
      name: name,
      summary: item.match_reason || "",
      body: { matched_form_latex: item.a.latex || "" },
      source_document_ids: [docs.a.document_id, docs.b.document_id]
    };
    deps.apiFetch("/admin/library/entries", { method: "POST", body: JSON.stringify(entryBody) })
      .then(function (res) {
        if (!res.ok) throw new Error("共通ライブラリのエントリを作れませんでした。");
        return res.json();
      })
      .then(function (entry) {
        var links = [
          { doc: docs.a.document_id, eq: item.a.equation_id },
          { doc: docs.b.document_id, eq: partner.equation_id }
        ];
        var chain = Promise.resolve();
        links.forEach(function (link) {
          chain = chain.then(function () {
            return deps.apiFetch("/admin/deliberation/identity-links", {
              method: "POST",
              body: JSON.stringify({
                instance_element_type: "equation",
                instance_element_id: link.eq,
                document_id: link.doc,
                shared_part_id: entry.id,
                reason: item.match_reason || ""
              })
            }).then(function (res) {
              if (!res.ok) throw new Error("式の同一性リンクを付けられませんでした（論文の編集権限が要ります）。");
            });
          });
        });
        return chain;
      })
      .then(function () {
        state.notices["eq:" + index] = PROPOSE_DONE;
        render();
      })
      .catch(function (err) {
        state.notices["eq:" + index] = (err && err.message) || "候補として出せませんでした。";
        btn.disabled = false;
        render();
      });
  }

  // 教材行の「⋯」メニューの入口は admin.js が項目に直接付ける（パネルが click の伝播を止めるため — IK-1271）。

  window.PaperCompare = {
    init: function (options) {
      deps.apiFetch = options.apiFetch;
      deps.escHtml = options.escHtml;
    },
    open: open,
    openPicker: openPicker,
    close: close
  };
})();
