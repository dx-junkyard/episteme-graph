/* 手法のカード — モーダル 1 つ（method_cards_design.md §8.1 / §20.4）。
 *
 * - ES5 / IIFE。window.MethodCard = { init(deps), open(ref, context), close() } を公開する。
 *   学習・管理の両方が読む置き方（paper-plates.js と同じ）。カードの描画を画面ごとに再実装しない。
 * - ref = {card_key, …}（理論モジュール DTO の method_card 参照）。context = {document_id, step}（任意。
 *   step は {derivation_id}:{step_id}）。両方そろったときだけ「この論文での使われ方」を API に頼む。
 * - 中身はすべて GET /api/admin/method-cards/{card_key} の DTO の値を描く。族名・型名・型の印・出所の文言を
 *   この JS に持たない（印は DTO の mark、名前は name / path_label、出所は status_label）。
 * - 文字は textContent、数式は window.EGMath.renderToString（描けない式は出さない）。
 * - 絵柄・系統の色と外形は window.TheoryArchitecture（iconSvg / groupStyle / shapeSvg）を使う（表を複製しない）。
 * - 取得失敗・available:false は事実文 1 行（空のカードを出さない = MC11）。Esc と背景クリックで閉じ、
 *   開く前のフォーカスへ戻す。
 * - 学習者モード（Phase 4・§8.2 / §9）: context = {mode: "learner", course_id, document_id?, step?}。
 *   GET /api/learning/courses/{cid}/method-cards/{card_key} だけを読み、教員向けの操作（一覧・攻略の表・
 *   攻略の型の区画・現れる論文）を出さない。カードの下に「まだ分からない」を置き、押したときだけ
 *   3 つの出口を同じ重さで並べる（どれかを勧めない・数を出さない = MC7 / MC8）。
 *   学習者モードのアンカー ID は LEARNER_ANCHORS（学習画面の表 core/help_kb/ui_anchors.py）。
 *   攻略の型のカード（strategy:…）も学習者モードで開ける（attack_pattern_library_design.md §11）:
 *   GET /api/learning/courses/{cid}/attack-patterns/{key} だけを読み、比較の導線・攻略の表・状態の操作を出さない。
 *   手法のカードの学習者 DTO に serves_strategies があれば「この手法が仕える攻略」を出す。
 * - 対話の画面文脈（SA1 = 参照だけ）: currentCardKey() = いま開いているカードのキー、
 *   takeAskCardKey() = 「このカードについて尋ねる」の直後の 1 往復だけのキー（取ると消える）。
 */
