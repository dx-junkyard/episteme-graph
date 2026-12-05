/*
 * ナレッジライブラリの補助（goal_loop r1 是正・IK-1210〜1214）。ES5・window.LibraryTools。
 *
 * - 論文での所在（章の見出し・印字番号）と、グラフレビューを開く入口（IK-1210）
 * - 共通部品 × 論文の一望（IK-1211）
 * - エントリの分野の付け替え（IK-1212）
 * - 候補の確定を 1 回にする確認ダイアログ（名前の確認 + 外したい結び付きだけ外す・IK-1213）
 *
 * 文言の正本はサーバ（facts / location_line / 区分の名前）。ここに訳語表を持たない。
 * 依存は admin.js から init で注入する（apiFetch / escHtml / mathHtml）。
 */
(function () {
  "use strict";

  var deps = { apiFetch: null, escHtml: null, mathHtml: null };

  function esc(v) { return deps.escHtml ? deps.escHtml(v == null ? "" : String(v)) : String(v == null ? "" : v); }
  function math(v) { return deps.mathHtml ? deps.mathHtml(v == null ? "" : String(v)) : esc(v); }

  function readJson(res) {
    return res.json().catch(function () { return {}; }).then(function (data) {
      if (!res.ok) {
        var detail = data && data.detail;
        if (detail && typeof detail === "object") detail = detail.message || "";
        throw new Error(detail || "操作に失敗しました（" + res.status + "）");
      }
      return data;
    });
  }

  // ── グラフレビューを開く（IK-1210） ─────────────────────────────────
  // 公開 API は GraphReview.open(documentId, title) だけ。論文の順・式への焦点合わせの口
  // （openAt）が増えたときはそれを使う（無いうちは「論文の順で開く」を出さない = 正直さ）。
  function canOpenPaperOrder() {
    return !!(window.GraphReview && typeof window.GraphReview.openAt === "function");
  }

  function openGraphReview(documentId, title, mode) {
    if (!window.GraphReview || !documentId) {
      window.alert("グラフレビューを開けません。ページを再読み込みしてください。");
      return;
    }
    if (mode === "paper" && canOpenPaperOrder()) {
      window.GraphReview.openAt(documentId, title || "", { view: "paper" });
      return;
    }
    window.GraphReview.open(documentId, title || "");
  }

  function locationHtml(locationLine, documentId, title) {
    var html = "";
    if (locationLine) {
      html += '<div class="library-location-line" data-library-location>' + math(locationLine) + '</div>';
    }
    if (documentId) {
      html += '<span class="library-location-actions" data-ui-anchor="knowledge-library.part-location-open">' +
        '<button type="button" class="library-open-graph admin-action-btn" data-document-id="' + esc(documentId) + '" data-title="' + esc(title || "") + '" data-mode="graph">グラフレビューで開く</button>' +
        (canOpenPaperOrder()
          ? ' <button type="button" class="library-open-graph admin-action-btn" data-document-id="' + esc(documentId) + '" data-title="' + esc(title || "") + '" data-mode="paper">論文の順で開く</button>'
          : '') +
      '</span>';
    }
    return html;
  }

  function bindOpenButtons(container) {
    if (!container) return;
    var buttons = container.querySelectorAll(".library-open-graph");
    for (var i = 0; i < buttons.length; i++) {
      if (buttons[i].getAttribute("data-bound") === "1") continue;
      buttons[i].setAttribute("data-bound", "1");
      buttons[i].addEventListener("click", function (ev) {
        ev.stopPropagation();
        openGraphReview(this.getAttribute("data-document-id"), this.getAttribute("data-title"), this.getAttribute("data-mode"));
      });
    }
  }

  // 詳細の「結びついた教材の部品」の各行（li[data-link-id]）に所在と入口を足す。
  function decorateBoundParts(container, entryId) {
    if (!container || !entryId || !deps.apiFetch) return;
    deps.apiFetch("/admin/library/entries/" + encodeURIComponent(entryId) + "/locations")
      .then(readJson)
      .then(function (data) {
        var locations = (data && data.locations) || {};
        var rows = container.querySelectorAll("li[data-link-id]");
        for (var i = 0; i < rows.length; i++) {
          var loc = locations[rows[i].getAttribute("data-link-id")];
          if (!loc || rows[i].querySelector("[data-library-location]")) continue;
          var holder = document.createElement("div");
          holder.className = "library-location";
          // IK-1300: 人が結んだ行も式本文を出す（サーバが読み時に解決した equation_latex）。
          holder.innerHTML = (loc.equation_latex ? '<div class="library-location-eq" data-library-equation>' + math("$" + loc.equation_latex + "$") + '</div>' : '') +
            locationHtml(loc.location_line, loc.document_id, loc.document_title);
          rows[i].appendChild(holder);
        }
        bindOpenButtons(container);
      })
      .catch(function () { /* 所在は補助（部品名と論文名は既に出ている） */ });
  }

  // ── 一望（IK-1211） ────────────────────────────────────────────────
  function renderOverview(host, data) {
    var html = "";
    var facts = (data && data.facts) || [];
    facts.forEach(function (f) { html += '<div class="library-overview-fact">' + esc(f) + '</div>'; });
    ((data && data.groups) || []).forEach(function (group) {
      html += '<div class="library-overview-group">' +
        '<div class="library-overview-group-title">' + esc(group.label) + '</div>' +
        '<table class="library-overview-table"><thead><tr>' +
          '<th>共通部品</th><th>種類</th><th>現れる論文（結び付きを確認済み）</th><th>候補の論文</th>' +
        '</tr></thead><tbody>';
      (group.rows || []).forEach(function (row) {
        var candidate = row.review_status !== "confirmed";
        html += '<tr' + (candidate ? ' class="library-overview-candidate"' : '') + '>' +
          '<td><button type="button" class="library-overview-entry" data-entry-id="' + esc(row.id) + '">' + math(row.name) + '</button>' +
            (candidate ? ' <span class="admin-status library-overview-chip">' + esc(row.review_status_label || "候補") + '</span>' : '') +
            (row.domain_label ? '<div class="library-overview-domain">' + esc(row.domain_label) + '</div>' : '') +
          '</td>' +
          '<td>' + esc(row.entry_type_label || "") + '</td>' +
          '<td>' + listHtml(row.confirmed_papers) + (row.no_papers_line ? '<div class="library-overview-none">' + esc(row.no_papers_line) + '</div>' : '') + '</td>' +
          '<td>' + listHtml(row.candidate_papers) + '</td>' +
        '</tr>';
      });
      html += '</tbody></table></div>';
    });
    host.innerHTML = html;
  }

  function listHtml(titles) {
    if (!titles || !titles.length) return "";
    return '<ul class="library-overview-papers">' + titles.map(function (t) { return '<li>' + math(t) + '</li>'; }).join("") + '</ul>';
  }

  function loadOverview(host, options, onSelectEntry) {
    if (!host || !deps.apiFetch) return;
    var params = [];
    if (options && options.includeCandidates) params.push("include_candidates=true");
    if (options && options.domainKey) params.push("domain_key=" + encodeURIComponent(options.domainKey));
    host.innerHTML = '<div class="library-overview-fact">読み込み中...</div>';
    deps.apiFetch("/admin/library/overview" + (params.length ? "?" + params.join("&") : ""))
      .then(readJson)
      .then(function (data) {
        renderOverview(host, data);
        var links = host.querySelectorAll(".library-overview-entry");
        for (var i = 0; i < links.length; i++) {
          links[i].addEventListener("click", function () {
            if (onSelectEntry) onSelectEntry(this.getAttribute("data-entry-id"));
          });
        }
      })
      .catch(function (err) {
        // IK-1218: 失敗を「空」に見せない。
        host.innerHTML = '<div class="library-load-failed">一望を読み込めませんでした（' + esc(err.message || "") + '）。サーバに届かない可能性があります。時間をおいて開き直してください。</div>';
      });
  }

  // ── 分野の付け替え（IK-1212） ─────────────────────────────────────
  function domainEditorHtml(entry) {
    return '<div class="library-domain-editor" data-ui-anchor="knowledge-library.detail-domain">' +
      '<label>分野</label> ' +
      '<select id="lib-detail-domain-select" disabled><option>' + esc(entry.domain_label || entry.domain_key || "") + '</option></select> ' +
      '<button type="button" id="lib-detail-domain-save" class="admin-action-btn" disabled>分野を付け替える</button>' +
      '<div id="lib-detail-domain-facts" class="library-domain-facts" hidden></div>' +
    '</div>';
  }

  function bindDomainEditor(entry, onChanged) {
    var select = document.getElementById("lib-detail-domain-select");
    var btn = document.getElementById("lib-detail-domain-save");
    var factsEl = document.getElementById("lib-detail-domain-facts");
    if (!select || !btn || !deps.apiFetch) return;
    deps.apiFetch("/admin/library/domain-choices")
      .then(readJson)
      .then(function (data) {
        var domains = (data && data.domains) || [];
        select.innerHTML = domains.map(function (d) {
          return '<option value="' + esc(d.domain_key) + '"' + (d.domain_key === entry.domain_key ? " selected" : "") + '>' + esc(d.domain_label || d.domain_key) + '</option>';
        }).join("");
        var retired = entry.status === "retired";
        select.disabled = retired;
        btn.disabled = retired;
        if (retired) btn.title = "retired のエントリは編集できません。復元してから編集してください";
      })
      .catch(function () {
        if (factsEl) { factsEl.textContent = "分野の選択肢を読み込めませんでした。"; factsEl.hidden = false; }
      });
    btn.addEventListener("click", function () {
      if (select.value === entry.domain_key) return;
      var label = select.options[select.selectedIndex] ? select.options[select.selectedIndex].text : select.value;
      var reason = window.prompt("「" + (entry.name || "") + "」の分野を「" + label + "」に付け替えます。理由を書いてください（記録に残ります。空欄でも付け替えます）。", "");
      if (reason === null) return;
      btn.disabled = true;
      deps.apiFetch("/admin/library/entries/" + encodeURIComponent(entry.id) + "/domain", {
        method: "POST",
        body: JSON.stringify({ domain_key: select.value, reason: reason }),
      })
        .then(readJson)
        .then(function (data) {
          if (factsEl) { factsEl.textContent = ((data && data.facts) || []).join(" "); factsEl.hidden = false; }
          if (onChanged) onChanged(data && data.entry);
        })
        .catch(function (err) { window.alert(err.message || "分野を付け替えられませんでした"); })
        .then(function () { btn.disabled = false; });
    });
  }

  // ── 確定を 1 回にする（IK-1213） ──────────────────────────────────
  function closeModal(modal) { if (modal && modal.parentNode) modal.parentNode.removeChild(modal); }

  function openConfirmDialog(card, onDone) {
    var entry = (card && card.entry) || {};
    var links = ((card && card.links) || []).filter(function (l) { return l.status === "candidate" && l.decidable !== false; });
    var titles = (card && card.supporting_titles) || [];
    var provisional = !!entry.name_provisional;
    var modal = document.createElement("div");
    modal.className = "library-confirm-modal";
    modal.setAttribute("data-ui-anchor", "knowledge-library.entry-confirm-dialog");
    var html = '<div class="library-confirm-dialog" role="dialog" aria-modal="true">' +
      '<div class="library-confirm-title">共通部品として確定する</div>' +
      (entry.matched_form_latex ? '<div class="library-confirm-form">一致した形: ' + math("$" + entry.matched_form_latex + "$") + '</div>' : '') +
      '<label class="library-confirm-label" for="library-confirm-name">名前' + (provisional ? '（機械が付けた仮の名前です。何の式・部品かが分かる名前に直してください）' : '') + '</label>' +
      '<input type="text" id="library-confirm-name" class="library-confirm-name" value="' + esc(entry.name || "") + '">' +
      '<div class="library-confirm-question">' +
        (titles.length
          ? 'この部品は次の論文に現れる同じものとして確定されます: ' + titles.map(function (t) { return '『' + math(t) + '』'; }).join(" ") + '。'
          : '') +
        'どれかが「同じもの」ではなく「使っている・満たしている」だけなら、その論文の結び付きのチェックを外してください（外した結び付きは候補のまま残ります）。' +
      '</div>';
    if (links.length) {
      html += '<div class="library-confirm-links">';
      links.forEach(function (link) {
        var title = link.document_title || "";
        html += '<label class="library-confirm-link">' +
          '<input type="checkbox" class="library-confirm-link-check" data-link-id="' + esc(link.link_id) + '" checked> ' +
          '<span class="library-confirm-link-title">' + math(title) + '</span>' +
          (link.location_line ? '<span class="library-confirm-link-loc">' + math(link.location_line) + '</span>' : '') +
          (link.equation_match && link.equation_match.notation ? '<div class="library-confirm-link-eq">' + math("$" + link.equation_match.notation + "$") + '</div>' : '') +
        '</label>';
      });
      html += '</div>';
    }
    html += '<div id="library-confirm-facts" class="library-confirm-facts" hidden></div>' +
      '<div class="library-confirm-actions">' +
        '<button type="button" class="admin-action-btn" id="library-confirm-cancel">やめる</button>' +
        '<button type="button" class="admin-action-btn library-confirm-submit" id="library-confirm-submit">確定する</button>' +
      '</div></div>';
    modal.innerHTML = html;
    document.body.appendChild(modal);
    var nameEl = document.getElementById("library-confirm-name");
    if (nameEl && provisional) { nameEl.focus(); nameEl.select(); }
    document.getElementById("library-confirm-cancel").addEventListener("click", function () { closeModal(modal); });
    modal.addEventListener("click", function (ev) { if (ev.target === modal) closeModal(modal); });
    document.getElementById("library-confirm-submit").addEventListener("click", function () {
      var name = nameEl ? nameEl.value.trim() : "";
      var factsEl = document.getElementById("library-confirm-facts");
      if (!name) {
        factsEl.textContent = "名前を書いてください。"; factsEl.hidden = false; return;
      }
      var checks = modal.querySelectorAll(".library-confirm-link-check");
      var linkIds = [];
      var presented = [];
      for (var i = 0; i < checks.length; i++) {
        presented.push(checks[i].getAttribute("data-link-id"));
        if (checks[i].checked) linkIds.push(checks[i].getAttribute("data-link-id"));
      }
      var submit = this;
      submit.disabled = true;
      deps.apiFetch("/admin/library/entries/" + encodeURIComponent(entry.id) + "/confirm-with-links", {
        method: "POST",
        body: JSON.stringify({ name: name, link_ids: linkIds, presented_link_ids: presented }),
      })
        .then(readJson)
        .then(function (data) {
          closeModal(modal);
          if (onDone) onDone((data && data.facts) || []);
        })
        .catch(function (err) {
          factsEl.textContent = err.message || "確定できませんでした";
          factsEl.hidden = false;
          submit.disabled = false;
        });
    });
  }

  function moduleViewHtml(view) {
    if (!view) return "";
    var html = '<div class="library-module-view" data-identity-module-view>';
    if (view.process_labels && view.process_labels.length) {
      html += '<div>工程: ' + esc(view.process_labels.join(" → ")) + '</div>';
    }
    if (view.label) html += '<div>理論対象: ' + math(view.label) + '</div>';
    if (view.input_equations && view.input_equations.length) {
      html += '<div>受け取る式:</div><ul>' + view.input_equations.map(function (e) { return '<li>' + math("$" + e + "$") + '</li>'; }).join("") + '</ul>';
    }
    if (view.produced_equations && view.produced_equations.length) {
      html += '<div>生む式:</div><ul>' + view.produced_equations.map(function (e) { return '<li>' + math("$" + e + "$") + '</li>'; }).join("") + '</ul>';
    }
    return html + '</div>';
  }

  window.LibraryTools = {
    init: function (options) {
      deps.apiFetch = options.apiFetch;
      deps.escHtml = options.escHtml;
      deps.mathHtml = options.mathHtml || null;
    },
    locationHtml: locationHtml,
    bindOpenButtons: bindOpenButtons,
    decorateBoundParts: decorateBoundParts,
    loadOverview: loadOverview,
    domainEditorHtml: domainEditorHtml,
    bindDomainEditor: bindDomainEditor,
    openConfirmDialog: openConfirmDialog,
    moduleViewHtml: moduleViewHtml,
  };
})();
