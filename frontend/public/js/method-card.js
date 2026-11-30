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
 */
(function () {
  "use strict";

  var deps = { apiFetch: null };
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
    close: "閉じる"
  };
  var FALLBACK_COLOR = "#64748b";

  var state = { seq: 0, ref: null, context: null, returnFocus: null, keyHandler: null };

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
    var run = function () { fitMath(root); if (root) root.setAttribute("data-mc-ready", "1"); };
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
    if (sibs.length < 2) return;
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
        who.setAttribute("data-ui-anchor", "graph-review.method-card");
        who.setAttribute("data-mc-card-key", str(sib.card_key));
        (function (ref) {
          who.addEventListener("click", function () { open(ref, state.context); });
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

  function renderCard(body, dto) {
    var color = groupStyle(dto.group).color;
    var card = el("article", "mc-card");
    card.setAttribute("data-card", str(dto.card_key));

    var head = el("div", "mc-head");
    head.appendChild(badge(dto));
    var title = el("div", "mc-title");
    var name = el("h2", "mc-name", dto.name);
    name.id = "method-card-title";
    title.appendChild(name);
    if (str(dto.path_label)) title.appendChild(el("p", "mc-path", dto.path_label));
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
    if (str(dto.loses)) two.appendChild(box("lose", LABELS.loses, dto.loses));
    if (two.childNodes.length) card.appendChild(two);
    var two2 = el("div", "mc-two");
    if (str(dto.use_when)) two2.appendChild(box("ok", LABELS.use_when, dto.use_when));
    if (str(dto.breaks_when)) two2.appendChild(box("ng", LABELS.breaks_when, dto.breaks_when));
    if (two2.childNodes.length) card.appendChild(two2);

    contextHtml(card, dto.context);
    requiresHtml(card, dto.requires);
    factLines(card, dto.facts);

    body.innerHTML = "";
    body.appendChild(card);
    scheduleFit(card);
  }

  function renderFact(body, text) {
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

  function cardPath(cardKey, context) {
    var path = "/admin/method-cards/" + encodeURIComponent(cardKey);
    if (context && str(context.document_id) && str(context.step)) {
      path += "?document_id=" + encodeURIComponent(context.document_id) + "&step=" + encodeURIComponent(context.step);
    }
    return path;
  }

  function open(ref, context) {
    var cardKey = ref && str(ref.card_key);
    if (!cardKey) return;
    var modal = ensureModal();
    var body = modal.querySelector(".mc-body");
    if (modal.hidden) {
      state.returnFocus = document.activeElement || null;
    }
    state.ref = ref;
    state.context = context && str(context.document_id) && str(context.step)
      ? { document_id: str(context.document_id), step: str(context.step) } : null;
    var seq = ++state.seq;
    renderFact(body, LOADING_TEXT);
    modal.hidden = false;
    if (!state.keyHandler) {
      state.keyHandler = function (e) {
        if (e.key === "Escape" || e.keyCode === 27) { e.stopPropagation(); close(); }
      };
      document.addEventListener("keydown", state.keyHandler, true);
    }
    var dialog = modal.querySelector(".mc-dialog");
    if (dialog && dialog.focus) dialog.focus();
    fetchJson(cardPath(cardKey, state.context)).then(function (dto) {
      if (seq !== state.seq || modal.hidden) return;
      if (!dto || dto.available === false) {
        var facts = (dto && dto.facts) || [];
        renderFact(body, str(facts[0]).trim() || LOAD_FAILED_TEXT);
        return;
      }
      renderCard(body, dto);
      if (dialog) dialog.scrollTop = 0;
    }).catch(function () {
      if (seq !== state.seq || modal.hidden) return;
      renderFact(body, LOAD_FAILED_TEXT);
    });
  }

  function close() {
    var modal = document.getElementById(MODAL_ID);
    state.seq += 1;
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
    },
    open: open,
    close: close
  };
})();