(function () {
  "use strict";

  var deps = { apiFetch: null, focusComposer: null };
  var MODAL_ID = "method-card-modal";
  var SCHEMATIC_NOTICE = "模式図です（実際のデータではありません）";
  var LOAD_FAILED_TEXT = "カードを読み込めませんでした。時間をおいて開き直してください。";
  var LOADING_TEXT = "読み込み中…";
  var LABELS = {
    glossary: "このカードの言葉",
    general_form: "一般の形",
    siblings: "同じ系統の手法との違い",
    keeps: "変わらないもの",
    loses: "失われるもの",
    use_when: "使う場面",
    breaks_when: "効かなくなる条件",
    context: "この論文での使われ方",
    requires: "先に知っておくこと",
    inputs: "入力の式",
    outputs: "出力の式",
    quote: "原文の根拠",
    close: "閉じる",
    parent: "このカードの親: ",
    aliases: "別名: ",
    appears_in: "この手法が現れる論文",
    appears_hidden: "閲覧できない教材にも現れます。",
    catalog: "手法の一覧",
    back_to_catalog: "← 手法の一覧へ",
    catalog_failed: "手法の一覧を読み込めませんでした。時間をおいて開き直してください。",
    catalog_unavailable: "（取り込まれていません）",
    // 攻略の型のカード（attack_pattern_library_design.md §5.3）。型の名前・見分け方・手放すものの名前は DTO の文字列を描く。
    serves: "この手法が仕える攻略",
    ak_obstacles: "妨げ",
    ak_move: "どう進むか",
    ak_pays: "何を払うか",
    ak_tell: "気づく手がかり",
    ak_methods: "実現する手法",
    ak_alternatives: "同じ妨げへの別の攻略",
    ak_fails_when: "払ったものが効いてくる条件",
    ak_papers: "現れる論文",
    ak_varies: "論文によって変わります",
    // 論文によって変わる型では、カードの値は「典型」と添えて並べる（カードの値と「論文によって変わります」が矛盾に読めないように）。
    ak_typical: "典型: ",
    // 現れる論文の行に添える、その論文の読み取りの値（カードの値ではない）。
    ak_paper_concession: "この論文で手放したもの: ",
    ak_paper_methods: "この論文で使った手法: ",
    ak_inherited: "型から引き継ぎ",
    ak_kind: "攻略の型",
    attack_table: "攻略の表",
    attack_table_toggle: "攻略の表で見る",
    tree_toggle: "手法の一覧で見る",
    back_to_attack_table: "← 攻略の表へ",
    attack_table_failed: "攻略の表を読み込めませんでした。時間をおいて開き直してください。",
    // Phase 2（attack_pattern_library_design.md §8）: 確定した読み取りで使われたもの・同じ妨げへの別の攻略の論文。
    ak_used: "このコーパスで使われたもの（確定した読み取り）",
    ak_row_papers: "確定した読み取りのある論文",
    ak_compare: "同じ妨げに別の攻略を当てた論文",
    ak_compare_failed: "論文の並びを読み込めませんでした。時間をおいて開き直してください。",
    // 学習者モードの「まだ分からない」（method_cards_design.md §9）。3 つの出口は同じ重さで並べる。
    unclear: "まだ分からない",
    unclear_failed: "記録できませんでした。時間をおいて押し直してください。",
    unclear_withdraw: "取り消す",
    unclear_withdraw_failed: "取り消せませんでした。時間をおいて押し直してください。",
    exit_prereq: "先に知っておくこと",
    exit_example: "この論文での例",
    exit_ask: "このカードについて尋ねる",
    // 教員向け: 手法の一覧の「まだ分からない」の集約（§9.1・k-匿名・人数はレンジだけ）。
    unclear_insights: "学習者の「まだ分からない」",
    unclear_insights_range: "人数のレンジ: "
  };
  // 学習者モードのアンカー（学習画面の表 core/help_kb/ui_anchors.py に登録）。管理画面の表とは別の語彙。
  var LEARNER_ANCHORS = {
    card: "material.method-card",
    unclear: "material.method-card-unclear"
  };
  var STRATEGY_PREFIX = "strategy:";
  var FALLBACK_COLOR = "#64748b";

  var state = { seq: 0, ref: null, context: null, returnFocus: null, keyHandler: null, fromCatalog: false,
    catalogView: "tree", mode: "admin", courseId: "", openKey: "", askKey: "" };

  function isLearner() { return state.mode === "learner"; }

  // 学習者モードの攻略の型のカード（凍結版だけ・AK-O1）。
  function learnerStrategyBase(cardKey) {
    return "/learning/courses/" + encodeURIComponent(state.courseId) + "/attack-patterns/" + encodeURIComponent(cardKey);
  }

  // 学習者モードでは管理画面のアンカー ID の代わりに学習画面のアンカーを付ける。
  function anchorFor(adminId) { return isLearner() ? LEARNER_ANCHORS.card : adminId; }

  // カードの中のリンク（兄弟・親など）から開くときの context（モードとコースを引き継ぐ）。
  function linkContext(keepDocument) {
    var ctx = keepDocument && state.context ? { document_id: state.context.document_id, step: state.context.step } : {};
    if (isLearner()) { ctx.mode = "learner"; ctx.course_id = state.courseId; }
    return ctx;
  }

  function str(v) { return v == null ? "" : String(v); }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = String(text);
    return n;
  }

  // ---- 数式（EGMath を通す。描けない式は出さない） -------------------------------------

  function renderMath(node, src, display) {
    var m = window.EGMath;
    if (!m || !m.renderToString) return false;
    var html = "";
    try { html = m.renderToString(String(src), { displayMode: !!display }); } catch (e) { html = ""; }
    var failed = !html || (m.isFailed ? m.isFailed(html) : html.indexOf("data-eg-math-failed") >= 0);
    if (failed) return false;
    node.innerHTML = html;
    return true;
  }

  // 式のブロック。描けたときだけ親に付ける。
  function mathBlock(parent, cls, src) {
    if (!str(src).trim()) return false;
    var n = el("div", cls);
    if (renderMath(n, src, true)) { parent.appendChild(n); return true; }
    parent.setAttribute("data-mc-math-dropped", "1");
    return false;
  }

  // "文 $式$ 文" を文字と数式に分けて入れる。描けない式は元の文字のまま（$ を外して）入れる。
  function rich(node, text) {
    var parts = str(text).split(/(\$[^$]+\$)/g);
    for (var i = 0; i < parts.length; i++) {
      var p = parts[i];
      if (!p) continue;
      if (p.length > 2 && p.charAt(0) === "$" && p.charAt(p.length - 1) === "$") {
        var sp = el("span", "mc-inline-math");
        if (!renderMath(sp, p.slice(1, -1), false)) sp.textContent = p.slice(1, -1);
        node.appendChild(sp);
      } else {
        node.appendChild(document.createTextNode(p));
      }
    }
    return node;
  }

  // 下絵に渡す数式の口（MCSketch の ctx.tex）。描けたかを返す。
  function sketchTex(node, src, display) {
    if (renderMath(node, src, display)) return true;
    node.textContent = str(src);
    return false;
  }

  // 長い式は枠に収まるまで字を小さくする（切れた式を見せない）。
  function fitMath(root) {
    if (!root) return;
    var nodes = root.querySelectorAll(".mc-form, .mc-ex-eq");
    for (var i = 0; i < nodes.length; i++) {
      var n = nodes[i];
      var size = 100;
      n.style.fontSize = "";
      while (n.scrollWidth > n.clientWidth + 1 && size > 58) {
        size -= 6;
        n.style.fontSize = size + "%";
      }
    }
  }

  function scheduleFit(root) {
    var run = function () {
      fitMath(root);
      // 下絵の中の数式も、カードが DOM に付いて寸法が出た後に測り直す（render は付く前に呼ばれる）。
      if (window.MCSketch && typeof window.MCSketch.refit === "function") {
        try { window.MCSketch.refit(root); } catch (e) { /* 測り直せなければ描いたときの大きさのまま */ }
      }
      if (root) root.setAttribute("data-mc-ready", "1");
    };
    if (document.fonts && document.fonts.ready && document.fonts.ready.then) {
      document.fonts.ready.then(function () { setTimeout(run, 30); });
    } else {
      setTimeout(run, 120);
    }
  }

  // ---- 絵柄（TheoryArchitecture の表を使う） ------------------------------------------

  function groupStyle(group) {
    var arch = window.TheoryArchitecture;
    var st = arch && arch.groupStyle ? arch.groupStyle(group) : null;
    return st || { color: FALLBACK_COLOR, shape: "circle" };
  }

  function badge(dto) {
    var arch = window.TheoryArchitecture || {};
    var st = groupStyle(dto.group);
    var b = el("div", "mc-badge");
    if (arch.shapeSvg) b.innerHTML = arch.shapeSvg(st.shape, st.color, 44);
    var glyph = el("span", "mc-glyph");
    if (arch.iconSvg) glyph.innerHTML = arch.iconSvg(dto.family, 24);
    b.appendChild(glyph);
    if (str(dto.mark)) {
      var m = el("span", "mc-mark", dto.mark);
      m.style.color = st.color;
      b.appendChild(m);
    }
    return b;
  }

  // ---- 区画 ------------------------------------------------------------------------

  function sec(title, extraCls) {
    var s = el("section", "mc-sec" + (extraCls ? " " + extraCls : ""));
    s.appendChild(el("p", "mc-sec-title", title));
    return s;
  }

  function box(cls, label, text) {
    var d = el("div", "mc-box " + cls);
    d.appendChild(el("p", "lab", label));
    rich(d.appendChild(el("p")), text);
    return d;
  }

  // 保存の形 {slot: value} に戻す（DTO は [{slot, value}] の列）。
  function sketchLabels(list) {
    var out = {};
    var items = list || [];
    if (Object.prototype.toString.call(items) !== "[object Array]") return out;
    for (var i = 0; i < items.length; i++) {
      var it = items[i];
      if (it && str(it.slot)) out[str(it.slot)] = it.value;
    }
    return out;
  }

  function visualHtml(root, dto, color) {
    var sketch = dto.sketch;
    var picture = dto.picture;
    if (sketch && sketch.type && window.MCSketch && window.MCSketch.render) {
      var skBox = el("div", "mc-sketch");
      var ok = null;
      try {
        ok = window.MCSketch.render(skBox, {
          type: sketch.type, labels: sketchLabels(sketch.labels), options: sketch.options || {}
        }, { color: color, tex: sketchTex });
      } catch (e) { ok = null; }
      if (ok) {
        skBox.appendChild(el("p", "mc-sketch-note", SCHEMATIC_NOTICE));
        root.appendChild(skBox);
        return;
      }
    }
    if (picture && picture.plate_type && window.PaperPlates && window.PaperPlates.renderPicture) {
      var pic = el("div", "mc-pic");
      var okPic = false;
      try {
        okPic = window.PaperPlates.renderPicture(pic, {
          plate_type: picture.plate_type, spec: picture.spec, schematic_notice: SCHEMATIC_NOTICE
        }, { legend: false });
      } catch (e2) { okPic = false; }
      if (okPic) root.appendChild(pic);
    }
  }

  function generalFormHtml(root, form) {
    if (!form || !(str(form.before).trim() || str(form.after).trim())) return;
    var f = el("div", "mc-formwrap");
    f.appendChild(el("p", "mc-form-label", LABELS.general_form));
    var okBefore = mathBlock(f, "mc-form", form.before);
    var arrow = null;
    if (okBefore && str(form.after).trim()) {
      arrow = rich(el("p", "mc-form-arrow"), "↓ " + str(form.step_label));
      f.appendChild(arrow);
    }
    var okAfter = mathBlock(f, "mc-form", form.after);
    if (arrow && !okAfter) f.removeChild(arrow);
    if (okBefore || okAfter) root.appendChild(f);
  }

  function siblingsHtml(root, dto, color) {
    var sibs = dto.siblings || [];
    // 族・型は自分を含めて 2 つ以上で並べる。名前のある手法は比較の相手が 1 つでも並べる（自分を含まないことがある）。
    if (sibs.length < (str(dto.level) === "named" ? 1 : 2)) return;
    var s = sec(LABELS.siblings);
    var g = el("div", "mc-sib");
    for (var i = 0; i < sibs.length; i++) {
      var sib = sibs[i];
      if (!sib) continue;
      var who;
      if (sib.is_self) {
        who = el("span", "who me");
      } else {
        who = el("button", "who mc-sib-link");
        who.type = "button";
        who.setAttribute("data-ui-anchor", anchorFor("graph-review.method-card"));
        who.setAttribute("data-mc-card-key", str(sib.card_key));
        (function (ref) {
          who.addEventListener("click", function () { open(ref, linkContext(true), { fromCatalog: state.fromCatalog }); });
        })({ card_key: sib.card_key, level: sib.level, name: sib.name, mark: sib.mark });
      }
      if (str(sib.mark)) {
        var dot = el("span", "dot", sib.mark);
        dot.style.color = color;
        who.appendChild(dot);
      }
      who.appendChild(document.createTextNode(str(sib.name)));
      g.appendChild(who);
      rich(g.appendChild(el("span", "what" + (sib.is_self ? " me-what" : ""))), sib.contrast_line);
    }
    s.appendChild(g);
    root.appendChild(s);
  }

  function factLines(parent, facts) {
    var list = facts || [];
    for (var i = 0; i < list.length; i++) {
      if (str(list[i]).trim()) parent.appendChild(el("p", "mc-fact", list[i]));
    }
  }

  function equationRows(parent, label, items) {
    var list = items || [];
    if (!list.length) return false;
    var any = false;
    var wrap = el("div", "mc-ex-group");
    wrap.appendChild(el("p", "mc-ex-title", label));
    for (var i = 0; i < list.length; i++) {
      var it = list[i];
      if (!it) continue;
      var row = el("div", "mc-ex-row");
      if (str(it.label)) rich(row.appendChild(el("p", "mc-ex-label")), it.label);
      var ok = mathBlock(row, "mc-ex-eq", it.latex);
      if (str(it.reconstructed_mark)) row.appendChild(el("p", "mc-ex-mark", it.reconstructed_mark));
      if (ok || str(it.label)) { wrap.appendChild(row); any = true; }
    }
    if (any) parent.appendChild(wrap);
    return any;
  }

  // この手順の型の読み取り（method_cards_design.md §21.4 の context.reading）。文はすべて DTO の文字列。
  function readingHtml(parent, reading) {
    if (!reading) return;
    var label = str(reading.status_label).trim();
    var name = str(reading.name).trim();
    var line = label && name ? label + ": " + name : (label || name);
    if (line) parent.appendChild(el("p", "mc-reading", line));
    var quote = str(reading.quote).trim();
    if (quote) rich(parent.appendChild(el("p", "mc-ex-quote")), "“" + quote + "”");
    factLines(parent, reading.facts);
  }

  function contextHtml(root, ctx) {
    if (!ctx) return;
    var s = sec(LABELS.context, "mc-context");
    readingHtml(s, ctx.reading);
    if (ctx.available !== false) {
      var formulas = ctx.step_formulas || {};
      var hasIn = equationRows(s, LABELS.inputs, formulas.inputs);
      if (hasIn && (formulas.outputs || []).length) s.appendChild(el("p", "mc-form-arrow", "↓"));
      equationRows(s, LABELS.outputs, formulas.outputs);
      var quotes = ctx.evidence || [];
      for (var i = 0; i < quotes.length; i++) {
        var q = quotes[i] && str(quotes[i].quote).trim();
        if (!q) continue;
        if (i === 0) s.appendChild(el("p", "mc-ex-title", LABELS.quote));
        rich(s.appendChild(el("p", "mc-ex-quote")), "“" + q + "”");
      }
    }
    factLines(s, ctx.facts);
    root.appendChild(s);
  }

  function requiresHtml(root, list) {
    var items = (list || []).filter(function (x) { return str(x).trim(); });
    if (!items.length) return;
    var s = sec(LABELS.requires, "mc-req-sec");
    var r = el("div", "mc-req");
    for (var i = 0; i < items.length; i++) rich(r.appendChild(el("span", "mc-chip")), items[i]);
    s.appendChild(r);
    root.appendChild(s);
  }

  // ---- 名前のある手法の段（method_cards_design.md §22.6）。文はすべて DTO の文字列 ----------------

  // 親のカード（型。4 枚だけ族）へのリンク。押すと親のカードを開く。
  function parentLinkHtml(parent, dto) {
    var ref = dto.parent_ref;
    if (!ref || !str(ref.card_key) || !str(ref.name)) return;
    var p = el("p", "mc-parent");
    p.appendChild(document.createTextNode(LABELS.parent));
    var b = el("button", "mc-parent-link");
    b.type = "button";
    b.setAttribute("data-ui-anchor", anchorFor("graph-review.method-card"));
    b.setAttribute("data-mc-card-key", str(ref.card_key));
    if (str(ref.mark)) b.appendChild(el("span", "dot", ref.mark));
    b.appendChild(document.createTextNode(str(ref.name)));
    b.addEventListener("click", function () {
      open({ card_key: ref.card_key, level: ref.level, name: ref.name, mark: ref.mark }, linkContext(true),
        { fromCatalog: state.fromCatalog });
    });
    p.appendChild(b);
    parent.appendChild(p);
  }

  function aliasesHtml(parent, list) {
    var items = (list || []).filter(function (x) { return str(x).trim(); });
    if (!items.length) return;
    var p = el("p", "mc-aliases");
    p.appendChild(document.createTextNode(LABELS.aliases));
    for (var i = 0; i < items.length; i++) {
      if (i) p.appendChild(document.createTextNode("、"));
      rich(p.appendChild(el("span", "mc-alias")), items[i]);
    }
    parent.appendChild(p);
  }

  // この手法が現れる論文: 閲覧できる教材の題名の列だけ。件数は出さない。
  function appearsInHtml(root, info) {
    if (!info) return;
    var docs = (info.documents || []).filter(function (d) { return d && str(d.title).trim(); });
    var facts = (info.facts || []).filter(function (f) { return str(f).trim(); });
    if (!docs.length && !info.hidden && !facts.length) return;
    var s = sec(LABELS.appears_in, "mc-appears");
    if (docs.length) {
      var ul = el("ul", "mc-appears-list");
      for (var i = 0; i < docs.length; i++) {
        var li = el("li", null, docs[i].title);
        li.setAttribute("data-mc-document-id", str(docs[i].document_id));
        ul.appendChild(li);
      }
      s.appendChild(ul);
    }
    if (info.hidden) s.appendChild(el("p", "mc-fact", LABELS.appears_hidden));
    factLines(s, facts);
    root.appendChild(s);
  }

  function backToCatalogHtml(card) {
    if (!state.fromCatalog || isLearner()) return;
    var toTable = state.catalogView === "attack";
    var b = el("button", "mc-back-catalog", toTable ? LABELS.back_to_attack_table : LABELS.back_to_catalog);
    b.type = "button";
    b.setAttribute("data-ui-anchor", toTable ? "method-card.attack-table" : "graph-review.method-catalog");
    b.addEventListener("click", function () { if (toTable) openAttackTable(); else openCatalog(); });
    card.appendChild(b);
  }

  function renderCard(body, dto) {
    var color = groupStyle(dto.group).color;
    var card = el("article", "mc-card");
    card.setAttribute("data-card", str(dto.card_key));
    card.setAttribute("data-mc-level", str(dto.level));
    backToCatalogHtml(card);

    var head = el("div", "mc-head");
    head.appendChild(badge(dto));
    var title = el("div", "mc-title");
    var name = el("h2", "mc-name", dto.name);
    name.id = "method-card-title";
    title.appendChild(name);
    if (str(dto.path_label)) title.appendChild(el("p", "mc-path", dto.path_label));
    var named = str(dto.level) === "named";
    if (named) {
      parentLinkHtml(title, dto);
      aliasesHtml(title, dto.aliases);
    }
    head.appendChild(title);
    if (str(dto.status_label)) head.appendChild(el("span", "mc-origin", dto.status_label));
    card.appendChild(head);

    if (str(dto.one_line)) rich(card.appendChild(el("p", "mc-one")), dto.one_line);

    var glossary = (dto.glossary || []).filter(function (g) { return g && str(g.term).trim(); });
    if (glossary.length) {
      var gs = sec(LABELS.glossary, "mc-gloss-top");
      var gg = el("div", "mc-gloss");
      for (var i = 0; i < glossary.length; i++) {
        rich(gg.appendChild(el("span", "term")), glossary[i].term);
        rich(gg.appendChild(el("span", "gloss")), glossary[i].gloss);
      }
      gs.appendChild(gg);
      card.appendChild(gs);
    }

    var vis = el("div", "mc-vis");
    visualHtml(vis, dto, color);
    generalFormHtml(vis, dto.general_form);
    if (vis.childNodes.length) card.appendChild(vis);

    siblingsHtml(card, dto, color);

    var two = el("div", "mc-two");
    if (str(dto.keeps)) two.appendChild(box("keep", LABELS.keeps, dto.keeps));
    if (str(dto.loses)) two.appendChild(loseBox(dto));
    if (two.childNodes.length) card.appendChild(two);
    var two2 = el("div", "mc-two");
    if (str(dto.use_when)) two2.appendChild(box("ok", LABELS.use_when, dto.use_when));
    if (str(dto.breaks_when)) two2.appendChild(box("ng", LABELS.breaks_when, dto.breaks_when));
    if (two2.childNodes.length) card.appendChild(two2);

    // 「この手法が仕える攻略」は両方のモードで出す（学習者 DTO の serves_strategies は凍結版のある攻略の型だけ）。
    // 現れる論文・前提の文字列は教員向け。
    servesHtml(card, dto.serves_strategies);
    contextHtml(card, dto.context);
    if (named && !isLearner()) appearsInHtml(card, dto.appears_in);
    if (!isLearner()) requiresHtml(card, dto.requires);
    factLines(card, dto.facts);
    if (isLearner()) unclearHtml(card, dto);

    body.innerHTML = "";
    body.appendChild(card);
    state.openKey = str(dto.card_key);
    scheduleFit(card);
  }

  // ---- 学習者モードの「まだ分からない」（method_cards_design.md §9）。文はサーバの fact を素通し ------------
  // 押したときだけ出口を出す（自動で開かない・勧めない・数を出さない = MC7 / MC8）。

  function learnerCardBase(cardKey) {
    return "/learning/courses/" + encodeURIComponent(state.courseId) + "/method-cards/" + encodeURIComponent(cardKey);
  }

  function focusComposer() {
    if (deps.focusComposer) { try { deps.focusComposer(); } catch (e) { /* noop */ } return; }
    var input = document.getElementById("chat-input");
    if (input && input.focus) { try { input.focus(); } catch (e2) { /* noop */ } }
  }

  // 出口 1 つ（3 つとも同じ部品・同じ見た目）。
  function exitBox(title) {
    var d = el("div", "mc-unclear-exit");
    d.appendChild(el("p", "mc-unclear-exit-title", title));
    return d;
  }

  function exitButton(label, handler) {
    var b = el("button", "mc-unclear-exit-btn", label);
    b.type = "button";
    b.setAttribute("data-ui-anchor", LEARNER_ANCHORS.unclear);
    b.addEventListener("click", handler);
    return b;
  }

  function unclearExits(card, dto) {
    var exits = el("div", "mc-unclear-exits");
    // 1. 先に知っておくこと（教員が登録した 1 段だけ。カードがあれば開く・無ければ名前だけ）。
    var pre = (dto.prerequisites || []).filter(function (p) { return p && str(p.name).trim(); });
    if (pre.length) {
      var e1 = exitBox(LABELS.exit_prereq);
      var row = el("div", "mc-req");
      for (var i = 0; i < pre.length; i++) {
        var p = pre[i];
        if (p.card_ref && str(p.card_ref.card_key)) {
          (function (ref) {
            var b = exitButton("", function () {
              open({ card_key: ref.card_key, level: ref.level, name: ref.name, mark: ref.mark }, linkContext(false));
            });
            b.className = "mc-chip mc-chip-link";
            rich(b, p.name);
            row.appendChild(b);
          })(p.card_ref);
        } else {
          rich(row.appendChild(el("span", "mc-chip")), p.name);
        }
      }
      e1.appendChild(row);
      exits.appendChild(e1);
    }
    // 2. この論文での例（このカードに論文の区画があるときだけ。無ければ出さない）。
    var ctxSec = card.querySelector(".mc-context");
    if (dto.context && ctxSec) {
      var e2 = exitBox(LABELS.exit_example);
      e2.appendChild(exitButton(LABELS.exit_example, function () {
        if (ctxSec.scrollIntoView) ctxSec.scrollIntoView({ block: "start" });
        ctxSec.tabIndex = -1;
        if (ctxSec.focus) ctxSec.focus();
      }));
      exits.appendChild(e2);
    }
    // 3. このカードについて尋ねる（カードを閉じて対話欄へ。次の 1 往復だけカードのキーを画面文脈に載せる）。
    var key = str(dto.card_key);
    var e3 = exitBox(LABELS.exit_ask);
    e3.appendChild(exitButton(LABELS.exit_ask, function () {
      close();
      state.askKey = key;
      focusComposer();
    }));
    exits.appendChild(e3);
    return exits;
  }

  function unclearHtml(card, dto) {
    var key = str(dto.card_key);
    if (!isLearner() || !state.courseId || !key) return;
    var s = el("section", "mc-sec mc-unclear");
    var btn = el("button", "mc-unclear-btn", LABELS.unclear);
    btn.type = "button";
    btn.setAttribute("data-ui-anchor", LEARNER_ANCHORS.unclear);
    var out = el("div", "mc-unclear-out");
    out.hidden = true;
    s.appendChild(btn);
    s.appendChild(out);
    card.appendChild(s);

    btn.addEventListener("click", function () {
      if (btn.disabled) return;
      btn.disabled = true;
      var seq = state.seq;
      postJson(learnerCardBase(key) + "/unclear").then(function (res) {
        if (seq !== state.seq) return;
        res = res || {};
        out.innerHTML = "";
        if (str(res.fact).trim()) out.appendChild(el("p", "mc-fact", res.fact));
        // 教員ロール（recorded:false）は事実文だけ。
        if (res.recorded !== false) out.appendChild(unclearExits(card, dto));
        if (res.recorded !== false && str(res.trace_id)) {
          var w = el("button", "mc-unclear-withdraw", LABELS.unclear_withdraw);
          w.type = "button";
          w.setAttribute("data-ui-anchor", LEARNER_ANCHORS.unclear);
          w.addEventListener("click", function () {
            if (w.disabled) return;
            w.disabled = true;
            var seq2 = state.seq;
            postJson("/learning/method-cards/unclear/" + encodeURIComponent(str(res.trace_id)) + "/withdraw")
              .then(function (r2) {
                if (seq2 !== state.seq) return;
                out.innerHTML = "";
                if (r2 && str(r2.fact).trim()) out.appendChild(el("p", "mc-fact", r2.fact));
                btn.disabled = false;
              }).catch(function () {
                if (seq2 !== state.seq) return;
                w.disabled = false;
                out.appendChild(el("p", "mc-fact", LABELS.unclear_withdraw_failed));
              });
          });
          out.appendChild(w);
        }
        out.hidden = false;
      }).catch(function () {
        if (seq !== state.seq) return;
        out.innerHTML = "";
        out.appendChild(el("p", "mc-fact", LABELS.unclear_failed));
        out.hidden = false;
        btn.disabled = false;
      });
    });
  }


  // ---- 攻略の型（attack_pattern_library_design.md §5.3 / §10）。文はすべて DTO の文字列 ----------------

  function isStrategyKey(cardKey) { return str(cardKey).indexOf(STRATEGY_PREFIX) === 0; }

  // 手放すものの言い方（ks_loop 第 2 周 Y2・§19.8）: サーバの 1 句（DTO の concession_text = vocab.concession_phrase）を
  // そのまま 1 つのチップで描く。論文によって変わる型は「論文によって変わります（典型: 〜）」— 「典型」と
  // 「論文によって変わります」を別々のチップに分けない。古い DTO（concession_text なし）だけ従来の組み立てに落とす。
  function concessionChip(parent, ref) {
    var text = str(ref && ref.concession_text).trim();
    if (text) {
      parent.appendChild(el("span", "mc-ak-concession", text));
      return;
    }
    var name = str(ref && ref.concession_name).trim();
    if (!name) return;
    var varies = !!(ref && ref.concession_varies);
    parent.appendChild(el("span", "mc-ak-concession", (varies ? LABELS.ak_typical : "") + name));
    if (varies) parent.appendChild(el("span", "mc-ak-varies", LABELS.ak_varies));
  }

  // 「失われるもの」: 手放すものの型の名前を前に添える（手法のカード §10）。
  function loseBox(dto) {
    var d = el("div", "mc-box lose");
    d.appendChild(el("p", "lab", LABELS.loses));
    var p = el("p");
    if (str(dto.concession_name).trim()) {
      p.appendChild(el("span", "mc-ak-concession", dto.concession_name));
      p.appendChild(document.createTextNode(" "));
    }
    rich(p, dto.loses);
    d.appendChild(p);
    return d;
  }

  // 攻略の型のカードを開くボタン（手法のカード・攻略の型のカード・攻略の表のどこからでも同じ部品）。
  function strategyButton(ref, withConcession) {
    var b = el("button", "mc-ak-link");
    b.type = "button";
    b.setAttribute("data-ui-anchor", anchorFor("method-card.strategy-open"));
    b.setAttribute("data-mc-card-key", str(ref.card_key));
    b.appendChild(document.createTextNode(str(ref.name)));
    b.addEventListener("click", function () {
      open({ card_key: ref.card_key, name: ref.name }, linkContext(true), { fromCatalog: state.fromCatalog });
    });
    var wrap = el("span", "mc-ak-item");
    wrap.appendChild(b);
    if (withConcession) concessionChip(wrap, ref);
    return wrap;
  }

  // 手法のカードを開くボタン（攻略の型のカードの「実現する手法」）。
  function methodButton(ref) {
    var b = el("button", "mc-ak-link");
    b.type = "button";
    b.setAttribute("data-ui-anchor", anchorFor("graph-review.method-card"));
    b.setAttribute("data-mc-card-key", str(ref.card_key));
    if (str(ref.mark)) b.appendChild(el("span", "mc-ak-mark", ref.mark));
    b.appendChild(document.createTextNode(str(ref.name)));
    b.addEventListener("click", function () {
      open({ card_key: ref.card_key, level: ref.level, name: ref.name, mark: ref.mark }, linkContext(false),
        { fromCatalog: state.fromCatalog });
    });
    var wrap = el("span", "mc-ak-item");
    wrap.appendChild(b);
    if (ref.inherited) wrap.appendChild(el("span", "mc-ak-inherited", LABELS.ak_inherited));
    return wrap;
  }

  function refList(parent, items, render) {
    var list = (items || []).filter(function (r) { return r && str(r.card_key) && str(r.name).trim(); });
    if (!list.length) return false;
    var ul = el("ul", "mc-ak-list");
    for (var i = 0; i < list.length; i++) ul.appendChild(el("li")).appendChild(render(list[i]));
    parent.appendChild(ul);
    return true;
  }

  // 手法のカードの「この手法が仕える攻略」。値が無ければ区画を出さない。
  function servesHtml(root, list) {
    var s = sec(LABELS.serves, "mc-ak-serves");
    if (refList(s, list, function (r) { return strategyButton(r, true); })) root.appendChild(s);
  }

  function textSec(root, title, text, cls) {
    if (!str(text).trim()) return;
    var s = sec(title, cls);
    rich(s.appendChild(el("p", "mc-ak-text")), text);
    root.appendChild(s);
  }

  function renderStrategyCard(body, dto) {
    var card = el("article", "mc-card mc-ak-card");
    card.setAttribute("data-card", str(dto.card_key));
    card.setAttribute("data-mc-level", "strategy");
    backToCatalogHtml(card);

    var head = el("div", "mc-head");
    var title = el("div", "mc-title");
    var name = el("h2", "mc-name", dto.name);
    name.id = "method-card-title";
    title.appendChild(name);
    title.appendChild(el("p", "mc-path", LABELS.ak_kind));
    head.appendChild(title);
    if (str(dto.status_label)) head.appendChild(el("span", "mc-origin", dto.status_label));
    card.appendChild(head);

    // 妨げ（型の名前と見分け方）。空なら DTO の事実文（特定の妨げに限らない）をここで出す。
    var obs = (dto.obstacles || []).filter(function (o) { return o && str(o.name).trim(); });
    var os = sec(LABELS.ak_obstacles, "mc-ak-obstacles");
    var factsShown = false;
    if (obs.length) {
      var og = el("div", "mc-gloss");
      for (var i = 0; i < obs.length; i++) {
        og.appendChild(el("span", "term", obs[i].name));
        rich(og.appendChild(el("span", "gloss")), obs[i].tell);
      }
      os.appendChild(og);
    } else {
      // 妨げが空のカード: 段の名前（攻略の表と同じ文字列・DTO の any_obstacle_name）と事実文。
      if (str(dto.any_obstacle_name).trim()) os.appendChild(el("p", "mc-ak-any-obstacle", dto.any_obstacle_name));
      factLines(os, dto.facts);
      factsShown = true;
    }
    card.appendChild(os);

    textSec(card, LABELS.ak_move, dto.move_line, "mc-ak-move");
    var vis = el("div", "mc-vis");
    generalFormHtml(vis, dto.general_form);
    if (vis.childNodes.length) card.appendChild(vis);

    if (str(dto.concession_name).trim() || str(dto.pays_line).trim()) {
      var ps = sec(LABELS.ak_pays, "mc-ak-pays");
      var head2 = el("p", "mc-ak-pays-head");
      concessionChip(head2, dto);
      if (head2.childNodes.length) ps.appendChild(head2);
      if (str(dto.concession_meaning).trim()) ps.appendChild(el("p", "mc-ak-meaning", dto.concession_meaning));
      if (str(dto.pays_line).trim()) rich(ps.appendChild(el("p", "mc-ak-text")), dto.pays_line);
      card.appendChild(ps);
    }

    textSec(card, LABELS.ak_tell, dto.tell_line, "mc-ak-tell");

    var ms = sec(LABELS.ak_methods, "mc-ak-methods");
    refList(ms, dto.methods, methodButton);
    factLines(ms, dto.methods_facts);
    if (ms.childNodes.length > 1) card.appendChild(ms);

    var as = sec(LABELS.ak_alternatives, "mc-ak-alternatives");
    refList(as, dto.alternatives, function (r) { return strategyButton(r, true); });
    factLines(as, dto.alternatives_facts);
    if (as.childNodes.length > 1) card.appendChild(as);

    textSec(card, LABELS.ak_fails_when, dto.fails_when, "mc-ak-fails");

    // 現れる論文: 題の列挙だけ（件数は出さない）。閲覧できない教材は真偽の 1 文（DTO の papers_facts）。
    var papers = (dto.papers || []).filter(function (d) { return d && str(d.title).trim(); });
    var paperFacts = (dto.papers_facts || []).filter(function (f) { return str(f).trim(); });
    // 候補（未確認）の段: 教員の面だけ DTO にある（学習者の DTO には無い）。確定の段と分けて下に置く。
    var candPapers = isLearner() ? [] :
      (dto.candidate_papers || []).filter(function (d) { return d && str(d.title).trim(); });
    if (papers.length || dto.papers_hidden || paperFacts.length || candPapers.length) {
      var pps = sec(LABELS.ak_papers, "mc-appears");
      if (papers.length) pps.appendChild(paperTitleList(papers));
      if (candPapers.length) {
        pps.appendChild(el("p", "mc-ak-row-used", str(dto.candidate_papers_label)));
        pps.appendChild(paperTitleList(candPapers));
      }
      // 開ける論文（確定・候補）の行を先に、事実文（開けない論文にも確定した読み取りがある）は段の最後（§19.8 Y3）。
      if (paperFacts.length) factLines(pps, paperFacts);
      else if (dto.papers_hidden) pps.appendChild(el("p", "mc-fact", LABELS.appears_hidden));
      card.appendChild(pps);
    }

    // 同じ妨げに別の攻略を当てた論文（GET /admin/attack-patterns/compare?obstacle=）への導線。妨げの型ごとに 1 つ。
    if (!isLearner() && obs.length) {
      var cs = sec(LABELS.ak_compare, "mc-ak-compare");
      for (var c = 0; c < obs.length; c++) {
        if (str(obs[c].key)) cs.appendChild(compareButton({ obstacle: obs[c].key }, obs[c].name));
      }
      if (cs.childNodes.length > 1) card.appendChild(cs);
    }

    if (!factsShown) factLines(card, dto.facts);

    body.innerHTML = "";
    body.appendChild(card);
    scheduleFit(card);
  }

  function renderFact(body, text) {
    state.openKey = "";
    body.innerHTML = "";
    var p = el("p", "mc-fact mc-fact-only", text);
    p.setAttribute("data-mc-ready", "1");
    body.appendChild(p);
  }

  // ---- モーダル --------------------------------------------------------------------

  function ensureModal() {
    var modal = document.getElementById(MODAL_ID);
    if (modal) return modal;
    modal = el("div", "mc-modal");
    modal.id = MODAL_ID;
    modal.hidden = true;
    modal.setAttribute("data-ui-anchor", "method-card.modal");
    var dialog = el("div", "mc-dialog");
    dialog.setAttribute("role", "dialog");
    dialog.setAttribute("aria-modal", "true");
    dialog.setAttribute("aria-labelledby", "method-card-title");
    dialog.tabIndex = -1;
    var closeBtn = el("button", "mc-close", "×");
    closeBtn.type = "button";
    closeBtn.setAttribute("aria-label", LABELS.close);
    closeBtn.addEventListener("click", close);
    var body = el("div", "mc-body");
    dialog.appendChild(closeBtn);
    dialog.appendChild(body);
    modal.appendChild(dialog);
    modal.addEventListener("click", function (e) { if (e.target === modal) close(); });
    document.body.appendChild(modal);
    return modal;
  }

  function fetchJson(path) {
    if (deps.apiFetch) {
      return deps.apiFetch(path).then(function (res) {
        if (!res || !res.ok) throw new Error("HTTP " + (res && res.status));
        return res.json();
      });
    }
    var headers = {};
    try {
      var token = window.localStorage ? window.localStorage.getItem("eg_token") : null;
      if (token) headers.Authorization = "Bearer " + token;
    } catch (e) { /* 読めなければ付けない */ }
    return window.fetch("/api" + path, { headers: headers }).then(function (res) {
      if (!res.ok) throw new Error("HTTP " + res.status);
      return res.json();
    });
  }

  function postJson(path) {
    if (deps.apiFetch) {
      return deps.apiFetch(path, { method: "POST" }).then(function (res) {
        if (!res || !res.ok) throw new Error("HTTP " + (res && res.status));
        return res.json();
      });
    }
    var headers = { "Content-Type": "application/json" };
    try {
      var token = window.localStorage ? window.localStorage.getItem("eg_token") : null;
      if (token) headers.Authorization = "Bearer " + token;
    } catch (e) { /* 読めなければ付けない */ }
    return window.fetch("/api" + path, { method: "POST", headers: headers }).then(function (res) {
      if (!res.ok) throw new Error("HTTP " + res.status);
      return res.json();
    });
  }

  function cardPath(cardKey, context) {
    if (isLearner()) {
      // 学習者モードは学習 API だけを読む（凍結版のカード・確定済みの結び付けだけ = MC-O1 / AK-O1）。
      var strategy = isStrategyKey(cardKey);
      var lpath = strategy ? learnerStrategyBase(cardKey) : learnerCardBase(cardKey);
      if (!strategy && context && str(context.document_id) && str(context.step)) {
        lpath += "?document_id=" + encodeURIComponent(context.document_id) + "&step=" + encodeURIComponent(context.step);
      }
      return lpath;
    }
    if (isStrategyKey(cardKey)) return "/admin/attack-patterns/" + encodeURIComponent(cardKey);
    var path = "/admin/method-cards/" + encodeURIComponent(cardKey);
    if (context && str(context.document_id) && str(context.step)) {
      path += "?document_id=" + encodeURIComponent(context.document_id) + "&step=" + encodeURIComponent(context.step);
    }
    return path;
  }

  function open(ref, context, opts) {
    var cardKey = ref && str(ref.card_key);
    if (!cardKey) return;
    var learner = !!(context && context.mode === "learner");
    // 学習者モードはコースが要る（カードの API がコース配下にしか無い）。攻略の型のカードも開ける。
    if (learner && !str(context.course_id)) return;
    state.mode = learner ? "learner" : "admin";
    state.courseId = learner ? str(context.course_id) : "";
    var modal = showModal();
    modal.setAttribute("data-ui-anchor", anchorFor("method-card.modal"));
    var body = modal.querySelector(".mc-body");
    state.fromCatalog = !!(opts && opts.fromCatalog);
    state.ref = ref;
    state.context = !isStrategyKey(cardKey) && context && str(context.document_id) && str(context.step)
      ? { document_id: str(context.document_id), step: str(context.step) } : null;
    var seq = ++state.seq;
    renderFact(body, LOADING_TEXT);
    var dialog = modal.querySelector(".mc-dialog");
    fetchJson(cardPath(cardKey, state.context)).then(function (dto) {
      if (seq !== state.seq || modal.hidden) return;
      if (!dto || dto.available === false) {
        var facts = (dto && dto.facts) || [];
        renderFact(body, str(facts[0]).trim() || LOAD_FAILED_TEXT);
        return;
      }
      if (isStrategyKey(cardKey)) renderStrategyCard(body, dto);
      else renderCard(body, dto);
      if (dialog) dialog.scrollTop = 0;
    }).catch(function () {
      if (seq !== state.seq || modal.hidden) return;
      renderFact(body, LOAD_FAILED_TEXT);
    });
  }

  // モーダルを開く（既に開いていれば中身だけ差し替える）。開く前のフォーカスを覚え、Esc を受ける。
  function showModal() {
    var modal = ensureModal();
    if (modal.hidden) {
      state.returnFocus = document.activeElement || null;
    }
    modal.hidden = false;
    if (!state.keyHandler) {
      state.keyHandler = function (e) {
        if (e.key === "Escape" || e.keyCode === 27) { e.stopPropagation(); close(); }
      };
      document.addEventListener("keydown", state.keyHandler, true);
    }
    var dialog = modal.querySelector(".mc-dialog");
    if (dialog && dialog.focus) dialog.focus();
    return modal;
  }

  // ---- 一望「手法の一覧」（§22.6）: 系統 → 族 → 型 → 名前のある手法。件数は出さない ----------------

  function catalogButton(ref, cls) {
    var b = el("button", "mc-cat-btn " + cls);
    b.type = "button";
    b.setAttribute("data-mc-catalog-key", str(ref.card_key));
    b.setAttribute("data-ui-anchor", "graph-review.method-catalog");
    if (str(ref.mark)) b.appendChild(el("span", "dot", ref.mark));
    b.appendChild(document.createTextNode(str(ref.name)));
    if (ref.available === false) {
      b.disabled = true;
      b.appendChild(el("span", "mc-cat-off", LABELS.catalog_unavailable));
    } else {
      b.addEventListener("click", function () {
        open({ card_key: ref.card_key, level: ref.level, name: ref.name, mark: ref.mark }, null, { fromCatalog: true });
      });
    }
    if (str(ref.status_label) && ref.level === "named") b.appendChild(el("span", "mc-cat-status", ref.status_label));
    return b;
  }

  function catalogNamedList(parent, named) {
    var list = (named || []).filter(function (n) { return n && str(n.card_key); });
    if (!list.length) return;
    var ul = el("ul", "mc-cat-named");
    for (var i = 0; i < list.length; i++) {
      ul.appendChild(el("li")).appendChild(catalogButton(list[i], "is-named"));
    }
    parent.appendChild(ul);
  }

  function renderCatalog(body, data) {
    var root = el("div", "mc-catalog");
    var title = el("h2", "mc-name", LABELS.catalog);
    title.id = "method-card-title";
    root.appendChild(title);
    root.appendChild(viewToggle(LABELS.attack_table_toggle, openAttackTable));
    unclearInsightsHtml(root);
    var groups = (data && data.groups) || [];
    for (var g = 0; g < groups.length; g++) {
      var group = groups[g];
      if (!group) continue;
      var gs = el("section", "mc-cat-group");
      gs.setAttribute("data-mc-catalog-group", str(group.group));
      var head = el("p", "mc-cat-group-title", group.label);
      head.style.color = groupStyle(group.group).color;
      gs.appendChild(head);
      var fams = group.families || [];
      var famList = el("ul", "mc-cat-families");
      for (var f = 0; f < fams.length; f++) {
        var fam = fams[f];
        if (!fam || !fam.card_ref || !str(fam.card_ref.card_key)) continue;
        var fli = el("li", "mc-cat-family");
        fli.appendChild(catalogButton(fam.card_ref, "is-family"));
        var kinds = (fam.kinds || []).filter(function (k) { return k && str(k.card_key); });
        if (kinds.length) {
          var kul = el("ul", "mc-cat-kinds");
          for (var k = 0; k < kinds.length; k++) {
            var kli = el("li", "mc-cat-kind");
            kli.appendChild(catalogButton(kinds[k], "is-kind"));
            catalogNamedList(kli, kinds[k].named);
            kul.appendChild(kli);
          }
          fli.appendChild(kul);
        }
        catalogNamedList(fli, fam.named);
        famList.appendChild(fli);
      }
      gs.appendChild(famList);
      root.appendChild(gs);
    }
    root.setAttribute("data-mc-ready", "1");
    body.innerHTML = "";
    body.appendChild(root);
  }


  // ---- 教員向け: 学習者の「まだ分からない」の集約（method_cards_design.md §9.1・制度指標 method-card-unclear）。
  // 人数はサーバのレンジ文字列だけ（k 未満はサーバが返さない）。項目ゼロ・取得失敗は区画ごと出さない。

  function unclearInsightsHtml(root) {
    var holder = el("section", "mc-cat-group mc-unclear-insights");
    holder.hidden = true;
    holder.setAttribute("data-ui-anchor", "graph-review.method-unclear-insights");
    root.appendChild(holder);
    var seq = state.seq;
    fetchJson("/admin/method-cards/unclear-insights").then(function (data) {
      if (seq !== state.seq) return;
      var items = ((data && data.items) || []).filter(function (it) { return it && str(it.name).trim(); });
      if (!items.length) { if (holder.parentNode) holder.parentNode.removeChild(holder); return; }
      holder.appendChild(el("p", "mc-cat-group-title", LABELS.unclear_insights));
      var note = el("div", "mc-unclear-indicator");
      holder.appendChild(note);
      if (window.AdminIndicators && window.AdminIndicators.mount) {
        try { window.AdminIndicators.mount(note, str(data.indicator_id) || "method-card-unclear"); } catch (e) { /* fail-soft */ }
      }
      var ul = el("ul", "mc-unclear-insight-list");
      for (var i = 0; i < items.length; i++) {
        var it = items[i];
        var li = el("li", "mc-unclear-insight");
        var ref = it.card_ref;
        if (ref && str(ref.card_key)) {
          var b = el("button", "mc-cat-btn");
          b.type = "button";
          b.setAttribute("data-ui-anchor", "graph-review.method-card");
          b.setAttribute("data-mc-card-key", str(ref.card_key));
          if (str(ref.mark)) b.appendChild(el("span", "dot", ref.mark));
          b.appendChild(document.createTextNode(str(it.name)));
          (function (r) {
            b.addEventListener("click", function () {
              open({ card_key: r.card_key, level: r.level, name: r.name, mark: r.mark }, null, { fromCatalog: true });
            });
          })(ref);
          li.appendChild(b);
        } else {
          li.appendChild(el("span", "mc-unclear-insight-name", it.name));
        }
        if (str(it.count_range).trim()) {
          li.appendChild(el("span", "mc-unclear-insight-range", LABELS.unclear_insights_range + str(it.count_range)));
        }
        if (str(it.fact).trim()) li.appendChild(el("p", "mc-fact", it.fact));
        ul.appendChild(li);
      }
      holder.appendChild(ul);
      holder.hidden = false;
    }).catch(function () {
      if (holder.parentNode) holder.parentNode.removeChild(holder);
    });
  }


  // ---- 「攻略の表で見る」（attack_pattern_library_design.md §8 / §10）: 妨げの型ごとの行 + 妨げを限らない攻略の段（名前は DTO）。
  // 2 軸の升にしない。数（枚数・本数）は出さない。行の facts は素通し。

  function viewToggle(label, handler) {
    var b = el("button", "mc-view-toggle", label);
    b.type = "button";
    b.setAttribute("data-ui-anchor", "method-card.attack-table");
    b.addEventListener("click", function () { handler(); });
    return b;
  }

  function attackRowStrategies(parent, list) {
    refList(parent, list, function (r) {
      var item = strategyButton(r, true);
      if (str(r.status_label)) item.appendChild(el("span", "mc-cat-status", r.status_label));
      return item;
    });
  }

  function renderAttackTable(body, data) {
    var root = el("div", "mc-catalog mc-ak-table");
    var title = el("h2", "mc-name", LABELS.attack_table);
    title.id = "method-card-title";
    root.appendChild(title);
    root.appendChild(viewToggle(LABELS.tree_toggle, openCatalog));
    var rows = (data && data.rows) || [];
    for (var i = 0; i < rows.length; i++) {
      var row = rows[i];
      if (!row || !str(row.obstacle_name).trim()) continue;
      var rs = el("section", "mc-ak-row");
      rs.setAttribute("data-mc-obstacle", str(row.obstacle_key));
      rs.appendChild(el("p", "mc-ak-row-title", row.obstacle_name));
      if (str(row.obstacle_tell).trim()) rich(rs.appendChild(el("p", "mc-ak-row-tell")), row.obstacle_tell);
      attackRowStrategies(rs, row.strategies);
      attackRowUsage(rs, row, data && data.candidate_label);
      factLines(rs, row.facts);
      root.appendChild(rs);
    }
    var anyRow = data && data.any_obstacle;
    if (anyRow && str(anyRow.name).trim()) {
      var as = el("section", "mc-ak-row mc-ak-row-any");
      as.appendChild(el("p", "mc-ak-row-title", anyRow.name));
      attackRowStrategies(as, anyRow.strategies);
      root.appendChild(as);
    }
    // 表全体の事実文（開けない論文にも確定した読み取りがある、を含む）は行の後ろ（§19.8 Y3）。
    factLines(root, data && data.facts);
    root.setAttribute("data-mc-ready", "1");
    body.innerHTML = "";
    body.appendChild(root);
  }

  // 題の列挙（件数は出さない）。document_id は属性にだけ持つ（表示しない）。
  // 行に、その論文の読み取りの値（手放したもの・使った手法）があれば添える（カードの値と混ぜない）。
  function paperTitleList(papers) {
    var ul = el("ul", "mc-appears-list");
    for (var k = 0; k < papers.length; k++) {
      var li = el("li", null, papers[k].title);
      li.setAttribute("data-mc-document-id", str(papers[k].document_id));
      var cons = (papers[k].concessions || []).filter(function (c) { return str(c).trim(); });
      if (cons.length) {
        var cp = el("p", "mc-ak-row-tell", LABELS.ak_paper_concession);
        for (var c = 0; c < cons.length; c++) cp.appendChild(el("span", "mc-ak-concession", cons[c]));
        li.appendChild(cp);
      }
      var methods = (papers[k].methods || []).filter(function (m) { return m && str(m.card_key) && str(m.name).trim(); });
      if (methods.length) {
        var mp = el("p", "mc-ak-row-tell", LABELS.ak_paper_methods);
        for (var m = 0; m < methods.length; m++) mp.appendChild(methodButton(methods[m]));
        li.appendChild(mp);
      }
      ul.appendChild(li);
    }
    return ul;
  }

  // 攻略の表の行に、確定した読み取りで使われた攻略の型と論文の題を足す（Phase 2）。
  // カードの側の「主に効く妨げ」の列（row.strategies）とは区別して、別の見出しの下に置く。
  function attackRowUsage(parent, row, candidateLabel) {
    var used = (row.used_strategies || []).filter(function (r) { return r && str(r.card_key) && str(r.name).trim(); });
    if (used.length) {
      parent.appendChild(el("p", "mc-ak-row-used", LABELS.ak_used));
      attackRowStrategies(parent, used);
    }
    var papers = (row.papers || []).filter(function (d) { return d && str(d.title).trim(); });
    if (papers.length) {
      parent.appendChild(el("p", "mc-ak-row-used", LABELS.ak_row_papers));
      parent.appendChild(paperTitleList(papers));
      if (str(row.obstacle_key)) parent.appendChild(compareButton({ obstacle: row.obstacle_key }, LABELS.ak_compare));
    }
    // 候補（未確認）の段（教員の面の DTO だけが持つ）。確定の段と見出しで分ける。
    var candUsed = (row.candidate_strategies || []).filter(function (r) { return r && str(r.card_key) && str(r.name).trim(); });
    var candPapers = (row.candidate_papers || []).filter(function (d) { return d && str(d.title).trim(); });
    if ((candUsed.length || candPapers.length) && str(candidateLabel).trim()) {
      parent.appendChild(el("p", "mc-ak-row-used", candidateLabel));
      if (candUsed.length) attackRowStrategies(parent, candUsed);
      if (candPapers.length) parent.appendChild(paperTitleList(candPapers));
      if (!papers.length && str(row.obstacle_key)) {
        parent.appendChild(compareButton({ obstacle: row.obstacle_key }, LABELS.ak_compare));
      }
    }
  }

  // 「同じ妨げに別の攻略を当てた論文」を開くボタン（カード・攻略の表のどちらからでも同じ部品）。
  function compareButton(query, label) {
    var b = el("button", "mc-ak-link mc-ak-compare-link", label);
    b.type = "button";
    b.setAttribute("data-ui-anchor", "method-card.attack-compare");
    b.addEventListener("click", function () { openAttackCompare(query); });
    return b;
  }

  function renderAttackCompare(body, data) {
    var root = el("div", "mc-catalog mc-ak-compare-view");
    var back = el("button", "mc-back-catalog", LABELS.back_to_attack_table);
    back.type = "button";
    back.setAttribute("data-ui-anchor", "method-card.attack-table");
    back.addEventListener("click", function () { openAttackTable(); });
    root.appendChild(back);
    var title = el("h2", "mc-name", LABELS.ak_compare);
    title.id = "method-card-title";
    root.appendChild(title);
    var about = data && data.about;
    var obstacle = data && data.obstacle;
    if (about && str(about.name).trim()) rich(root.appendChild(el("p", "mc-path")), about.name);
    else if (obstacle && str(obstacle.name).trim()) root.appendChild(el("p", "mc-path", obstacle.name));
    var confirmedGroups = (data && data.groups) || [];
    var candidateGroups = (data && data.candidate_groups) || [];
    if (candidateGroups.length && str(data.confirmed_label).trim() && confirmedGroups.length) {
      root.appendChild(el("p", "mc-ak-row-used", data.confirmed_label));
    }
    renderCompareGroups(root, confirmedGroups);
    // 候補（未確認）の段: 確定の段と分けて下に並べる（見出しは DTO の出所の文）。
    if (candidateGroups.length) {
      root.appendChild(el("p", "mc-ak-row-used", str(data.candidate_label)));
      renderCompareGroups(root, candidateGroups);
    }
    // 事実文（開けない論文にも確定した読み取りがある、を含む）は開ける論文の行の後ろに置く（§19.8 Y3）。
    factLines(root, data && data.facts);
    root.setAttribute("data-mc-ready", "1");
    body.innerHTML = "";
    body.appendChild(root);
  }

  function renderCompareGroups(root, groups) {
    for (var i = 0; i < groups.length; i++) {
      var g = groups[i];
      if (!g) continue;
      var gs = el("section", "mc-ak-row");
      if (g.strategy && str(g.strategy.card_key)) {
        var line = el("p", "mc-ak-row-title");
        line.appendChild(strategyButton(g.strategy, true));
        gs.appendChild(line);
      } else {
        factLines(gs, g.strategy_facts);
      }
      var names = (g.obstacles || []).filter(function (o) { return o && str(o.name).trim(); });
      if (names.length) {
        var chips = el("p", "mc-ak-row-tell");
        for (var j = 0; j < names.length; j++) chips.appendChild(el("span", "mc-ak-concession", names[j].name));
        gs.appendChild(chips);
      }
      var papers = (g.papers || []).filter(function (d) { return d && str(d.title).trim(); });
      if (papers.length) gs.appendChild(paperTitleList(papers));
      root.appendChild(gs);
    }
  }

  // query = {obstacle: key} または {about: entry_id}。閲覧できる教材だけ（可視性はサーバが判定する）。
  function openAttackCompare(query) {
    var q = query || {};
    var param = str(q.about) ? "about=" + encodeURIComponent(str(q.about)) :
      (str(q.obstacle) ? "obstacle=" + encodeURIComponent(str(q.obstacle)) : "");
    if (!param) return;
    state.mode = "admin";
    state.courseId = "";
    var modal = showModal();
    modal.setAttribute("data-ui-anchor", anchorFor("method-card.modal"));
    var body = modal.querySelector(".mc-body");
    state.fromCatalog = true;
    state.catalogView = "attack";
    state.ref = null;
    state.context = null;
    var seq = ++state.seq;
    renderFact(body, LOADING_TEXT);
    var dialog = modal.querySelector(".mc-dialog");
    fetchJson("/admin/attack-patterns/compare?" + param).then(function (data) {
      if (seq !== state.seq || modal.hidden) return;
      renderAttackCompare(body, data);
      if (dialog) dialog.scrollTop = 0;
    }).catch(function () {
      if (seq !== state.seq || modal.hidden) return;
      renderFact(body, LABELS.ak_compare_failed);
    });
  }

  function openAttackTable() {
    state.mode = "admin";
    state.courseId = "";
    var modal = showModal();
    modal.setAttribute("data-ui-anchor", anchorFor("method-card.modal"));
    var body = modal.querySelector(".mc-body");
    state.fromCatalog = true;
    state.catalogView = "attack";
    state.ref = null;
    state.context = null;
    var seq = ++state.seq;
    renderFact(body, LOADING_TEXT);
    var dialog = modal.querySelector(".mc-dialog");
    fetchJson("/admin/attack-patterns").then(function (data) {
      if (seq !== state.seq || modal.hidden) return;
      renderAttackTable(body, data);
      if (dialog) dialog.scrollTop = 0;
    }).catch(function () {
      if (seq !== state.seq || modal.hidden) return;
      renderFact(body, LABELS.attack_table_failed);
    });
  }

  function openCatalog() {
    state.mode = "admin";
    state.courseId = "";
    var modal = showModal();
    modal.setAttribute("data-ui-anchor", anchorFor("method-card.modal"));
    var body = modal.querySelector(".mc-body");
    state.fromCatalog = false;
    state.catalogView = "tree";
    state.ref = null;
    state.context = null;
    var seq = ++state.seq;
    renderFact(body, LOADING_TEXT);
    var dialog = modal.querySelector(".mc-dialog");
    fetchJson("/admin/method-cards").then(function (data) {
      if (seq !== state.seq || modal.hidden) return;
      renderCatalog(body, data);
      if (dialog) dialog.scrollTop = 0;
    }).catch(function () {
      if (seq !== state.seq || modal.hidden) return;
      renderFact(body, LABELS.catalog_failed);
    });
  }

  function close() {
    var modal = document.getElementById(MODAL_ID);
    state.seq += 1;
    state.openKey = "";
    if (state.keyHandler) {
      document.removeEventListener("keydown", state.keyHandler, true);
      state.keyHandler = null;
    }
    if (!modal || modal.hidden) return;
    modal.hidden = true;
    var back = state.returnFocus;
    state.returnFocus = null;
    if (back && back.focus && document.body.contains(back)) {
      try { back.focus(); } catch (e) { /* noop */ }
    }
  }

  window.MethodCard = {
    init: function (options) {
      deps.apiFetch = (options && options.apiFetch) || null;
      deps.focusComposer = (options && options.focusComposer) || null;
    },
    open: open,
    // 画面文脈（SA1 = 参照だけ）: いま開いているカードのキー（開いていなければ ""）。
    currentCardKey: function () {
      var modal = document.getElementById(MODAL_ID);
      return modal && !modal.hidden ? state.openKey : "";
    },
    // 「このカードについて尋ねる」の直後の 1 往復だけのキー（取ると消える）。
    takeAskCardKey: function () {
      var key = state.askKey;
      state.askKey = "";
      return key;
    },
    openCatalog: openCatalog,
    openAttackTable: openAttackTable,
    openAttackCompare: openAttackCompare,
    close: close
  };
})();
