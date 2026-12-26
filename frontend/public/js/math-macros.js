/*
 * math-macros.js — 数式描画（KaTeX）の共有の口（window.EGMath）。ES5。
 *
 * 正本の宣言（IK-1220〜1224・P-0014「面ごとに足さない」）:
 *   - 画面で KaTeX を呼ぶ箇所は **すべてこのファイルの EGMath.renderToString を通す**。
 *     マクロ表・パッケージ命令の展開・描画失敗時の代替をここ 1 箇所に置く
 *     （ガードレール: backend/tests/test_math_macros_ui_static.py）。
 *   - 論文が使うパッケージの命令（physics の \qty \dd \dv \pdv \vb \expval \abs \norm \order …、
 *     tensor の \tensor \indices、braket 系）は KaTeX が知らない。区切り記号を引数に取る形
 *     （\qty(…) / \qty[…]）は KaTeX の macros では受けられないので、描画の直前に
 *     expandPackageMacros で標準の LaTeX に書き換える。保存済みの式もこれで直る。
 *     同じ規則の Python 版は src/episteme_graph/agents/tex_package_macros.py（取り込み・
 *     キャンバス用のプレーンテキストが使う）。両者の一致は
 *     backend/tests/fixtures/tex_macros/package_macro_cases.json で固定する。
 *   - 描画できなかった式は、KaTeX の赤い生 TeX を見せず、素の式テキスト + 控えめな印
 *     （「この式は描画できませんでした」）に落とす。
 *   - 命令語（\phi）の直後に英字が続く箇所の空白は保つ（\phi X を \phiX にしない）。
 *
 * KaTeX は index.html では defer 読み込みなので、window.katex は呼び出しのたびに引く。
 */
