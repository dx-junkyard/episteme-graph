// discuss モード（「論文と話す」）Phase 2 — 開幕画面・着地画面・分岐チップの基盤。
//
// docs/features/discussion_mode_design.md §3.3（開幕）/ §3.5（着地・consolidation）を実装する。
// reconstruction.js と同型の自己完結 IIFE（自前 token()/apiFetch()/esc() ヘルパー、
// window 公開は1オブジェクトのみ）。app.js からの配線は最小限に留める:
//   - renderMaterialRegion() の discuss 分岐から renderOpening(body, courseId) を呼ぶ
//   - sendMessage() 成功パスから notifyActivity() を呼ぶ（無活動タイムアウト用）
//   - selectTopic() の discuss→通常トピック遷移直後に maybeShowLanding(courseId, "topic_switch")
//   - discuss バーの「議論を終える」ボタンから maybeShowLanding(courseId, "explicit")
//   - initApp() から Discuss.init({getActiveCourseId}) で現在コースの getter を注入
//     （着地判定のコース一致ガードに使う。未注入でも後方互換で動く）
//   - switchCourse() / logout / 401 失効時に Discuss.reset() を呼ぶ（旧コースの
//     discuss 内部状態＝無活動タイマー・往復回数・ctx.courseId を持ち越さない）
//
// 開幕・着地とも非LLM・既存 API の束ねのみ（DM8）。数値・件数・網羅率は出さない（DM6）。
// explore（コース逸脱時の内部語彙）に使われる語はここでは使わない（DM5）。
//
// 開幕画面の区画は**主語ごとに固定**する（docs/features/discuss_opening_authoring_design.md
// §2 / §3、Phase 0 + 0b）: 教員（このコースで議論したいこと）/ 論文（答えようとした問い・
// 主張・確かめていないこと）/ システム（まだ確認できていないところ = 解析が裏付けを取れて
// いない箇所）/ AI の推測（別の見方。出所ラベル必須）。混ぜて1区画に積まない。
// 「議論のきっかけ」（同 §7、Phase 3）は主語=論文の区画だが、他と違い投影ではなく
// **教員が承認した**素材の配信で、承認済みが無ければ区画ごと出ない（OA4）。
// 一度に並べるのは少数で、残りは同じ画面の「くわしく見る」から到達できる
// （この画面から到達できない情報は作らない, OA7）。原文の要約・和訳はしない（DM8）。
(function () {
  "use strict";

  var API = "/api";
  // discuss モードの予約疑似トピック（app.js の DISCUSS_TOPIC_ID と同じ値）。
  // モジュールを自己完結させるため、意図的に値を複製している。
  var DISCUSS_TOPIC_ID = "_discussion";

  var INACTIVITY_MS = 15 * 60 * 1000; // 無活動タイムアウト（トリガー③）
  var SUPPRESS_MS = 10 * 60 * 1000;   // 直近表示済みの抑制窓（うるさくしない）

  // 会話コンテキスト。既定はコース文脈（従来どおり）。コーパス回遊層（Phase B、
  // docs/features/corpus_roaming_design.md §5）の document 直付け議論では kind が
  // "document" になり、開幕画面の取得口と送信口だけが切り替わる。
  var ctx = { courseId: "", kind: "course", documentId: "", onAsk: null, onSeed: null };
  var turnCount = 0;
  var lastShownAt = 0;
  var inactivityTimer = null;

  // app.js からの DI（任意）。現在アプリが表示しているコース ID を読めるようにする
  // getter。未注入（null）のときは従来どおり（コース一致チェックをスキップ）動作する
  // 後方互換フォールバック。
  var getActiveCourseId = null;

  // 理解サイクル Phase 1（docs/features/understanding_cycle_design.md §5.3）: 精読モードの
  // 状態は localStorage 側（app.js）が正本。discuss.js からは直接 localStorage を触らず、
  // この DI 経由でだけ読む（未注入なら常に off 扱いの後方互換）。
  var isPrecisionReadingFn = null;

  function init(opts) {
    opts = opts || {};
    getActiveCourseId = (typeof opts.getActiveCourseId === "function") ? opts.getActiveCourseId : null;
    isPrecisionReadingFn = (typeof opts.isPrecisionReading === "function") ? opts.isPrecisionReading : null;
  }

  var openingCache = { courseId: "", data: null };
  // 精読モードで予想の欄を自動で開いた文脈（第 23 波 F3。描き直しのたびに開き直さない）。
  var predictAutoOpenedFor = "";
  var openingReqSeq = 0;

  function token() {
    return localStorage.getItem("eg_token") || null;
  }

  async function apiFetch(path, opts) {
    opts = opts || {};
    var headers = Object.assign({ "Content-Type": "application/json" }, opts.headers || {});
    var t = token();
    if (t) headers["Authorization"] = "Bearer " + t;
    return fetch(API + path, Object.assign({}, opts, { headers: headers }));
  }

  // 引用符も含めてエスケープする。本文（テキストノード）では &quot; / &#39; がそのまま
  // 引用符として表示されるので見た目は変わらず、`data-discuss-ask="…"` のような属性値に
  // 論文原文・生成文をそのまま埋める箇所での属性の破れ（値の外へ抜ける事故）を防ぐ。
  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  // discuss 観測基盤（docs/features/discuss_observation_design.md §3）: UI イベントの
  // fire-and-forget 送信。await しない・失敗は握りつぶす（DO6）。レスポンス
  // （{recorded:n}）は学習者に見せないため中身を読まない・DOM にも出さない（DO3）。
  // コーパス回遊層の document 直付け議論では ctx.courseId が空のため、この経路からは
  // 何も送らない（観測イベントは course_id をキーに持つ計器で、document 直付けの
  // 語彙はサーバ側の実装マター — corpus_roaming_design.md §5.5）。
  function sendDiscussMetric(event, payload) {
    if (ctx.kind === "document") return;
    if (!ctx.courseId) return;
    apiFetch("/learning/discuss/metric-events", {
      method: "POST",
      body: JSON.stringify({
        events: [{ event: event, course_id: ctx.courseId, payload: payload || {} }],
      }),
    }).catch(function () { /* fire-and-forget: 失敗は無視 (DO6) */ });
  }

  // 開幕画面は #material-body の data-discuss-active="true" であるあいだだけ有効な
  // コンテキストとみなす（app.js の renderMaterialRegion が discuss モード判定のたびに
  // 同期でこの属性をセットする。学習UI再編で表示専用だった #material-here を廃止した
  // ため、不可視の合図として data 属性へ移した）。非同期応答が戻ったときに、既に
  // トピック切替済みなら教材区画を上書きしない（新規APIを増やさず既存 DOM の合図だけで
  // 遅延応答を破棄する）。
  function stillInDiscussContext() {
    var body = document.getElementById("material-body");
    return !!body && body.dataset.discussActive === "true";
  }

  // ── 会話コンテキストの正規化（コーパス回遊層 Phase B, corpus_roaming_design.md §5）──
  // renderOpening の第2引数は、従来どおりの courseId 文字列（コース文脈。挙動は完全に
  // 不変）か、{ documentId, onAsk?, onSeed? } の文脈オブジェクト（document 直付け）。
  // 取得口の組み立てをここ一箇所に閉じ込め、他所で分岐を増やさない。
  function normalizeOpeningContext(arg) {
    if (arg && typeof arg === "object") {
      var docId = String(arg.documentId || "");
      return {
        kind: "document",
        courseId: "",
        documentId: docId,
        // キャッシュ・重複計測用のキー。センチネル course_id はサーバ側の正本
        // （backend/core/discuss/context.py）だけが組み立てる — ここでは作らない。
        key: docId ? "document:" + docId : "",
        openingPath: "/learning/documents/" + encodeURIComponent(docId) + "/discuss/opening",
        onAsk: typeof arg.onAsk === "function" ? arg.onAsk : null,
        onSeed: typeof arg.onSeed === "function" ? arg.onSeed : null,
      };
    }
    var cid = arg || "";
    return {
      kind: "course",
      courseId: cid,
      documentId: "",
      key: cid,
      openingPath: "/learning/courses/" + encodeURIComponent(cid) + "/discuss/opening",
      onAsk: null,
      onSeed: null,
    };
  }

  // document 直付けの文脈から抜ける（コーパス回遊層が議論ビューを閉じたとき）。
  // コース側の状態（ctx.courseId・往復回数・無活動タイマー）には触らない — 回遊の
  // 閲覧が、進行中のコース discuss セッションを終わらせないため（CR2）。
  function exitDocumentContext() {
    if (ctx.kind !== "document") return;
    ctx.kind = "course";
    ctx.documentId = "";
    ctx.onAsk = null;
    ctx.onSeed = null;
  }

  // 非同期応答が戻った時点でも、まだ同じ開幕画面が生きているか。コース文脈は従来どおり
  // #material-body の合図を見る。document 文脈では呼び出し側（corpus-sea.js）が
  // 差し込んだ容器そのものに合図が立っているかを見る。
  function stillInOpeningContext(containerEl) {
    if (ctx.kind === "document") {
      return !!containerEl && containerEl.getAttribute("data-discuss-active") === "true" &&
        !!containerEl.parentNode;
    }
    return stillInDiscussContext();
  }

  // ── 理解サイクル Phase 1（OPEN / ELICIT / DIFF, docs/features/understanding_cycle_design.md
  // §5.1〜§5.3）───────────────────────────────────────────────────────
  // opening DTO の任意フィールド data.intention（{carryover, has_motive}）を読み、
  // 初回の動機記録・持ち越し問いへの再訪・（精読モード時のみ既定表示の）予想してから
  // 開くを描画する。すべて非LLM・既存 API の束ねのみ（UC8）。数値は出さない（UC9）。
  // AI が要約や差分候補を作ることはしない — 動機・予想・回答はすべて本人の逐語のまま
  // 送る（裁定 §1-1）。

  function isPrecisionReadingOn() {
    return !!(isPrecisionReadingFn && ctx.courseId && isPrecisionReadingFn(ctx.courseId));
  }

  async function postCycleIntention(body) {
    try {
      var res = await apiFetch(
        "/learning/courses/" + encodeURIComponent(ctx.courseId) + "/cycle/intention",
        { method: "POST", body: JSON.stringify(body) }
      );
      if (!res.ok) return null;
      return await res.json();
    } catch (e) {
      return null;
    }
  }

  // 第 23 波 F1: 保存の成否で事実文を変える共通の作法（書き置き saveLeaveNote と同じ）。
  // 失敗したら書いた文章を消さず、押したボタンを戻し、その場に事実文を1行出す。
  // 以前は持ち越し・開いた動機・予想・予想との違いの4か所が応答を見ずに
  // 「記録しました」「残しました」と出していた（失敗でも成功と表示）。
  var SAVE_FAILED_FACT = "保存できませんでした。入力はそのまま残しています。";

  function showSaveFailed(host, btn) {
    if (btn) btn.disabled = false;
    if (!host) return;
    var err = host.querySelector(".discuss-landing-reflect-error");
    if (!err) {
      err = document.createElement("div");
      err.className = "discuss-landing-reflect-error";
      host.appendChild(err);
    }
    err.textContent = SAVE_FAILED_FACT;
  }

  // 保存が成功したら開幕データのキャッシュを捨てる。次回の開幕取得で最新の
  // intention 状態（動機記録済み・持ち越し更新後）から組み立て直させるため
  // （古い DTO を再描画しない）。
  function invalidateOpeningCache() {
    openingCache = { courseId: "", data: null };
  }

  // 並置 DIFF（v1）: 判定・採点はしない（UC2）。左に本人の逐語、右に
  // paper_skeleton / thesis の骨格（既に投影済みのフィールドを再利用）。
  function cycleDiffHtml(docs, predictionText) {
    var html = '<div class="cycle-diff">';
    (docs || []).forEach(function (doc) {
      var thesis = (doc && doc.thesis) || {};
      var right = [thesis.central_question, thesis.central_thesis_text]
        .filter(Boolean).join(" ／ ");
      html += '<div class="cycle-diff-row">';
      if (docs.length > 1 && doc.title) {
        html += '<div class="cycle-diff-doc-title">' + esc(doc.title) + '</div>';
      }
      html += '<div class="cycle-diff-col">';
      html += '<div class="cycle-diff-hd">あなたの予想</div>';
      html += '<div class="cycle-diff-body">' + esc(predictionText || "") + '</div>';
      html += '</div>';
      html += '<div class="cycle-diff-col">';
      // 第 23 波 F3（出所の正直さ）: 右列は論文の原文ではなく解析で再構成した文。
      // 文言は開幕の論文カード（core/discuss/opening.py の「解析で再構成した文」）と揃える。
      html += '<div class="cycle-diff-hd">論文の骨格（解析で再構成した文）</div>';
      html += '<div class="cycle-diff-body">' +
        (right ? esc(right) : 'まだ整理されていません') + '</div>';
      html += '</div>';
      html += '</div>';
    });
    html += '</div>';
    return html;
  }

  // REVISIT（再回答）成功後: 前回からの変化を最大3件の事実文として表示する
  // （件数・k は出さない。バックエンドが返した facts をそのまま列挙するだけ）。
  function renderCycleRevisitFacts(facts) {
    var block = document.getElementById("cycle-carryover-block");
    if (!block) return;
    var html = '<div class="discuss-landing-card-done">記録しました。</div>';
    if (facts && facts.length) {
      html += '<div class="cycle-facts">';
      html += '<div class="discuss-section-sub">前回からの変化</div>';
      facts.forEach(function (f) { html += '<div class="cycle-fact-item">' + esc(f) + '</div>'; });
      html += '</div>';
    }
    block.innerHTML = html;
  }

  // REVISIT の保存失敗時: 本人が書いた文章を消さない（P4 の趣旨、saveReflection と同型）。
  function showCycleRevisitError() {
    var block = document.getElementById("cycle-carryover-block");
    if (!block) return;
    var err = block.querySelector(".cycle-revisit-error");
    if (!err) {
      err = document.createElement("div");
      err.className = "cycle-revisit-error discuss-landing-reflect-error";
      block.appendChild(err);
    }
    err.textContent = "保存できませんでした。入力はそのまま残しています。";
  }

  function renderCycleDiff(docs, predictionText) {
    var diffArea = document.getElementById("cycle-diff-area");
    if (!diffArea) return;
    var html = cycleDiffHtml(docs, predictionText);
    html += '<div class="discuss-section-sub">予想と何が違いましたか？（任意）</div>';
    html += '<textarea class="cycle-textarea" id="cycle-diff-reflect-input" rows="2" ' +
      'placeholder="予想と何が違いましたか？（任意）"></textarea>';
    html += '<div class="cycle-disclosure-slot" id="cycle-diff-disclosure"></div>';
    html += '<div class="discuss-landing-card-actions">';
    html += '<button type="button" class="discuss-landing-card-btn" id="cycle-diff-reflect-save">残す</button>';
    html += '<button type="button" class="discuss-landing-card-btn secondary" ' +
      'id="cycle-diff-ask-ai-btn">AIに違いの観点を出してもらう</button>';
    html += '</div>';
    diffArea.innerHTML = html;
    diffArea.hidden = false;
    // 外部 AI 転送の常設事実文（DA2）: 「AIに違いの観点を出してもらう」の近傍に1行。
    // 第 2 波 V3': 入力欄の直下の担体に入れる（区画の先頭に割り込ませない）。
    // 予想の欄（外側）に同じ事実文が既に出ていれば重ねて出さない（1 回だけ）。
    var diffNoteSlot = document.getElementById("cycle-diff-disclosure");
    var predictNoteSlotForDiff = document.getElementById("cycle-predict-disclosure");
    var predictHasNote = !!(predictNoteSlotForDiff && diffArea.parentNode &&
      predictNoteSlotForDiff.parentNode === diffArea.parentNode);
    if (window.DisclosureNote && diffNoteSlot && !predictHasNote) {
      window.DisclosureNote.mount(diffNoteSlot, "learning_chat");
    }
    sendDiscussMetric("cycle_diff_viewed", {});
    var saveBtn = document.getElementById("cycle-diff-reflect-save");
    if (saveBtn) {
      saveBtn.addEventListener("click", async function () {
        var input = document.getElementById("cycle-diff-reflect-input");
        var text = input ? (input.value || "").trim() : "";
        if (!text) return;
        saveBtn.disabled = true;
        // UPDATE: 既存の discuss reflection API をそのまま使う（新 API を作らない）。
        var saved = false;
        try {
          var res = await apiFetch(
            "/learning/courses/" + encodeURIComponent(ctx.courseId) + "/discuss/reflection",
            { method: "POST", body: JSON.stringify({ text: text }) }
          );
          saved = !!(res && res.ok);
        } catch (e) { saved = false; }
        if (!saved) {
          showSaveFailed(diffArea, saveBtn);
          return;
        }
        diffArea.innerHTML = '<div class="discuss-landing-card-done">残しました。</div>';
      });
    }
    // 理解サイクル Phase 2（AI Diff モード, 設計書 §8）: 予想と論文・出典の差分の
    // 観点候補を仮説文体で出してもらう。既存 learning_chat の1コール地点に
    // cycle_mode="diff" を添えて相乗りする（新エンドポイントを作らない）。
    var askAiBtn = document.getElementById("cycle-diff-ask-ai-btn");
    if (askAiBtn) {
      askAiBtn.addEventListener("click", function () {
        if (askAiBtn.disabled || typeof window.sendPrompt !== "function") return;
        askAiBtn.disabled = true;
        var pText = (predictionText || "").slice(0, 200);
        window.sendPrompt(
          "私の予想は『" + pText + "』でした。論文の内容と、どこが違いうるか観点を挙げてください。",
          { cycle_mode: "diff" }
        );
        setTimeout(function () { askAiBtn.disabled = false; }, 3000);
      });
    }
  }

  // ELICIT（精読モード時のみ既定表示。off でも小さなリンクから入れる, §5.3）。
  function openCyclePredictArea() {
    var area = document.getElementById("cycle-predict-area");
    if (!area || !area.hidden) return;
    var docs = (openingCache.data && Array.isArray(openingCache.data.documents))
      ? openingCache.data.documents : [];
    // 構造の降下路（SD6 宣言された留保, structure_descent_design.md §3）: 出し惜しみが
    // 働く opt-in 枠には宣言一行を常設する（静的文字列のみ。既存の文言・プロンプト・
    // ボタンは非改変）。
    // 第 23 波・第 2 波 V3': 枠の宣言 → 問い（見出し）→ 対象の論文（補足）→ 入力 → 送り先の
    // 事実文（入力欄の直下に 1 回）→ 操作、の順に階層を付ける。
    var html = '<div class="elicit-declaration">いまは答えを配らない対話です</div>';
    html += '<div class="discuss-section-hd cycle-predict-question">この論文は何を示すと思いますか？</div>';
    if (docs.length) {
      html += '<ul class="cycle-predict-doc-list">';
      docs.forEach(function (doc) { html += '<li>' + esc(doc.title || "") + '</li>'; });
      html += '</ul>';
    }
    html += '<textarea class="cycle-textarea" id="cycle-predict-input" rows="2" ' +
      'placeholder="この論文は何を示すと思いますか？"></textarea>';
    html += '<div class="cycle-disclosure-slot" id="cycle-predict-disclosure"></div>';
    html += '<div class="discuss-landing-card-actions">';
    html += '<button type="button" class="discuss-landing-card-btn" id="cycle-predict-save">予想を記録して開く</button>';
    html += '<button type="button" class="discuss-landing-card-btn secondary" id="cycle-predict-skip">そのまま開く</button>';
    html += '</div>';
    html += '<button type="button" class="cycle-predict-link" ' +
      'id="cycle-elicit-ask-btn">AIから問いをもらう</button>';
    html += '<div class="cycle-diff-area" id="cycle-diff-area" hidden></div>';
    area.innerHTML = html;
    area.hidden = false;
    // 外部 AI 転送の常設事実文（docs/features/disclosure_axes_design.md, DA2）: この枠には
    // AI に問い・観点を求めるボタンがあるので、入力欄のそばに1行置く（文言はサーバが
    // 正本・取得できなければ何も描かない fail-soft）。同意ボタンは作らない（DA5）。
    // 第 2 波 V3': 枠の先頭ではなく入力欄の直下の担体に入れる（問いの前に割り込ませない）。
    var predictNoteSlot = document.getElementById("cycle-predict-disclosure");
    if (window.DisclosureNote && predictNoteSlot) window.DisclosureNote.mount(predictNoteSlot, "learning_chat");
    // 理解サイクル Phase 2（AI Elicit モード, 設計書 §8）: 答えを提示せず、予測を立てる
    // ための問いを一つだけもらう。既存 learning_chat の1コール地点に
    // cycle_mode="elicit" を添えて相乗りする（新エンドポイントを作らない）。
    var elicitBtn = document.getElementById("cycle-elicit-ask-btn");
    if (elicitBtn) {
      elicitBtn.addEventListener("click", function () {
        if (elicitBtn.disabled || typeof window.sendPrompt !== "function") return;
        elicitBtn.disabled = true;
        window.sendPrompt(
          "予想を立てる前に、考えるための問いを一つください。",
          { cycle_mode: "elicit" }
        );
        setTimeout(function () { elicitBtn.disabled = false; }, 3000);
      });
    }
    var skipBtn = document.getElementById("cycle-predict-skip");
    if (skipBtn) {
      skipBtn.addEventListener("click", function () {
        area.hidden = true;
        area.innerHTML = "";
      });
    }
    var saveBtn = document.getElementById("cycle-predict-save");
    if (saveBtn) {
      saveBtn.addEventListener("click", async function () {
        var predictInput = document.getElementById("cycle-predict-input");
        var predictionText = predictInput ? (predictInput.value || "").trim() : "";
        var motiveInput = document.getElementById("cycle-motive-input");
        var motiveText = motiveInput ? (motiveInput.value || "").trim() : "";
        if (!predictionText && !motiveText) {
          if (predictInput) predictInput.focus();
          return;
        }
        saveBtn.disabled = true;
        // 動機（空可・そのままの値。予想のみのときの穴埋め文言は作らない）+ 予想を
        // 同じ intention 行に同居させる（行を増やさない, §5.3）。
        var saved = await postCycleIntention({
          role: "opening_motive", text: motiveText, prediction: { text: predictionText },
        });
        if (!saved) {
          showSaveFailed(area, saveBtn);
          return;
        }
        sendDiscussMetric("cycle_prediction_saved", {});
        invalidateOpeningCache();
        renderCycleDiff(docs, predictionText);
      });
    }
  }

  function renderCycleMotiveBlock() {
    var precisionOn = isPrecisionReadingOn();
    var html = '<div class="cycle-opening-block" id="cycle-motive-block"' +
      (precisionOn ? ' data-cycle-predict-autoopen="1"' : '') + '>';
    html += '<div class="discuss-section-hd">この論文を、なぜ今開きましたか？</div>';
    html += '<textarea class="cycle-textarea" id="cycle-motive-input" rows="2" ' +
      'placeholder="任意・書かなくても進めます"></textarea>';
    html += '<div class="discuss-landing-card-actions">';
    html += '<button type="button" class="discuss-landing-card-btn" data-cycle-motive-save>記録する</button>';
    if (precisionOn) {
      html += '<button type="button" class="discuss-landing-card-btn secondary" data-cycle-predict-open>予想してから開く</button>';
    }
    html += '</div>';
    if (!precisionOn) {
      html += '<button type="button" class="cycle-predict-link" data-cycle-predict-open>予想してから開く</button>';
    }
    html += '<div class="cycle-predict-area" id="cycle-predict-area" hidden></div>';
    html += '</div>';
    return html;
  }

  function renderCycleCarryoverBlock(carryover) {
    var tid = esc(carryover.trace_id);
    var html = '<div class="cycle-opening-block cycle-carryover" id="cycle-carryover-block">';
    html += '<div class="discuss-section-hd">前回、この問いを残しました</div>';
    html += '<div class="discuss-claim-text">' + esc(carryover.text || "") + '</div>';
    html += '<div class="discuss-section-sub">いまならどう考えますか？（任意）</div>';
    html += '<textarea class="cycle-textarea" id="cycle-revisit-input" rows="2" ' +
      'placeholder="いまならどう考えますか？（任意）"></textarea>';
    html += '<div class="discuss-landing-card-actions">';
    html += '<button type="button" class="discuss-landing-card-btn" data-cycle-revisit-save="' + tid + '">書いて進む</button>';
    html += '<button type="button" class="discuss-landing-card-btn secondary" data-cycle-revisit-skip>そのまま進む</button>';
    html += '</div>';
    // 第 23 波 F3: 精読モード ON のときは、持ち越しの問いがある開幕でも予想の導線を出す
    // （問いを二つ重ねないよう、ここでは自動で開かずボタンだけ置く — §5.1/§5.2）。
    if (isPrecisionReadingOn()) {
      html += '<button type="button" class="discuss-landing-card-btn secondary" data-cycle-predict-open>予想してから開く</button>';
      html += '<div class="cycle-predict-area" id="cycle-predict-area" hidden></div>';
    }
    html += '</div>';
    return html;
  }

  // 第 23 波 F3: 精読モード ON で、動機を記録済み・持ち越しの問いも無い開幕（2回目以降）
  // に出す予想の区画。以前はこの組み合わせで何も描かず、ON が初回にしか効かなかった。
  // 動機の入力は初回だけなので、ここには置かない。
  function renderCyclePredictOnlyBlock() {
    var html = '<div class="cycle-opening-block" id="cycle-predict-block" data-cycle-predict-autoopen="1">';
    html += '<button type="button" class="cycle-predict-link" data-cycle-predict-open>予想してから開く</button>';
    html += '<div class="cycle-predict-area" id="cycle-predict-area" hidden></div>';
    html += '</div>';
    return html;
  }

  // opening DTO の data.intention を読み、初回動機／持ち越し再訪のいずれかを描画する
  // （両方同時には出さない・二問目は出さない, §5.1/§5.2）。intention フィールド自体が
  // 無い場合は何も描画しない（fail-open: 旧 DTO・未対応環境でも壊れない）。
  function renderCycleOpeningSection(data) {
    var intention = data && data.intention;
    if (!intention) return "";
    if (intention.carryover) return renderCycleCarryoverBlock(intention.carryover);
    if (intention.has_motive === false) return renderCycleMotiveBlock();
    // UC1: 精読モードは opt-in。OFF なら従来どおり何も描かない（既定の読書体験を変えない）。
    if (isPrecisionReadingOn()) return renderCyclePredictOnlyBlock();
    return "";
  }

  // ── 開幕画面（§3.3）─────────────────────────────────────────────────

  // 起点となる定型質問。押すとこの文がそのまま送信される（bindOpeningEvents）。
  function askText(label) {
    return "「" + label + "」について、この論文での位置づけと根拠を教えてください。";
  }

  // 構造帰属（Structure-Anchored Questions, 経路A = 明示アンカー）の element_type 語彙。
  // 正本の対応表は backend/core/structure_anchor/schema.py::ELEMENT_TYPE_TO_ANCHOR_TYPE。
  // app.js の materialAnchorElementType と同じ規約に揃える — 数式だけ専用語彙
  // ("formula" → anchor_type "equation") があり、claim / stage には対応語彙が無いので
  // backend 側の既定フォールバック（"concept"）に委ねる（backend/core は変更しない）。
  function anchorElementType(kind) {
    return kind === "equation" ? "formula" : "concept";
  }

  // 開幕画面のチップ・ノードが指す元要素（{id, kind, label}）。id を持たないもの
  // （agent が合成した文・定型文・教員の入力）にはアンカーを付けない — 実在しない
  // 要素 id を捏造しない。DTO の items[] は type ("claim" | "equation") を持つ。
  function itemRef(item, kind) {
    if (!item || !item.id) return null;
    return { id: item.id, kind: item.type || kind || "", label: item.label || "" };
  }

  // 送信時に structure_anchor 経路A（learner_selected）へ渡す属性。無ければ空文字。
  function anchorAttrs(ref) {
    if (!ref || !ref.id) return "";
    return ' data-discuss-el-id="' + esc(ref.id) + '"' +
      ' data-discuss-el-type="' + esc(anchorElementType(ref.kind)) + '"' +
      ' data-discuss-el-label="' + esc(ref.label || ref.id) + '"';
  }

  function discussChip(label, ref) {
    if (!label) return "";
    return '<button type="button" class="discuss-chip" data-discuss-ask="' + esc(askText(label)) + '"' +
      anchorAttrs(ref) + '>' + esc(label) + '</button>';
  }

  // 中心命題は「押すもの」ではなく「読むもの」として出す（claim の label は論文原文
  // ＝長い1文になりうるため、チップに詰めると読めない）。本文は CSS で3行に抑え、
  // 全文は明示操作で開く。行動（質問開始）は下のボタンに分離する。
  // 原文を要約・和訳して出すことはしない（開幕画面は非LLM・既存成果の投影のみ, DM8）。
  var CLAIM_CLAMP_HINT_CHARS = 60;

  function claimBlockHtml(item) {
    var label = (item && item.label) || "";
    if (!label) return "";
    var html = '<div class="discuss-claim">';
    html += '<div class="discuss-claim-text">' + esc(label) + '</div>';
    html += '<div class="discuss-claim-actions">';
    html += '<button type="button" class="discuss-claim-ask" data-discuss-ask="' +
      esc(askText(label)) + '"' + anchorAttrs(itemRef(item, "claim")) + '>この主張について聞く</button>';
    if (label.length > CLAIM_CLAMP_HINT_CHARS) {
      html += '<button type="button" class="discuss-claim-more" data-discuss-expand="1">全文を見る</button>';
    }
    html += '</div></div>';
    return html;
  }

  // 支持構造（前提 / 導出の核 / 訂正の源 …）は A層の分類語彙で、閉じた状態では
  // 専門用語の縦積みにしか見えない。区画ごとに details を開かず、1つに畳んでおく。
  // entries[]（agent が合成した1文）があればそれを本文として読ませ、無い場合だけ
  // 従来の参照チップ（items[]）へ縮退する。
  function renderSupportDetails(sections) {
    var usable = (sections || []).filter(function (sec) {
      if (!sec) return false;
      var hasEntries = Array.isArray(sec.entries) && sec.entries.length > 0;
      var hasItems = Array.isArray(sec.items) && sec.items.length > 0;
      return hasEntries || hasItems;
    });
    if (!usable.length) return "";
    var html = '<details class="discuss-support-section discuss-support-details">';
    html += '<summary>支持構造をくわしく見る</summary>';
    usable.forEach(function (sec) {
      html += '<div class="discuss-support-group">';
      html += '<div class="discuss-support-group-hd">' + esc(sec.label || "") + '</div>';
      var entries = Array.isArray(sec.entries) ? sec.entries : [];
      if (entries.length) {
        entries.forEach(function (entry) { html += supportEntryHtml(entry); });
      } else {
        html += '<div class="discuss-chip-row">';
        sec.items.forEach(function (item) { html += discussChip(item && item.label, itemRef(item)); });
        html += '</div>';
      }
      html += '</div>';
    });
    html += '</details>';
    return html;
  }

  // 支持構造の1エントリ（agent が合成した1文 + その参照）。合成文があればそれを読ませ、
  // 参照はチップとして下に並べる（従来は claim の生ラベルのチップだけだった）。
  function supportEntryHtml(entry) {
    var text = (entry && entry.text) || "";
    var items = (entry && Array.isArray(entry.items)) ? entry.items : [];
    if (!text && !items.length) return "";
    var html = '<div class="discuss-support-entry">';
    if (text) html += '<div class="discuss-support-entry-text">' + esc(text) + '</div>';
    if (items.length) {
      html += '<div class="discuss-chip-row">';
      items.forEach(function (item) { html += discussChip(item && item.label, itemRef(item)); });
      html += '</div>';
    }
    html += '</div>';
    return html;
  }

  // 「この論文が答えようとした問い」（主語=論文）。thesis artifact の central_question /
  // paper_skeleton の paper_goal をそのまま出す（投影の是正 Phase 0。要約・和訳はしない）。
  function renderQuestionSection(doc) {
    var thesis = doc.thesis || {};
    var question = thesis.central_question || "";
    var goal = thesis.paper_goal || "";
    // IK-1013: 解析が問いを埋められなかった（生の "unknown"）ときは区画を出さず、
    // サーバの事実文 1 行だけを描く（文言はサーバ正本 central_question_note）。
    if (!question && !goal) {
      var unsettled = thesis.central_question_note || "";
      return unsettled
        ? '<div class="discuss-section-sub discuss-question-note" data-discuss-question-note>' + esc(unsettled) + '</div>'
        : "";
    }
    var html = '<div class="discuss-section discuss-section-question">';
    html += '<div class="discuss-section-hd">この論文が答えようとした問い</div>';
    html += '<div class="discuss-section-sub">ここから議論を始めると、話がつながります。</div>';
    if (question) {
      html += '<div class="discuss-claim">';
      html += '<div class="discuss-claim-text">' + esc(question) + '</div>';
      html += '<div class="discuss-claim-actions">';
      html += '<button type="button" class="discuss-claim-ask" data-discuss-ask="' +
        esc(askText(question)) + '">この問いから聞く</button>';
      html += '</div></div>';
    }
    if (!question && thesis.central_question_note) {
      html += '<div class="discuss-section-sub discuss-question-note" data-discuss-question-note>' +
        esc(thesis.central_question_note) + '</div>';
    }
    if (goal) {
      html += '<div class="discuss-section-sub discuss-paper-goal">この論文が目指したこと: ' +
        esc(goal) + '</div>';
    }
    html += '</div>';
    return html;
  }

  // 「論文の骨格（章の流れ）」（P0-9。主語=論文）。paper_skeleton の logical_blocks を
  // サーバがそのまま射影したものを出す（要約・和訳・並べ替えはしない）。
  //
  // なぜ出すのか: 構造化成果（claim / component）は論文の一部の章しか覆わないことが
  // あるのに対し、この骨格は第1章から最終章までを覆っている（調査A F-14）。
  // 「見えているのに届いていない」層をそのまま読めるようにするのが目的で、新しい
  // 単位を作ったわけではない。
  //
  // - block_type は A層の内部語彙なので、label / summary を主に見せて補助表示に留める。
  // - 開幕画面の一等地を長い一覧で埋めないよう、既定は畳んだ details にする（押せば
  //   同じ画面から到達できる = OA7）。
  // - 骨格が無い論文ではキー自体がサーバから来ないので、区画ごと出ない（催促しない）。
  function renderChapterSkeletonSection(doc) {
    var blocks = (doc && Array.isArray(doc.chapter_skeleton)) ? doc.chapter_skeleton : [];
    var usable = blocks.filter(function (b) {
      return b && (String(b.label || "").trim() || String(b.summary || "").trim());
    });
    if (!usable.length) return "";
    var html = '<details class="discuss-section discuss-section-chapters">';
    html += '<summary class="discuss-section-hd">論文の骨格（章の流れ）</summary>';
    html += '<div class="discuss-section-sub">この論文が、どんな順に組み立てられているかです。</div>';
    html += '<ol class="discuss-chapter-list">';
    usable.forEach(function (b) {
      var label = String(b.label || "").trim();
      var summary = String(b.summary || "").trim();
      var kind = String(b.block_type || "").trim();
      var titles = Array.isArray(b.section_titles) ? b.section_titles : [];
      html += '<li class="discuss-chapter-item">';
      if (label) html += '<span class="discuss-chapter-label">' + esc(label) + '</span>';
      if (kind) html += '<span class="discuss-chapter-type">' + esc(kind) + '</span>';
      if (summary) html += '<div class="discuss-chapter-summary">' + esc(summary) + '</div>';
      if (titles.length) {
        html += '<div class="discuss-chapter-sections">';
        titles.forEach(function (t) {
          html += '<span class="discuss-chapter-section">' + esc(String(t)) + '</span>';
        });
        html += '</div>';
      }
      html += '</li>';
    });
    html += '</ol>';
    if (doc && doc.chapter_skeleton_truncated) {
      html += '<div class="discuss-muted discuss-truncated-note">' +
        'この一覧は主要なものに絞って表示しています。</div>';
    }
    html += '</details>';
    return html;
  }

  function renderThesisSection(doc) {
    var thesis = doc.thesis;
    var html = '<div class="discuss-section discuss-section-thesis">';
    html += '<div class="discuss-section-hd">この論文の主張</div>';
    html += '<div class="discuss-section-sub">この論文がいちばん言いたいことです。</div>';
    if (thesis) {
      // 中心命題は agent が合成した1文（central_thesis_text）を優先して読ませる。
      // claim の生ラベル（論文原文）も従来どおり併記する（置き換えではなく併記）。
      if (thesis.central_thesis_text) {
        html += claimBlockHtml({ label: thesis.central_thesis_text });
      }
      var claims = Array.isArray(thesis.central_claims) ? thesis.central_claims : [];
      var equations = Array.isArray(thesis.central_equations) ? thesis.central_equations : [];
      claims.forEach(function (c) { html += claimBlockHtml(c); });
      if (equations.length) {
        html += '<div class="discuss-section-sub discuss-central-eq-hd">中心となる式</div>';
        html += '<div class="discuss-chip-row">';
        equations.forEach(function (e) { html += discussChip(e && e.label, itemRef(e, "equation")); });
        html += '</div>';
      }
    } else {
      html += '<div class="discuss-muted">この論文の中心命題はまだ整理されていません。</div>';
    }
    html += '</div>';
    return html;
  }

  // 「議論のきっかけ」（主語=論文）。ここだけは投影ではなく、解析結果をもとに生成され
  // **担当教員が承認した**素材（discussion_seeds）を出す
  // （docs/features/discuss_opening_authoring_design.md §2 / §7）。
  //  - 承認済みが1件も無ければ区画ごと出さない（Phase 0 の画面と同一・OA4）。
  //  - 署名（authored_by_label）はサーバが付ける文をそのまま出す。ここで文を作らない。
  //  - body は「立場を求める問い」そのものなので、**学習者の発話としては送らない**。
  //    送ってしまうと AI が発話タイプ別ルール1（質問には即答）でその問いに自分で
  //    答えきってしまい、係留（学習者が先に立場を述べ、AI が言い直す）が起動しない
  //    （discuss_dialogue_alignment_design.md §3-1）。押したら LLM を呼ばずに
  //    （DM8）アシスタント側の問いとしてチャット欄へ置き、学習者の入力を待つ
  //    （app.js の window.discussPostSeedPrompt）。観測は既存の
  //    opening_starter_clicked に相乗りする。
  //  - evidence_quote の照合先は A層が生成したテキスト（thesis 合成文・正規化済み
  //    statement・導出の理由文など）であって論文原文ではない。「論文の記述」と
  //    名乗らせない（出所の正直さ, OA7）。
  function renderDiscussionSeedsSection(doc) {
    var seeds = (doc && Array.isArray(doc.discussion_seeds)) ? doc.discussion_seeds : [];
    var usable = seeds.filter(function (s) { return s && s.body; });
    if (!usable.length) return "";
    var notice = "";
    usable.forEach(function (s) {
      if (!notice && s.authored_by_label) notice = s.authored_by_label;
    });
    var html = '<div class="discuss-section discuss-section-seeds">';
    html += '<div class="discuss-section-hd">議論のきっかけ</div>';
    html += '<div class="discuss-section-sub">立場を決めて答えると、そこから議論が進みます。</div>';
    usable.forEach(function (s) {
      html += '<div class="discuss-seed-item">';
      html += '<div class="discuss-seed-body">' + esc(s.body) + '</div>';
      if (s.evidence_quote) {
        html += '<div class="discuss-seed-quote">解析結果にもとづく記述: 『' + esc(s.evidence_quote) + '』</div>';
      }
      html += '<div class="discuss-claim-actions">';
      html += '<button type="button" class="discuss-claim-ask discuss-seed-ask" data-discuss-seed-ask="' +
        esc(s.body) + '">この問いから話す</button>';
      html += '</div></div>';
    });
    if (notice) {
      html += '<div class="discuss-attribution discuss-seed-attribution">' + esc(notice) + '</div>';
    }
    html += '</div>';
    return html;
  }

  // ── 図で見る（論文の図解, docs/features/paper_visual_explainer_design.md §10.2）────
  // 図（documents[].visual_plates = 承認済み + 出所ラベル付きの承認前）が在る論文だけに区画を出す。既定は閉じた
  // <details>（自動で開かない・PV9）。開いたときに共有レンダラ（paper-plates.js）で描き、
  // 「▶ 音声解説つきで再生」でスライド再生に入る。音声はキャッシュの配信 API を呼ぶだけで、
  // 無ければ字幕とタイマーで進む（PV8）。視聴は記録しない・ポーリングしない。
  // 取得先は学習者の音声 GET 2 本だけ（コースの開幕 / document 直付けの開幕）。
  function visualPlatesOf(doc) {
    var plates = (doc && Array.isArray(doc.visual_plates)) ? doc.visual_plates : [];
    return plates.filter(function (p) { return p && p.plate_id; });
  }

  function renderVisualPlatesSection(doc) {
    if (!window.PaperPlates) return "";
    var plates = visualPlatesOf(doc);
    if (!plates.length || !doc.document_id) return "";
    var docId = String(doc.document_id);
    var html = '<details class="discuss-section discuss-section-plates pp-entry" data-ui-anchor="discuss.visual-plates"' +
      ' data-discuss-plates-doc="' + esc(docId) + '">';
    html += '<summary class="discuss-section-hd">図で見る</summary>';
    html += '<div class="pp-entry-body">';
    html += '<div class="discuss-section-sub">この論文が何を問い、どう解き、何が分かったかを、図と音声解説でたどれます。</div>';
    // 承認前の図が混ざるときは、開く前にも分かるよう区画の頭に事実文を 1 行出す（文言はサーバの値）。
    var unreviewed = plates.filter(function (p) { return p.unreviewed_notice; });
    if (unreviewed.length) {
      html += '<div class="discuss-section-sub pp-entry-unreviewed">' + esc(String(unreviewed[0].unreviewed_notice)) + '</div>';
    }
    html += '<button type="button" class="pp-entry-play" data-ui-anchor="discuss.visual-plates-play"' +
      ' data-discuss-plates-play="' + esc(docId) + '">▶ 音声解説つきで再生</button>';
    html += renderVisualVideoEntry(doc, docId);
    html += '<div class="pp-entry-plates" data-discuss-plates-host></div>';
    html += '</div></details>';
    return html;
  }

  // ── 音声解説つきの動画（paper_visual_explainer_design.md §17.5）────────────────
  // 開幕 DTO の documents[].visual_video.available が true のときだけ「🎬 動画で見る」を出す。
  // 押したときに 1 回だけ取得し（Authorization が要るので fetch → blob → object URL）、全画面の
  // オーバーレイに <video controls> を出す。自動再生しない・視聴を記録しない・ポーリングしない。
  // 取得先は学習者の動画 GET 2 本だけ（コースの開幕 / document 直付けの開幕。音声の取得先と同じ判定）。
  var VIDEO_FETCH_FAILED = "動画を取得できませんでした。";
  var VIDEO_REVIEWED_ONLY_NOTE = "動画に入っているのは、教員が確認した図だけです。";

  function renderVisualVideoEntry(doc, docId) {
    var video = doc && doc.visual_video;
    if (!video || video.available !== true) return "";
    var html = '<div class="pv-video-entry">';
    html += '<button type="button" class="pp-entry-play pv-video-play" data-ui-anchor="discuss.visual-video-play"' +
      ' data-discuss-video-play="' + esc(docId) + '">🎬 動画で見る</button>';
    html += '<div class="discuss-section-sub pv-video-note">' + esc(VIDEO_REVIEWED_ONLY_NOTE) + '</div>';
    html += '<div class="discuss-section-sub pv-video-msg" data-discuss-video-msg hidden></div>';
    html += '</div>';
    return html;
  }

  function visualVideoPath(docId) {
    if (ctx.kind === "document") {
      return "/learning/documents/" + encodeURIComponent(ctx.documentId) + "/visual-video";
    }
    return "/learning/courses/" + encodeURIComponent(ctx.courseId) +
      "/documents/" + encodeURIComponent(docId) + "/visual-video";
  }

  var videoOverlay = { node: null, url: "", onKey: null, returnFocus: null };

  function closeVisualVideo() {
    var ov = videoOverlay;
    if (ov.onKey) document.removeEventListener("keydown", ov.onKey);
    if (ov.node) {
      var v = ov.node.querySelector("video");
      if (v) { try { v.pause(); } catch (e) { /* noop */ } v.removeAttribute("src"); }
      if (ov.node.parentNode) ov.node.parentNode.removeChild(ov.node);
    }
    if (ov.url) URL.revokeObjectURL(ov.url);
    var back = ov.returnFocus;
    videoOverlay = { node: null, url: "", onKey: null, returnFocus: null };
    if (back && typeof back.focus === "function") { try { back.focus(); } catch (e) { /* noop */ } }
  }

  function openVisualVideo(url, returnFocus) {
    closeVisualVideo();
    var node = document.createElement("div");
    node.className = "pv-video-overlay";
    node.setAttribute("role", "dialog");
    node.setAttribute("aria-modal", "true");
    node.setAttribute("aria-label", "音声解説つきの動画");
    var frame = document.createElement("div");
    frame.className = "pv-video-frame";
    var head = document.createElement("div");
    head.className = "pv-video-head";
    var title = document.createElement("span");
    title.className = "pv-video-title";
    title.textContent = "音声解説つきの動画";
    var closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "pv-video-close";
    closeBtn.textContent = "閉じる";
    closeBtn.addEventListener("click", closeVisualVideo);
    head.appendChild(title);
    head.appendChild(closeBtn);
    var video = document.createElement("video");
    video.className = "pv-video-player";
    video.controls = true;
    video.autoplay = false;
    video.preload = "metadata";
    video.setAttribute("playsinline", "");
    video.src = url;
    frame.appendChild(head);
    frame.appendChild(video);
    node.appendChild(frame);
    node.addEventListener("click", function (e) { if (e.target === node) closeVisualVideo(); });
    var onKey = function (e) { if (e.key === "Escape") closeVisualVideo(); };
    document.addEventListener("keydown", onKey);
    document.body.appendChild(node);
    videoOverlay = { node: node, url: url, onKey: onKey, returnFocus: returnFocus || null };
    try { closeBtn.focus(); } catch (e) { /* noop */ }
  }

  function bindVisualVideo(containerEl) {
    containerEl.querySelectorAll("[data-discuss-video-play]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var docId = btn.getAttribute("data-discuss-video-play") || "";
        var box = btn.closest(".pv-video-entry");
        var msg = box ? box.querySelector("[data-discuss-video-msg]") : null;
        if (msg) { msg.hidden = true; msg.textContent = ""; }
        if (!docId) return;
        btn.disabled = true;
        apiFetch(visualVideoPath(docId))
          .then(function (res) {
            if (!res.ok) throw new Error("not ok");
            return res.blob();
          })
          .then(function (blob) {
            btn.disabled = false;
            if (!blob || !blob.size) throw new Error("empty");
            openVisualVideo(URL.createObjectURL(blob), btn);
          })
          .catch(function () {
            btn.disabled = false;
            if (msg) { msg.textContent = VIDEO_FETCH_FAILED; msg.hidden = false; }
          });
      });
    });
  }

  // 開幕は送信のたびに描き直されるので、本人が開いた「図で見る」だけを覚えておき、
  // 描き直しのあとも開いたままにする（メモリだけ。保存しない・計測しない）。
  var platesOpenKeys = {};

  function platesForDocument(docId) {
    var docs = (openingCache.data && Array.isArray(openingCache.data.documents)) ? openingCache.data.documents : [];
    for (var i = 0; i < docs.length; i++) {
      if (String(docs[i].document_id || "") === docId) return visualPlatesOf(docs[i]);
    }
    return [];
  }

  // 音声の取得（PaperPlates.openPlayer の fetchAudio）。404・失敗は null（字幕とタイマーで進む）。
  function plateAudioFetcher() {
    var base = ctx.kind === "document"
      ? "/learning/documents/" + encodeURIComponent(ctx.documentId)
      : "/learning/courses/" + encodeURIComponent(ctx.courseId);
    return function (plate) {
      var plateId = plate && plate.plate_id ? String(plate.plate_id) : "";
      if (!plateId) return Promise.resolve(null);
      return apiFetch(base + "/visual-plates/" + encodeURIComponent(plateId) + "/audio")
        .then(function (res) { return res.ok ? res.json() : null; })
        .then(function (data) { return data && data.audio_base64 ? data : null; }, function () { return null; });
    };
  }

  function bindVisualPlates(containerEl) {
    if (!window.PaperPlates) return;
    var fetchAudio = plateAudioFetcher();
    var scopeKey = openingCache.courseId || "";
    containerEl.querySelectorAll("[data-discuss-plates-doc]").forEach(function (det) {
      var docId = det.getAttribute("data-discuss-plates-doc") || "";
      var key = scopeKey + "|" + docId;
      function draw() {
        if (det.getAttribute("data-pp-drawn") === "1") return;
        var host = det.querySelector("[data-discuss-plates-host]");
        if (!host) return;
        window.PaperPlates.render(host, platesForDocument(docId), { labels: true });
        det.setAttribute("data-pp-drawn", "1");
      }
      det.addEventListener("toggle", function () {
        if (det.open) { platesOpenKeys[key] = true; draw(); }
        else { delete platesOpenKeys[key]; }
      });
      if (platesOpenKeys[key]) { det.open = true; draw(); }
      var playBtn = det.querySelector("[data-discuss-plates-play]");
      if (playBtn) {
        playBtn.addEventListener("click", function () {
          window.PaperPlates.openPlayer(platesForDocument(docId), {
            labels: true,
            fetchAudio: fetchAudio,
            returnFocus: playBtn,
          });
        });
      }
    });
  }

  // ── この論文の攻め方（攻略の型のライブラリ Phase 3, docs/features/attack_pattern_library_design.md §11）────
  // documents[].attack_storyline_available が true の論文だけに区画を出す。既定は閉じた <details>（自動で開かない・
  // 督促しない）。開いたときに筋の GET を 1 回だけ取り（以後はメモリの写しで描き直す）、行ごとに
  // 「妨げ（型の名前と見分け方）— 論文の文（逐語）→ 攻略の型（strategy があるときだけ）→ 使った手法 → 手放したもの」
  // を並べる。型の名前・見分け方・出所の文・事実文はすべて DTO の値（label / facts / *_name）を素通しする。
  // 数・正誤・良し悪しは出さない（AK6 / AK7 / UC2）。
  // 予測してから見る: 精読モード（app.js が正本・DI の isPrecisionReading で読む）のときだけ、predict_options を持つ行で
  // 先に妨げの文だけを見せて「どの攻め方で進むと思うか」を選ばせ、選んだ後に行の続きと
  // 「あなたの予想」「論文の進み方」を並置する。選んだ値はこのページのメモリにだけ置く（保存・送信しない）。
  var ATTACK_LABELS = {
    title: "この論文の攻め方",
    sub: "この論文が、どんな妨げにどう進み、何を手放したかを、教員が確認した読み取りから並べています。",
    loading: "読み込み中…",
    failed: "攻め方の読み取りを読み込めませんでした。区画を閉じて開き直してください。",
    obstacle: "妨げ",
    strategy: "攻め方",
    methods: "使った手法",
    concession: "手放したもの",
    predict_q: "この妨げに、論文はどの攻め方で進むと思いますか。",
    predict_skip: "予想せずに見る",
    predict_mine: "あなたの予想",
    predict_paper: "論文の進み方",
    predict_none: "（予想しないで見ました）"
  };
  var attackStoryCache = {};   // { key: dto } — 開いた論文の筋（1 回だけ取る）
  var attackOpenKeys = {};     // 本人が開いた区画（描き直しのあとも開いたままにする）
  var attackPredictions = {};  // { key|行: card_key | "" } — このページのメモリだけ（保存・送信しない）

  function attackStorylinePath(docId) {
    if (ctx.kind === "document") {
      return "/learning/documents/" + encodeURIComponent(ctx.documentId) + "/attack-storyline";
    }
    return "/learning/courses/" + encodeURIComponent(ctx.courseId) +
      "/documents/" + encodeURIComponent(docId) + "/attack-storyline";
  }

  function renderAttackStorylineSection(doc) {
    if (!doc || doc.attack_storyline_available !== true || !doc.document_id) return "";
    var docId = String(doc.document_id);
    var html = '<details class="discuss-section discuss-section-attack" data-ui-anchor="discuss.attack-storyline"' +
      ' data-discuss-attack-doc="' + esc(docId) + '">';
    html += '<summary class="discuss-section-hd">' + esc(ATTACK_LABELS.title) + '</summary>';
    html += '<div class="discuss-attack-body">';
    html += '<div class="discuss-section-sub">' + esc(ATTACK_LABELS.sub) + '</div>';
    html += '<div class="discuss-attack-host" data-discuss-attack-host></div>';
    html += '</div></details>';
    return html;
  }

  // 予想を出すのはコースの精読モードのときだけ（document 直付けの議論には精読モードが無い）。
  function attackPredictOn() {
    return ctx.kind === "course" && isPrecisionReadingOn();
  }

  // カードを開けるのはコース文脈のときだけ（カードの API がコース配下にしか無い）。
  function attackCardsOpenable() {
    return ctx.kind === "course" && !!ctx.courseId && !!window.MethodCard &&
      typeof window.MethodCard.open === "function";
  }

  function attackQuotesHtml(claims) {
    var html = "";
    (claims || []).forEach(function (c) {
      if (c && String(c.text || "").trim()) {
        html += '<blockquote class="discuss-attack-quote">' + esc(String(c.text)) + '</blockquote>';
      }
    });
    return html;
  }

  function attackFactsHtml(facts) {
    var items = (facts || []).filter(function (f) { return String(f || "").trim(); });
    if (!items.length) return "";
    return '<ul class="discuss-attack-facts">' + items.map(function (f) {
      return '<li>' + esc(String(f)) + '</li>';
    }).join("") + '</ul>';
  }

  function attackStrategyHtml(item) {
    var s = item && item.strategy;
    // strategy が無い行では名前もボタンも出さない（凍結版の無いカード = AK-O1）。
    if (!s || !String(s.card_key || "") || !String(s.name || "").trim()) return "";
    var name = attackCardsOpenable()
      ? '<button type="button" class="discuss-attack-card" data-ui-anchor="material.method-card"' +
        ' data-discuss-attack-strategy="' + esc(String(s.card_key)) + '" data-discuss-attack-name="' +
        esc(String(s.name)) + '">' + esc(String(s.name)) + '</button>'
      : '<span class="discuss-attack-name">' + esc(String(s.name)) + '</span>';
    return '<div class="discuss-attack-part"><span class="discuss-attack-lab">' + esc(ATTACK_LABELS.strategy) +
      '</span> ' + name + '</div>';
  }

  function attackMethodsHtml(item) {
    var methods = (item && Array.isArray(item.methods) ? item.methods : []).filter(function (m) {
      return m && String(m.card_key || "") && String(m.name || "").trim();
    });
    if (!methods.length) return "";
    var openable = attackCardsOpenable();
    var html = '<div class="discuss-attack-part"><span class="discuss-attack-lab">' + esc(ATTACK_LABELS.methods) + '</span> ';
    methods.forEach(function (m) {
      var label = (m.mark ? String(m.mark) + " " : "") + String(m.name);
      html += openable
        ? '<button type="button" class="discuss-attack-card" data-ui-anchor="material.method-card"' +
          ' data-discuss-attack-method="' + esc(String(m.card_key)) + '" data-discuss-attack-level="' +
          esc(String(m.level || "")) + '" data-discuss-attack-name="' + esc(String(m.name)) + '" data-discuss-attack-mark="' +
          esc(String(m.mark || "")) + '">' + esc(label) + '</button> '
        : '<span class="discuss-attack-name">' + esc(label) + '</span> ';
    });
    return html + '</div>';
  }

  function attackConcessionHtml(item) {
    var name = String((item && item.concession_name) || "").trim();
    var quotes = attackQuotesHtml(item && item.concession_claims);
    if (!name && !quotes) return "";
    var html = '<div class="discuss-attack-part"><span class="discuss-attack-lab">' + esc(ATTACK_LABELS.concession) + '</span> ';
    if (name) html += '<span class="discuss-attack-kind">' + esc(name) + '</span>';
    return html + quotes + '</div>';
  }

  // 行の続き（攻め方 → 使った手法 → 手放したもの → 行の事実文）。
  function attackRowRestHtml(item) {
    return attackStrategyHtml(item) + attackMethodsHtml(item) + attackConcessionHtml(item) + attackFactsHtml(item.facts);
  }

  function attackOptionName(options, cardKey) {
    for (var i = 0; i < options.length; i++) {
      if (String(options[i].card_key || "") === cardKey) return String(options[i].name || "");
    }
    return "";
  }

  // 予想と論文の進み方の並置（当否の語を出さない。並べるだけ）。
  function attackSideBySideHtml(options, chosen, item) {
    var mine = chosen ? attackOptionName(options, chosen) : "";
    var paper = item.strategy ? String(item.strategy.name || "") : "";
    return '<div class="discuss-attack-side">' +
      '<div class="discuss-attack-side-col"><span class="discuss-attack-lab">' + esc(ATTACK_LABELS.predict_mine) +
      '</span> ' + esc(mine || ATTACK_LABELS.predict_none) + '</div>' +
      '<div class="discuss-attack-side-col"><span class="discuss-attack-lab">' + esc(ATTACK_LABELS.predict_paper) +
      '</span> ' + esc(paper) + '</div></div>';
  }

  function attackPredictHtml(options, rowKey) {
    var html = '<div class="discuss-attack-predict" data-ui-anchor="discuss.attack-predict">';
    html += '<div class="discuss-attack-predict-q">' + esc(ATTACK_LABELS.predict_q) + '</div>';
    html += '<div class="discuss-attack-predict-options">';
    options.forEach(function (o) {
      html += '<button type="button" class="discuss-attack-predict-btn" data-discuss-attack-predict="' + esc(rowKey) +
        '" data-discuss-attack-choice="' + esc(String(o.card_key || "")) + '">' + esc(String(o.name || "")) + '</button>';
    });
    // 「予想せずに見る」も同じ部品・同じ重さ。
    html += '<button type="button" class="discuss-attack-predict-btn" data-discuss-attack-predict="' + esc(rowKey) +
      '" data-discuss-attack-choice="">' + esc(ATTACK_LABELS.predict_skip) + '</button>';
    return html + '</div></div>';
  }

  function attackRowHtml(item, rowKey, predictOn) {
    var html = '<li class="discuss-attack-row">';
    if (String(item.stage_label || "").trim()) {
      html += '<div class="discuss-attack-stage">' + esc(String(item.stage_label)) + '</div>';
    }
    html += '<div class="discuss-attack-part"><span class="discuss-attack-lab">' + esc(ATTACK_LABELS.obstacle) + '</span> ' +
      '<span class="discuss-attack-kind">' + esc(String(item.obstacle_name || "")) + '</span>';
    if (String(item.obstacle_tell || "").trim()) {
      html += '<div class="discuss-section-sub">' + esc(String(item.obstacle_tell)) + '</div>';
    }
    html += attackQuotesHtml(item.obstacle_claims) + '</div>';
    var options = Array.isArray(item.predict_options) ? item.predict_options.filter(function (o) {
      return o && String(o.card_key || "") && String(o.name || "").trim();
    }) : [];
    var canPredict = predictOn && options.length && item.strategy && String(item.strategy.card_key || "");
    if (canPredict && !Object.prototype.hasOwnProperty.call(attackPredictions, rowKey)) {
      html += attackPredictHtml(options, rowKey);
    } else {
      if (canPredict) html += attackSideBySideHtml(options, attackPredictions[rowKey], item);
      html += attackRowRestHtml(item);
    }
    return html + '</li>';
  }

  function drawAttackStoryline(det, key, dto) {
    var host = det.querySelector("[data-discuss-attack-host]");
    if (!host) return;
    if (!dto || dto.available !== true) {
      var facts = (dto && dto.facts) || [];
      host.innerHTML = '<div class="discuss-muted">' + esc(String(facts[0] || ATTACK_LABELS.failed)) + '</div>';
      return;
    }
    var predictOn = attackPredictOn();
    var html = "";
    if (String(dto.label || "").trim()) html += '<div class="discuss-section-sub">' + esc(String(dto.label)) + '</div>';
    html += attackFactsHtml(dto.facts);
    html += '<ol class="discuss-attack-rows">';
    (Array.isArray(dto.storyline) ? dto.storyline : []).forEach(function (item, i) {
      if (item) html += attackRowHtml(item, key + "|" + i, predictOn);
    });
    html += '</ol>';
    host.innerHTML = html;
    typesetOpening(host);
    bindAttackRow(det, key, host);
  }

  function bindAttackRow(det, key, host) {
    host.querySelectorAll("[data-discuss-attack-predict]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        attackPredictions[btn.getAttribute("data-discuss-attack-predict") || ""] =
          btn.getAttribute("data-discuss-attack-choice") || "";
        drawAttackStoryline(det, key, attackStoryCache[key]);
      });
    });
    host.querySelectorAll("[data-discuss-attack-strategy]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        if (!attackCardsOpenable()) return;
        window.MethodCard.open(
          { card_key: btn.getAttribute("data-discuss-attack-strategy"), name: btn.getAttribute("data-discuss-attack-name") },
          { mode: "learner", course_id: String(ctx.courseId) }
        );
      });
    });
    host.querySelectorAll("[data-discuss-attack-method]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        if (!attackCardsOpenable()) return;
        window.MethodCard.open(
          { card_key: btn.getAttribute("data-discuss-attack-method"), level: btn.getAttribute("data-discuss-attack-level"),
            name: btn.getAttribute("data-discuss-attack-name"), mark: btn.getAttribute("data-discuss-attack-mark") },
          { mode: "learner", course_id: String(ctx.courseId) }
        );
      });
    });
  }

  function bindAttackStoryline(containerEl) {
    var scopeKey = openingCache.courseId || "";
    containerEl.querySelectorAll("[data-discuss-attack-doc]").forEach(function (det) {
      var docId = det.getAttribute("data-discuss-attack-doc") || "";
      var key = scopeKey + "|" + docId;
      function load() {
        if (Object.prototype.hasOwnProperty.call(attackStoryCache, key)) {
          drawAttackStoryline(det, key, attackStoryCache[key]);
          return;
        }
        var host = det.querySelector("[data-discuss-attack-host]");
        if (host) host.innerHTML = '<div class="discuss-muted">' + esc(ATTACK_LABELS.loading) + '</div>';
        if (det.getAttribute("data-discuss-attack-loading") === "1") return;
        det.setAttribute("data-discuss-attack-loading", "1");
        apiFetch(attackStorylinePath(docId))
          .then(function (res) { return res.ok ? res.json() : null; })
          .then(function (dto) {
            det.removeAttribute("data-discuss-attack-loading");
            if (dto) attackStoryCache[key] = dto;
            drawAttackStoryline(det, key, dto);
          }, function () {
            det.removeAttribute("data-discuss-attack-loading");
            drawAttackStoryline(det, key, null);
          });
      }
      det.addEventListener("toggle", function () {
        if (det.open) { attackOpenKeys[key] = true; load(); }
        else { delete attackOpenKeys[key]; }
      });
      if (attackOpenKeys[key]) { det.open = true; load(); }
    });
  }

  // 「別の見方（AI の提示）」（主語=AI の推測）。alternative_theses は出典（claim_ids /
  // evidence_block_ids）を持たない artifact なので、サーバが付ける出所ラベル
  // （attribution_label）を必ず添えて出す。無署名で論文の主張として並べない。
  function renderAlternativesSection(thesis) {
    var alts = (thesis && Array.isArray(thesis.alternatives)) ? thesis.alternatives : [];
    if (!alts.length) return "";
    var html = '<div class="discuss-section discuss-section-alternatives">';
    html += '<div class="discuss-section-hd">別の見方（AI の提示）</div>';
    html += '<div class="discuss-section-sub">論文の主張そのものではありません。' +
      '解析が別の言い方の候補として挙げたものです。</div>';
    alts.forEach(function (alt) {
      var text = (alt && alt.text) || "";
      if (!text) return;
      html += '<div class="discuss-alt-item">';
      html += '<div class="discuss-alt-text">' + esc(text) + '</div>';
      if (alt.attribution_label) {
        html += '<div class="discuss-attribution">' + esc(alt.attribution_label) + '</div>';
      }
      html += '</div>';
    });
    html += '</div>';
    return html;
  }

  // 脆い箇所は**主語ごとに2区画**に分ける（投影の是正 §2/§3）。
  //  - kind='assumption'（subject='paper'）: この論文が確かめていないこと
  //  - kind='backbone_node'（subject='system'）: 解析がまだ裏付けを取れていないところ
  // 混ぜて1つの見出しに積むと（旧実装）、システムの解析状態が論文の弱点として
  // 読まれてしまう。
  function fragileItemsHtml(points) {
    var html = "";
    points.forEach(function (f) {
      html += '<div class="discuss-fragile-item">';
      if (f && f.label) html += '<div class="discuss-fragile-label">' + esc(f.label) + '</div>';
      html += '<div class="discuss-fragile-fact">' + esc((f && f.fact_line) || "") + '</div>';
      html += '</div>';
    });
    return html;
  }

  // D層台帳由来（コース全体の未検証前提）。document_id を持たないため、以前は
  // renderThesisSection の document_id 一致フィルタで画面に一度も出ていなかった。
  // 開幕画面から到達できる場所を必ず持たせる（OA7）。
  // IK-0935: 前提は document_id で各論文の区画へ振り分ける。documentId を渡すとその論文の前提だけ、
  // restDocIds（文字列の配列）を渡すとどの論文の区画にも入らなかった前提だけを、heading の見出しで描く。
  function renderPaperUnverifiedSection(fragilePoints, emptyNote, documentId, restDocIds, heading) {
    var points = (fragilePoints || []).filter(function (f) {
      if (!f || f.kind !== "assumption") return false;
      var doc = String(f.document_id || "").toLowerCase();
      if (documentId) return doc === String(documentId).toLowerCase();
      if (restDocIds) return !doc || restDocIds.indexOf(doc) < 0;
      return true;
    });
    // IK-0853: 載る前提が無いときは、サーバの閉世界の一文があれば区画を残して添える
    // （無いのか・出していないのかを区別させる）。一文が無ければ従来どおり出さない。
    if (!points.length && !emptyNote) return "";
    var html = '<details class="discuss-section discuss-section-unverified">';
    html += '<summary class="discuss-section-hd">' + esc(heading || "この論文が確かめていないこと") + '</summary>';
    html += '<div class="discuss-section-sub">前提として置かれていて、検証の記録がない箇所です。</div>';
    if (!points.length) {
      html += '<div class="discuss-muted">' + esc(emptyNote) + '</div>';
      html += '</details>';
      return html;
    }
    html += fragileItemsHtml(points);
    html += '</details>';
    return html;
  }

  function renderSystemUnconfirmedSection(fragilePoints, documentId) {
    var points = (fragilePoints || []).filter(function (f) {
      return f && f.kind === "backbone_node" && (!documentId || f.document_id === documentId);
    });
    if (!points.length) return "";
    var html = '<div class="discuss-section discuss-section-unconfirmed">';
    html += '<div class="discuss-section-hd">まだ確認できていないところ</div>';
    html += '<div class="discuss-section-sub">論文の弱点ではありません。' +
      'この教材を解析したときに、裏付けを取れなかった箇所です。</div>';
    html += fragileItemsHtml(points);
    html += '</div>';
    return html;
  }

  function renderBackboneSection(doc) {
    var nodes = Array.isArray(doc.backbone) ? doc.backbone : [];
    var html = '<div class="discuss-section discuss-section-backbone">';
    html += '<div class="discuss-section-hd">理論のバックボーン</div>';
    html += '<div class="discuss-section-sub">この論文は、この順に組み立てられています。押すと、その段階から話せます。</div>';
    if (!nodes.length) {
      html += '<div class="discuss-muted">この論文のバックボーンはまだ整理されていません。</div>';
    } else {
      var hasReview = false;
      // 段階の並び（stage 順）が読み取れるよう、横並びの矢印つなぎで出す。
      // ラベルは stage_label（学習者向け日本語）を優先し、stage が未知のときだけ
      // ノードの label（A層の保存値）へ縮退する — main ノードの label は stage 名
      // そのものなので、両方描くと同じ文字が二重に出る。
      html += '<div class="discuss-backbone-list discuss-backbone-flow">';
      nodes.forEach(function (n, i) {
        // 第 23 周（第 3 波）: 学習者 DTO は内部語を落とし ``backed`` の真偽だけを返す。
        var backed = !!(n && n.backed === true);
        if (!backed) hasReview = true;
        var cls = "discuss-backbone-node" + (backed ? "" : " discuss-backbone-node--review");
        var label = (n && n.stage_label) || (n && n.label) || "";
        if (i > 0) html += '<span class="discuss-backbone-arrow" aria-hidden="true">›</span>';
        // 構造帰属（経路A）: main 層のバックボーンノードは theory_component なので
        // node_id をそのままアンカー id にする（anchor_type は concept）。
        html += '<button type="button" class="' + cls + '" data-discuss-ask="' + esc(askText(label)) + '"' +
          anchorAttrs(n && n.node_id ? { id: n.node_id, kind: "concept", label: label } : null) + '>';
        html += '<span class="discuss-backbone-num">' + (i + 1) + '</span>';
        html += '<span class="discuss-backbone-label">' + esc(label) + '</span>';
        html += '</button>';
      });
      html += '</div>';
      if (hasReview) {
        html += '<div class="discuss-muted discuss-backbone-legend">' +
          '点線は、根拠がまだ確認されていない段階です。</div>';
      }
    }
    if (doc.truncated) {
      html += '<div class="discuss-muted discuss-truncated-note">この一覧は主要なものに絞って表示しています。</div>';
    }
    html += '</div>';
    return html;
  }

  var FIRST_MOVE_PROMPTS = [
    { label: "なぜこの設計?", text: "なぜこの設計・アプローチを選んだのか、根拠を教えてください。" },
    { label: "前提は何?", text: "この議論の前提になっている仮定は何か教えてください。" },
    { label: "他と矛盾しない?", text: "この主張は他の知見や結果と矛盾しないか教えてください。" },
  ];

  function renderFirstMoveSection() {
    var html = '<div class="discuss-section discuss-section-first-move">';
    html += '<div class="discuss-section-hd">最初の一手</div>';
    html += '<div class="discuss-section-sub">ボタンを押すと、その話題から質問が始まります。</div>';
    html += '<div class="discuss-chip-row">';
    FIRST_MOVE_PROMPTS.forEach(function (p) {
      html += '<button type="button" class="discuss-chip discuss-first-move-chip" data-discuss-ask="' +
        esc(p.text) + '">' + esc(p.label) + '</button>';
    });
    html += '</div>';
    html += '<div class="discuss-muted discuss-free-input-note">自由に入力してもかまいません。</div>';
    html += '</div>';
    return html;
  }

  // 「このコースで議論したいこと」（主語=教員）。教員の任意入力のみで AI 生成は
  // 関与しない。未入力なら区画ごと出さない（欠落を警告・催促しない）。
  function renderCourseFocusSection(focus) {
    if (!focus) return "";
    var html = '<div class="discuss-section discuss-section-focus">';
    html += '<div class="discuss-section-hd">このコースで議論したいこと</div>';
    html += '<div class="discuss-section-sub">担当教員が書いたものです。</div>';
    html += '<div class="discuss-focus-text">' + esc(focus) + '</div>';
    html += '</div>';
    return html;
  }

  // 読む順の注記（reading_path_design.md §13）: 指導者がこの論文について読む順に書いたもの。
  // 見出し・添え書きはサーバの文をそのまま描く（JS に書き写さない）。注記が無ければ区画を出さない。
  function renderReadingPathNotesSection(section) {
    var notes = section && Array.isArray(section.notes) ? section.notes : [];
    if (!notes.length) return "";
    var html = '<div class="discuss-section discuss-section-focus discuss-section-rpnotes">';
    html += '<div class="discuss-section-hd">' + esc(section.heading || "") + '</div>';
    if (section.sub) html += '<div class="discuss-section-sub">' + esc(section.sub) + '</div>';
    notes.forEach(function (note) {
      html += '<div class="discuss-rpnote">';
      var from = [note.path_title, note.author_label].filter(function (t) { return !!t; }).join(" ／ ");
      if (from) html += '<div class="discuss-rpnote-from">' + esc(from) + '</div>';
      if (note.why) html += '<div class="discuss-focus-text">' + esc(note.why) + '</div>';
      if (note.direction) html += '<div class="discuss-focus-text">' + esc(note.direction) + '</div>';
      html += '</div>';
    });
    html += '</div>';
    return html;
  }

  // 開幕画面に一度に並べるのは少数（このコースで議論したいこと・きっかけ・問い・主張）。
  // 残り（バックボーン・支持構造・別の見方・まだ確認できていないところ）は同じ画面の
  // 「くわしく見る」から到達できるようにする。この画面から到達できない情報は作らない（OA7）。
  function buildOpeningHtml(data) {
    var docs = Array.isArray(data.documents) ? data.documents : [];
    var focus = (data && data.course_focus) || "";
    // fail-closed: 出せる中身（論文の投影 or 教員の入力）が何も無ければ描画しない。
    if (!docs.length && !focus) return "";
    var multi = docs.length > 1;
    var fragile = Array.isArray(data.fragile_points) ? data.fragile_points : [];
    var html = '<div class="discuss-opening">';
    // 理解サイクル Phase 1（OPEN, §5.1/§5.2）: 動機記録・持ち越し再訪は、誰の発話でも
    // ない「本人への問いかけ」なので、教員の提示（誰が言っているか）よりも先に置く。
    html += renderCycleOpeningSection(data);
    // 教員の提示を最初に読ませる（誰が開いても同じ画面、を非LLMで解く唯一の手段）。
    html += renderCourseFocusSection(focus);
    html += renderReadingPathNotesSection(data && data.reading_path_notes);
    // 進行の型を先に予告する（discuss_dialogue_alignment_design.md §6）。序盤の
    // 「言い直し＋確認」の往復が冗長に見えないよう、静的文言で流れだけ伝える（DM6）。
    html += '<div class="discuss-opening-note">' +
      'トピック順に縛られず、論文全体について話せます。' +
      '回答の根拠（教材由来か、AIの一般知識か）は各回答に表示されます。' +
      'まず互いの読みを突き合わせてから、論文の主張を一緒に検討します。</div>';
    // 行動の起点（最初の一手）を最上部に置く。以前は最下部にあり、初見の学習者が
    // 最初に取れる操作が折り返し線の外にあった。
    html += renderFirstMoveSection();
    docs.forEach(function (doc) {
      // 焦点論文（focus_document_design.md）: 起点チップを押したらその論文を「画面で選んだ
      // 論文」として申告する（サーバはスコープとの積でしか使わない）。
      html += '<div class="discuss-opening-doc" data-discuss-doc-id="' + esc(doc.document_id || "") + '">';
      if (multi) html += '<div class="discuss-opening-doc-title">' + esc(doc.title || "") + '</div>';
      html += renderQuestionSection(doc);
      // 問いの直後に論文の骨格（章の流れ）を置く。既定は畳まれているので一等地の
      // 密度は変わらない（P0-9）。
      html += renderChapterSkeletonSection(doc);
      html += renderThesisSection(doc);
      // 承認済みの「議論のきっかけ」は一等地（折りたたみの外）に置く。無ければ何も出ない。
      html += renderDiscussionSeedsSection(doc);
      // 教員が承認した図解（論文の図解・§10.2）。きっかけの区画の後・既定は閉じている。
      html += renderVisualPlatesSection(doc);
      // 教員が確定した攻略の読み取り（攻略の型のライブラリ §11）。印のある論文だけ・既定は閉じている。
      html += renderAttackStorylineSection(doc);
      // IK-0935: この論文の前提（台帳行の document_id で振り分け）をこの論文の範囲に置く。
      if (doc.document_id) html += renderPaperUnverifiedSection(fragile, "", doc.document_id);
      html += '<details class="discuss-more">';
      html += '<summary>この論文の組み立てをくわしく見る</summary>';
      html += renderBackboneSection(doc);
      html += renderSupportDetails(doc.thesis && doc.thesis.support_sections);
      html += renderAlternativesSection(doc.thesis);
      html += renderSystemUnconfirmedSection(fragile, doc.document_id);
      html += '</details>';
      html += '</div>';
    });
    // IK-0935: どの論文の区画にも入らなかった前提（document の無いもの）だけを末尾に、
    // 複数論文なら「このコースの教材全体で確かめていないこと」の見出しで出す。前提が 1 つも無い
    // ときの閉世界の一文（paper_unverified_empty_note）もここに 1 回だけ出す。
    var docIds = docs.map(function (d) { return String(d.document_id || "").toLowerCase(); })
      .filter(function (d) { return !!d; });
    html += renderPaperUnverifiedSection(fragile, data.paper_unverified_empty_note, "", docIds,
      multi ? "このコースの教材全体で確かめていないこと" : "この論文が確かめていないこと");
    // トップレベルの truncated は fragile_points（確かめていないこと／確認できていない
    // ところ）の切り詰めを意味する（core/discuss/opening.py の fragile_truncated）。
    // 論文・資料の一覧の話にすり替えない。
    if (data.truncated) {
      html += '<div class="discuss-muted discuss-truncated-note">' +
        '確かめていないこと・確認できていないところは、主要なものに絞って表示しています。</div>';
    }
    html += '</div>';
    return html;
  }

  // 起点チップが属する論文を「議論で選んだ論文」として app.js に伝える（FD1 の画面の選択段）。
  function noteChosenDocument(el) {
    var holder = el && el.closest ? el.closest("[data-discuss-doc-id]") : null;
    var docId = holder ? (holder.getAttribute("data-discuss-doc-id") || "") : "";
    if (docId && window.LearningScreen && typeof window.LearningScreen.setDiscussFocusDocument === "function") {
      window.LearningScreen.setDiscussFocusDocument(docId);
    }
  }

  function bindOpeningEvents(containerEl) {
    containerEl.querySelectorAll("[data-discuss-ask]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var text = this.getAttribute("data-discuss-ask");
        noteChosenDocument(this);
        // 観測: バックボーンノードと、それ以外の起点チップ（中心命題・最初の一手）を区別する。
        if (this.classList.contains("discuss-backbone-node")) {
          sendDiscussMetric("opening_backbone_clicked", {});
        } else {
          sendDiscussMetric("opening_starter_clicked", {});
        }
        // 構造帰属（経路A・明示アンカー, DM3 / 設計 §3.4）: 元要素の id があれば
        // 既存の element_id / element_type / element_label で添える。これで
        // attribution_source='learner_selected' として同期確定し、開幕チップ起点の
        // 問いも「どこへの問いか」が残る（doubt_type は unclassified のまま）。
        var elId = this.getAttribute("data-discuss-el-id") || "";
        var anchorExtra = elId ? {
          element_id: elId,
          element_type: this.getAttribute("data-discuss-el-type") || "concept",
          element_label: this.getAttribute("data-discuss-el-label") || elId,
        } : null;
        // コーパス回遊層 Phase B: document 直付け議論では、コース会話ではなく
        // 呼び出し側（corpus-sea.js）の会話欄へ送る。経路A の明示アンカーは本人の明示操作で
        // 同期確定する（digest・confirm を要しない）のでコース外でも式には添える（IK-1257。
        // これが無いとコース外の問いは「論文との議論」1点に縮退し、わたしの地図で辿れない）。
        // 主張は元要素の id の形がグラフの参照と揃っていないため添えない（範囲表示のまま）。
        if (ctx.kind === "document" && ctx.onAsk) {
          var docExtra = (anchorExtra && anchorExtra.element_type === "formula") ? anchorExtra : null;
          if (text) ctx.onAsk(text, docExtra);
          return;
        }
        if (!text || !window.sendPrompt) return;
        if (!elId) { window.sendPrompt(text); return; }
        window.sendPrompt(text, anchorExtra);
      });
    });
    // 「議論のきっかけ」（§7）は立場を求める問い。学習者の発話として送らず、
    // アシスタントの問いとしてチャット欄へ置いて学習者の応答を待つ（係留の起動。
    // discuss_dialogue_alignment_design.md §3-1）。LLM は呼ばない（DM8）。
    // 係留対象は document 全体なので構造帰属（経路A）の対象にはしない。
    containerEl.querySelectorAll("[data-discuss-seed-ask]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var text = this.getAttribute("data-discuss-seed-ask");
        noteChosenDocument(this);
        sendDiscussMetric("opening_starter_clicked", {});
        if (ctx.kind === "document" && ctx.onSeed) { if (text) ctx.onSeed(text); return; }
        if (text && window.discussPostSeedPrompt) window.discussPostSeedPrompt(text);
      });
    });
    bindVisualPlates(containerEl);
    bindVisualVideo(containerEl);
    bindAttackStoryline(containerEl);
    // 中心命題の本文は既定で3行に抑える（CSS）。全文表示は明示操作のみ。
    containerEl.querySelectorAll("[data-discuss-expand]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var block = this.closest(".discuss-claim");
        if (!block) return;
        var expanded = block.classList.toggle("expanded");
        this.textContent = expanded ? "折りたたむ" : "全文を見る";
      });
    });

    // 理解サイクル Phase 1（OPEN, §5.1〜§5.3）: 初回動機の記録・持ち越し問いへの
    // 再訪（書いて進む／そのまま進む）・予想してから開くの配線。
    var cycleMotiveSaveBtn = containerEl.querySelector("[data-cycle-motive-save]");
    if (cycleMotiveSaveBtn) {
      cycleMotiveSaveBtn.addEventListener("click", async function () {
        var input = document.getElementById("cycle-motive-input");
        var text = input ? (input.value || "").trim() : "";
        var motiveBlock = document.getElementById("cycle-motive-block");
        if (!text) {
          if (input) input.focus();
          return;
        }
        cycleMotiveSaveBtn.disabled = true;
        var motiveSaved = await postCycleIntention({ role: "opening_motive", text: text });
        if (!motiveSaved) {
          showSaveFailed(motiveBlock, cycleMotiveSaveBtn);
          return;
        }
        sendDiscussMetric("cycle_motive_saved", {});
        invalidateOpeningCache();
        var block = document.getElementById("cycle-motive-block");
        if (block) block.innerHTML = '<div class="discuss-landing-card-done">記録しました。</div>';
      });
    }
    containerEl.querySelectorAll("[data-cycle-predict-open]").forEach(function (btn) {
      btn.addEventListener("click", function () { openCyclePredictArea(); });
    });
    // 第 23 波 F3: 精読モード ON の開幕では予想の欄を開いた状態で出す（マニュアルの
    // 「既定で表示されます」と一致させる。押さないと開かない状態にしない）。
    // 同じ開幕の描き直し（送信のたびの再描画）で、閉じた欄を何度も開き直さないよう、
    // 自動で開くのは文脈ごとに一度だけ（以降は「予想してから開く」で開ける）。
    if (containerEl.querySelector("[data-cycle-predict-autoopen]") &&
        predictAutoOpenedFor !== openingCache.courseId) {
      predictAutoOpenedFor = openingCache.courseId;
      openCyclePredictArea();
    }
    var cycleRevisitSkipBtn = containerEl.querySelector("[data-cycle-revisit-skip]");
    if (cycleRevisitSkipBtn) {
      cycleRevisitSkipBtn.addEventListener("click", function () {
        var block = document.getElementById("cycle-carryover-block");
        if (block) block.remove();
      });
    }
    var cycleRevisitSaveBtn = containerEl.querySelector("[data-cycle-revisit-save]");
    if (cycleRevisitSaveBtn) {
      cycleRevisitSaveBtn.addEventListener("click", async function () {
        var traceId = cycleRevisitSaveBtn.getAttribute("data-cycle-revisit-save");
        var input = document.getElementById("cycle-revisit-input");
        var text = input ? (input.value || "").trim() : "";
        cycleRevisitSaveBtn.disabled = true;
        var data = await postCycleIntention({
          role: "revisit_answer", text: text, source_trace_id: traceId,
        });
        if (!data) {
          cycleRevisitSaveBtn.disabled = false;
          showCycleRevisitError();
          return;
        }
        sendDiscussMetric("cycle_revisit_answered", {});
        invalidateOpeningCache();
        renderCycleRevisitFacts(data.facts || []);
      });
    }
  }

  var openingShownCourseId = "";

  // 観測: 開幕画面が実際に描画されたときに一度だけ opening_shown を送る
  // （renderChat 経由で renderOpening は何度も呼ばれるため、同一コース内での
  // 再描画は重複計上しない）。
  function notifyOpeningShown(courseId) {
    if (openingShownCourseId === courseId) return;
    openingShownCourseId = courseId;
    sendDiscussMetric("opening_shown", {});
  }

  // 教材区画（#material-body）を開幕画面へ置き換える。取得できない/該当なしのときは
  // 何もしない（呼び出し側 app.js が既に描画済みの Phase 1 プレースホルダのまま
  // fail-closed に縮退する）。
  // 開幕画面の主張・式・事実文に含まれる $…$ と **強調** を、学習チャットと同じ
  // レンダラ（app.js の window.LearnRender — 正本）で描く（IK-1255。esc() で組んだ
  // HTML の文字ノードだけを描き直す。送信する問いの属性値は変えない）。
  function typesetOpening(containerEl) {
    if (window.LearnRender && typeof window.LearnRender.typeset === "function") {
      try { window.LearnRender.typeset(containerEl); } catch (e) { /* 描けなければ素の文字のまま */ }
    }
  }

  async function renderOpening(containerEl, courseId) {
    if (!containerEl) return;
    // 第2引数はコース文脈では courseId 文字列（従来どおり）、コーパス回遊層の
    // document 直付け議論では文脈オブジェクト。以降の courseId は「文脈キー」で、
    // コース文脈では courseId 文字列そのものなので挙動は変わらない。
    var cx = normalizeOpeningContext(courseId);
    ctx.kind = cx.kind;
    ctx.documentId = cx.documentId;
    ctx.onAsk = cx.onAsk;
    ctx.onSeed = cx.onSeed;
    courseId = cx.key;
    // document 文脈では ctx.courseId を触らない（CR2: 進行中のコース discuss
    // セッション＝着地判定・無活動タイマーの文脈を、回遊の閲覧で壊さない）。
    if (cx.kind === "course") ctx.courseId = cx.courseId;
    if (!courseId) return;

    // 既に同じ文脈で取得済みなら再フェッチせず即描画する（送信のたびに
    // renderMaterialRegion が呼ばれても毎回ネットワーク往復させないため）。
    if (openingCache.courseId === courseId && openingCache.data) {
      var cachedHtml = buildOpeningHtml(openingCache.data);
      if (cachedHtml && stillInOpeningContext(containerEl)) {
        containerEl.innerHTML = cachedHtml;
        typesetOpening(containerEl);
        bindOpeningEvents(containerEl);
        notifyOpeningShown(courseId);
      }
      return;
    }

    var reqId = ++openingReqSeq;
    try {
      var res = await apiFetch(cx.openingPath);
      if (!res.ok) return; // fail-closed: プレースホルダのまま
      var data = await res.json();
      if (reqId !== openingReqSeq) return; // 遅延応答ガード（別コースへ切替済み）
      if (!data || !data.available) return; // fail-closed
      var html = buildOpeningHtml(data);
      if (!html) return; // documents 空 → プレースホルダのまま
      openingCache = { courseId: courseId, data: data };
      if (stillInOpeningContext(containerEl)) {
        containerEl.innerHTML = html;
        typesetOpening(containerEl);
        bindOpeningEvents(containerEl);
        notifyOpeningShown(courseId);
      }
    } catch (e) {
      // fail-closed: プレースホルダのまま（フィクスチャ・偽データを出さない）
    }
  }

  // ── 分岐チップ（§3.4、app.js の renderAiContent から呼ばれる）────────────

  function renderBranchChips() {
    return '<div class="discuss-branch-chips">' +
      '<button type="button" class="discuss-branch-btn suggest-btn" data-discuss-branch="deep" data-suggest="' +
      esc("いまの回答の前提と根拠を、もう一段掘り下げてください。") + '">🔎 深掘り</button>' +
      '<button type="button" class="discuss-branch-btn suggest-btn" data-discuss-branch="wide" data-suggest="' +
      esc("いまの話題と隣り合う概念や、関連する別の論点に広げてください。") + '">🧭 横展開</button>' +
      '</div>';
  }

  // ── 活動通知・無活動タイムアウト（トリガー③）─────────────────────────

  function armInactivityTimer() {
    if (inactivityTimer) clearTimeout(inactivityTimer);
    inactivityTimer = setTimeout(function () {
      inactivityTimer = null;
      maybeShowLanding(ctx.courseId, "timeout");
    }, INACTIVITY_MS);
  }

  function clearInactivityTimer() {
    if (inactivityTimer) { clearTimeout(inactivityTimer); inactivityTimer = null; }
  }

  function notifyActivity() {
    turnCount += 1;
    armInactivityTimer();
  }

  // ── 着地画面（§3.5, consolidation）───────────────────────────────────

  function landingRoot() {
    return document.getElementById("discuss-landing-region");
  }

  var landingRootBound = false;

  function bindLandingRootOnce(root) {
    if (landingRootBound) return;
    landingRootBound = true;
    root.addEventListener("click", function (e) {
      if (e.target === root) skipLanding();
    });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && root && !root.hidden) skipLanding();
    });
  }

  function closeLanding() {
    var root = landingRoot();
    if (!root) return;
    root.hidden = true;
    root.innerHTML = "";
  }

  // 観測: 「読まずに閉じた」明示スキップ（ヘッダ×・フッタのスキップボタン・背景クリック・
  // Escape）。「挑戦する」「このトピックで続きを学ぶ」経由の close は landing_skipped に
  // 数えない（別イベントで区別する）。
  function skipLanding() {
    sendDiscussMetric("landing_skipped", {});
    closeLanding();
  }

  async function fetchDigest(path) {
    try {
      var res = await apiFetch(path);
      if (!res.ok) return { items: [] };
      var data = await res.json();
      return { items: Array.isArray(data && data.items) ? data.items : [] };
    } catch (e) {
      return { items: [] };
    }
  }

  async function fetchReconNext(courseId) {
    try {
      var res = await apiFetch(
        "/learning/courses/" + encodeURIComponent(courseId) +
        "/topics/" + encodeURIComponent(DISCUSS_TOPIC_ID) + "/reconstruction/next"
      );
      if (!res.ok) return null;
      var data = await res.json();
      return (data && data.item) ? data.item : null;
    } catch (e) {
      return null;
    }
  }

  // 理解サイクル Phase 1（LEAVE, §5.5）: 次に持ち越す問いの候補（当日セッションの
  // 本人痕跡）。並び順はサーバが決定する（最大5件・数値は出さない）。
  // buildLandingBodyHtml のシグネチャは既存テストが文字列一致で固定しているため
  // 引数を増やさず、この変数経由で受け渡す（maybeShowLanding が描画直前に更新する）。
  var _cycleLandingCandidates = [];

  async function fetchLandingCandidates(courseId) {
    try {
      var res = await apiFetch(
        "/learning/courses/" + encodeURIComponent(courseId) + "/cycle/landing-candidates"
      );
      if (!res.ok) return [];
      var data = await res.json();
      return Array.isArray(data && data.candidates) ? data.candidates : [];
    } catch (e) {
      return [];
    }
  }

  function cycleLeaveSectionHtml(candidates) {
    var html = '<div class="discuss-landing-section cycle-leave-section" id="cycle-leave-section">';
    html += '<div class="discuss-landing-section-hd">次に持ち越すなら、どの問いにしますか？</div>';
    (candidates || []).forEach(function (c) {
      var tid = esc(c.trace_id);
      var label = esc(c.label || "");
      // 第 23 波 F1（RD1 逐語）: 表示は切り詰めた label、保存するのは本文そのもの（text）。
      // 本文の無い印だけは label（印の種類の語）を保存する。
      var fullText = esc(c.text || c.label || "");
      html += '<button type="button" class="cycle-leave-option" data-cycle-leave-pick="' + tid +
        '" data-cycle-leave-text="' + fullText + '" title="' + fullText + '">' + label;
      if (c.revisit) html += '<span class="cycle-leave-chip">あとで戻る</span>';
      html += '</button>';
    });
    html += '<button type="button" class="cycle-leave-free-link" id="cycle-leave-free-link">自分の言葉で書く</button>';
    html += '<div class="cycle-leave-input" id="cycle-leave-input" hidden></div>';
    html += '</div>';
    return html;
  }

  // 「自分の言葉で書く」を押すと、リンクを隠して入力欄をその場に展開する
  // （openTensionInlineConfirm と同型のインライン展開パターン）。
  function openCycleLeaveFreeInput() {
    var link = document.getElementById("cycle-leave-free-link");
    var box = document.getElementById("cycle-leave-input");
    if (!link || !box) return;
    link.hidden = true;
    box.hidden = false;
    box.innerHTML =
      '<textarea rows="2" id="cycle-leave-free-textarea" placeholder="次に考えたい問いを書く（任意）"></textarea>' +
      '<div class="discuss-landing-card-actions">' +
      '<button type="button" class="discuss-landing-card-btn" id="cycle-leave-free-save">残す</button>' +
      '</div>';
    var ta = document.getElementById("cycle-leave-free-textarea");
    if (ta) ta.focus();
    var saveBtn = document.getElementById("cycle-leave-free-save");
    if (saveBtn) {
      saveBtn.addEventListener("click", function () {
        var text = ta ? (ta.value || "").trim() : "";
        if (!text) return;
        saveCycleCarryover(text, "", saveBtn);
      });
    }
  }

  // 選択 or 自由入力の確定。旧 carryover は role='carryover_question' の新規記録で
  // サーバ側が superseded に遷移させる（UC6・行削除しない）。
  async function saveCycleCarryover(text, sourceTraceId, btn) {
    if (!text) return;
    var body = { role: "carryover_question", text: text };
    if (sourceTraceId) body.source_trace_id = sourceTraceId;
    var section = document.getElementById("cycle-leave-section");
    if (btn) btn.disabled = true;
    var saved = await postCycleIntention(body);
    if (!saved) {
      showSaveFailed(section, btn);
      return;
    }
    sendDiscussMetric("cycle_carryover_saved", {});
    invalidateOpeningCache();
    if (section) {
      section.innerHTML =
        '<div class="discuss-landing-section-hd">次に持ち越すなら、どの問いにしますか？</div>' +
        '<div class="discuss-landing-card-done">次回の開幕で待っています。</div>';
    }
  }

  function tensionCardHtml(item) {
    var tid = esc(item.trace_id);
    return '<div class="discuss-landing-card" data-discuss-tension-card="' + tid + '">' +
      (item.context_label ? '<div class="discuss-landing-card-ctx">' + esc(item.context_label) + '</div>' : "") +
      '<div class="discuss-landing-card-quote">『' + esc(item.evidence_quote || "") + '』' +
      (item.paraphrase ? "——" + esc(item.paraphrase) : "") + '</div>' +
      '<div class="discuss-landing-card-actions">' +
      '<button type="button" class="discuss-landing-card-btn" data-discuss-tension-confirm="' + tid + '">' +
      '自分の言葉で残す</button>' +
      '<button type="button" class="discuss-landing-card-btn secondary" data-discuss-tension-dismiss="' + tid + '">' +
      '違う</button>' +
      '</div></div>';
  }

  // 帰属様相（doubt_type）の語彙。正本は
  // backend/core/structure_anchor/schema.py::DOUBT_TYPE_LABELS で、app.js の
  // ANCHOR_DOUBT_OPTIONS と同じ並び。このモジュールを自己完結させるため意図的に
  // 複製している（DISCUSS_TOPIC_ID と同じ方針）。
  var ANCHOR_DOUBT_OPTIONS = [
    { doubt_type: "definition", label: "定義がわからない" },
    { doubt_type: "justification_gap", label: "なぜ成り立つのか" },
    { doubt_type: "premise", label: "前提への疑い" },
    { doubt_type: "prior_conflict", label: "既有知識との衝突" },
    { doubt_type: "scope", label: "どこまで成り立つのか" },
    { doubt_type: "connection", label: "他とどう繋がるのか" },
  ];

  // 帰属候補カード。確定するのは「どこへの・どの様相の引っかかりだったか」（帰属）で
  // あって「理解」ではない。API が返す anchor_label / doubt_type_label を落として
  // 質問文だけを見せると、自分が書いた質問がそのまま返ってくるだけのカードになるため、
  // app.js の renderAnchorDigestCard と同じ問いかけの形に揃える（確定は本人のみ。P1）。
  function anchorCardHtml(item) {
    var tid = esc(item.trace_id);
    var where = item.anchor_label || item.anchor_type_label || "";
    var doubtLabel = item.doubt_type_label || "";
    var vague = !item.doubt_type || item.doubt_type === "unclassified" || !doubtLabel;
    var head;
    if (where && !vague) {
      head = 'この疑問は「' + esc(where) + '」の<b>' + esc(doubtLabel) + '</b>についてでしたか?';
    } else if (where) {
      head = 'この疑問は「' + esc(where) + '」についてでしたか?';
    } else if (!vague) {
      head = 'この疑問は<b>' + esc(doubtLabel) + '</b>についてでしたか?';
    } else {
      head = 'この疑問はどこへの引っかかりでしたか?';
    }
    var html = '<div class="discuss-landing-card" data-discuss-anchor-card="' + tid + '">';
    html += '<div class="discuss-landing-card-ctx">疑問の在り処' +
      (item.context_label ? ' · ' + esc(item.context_label) : "") + '</div>';
    html += '<div class="discuss-landing-card-head">' + head + '</div>';
    html += '<div class="discuss-landing-card-quote">『' + esc(item.question_text || "") + '』</div>';
    html += '<div class="discuss-landing-card-actions">';
    html += '<button type="button" class="discuss-landing-card-btn" data-discuss-anchor-confirm="' + tid + '">' +
      'そう、これ</button>';
    html += '<button type="button" class="discuss-landing-card-btn secondary" data-discuss-anchor-dismiss="' + tid + '">' +
      '違う</button>';
    html += '</div>';
    // 様相の訂正チップ（提案と違う様相ならタップでその doubt_type に訂正して確定する）。
    html += '<div class="discuss-landing-card-chips">';
    html += '<span class="discuss-landing-card-chips-hd">様相が違うなら:</span>';
    ANCHOR_DOUBT_OPTIONS.forEach(function (o) {
      if (o.doubt_type === item.doubt_type) return;
      html += '<button type="button" class="discuss-landing-card-btn secondary" ' +
        'data-discuss-anchor-correct="' + tid + '" data-discuss-anchor-doubt="' + esc(o.doubt_type) + '">' +
        esc(o.label) + '</button>';
    });
    html += '</div></div>';
    return html;
  }

  // 「今日の理解を自分の言葉で」（着地画面の先頭）。候補（tension / anchor）は本人が
  // 書いた発話から非同期 LLM が起こすため、質問しかしていない対話からは残す価値のある
  // 理解が生まれない。ここは候補生成を待たず、本人の記述をそのまま tension として
  // 残す唯一の直接経路（確定するのは本人・LLM 非経由。P1）。
  function reflectionSectionHtml() {
    var html = '<div class="discuss-landing-section">';
    html += '<div class="discuss-landing-section-hd">今日の理解を自分の言葉で</div>';
    html += '<p class="discuss-landing-section-body">議論して分かったこと・まだ引っかかっていることを1〜2文で。' +
      '書いたものはそのまま「わたしの地図」に残ります（あなたにだけ表示されます）。</p>';
    html += '<div class="discuss-landing-reflect" id="discuss-landing-reflect">';
    html += '<textarea id="discuss-landing-reflect-input" rows="2" ' +
      'placeholder="例: 感度が効くのは共振の幅の内側だけだと理解した。ただし雑音の効き方はまだ腑に落ちない。"></textarea>';
    html += '<div class="discuss-landing-card-actions">';
    html += '<button type="button" class="discuss-landing-card-btn" id="discuss-landing-reflect-save">残す</button>';
    html += '</div></div></div>';
    return html;
  }

  // 帰還の扉（docs/features/return_door_design.md §2.1/§2.2）: 着地画面末尾の
  // 「未来の自分への書き置き」。任意入力で、書き置きを促す確認ダイアログ・リマインドは
  // 出さない（RD3。保存成功時の控えめな事実文のみ）。脇の「今日のあなたの言葉」トレイは
  // **既定畳み**（details）で、開いたときに1回だけ todays-words をフェッチし、本人発話の
  // 逐語のみを列挙する（RD1: AI 応答を混ぜない。words[].text 以外は描画しない）。
  function leaveNoteSectionHtml() {
    var html = '<div class="discuss-landing-section" id="discuss-leave-note-section">';
    html += '<div class="discuss-landing-section-hd">未来の自分への書き置き</div>';
    html += '<p class="discuss-landing-section-body">次にこのコースを開いたときの自分に宛てて、' +
      '一言だけ残せます。任意です。書かなければ何も表示されません。</p>';
    html += '<div class="discuss-leave-note" id="discuss-leave-note">';
    html += '<textarea id="discuss-leave-note-input" rows="2" ' +
      'placeholder="任意・書かなくても進めます"></textarea>';
    html += '<div class="discuss-landing-card-actions">';
    html += '<button type="button" class="discuss-landing-card-btn" id="discuss-leave-note-save">残す</button>';
    html += '</div></div>';
    html += '<details class="discuss-todays-words" id="discuss-todays-words">';
    html += '<summary>今日のあなたの言葉</summary>';
    html += '<div class="discuss-todays-words-note">あなたの言葉（今日の発話の逐語）です。' +
      '押すと書き置きに引用されます。</div>';
    html += '<div class="discuss-todays-words-list" id="discuss-todays-words-list"></div>';
    html += '</details>';
    html += '</div>';
    return html;
  }

  // 「今日のあなたの言葉」トレイの中身。details を開いたときに1回だけフェッチする
  // （dataset.loaded ガード。着地画面は表示のたびに DOM を作り直すので自然にリセットされる）。
  // 描画は createElement + textContent のみ（RD1）。words[].text 以外のフィールドは
  // 描画しない（AI 応答・話者情報を混ぜる経路を作らない）。
  async function loadTodaysWordsOnce() {
    var list = document.getElementById("discuss-todays-words-list");
    if (!list || list.dataset.loaded === "true") return;
    list.dataset.loaded = "true";
    list.textContent = "読み込み中…";
    var data = null;
    var failed = false;
    try {
      var res = await apiFetch(
        "/learning/courses/" + encodeURIComponent(ctx.courseId) + "/cycle/todays-words"
      );
      if (res.ok) data = await res.json();
      else failed = true;
    } catch (e) {
      failed = true;
    }
    list.textContent = "";
    var words = (data && Array.isArray(data.words)) ? data.words : [];
    if (failed || !words.length) {
      var empty = document.createElement("div");
      empty.className = "discuss-muted";
      empty.textContent = failed ? "いまは表示できません。" : "今日の発話はまだありません。";
      list.appendChild(empty);
      return;
    }
    words.forEach(function (w) {
      var text = (w && typeof w.text === "string") ? w.text : "";
      if (!text) return;
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "discuss-todays-word";
      btn.textContent = text; // 本人発話の逐語のみ（RD1）
      btn.addEventListener("click", function () {
        // タップでその一文を書き置き欄へ引用（追記）する。
        var ta = document.getElementById("discuss-leave-note-input");
        if (!ta) return;
        ta.value = ta.value ? (ta.value + "\n" + text) : text;
        ta.focus();
      });
      list.appendChild(btn);
    });
    if (data && data.truncated) {
      var note = document.createElement("div");
      note.className = "discuss-muted";
      note.textContent = "最近の発話に絞って表示しています。";
      list.appendChild(note);
    }
  }

  // 書き置きの保存（既存 cycle/intention に role='leave_note' で相乗り）。saveReflection と
  // 同型: 失敗時は本人が書いた文章を消さず事実文を出す。成功時は控えめな事実文のみ（RD3）。
  async function saveLeaveNote() {
    var box = document.getElementById("discuss-leave-note");
    var input = document.getElementById("discuss-leave-note-input");
    if (!box || !input) return;
    var text = (input.value || "").trim();
    if (!text) { input.focus(); return; }
    var btn = document.getElementById("discuss-leave-note-save");
    if (btn) btn.disabled = true;
    var data = await postCycleIntention({ role: "leave_note", text: text });
    if (!data) {
      showSaveFailed(box, btn);
      return;
    }
    invalidateOpeningCache();
    box.innerHTML = '<div class="discuss-landing-card-done">残しました。' +
      '次にこのコースを開いたときに表示されます。</div>';
  }

  function landingShellHtml(bodyHtml) {
    return '' +
      '<div class="discuss-landing-panel" role="dialog" aria-label="今日の議論を終える">' +
      '<div class="discuss-landing-header">' +
      '<span class="discuss-landing-title">今日の議論を振り返る</span>' +
      '<button type="button" class="discuss-landing-close-btn" id="discuss-landing-skip-top-btn" title="閉じる">&times;</button>' +
      '</div>' +
      '<div class="discuss-landing-content" id="discuss-landing-content">' + bodyHtml + '</div>' +
      '<div class="discuss-landing-footer">' +
      '<div class="discuss-landing-skip-note">スキップしても、ここまでの記録は残ります。あとから「わたしの地図」で確認できます。</div>' +
      '<button type="button" class="discuss-landing-skip-btn" id="discuss-landing-skip-btn">スキップ</button>' +
      '</div>' +
      '</div>';
  }

  function bindLandingContentEvents(root, reconItem) {
    root.querySelectorAll("[data-discuss-tension-confirm]").forEach(function (btn) {
      btn.addEventListener("click", function () { openTensionInlineConfirm(this.getAttribute("data-discuss-tension-confirm")); });
    });
    root.querySelectorAll("[data-discuss-tension-dismiss]").forEach(function (btn) {
      btn.addEventListener("click", function () { dismissTensionCard(this.getAttribute("data-discuss-tension-dismiss")); });
    });
    root.querySelectorAll("[data-discuss-anchor-confirm]").forEach(function (btn) {
      btn.addEventListener("click", function () { confirmAnchorCard(this.getAttribute("data-discuss-anchor-confirm")); });
    });
    root.querySelectorAll("[data-discuss-anchor-dismiss]").forEach(function (btn) {
      btn.addEventListener("click", function () { dismissAnchorCard(this.getAttribute("data-discuss-anchor-dismiss")); });
    });
    // 様相の訂正チップ: 提案とは違う doubt_type で確定する（訂正も本人の操作。P1）。
    root.querySelectorAll("[data-discuss-anchor-correct]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        confirmAnchorCard(
          this.getAttribute("data-discuss-anchor-correct"),
          this.getAttribute("data-discuss-anchor-doubt") || ""
        );
      });
    });
    var reflectBtn = document.getElementById("discuss-landing-reflect-save");
    if (reflectBtn) reflectBtn.addEventListener("click", saveReflection);
    var reconBtn = document.getElementById("discuss-landing-recon-btn");
    if (reconBtn) {
      reconBtn.addEventListener("click", function () {
        sendDiscussMetric("landing_probe_clicked", {});
        closeLanding();
        var region = document.getElementById("reconstruction-region");
        if (!region) return;
        region.scrollIntoView({ behavior: "smooth", block: "center" });
        var openBtn = document.getElementById("recon-open-btn");
        if (openBtn) openBtn.click();
      });
    }
    var contBtn = document.getElementById("discuss-landing-continue-btn");
    if (contBtn) {
      contBtn.addEventListener("click", function () {
        sendDiscussMetric("landing_continue_clicked", {});
        closeLanding();
        if (window.discussReturnToSequential) window.discussReturnToSequential();
      });
    }
    // 理解サイクル Phase 1（LEAVE, §5.5）: 次に持ち越す問いの選択・自由入力。
    root.querySelectorAll("[data-cycle-leave-pick]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        saveCycleCarryover(
          this.getAttribute("data-cycle-leave-text") || "",
          this.getAttribute("data-cycle-leave-pick") || "",
          this
        );
      });
    });
    var cycleLeaveFreeLink = document.getElementById("cycle-leave-free-link");
    if (cycleLeaveFreeLink) {
      cycleLeaveFreeLink.addEventListener("click", openCycleLeaveFreeInput);
    }
    // 帰還の扉（return_door_design.md §2.1/§2.2）: 書き置きの保存と、
    // 「今日のあなたの言葉」トレイ（開いたときに1回だけフェッチ）。
    var leaveNoteSaveBtn = document.getElementById("discuss-leave-note-save");
    if (leaveNoteSaveBtn) leaveNoteSaveBtn.addEventListener("click", saveLeaveNote);
    var todaysWords = document.getElementById("discuss-todays-words");
    if (todaysWords) {
      todaysWords.addEventListener("toggle", function () {
        if (todaysWords.open) loadTodaysWordsOnce();
      });
    }
    // スキップボタン（ヘッダ×・フッタ）はシェル描画直後（maybeShowLanding）で
    // 既に配線済み — 読み込み中でも即スキップできるようにするため。ここで
    // 二重に bind しない。
  }

  function openTensionInlineConfirm(traceId) {
    var card = document.querySelector('[data-discuss-tension-card="' + traceId + '"]');
    if (!card) return;
    var actions = card.querySelector(".discuss-landing-card-actions");
    if (!actions) return;
    var box = document.createElement("div");
    box.className = "discuss-landing-card-input";
    box.innerHTML =
      '<textarea rows="2" placeholder="自分の言葉で言い直すと?（任意・空のままでも残せます）"></textarea>' +
      '<div class="discuss-landing-card-actions">' +
      '<button type="button" class="discuss-landing-card-btn">確定</button>' +
      '<button type="button" class="discuss-landing-card-btn secondary">やめる</button>' +
      '</div>';
    actions.replaceWith(box);
    var buttons = box.querySelectorAll("button");
    var confirmBtn = buttons[0];
    var cancelBtn = buttons[1];
    var ta = box.querySelector("textarea");
    if (ta) ta.focus();
    cancelBtn.addEventListener("click", function () {
      // actions は DOM から一時的に外しただけの同一ノード（クローンしていない）なので、
      // 元のイベントリスナーはそのまま残っている。再バインドすると他カードのボタンまで
      // 二重配線してしまうため、ここでは戻すだけにする。
      box.replaceWith(actions);
    });
    confirmBtn.addEventListener("click", async function () {
      sendDiscussMetric("landing_confirmed", { kind: "tension" });
      var text = ta ? (ta.value || "").trim() : "";
      try {
        await apiFetch("/learning/tension/" + encodeURIComponent(traceId) + "/confirm", {
          method: "POST", body: JSON.stringify({ learner_text: text }),
        });
      } catch (e) { /* best-effort */ }
      card.innerHTML = '<div class="discuss-landing-card-done">地図に置きました。</div>';
    });
  }

  async function dismissTensionCard(traceId) {
    var card = document.querySelector('[data-discuss-tension-card="' + traceId + '"]');
    sendDiscussMetric("landing_dismissed", { kind: "tension" });
    try {
      await apiFetch("/learning/tension/" + encodeURIComponent(traceId) + "/dismiss", {
        method: "POST", body: JSON.stringify({}),
      });
    } catch (e) { /* best-effort */ }
    if (card) card.remove();
  }

  // doubtType を渡すとその様相に訂正して確定する（空文字なら候補どおり確定）。
  // 帰属の確定・却下の応答は学習者向けに射影済み（IK-0411: ok / trace_id / status /
  // notice / 各ラベル / related_assumption.statement）。サーバの事実文 notice があれば
  // それをそのまま（textContent で）出し、無ければ従来の短い事実文に留める。
  async function readAnchorDecisionNotice(res) {
    if (!res || !res.ok) return "";
    try {
      var data = await res.json();
      return (data && typeof data.notice === "string") ? data.notice : "";
    } catch (e) {
      return "";
    }
  }

  function setAnchorCardDone(card, text) {
    if (!card) return;
    card.innerHTML = "";
    var done = document.createElement("div");
    done.className = "discuss-landing-card-done";
    done.textContent = text;
    card.appendChild(done);
  }

  async function confirmAnchorCard(traceId, doubtType) {
    var card = document.querySelector('[data-discuss-anchor-card="' + traceId + '"]');
    sendDiscussMetric("landing_confirmed", { kind: "anchor" });
    var notice = "";
    try {
      var res = await apiFetch("/learning/anchors/" + encodeURIComponent(traceId) + "/confirm", {
        method: "POST", body: JSON.stringify({ doubt_type: doubtType || "" }),
      });
      notice = await readAnchorDecisionNotice(res);
    } catch (e) { /* best-effort */ }
    setAnchorCardDone(card, notice || "地図に置きました。");
  }

  // 「今日の理解を自分の言葉で」の保存。候補の confirm と違い、失敗を握りつぶすと
  // 本人が書いた文章が消えるだけになるので、失敗時は入力を残したまま事実文を出す。
  async function saveReflection() {
    var box = document.getElementById("discuss-landing-reflect");
    var input = document.getElementById("discuss-landing-reflect-input");
    if (!box || !input) return;
    var text = (input.value || "").trim();
    if (!text) { input.focus(); return; }
    var btn = document.getElementById("discuss-landing-reflect-save");
    if (btn) btn.disabled = true;
    var ok = false;
    try {
      var res = await apiFetch(
        "/learning/courses/" + encodeURIComponent(ctx.courseId) + "/discuss/reflection",
        { method: "POST", body: JSON.stringify({ text: text }) }
      );
      ok = !!(res && res.ok);
    } catch (e) {
      ok = false;
    }
    if (!ok) {
      if (btn) btn.disabled = false;
      var err = box.querySelector(".discuss-landing-reflect-error");
      if (!err) {
        err = document.createElement("div");
        err.className = "discuss-landing-reflect-error";
        box.appendChild(err);
      }
      err.textContent = "保存できませんでした。入力はそのまま残しています。";
      return;
    }
    sendDiscussMetric("landing_reflection_saved", {});
    box.innerHTML = '<div class="discuss-landing-card-done">地図に置きました。</div>';
  }

  async function dismissAnchorCard(traceId) {
    var card = document.querySelector('[data-discuss-anchor-card="' + traceId + '"]');
    sendDiscussMetric("landing_dismissed", { kind: "anchor" });
    var notice = "";
    try {
      var res = await apiFetch("/learning/anchors/" + encodeURIComponent(traceId) + "/dismiss", {
        method: "POST", body: JSON.stringify({}),
      });
      notice = await readAnchorDecisionNotice(res);
    } catch (e) { /* best-effort */ }
    // 外したことの事実文があればカードの位置に残す（問いそのものは残っていると伝える）。
    if (notice) setAnchorCardDone(card, notice);
    else if (card) card.remove();
  }

  function buildLandingBodyHtml(tensionItems, anchorItems, reconItem) {
    var html = "";
    // 本人の言葉を先頭に置く（候補の有無に関わらず常に出す）。
    html += reflectionSectionHtml();
    html += '<div class="discuss-landing-section">';
    html += '<div class="discuss-landing-section-hd">今日話した内容を地図に置く</div>';
    if (tensionItems.length === 0 && anchorItems.length === 0) {
      html += '<div class="discuss-landing-empty">今回の対話からの候補はありません。' +
        '痕跡は残っており、後から「わたしの地図」で確認できます。</div>';
    } else {
      tensionItems.forEach(function (item) { html += tensionCardHtml(item); });
      anchorItems.forEach(function (item) { html += anchorCardHtml(item); });
    }
    // 設計 §9.1 軌道修正 #5: connect（他の理解とつなぐ）操作はこのモーダル内には
    // 実装しない（component/edge ピッカーを要し過大なため）。既存の別導線が
    // あることだけを事実文で示す。
    html += '<div class="discuss-muted discuss-landing-connect-note">候補を他の理解とつなぐ（接続）は、' +
      '「わたしの地図」の既存の導線から行えます。</div>';
    html += '</div>';

    // 理解サイクル Phase 1（LEAVE, §5.5）: 新規入力欄ではなく選択リスト。何も選ばず
    // 閉じても何も起きない（既存のスキップ動線に干渉しない）。
    html += cycleLeaveSectionHtml(_cycleLandingCandidates);

    if (reconItem) {
      html += '<div class="discuss-landing-section">';
      html += '<div class="discuss-landing-section-hd">理解の確認</div>';
      html += '<p class="discuss-landing-section-body">理解の確認に1問挑戦できます。</p>';
      html += '<button type="button" class="discuss-landing-btn" id="discuss-landing-recon-btn">挑戦する</button>';
      html += '</div>';
    }

    html += '<div class="discuss-landing-section">';
    html += '<div class="discuss-landing-section-hd">このトピックで続きを学ぶ</div>';
    html += '<button type="button" class="discuss-landing-btn" id="discuss-landing-continue-btn">' +
      'このトピックで続きを学ぶ</button>';
    html += '</div>';

    // 帰還の扉（return_door_design.md §2.1/§2.2）: 着地画面の末尾に書き置き欄を置く。
    html += leaveNoteSectionHtml();

    // Field Atlas 現在地チップ: 既にロード済みの状態からのみ安価に読む（新規APIは呼ばない）。
    // 現状 atlas-minimap.js は「いまここ」情報を外部から読める形で公開していないため、
    // fail-closed で常に非表示にする（実装可否は呼び出し元へ正直に報告する）。

    return html;
  }

  // 討議終了トリガー（① 明示終了 / ② discuss→通常トピック切替 / ③ 無活動タイムアウト）。
  // 直近表示済み（10分以内）または discuss での往復が0なら出さない（うるさくしない）。
  async function maybeShowLanding(courseId, reason) {
    clearInactivityTimer();
    if (courseId) ctx.courseId = courseId;
    if (!ctx.courseId) return;
    // 防御の二重化: switchCourse 側の Discuss.reset() 呼び出しが（将来の改修漏れ・
    // ログアウト等の未整備経路で）効かなかった場合でも、発火時点でアプリが表示して
    // いるコースと discuss セッションのコースが一致しなければ何もしない
    // （landing_shown メトリクスも送らない）。DI 未注入（getActiveCourseId が
    // 無い）ときは従来どおり常にチェックをスキップする後方互換。
    if (getActiveCourseId) {
      var activeCourseId = getActiveCourseId();
      if (activeCourseId && activeCourseId !== ctx.courseId) return;
    }
    if (turnCount <= 0) return;
    var now = Date.now();
    if (now - lastShownAt < SUPPRESS_MS) return;
    lastShownAt = now;
    turnCount = 0;

    var root = landingRoot();
    if (!root) return;
    bindLandingRootOnce(root);
    root.hidden = false;
    sendDiscussMetric("landing_shown", { reason: reason || "" });
    root.innerHTML = landingShellHtml('<div class="discuss-landing-loading">読み込み中…</div>');
    var contentEl = document.getElementById("discuss-landing-content");
    var skipBtn0 = document.getElementById("discuss-landing-skip-btn");
    if (skipBtn0) skipBtn0.addEventListener("click", skipLanding);
    var skipTop0 = document.getElementById("discuss-landing-skip-top-btn");
    if (skipTop0) skipTop0.addEventListener("click", skipLanding);

    var courseIdForFetch = ctx.courseId;
    var tensionDigest = { items: [] };
    var anchorDigest = { items: [] };
    var reconItem = null;
    _cycleLandingCandidates = [];
    try {
      var results = await Promise.all([
        fetchDigest("/learning/courses/" + encodeURIComponent(courseIdForFetch) + "/tension/digest"),
        fetchDigest("/learning/courses/" + encodeURIComponent(courseIdForFetch) + "/anchors/digest"),
        fetchReconNext(courseIdForFetch),
        fetchLandingCandidates(courseIdForFetch),
      ]);
      tensionDigest = results[0];
      anchorDigest = results[1];
      reconItem = results[2];
      _cycleLandingCandidates = results[3];
    } catch (e) { /* best-effort。空扱いで続行 */ }

    if (root.hidden) return; // その間にスキップ/閉じられていた
    if (contentEl) {
      contentEl.innerHTML = buildLandingBodyHtml(tensionDigest.items, anchorDigest.items, reconItem);
      typesetOpening(contentEl); // 着地画面も同じレンダラで（IK-1255）
      bindLandingContentEvents(root, reconItem);
    }
  }

  window.Discuss = {
    init: init,
    renderOpening: renderOpening,
    // コーパス回遊層 Phase B: document 直付けの議論ビューを閉じたときに呼ぶ。
    exitDocumentContext: exitDocumentContext,
    maybeShowLanding: maybeShowLanding,
    notifyActivity: notifyActivity,
    renderBranchChips: renderBranchChips,
    // コース切替・ログアウト時に呼ぶ。無活動タイマー・往復回数・開幕表示済み
    // フラグに加え、旧コースの discuss コンテキスト（ctx.courseId）も破棄する
    // （そうしないと reset 後に stale な courseId で着地判定が動きうる）。
    // lastShownAt（抑制窓）も必ず落とす — 残すと切替後の新しいコースの着地画面が
    // 最初の10分だけ「直近に出した」と誤判定されて出なくなる。
    reset: function () {
      clearInactivityTimer();
      turnCount = 0;
      lastShownAt = 0;
      openingShownCourseId = "";
      ctx.courseId = "";
      // コーパス回遊層 Phase B: document 直付けの文脈も残さない（コース文脈へ戻す）。
      ctx.kind = "course";
      ctx.documentId = "";
      ctx.onAsk = null;
      ctx.onSeed = null;
      _cycleLandingCandidates = [];
      invalidateOpeningCache();
      closeLanding();
    },
  };
})();
