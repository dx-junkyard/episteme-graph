/* Episteme Graph — 管理画面の権能（できること）の出し分け（研究者ロール §9）。
 *
 * 設計書: docs/features/researcher_role_design.md §9。
 *
 * ログイン後に 1 回だけ GET /api/me/capabilities を読み、
 *   - 開けるタブ（admin_tabs）
 *   - 押せない操作要素と理由（denied_anchors: data-ui-anchor → 事実文）
 * を受け取る。**ロール名 → できること の表をここ（JS）に持たない**。サーバの応答を描くだけ。
 * 画面の出し分けは補助で、強制はサーバ（各 API の判定）。取得に失敗したら何も開かない。
 *
 * ES5・window.AdminCapabilities。ポーリングしない。
 */
(function () {
  "use strict";

  var state = {
    loaded: false,
    failed: false,
    role: "",
    roleLabel: "",
    capabilities: [],
    adminTabs: [],
    deniedAnchors: {},
    roleOptions: [],
    observer: null,
  };

  var GATED_ATTR = "data-cap-gated";
  var NOTE_CLASS = "cap-denied-note";

  function load(apiFetch, done) {
    apiFetch("/me/capabilities")
      .then(function (res) {
        if (!res.ok) throw new Error("capabilities unavailable");
        return res.json();
      })
      .then(function (data) {
        data = data || {};
        state.role = String(data.role || "");
        state.roleLabel = String(data.role_label || "");
        state.capabilities = Array.isArray(data.capabilities) ? data.capabilities : [];
        state.adminTabs = Array.isArray(data.admin_tabs) ? data.admin_tabs : [];
        state.deniedAnchors = data.denied_anchors && typeof data.denied_anchors === "object"
          ? data.denied_anchors : {};
        state.roleOptions = Array.isArray(data.role_options) ? data.role_options : [];
        state.loaded = true;
        state.failed = false;
        done(true);
      })
      .catch(function () {
        // 取得できないときは権能なしとして扱う（閉じる）。
        state.loaded = true;
        state.failed = true;
        state.capabilities = [];
        state.adminTabs = [];
        state.deniedAnchors = {};
        done(false);
      });
  }

  function has(capability) {
    return state.capabilities.indexOf(capability) !== -1;
  }

  function canOpenTab(tabName) {
    return state.adminTabs.indexOf(tabName) !== -1;
  }

  function deniedReason(anchorId) {
    var reason = state.deniedAnchors[anchorId];
    return typeof reason === "string" ? reason : "";
  }

  function isControl(el) {
    var tag = (el.tagName || "").toUpperCase();
    return tag === "BUTTON" || tag === "INPUT" || tag === "SELECT" || tag === "TEXTAREA";
  }

  function isVisible(el) {
    return !!(el && el.offsetParent !== null);
  }

  function disableControl(el, reason) {
    el.setAttribute(GATED_ATTR, "1");
    el.disabled = true;
    el.setAttribute("aria-disabled", "true");
    el.setAttribute("title", reason);
  }

  // 理由は見えている要素にだけ、同じ並びに 1 回だけ添える（隠れた操作の分まで並べない）。
  function addNote(anchorEl, reason, inside) {
    var host = inside ? anchorEl : anchorEl.parentNode;
    if (!host || !isVisible(anchorEl)) return;
    var notes = host.querySelectorAll ? host.querySelectorAll("." + NOTE_CLASS) : [];
    for (var i = 0; i < notes.length; i++) {
      if (notes[i].parentNode === host && notes[i].textContent === reason) return;
    }
    var note = document.createElement("span");
    note.className = NOTE_CLASS;
    note.textContent = reason;
    if (inside) host.appendChild(note);
    else host.insertBefore(note, anchorEl.nextSibling);
  }

  // 押せない操作は消さずに無効にし、理由を 1 行添える（その先に教員の操作があることが分かるように）。
  // アンカーが操作そのものならその要素を、区画（操作を包む要素）なら中の操作をまとめて無効にする。
  // 自分のアンカーを持たない操作は data-cap-anchor で「どのアンカーの規則に従うか」を示す。
  function gateElement(el) {
    if (!el || !el.getAttribute || el.getAttribute(GATED_ATTR)) return;
    var anchorId = el.getAttribute("data-cap-anchor") || el.getAttribute("data-ui-anchor") || "";
    var reason = deniedReason(anchorId);
    if (!reason) return;
    if (isControl(el)) {
      disableControl(el, reason);
      addNote(el, reason, false);
      return;
    }
    var controls = el.querySelectorAll("button, input, select, textarea");
    if (!controls.length) return;
    el.setAttribute(GATED_ATTR, "1");
    for (var i = 0; i < controls.length; i++) disableControl(controls[i], reason);
    addNote(el, reason, true);
  }

  function gateTree(root) {
    if (!root || !root.querySelectorAll) return;
    if (root.getAttribute && (root.getAttribute("data-ui-anchor") || root.getAttribute("data-cap-anchor"))) {
      gateElement(root);
    }
    var nodes = root.querySelectorAll("[data-ui-anchor], [data-cap-anchor]");
    for (var i = 0; i < nodes.length; i++) gateElement(nodes[i]);
  }

  // ほかのモジュールが後から描く要素にも同じ規則を当てる（各モジュールに判定を書き足さない）。
  function observe() {
    var hasDenied = false;
    for (var key in state.deniedAnchors) {
      if (Object.prototype.hasOwnProperty.call(state.deniedAnchors, key)) { hasDenied = true; break; }
    }
    if (!hasDenied) return;
    gateTree(document.body);
    if (state.observer || typeof MutationObserver === "undefined") return;
    state.observer = new MutationObserver(function (mutations) {
      for (var i = 0; i < mutations.length; i++) {
        var m = mutations[i];
        if (m.type === "attributes") {
          // 再描画で disabled を外されたら、もう一度無効にする。
          var target = m.target;
          if (target && target.getAttribute && target.getAttribute(GATED_ATTR) && !target.disabled) {
            target.disabled = true;
          }
          continue;
        }
        var added = m.addedNodes || [];
        for (var j = 0; j < added.length; j++) {
          if (added[j].nodeType === 1) gateTree(added[j]);
        }
      }
    });
    state.observer.observe(document.body, {
      childList: true, subtree: true, attributes: true, attributeFilter: ["disabled"],
    });
  }

  window.AdminCapabilities = {
    load: load,
    has: has,
    canOpenTab: canOpenTab,
    deniedReason: deniedReason,
    observe: observe,
    isLoaded: function () { return state.loaded; },
    isFailed: function () { return state.failed; },
    roleLabel: function () { return state.roleLabel; },
    roleOptions: function () { return state.roleOptions; },
  };
})();
