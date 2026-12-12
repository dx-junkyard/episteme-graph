/*
 * 紹介の枠 — 読み手の読み口（docs/features/reading_path_design.md §6）。
 *
 * 学習画面（index.html）のサイドバーの「📚 紹介された読む順」から開くモーダルと、
 * 書き手のページ（reading-paths.html）のプレビューが共有する描画（window.ReadingPaths）。
 *
 * - 自動で開かない・バッジや未読の印を付けない・読んだ印を記録しない（RP5）。
 * - 数を出さない（RP6）。並びは指導者が書いた順だけ。
 * - 題を押すと、その論文との議論（CorpusSea.openDocument = document 直付け discuss）を開く。
 *   問いの「入力欄に入れる」は同じ議論を開いて入力欄に問いを入れるだけ（送信は本人）。
 * - 閲覧できない論文の項目は、サーバが事実文だけを返す（RP3）。ここで補わない。
 * - 文字は textContent で入れる（ES5）。
 */
(function () {
  "use strict";

  var API = "/api";
  var TOKEN_KEY = "eg_token";
  var state = { overlay: null, lastFocus: null, opts: {} };

  function token() {
    try {
      return window.localStorage.getItem(TOKEN_KEY) || "";
    } catch (e) {
      return "";
    }
  }

  function getJson(path) {
    var headers = { "Content-Type": "application/json" };
    var t = token();
    if (t) headers.Authorization = "Bearer " + t;
    return fetch(API + path, { headers: headers }).then(function (res) {
      if (!res.ok) return null;
      return res.json();
    }).catch(function () { return null; });
  }

  function node(tag, cls, text) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function openDiscuss(item, prefill) {
    if (state.opts && typeof state.opts.onOpenDocument === "function") {
      state.opts.onOpenDocument(item, prefill || "");
      return;
    }
    if (window.CorpusSea && window.CorpusSea.openDocument) {
      // 読む順は隠すだけにして、議論を閉じたら同じ枠の同じ位置に戻す（IK-1441。
      // 以前は閉じると後ろの無関係なコースの画面に出て、読む順へ戻る道が無かった）。
      var ov = state.overlay;
      if (ov) ov.hidden = true;
      window.CorpusSea.openDocument(item.document_id, item.paper_title || "", prefill || "", {
        onClose: function () { if (ov && token()) ov.hidden = false; },
      });
    }
  }

  function renderItem(item) {
    if (item.kind === "heading") {
      return node("h4", "rp-heading", item.text || "");
    }
    var li = node("div", "rp-item");
    if (!item.available) {
      li.className += " rp-item-unavailable";
      li.appendChild(node("div", "rp-fact", item.state_fact || ""));
      return li;
    }
    var head = node("div", "rp-item-head");
    if (item.can_open) {
      var btn = node("button", "rp-paper-btn", item.paper_title || "");
      btn.type = "button";
      btn.title = "この論文との議論を開きます";
      btn.addEventListener("click", function () { openDiscuss(item, ""); });
      head.appendChild(btn);
    } else {
      head.appendChild(node("span", "rp-paper-title", item.paper_title || ""));
    }
    li.appendChild(head);
    if (item.state_fact) li.appendChild(node("div", "rp-fact", item.state_fact));
    if (item.why) li.appendChild(node("div", "rp-why", "なぜ読むか: " + item.why));
    if (item.look_at && item.look_at.look_label) {
      var look = item.look_at.look_label;
      if (item.look_at.kind === "equation" && item.look_at.section_label) {
        look = item.look_at.section_label + " の " + look;
      }
      li.appendChild(node("div", "rp-look", "見る所: " + look));
    }
    if (item.questions && item.questions.length) {
      var ql = node("ul", "rp-questions");
      item.questions.forEach(function (q) {
        var qi = node("li", "rp-question");
        qi.appendChild(node("span", "rp-question-text", "問い: " + q));
        if (item.can_open) {
          var qb = node("button", "rp-question-btn", "入力欄に入れる");
          qb.type = "button";
          qb.title = "議論を開き、この問いを入力欄に入れます（送信はご自身で）";
          qb.addEventListener("click", function () { openDiscuss(item, q); });
          qi.appendChild(qb);
        }
        ql.appendChild(qi);
      });
      li.appendChild(ql);
    }
    if (item.direction) li.appendChild(node("div", "rp-direction", "探す方向: " + item.direction));
    return li;
  }

  /** 1 本の読む順を container に描く（書き手のプレビューも使う）。 */
  function render(container, path, opts) {
    state.opts = opts || state.opts || {};
    container.textContent = "";
    if (!path) {
      container.appendChild(node("div", "rp-fact", "この読む順を開けませんでした。"));
      return;
    }
    container.appendChild(node("h3", "rp-title", path.title || ""));
    var meta = [];
    if (path.author_label) meta.push("紹介: " + path.author_label);
    if (path.visibility_label) meta.push("宛先: " + path.visibility_label);
    if (meta.length) container.appendChild(node("div", "rp-meta", meta.join(" ／ ")));
    if (path.intro) container.appendChild(node("p", "rp-intro", path.intro));
    var list = node("div", "rp-items");
    (path.items || []).forEach(function (item) { list.appendChild(renderItem(item)); });
    container.appendChild(list);
  }

  function renderList(body, paths) {
    body.textContent = "";
    if (!paths) {
      body.appendChild(node("div", "rp-fact", "読む順を読み込めませんでした。"));
      return;
    }
    if (!paths.length) {
      body.appendChild(node("div", "rp-fact", "あなたに宛てられた読む順はまだありません。"));
      return;
    }
    var ul = node("ul", "rp-list");
    paths.forEach(function (p) {
      var li = node("li", "rp-list-row");
      var btn = node("button", "rp-list-btn", p.title || "");
      btn.type = "button";
      btn.addEventListener("click", function () { showPath(p.id); });
      li.appendChild(btn);
      var meta = [];
      if (p.author_label) meta.push("紹介: " + p.author_label);
      if (p.visibility_label) meta.push(p.visibility_label);
      if (meta.length) li.appendChild(node("span", "rp-list-meta", meta.join(" ／ ")));
      ul.appendChild(li);
    });
    body.appendChild(ul);
  }

  function showList() {
    var body = state.overlay.querySelector(".rp-body");
    body.textContent = "";
    body.appendChild(node("div", "rp-fact", "読み込み中…"));
    getJson("/learning/reading-paths").then(function (data) {
      renderList(body, data && Array.isArray(data.paths) ? data.paths : null);
    });
  }

  function showPath(id) {
    var body = state.overlay.querySelector(".rp-body");
    body.textContent = "";
    var back = node("button", "rp-back-btn", "← 一覧へ");
    back.type = "button";
    back.addEventListener("click", showList);
    body.appendChild(back);
    var holder = node("div", "rp-path");
    holder.appendChild(node("div", "rp-fact", "読み込み中…"));
    body.appendChild(holder);
    getJson("/learning/reading-paths/" + encodeURIComponent(id)).then(function (path) {
      render(holder, path, {});
    });
  }

  function ensureOverlay() {
    if (state.overlay) return state.overlay;
    var ov = node("div", "rp-overlay");
    ov.hidden = true;
    ov.setAttribute("role", "dialog");
    ov.setAttribute("aria-modal", "true");
    ov.setAttribute("aria-label", "紹介された読む順");
    var box = node("div", "rp-modal");
    var head = node("div", "rp-modal-head");
    head.appendChild(node("span", "rp-modal-title", "📚 紹介された読む順"));
    var x = node("button", "rp-close-btn", "閉じる");
    x.type = "button";
    x.addEventListener("click", close);
    head.appendChild(x);
    box.appendChild(head);
    box.appendChild(node("p", "rp-note",
      "指導者があなたに宛てた読む順です。読んだかどうかは記録されず、指導者にも伝わりません。"));
    box.appendChild(node("div", "rp-body"));
    ov.appendChild(box);
    ov.addEventListener("click", function (ev) { if (ev.target === ov) close(); });
    document.addEventListener("keydown", function (ev) {
      if (ev.key === "Escape" && state.overlay && !state.overlay.hidden) close();
    });
    document.body.appendChild(ov);
    state.overlay = ov;
    return ov;
  }

  /** 利用者が入口を押したときだけ開く（自動で開かない = RP5）。 */
  function open() {
    if (!token()) return;
    state.opts = {};
    ensureOverlay();
    state.lastFocus = document.activeElement;
    state.overlay.hidden = false;
    showList();
  }

  function close() {
    if (!state.overlay || state.overlay.hidden) return;
    state.overlay.hidden = true;
    if (state.lastFocus && typeof state.lastFocus.focus === "function") state.lastFocus.focus();
  }

  window.ReadingPaths = { open: open, close: close, render: render };
})();
