/*
 * 紹介の枠 — 書き手のページ（docs/features/reading_path_design.md §5・§6）。ES5。
 *
 * - 書く欄を出すのは research.work を持つ人だけ（RP1。判定はサーバ — ここは表示の補助）。
 * - 見る所は「見る所を選ぶ」で論文層の章と式を取り寄せ、その中から選ぶ（RP4。自由文の章名を書かせない）。
 *   送るのは章・式の ID だけで、ラベルはサーバが付け直す。
 * - 宛先の「公開」は teach を持つ人にだけ出す（RP2。サーバも 422 で閉じる）。
 * - 消す操作は無い。退役は「退役させる」（RP7）。
 * - プレビューは読み手の描画（window.ReadingPaths.render）を共有する。
 * - 文字は textContent / value で入れる。数（項目の数・読んだ人数）を出さない（RP6）。
 */
(function () {
  "use strict";

  var API = "/api";
  var TOKEN_KEY = "eg_token";
  var MAX_QUESTIONS = 3;
  var st = { caps: [], paths: [], current: null, groups: [], choices: {} };

  function token() {
    try { return window.localStorage.getItem(TOKEN_KEY) || ""; } catch (e) { return ""; }
  }

  function api(path, opts) {
    opts = opts || {};
    var headers = { "Content-Type": "application/json" };
    var t = token();
    if (t) headers.Authorization = "Bearer " + t;
    return fetch(API + path, { method: opts.method || "GET", headers: headers,
      body: opts.body ? JSON.stringify(opts.body) : undefined })
      .then(function (res) {
        return res.json().catch(function () { return {}; }).then(function (data) {
          return { ok: res.ok, status: res.status, data: data };
        });
      })
      .catch(function () { return { ok: false, status: 0, data: {} }; });
  }

  function node(tag, cls, text) {
    var el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  function button(text, onClick) {
    var b = node("button", "", text);
    b.type = "button";
    b.addEventListener("click", onClick);
    return b;
  }

  function root() { return document.getElementById("rpe-root"); }

  function setStatus(text) {
    var s = document.getElementById("rpe-status");
    if (s) s.textContent = text || "";
  }

  function hasCap(cap) { return st.caps.indexOf(cap) >= 0; }

  function emptyPath() {
    return { id: "", title: "", intro: "", visibility: "private", group_id: "", items: [], revision: 0, status: "active" };
  }

  // ---------------------------------------------------------------- 一覧

  function renderShell() {
    var r = root();
    r.textContent = "";
    var status = node("p", "rpe-fact");
    status.id = "rpe-status";
    r.appendChild(status);
    var cols = node("div", "rpe-cols");
    var left = node("div", "");
    left.id = "rpe-left";
    var right = node("div", "");
    right.id = "rpe-right";
    cols.appendChild(left);
    cols.appendChild(right);
    r.appendChild(cols);
  }

  function renderMine() {
    var left = document.getElementById("rpe-left");
    left.textContent = "";
    var sec = node("div", "rpe-section");
    sec.appendChild(node("h3", "", "自分が書いた読む順"));
    sec.appendChild(node("p", "rpe-fact",
      "若手に渡す読む順を書きます。宛先の人には読み取り専用で届き、論文そのものの閲覧権限は広がりません。"));
    var ul = node("ul", "rp-list");
    st.paths.forEach(function (p) {
      var li = node("li", "rp-list-row");
      var b = node("button", "rp-list-btn", p.title || "");
      b.type = "button";
      b.addEventListener("click", function () { editPath(p); });
      li.appendChild(b);
      var meta = p.visibility_label || "";
      if (p.status === "retired") meta += " ／ 退役中";
      li.appendChild(node("span", "rp-list-meta", meta));
      ul.appendChild(li);
    });
    sec.appendChild(ul);
    sec.appendChild(button("新しく作る", function () { editPath(emptyPath()); }));
    left.appendChild(sec);
    var form = node("div", "");
    form.id = "rpe-form";
    left.appendChild(form);
  }

  function loadMine() {
    return api("/admin/reading-paths").then(function (res) {
      st.paths = res.ok && res.data && res.data.paths ? res.data.paths : [];
      renderMine();
    });
  }

  // ---------------------------------------------------------------- 編集

  function editPath(p) {
    if (p.id && !p.items) {
      // 一覧は項目の中身を持たない。1 本ずつ取り寄せる。
      api("/admin/reading-paths/" + encodeURIComponent(p.id)).then(function (res) {
        if (res.ok) editPath(res.data);
        else setStatus("読む順を開けませんでした。");
      });
      return;
    }
    st.current = JSON.parse(JSON.stringify(p));
    if (!st.current.items) st.current.items = [];
    renderForm();
    renderPreview();
  }

  function labeledRow(label, input) {
    var row = node("div", "rpe-row");
    row.appendChild(node("label", "", label));
    row.appendChild(input);
    return row;
  }

  function textInput(value, onChange, maxLen) {
    var input = node("input", "");
    input.type = "text";
    input.value = value || "";
    if (maxLen) input.maxLength = maxLen;
    input.addEventListener("input", function () { onChange(input.value); });
    return input;
  }

  function renderForm() {
    var form = document.getElementById("rpe-form");
    form.textContent = "";
    var p = st.current;
    if (!p) return;
    var sec = node("div", "rpe-section");
    sec.appendChild(node("h3", "", p.id ? "読む順を直す" : "新しい読む順"));
    sec.appendChild(labeledRow("題", textInput(p.title, function (v) { p.title = v; }, 120)));
    var intro = node("textarea", "");
    intro.rows = 3;
    intro.maxLength = 1000;
    intro.value = p.intro || "";
    intro.addEventListener("input", function () { p.intro = intro.value; });
    sec.appendChild(labeledRow("前書き", intro));

    var vis = node("select", "");
    [["private", "非公開（自分のみ）"], ["group", "グループ限定"], ["public", "公開（全体）"]].forEach(function (o) {
      if (o[0] === "public" && !hasCap("teach")) return; // RP2（サーバも閉じる）
      var opt = node("option", "", o[1]);
      opt.value = o[0];
      vis.appendChild(opt);
    });
    vis.value = p.visibility || "private";
    var grp = node("select", "");
    var none = node("option", "", "（グループを選ぶ）");
    none.value = "";
    grp.appendChild(none);
    st.groups.forEach(function (g) {
      var opt = node("option", "", g.name || "");
      opt.value = g.id;
      grp.appendChild(opt);
    });
    grp.value = p.group_id || "";
    grp.disabled = vis.value !== "group";
    vis.addEventListener("change", function () { p.visibility = vis.value; grp.disabled = vis.value !== "group"; });
    grp.addEventListener("change", function () { p.group_id = grp.value; });
    sec.appendChild(labeledRow("宛先", vis));
    sec.appendChild(labeledRow("グループ", grp));
    form.appendChild(sec);

    var items = node("div", "rpe-section");
    items.appendChild(node("h3", "", "読む順"));
    p.items.forEach(function (item, idx) { items.appendChild(renderItemEditor(item, idx)); });
    var add = node("div", "rpe-row");
    add.appendChild(button("段を足す", function () { p.items.push({ kind: "heading", text: "" }); renderForm(); }));
    add.appendChild(renderPaperPicker());
    items.appendChild(add);
    form.appendChild(items);

    var actions = node("div", "rpe-row");
    actions.appendChild(button("保存する", save));
    if (p.id && p.status === "active") actions.appendChild(button("退役させる", function () { transition("retire"); }));
    if (p.id && p.status === "retired") actions.appendChild(button("戻す", function () { transition("restore"); }));
    form.appendChild(actions);
  }

  function moveItem(idx, delta) {
    var items = st.current.items;
    var to = idx + delta;
    if (to < 0 || to >= items.length) return;
    var tmp = items[idx];
    items[idx] = items[to];
    items[to] = tmp;
    renderForm();
  }

  function renderItemEditor(item, idx) {
    var box = node("div", "rpe-item");
    var ctrl = node("div", "rpe-row");
    ctrl.appendChild(button("↑", function () { moveItem(idx, -1); }));
    ctrl.appendChild(button("↓", function () { moveItem(idx, 1); }));
    ctrl.appendChild(button("この項目を外す", function () { st.current.items.splice(idx, 1); renderForm(); }));
    box.appendChild(ctrl);
    if (item.kind === "heading") {
      box.appendChild(labeledRow("段", textInput(item.text, function (v) { item.text = v; }, 120)));
      return box;
    }
    box.appendChild(node("div", "rp-item-head", item.paper_title || item._title || "（論文）"));
    var fact = item.state_fact || item._state_fact;
    if (fact) box.appendChild(node("div", "rpe-fact", fact));
    box.appendChild(labeledRow("なぜ読むか", textInput(item.why, function (v) { item.why = v; }, 300)));
    box.appendChild(renderLookPicker(item));
    if (!item.questions) item.questions = [];
    for (var i = 0; i < MAX_QUESTIONS; i += 1) {
      (function (qi) {
        box.appendChild(labeledRow("問い", textInput(item.questions[qi], function (v) { item.questions[qi] = v; }, 300)));
      })(i);
    }
    box.appendChild(labeledRow("探す方向", textInput(item.direction, function (v) { item.direction = v; }, 120)));
    return box;
  }

  function renderLookPicker(item) {
    var row = node("div", "rpe-row");
    row.appendChild(node("label", "", "見る所"));
    var current = item.look_at && item.look_at.label ? item.look_at.label : "（選ばない）";
    var shown = node("span", "rpe-fact", current);
    row.appendChild(shown);
    row.appendChild(button("見る所を選ぶ", function () {
      var cached = st.choices[item.document_id];
      var go = cached ? Promise.resolve(cached) : api("/admin/reading-paths/documents/" +
        encodeURIComponent(item.document_id) + "/look-choices").then(function (res) {
        var data = res.ok ? res.data : { available: false, sections: [] };
        st.choices[item.document_id] = data;
        return data;
      });
      go.then(function (choices) {
        var sel = node("select", "");
        var off = node("option", "", "（選ばない）");
        off.value = "";
        sel.appendChild(off);
        (choices.sections || []).forEach(function (s) {
          var o = node("option", "", "章: " + s.label);
          o.value = "section|" + s.section_id + "|";
          sel.appendChild(o);
          (s.equations || []).forEach(function (eq) {
            var oe = node("option", "", "　式: " + eq.label + "（" + s.label + "）");
            oe.value = "equation|" + s.section_id + "|" + eq.equation_id;
            sel.appendChild(oe);
          });
        });
        if (!(choices.sections || []).length) {
          row.appendChild(node("span", "rpe-fact", "この論文は、章と式をまだ読み出せません（解析中か、論文の順がありません）。"));
          return;
        }
        sel.addEventListener("change", function () {
          if (!sel.value) { item.look_at = null; shown.textContent = "（選ばない）"; return; }
          var parts = sel.value.split("|");
          item.look_at = parts[0] === "section"
            ? { kind: "section", section_id: parts[1] }
            : { kind: "equation", section_id: parts[1], equation_id: parts[2] };
          shown.textContent = sel.options[sel.selectedIndex].textContent;
        });
        row.appendChild(sel);
      });
    }));
    return row;
  }

  function renderPaperPicker() {
    var wrap = node("span", "");
    var q = node("input", "");
    q.type = "text";
    q.placeholder = "論文の題で探す";
    var results = node("span", "");
    wrap.appendChild(q);
    wrap.appendChild(button("論文を探す", function () {
      api("/admin/reading-paths/documents?q=" + encodeURIComponent(q.value || "")).then(function (res) {
        results.textContent = "";
        var docs = res.ok && res.data ? res.data.documents || [] : [];
        if (!docs.length) { results.appendChild(node("span", "rpe-fact", "閲覧できる論文の中に見つかりません。")); return; }
        var sel = node("select", "");
        docs.forEach(function (d) {
          var o = node("option", "", d.title + (d.state_fact ? "（" + d.state_fact + "）" : ""));
          o.value = d.document_id;
          sel.appendChild(o);
        });
        results.appendChild(sel);
        results.appendChild(button("この論文を足す", function () {
          var d = docs[sel.selectedIndex];
          st.current.items.push({ kind: "paper", document_id: d.document_id, why: "", look_at: null,
            questions: [], direction: "", _title: d.title, _state_fact: d.state_fact || "" });
          renderForm();
        }));
      });
    }));
    wrap.appendChild(results);
    return wrap;
  }

  function payload() {
    var p = st.current;
    return {
      title: p.title || "",
      intro: p.intro || "",
      visibility: p.visibility || "private",
      group_id: p.visibility === "group" ? (p.group_id || null) : null,
      revision: p.revision || 0,
      items: p.items.map(function (item) {
        if (item.kind === "heading") return { kind: "heading", text: item.text || "" };
        return {
          kind: "paper",
          document_id: item.document_id,
          why: item.why || "",
          look_at: item.look_at || null,
          questions: (item.questions || []).filter(function (x) { return x && String(x).trim(); }),
          direction: item.direction || "",
        };
      }),
    };
  }

  function save() {
    var p = st.current;
    var req = p.id
      ? api("/admin/reading-paths/" + encodeURIComponent(p.id), { method: "PUT", body: payload() })
      : api("/admin/reading-paths", { method: "POST", body: payload() });
    req.then(function (res) {
      if (!res.ok) {
        setStatus((res.data && res.data.detail) ? String(res.data.detail) : "保存できませんでした。");
        return;
      }
      setStatus("保存しました。");
      keepTitles(res.data);
      st.current = res.data;
      loadMine().then(function () { renderForm(); renderPreview(); });
    });
  }

  function keepTitles(saved) {
    // 編集中に付けた題の控え（_title）を保存後の項目に戻す（表示だけ・送らない）。
    var titles = {};
    (st.current.items || []).forEach(function (i) { if (i.document_id && i._title) titles[i.document_id] = i._title; });
    (saved.items || []).forEach(function (i) { if (i.document_id && titles[i.document_id]) i._title = titles[i.document_id]; });
  }

  function transition(kind) {
    var p = st.current;
    api("/admin/reading-paths/" + encodeURIComponent(p.id) + "/" + kind, { method: "POST" }).then(function (res) {
      if (!res.ok) { setStatus("状態を変えられませんでした。"); return; }
      keepTitles(res.data);
      st.current = res.data;
      setStatus(kind === "retire" ? "退役させました。宛先の人の一覧から外れます（行は残ります）。" : "戻しました。");
      loadMine().then(function () { renderForm(); renderPreview(); });
    });
  }

  // ---------------------------------------------------------------- プレビュー（読み手と同じ描画）

  function renderPreview() {
    var right = document.getElementById("rpe-right");
    right.textContent = "";
    var sec = node("div", "rpe-section");
    sec.appendChild(node("h3", "", "読み手に見える形"));
    var holder = node("div", "");
    sec.appendChild(holder);
    right.appendChild(sec);
    var p = st.current;
    if (!p || !p.id) {
      holder.appendChild(node("p", "rpe-fact", "保存すると、宛先の人に見える形がここに出ます。"));
      return;
    }
    if (p.status === "retired") {
      holder.appendChild(node("p", "rpe-fact", "退役中のため、宛先の人の一覧には出ていません。"));
      return;
    }
    api("/learning/reading-paths/" + encodeURIComponent(p.id)).then(function (res) {
      window.ReadingPaths.render(holder, res.ok ? res.data : null, {
        onOpenDocument: function () {
          setStatus("論文との議論は、学習画面のサイドバーの「📚 紹介された読む順」から開けます。");
        },
      });
    });
  }

  // ---------------------------------------------------------------- 読み手だけの人

  function renderReaderOnly() {
    var r = root();
    r.textContent = "";
    r.appendChild(node("p", "rpe-fact",
      "読む順を書くのは教員・研究者です。あなたに宛てられた読む順は、学習画面のサイドバーの「📚 紹介された読む順」から開けます。"));
    var a = node("a", "topbar-btn", "学習画面へ");
    a.href = "/";
    r.appendChild(a);
  }

  function init() {
    if (!token()) {
      setStatus("ログインしてください（学習画面からログインできます）。");
      return;
    }
    api("/me/capabilities").then(function (res) {
      st.caps = res.ok && res.data && res.data.capabilities ? res.data.capabilities : [];
      if (!hasCap("research.work")) { renderReaderOnly(); return; }
      renderShell();
      api("/groups").then(function (g) {
        st.groups = g.ok && Array.isArray(g.data) ? g.data : [];
        loadMine();
      });
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
