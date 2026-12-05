/* ===================================================================
   Episteme Graph — D層（Doubt Layer）管理 UI
   前提の地図（Assumption Atlas）/ 認識的地位台帳 / 疑義 / 反実仮想

   注意: この「前提の地図」は実装済みの「分野の地図（Field Atlas,
   atlas-*.js）」とは**別機能**。命名衝突回避のため本ファイルの
   すべての識別子・CSS クラスは doubt- プレフィックスを使う。

   UX の一線（docs/features/doubt_layer_issues.md §0）:
   - ゾーン名・煽り文句・推奨マークを描かない。軸ラベルは事実記述のみ。
   - 生数値スコアを表示しない（段階ラベルのみ）。
   - 空欄（検証スコープ 0 件）はエラー表示にしない。事実として静かに表示。
   - プル型: タブを開いた人だけが見る。通知・バッジ・ログイン時表示なし。
   - 反実仮想は可逆・非破壊（「元のグラフは変更されません」を明示）。
   =================================================================== */

(function () {
  "use strict";

  var API = "/api";

  function token() {
    return localStorage.getItem("eg_token") || null;
  }

  function apiFetch(path, opts) {
    opts = opts || {};
    var headers = opts.headers || {};
    if (!opts._noJson) headers["Content-Type"] = "application/json";
    var t = token();
    if (t) headers["Authorization"] = "Bearer " + t;
    opts.headers = headers;
    return fetch(API + path, opts);
  }

  function escHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  // IK-0899: 台帳の行キーは (document_id, target_type, target_id)（migration 092）。グラフの
  // ノード id・式の agent ID は論文の中でしか一意でないので、開いている論文を必ず添える。
  // 論文は台帳区画の container の data-doubt-document に持つ（ここ以外でパスを組まない）。
  function ledgerPath(container, targetType, targetId, suffix) {
    var doc = (container && container.getAttribute && container.getAttribute("data-doubt-document")) || "";
    return "/admin/doubt/ledger/" + encodeURIComponent(targetType) + "/" + encodeURIComponent(targetId) +
      (suffix || "") + (doc ? "?document_id=" + encodeURIComponent(doc) : "");
  }

  // ── 語彙ラベル（事実記述のみ。評価語を使わない）─────────────────────
  //    正本はサーバ（core/doubt/schema.py の各 *_LABELS / STATUS_LABELS は
  //    core/label_vocab.py::VERIFICATION_STATUS_LABELS_LEDGER）。この表は
  //    backend/tests/test_doubt_vocab_mirror.py が逐語一致を固定するミラーで、
  //    片側だけを直すとテストが落ちる。
  var STATUS_LABELS = {
    directly_verified: "直接検証の記帳あり",
    indirectly_supported: "間接的な支持あり",
    untested: "未検証",
    refuted: "反証の記帳あり",
    unknown: "検証情報なし",
  };
  var LOAD_LABELS = { low: "低", medium: "中", high: "高", highest: "最高位" };
  var COVERAGE_LABELS = {
    none: "記帳なし", single: "1件", several: "少数", broad: "広い",
  };
  var CHALLENGE_TYPE_LABELS = {
    scope_extrapolation: "検証スコープ外への外挿という疑義",
    untested_in_domain: "この領域では未検証という疑義",
    definitional: "定義の曖昧さという疑義",
    hidden_lemma: "暗黙の補題に依存しているという疑義",
  };
  var CHALLENGE_STATUS_LABELS = {
    open: "未対応", answered: "対応済み", withdrawn: "取り下げ済み",
    led_to_verification: "検証提案へ昇格済み",
  };
  // ── 知識の転用層 P4-5（knowledge_transfer_design.md §8 / X-5・X-6）─────────
  // 疑義の向き（direct = 主張そのものへ / undercut = 主張と根拠のつながりへ）。
  // 正本は backend/core/label_vocab.py::CHALLENGE_MODE_LABELS（逐語ミラー）。
  var CHALLENGE_MODE_LABELS = {
    direct: "主張そのものへ",
    undercut: "主張と根拠のつながりへ",
  };
  // 根拠の線の種別（どの経路で支えられているか）。
  // 正本は backend/core/label_vocab.py::EVIDENCE_LINE_KIND_LABELS（逐語ミラー）。
  var EVIDENCE_LINE_KIND_LABELS = {
    observation: "観測",
    derivation: "導出",
    external_reference: "外部文献",
    consistency: "整合性",
    external_verification: "外部検証",
  };
  // 疑いの様相（doubt_type）の表はこのファイルに持たない。教員画面で使う場面が
  // 無く（参照ゼロ）、学習者画面は API の doubt_type_label をそのまま描くため、
  // 表を置くと分裂の種にしかならない（正本は core/structure_anchor/schema.py）。

  // ── SL層（賭け金の台帳）語彙ラベル。サーバ（core/doubt/schema.py）と同一の表を
  //    フロントに複製する（設計書 §2-10）。逐語で使う。─────────────────────
  var FALSIFICATION_KIND_LABELS = {
    observation_value: "観測値そのもの",
    auxiliary_hypothesis: "較正・装置などの補助仮説",
    not_formulable: "反証条件を定式化できないという記帳",
  };
  var REACHABILITY_LABELS = {
    reachable: "現在の観測で検証可能",
    next_generation: "次世代の装置・観測なら可能",
    by_document: "本文・文献の読み直しで確かめられる",
    unreachable: "現状では困難",
    unassessed: "未評価",
  };
  // 反実仮想「観測を仮に倒す」の Duhem 区別（aspect）。kind と語彙キーは異なるが
  // 教員に見せる日本語は同じ区別を指すため文言を揃える。
  var FALSIFICATION_ASPECT_LABELS = {
    value: "観測値そのもの",
    systematics: "較正・装置などの補助仮説",
  };
  // 支持線の段階（SL-3, 数値は出さない）。
  var SUPPORT_LEVEL_BADGE_LABELS = {
    none: "支持記録なし",
    single: "単一の支持線",
    several: "複数の支持線",
  };

  function reachabilityOptionsHtml(selected) {
    selected = selected || "unassessed";
    return Object.keys(REACHABILITY_LABELS).map(function (key) {
      var sel = (key === selected) ? " selected" : "";
      return '<option value="' + escHtml(key) + '"' + sel + '>' + escHtml(REACHABILITY_LABELS[key]) + '</option>';
    }).join("");
  }

  // ── スタイル注入（このファイルで完結させる）───────────────────────────
  function injectStyles() {
    if (document.getElementById("doubt-atlas-styles")) return;
    var css = "" +
      ".doubt-section{margin-top:12px;padding-top:10px;border-top:1px dashed #cbd5e1}" +
      ".doubt-section b{font-size:12px;color:#475569}" +
      ".doubt-fact{font-size:12px;color:#475569;margin:4px 0}" +
      ".doubt-muted{font-size:12px;color:#94a3b8;margin:4px 0}" +
      ".doubt-scope{border:1px solid #e2e8f0;border-radius:6px;padding:6px 8px;margin:6px 0;font-size:12px}" +
      ".doubt-scope-axis{color:#0f172a}" +
      ".doubt-scope-meta{color:#94a3b8;font-size:11px;margin-top:2px}" +
      ".doubt-candidate{border:1px dashed #c4b5fd;background:#faf5ff;border-radius:6px;padding:6px 8px;margin:6px 0;font-size:12px;opacity:0.9}" +
      ".doubt-chip-btn{font-size:11px;padding:2px 8px;margin-right:6px;margin-top:4px;border:1px solid #cbd5e1;border-radius:10px;background:#fff;cursor:pointer}" +
      ".doubt-chip-btn:hover{background:#f1f5f9}" +
      ".doubt-form{margin-top:6px;padding:8px;border:1px solid #e2e8f0;border-radius:6px;background:#f8fafc}" +
      ".doubt-form input,.doubt-form textarea,.doubt-form select{width:100%;box-sizing:border-box;margin:3px 0;padding:4px 6px;font-size:12px;border:1px solid #cbd5e1;border-radius:4px}" +
      ".doubt-form label{font-size:11px;color:#64748b}" +
      ".doubt-atlas-wrap{display:flex;gap:16px;flex-wrap:wrap}" +
      ".doubt-atlas-plot{flex:1 1 460px;min-width:380px}" +
      ".doubt-atlas-detail{flex:1 1 300px;min-width:280px;border:1px solid #e2e8f0;border-radius:8px;padding:10px;background:#fff;max-height:520px;overflow-y:auto}" +
      ".doubt-list-row{border:1px solid #e2e8f0;border-radius:6px;padding:8px 10px;margin:6px 0;font-size:12.5px;background:#fff;cursor:pointer}" +
      ".doubt-list-row:hover{background:#f8fafc}" +
      ".doubt-badge{display:inline-block;font-size:11px;padding:1px 7px;border-radius:9px;background:#f1f5f9;color:#475569;margin-right:6px}" +
      ".doubt-cf-note{font-size:11.5px;color:#64748b;margin:4px 0}" +
      ".doubt-cf-btn{font-size:12px;padding:3px 10px;border:1px solid #cbd5e1;border-radius:6px;background:#fff;cursor:pointer;margin-right:6px}" +
      ".doubt-cf-btn.on{background:#eef2ff;border-color:#818cf8}" +
      ".doubt-svg-point{cursor:pointer}" +
      ".doubt-card{border:1px solid #e2e8f0;border-radius:8px;padding:10px 12px;margin:8px 0;background:#fff}" +
      ".doubt-card h5{margin:0 0 4px;font-size:13px}";
    var style = document.createElement("style");
    style.id = "doubt-atlas-styles";
    style.textContent = css;
    document.head.appendChild(style);
  }

  /* =================================================================
     D1-4 / D1-5 / D3-1: ノード詳細ペインの「認識的地位」セクション
     ================================================================= */

  // IK-1177: 開いている台帳の区画（Copilot の画面文脈に参照だけを渡す — SA1）。描いた順に持ち、
  // 画面に出ている最後の区画を「開いている台帳」とする（閉じた・描き直された区画は DOM から外れる）。
  var openLedgerSections = [];
  var OPEN_LEDGER_SECTIONS_MAX = 20;

  function rememberOpenLedger(container, targetType, targetId, documentId) {
    openLedgerSections = openLedgerSections.filter(function (e) { return e.el !== container && e.el.isConnected; });
    openLedgerSections.push({ el: container, target_type: String(targetType || ""), target_id: String(targetId || ""),
      document_id: String(documentId || "") });
    if (openLedgerSections.length > OPEN_LEDGER_SECTIONS_MAX) {
      openLedgerSections = openLedgerSections.slice(-OPEN_LEDGER_SECTIONS_MAX);
    }
  }

  function getOpenLedgerTarget() {
    for (var i = openLedgerSections.length - 1; i >= 0; i--) {
      var e = openLedgerSections[i];
      if (!e.el || !e.el.isConnected) continue;
      // 隠れたタブ・閉じたモーダルの中の区画は数えない（表示されていない = 矩形が無い）
      if (!e.el.getClientRects || e.el.getClientRects().length === 0) continue;
      return { target_type: e.target_type, target_id: e.target_id, document_id: e.document_id };
    }
    return null;
  }

  function renderNodeLedgerSection(detailEl, targetType, targetId, documentId) {
    if (!detailEl || !targetId) return;
    injectStyles();
    var container = document.createElement("div");
    container.className = "doubt-section";
    container.setAttribute("data-doubt-target", targetType + ":" + targetId);
    if (documentId) container.setAttribute("data-doubt-document", documentId);
    detailEl.appendChild(container);
    rememberOpenLedger(container, targetType, targetId, documentId);

    apiFetch(ledgerPath(container, targetType, targetId))
      .then(function (res) {
        if (res.status === 404) return null;
        if (!res.ok) throw new Error("ledger fetch failed");
        return res.json();
      })
      .then(function (entry) {
        renderLedgerInto(container, targetType, targetId, entry);
      })
      .catch(function () {
        // fail-closed: worker/API 失敗時は候補セクションを出さず、既存表示を壊さない
        if (container.parentNode) container.parentNode.removeChild(container);
      });
  }

  // ── SL-1: 「覆る条件」区画（確定済み条件・候補カード・手動記帳フォーム）─────
  // entry が無い（台帳行がまだ無い）場合も呼べる（entry=null のとき候補・確定済みは
  // 空扱い。記帳フォーム自体は台帳行の有無に関わらず操作できる — スコープ記帳と同型）。
  function falsificationSectionHtml(entry) {
    var conditions = (entry && entry.falsification_conditions) || [];
    var candidates = (entry && entry.falsification_candidates) || [];
    var html = '<div class="doubt-section"><b>覆る条件</b>';
    if (conditions.length) {
      conditions.forEach(function (c) {
        html += '<div class="doubt-scope"><span class="doubt-scope-axis">' + escHtml(c.statement) + '</span>';
        html += '<div class="doubt-scope-meta">区分: ' +
          escHtml(FALSIFICATION_KIND_LABELS[c.kind] || c.kind) + ' / 到達可能性: ' +
          escHtml(REACHABILITY_LABELS[c.reachability] || REACHABILITY_LABELS.unassessed) + '</div>';
        if (c.evidence_quote) {
          html += '<div class="doubt-scope-meta">根拠: 「' + escHtml(c.evidence_quote) + '」</div>';
        }
        html += '<div class="doubt-scope-meta">出所: 教員の記帳' +
          (c.reason ? ' — ' + escHtml(c.reason) : '') + '</div></div>';
      });
    } else {
      html += '<p class="doubt-muted">覆る条件はまだ記帳されていません。</p>';
    }
    candidates.forEach(function (c) {
      html += '<div class="doubt-candidate" data-doubt-falsification-candidate="' + escHtml(c.candidate_id) + '">' +
        '候補: ' + escHtml(c.statement) +
        '<div class="doubt-scope-meta">区分: ' + escHtml(FALSIFICATION_KIND_LABELS[c.kind] || c.kind) + '</div>';
      if (c.evidence_quote) html += '<div class="doubt-scope-meta">「' + escHtml(c.evidence_quote) + '」</div>';
      if (c.reason) html += '<div class="doubt-scope-meta">' + escHtml(c.reason) + '</div>';
      html += '<label>到達可能性（確認時に選択）</label>' +
        '<select data-doubt-falsification-reachability="' + escHtml(c.candidate_id) + '">' +
        reachabilityOptionsHtml() + '</select>';
      html += '<div>' +
        '<button type="button" class="doubt-chip-btn" data-doubt-falsification-confirm="' + escHtml(c.candidate_id) +
        '" data-ui-anchor="doubt-atlas.falsification-candidate-decide">確認して記帳</button>' +
        '<button type="button" class="doubt-chip-btn" data-doubt-falsification-dismiss="' + escHtml(c.candidate_id) +
        '" data-ui-anchor="doubt-atlas.falsification-candidate-decide">見送る</button>' +
        '</div></div>';
    });
    html += '<button type="button" class="doubt-chip-btn" data-doubt-falsification-form="1" ' +
      'data-ui-anchor="doubt-atlas.falsification-record">覆る条件を記帳する</button>';
    html += '<div data-doubt-falsification-form-slot="1"></div>';
    html += '<button type="button" class="doubt-chip-btn" data-doubt-falsification-refresh="1" ' +
      'data-ui-anchor="doubt-atlas.falsification-refresh">AIに候補を出してもらう</button>';
    // IK-0969: この操作の範囲（台帳の 1 対象ではなくコースの教材全体）を言う（文言はサーバ）。
    if (entry && entry.falsification_refresh_note) {
      html += '<p class="doubt-muted" data-doubt-falsification-refresh-scope="1">' +
        escHtml(entry.falsification_refresh_note) + '</p>';
    }
    html += '<span class="doubt-muted" data-doubt-falsification-refresh-msg=""></span>';
    html += '</div>';
    return html;
  }

  // ── SL-3: 独立支持経路の事実文（数値は出さない・導出失敗はキーなしで非表示）───
  function supportLinesFactHtml(entry) {
    var sl = entry && entry.support_lines;
    if (!sl || !sl.fact_line) return "";
    var html = '<div class="doubt-section"><b>支持線</b><p class="doubt-fact">' + escHtml(sl.fact_line) + '</p>';
    if (sl.level === "single" && (sl.cut_members || []).length) {
      var cutLabels = sl.cut_members.map(function (m) { return m.label || m.node_id; }).join("、");
      html += '<p class="doubt-fact">同時に崩れると支持が途切れる箇所: ' + escHtml(cutLabels) + '</p>';
    }
    if ((sl.observation_roots || []).length) {
      var rootLabels = sl.observation_roots.map(function (r) { return r.label || r.claim_id; }).join("、");
      html += '<p class="doubt-muted">観測からの支持根: ' + escHtml(rootLabels) + '</p>';
    }
    html += '</div>';
    return html;
  }

  // IK-0900: 記帳できない教員には記帳ボタンを無効にする（理由の事実文はサーバの can_edit_note）。
  function disableLedgerWrites(container) {
    var sel = "[data-doubt-scope-form],[data-doubt-vstatus-form],[data-doubt-candidate-confirm]," +
      "[data-doubt-candidate-dismiss],[data-doubt-falsification-form],[data-doubt-falsification-confirm]," +
      "[data-doubt-falsification-dismiss],[data-doubt-evidence-line-form]," +
      // IK-0969: 覆る条件の AI 候補の予約も記帳の一種（確定できない候補を作らせない）。
      "[data-doubt-falsification-refresh],[data-doubt-proposal-status]";
    Array.prototype.forEach.call(container.querySelectorAll(sel), function (btn) { btn.disabled = true; });
  }

  // IK-0904: 式・部品の台帳では疑義を残せないので、支える主張を並べて主張の台帳へ辿らせる。
  function bindSupportingClaims(container) {
    Array.prototype.forEach.call(
      container.querySelectorAll("[data-doubt-open-claim-ledger]"),
      function (btn) {
        btn.addEventListener("click", function () {
          var claimId = btn.getAttribute("data-doubt-open-claim-ledger");
          var slot = container.querySelector('[data-doubt-claim-ledger-slot="' + claimId + '"]');
          if (!slot) return;
          if (slot.firstChild) { slot.innerHTML = ""; return; }
          renderNodeLedgerSection(slot, "claim", claimId,
            container.getAttribute("data-doubt-document") || "");
        });
      }
    );
  }

  // IK-1002: 欄名はサーバの field_labels（正本 core/label_vocab.py::LEDGER_FIELD_LABELS）。
  // 取れないときだけ従来の語に戻す（日本語の表をここに持たない）。
  function fieldLabel(source, key, fallback) {
    var labels = (source && source.field_labels) || {};
    return labels[key] || fallback;
  }

  // IK-1003: 支える主張の 1 行（疑義・検証提案の印はサーバの段階語 challenge_state_label）。
  function supportingClaimRowHtml(c) {
    return '<div class="doubt-scope" data-doubt-supporting-claim="' + escHtml(c.claim_id) + '">' + escHtml(c.label || "") +
      (c.challenge_state_label
        ? ' <span class="doubt-badge" data-doubt-claim-challenge-state="' + escHtml(c.challenge_state || "") + '">' +
          escHtml(c.challenge_state_label) + '</span>'
        : '') +
      '<div><button type="button" class="doubt-chip-btn" data-doubt-open-claim-ledger="' + escHtml(c.claim_id) +
      '" data-ui-anchor="doubt-atlas.record-challenge">この主張の台帳を開く</button></div>' +
      '<div data-doubt-claim-ledger-slot="' + escHtml(c.claim_id) + '"></div></div>';
  }

  function supportingClaimsHtml(entry) {
    var html = '<p class="doubt-muted" data-doubt-challenge-note="1">' + escHtml(entry.challenge_note) + '</p>';
    if (entry.supporting_challenge_note) {
      html += '<p class="doubt-fact" data-doubt-supporting-challenge-note="1">' + escHtml(entry.supporting_challenge_note) + '</p>';
    }
    (entry.supporting_claims || []).forEach(function (c) { html += supportingClaimRowHtml(c); });
    return html;
  }

  // IK-0998: 取り下げた疑義（サーバは保持し challenges[] に返す）を折りたたみで読み取りのみ描く。
  // 再開の操作は作らない。件数は出さない。
  function withdrawnChallengesHtml(entry, withdrawn) {
    if (!withdrawn.length) return "";
    var html = '<details class="doubt-withdrawn" data-doubt-withdrawn-challenges="1" data-ui-anchor="doubt-atlas.withdrawn-challenges">' +
      '<summary>' + escHtml(entry.withdrawn_challenges_heading || "取り下げ済みの疑義") + '</summary>';
    withdrawn.forEach(function (c) {
      html += '<div class="doubt-scope" data-doubt-withdrawn-item="' + escHtml(c.id) + '">' +
        escHtml(CHALLENGE_TYPE_LABELS[c.challenge_type] || c.challenge_type) +
        '<div class="doubt-scope-meta">向き: ' +
        escHtml(c.challenge_mode_label || CHALLENGE_MODE_LABELS[c.challenge_mode] || CHALLENGE_MODE_LABELS.direct) + '</div>' +
        '<div class="doubt-scope-meta">' + escHtml(c.challenger_name || "") +
        (c.reason ? ' — ' + escHtml(c.reason) : '') + '</div>' +
        '<div class="doubt-scope-meta">状態: ' +
        escHtml(c.status_label || CHALLENGE_STATUS_LABELS[c.status] || c.status) + '</div>' +
        // IK-1060: 誰が・いつ（記帳と取り下げの日時・取り下げた人）。文はサーバの正本を素通し。
        (c.record_line
          ? '<div class="doubt-scope-meta" data-doubt-withdrawn-record-line="1">' + escHtml(c.record_line) + '</div>'
          : '') +
        proposalCardsHtml(c.proposals || [], true) +
        '</div>';
    });
    return html + '</details>';
  }

  // IK-0931: 行の無い台帳（exists:false）に出す疑義の入口（行のある台帳の「疑義」区画と同じ規則）。
  function challengeEntryHtml(entry, targetType) {
    var html = '<div class="doubt-section"><b>疑義</b>';
    if (targetType === "assumption" || targetType === "claim") {
      html += '<p class="doubt-muted">疑義はありません。</p>';
      html += '<button type="button" class="doubt-chip-btn" data-doubt-challenge-form="1" data-ui-anchor="doubt-atlas.record-challenge">疑義を残す</button>';
      html += '<div data-doubt-challenge-slot="1"></div>';
    } else if (entry.challenge_note) {
      html += supportingClaimsHtml(entry);
    }
    return html + '</div>';
  }

  function renderLedgerInto(container, targetType, targetId, entry, note) {
    var html = "<b>認識的地位</b>";
    // IK-0901: 対象の名前（式の印字番号・段の日本語名。読めなければ「名前を引けない対象」）。
    if (entry && entry.target_label) {
      // IK-0934: 見出しは「論文の題名 › 対象の名前」（同じ番号の対象を論文で見分ける）。
      var heading = entry.document_title
        ? escHtml(entry.document_title) + ' › ' + escHtml(entry.target_label)
        : escHtml(entry.target_label);
      html += '<p class="doubt-fact" data-doubt-target-heading="1">対象: ' + heading + '</p>';
    }
    // IK-0905: 直前の記帳の結果（記帳しました / すでにこの状態です / 重複）。
    if (note) html += '<p class="doubt-fact" data-doubt-last-note="1">' + escHtml(note) + '</p>';
    // IK-0899: 論文ごとに分かれる前の共有キーで残った記帳（どの論文のものか確かめさせる）。
    if (entry && entry.attribution_note) {
      html += '<p class="doubt-fact" data-doubt-attribution-note="1">' + escHtml(entry.attribution_note) + '</p>';
    }
    // IK-0900: 記帳できない教員への事実文（ボタンは下で無効にする）。
    if (entry && entry.can_edit === false && entry.can_edit_note) {
      html += '<p class="doubt-muted" data-doubt-read-only-note="1">' + escHtml(entry.can_edit_note) + '</p>';
    }
    if (!entry || entry.exists === false) {
      // 台帳行なし = 記帳がまだ無いという事実（エラーではない）。IK-0931: サーバは行が無くても
      // 200（exists:false）で名前・疑義の入口・can_edit を返す（文言はサーバの not_recorded_note）。
      html += '<p class="doubt-muted" data-doubt-not-recorded="1">' +
        escHtml((entry && entry.not_recorded_note) || "検証スコープの記帳なし") + '</p>';
      html += '<button type="button" class="doubt-chip-btn" data-doubt-scope-form="1" data-ui-anchor="doubt-atlas.record-scope">スコープを記帳</button>';
      html += '<div data-doubt-form-slot="1"></div>';
      // T1(G2-D): 検証状態の記帳導線（台帳行が無くても記帳操作自体は可能）
      html += '<button type="button" class="doubt-chip-btn" data-doubt-vstatus-form="1" data-ui-anchor="doubt-atlas.record-verification-status">検証状態を記帳する</button>';
      html += '<div data-doubt-vstatus-slot="1"></div>';
      // SL-1: 台帳行が無くても「覆る条件」の記帳自体は可能（スコープ記帳と同型）。
      html += falsificationSectionHtml(entry ? { falsification_refresh_note: entry.falsification_refresh_note } : null);
      // P4-5: 根拠の線も台帳行の有無に関わらず記帳できる（サーバが行を用意する）。
      html += evidenceLinesSectionHtml(null);
      // IK-0931: 行が無くても疑義の入口（前提・主張は疑義を残す / 式・部品は支える主張へ）を出す。
      if (entry) html += challengeEntryHtml(entry, targetType);
      container.innerHTML = html;
      bindScopeForm(container, targetType, targetId);
      bindVerificationStatusForm(container, targetType, targetId, 0);
      bindFalsificationSection(container, targetType, targetId);
      bindEvidenceLineForm(container, targetType, targetId);
      if (entry) {
        bindChallengeForm(container, targetType, targetId);
        bindSupportingClaims(container);
        if (entry.can_edit === false) disableLedgerWrites(container);
      }
      return;
    }

    // IK-1002: 欄の出所の違いを 1 行（サーバの事実文）。状態が未記帳でスコープだけあるときは関係を言う。
    if (entry.field_sources_note) {
      html += '<p class="doubt-muted" data-doubt-field-sources-note="1">' + escHtml(entry.field_sources_note) + '</p>';
    }
    if (entry.verification_status_note) {
      html += '<p class="doubt-fact" data-doubt-status-note="1">' +
        escHtml(fieldLabel(entry, "verification", "検証状態")) + ': ' + escHtml(entry.verification_status_note) + '</p>';
    } else {
      html += '<p class="doubt-fact">' + escHtml(fieldLabel(entry, "verification", "検証状態")) + ': ' +
        escHtml(STATUS_LABELS[entry.verification_status] || entry.verification_status) + '</p>';
    }

    var scopes = entry.verification_scopes || [];
    if (scopes.length) {
      scopes.forEach(function (s) {
        var axes = [s.condition, s.domain, s.precision, s.system]
          .filter(function (v) { return v; }).join(" / ");
        html += '<div class="doubt-scope"><span class="doubt-scope-axis">' + escHtml(axes) + '</span>';
        if (s.evidence_quote) {
          html += '<div class="doubt-scope-meta">根拠: 「' + escHtml(s.evidence_quote) + '」</div>';
        }
        if ((s.evidence_ids || []).length) {
          html += '<div class="doubt-scope-meta">evidence: ' + escHtml(s.evidence_ids.join(", ")) + '</div>';
        }
        // IK-0905: 記帳者は名前で（サーバの recorded_by_label。UUID を出さない）。
        html += '<div class="doubt-scope-meta">記帳者: ' + escHtml(s.recorded_by_label || "-") +
          (s.reason ? ' — ' + escHtml(s.reason) : '') + '</div></div>';
      });
    } else {
      html += '<p class="doubt-muted">検証スコープの記帳なし</p>';
    }

    // 合意の 2 軸は検証とは**別々の行**で表示（混同不可能に, D1-4）
    if (entry.consensus_explicit_label) {
      html += '<p class="doubt-fact">明示的合意: ' + escHtml(entry.consensus_explicit_label) + '</p>';
    } else {
      html += '<p class="doubt-muted">明示的合意: 承認記録なし</p>';
    }
    html += '<p class="doubt-fact">' + escHtml(fieldLabel(entry, "behavioral", "行動上の合意")) + ': ' +
      escHtml(String(entry.consensus_behavioral_dependents || 0)) + ' 箇所が依存</p>';
    if (entry.load_level) {
      html += '<p class="doubt-fact">' + escHtml(fieldLabel(entry, "load", "依存の広がり（段階）")) + ': ' +
        escHtml(LOAD_LABELS[entry.load_level] || entry.load_level) + '</p>';
    }
    // IK-1058: 手で記帳した前提は依存の広がりを計算できない（サーバの事実文を素通し）。
    else if (entry.load_note) {
      html += '<p class="doubt-muted" data-doubt-load-note="1">' + escHtml(entry.load_note) + '</p>';
    }

    // D1-5: 学習者の問い（k≥3 のときのみ・件数は出さない）
    if (entry.naive_signal && entry.naive_signal.present) {
      html += '<p class="doubt-fact">学習者の問い: 複数の学習者がここで問いを立てています</p>';
    }

    // D1-4: LLM スコープ候補（薄色チップ・タップ 1 回で確定 / 却下）
    var candidates = entry.scope_candidates || [];
    candidates.forEach(function (c) {
      var axes = [c.condition, c.domain, c.precision, c.system]
        .filter(function (v) { return v; }).join(" / ");
      html += '<div class="doubt-candidate">候補: ' + escHtml(axes || "(軸未設定)");
      if (c.evidence_quote) html += '<div class="doubt-scope-meta">「' + escHtml(c.evidence_quote) + '」</div>';
      if (c.reason) html += '<div class="doubt-scope-meta">' + escHtml(c.reason) + '</div>';
      html += '<div>' +
        '<button type="button" class="doubt-chip-btn" data-doubt-candidate-confirm="' + escHtml(c.candidate_id) + '" data-ui-anchor="doubt-atlas.record-scope">確定</button>' +
        '<button type="button" class="doubt-chip-btn" data-doubt-candidate-dismiss="' + escHtml(c.candidate_id) + '" data-ui-anchor="doubt-atlas.record-scope">却下</button>' +
        '</div></div>';
    });

    html += '<button type="button" class="doubt-chip-btn" data-doubt-scope-form="1" data-ui-anchor="doubt-atlas.record-scope">スコープを記帳</button>';
    html += '<div data-doubt-form-slot="1"></div>';

    // T1(G2-D): 検証状態の記帳（「確定は人間」の実行手段）。directly_verified への
    // 昇格はスコープ1件以上が前提（サーバも422で弾くが、UI側でも選択肢を無効化する）。
    html += '<button type="button" class="doubt-chip-btn" data-doubt-vstatus-form="1" data-ui-anchor="doubt-atlas.record-verification-status">検証状態を記帳する</button>';
    html += '<div data-doubt-vstatus-slot="1"></div>';

    // D3-1: 疑義（併記。主語は常に型 — 人格対立の文面にしない）
    html += '<div class="doubt-section"><b>疑義</b>';
    var challenges = entry.challenges || [];
    var openChallenges = challenges.filter(function (c) { return c.status !== "withdrawn"; });
    if (openChallenges.length) {
      openChallenges.forEach(function (c) {
        html += '<div class="doubt-scope" data-doubt-challenge-item="' + escHtml(c.id) + '">' +
          escHtml(CHALLENGE_TYPE_LABELS[c.challenge_type] || c.challenge_type) +
          // P4-5: 疑義の向き（direct / undercut）を型と並べて出す。サーバが
          // challenge_mode_label を返す場合はそれを優先し、無ければミラー表で引く。
          '<div class="doubt-scope-meta">向き: ' +
          escHtml(c.challenge_mode_label || CHALLENGE_MODE_LABELS[c.challenge_mode] ||
            CHALLENGE_MODE_LABELS.direct) + '</div>' +
          '<div class="doubt-scope-meta">' + escHtml(c.challenger_name || "") +
          (c.reason ? ' — ' + escHtml(c.reason) : '') + '</div>' +
          '<div class="doubt-scope-meta">状態: ' +
          escHtml(c.status_label || CHALLENGE_STATUS_LABELS[c.status] || c.status) + '</div>';
        // IK-0968: この疑義から昇格した検証提案は、台帳 GET が返す分を常設する（作成応答に依存しない）。
        html += proposalCardsHtml(c.proposals || []);
        if (c.id && (c.status === "open" || c.status === "answered")) {
          // T2: 自分の疑義への取り下げ・検証提案への昇格（取り下げは本人のみ・API 403 で保護）
          html += '<div>' +
            '<button type="button" class="doubt-chip-btn" data-doubt-challenge-withdraw="' + escHtml(c.id) + '" data-ui-anchor="doubt-atlas.manage-challenge">取り下げ</button>' +
            '<button type="button" class="doubt-chip-btn" data-doubt-challenge-proposal="' + escHtml(c.id) + '" data-ui-anchor="doubt-atlas.manage-challenge">検証提案にする</button>' +
            '</div>';
          html += '<div data-doubt-proposal-slot="' + escHtml(c.id) + '"></div>';
          html += '<span class="doubt-muted" data-doubt-challenge-action-msg="' + escHtml(c.id) + '"></span>';
        }
        html += '</div>';
      });
    } else {
      html += '<p class="doubt-muted">疑義はありません。</p>';
    }
    if (targetType === "assumption" || targetType === "claim") {
      html += '<button type="button" class="doubt-chip-btn" data-doubt-challenge-form="1" data-ui-anchor="doubt-atlas.record-challenge">疑義を残す</button>';
      html += '<div data-doubt-challenge-slot="1"></div>';
    } else if (entry.challenge_note) {
      // IK-0904: 疑義の入口が無い理由と、支える主張の台帳へ辿る道（文言はサーバ）。
      // IK-1003: 支える主張の行に疑義・提案の印、ノードへは事実文 1 行で集約。
      html += supportingClaimsHtml(entry);
    }
    // IK-0998: 取り下げ済みの疑義（読み取りのみ・畳む・消さない）。
    html += withdrawnChallengesHtml(entry, challenges.filter(function (c) { return c.status === "withdrawn"; }));
    html += '</div>';

    // SL-1: 覆る条件（反証条件レジストリ）。SL-3: 支持線の事実文（optional キー）。
    html += falsificationSectionHtml(entry);
    html += supportLinesFactHtml(entry);
    // P4-5: 根拠の線（どの経路で支えられているか）。人間の記帳専用。
    html += evidenceLinesSectionHtml(entry);

    container.innerHTML = html;
    bindScopeForm(container, targetType, targetId);
    bindCandidateButtons(container, targetType, targetId);
    bindVerificationStatusForm(container, targetType, targetId, scopes.length);
    bindChallengeForm(container, targetType, targetId);
    bindChallengeActions(container, targetType, targetId);
    bindProposalStatusButtons(container, targetType, targetId);
    bindFalsificationSection(container, targetType, targetId);
    bindEvidenceLineForm(container, targetType, targetId);
    bindSupportingClaims(container);
    if (entry.can_edit === false) disableLedgerWrites(container);
  }

  // ── P4-5: 根拠の線（knowledge_transfer_design.md §8 / X-5）─────────────────
  // verification_scopes（どこで確かめられたか）・falsification_conditions（何が起これば
  // 覆るか）に続く第3の軸。**人間の記帳専用**なので、AI 候補の区画を作らない。
  // 記帳ゼロは事実文 1 行で言う（空欄は発見であって欠陥ではない — 警告色にしない）。
  function evidenceLineIdsFact(line) {
    var parts = [];
    var groups = [
      ["根拠", line.evidence_ids],
      ["主張", line.claim_ids],
      ["式", line.equation_ids],
    ];
    for (var i = 0; i < groups.length; i++) {
      var ids = groups[i][1] || [];
      if (ids.length) parts.push(groups[i][0] + ": " + ids.join(", "));
    }
    return parts.join(" / ");
  }

  // 外部検証（external_verification）の線の参照: 「道具 · 実行の参照」（リンクがあれば
  // 実行の参照を別タブのリンクに）+ 条件 + 結果の要約。外部文献（引用）と見分けられるよう
  // 種別の札とは別にこの行を出す（sim-sandbox 第 2 周・2026-11-06）。
  function externalVerificationHtml(ref) {
    ref = ref || {};
    var runRef = escHtml(ref.run_ref || "");
    var url = ref.url || "";
    if (url && /^https?:\/\//.test(url)) {
      runRef = '<a href="' + escHtml(url) + '" target="_blank" rel="noopener">' + runRef + '</a>';
    }
    var html = '<div class="doubt-scope-meta">' + escHtml(ref.tool || "") + ' · ' + runRef +
      (ref.executed_at ? ' <span class="doubt-muted">（実行: ' + escHtml(ref.executed_at) + '）</span>' : '') +
      '</div>';
    if (ref.conditions) html += '<div class="doubt-scope-meta">条件: ' + escHtml(ref.conditions) + '</div>';
    if (ref.result_summary) html += '<div class="doubt-scope-meta">結果: ' + escHtml(ref.result_summary) + '</div>';
    return html;
  }

  function evidenceLinesSectionHtml(entry) {
    var lines = (entry && entry.evidence_lines) || [];
    var html = '<div class="doubt-section" data-ui-anchor="doubt-atlas.evidence-lines"><b>根拠の線</b>';
    if (lines.length) {
      lines.forEach(function (line) {
        var kind = line.line_kind_label || EVIDENCE_LINE_KIND_LABELS[line.line_kind] || line.line_kind;
        html += '<div class="doubt-scope"><span class="doubt-scope-axis">' + escHtml(kind) + '</span>';
        if (line.line_kind === "external_verification") {
          html += externalVerificationHtml(line.external_ref);
        }
        if (line.reason) {
          html += '<div class="doubt-scope-meta">' + escHtml(line.reason) + '</div>';
        }
        var ids = evidenceLineIdsFact(line);
        if (ids) html += '<div class="doubt-scope-meta">' + escHtml(ids) + '</div>';
        html += '<div class="doubt-scope-meta">出所: 教員の記帳</div></div>';
      });
    } else {
      html += '<p class="doubt-muted">根拠の線はまだ記帳されていません。</p>';
    }
    html += '<button type="button" class="doubt-chip-btn" data-doubt-evidence-line-form="1" ' +
      'data-ui-anchor="doubt-atlas.evidence-line-add">根拠の線を追加</button>';
    html += '<div data-doubt-evidence-line-slot="1"></div>';
    html += '</div>';
    return html;
  }

  function splitIdList(value) {
    return (value || "").split(",").map(function (s) { return s.trim(); })
      .filter(function (s) { return !!s; });
  }

  function bindEvidenceLineForm(container, targetType, targetId) {
    var btn = container.querySelector("[data-doubt-evidence-line-form]");
    var slot = container.querySelector("[data-doubt-evidence-line-slot]");
    if (!btn || !slot) return;
    btn.addEventListener("click", function () {
      if (slot.firstChild) { slot.innerHTML = ""; return; }
      var kindOptions = Object.keys(EVIDENCE_LINE_KIND_LABELS).map(function (k) {
        return '<option value="' + escHtml(k) + '">' + escHtml(EVIDENCE_LINE_KIND_LABELS[k]) + '</option>';
      }).join("");
      slot.innerHTML =
        '<div class="doubt-form">' +
        '<label>種類</label><select data-f="line_kind">' + kindOptions + '</select>' +
        '<label>理由（必須）</label><textarea data-f="reason" rows="2" placeholder="この経路で支えられていると言える理由"></textarea>' +
        '<label>根拠のID（カンマ区切り）</label><input data-f="evidence_ids">' +
        '<label>主張のID（カンマ区切り）</label><input data-f="claim_ids">' +
        '<label>式のID（カンマ区切り）</label><input data-f="equation_ids">' +
        '<p class="doubt-muted" data-doubt-evidence-line-ids-hint="1">ID は3つのうちどれか1つ以上を入れてください。</p>' +
        // 外部検証（コーパスの外で道具を実行した結果）を選んだときだけ出す欄。
        '<div data-doubt-evidence-line-external="1" hidden>' +
        '<label>道具（必須）</label><input data-f="ext_tool" placeholder="例: probe-agent / numpy">' +
        '<label>実行の参照（必須）</label><input data-f="ext_run_ref" placeholder="例: experiment:2">' +
        '<label>リンク（任意・http(s)）</label><input data-f="ext_url">' +
        '<label>条件（必須）</label><textarea data-f="ext_conditions" rows="2"></textarea>' +
        '<label>結果の要約（必須）</label><textarea data-f="ext_result_summary" rows="2"></textarea>' +
        '<label>実行日時（任意）</label><input data-f="ext_executed_at" placeholder="例: 2026-11-06T10:00:00Z">' +
        '<p class="doubt-muted">外部検証では ID は空でも記帳できます（実行の参照が根拠になります）。</p>' +
        '</div>' +
        '<button type="button" class="doubt-chip-btn" data-doubt-evidence-line-submit="1" data-ui-anchor="doubt-atlas.evidence-line-add">記帳する</button>' +
        '<span class="doubt-muted" data-doubt-evidence-line-msg=""></span>' +
        '</div>';
      var msg = slot.querySelector("[data-doubt-evidence-line-msg]");
      var kindSelect = slot.querySelector('[data-f="line_kind"]');
      var externalBox = slot.querySelector("[data-doubt-evidence-line-external]");
      var syncExternal = function () {
        externalBox.hidden = kindSelect.value !== "external_verification";
      };
      kindSelect.addEventListener("change", syncExternal);
      syncExternal();
      slot.querySelector("[data-doubt-evidence-line-submit]").addEventListener("click", function () {
        var body = {
          line_kind: kindSelect.value,
          reason: (slot.querySelector('[data-f="reason"]').value || "").trim(),
          evidence_ids: splitIdList(slot.querySelector('[data-f="evidence_ids"]').value),
          claim_ids: splitIdList(slot.querySelector('[data-f="claim_ids"]').value),
          equation_ids: splitIdList(slot.querySelector('[data-f="equation_ids"]').value),
        };
        // 外部検証のときだけ external_ref を送る（他の種別では送らない = サーバも空を求める）。
        if (body.line_kind === "external_verification") {
          var externalRef = {};
          ["tool", "run_ref", "url", "conditions", "result_summary", "executed_at"].forEach(function (k) {
            externalRef[k] = (slot.querySelector('[data-f="ext_' + k + '"]').value || "").trim();
          });
          body.external_ref = externalRef;
        }
        apiFetch(ledgerPath(container, targetType, targetId, "/evidence-lines"),
          { method: "POST", body: JSON.stringify(body) })
          .then(function (res) {
            if (res.status === 422) {
              return res.json().then(function (data) {
                msg.textContent = (data && data.detail) || "種類・理由と、いずれかのIDが必要です";
                throw new Error("validation");
              });
            }
            if (!res.ok) throw new Error("failed");
            return res.json();
          })
          .then(function () { refreshLedgerSection(container, targetType, targetId); })
          .catch(function () { /* message already shown */ });
      });
    });
  }

  // note: 直前の記帳の結果の事実文（サーバの note — 記帳しました / すでにこの状態です / 重複）。
  function refreshLedgerSection(container, targetType, targetId, note) {
    apiFetch(ledgerPath(container, targetType, targetId))
      .then(function (res) { return res.status === 404 ? null : res.json(); })
      .then(function (entry) { renderLedgerInto(container, targetType, targetId, entry, note); })
      .catch(function () { /* keep current view */ });
  }

  function bindScopeForm(container, targetType, targetId) {
    var btn = container.querySelector("[data-doubt-scope-form]");
    var slot = container.querySelector("[data-doubt-form-slot]");
    if (!btn || !slot) return;
    btn.addEventListener("click", function () {
      if (slot.firstChild) { slot.innerHTML = ""; return; }
      // 軽量フォーム: 必須は「1 軸 + 根拠 + 理由」だけ（記帳 1 件 30 秒以内の導線）
      slot.innerHTML =
        '<div class="doubt-form">' +
        '<label>成立条件</label><input data-f="condition" placeholder="例: 低エネルギー極限で">' +
        '<label>領域</label><input data-f="domain" placeholder="例: 電磁相互作用で">' +
        '<label>精度</label><input data-f="precision" placeholder="例: 一次摂動の精度で">' +
        '<label>系</label><input data-f="system" placeholder="例: 水素原子で">' +
        '<label>根拠（原文の引用など）</label><textarea data-f="evidence_quote" rows="2"></textarea>' +
        '<label>理由</label><input data-f="reason" placeholder="なぜこのスコープと言えるか">' +
        '<button type="button" class="doubt-chip-btn" data-doubt-scope-submit="1" data-ui-anchor="doubt-atlas.record-scope">記帳する</button>' +
        '<span class="doubt-muted" data-doubt-scope-msg=""></span>' +
        '</div>';
      var submit = slot.querySelector("[data-doubt-scope-submit]");
      submit.addEventListener("click", function () {
        var body = {};
        ["condition", "domain", "precision", "system", "evidence_quote", "reason"].forEach(function (f) {
          body[f] = (slot.querySelector('[data-f="' + f + '"]').value || "").trim();
        });
        body.evidence_ids = [];
        apiFetch(ledgerPath(container, targetType, targetId, "/scopes"), { method: "POST", body: JSON.stringify(body) })
          .then(function (res) {
            if (res.status === 422) {
              return res.json().then(function (data) {
                slot.querySelector("[data-doubt-scope-msg]").textContent =
                  (data && data.detail) || "1 軸以上 + 根拠 + 理由が必要です";
                throw new Error("validation");
              });
            }
            if (!res.ok) throw new Error("failed");
            return res.json();
          })
          .then(function (data) { refreshLedgerSection(container, targetType, targetId, data && data.note); })
          .catch(function () { /* message already shown */ });
      });
    });
  }

  // T1(G2-D): 検証状態の記帳フォーム。「確定は人間」の実行手段そのもの。
  // directly_verified はスコープ1件以上が前提（サーバ422で最終的に弾くが、UI側でも
  // 選択肢を無効化し、事実文で案内する）。reason は必須入力（記帳は人間の行為として
  // 帰属される正式な学術行為, docs/features/doubt_layer_issues.md D1-3）。
  function bindVerificationStatusForm(container, targetType, targetId, scopesCount) {
    var btn = container.querySelector("[data-doubt-vstatus-form]");
    var slot = container.querySelector("[data-doubt-vstatus-slot]");
    if (!btn || !slot) return;
    btn.addEventListener("click", function () {
      if (slot.firstChild) { slot.innerHTML = ""; return; }
      var options = "";
      Object.keys(STATUS_LABELS).forEach(function (key) {
        var disabled = (key === "directly_verified" && scopesCount < 1) ? " disabled" : "";
        options += '<option value="' + escHtml(key) + '"' + disabled + '>' +
          escHtml(STATUS_LABELS[key]) + '</option>';
      });
      slot.innerHTML =
        '<div class="doubt-form">' +
        '<label>検証状態</label><select data-f="verification_status" data-ui-anchor="doubt-atlas.record-verification-status">' + options + '</select>' +
        (scopesCount < 1
          ? '<p class="doubt-muted">直接検証の記帳には検証スコープが1件以上必要です' +
            '（空欄は異常ではなく発見です。まずスコープを記帳してください）。</p>'
          : '') +
        '<label>理由（必須）</label><textarea data-f="reason" rows="2"></textarea>' +
        '<p class="doubt-muted">この記帳はあなたの操作として帰属され、監査ログに記録されます。</p>' +
        '<button type="button" class="doubt-chip-btn" data-doubt-vstatus-submit="1" data-ui-anchor="doubt-atlas.record-verification-status">記帳する</button>' +
        '<span class="doubt-muted" data-doubt-vstatus-msg=""></span>' +
        '</div>';
      var submit = slot.querySelector("[data-doubt-vstatus-submit]");
      var msg = slot.querySelector("[data-doubt-vstatus-msg]");
      submit.addEventListener("click", function () {
        var status = slot.querySelector('[data-f="verification_status"]').value;
        var reason = (slot.querySelector('[data-f="reason"]').value || "").trim();
        if (!reason) {
          msg.textContent = "理由の入力が必要です。";
          return;
        }
        if (status === "directly_verified" && scopesCount < 1) {
          msg.textContent = "直接検証の記帳には検証スコープの記帳が1件以上必要です。";
          return;
        }
        apiFetch(ledgerPath(container, targetType, targetId, "/verification-status"),
          { method: "PUT", body: JSON.stringify({ verification_status: status, reason: reason }) })
          .then(function (res) {
            if (res.status === 422) {
              return res.json().then(function (data) {
                msg.textContent = (data && data.detail) || "この検証状態には記帳できませんでした。";
                throw new Error("validation");
              });
            }
            if (!res.ok) throw new Error("failed");
            return res.json();
          })
          .then(function (data) { refreshLedgerSection(container, targetType, targetId, data && data.note); })
          .catch(function () { /* message already shown */ });
      });
    });
  }

  function bindCandidateButtons(container, targetType, targetId) {
    function candidatePath(candidateId, action) {
      return ledgerPath(container, targetType, targetId,
        "/scope-candidates/" + encodeURIComponent(candidateId) + action);
    }
    var confirms = container.querySelectorAll("[data-doubt-candidate-confirm]");
    var dismisses = container.querySelectorAll("[data-doubt-candidate-dismiss]");
    Array.prototype.forEach.call(confirms, function (btn) {
      btn.addEventListener("click", function () {
        apiFetch(candidatePath(btn.getAttribute("data-doubt-candidate-confirm"), "/confirm"),
          { method: "POST", body: JSON.stringify({}) })
          .then(function () { refreshLedgerSection(container, targetType, targetId); });
      });
    });
    Array.prototype.forEach.call(dismisses, function (btn) {
      btn.addEventListener("click", function () {
        apiFetch(candidatePath(btn.getAttribute("data-doubt-candidate-dismiss"), "/dismiss"),
          { method: "POST", body: JSON.stringify({}) })
          .then(function () { refreshLedgerSection(container, targetType, targetId); });
      });
    });
  }

  // ── SL-1: 覆る条件（反証条件レジストリ）区画の配線 ─────────────────────
  function bindFalsificationSection(container, targetType, targetId) {
    bindFalsificationForm(container, targetType, targetId);
    bindFalsificationCandidateButtons(container, targetType, targetId);
    bindFalsificationRefresh(container);
  }

  function bindFalsificationForm(container, targetType, targetId) {
    var btn = container.querySelector("[data-doubt-falsification-form]");
    var slot = container.querySelector("[data-doubt-falsification-form-slot]");
    if (!btn || !slot) return;
    btn.addEventListener("click", function () {
      if (slot.firstChild) { slot.innerHTML = ""; return; }
      var kindOptions = Object.keys(FALSIFICATION_KIND_LABELS).map(function (k) {
        return '<option value="' + escHtml(k) + '">' + escHtml(FALSIFICATION_KIND_LABELS[k]) + '</option>';
      }).join("");
      slot.innerHTML =
        '<div class="doubt-form">' +
        '<label>何が起これば覆るか</label><textarea data-f="statement" rows="2" placeholder="観測・測定の言明として書く"></textarea>' +
        '<label>区分</label><select data-f="kind">' + kindOptions + '</select>' +
        '<p class="doubt-muted" data-doubt-falsification-kind-note style="display:none">' +
        'この区分は反証条件を定式化できないという記帳です。根拠の引用は必須ではありません。</p>' +
        '<label>根拠（原文の引用）</label><textarea data-f="evidence_quote" rows="2"></textarea>' +
        '<label>理由（必須）</label><textarea data-f="reason" rows="2"></textarea>' +
        '<label>到達可能性</label><select data-f="reachability">' + reachabilityOptionsHtml() + '</select>' +
        '<button type="button" class="doubt-chip-btn" data-doubt-falsification-submit="1" data-ui-anchor="doubt-atlas.falsification-record">記帳する</button>' +
        '<span class="doubt-muted" data-doubt-falsification-msg=""></span>' +
        '</div>';
      var kindSelect = slot.querySelector('[data-f="kind"]');
      var kindNote = slot.querySelector("[data-doubt-falsification-kind-note]");
      kindSelect.addEventListener("change", function () {
        kindNote.style.display = (kindSelect.value === "not_formulable") ? "" : "none";
      });
      var submit = slot.querySelector("[data-doubt-falsification-submit]");
      var msg = slot.querySelector("[data-doubt-falsification-msg]");
      submit.addEventListener("click", function () {
        var statement = (slot.querySelector('[data-f="statement"]').value || "").trim();
        var evidenceQuote = (slot.querySelector('[data-f="evidence_quote"]').value || "").trim();
        var body = {
          statement: statement,
          kind: kindSelect.value,
          reason: (slot.querySelector('[data-f="reason"]').value || "").trim(),
          reachability: slot.querySelector('[data-f="reachability"]').value,
          evidence_quote: evidenceQuote,
        };
        apiFetch(ledgerPath(container, targetType, targetId, "/falsification-conditions"),
          { method: "POST", body: JSON.stringify(body) })
          .then(function (res) {
            if (res.status === 422) {
              return res.json().then(function (data) {
                msg.textContent = (data && data.detail) || "statement・kind・reason と根拠（引用または evidence）が必要です";
                throw new Error("validation");
              });
            }
            if (!res.ok) throw new Error("failed");
            return res.json();
          })
          .then(function () { refreshLedgerSection(container, targetType, targetId); })
          .catch(function () { /* message already shown */ });
      });
    });
  }

  // ボタン連打防止: 送信直後に disabled = true にする（confirm/dismiss の二重送信を防ぐ）。
  function bindFalsificationCandidateButtons(container, targetType, targetId) {
    function falsificationCandidatePath(candidateId, action) {
      return ledgerPath(container, targetType, targetId,
        "/falsification-candidates/" + encodeURIComponent(candidateId) + action);
    }
    Array.prototype.forEach.call(
      container.querySelectorAll("[data-doubt-falsification-confirm]"),
      function (btn) {
        btn.addEventListener("click", function () {
          if (btn.disabled) return;
          btn.disabled = true;
          var cid = btn.getAttribute("data-doubt-falsification-confirm");
          var reachSel = container.querySelector('[data-doubt-falsification-reachability="' + cid + '"]');
          var body = { reachability: reachSel ? reachSel.value : "unassessed" };
          apiFetch(falsificationCandidatePath(cid, "/confirm"), { method: "POST", body: JSON.stringify(body) })
            .then(function () { refreshLedgerSection(container, targetType, targetId); })
            .catch(function () { btn.disabled = false; });
        });
      }
    );
    Array.prototype.forEach.call(
      container.querySelectorAll("[data-doubt-falsification-dismiss]"),
      function (btn) {
        btn.addEventListener("click", function () {
          if (btn.disabled) return;
          btn.disabled = true;
          var cid = btn.getAttribute("data-doubt-falsification-dismiss");
          apiFetch(falsificationCandidatePath(cid, "/dismiss"), { method: "POST", body: JSON.stringify({}) })
            .then(function () { refreshLedgerSection(container, targetType, targetId); })
            .catch(function () { btn.disabled = false; });
        });
      }
    );
  }

  // AI 候補の再生成はコース単位（worker が対象コース内の claim/assumption を横断処理する
  // ため、target 単位ではない — 前提マイニング実行ボタンと同じ非同期トリガー型）。
  function bindFalsificationRefresh(container) {
    var btn = container.querySelector("[data-doubt-falsification-refresh]");
    var msg = container.querySelector("[data-doubt-falsification-refresh-msg]");
    if (!btn) return;
    btn.addEventListener("click", function () {
      if (!tabState.courseId) {
        if (msg) msg.textContent = "コースを選択すると実行できます。";
        return;
      }
      if (btn.disabled) return;
      btn.disabled = true;
      apiFetch("/admin/doubt/courses/" + encodeURIComponent(tabState.courseId) + "/falsification-candidates/refresh",
        { method: "POST", body: JSON.stringify({}) })
        .then(function (res) { return res.json ? res.json().catch(function () { return {}; }) : {}; })
        .then(function (data) {
          if (msg) {
            // IK-0853: 理由（範囲が空など）はサーバの事実文をそのまま出す
            msg.textContent = (data && data.note) ? data.note : ((data && data.scheduled)
              ? "候補生成を予約しました（しばらくしてから再読込してください）。"
              : "実行しました。");
          }
        })
        .catch(function () { if (msg) msg.textContent = "実行に失敗しました。"; })
        .then(function () { btn.disabled = false; });
    });
  }

  // SL-8 / IK-0968: 検証提案のカード。台帳 GET の challenges[].proposals を疑義の下に常設し、
  // 状態遷移の後は台帳を読み直す（作成応答の proposal_id でその場に描く旧実装は撤去 —
  // 開き直すと提案が消えて見えた）。状態・到達可能性の語はサーバの *_label を描く。
  var PROPOSAL_STATUS_LABELS = {
    proposed: "検証に着手可能", in_progress: "検証に着手済み",
    completed: "完了", withdrawn: "取り下げ済み",
  };

  function proposalCardsHtml(proposals, readOnly) {
    var html = "";
    (proposals || []).forEach(function (p) {
      if (!p || !p.id) return;
      var status = p.status || "proposed";
      html += '<div class="doubt-card" data-doubt-proposal-item="' + escHtml(p.id) + '">' +
        '<p class="doubt-fact">検証提案: ' + escHtml(p.status_label || PROPOSAL_STATUS_LABELS[status] || status) + '</p>';
      if (p.proposal) html += '<div class="doubt-scope-meta">提案: ' + escHtml(p.proposal) + '</div>';
      if (p.external_check) html += '<div class="doubt-scope-meta">コーパス外の確認: ' + escHtml(p.external_check) + '</div>';
      if (p.reachability_label) html += '<div class="doubt-scope-meta">検証提案の到達可能性: ' + escHtml(p.reachability_label) + '</div>';
      if (p.proposer_name) html += '<div class="doubt-scope-meta">提案者: ' + escHtml(p.proposer_name) + '</div>';
      // IK-1121: 完了の帰属（「完了: 名前（日時）」）・確かめたこと・検証状態との関係（すべてサーバの文）。
      if (p.status_line) html += '<div class="doubt-scope-meta" data-doubt-proposal-completed="1">' + escHtml(p.status_line) + '</div>';
      if (p.completion_note_line) html += '<div class="doubt-scope-meta">' + escHtml(p.completion_note_line) + '</div>';
      if (p.status_note) html += '<div class="doubt-muted">' + escHtml(p.status_note) + '</div>';
      // IK-0998: 取り下げ済みの疑義の下では読み取りのみ（状態遷移のボタンを出さない）。
      if (!readOnly && (status === "proposed" || status === "in_progress")) {
        html += '<div>';
        if (status === "proposed") {
          html += '<button type="button" class="doubt-chip-btn" data-doubt-proposal-status="in_progress" ' +
            'data-doubt-proposal-id="' + escHtml(p.id) + '" data-ui-anchor="doubt-atlas.manage-challenge">検証に着手</button>';
        }
        if (status === "in_progress") {
          // IK-1121: 完了の根拠（何を確かめたか・任意）。空なら「確かめたことの記帳なし」と残る。
          html += '<label class="doubt-muted" style="display:block">確かめたこと（任意・完了を記録するときに残ります）</label>' +
            '<textarea rows="2" data-doubt-proposal-note="' + escHtml(p.id) + '" data-ui-anchor="doubt-atlas.manage-challenge"></textarea>';
          html += '<button type="button" class="doubt-chip-btn" data-doubt-proposal-status="completed" ' +
            'data-doubt-proposal-id="' + escHtml(p.id) + '" data-ui-anchor="doubt-atlas.manage-challenge">完了を記録</button>';
        }
        html += '<button type="button" class="doubt-chip-btn" data-doubt-proposal-status="withdrawn" ' +
          'data-doubt-proposal-id="' + escHtml(p.id) + '" data-ui-anchor="doubt-atlas.manage-challenge">取り下げ</button>';
        html += '</div>';
      }
      html += '<span class="doubt-muted" data-doubt-proposal-status-msg="' + escHtml(p.id) + '"></span></div>';
    });
    return html;
  }

  function bindProposalStatusButtons(container, targetType, targetId) {
    Array.prototype.forEach.call(container.querySelectorAll("[data-doubt-proposal-status]"), function (btn) {
      btn.addEventListener("click", function () {
        if (btn.disabled) return;
        btn.disabled = true;
        var proposalId = btn.getAttribute("data-doubt-proposal-id");
        var newStatus = btn.getAttribute("data-doubt-proposal-status");
        var patchBody = { status: newStatus };
        if (newStatus === "completed") {
          var noteEl = container.querySelector('[data-doubt-proposal-note="' + proposalId + '"]');
          var note = noteEl ? (noteEl.value || "").trim() : "";
          if (note) patchBody.completion_note = note;
        }
        apiFetch("/admin/doubt/proposals/" + encodeURIComponent(proposalId),
          { method: "PATCH", body: JSON.stringify(patchBody) })
          .then(function (res) {
            if (!res.ok) throw new Error("failed");
            return res.json();
          })
          .then(function () { refreshLedgerSection(container, targetType, targetId); })
          .catch(function () {
            var msg = container.querySelector('[data-doubt-proposal-status-msg="' + proposalId + '"]');
            if (msg) msg.textContent = "更新に失敗しました。";
            btn.disabled = false;
          });
      });
    });
  }

  function bindChallengeForm(container, targetType, targetId) {
    var btn = container.querySelector("[data-doubt-challenge-form]");
    var slot = container.querySelector("[data-doubt-challenge-slot]");
    if (!btn || !slot) return;
    btn.addEventListener("click", function () {
      if (slot.firstChild) { slot.innerHTML = ""; return; }
      // 型選択を先・自由記述を後（地位勾配への配慮, §8-3）
      var options = Object.keys(CHALLENGE_TYPE_LABELS).map(function (k) {
        return '<option value="' + k + '">' + escHtml(CHALLENGE_TYPE_LABELS[k]) + '</option>';
      }).join("");
      // P4-5: 疑義の向き（direct 既定）。型が「何を疑うか」、向きが「どこへ向けるか」。
      var modeOptions = Object.keys(CHALLENGE_MODE_LABELS).map(function (k) {
        return '<option value="' + escHtml(k) + '">' + escHtml(CHALLENGE_MODE_LABELS[k]) + '</option>';
      }).join("");
      slot.innerHTML =
        '<div class="doubt-form">' +
        '<label>疑義の型</label><select data-f="challenge_type">' + options + '</select>' +
        '<label>疑義の向き</label><select data-f="challenge_mode" data-ui-anchor="doubt-atlas.challenge-mode">' + modeOptions + '</select>' +
        '<label>理由（本人の言葉・必須）</label><textarea data-f="reason" rows="2"></textarea>' +
        '<button type="button" class="doubt-chip-btn" data-doubt-challenge-submit="1" data-ui-anchor="doubt-atlas.record-challenge">疑義を残す</button>' +
        '<span class="doubt-muted" data-doubt-challenge-msg=""></span>' +
        '</div>';
      slot.querySelector("[data-doubt-challenge-submit]").addEventListener("click", function () {
        var body = {
          challenge_type: slot.querySelector('[data-f="challenge_type"]').value,
          challenge_mode: slot.querySelector('[data-f="challenge_mode"]').value,
          reason: (slot.querySelector('[data-f="reason"]').value || "").trim(),
        };
        apiFetch("/admin/doubt/targets/" + encodeURIComponent(targetType) + "/" +
          encodeURIComponent(targetId) + "/challenges", { method: "POST", body: JSON.stringify(body) })
          .then(function (res) {
            if (res.status === 422) {
              slot.querySelector("[data-doubt-challenge-msg]").textContent = "理由（本人の言葉）が必要です";
              throw new Error("validation");
            }
            if (!res.ok) throw new Error("failed");
            return res.json();
          })
          // 第 9 波: 同じ型・同じ理由の未取り下げの疑義があれば、記帳はそのままサーバの事実文を添える。
          .then(function (data) { refreshLedgerSection(container, targetType, targetId, (data && data.duplicate_note) || ""); })
          .catch(function () { /* message shown */ });
      });
    });
  }

  // T2: 疑義ライフサイクルの完結（取り下げ・検証提案への昇格）。
  // 取り下げは行削除ではなく status 遷移（P4）。本人以外は API が 403 を返す
  // （サーバ側 fail-closed。フロントはメッセージを事実文で表示するのみ）。
  function bindChallengeActions(container, targetType, targetId) {
    Array.prototype.forEach.call(
      container.querySelectorAll("[data-doubt-challenge-withdraw]"),
      function (btn) {
        btn.addEventListener("click", function () {
          var id = btn.getAttribute("data-doubt-challenge-withdraw");
          var msg = container.querySelector('[data-doubt-challenge-action-msg="' + id + '"]');
          apiFetch("/admin/doubt/challenges/" + encodeURIComponent(id) + "/withdraw",
            { method: "POST", body: JSON.stringify({}) })
            .then(function (res) {
              if (res.status === 403) {
                if (msg) msg.textContent = "この疑義の取り下げは本人のみ可能です。";
                throw new Error("forbidden");
              }
              if (!res.ok) throw new Error("failed");
              return res.json();
            })
            // IK-0998: 取り下げの直後はサーバの事実文（記録は台帳に残る）を添えて描き直す。
            .then(function (data) { refreshLedgerSection(container, targetType, targetId, (data && data.note) || ""); })
            .catch(function () { /* message already shown（表示済みの場合）*/ });
        });
      }
    );
    Array.prototype.forEach.call(
      container.querySelectorAll("[data-doubt-challenge-proposal]"),
      function (btn) {
        btn.addEventListener("click", function () {
          var id = btn.getAttribute("data-doubt-challenge-proposal");
          var slot = container.querySelector('[data-doubt-proposal-slot="' + id + '"]');
          if (!slot) return;
          if (slot.firstChild) { slot.innerHTML = ""; return; }
          slot.innerHTML =
            '<div class="doubt-form">' +
            '<label>検証提案（どの実験・計算で検証可能か）</label><textarea data-f="proposal" rows="2"></textarea>' +
            '<label>コーパス外の確認（必須）</label>' +
            '<textarea data-f="external_check" rows="2" placeholder="コーパス外で確認した文献・根拠を記録してください"></textarea>' +
            '<label>到達可能性</label><select data-f="reachability">' + reachabilityOptionsHtml() + '</select>' +
            '<button type="button" class="doubt-chip-btn" data-doubt-proposal-submit="1" data-ui-anchor="doubt-atlas.manage-challenge">提案として登録</button>' +
            '<span class="doubt-muted" data-doubt-proposal-msg=""></span>' +
            '</div>';
          slot.querySelector("[data-doubt-proposal-submit]").addEventListener("click", function () {
            var proposal = (slot.querySelector('[data-f="proposal"]').value || "").trim();
            var externalCheck = (slot.querySelector('[data-f="external_check"]').value || "").trim();
            var reachability = slot.querySelector('[data-f="reachability"]').value;
            var pmsg = slot.querySelector("[data-doubt-proposal-msg]");
            if (!proposal) { pmsg.textContent = "検証提案の内容が必要です。"; return; }
            // SL-8: コーパス外の文献確認の記録は必須（晴れ間は、まずコーパスの穴であり、
            // それが空の穴であることを人間が確かめたあとにだけ proposal が立つ）。
            if (!externalCheck) { pmsg.textContent = "コーパス外の文献確認の記録が必要です。"; return; }
            apiFetch("/admin/doubt/challenges/" + encodeURIComponent(id) + "/proposals",
              {
                method: "POST",
                body: JSON.stringify({ proposal: proposal, external_check: externalCheck, reachability: reachability }),
              })
              .then(function (res) {
                if (res.status === 422) {
                  return res.json().then(function (data) {
                    pmsg.textContent = (data && data.detail) || "登録できませんでした。";
                    throw new Error("validation");
                  });
                }
                if (!res.ok) throw new Error("failed");
                return res.json();
              })
              .then(function () {
                // IK-0968: 昇格に成功したら台帳を読み直す。疑義は led_to_verification に遷移し、
                // 提案は台帳 GET の challenges[].proposals として疑義の下に常設される。
                refreshLedgerSection(container, targetType, targetId);
              })
              .catch(function () { /* message shown */ });
          });
        });
      }
    );
  }

  /* =================================================================
     D3-4: 反実仮想モード（理論グラフ画面へのオーバーレイ）
     ================================================================= */

  var cfState = {
    active: false,
    toggledIds: [],          // トグル中の前提/ノード id スタック
    toggledObservations: [], // SL-2: [{claim_id, aspect, label}]（観測を仮に倒す）
    savedStyles: {},      // nodeId -> {opacity, dashes} 復帰用
    lastResult: null,
    visNodes: null,
    documentId: "",
    courseId: "",
  };

  function isCounterfactualActive() { return cfState.active; }

  function counterfactualToolbarHtml() {
    return '<div class="doubt-section" id="doubt-cf-bar">' +
      '<button type="button" class="doubt-cf-btn" id="doubt-cf-toggle">反実仮想モード</button>' +
      '<span class="doubt-cf-note">前提ノードをタップすると「仮に偽」にできます。元のグラフは変更されません。</span>' +
      '<span id="doubt-cf-status" class="doubt-cf-note"></span>' +
      '<span id="doubt-cf-actions"></span>' +
      '<div class="doubt-cf-note">' +
      '<button type="button" class="doubt-cf-btn" id="doubt-cf-obs-toggle" ' +
      'data-ui-anchor="doubt-atlas.counterfactual-observation-toggle">観測を仮に倒す</button>' +
      '<span class="doubt-cf-note">この観測に依存する範囲を確認します。元のグラフは変更されません。</span>' +
      '<div id="doubt-cf-obs-form-slot"></div>' +
      '<div id="doubt-cf-obs-list"></div>' +
      '</div>' +
      '</div>';
  }

  function bindCounterfactualToolbar(container, meta) {
    injectStyles();
    var toggle = container.querySelector("#doubt-cf-toggle");
    if (!toggle) return;
    cfState.documentId = (meta && meta.documentId) || "";
    cfState.courseId = (meta && meta.courseId) || "";
    toggle.addEventListener("click", function () {
      cfState.active = !cfState.active;
      toggle.className = "doubt-cf-btn" + (cfState.active ? " on" : "");
      if (!cfState.active) resetCounterfactual();
      updateCfStatus(container);
    });
    var obsToggle = container.querySelector("#doubt-cf-obs-toggle");
    if (obsToggle) {
      obsToggle.addEventListener("click", function () {
        var slot = container.querySelector("#doubt-cf-obs-form-slot");
        if (!slot) return;
        if (slot.firstChild) { slot.innerHTML = ""; return; }
        renderObservationToggleForm(slot, container);
      });
    }
  }

  // SL-2: 「観測を仮に倒す」— observation-targets から選び、aspect（Duhem 区別）を選んで
  // 追加する。グラフ上のノードクリックに依存しない（観測系 claim は必ずしもグラフ上の
  // ノードとして選べるとは限らないため、専用の一覧から選ぶ）。
  function renderObservationToggleForm(slot, container) {
    slot.innerHTML = '<p class="doubt-muted">読み込み中...</p>';
    // IK-0903: 開いているグラフの論文の観測だけを選択肢にする（コース全体から取らない）。
    apiFetch("/admin/doubt/courses/" + encodeURIComponent(cfState.courseId) + "/observation-targets" +
      (cfState.documentId ? "?document_id=" + encodeURIComponent(cfState.documentId) : ""))
      .then(function (res) { return res.json(); })
      .then(function (data) {
        var targets = (data && data.targets) || [];
        if (!targets.length) {
          slot.innerHTML = '<p class="doubt-muted">観測系の主張はこのコーパスの中では見つかりません。</p>';
          return;
        }
        var options = targets.map(function (t) {
          // IK-1164 ①: 論文の結果の量の文（identified_via=result_claim）は観測の記録と見分けられるように添える。
          var suffix = t.identified_via === "result_claim" ? "（この論文の結果の文）" : "";
          return '<option value="' + escHtml(t.claim_id) + '">' + escHtml((t.label || t.claim_id) + suffix) + '</option>';
        }).join("");
        slot.innerHTML =
          '<div class="doubt-form">' +
          '<label>観測</label>' +
          '<select data-f="claim_id" data-ui-anchor="doubt-atlas.counterfactual-observation-toggle">' + options + '</select>' +
          '<label><input type="radio" name="doubt-cf-obs-aspect" value="value" checked> ' +
          escHtml(FALSIFICATION_ASPECT_LABELS.value) + '</label>' +
          '<label><input type="radio" name="doubt-cf-obs-aspect" value="systematics"> ' +
          escHtml(FALSIFICATION_ASPECT_LABELS.systematics) + '</label>' +
          '<button type="button" class="doubt-cf-btn" id="doubt-cf-obs-add" ' +
          'data-ui-anchor="doubt-atlas.counterfactual-observation-toggle">仮に倒す</button>' +
          '</div>';
        slot.querySelector("#doubt-cf-obs-add").addEventListener("click", function () {
          var sel = slot.querySelector('[data-f="claim_id"]');
          var claimId = sel.value;
          var label = (sel.options[sel.selectedIndex] && sel.options[sel.selectedIndex].textContent) || claimId;
          var aspect = "value";
          Array.prototype.forEach.call(
            slot.querySelectorAll('input[name="doubt-cf-obs-aspect"]'),
            function (r) { if (r.checked) aspect = r.value; }
          );
          addToggledObservation(claimId, aspect, label, container);
        });
      })
      .catch(function () { slot.innerHTML = '<p class="doubt-muted">読み込みに失敗しました。</p>'; });
  }

  function addToggledObservation(claimId, aspect, label, container) {
    if (!claimId) return;
    var exists = cfState.toggledObservations.some(function (o) {
      return o.claim_id === claimId && o.aspect === aspect;
    });
    if (!exists) cfState.toggledObservations.push({ claim_id: claimId, aspect: aspect, label: label });
    recomputeCounterfactual();
    updateCfStatus(container);
  }

  function removeToggledObservation(index, container) {
    cfState.toggledObservations.splice(index, 1);
    recomputeCounterfactual();
    updateCfStatus(container);
  }

  function updateCfStatus(container) {
    var status = document.getElementById("doubt-cf-status");
    var actions = document.getElementById("doubt-cf-actions");
    var obsList = document.getElementById("doubt-cf-obs-list");
    if (!status || !actions) return;
    if (!cfState.active) {
      status.textContent = "";
      actions.innerHTML = "";
      if (obsList) obsList.innerHTML = "";
      return;
    }
    if (!cfState.toggledIds.length && !cfState.toggledObservations.length) {
      status.textContent = "（トグル中の前提・観測はありません）";
      actions.innerHTML = "";
    } else {
      // IK-0854: 件数ではなく名前で列挙する（ノードの表示名 → 試算結果の名前）
      status.textContent = cfToggledNames().length
        ? "仮に偽にしている前提: " + cfToggledNames().join("、")
        : "";
      actions.innerHTML =
        '<button type="button" class="doubt-cf-btn" id="doubt-cf-clear">すべて解除</button>' +
        '<button type="button" class="doubt-cf-btn" id="doubt-cf-save">セッションを保存</button>';
      var clearBtn = document.getElementById("doubt-cf-clear");
      if (clearBtn) clearBtn.addEventListener("click", function () {
        resetCounterfactual();
        updateCfStatus(container);
      });
      var saveBtn = document.getElementById("doubt-cf-save");
      if (saveBtn) saveBtn.addEventListener("click", function () {
        var notes = window.prompt("メモ（本人の言葉・任意）:", "") || "";
        apiFetch("/admin/doubt/counterfactual/sessions", {
          method: "POST",
          body: JSON.stringify({
            toggled_assumption_ids: cfState.toggledIds,
            toggled_observations: cfState.toggledObservations.map(function (o) {
              return { claim_id: o.claim_id, aspect: o.aspect };
            }),
            course_id: cfState.courseId,
            document_id: cfState.documentId,
            notes: notes,
            shared_scope: "private",
          }),
        }).then(function (res) {
          if (!res.ok) { status.textContent = "保存に失敗しました"; return; }
          return res.json().catch(function () { return {}; }).then(function (data) {
            // IK-0854: 共有範囲は内部値ではなくサーバの日本語（Visibility 語彙）
            var scope = (data && data.shared_scope_label) || "";
            status.textContent = scope ? "保存しました（共有範囲: " + scope + "）" : "保存しました";
          });
        });
      });
    }
    if (obsList) {
      if (!cfState.toggledObservations.length) {
        obsList.innerHTML = "";
      } else {
        var html = "";
        cfState.toggledObservations.forEach(function (o, idx) {
          html += '<span class="doubt-badge">' + escHtml(o.label) + '（' +
            escHtml(FALSIFICATION_ASPECT_LABELS[o.aspect] || o.aspect) + '）' +
            ' <button type="button" class="doubt-chip-btn" data-doubt-cf-obs-remove="' + idx +
            '" data-ui-anchor="doubt-atlas.counterfactual-observation-toggle">解除</button></span>';
        });
        obsList.innerHTML = html;
        Array.prototype.forEach.call(obsList.querySelectorAll("[data-doubt-cf-obs-remove]"), function (btn) {
          btn.addEventListener("click", function () {
            removeToggledObservation(Number(btn.getAttribute("data-doubt-cf-obs-remove")), container);
          });
        });
      }
    }
  }

  // IK-0854: トグル中の前提の名前（グラフのノード表示名 → 直近の試算結果の名前の順）。
  function cfToggledNames() {
    var names = [];
    var fromResult = (cfState.lastResult && cfState.lastResult.toggled_labels) || [];
    cfState.toggledIds.forEach(function (id, i) {
      var label = "";
      var node = cfState.visNodes && cfState.visNodes.get ? cfState.visNodes.get(id) : null;
      if (node && node.label) label = String(node.label).split("\n")[0];
      if (!label && fromResult[i]) label = fromResult[i];
      if (label && names.indexOf(label) < 0) names.push(label);
    });
    return names;
  }

  // IK-0854: 試算できなかった対象（warnings）を状態行の下に事実文で出す。
  // 「依存する範囲が無い」と「試算できなかった」を同じ見た目にしない。
  function renderCfWarnings(result) {
    var bar = document.getElementById("doubt-cf-bar");
    if (!bar) return;
    var box = document.getElementById("doubt-cf-warnings");
    if (!box) {
      box = document.createElement("div");
      box.id = "doubt-cf-warnings";
      box.className = "doubt-cf-note";
      bar.appendChild(box);
    }
    var warnings = (result && result.warnings) || [];
    box.innerHTML = warnings.map(function (w) {
      return '<p class="doubt-fact">' + escHtml(w) + '</p>';
    }).join("");
  }

  function toggleCounterfactualNode(nodeId, visNodes) {
    if (!cfState.active) return false;
    cfState.visNodes = visNodes;
    var idx = cfState.toggledIds.indexOf(nodeId);
    if (idx >= 0) cfState.toggledIds.splice(idx, 1);
    else cfState.toggledIds.push(nodeId);

    var bar = document.getElementById("doubt-cf-bar");
    if (bar) updateCfStatus(bar.parentNode || document);

    recomputeCounterfactual();
    return true;
  }

  // 前提トグル（toggledIds）と観測トグル（toggledObservations）の併用可（設計書 §4.3）。
  // 両方空のときのみ非破壊表示に戻す（それ以外は必ず compute を呼ぶ）。
  function recomputeCounterfactual() {
    if (!cfState.toggledIds.length && !cfState.toggledObservations.length) {
      resetCounterfactual();
      return;
    }
    apiFetch("/admin/doubt/counterfactual/compute", {
      method: "POST",
      body: JSON.stringify({
        toggled_assumption_ids: cfState.toggledIds,
        toggled_observations: cfState.toggledObservations.map(function (o) {
          return { claim_id: o.claim_id, aspect: o.aspect };
        }),
        document_id: cfState.documentId,
        course_id: cfState.courseId,
      }),
    })
      .then(function (res) { return res.json(); })
      .then(function (result) { applyCounterfactualStyles(result); })
      .catch(function () { /* 表示は現状維持（非破壊） */ });
  }

  function applyCounterfactualStyles(result) {
    var visNodes = cfState.visNodes;
    if (result) {
      cfState.lastResult = result;
      renderCfWarnings(result);
      var bar = document.getElementById("doubt-cf-bar");
      if (bar) updateCfStatus(bar.parentNode || document);
    }
    if (!visNodes || !result) return;
    restoreStyles();
    var updates = [];
    function dim(ids, opacity, dashed) {
      (ids || []).forEach(function (id) {
        var current = visNodes.get(id);
        if (!current) return;
        if (!(id in cfState.savedStyles)) {
          cfState.savedStyles[id] = {
            opacity: ("opacity" in current) ? current.opacity : undefined,
            shapeProperties: current.shapeProperties,
          };
        }
        var update = { id: id, opacity: opacity };
        if (dashed) update.shapeProperties = { borderDashes: [4, 4] };
        updates.push(update);
      });
    }
    // 「崩壊」という語は使わない — 表示は「この前提に依存する範囲」（薄色 + 点線）
    dim(result.collapsed_node_ids, 0.25, true);
    dim(result.indeterminate_node_ids, 0.55, true);
    (result.toggled_assumption_ids || []).forEach(function (id) {
      var current = visNodes.get(id);
      if (current) updates.push({ id: id, opacity: 0.35, shapeProperties: { borderDashes: [2, 3] } });
    });
    if (updates.length) visNodes.update(updates);
  }

  function restoreStyles() {
    var visNodes = cfState.visNodes;
    if (!visNodes) return;
    var updates = [];
    Object.keys(cfState.savedStyles).forEach(function (id) {
      var saved = cfState.savedStyles[id];
      var update = { id: id };
      update.opacity = (saved.opacity === undefined) ? 1.0 : saved.opacity;
      update.shapeProperties = saved.shapeProperties || { borderDashes: false };
      updates.push(update);
    });
    if (updates.length) visNodes.update(updates);
  }

  function resetCounterfactual() {
    restoreStyles();
    cfState.savedStyles = {};
    cfState.toggledIds = [];
    cfState.toggledObservations = [];
    cfState.lastResult = null;
    var warnBox = document.getElementById("doubt-cf-warnings");
    if (warnBox) warnBox.innerHTML = "";
  }

  /* =================================================================
     D2-3: 前提の地図タブ + D2-4 候補レビュー + D3-2 未検証合意リスト
     ================================================================= */

  var tabState = { courseId: "", initialized: false };

  function initTab() {
    injectStyles();
    var panel = document.getElementById("tab-doubt-atlas");
    if (!panel) return;
    if (!tabState.initialized) {
      panel.innerHTML =
        '<div class="admin-section">' +
        '<div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-bottom:10px">' +
        '<h3 class="admin-section-title" style="margin:0">前提の地図</h3>' +
        '<span class="doubt-muted">※「分野の地図」とは別機能です（負荷度×検証度の事実の投影）</span>' +
        '<select id="doubt-course-select" data-ui-anchor="doubt-atlas.course-select" style="padding:4px 8px;font-size:13px"><option value="">コースを選択...</option></select>' +
        '<button type="button" class="doubt-cf-btn" id="doubt-refresh-btn" data-ui-anchor="doubt-atlas.refresh">再読込</button>' +
        '<button type="button" class="doubt-cf-btn" id="doubt-mining-btn" data-ui-anchor="doubt-atlas.mining-run">前提マイニング実行</button>' +
        '<button type="button" class="doubt-cf-btn" id="doubt-audit-btn" data-ui-anchor="doubt-atlas.audit-run">コーパス監査実行</button>' +
        '<button type="button" class="doubt-cf-btn" id="doubt-load-btn" data-ui-anchor="doubt-atlas.load-recompute">負荷再計算</button>' +
        '</div>' +
        // IK-0853: バッチの結果・実行しなかった理由をサーバの事実文で出す行（件数は出さない）
        '<p class="doubt-muted" id="doubt-batch-status" role="status"></p>' +
        '<div class="doubt-atlas-wrap">' +
        '<div class="doubt-atlas-plot"><div id="doubt-atlas-svg"></div></div>' +
        '<div class="doubt-atlas-detail" id="doubt-atlas-detail">' +
        '<p class="doubt-muted">点をタップすると台帳の詳細を表示します。</p></div>' +
        '</div>' +
        '</div>' +
        '<div class="admin-section"><h3 class="admin-section-title">前提候補のレビュー</h3>' +
        '<div style="margin-bottom:6px"><label class="doubt-muted">表示: </label>' +
        '<select id="doubt-assumption-filter" data-ui-anchor="doubt-atlas.assumption-filter" style="font-size:12px">' +
        '<option value="candidate">候補</option><option value="confirmed">確定済み</option>' +
        '<option value="dismissed">却下済み（保持）</option><option value="all">すべて</option></select></div>' +
        '<div id="doubt-assumption-list"></div></div>' +
        '<div class="admin-section"><h3 class="admin-section-title">未検証合意リスト</h3>' +
        '<p class="doubt-muted">台帳の投影です（編集不可）。スコープの記帳で自動的に増減します。</p>' +
        '<div style="margin-bottom:6px"><label style="font-size:12px;color:#475569">' +
        '<input type="checkbox" id="doubt-open-reachable-filter" ' +
        'data-ui-anchor="doubt-atlas.open-assumptions-reachable-filter"> ' +
        '到達可能な反証条件がある項目だけ表示</label></div>' +
        '<div id="doubt-open-list"></div></div>' +
        '<div class="admin-section"><h3 class="admin-section-title">反実仮想セッション</h3>' +
        '<div id="doubt-cf-sessions"></div></div>';
      bindTabControls();
      tabState.initialized = true;
    }
    loadCourses();
  }

  function bindTabControls() {
    document.getElementById("doubt-course-select").addEventListener("change", function (e) {
      tabState.courseId = e.target.value || "";
      reloadAll();
    });
    document.getElementById("doubt-refresh-btn").addEventListener("click", reloadAll);
    // IK-0853: バッチの応答（実行しなかった理由・受付・結果）を読んで状態行に事実文で出す。
    // 文言はサーバの note（core/doubt/scope.py）をそのまま描く — JS に日本語表を持たない。
    function runBatch(path) {
      if (!tabState.courseId) return;
      var statusEl = document.getElementById("doubt-batch-status");
      if (statusEl) statusEl.textContent = "";
      apiFetch("/admin/doubt/courses/" + encodeURIComponent(tabState.courseId) + path,
        { method: "POST", body: JSON.stringify({}) })
        .then(function (res) {
          return res.json().catch(function () { return {}; }).then(function (data) {
            if (statusEl) {
              statusEl.textContent = (data && data.note) ? data.note
                : (res.ok ? "" : "実行できませんでした。");
            }
          });
        })
        .catch(function () { if (statusEl) statusEl.textContent = "実行できませんでした。"; })
        .then(reloadAll);
    }
    document.getElementById("doubt-mining-btn").addEventListener("click", function () {
      runBatch("/assumption-mining/run");
    });
    document.getElementById("doubt-audit-btn").addEventListener("click", function () {
      runBatch("/corpus-audit/run");
    });
    document.getElementById("doubt-load-btn").addEventListener("click", function () {
      runBatch("/load/recompute");
    });
    document.getElementById("doubt-assumption-filter").addEventListener("change", loadAssumptions);
    // 到達可能フィルタは教員の明示操作（既定 off）。再取得はせず、直近取得済みの一覧を
    // クライアント側で絞り込むだけ（教員の意思確認, 設計書 §9-3）。
    document.getElementById("doubt-open-reachable-filter").addEventListener("change", renderOpenAssumptionsList);
  }

  function loadCourses() {
    apiFetch("/admin/courses")
      .then(function (res) { return res.json(); })
      .then(function (data) {
        var courses = (data && (data.courses || data.items)) || data || [];
        var select = document.getElementById("doubt-course-select");
        if (!select) return;
        var current = select.value;
        select.innerHTML = '<option value="">コースを選択...</option>';
        // IK-1000: 既定のコースは本人所有（role=owner）の先頭。無ければ従来どおり一覧の先頭。
        // 一覧の並び（更新順）は他人の操作で変わるので、先頭をそのまま既定にしない。
        var ownedId = "";
        (courses || []).forEach(function (c) {
          var id = c.id || c.course_id;
          var title = c.title || id;
          if (!id) return;
          var opt = document.createElement("option");
          opt.value = id;
          // 役割（所有 / 共有）を併記する（正本はサーバの role_label）。
          opt.textContent = c.role_label ? title + "（" + c.role_label + "）" : title;
          select.appendChild(opt);
          if (!ownedId && c.role === "owner") ownedId = id;
        });
        if (current) select.value = current;
        if (!tabState.courseId && select.options.length > 1) {
          if (ownedId) {
            select.value = ownedId;
          } else {
            select.selectedIndex = 1;
          }
          tabState.courseId = select.value;
        }
        reloadAll();
      })
      .catch(function () { /* keep */ });
  }

  function reloadAll() {
    if (!tabState.courseId) return;
    loadAtlas();
    loadAssumptions();
    loadOpenAssumptions();
    loadCfSessions();
  }

  // ── 散布図（SVG・ゾーン名や推奨マークを描かない）────────────────────
  var COVERAGE_ORDER = { none: 0, single: 1, several: 2, broad: 3 };
  var LOAD_ORDER = { low: 0, medium: 1, high: 2, highest: 3 };

  function loadAtlas() {
    apiFetch("/admin/doubt/courses/" + encodeURIComponent(tabState.courseId) + "/assumption-atlas")
      .then(function (res) { return res.json(); })
      .then(function (data) { renderAtlasSvg(data); })
      .catch(function () { /* keep */ });
  }

  function renderAtlasSvg(data) {
    var host = document.getElementById("doubt-atlas-svg");
    if (!host) return;
    var points = (data && data.points) || [];
    var W = 460, H = 340, PAD = 52;
    var cell = { x: (W - PAD * 2) / 3, y: (H - PAD * 2) / 3 };
    var svg = '<svg viewBox="0 0 ' + W + ' ' + H + '" width="100%" style="max-width:560px;background:#fff;border:1px solid #e2e8f0;border-radius:8px">';
    // 軸（事実記述のみ）
    svg += '<line x1="' + PAD + '" y1="' + (H - PAD) + '" x2="' + (W - PAD / 2) + '" y2="' + (H - PAD) + '" stroke="#cbd5e1"/>';
    svg += '<line x1="' + PAD + '" y1="' + (H - PAD) + '" x2="' + PAD + '" y2="' + (PAD / 2) + '" stroke="#cbd5e1"/>';
    svg += '<text x="' + (W / 2) + '" y="' + (H - 12) + '" font-size="11" fill="#64748b" text-anchor="middle">検証スコープの被覆</text>';
    svg += '<text x="14" y="' + (H / 2) + '" font-size="11" fill="#64748b" text-anchor="middle" transform="rotate(-90 14 ' + (H / 2) + ')">依存の広がり</text>';
    ["none", "single", "several", "broad"].forEach(function (k, i) {
      svg += '<text x="' + (PAD + cell.x * i) + '" y="' + (H - PAD + 16) + '" font-size="10" fill="#94a3b8" text-anchor="middle">' + escHtml(COVERAGE_LABELS[k]) + '</text>';
    });
    ["low", "medium", "high", "highest"].forEach(function (k, i) {
      svg += '<text x="' + (PAD - 8) + '" y="' + (H - PAD - cell.y * i + 4) + '" font-size="10" fill="#94a3b8" text-anchor="end">' + escHtml(LOAD_LABELS[k]) + '</text>';
    });
    points.forEach(function (p, idx) {
      var cx = PAD + cell.x * (COVERAGE_ORDER[p.scope_coverage] || 0);
      var cy = (H - PAD) - cell.y * (LOAD_ORDER[p.load_level] || 0);
      // 同セル内の重なりは決定論的にずらす（index 由来・乱数を使わない）
      cx += ((idx * 29) % 26) - 13;
      cy -= ((idx * 17) % 20) - 10;
      var fill = p.unscoped ? "none" : "#64748b";
      var dash = p.unscoped ? ' stroke-dasharray="3,3"' : "";
      var stroke = p.target_type === "assumption" ? "#7c3aed" : "#64748b";
      svg += '<circle class="doubt-svg-point" data-doubt-point="' + idx + '" data-ui-anchor="doubt-atlas.plot-detail" cx="' + cx + '" cy="' + cy +
        '" r="7" fill="' + fill + '" fill-opacity="0.55" stroke="' + stroke + '"' + dash + '>' +
        '<title>' + escHtml(p.label || p.target_id) + '</title></circle>';
      if (p.has_naive_signal) {
        svg += '<circle cx="' + cx + '" cy="' + cy + '" r="11" fill="none" stroke="#a5b4fc" stroke-width="1"/>';
      }
    });
    svg += '</svg>';
    // IK-0853: 点が無いときは理由（範囲が空 / 載る対象が無い）と別の入口をサーバの事実文で添える
    if (!points.length && data && data.empty_note) {
      svg += '<p class="doubt-muted" data-doubt-atlas-empty>' + escHtml(data.empty_note) + '</p>';
      if (data.empty_hint) svg += '<p class="doubt-muted">' + escHtml(data.empty_hint) + '</p>';
    }
    // IK-1058: 依存の広がりを計算できない前提（点にしない）。見出しと各行の事実文はサーバの文。
    var unplotted = (data && data.unplotted_points) || [];
    if (unplotted.length) {
      svg += '<div class="doubt-section" data-doubt-atlas-unplotted="1"><p class="doubt-muted">' +
        escHtml(data.unplotted_heading || "") + '</p>';
      unplotted.forEach(function (p, i) {
        // IK-1074: 散布図の横の位置が運ぶ被覆と、同じ文面を見分ける論文・記帳の日時（サーバの 1 行）。
        svg += '<div><button type="button" class="doubt-chip-btn" data-doubt-unplotted-point="' + i +
          '" data-ui-anchor="doubt-atlas.plot-detail">' + escHtml(p.label || "") + '</button>' +
          (p.detail_line ? '<div class="doubt-muted" data-doubt-unplotted-detail="' + i + '">' +
            escHtml(p.detail_line) + '</div>' : '') + '</div>';
      });
      svg += '</div>';
    }
    // IK-0933: 導出の手順を母集合から外したことの事実文（サーバの population_note をそのまま）。
    if (data && data.population_note) {
      svg += '<p class="doubt-muted" data-doubt-population-note="1">' + escHtml(data.population_note) + '</p>';
    }
    host.innerHTML = svg;
    Array.prototype.forEach.call(host.querySelectorAll("[data-doubt-unplotted-point]"), function (el) {
      el.addEventListener("click", function () {
        var p = unplotted[Number(el.getAttribute("data-doubt-unplotted-point"))];
        if (!p) return;
        var detail = document.getElementById("doubt-atlas-detail");
        detail.innerHTML = '<h5 style="font-size:13px;margin:0 0 6px">' + escHtml(p.label || "") + '</h5>';
        renderNodeLedgerSection(detail, p.target_type, p.target_id, p.document_id || "");
      });
    });
    Array.prototype.forEach.call(host.querySelectorAll("[data-doubt-point]"), function (el) {
      el.addEventListener("click", function () {
        var p = points[Number(el.getAttribute("data-doubt-point"))];
        if (!p) return;
        var detail = document.getElementById("doubt-atlas-detail");
        detail.innerHTML = '<h5 style="font-size:13px;margin:0 0 6px">' + escHtml(p.label || p.target_id) + '</h5>';
        // 地図専用の別詳細は作らない — 既存の台帳セクション描画を再利用
        renderNodeLedgerSection(detail, p.target_type, p.target_id, p.document_id || "");
      });
    });
  }

  // ── D2-4: 前提候補レビュー ───────────────────────────────────────────
  function loadAssumptions() {
    var filter = document.getElementById("doubt-assumption-filter");
    var status = filter ? filter.value : "candidate";
    apiFetch("/admin/doubt/courses/" + encodeURIComponent(tabState.courseId) +
      "/assumptions?status=" + encodeURIComponent(status))
      .then(function (res) { return res.json(); })
      .then(function (data) {
        var host = document.getElementById("doubt-assumption-list");
        if (!host) return;
        var items = (data && data.items) || [];
        // IK-0853（第 4 周）: 前提マイニングの事実（候補あり / 実行中 / 実行し終えて候補なし /
        // 失敗 / 範囲に候補なし）を一覧の頭に 1 行で出す（文言はサーバの mining_note）。
        var miningLine = (data && data.mining_note)
          ? '<p class="doubt-muted" data-doubt-mining-note="1">' + escHtml(data.mining_note) + '</p>' : "";
        if (!items.length) {
          host.innerHTML = miningLine + '<p class="doubt-muted">該当する前提はありません。</p>';
          return;
        }
        var html = miningLine;
        items.forEach(function (a) {
          html += '<div class="doubt-card">' +
            '<h5>' + escHtml(a.statement) + '</h5>' +
            // IK-1028: 出所・段階はサーバが解決した画面の語（origin_label / status_label）を素通し。
            // 生の内部語（manual / confirmed）を描かない。語が無ければ札ごと出さない。
            '<div>' + (a.origin_label ? '<span class="doubt-badge">' + escHtml(a.origin_label) + '</span>' : '') +
            (a.status_label ? '<span class="doubt-badge">' + escHtml(a.status_label) + '</span>' : '') +
            (a.has_naive_signal ? '<span class="doubt-badge">複数の学習者がここで問いを立てています</span>' : '') +
            '</div>';
          if (a.evidence_quote) {
            html += '<p class="doubt-fact">出所（逐語）: 「' + escHtml(a.evidence_quote) + '」</p>';
          }
          var cf = a.created_from || {};
          if ((cf.document_ids || []).length) {
            html += '<p class="doubt-muted">出典ドキュメント: ' + escHtml((cf.document_ids || []).join(", ")) + '</p>';
          }
          // IK-1028: 確定済みの前提はカードから台帳を開ける（台帳行は論文単位 — 結ばれた論文の
          // 先頭をサーバが ledger_document_id で渡す）。論文に結ばれていなければ事実文だけ。
          if (a.ledger_document_id) {
            // IK-1028 残り（第 7 波）: 結ばれた論文の題名（サーバの事実文を素通し）。
            if (a.ledger_document_line) {
              html += '<p class="doubt-muted" data-doubt-assumption-ledger-doc-line="1">' + escHtml(a.ledger_document_line) + '</p>';
            }
            html += '<div><button type="button" class="doubt-chip-btn" data-doubt-assumption-ledger="' +
              escHtml(a.id) + '" data-doubt-assumption-ledger-doc="' + escHtml(a.ledger_document_id) +
              '" data-ui-anchor="doubt-atlas.assumption-open-ledger">台帳を開く</button></div>';
          } else if (a.ledger_note) {
            html += '<p class="doubt-muted" data-doubt-assumption-ledger-note="1">' + escHtml(a.ledger_note) + '</p>';
          }
          if (a.status === "candidate") {
            html += '<div>' +
              '<button type="button" class="doubt-chip-btn" data-doubt-assumption-confirm="' + escHtml(a.id) + '" data-ui-anchor="doubt-atlas.assumption-confirm">確定</button>' +
              '<button type="button" class="doubt-chip-btn" data-doubt-assumption-edit="' + escHtml(a.id) + '" data-ui-anchor="doubt-atlas.assumption-confirm">文面を訂正して確定</button>' +
              '<button type="button" class="doubt-chip-btn" data-doubt-assumption-dismiss="' + escHtml(a.id) + '" data-ui-anchor="doubt-atlas.assumption-dismiss">却下</button>' +
              '</div>';
          }
          html += '</div>';
        });
        host.innerHTML = html;
        bindAssumptionButtons(host, items);
      })
      .catch(function () { /* keep */ });
  }

  function bindAssumptionButtons(host, items) {
    function statementOf(id) {
      for (var i = 0; i < items.length; i++) if (items[i].id === id) return items[i].statement;
      return "";
    }
    Array.prototype.forEach.call(host.querySelectorAll("[data-doubt-assumption-confirm]"), function (btn) {
      btn.addEventListener("click", function () {
        var id = btn.getAttribute("data-doubt-assumption-confirm");
        // 是正 F7（2026-09-10・六つのレンズ §4 第1波 #5）: 既定文
        // 「検出根拠を確認し、暗黙の前提として妥当と判断した」をプリフィルしていた。
        // Enter を押すだけで「確認した」旨が本人の言葉として記帳される状態（ゴム印の
        // literal な実装）だったので、既定値は置かない。理由必須（空なら中断）は維持する。
        var reason = window.prompt("確定の理由（必須・本人の言葉で）:", "") || "";
        if (!reason.trim()) return;
        apiFetch("/admin/doubt/assumptions/" + encodeURIComponent(id) + "/confirm",
          { method: "POST", body: JSON.stringify({ reason: reason }) }).then(reloadAll);
      });
    });
    Array.prototype.forEach.call(host.querySelectorAll("[data-doubt-assumption-edit]"), function (btn) {
      btn.addEventListener("click", function () {
        var id = btn.getAttribute("data-doubt-assumption-edit");
        var statement = window.prompt("前提文を訂正:", statementOf(id)) || "";
        if (!statement.trim()) return;
        // 是正 F7: こちらも既定文（「文面を訂正のうえ…」）のプリフィルを外す。
        var reason = window.prompt("確定の理由（必須・本人の言葉で）:", "") || "";
        if (!reason.trim()) return;
        apiFetch("/admin/doubt/assumptions/" + encodeURIComponent(id) + "/confirm",
          { method: "POST", body: JSON.stringify({ statement: statement, reason: reason }) }).then(reloadAll);
      });
    });
    Array.prototype.forEach.call(host.querySelectorAll("[data-doubt-assumption-ledger]"), function (btn) {
      btn.addEventListener("click", function () {
        var id = btn.getAttribute("data-doubt-assumption-ledger");
        var doc = btn.getAttribute("data-doubt-assumption-ledger-doc") || "";
        var detail = document.getElementById("doubt-atlas-detail");
        if (!detail) return;
        detail.innerHTML = '<h5 style="font-size:13px;margin:0 0 6px">' + escHtml(statementOf(id)) + '</h5>';
        // 散布図・未検証合意リストと同じ台帳セクションを再利用（別の詳細を作らない）
        renderNodeLedgerSection(detail, "assumption", id, doc);
        if (detail.scrollIntoView) detail.scrollIntoView({ block: "nearest" });
      });
    });
    Array.prototype.forEach.call(host.querySelectorAll("[data-doubt-assumption-dismiss]"), function (btn) {
      btn.addEventListener("click", function () {
        var id = btn.getAttribute("data-doubt-assumption-dismiss");
        apiFetch("/admin/doubt/assumptions/" + encodeURIComponent(id) + "/dismiss",
          { method: "POST", body: JSON.stringify({}) }).then(reloadAll);
      });
    });
  }

  // ── D3-2 / SL-4: 未検証合意リスト ──────────────────────────────────────
  // 取得結果はキャッシュし、到達可能フィルタの切替は再取得せずクライアント側で絞り込む
  // （教員の明示操作のみで結果が動く。ポーリング・自動再取得はしない）。
  var lastOpenAssumptionItems = [];
  var lastOpenAssumptionEmptyNote = "";
  var lastOpenAssumptionPopulationNote = "";
  var lastOpenAssumptionFieldSource = null;

  function loadOpenAssumptions() {
    apiFetch("/admin/doubt/courses/" + encodeURIComponent(tabState.courseId) + "/open-assumptions")
      .then(function (res) { return res.json(); })
      .then(function (data) {
        lastOpenAssumptionItems = (data && data.items) || [];
        lastOpenAssumptionEmptyNote = (data && data.empty_note) || "";
        lastOpenAssumptionPopulationNote = (data && data.population_note) || "";
        lastOpenAssumptionFieldSource = data || null;
        renderOpenAssumptionsList();
      })
      .catch(function () { /* keep */ });
  }

  function renderOpenAssumptionsList() {
    var host = document.getElementById("doubt-open-list");
    if (!host) return;
    var filterCb = document.getElementById("doubt-open-reachable-filter");
    var onlyReachable = !!(filterCb && filterCb.checked);
    var items = lastOpenAssumptionItems;
    if (onlyReachable) {
      items = items.filter(function (it) { return it.reachability_summary === "reachable"; });
    }
    if (!items.length) {
      // IK-0853: 範囲が空か・該当なしかはサーバの事実文で言い分ける（フィルタ中は従来の文）
      var emptyText = (!onlyReachable && lastOpenAssumptionEmptyNote)
        ? lastOpenAssumptionEmptyNote : "高負荷 × 低検証の対象は現在ありません。";
      host.innerHTML = '<p class="doubt-muted">' + escHtml(emptyText) + '</p>' +
        (lastOpenAssumptionPopulationNote
          ? '<p class="doubt-muted" data-doubt-population-note="1">' + escHtml(lastOpenAssumptionPopulationNote) + '</p>'
          : '');
      return;
    }
    var html = lastOpenAssumptionPopulationNote
      ? '<p class="doubt-muted" data-doubt-population-note="1">' + escHtml(lastOpenAssumptionPopulationNote) + '</p>'
      : "";
    // IK-1002: 「検証」と「支持」は別の記録（欄名と事実文はサーバ）。
    var fs = lastOpenAssumptionFieldSource;
    if (fs && fs.field_sources_note) {
      html += '<p class="doubt-muted" data-doubt-field-sources-note="1">' + escHtml(fs.field_sources_note) + '</p>';
    }
    // IK-1120: 支持線の範囲（各行の論文 = 台帳と同じ）の事実文。
    if (fs && fs.support_scope_note) {
      html += '<p class="doubt-muted" data-doubt-support-scope-note="1">' + escHtml(fs.support_scope_note) + '</p>';
    }
    items.forEach(function (item, idx) {
      html += '<div class="doubt-list-row" data-doubt-open="' + idx + '" data-ui-anchor="doubt-atlas.open-assumptions-row">' +
        '<div>' + escHtml(item.statement) + '</div>' +
        '<div style="margin-top:3px">' +
        // IK-1058: 依存の広がりを計算できない前提は段のバッジではなくサーバの事実文。
        (item.load_note
          ? '<span class="doubt-muted" style="display:inline-block;margin-right:6px" data-doubt-load-note="1">' + escHtml(item.load_note) + '</span>'
          : '<span class="doubt-badge">' + escHtml(fieldLabel(fs, "load", "依存の広がり")) + ': ' + escHtml(LOAD_LABELS[item.load_level] || item.load_level) + '</span>') +
        '<span class="doubt-badge">' + escHtml(fieldLabel(fs, "verification", "検証")) + ': ' + escHtml(STATUS_LABELS[item.verification_status] || item.verification_status) +
        (item.scope_count_is_zero ? '（スコープの記帳なし）' : '') + '</span>' +
        (item.challenge_count_label ? '<span class="doubt-badge">疑義: ' + escHtml(item.challenge_count_label) + '</span>' : '') +
        // IK-1121: 提案の進み具合（完了・未完了）の語はサーバの verification_proposal_label。
        (item.has_verification_proposal ? '<span class="doubt-badge">' + escHtml(item.verification_proposal_label || "検証提案あり") + '</span>' : '') +
        (item.has_naive_signal ? '<span class="doubt-badge">学習者の問いあり</span>' : '') +
        // SL-1/SL-3: 覆る条件・到達可能性・支持線（すべて事実の段階表示。数値は出さない）。
        (item.has_falsification_condition
          ? '<span class="doubt-badge">覆る条件: あり</span>'
          : '<span class="doubt-muted" style="display:inline-block;margin-right:6px">覆る条件: なし</span>') +
        // IK-1120: この欄は覆る条件の到達可能性（台帳の検証提案の到達可能性とは別の量 — 欄名はサーバ）。
        (item.reachability_summary
          ? '<span class="doubt-badge">' + escHtml(fieldLabel(fs, "falsification_reachability", "覆る条件の到達可能性")) + ': ' + escHtml(REACHABILITY_LABELS[item.reachability_summary] || item.reachability_summary) + '</span>'
          : '<span class="doubt-muted" style="display:inline-block;margin-right:6px">' + escHtml(fieldLabel(fs, "falsification_reachability", "覆る条件の到達可能性")) + ': 記録なし</span>') +
        (item.support_line_level
          ? '<span class="doubt-badge">' + escHtml(fieldLabel(fs, "support_line", "支持")) + ': ' + escHtml(SUPPORT_LEVEL_BADGE_LABELS[item.support_line_level] || item.support_line_level) + '</span>'
          : '<span class="doubt-muted" style="display:inline-block;margin-right:6px">' + escHtml(fieldLabel(fs, "support_line", "支持")) + ': 未算出</span>') +
        '</div></div>';
    });
    host.innerHTML = html;
    Array.prototype.forEach.call(host.querySelectorAll("[data-doubt-open]"), function (row) {
      row.addEventListener("click", function () {
        var item = items[Number(row.getAttribute("data-doubt-open"))];
        if (!item) return;
        var detail = document.getElementById("doubt-atlas-detail");
        detail.innerHTML = '<h5 style="font-size:13px;margin:0 0 6px">' + escHtml(item.statement) + '</h5>';
        renderNodeLedgerSection(detail, item.target_type, item.target_id, item.document_id || "");
      });
    });
  }

  // ── D3-4: 保存済み反実仮想セッション一覧 ──────────────────────────────
  function loadCfSessions() {
    apiFetch("/admin/doubt/counterfactual/sessions?course_id=" + encodeURIComponent(tabState.courseId))
      .then(function (res) { return res.json(); })
      .then(function (data) {
        var host = document.getElementById("doubt-cf-sessions");
        if (!host) return;
        var items = (data && data.items) || [];
        if (!items.length) {
          host.innerHTML = '<p class="doubt-muted">保存済みセッションはありません。</p>';
          return;
        }
        var html = "";
        items.forEach(function (s) {
          var collapsed = (s.collapsed_subgraph && s.collapsed_subgraph.node_ids) || [];
          var indeterminate = (s.indeterminate_subgraph && s.indeterminate_subgraph.node_ids) || [];
          html += '<div class="doubt-card">' +
            '<div><span class="doubt-badge">' + escHtml(s.shared_scope_label || s.shared_scope) + '</span>' +
            '<span class="doubt-badge">作成: ' + escHtml(s.owner_name || "") + '</span></div>' +
            (s.notes ? '<p class="doubt-fact">' + escHtml(s.notes) + '</p>' : '') +
            '<p class="doubt-muted">この前提に依存する範囲: ' + collapsed.length + ' ノード / 両者に依存（判定不能）: ' +
            indeterminate.length + ' ノード</p>' +
            '</div>';
        });
        host.innerHTML = html;
      })
      .catch(function () { /* keep */ });
  }

  // ── 公開 API ─────────────────────────────────────────────────────────
  window.DoubtAtlas = {
    renderNodeLedgerSection: renderNodeLedgerSection,
    getOpenLedgerTarget: getOpenLedgerTarget,
    initTab: initTab,
    counterfactualToolbarHtml: counterfactualToolbarHtml,
    bindCounterfactualToolbar: bindCounterfactualToolbar,
    isCounterfactualActive: isCounterfactualActive,
    toggleCounterfactualNode: toggleCounterfactualNode,
    resetCounterfactual: resetCounterfactual,
  };
})();