(function (root) {
  "use strict";

  // KaTeX の macros に渡す単純な定義（引数は {…} のみ）。区切り記号を取る命令は
  // expandPackageMacros が先に書き換えるので、ここには「書き換え漏れの受け皿」だけを置く。
  var MACROS = {
    "\\ensuremath": "#1",
    "\\grad": "\\nabla",
    "\\curl": "\\nabla\\times",
    "\\laplacian": "\\nabla^2",
    "\\Tr": "\\operatorname{Tr}",
    "\\tr": "\\operatorname{tr}",
    "\\Res": "\\operatorname{Res}",
    "\\sgn": "\\operatorname{sgn}",
    "\\erf": "\\operatorname{erf}",
    "\\erfc": "\\operatorname{erfc}",
    "\\dd": "\\mathrm{d}",
    "\\vb": "\\mathbf{#1}",
    "\\vu": "\\hat{\\mathbf{#1}}",
    "\\va": "\\vec{#1}",
    "\\qty": "",
    "\\pqty": "\\left(#1\\right)",
    "\\bqty": "\\left[#1\\right]",
    "\\Bqty": "\\left\\{#1\\right\\}",
    "\\vqty": "\\left|#1\\right|",
    "\\abs": "\\left\\lvert #1\\right\\rvert",
    "\\norm": "\\left\\lVert #1\\right\\rVert",
    "\\order": "\\mathcal{O}\\left(#1\\right)",
    "\\expval": "\\left\\langle #1\\right\\rangle",
    "\\ev": "\\left\\langle #1\\right\\rangle",
    "\\eval": "\\left.#1\\right|",
    "\\comm": "\\left[#1,#2\\right]",
    "\\acomm": "\\left\\{#1,#2\\right\\}",
    "\\indices": "#1",
    // \\l は LaTeX では地の文の字（ł）で数式では未定義。物理の論文は \\l_P（プランク長）のように ℓ の意味で書く
    // （IK-1410）。プレーンテキスト側の同じ扱いは backend/core/theory_modules/schema.py の plain_math。
    "\\l": "\\ell"
  };

  var FAIL_NOTE = "この式は描画できませんでした";

  // ── 字句の読み取り（波括弧・角括弧・区切り記号） ─────────────────────────
  function skipWs(s, i) {
    while (i < s.length && (s.charAt(i) === " " || s.charAt(i) === "\t" || s.charAt(i) === "\n")) i++;
    return i;
  }

  // s[i] が open のとき、対応する close までの中身と次の位置を返す（\{ \} は数えない）。
  function readBalanced(s, i, open, close) {
    if (s.charAt(i) !== open) return null;
    var depth = 0;
    for (var k = i; k < s.length; k++) {
      var c = s.charAt(k);
      if (c === "\\") { k++; continue; }
      if (c === open) depth++;
      else if (c === close) {
        depth--;
        if (depth === 0) return { body: s.slice(i + 1, k), end: k + 1 };
      }
    }
    return null;
  }

  // | … | の対（入れ子の波括弧の中の | は数えない）。
  function readBars(s, i) {
    if (s.charAt(i) !== "|") return null;
    var depth = 0;
    for (var k = i + 1; k < s.length; k++) {
      var c = s.charAt(k);
      if (c === "\\") { k++; continue; }
      if (c === "{") depth++;
      else if (c === "}") depth--;
      else if (c === "|" && depth === 0) return { body: s.slice(i + 1, k), end: k + 1 };
    }
    return null;
  }

  // 引数 1 つ: {…} か、単独の 1 字句（英数字 1 字・命令語）。
  function readArg(s, i) {
    var j = skipWs(s, i);
    if (j >= s.length) return null;
    var c = s.charAt(j);
    if (c === "{") return readBalanced(s, j, "{", "}");
    if (c === "\\") {
      var m = /^\\([A-Za-z]+|.)/.exec(s.slice(j));
      return m ? { body: m[0], end: j + m[0].length } : null;
    }
    if (/[A-Za-z0-9]/.test(c)) return { body: c, end: j + 1 };
    return null;
  }

  function readBraced(s, i) {
    var j = skipWs(s, i);
    return s.charAt(j) === "{" ? readBalanced(s, j, "{", "}") : null;
  }

  function readOptional(s, i) {
    var j = skipWs(s, i);
    return s.charAt(j) === "[" ? readBalanced(s, j, "[", "]") : null;
  }

  // 区切り記号つきの中身（\qty の後ろ）。
  function readDelimited(s, i) {
    var j = skipWs(s, i);
    var c = s.charAt(j);
    var r;
    if (c === "(") { r = readBalanced(s, j, "(", ")"); return r && { open: "(", close: ")", body: r.body, end: r.end }; }
    if (c === "[") { r = readBalanced(s, j, "[", "]"); return r && { open: "[", close: "]", body: r.body, end: r.end }; }
    if (c === "{") { r = readBalanced(s, j, "{", "}"); return r && { open: "\\{", close: "\\}", body: r.body, end: r.end }; }
    if (c === "|") { r = readBars(s, j); return r && { open: "|", close: "|", body: r.body, end: r.end }; }
    return null;
  }

  // tensor の添字の列（^a_b^{cd}）を、添字ごとに {} で区切って並べる（\tensor{T}{^a_b} → T^{a}{}_{b}）。
  function staggerIndices(spec) {
    var out = [];
    var i = 0;
    var s = String(spec || "");
    while (i < s.length) {
      i = skipWs(s, i);
      var c = s.charAt(i);
      if (c !== "^" && c !== "_") { i++; continue; }
      var arg = readArg(s, i + 1);
      if (!arg) break;
      out.push(c + "{" + expandPackageMacros(arg.body) + "}");
      i = arg.end;
    }
    return out.join("{}");
  }

  function mathD(order) {
    return order ? "\\mathrm{d}^{" + order + "}" : "\\mathrm{d}";
  }

  // 1 命令の書き換え。戻り値 {text, end} か null（書き換えない）。
  function rewriteCommand(name, s, i) {
    var star = false;
    if (s.charAt(i) === "*") { star = true; i++; }
    var a, b, c, opt, r;
    switch (name) {
      case "qty":
        r = readDelimited(s, i);
        if (!r) return null;
        return { text: "\\left" + r.open + expandPackageMacros(r.body) + "\\right" + r.close, end: r.end };
      case "pqty": case "bqty": case "Bqty": case "vqty": case "abs": case "norm": case "order":
      case "expval": case "ev": case "vb": case "vu": case "va": case "ensuremath":
        a = name === "vb" || name === "vu" || name === "va" ? readArg(s, i) : readBraced(s, i);
        if (!a) return null;
        var body = expandPackageMacros(a.body);
        if (name === "pqty") return { text: "\\left(" + body + "\\right)", end: a.end };
        if (name === "bqty") return { text: "\\left[" + body + "\\right]", end: a.end };
        if (name === "Bqty") return { text: "\\left\\{" + body + "\\right\\}", end: a.end };
        if (name === "vqty") return { text: "\\left|" + body + "\\right|", end: a.end };
        if (name === "abs") return { text: "\\left\\lvert " + body + "\\right\\rvert ", end: a.end };
        if (name === "norm") return { text: "\\left\\lVert " + body + "\\right\\rVert ", end: a.end };
        if (name === "order") return { text: "\\mathcal{O}\\left(" + body + "\\right)", end: a.end };
        if (name === "ensuremath") return { text: "{" + body + "}", end: a.end };
        if (name === "vb") return { text: (star ? "\\boldsymbol{" : "\\mathbf{") + body + "}", end: a.end };
        if (name === "vu") return { text: "\\hat{" + (star ? "\\boldsymbol{" : "\\mathbf{") + body + "}}", end: a.end };
        if (name === "va") return { text: "\\vec{" + body + "}", end: a.end };
        // expval / ev: 引数 2 つなら ⟨ψ|A|ψ⟩
        b = readBraced(s, a.end);
        if (b) {
          var st = expandPackageMacros(b.body);
          return { text: "\\left\\langle " + st + "\\middle|" + body + "\\middle|" + st + "\\right\\rangle ", end: b.end };
        }
        return { text: "\\left\\langle " + body + "\\right\\rangle ", end: a.end };
      case "braket":
        a = readBraced(s, i);
        if (!a) return null;
        b = readBraced(s, a.end);
        if (!b) return null; // 1 引数の \braket{a|b} は KaTeX が自分で描く
        return { text: "\\left\\langle " + expandPackageMacros(a.body) + "\\middle|" + expandPackageMacros(b.body) + "\\right\\rangle ", end: b.end };
      case "comm": case "acomm":
        a = readBraced(s, i);
        b = a && readBraced(s, a.end);
        if (!b) return null;
        return {
          text: (name === "comm" ? "\\left[" : "\\left\\{") + expandPackageMacros(a.body) + "," +
            expandPackageMacros(b.body) + (name === "comm" ? "\\right]" : "\\right\\}"),
          end: b.end
        };
      case "dd":
        opt = readOptional(s, i);
        var after = opt ? opt.end : i;
        var j = skipWs(s, after);
        if (s.charAt(j) === "{") {
          a = readBalanced(s, j, "{", "}");
          if (a) return { text: mathD(opt && opt.body) + expandPackageMacros(a.body), end: a.end };
        }
        if (s.charAt(j) === "(") {
          a = readBalanced(s, j, "(", ")");
          if (a) return { text: mathD(opt && opt.body) + "\\left(" + expandPackageMacros(a.body) + "\\right)", end: a.end };
        }
        return { text: mathD(opt && opt.body), end: after };
      case "dv": case "pdv":
        var sym = name === "dv" ? "\\mathrm{d}" : "\\partial ";
        opt = readOptional(s, i);
        var start = opt ? opt.end : i;
        a = readBraced(s, start);
        if (!a) return null;
        b = readBraced(s, a.end);
        var pow = opt && opt.body ? "^{" + opt.body + "}" : "";
        if (!b) {
          // \dv{x} → d/dx（演算子の形）
          return { text: "\\frac{" + sym + pow + "}{" + sym + expandPackageMacros(a.body) + pow + "}", end: a.end };
        }
        c = name === "pdv" ? readBraced(s, b.end) : null;
        if (c) {
          return {
            text: "\\frac{" + sym + "^{2}" + expandPackageMacros(a.body) + "}{" + sym + expandPackageMacros(b.body) +
              " " + sym + expandPackageMacros(c.body) + "}",
            end: c.end
          };
        }
        return {
          text: "\\frac{" + sym + pow + expandPackageMacros(a.body) + "}{" + sym + expandPackageMacros(b.body) + pow + "}",
          end: b.end
        };
      case "tensor":
        var pre = readOptional(s, i);
        a = readBraced(s, pre ? pre.end : i);
        b = a && readBraced(s, a.end);
        if (!b) return null;
        return {
          text: (pre ? "{}" + staggerIndices(pre.body) : "") + "{" + expandPackageMacros(a.body) + "}" + staggerIndices(b.body),
          end: b.end
        };
      case "indices":
        a = readBraced(s, i);
        if (!a) return null;
        return { text: "{}" + staggerIndices(a.body), end: a.end };
      default:
        return null;
    }
  }

  var REWRITE = {
    qty: 1, pqty: 1, bqty: 1, Bqty: 1, vqty: 1, abs: 1, norm: 1, order: 1, expval: 1, ev: 1,
    vb: 1, vu: 1, va: 1, ensuremath: 1, braket: 1, comm: 1, acomm: 1, dd: 1, dv: 1, pdv: 1,
    tensor: 1, indices: 1
  };

  // 結合: 命令語で終わる文字列の直後に英字が来るときだけ空白を挟む（\phi + X → \phi X）。
  function joinTex(left, right) {
    if (!left) return right;
    if (!right) return left;
    if (/\\[A-Za-z]+$/.test(left) && /^[A-Za-z]/.test(right)) return left + " " + right;
    return left + right;
  }

  // パッケージの命令を標準の LaTeX に書き換える（決定論・例外を出さない）。
  function expandPackageMacros(tex) {
    var s = String(tex == null ? "" : tex);
    if (s.indexOf("\\") < 0) return s;
    var out = "";
    var i = 0;
    var guard = 0;
    while (i < s.length && guard++ < 20000) {
      var c = s.charAt(i);
      if (c !== "\\") { out += c; i++; continue; }
      var m = /^\\([A-Za-z]+)/.exec(s.slice(i));
      if (!m) { out += s.slice(i, i + 2); i += 2; continue; }
      var name = m[1];
      var next = i + m[0].length;
      if (REWRITE[name]) {
        var r = null;
        try { r = rewriteCommand(name, s, next); } catch (e) { r = null; }
        if (r) {
          out = joinTex(out, r.text);
          i = r.end;
          // 書き換え結果が命令語で終わり、次が英字なら空白を保つ
          if (/\\[A-Za-z]+$/.test(out) && /^[A-Za-z]/.test(s.charAt(i))) out += " ";
          continue;
        }
      }
      out += m[0];
      i = next;
    }
    if (i < s.length) out += s.slice(i);
    return out;
  }

  function katexLib() {
    var k = root.katex;
    return k && typeof k.renderToString === "function" ? k : null;
  }

  function escHtml(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  // 描画できなかった式の代替（素の式テキスト + 控えめな印）。
  function fallbackHtml(source, displayMode) {
    var tag = displayMode ? "div" : "span";
    return "<" + tag + ' class="eg-math-fallback" data-eg-math-failed="1" title="' + escHtml(FAIL_NOTE) + '">' +
      '<code class="eg-math-fallback-src">' + escHtml(source) + "</code>" +
      '<span class="eg-math-fallback-note" style="font-size:0.75em;opacity:0.6;margin-left:4px">（' +
      escHtml(FAIL_NOTE) + "）</span></" + tag + ">";
  }

  function isFailedHtml(html) {
    return typeof html === "string" && /katex-error/.test(html);
  }

  function mergeOptions(opts) {
    var o = {};
    var key;
    if (opts) for (key in opts) if (Object.prototype.hasOwnProperty.call(opts, key)) o[key] = opts[key];
    var macros = {};
    for (key in MACROS) if (Object.prototype.hasOwnProperty.call(MACROS, key)) macros[key] = MACROS[key];
    if (o.macros) for (key in o.macros) if (Object.prototype.hasOwnProperty.call(o.macros, key)) macros[key] = o.macros[key];
    o.macros = macros;
    o.throwOnError = false;
    if (o.strict === undefined) o.strict = "ignore";
    if (o.trust === undefined) o.trust = false;
    return o;
  }

  // 表示に要らない取り込みの残骸: 式番号の位置に入った参照キー（\tag{eq:d_k_def}）と \label{…}。
  // 参照キーは内部の名前で、KaTeX は \tag の中の _ を読めず式全体が描けなくなる。
  function stripLabelKeys(tex) {
    return String(tex || "")
      // 数式中の \. は LaTeX でも読めない（地の文のアクセント）。取り込みで残った句点として読む。
      .replace(/(^|[^\\])\\\.(?!\s*\{)/g, "$1.")
      .replace(/\\label\s*\{[^{}]*\}/g, "")
      .replace(/\\tag\*?\s*\{([^{}]*)\}/g, function (all, body) {
        return /[_:]/.test(body) ? "" : all;
      });
  }

  // 描画の直前に通す書き換え（パッケージの命令の展開 → 参照キーの除去）。
  function prepare(tex) {
    return stripLabelKeys(expandPackageMacros(tex));
  }

  // KaTeX が知らない命令（論文が自分で定義し、取り込みで展開できなかったもの）は、
  // 名前をそのまま等幅で見せて残りの式を描く（\H → 「\H」）。意味を推測して置き換えない。
  function unknownCommandOf(message) {
    var m = /Undefined control sequence: \\([A-Za-z]+)/.exec(message) ||
      /argument to '\\([A-Za-z]+)'/.exec(message);
    return m ? m[1] : null;
  }

  // 詰まって保存された命令（\phiX / \barW — 取り込みの空白落ち）を分け直す先頭の命令語。
  // KaTeX が未定義と言った名前だけに使う（\dots \multimap のような正しい命令は KaTeX が知っている）。
  // Python 側の同じ表は src/episteme_graph/agents/tex_package_macros.py の GLUED_PREFIX_COMMANDS。
  var GLUED_PREFIXES = [
    "alpha", "beta", "gamma", "delta", "epsilon", "varepsilon", "zeta", "eta",
    "theta", "vartheta", "iota", "kappa", "lambda", "mu", "nu", "xi", "pi",
    "varpi", "rho", "varrho", "sigma", "varsigma", "tau", "upsilon", "phi",
    "varphi", "chi", "psi", "omega",
    "Gamma", "Delta", "Theta", "Lambda", "Xi", "Pi", "Sigma", "Upsilon",
    "Phi", "Psi", "Omega",
    "bar", "hat", "tilde", "vec", "dot", "ddot", "check", "breve", "acute", "grave",
    "widehat", "widetilde", "overline", "underline",
    "partial", "nabla", "ell", "hbar"
  ];

  function splitGlued(name) {
    var best = "";
    for (var i = 0; i < GLUED_PREFIXES.length; i++) {
      var p = GLUED_PREFIXES[i];
      if (name.length > p.length && name.indexOf(p) === 0 && p.length > best.length) best = p;
    }
    return best ? "\\" + best + " " + name.slice(best.length) : null;
  }

  function showCommandName(tex, name) {
    var re = new RegExp("\\\\" + name + "(?![A-Za-z])", "g");
    // \texttt{\textbackslash …} は数式中でも \hbox{…} の中（地の文の扱い）でも読める。
    var split = splitGlued(name);
    if (split) return tex.replace(re, split);
    return tex.replace(re, "\\texttt{\\textbackslash " + name + "}");
  }

  // KaTeX の renderToString と同じ形。KaTeX が無い・描けないときは代替の HTML を返す
  // （呼び出し側が「描けたか」を見たいときは isFailed を使う）。
  function renderToString(expr, opts) {
    var source = String(expr == null ? "" : expr);
    var k = katexLib();
    var display = !!(opts && opts.displayMode);
    if (!k) return fallbackHtml(source, display);
    var tex = prepare(source);
    var strictOpts = mergeOptions(opts);
    strictOpts.throwOnError = true;
    for (var attempt = 0; attempt < 6; attempt++) {
      try {
        return k.renderToString(tex, strictOpts);
      } catch (e) {
        var name = unknownCommandOf(String((e && e.message) || ""));
        if (!name) break;
        var next = showCommandName(tex, name);
        if (next === tex) break;
        tex = next;
      }
    }
    // 最後の受け皿: KaTeX が部分的にでも描けた（式全体の katex-error にならない）ならそれを使う。
    try {
      var loose = mergeOptions(opts);
      var html = k.renderToString(tex, loose);
      if (html && !isFailedHtml(html)) return html;
    } catch (e2) { /* 代替へ */ }
    return fallbackHtml(source, display);
  }

  // auto-render（renderMathInElement）に渡す設定へマクロ表を足す。
  function autoRenderOptions(opts) {
    var o = mergeOptions(opts);
    o.preProcess = function (math) { return prepare(math); };
    return o;
  }

  root.EGMath = {
    MACROS: MACROS,
    FAIL_NOTE: FAIL_NOTE,
    expandPackageMacros: expandPackageMacros,
    prepare: prepare,
    joinTex: joinTex,
    splitGlued: splitGlued,
    renderToString: renderToString,
    autoRenderOptions: autoRenderOptions,
    isFailed: function (html) {
      return isFailedHtml(html) || (typeof html === "string" && html.indexOf("data-eg-math-failed") >= 0);
    },
    available: function () { return !!katexLib(); }
  };
})(typeof window !== "undefined" ? window : this);
