/**
 * Theory architecture diagram (module map drawn with icons and a block-diagram grammar).
 * Spec: docs/features/theory_architecture_diagram_design.md (AD1-AD9, sections 5 and 6).
 *
 * - ES5 / IIFE. Exposes window.TheoryArchitecture. Depends on vis-network only through mount().
 * - The glyph table GLYPHS is the single source of drawings. The set of keys must equal the
 *   server vocabulary (core.theory_modules.schema.ICON_FAMILIES plus ICON_FAMILY_OTHER); a test
 *   pins the equality. Family names shown to people always come from the DTO
 *   (icon_families / process_icons), never from this file.
 * - Glyphs are neutral line drawings. No server / router / database cylinder shapes (AD2).
 * - No counts anywhere (AD3): overflow of icons is shown with an ellipsis mark only.
 * - Internal ids are used only as vis node ids, never drawn or put in tooltips (AD9).
 * - mount() returns null whenever drawing is unavailable, so the caller can fall back
 *   to the plain box diagram (AD8).
 */
(function () {
  "use strict";

  // 24 x 24 filled silhouettes (drawn with the even-odd rule so holes stay open). Each outline is
  // different so parts can be told apart from a distance. Valid for both Path2D and an SVG path.
  var GLYPHS = {
    // tag with a hole
    defines: "M3 3h10l8 8-10 10-8-8z M8 5.8a1.7 1.7 0 1 1 0 3.4 1.7 1.7 0 0 1 0-3.4z",
    // three stacked blocks
    constructs: "M3 13h8v8H3z M13 13h8v8h-8z M8 3h8v8H8z",
    // ruler with notches
    normalizes: "M2 8h20v8H2z M5.5 8v4.5H7V8z M9.5 8v3H11V8z M13.5 8v4.5H15V8z M17.5 8v3H19V8z",
    // ramp
    linearizes: "M3 21L21 5v16z",
    // two wave ribbons
    approximates: "M2 7C5 3 8 3 12 7S19 11 22 7L22 11C19 15 16 15 12 11S5 7 2 11z M2 15C5 11 8 11 12 15S19 19 22 15L22 19C19 23 16 23 12 19S5 15 2 19z",
    // two arrows passing each other
    substitutes: "M3 4.5h12V2l6 4.5-6 4.5V8.5H3z M21 15.5H9V13l-6 4.5L9 22v-2.5h12z",
    // two bars
    solves: "M4 5.5h16v5H4z M4 13.5h16v5H4z",
    // funnel
    eliminates: "M3 4h18l-7 9v7l-4-2v-5z",
    // branching arrow
    derives: "M2 10.5h5l4-4.5V3l9 5.5-9 5.5v-3L7 13.5H2z M11 14l4-2 5 3-5 3-4-1.5z",
    // brackets around a block
    constrains: "M3 3h6v3H6v12h3v3H3z M21 3h-6v3h3v12h-3v3h6z M10 10h4v4h-4z",
    // magnifier
    diagnoses: "M10 2a8 8 0 1 0 4.9 14.3l5.4 5.4 1.9-1.9-5.4-5.4A8 8 0 0 0 10 2z M10 5a5 5 0 1 1 0 10 5 5 0 0 1 0-10z",
    // balance
    compares: "M11 3h2v3h8v2h-1.5l3 7a4 4 0 0 1-7 0l3-7H13v11h5v2H6v-2h5V8H8.5l3 7a4 4 0 0 1-7 0l3-7H3V6h8z",
    // diamond with a round hole
    other: "M12 2l10 10-10 10L2 12z M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z"
  };

  // Marks that are not process families (the validated family set above stays the server vocabulary).
  var MARK_GLYPHS = {
    // rail with ties (common-equation bar)
    rail: "M3 7h18v2H3z M3 15h18v2H3z M6 5h2v14H6z M11 5h2v14h-2z M16 5h2v14h-2z",
    // goal flag (result card)
    goal: "M5 2h2v20H5z M7 4h13l-3 4.5 3 4.5H7z"
  };

  // Badge colour and outline per process group (outline differs too, so colour is not the only cue).
  // Group keys are the server's icon_groups[].group values; names shown to people come from the DTO.
  var GROUP_STYLES = {
    place: { color: "#2563eb", shape: "circle" },
    transform: { color: "#d97706", shape: "square" },
    reduce: { color: "#059669", shape: "hexagon" },
    check: { color: "#9333ea", shape: "diamond" },
    other: { color: "#64748b", shape: "circle" },
    goal: { color: "#0891b2", shape: "circle" }
  };

  var FAMILY_OTHER = "other";

  var ZONE_NONE = "";
  var CARD_W = 304;
  var CARD_H = 112;
  var BUS_W = 340;
  var BUS_H = 56;
  var GAP_X = 64;
  var GAP_Y = 64;
  var BUS_GAP = 56;
  var ZONE_PAD = 14;
  var ZONE_LABEL_H = 56;
  var ZONE_GAP = 64;
  var BAND_GAP = 64;
  var ICON_SIZE = 20;
  var ICON_PAD_X = 12;
  var ICON_PAD_Y = 10;
  var BUS_HEAD_H = 28;
  // 札の縦の並び: 見出し（最大 2 行）→ 記号 → 絵柄 + 工程の言葉。見出しが無い札は記号を 1 行目に繰り上げる。
  var HEAD_TOP = 10;
  var HEAD_LINE_H = 24;
  var HEAD_MAX_LINES = 3;
  var BADGE_PAD = 12;
  var BUS_TEXT_LEFT = 42;
  var COLOR_CARD_BG = "#ffffff";
  var COLOR_CARD_BORDER = "#94a3b8";
  var COLOR_SELECTED = "#4f46e5";
  var SYMBOL_TOP_WITH_HEAD = 72;
  var CIRCLED = "①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳";
  var SINK_OUTPUTS_PREFIX = "結果の式: ";
  var TEXT_PAD_X = 12;
  // 全体を画面に収めた縮尺でも札の文字が読める大きさにする（実物の論文で確認: 12px では潰れた）。
  var FONT_FACE = "-apple-system, BlinkMacSystemFont, Segoe UI, sans-serif";
  var FONT_ROW1 = "15px " + FONT_FACE;
  var CARD_FONT = "16px " + FONT_FACE;
  var HEAD_FONT = "bold 19px " + FONT_FACE;
  var COLOR_SYMBOL = "#334155";
  var SMALL_FONT = "14px " + FONT_FACE;
  var SMALL_LINE_H = 17;
  var ZONE_TITLE_FONT = "bold 21px " + FONT_FACE;
  var ZONE_HINT_FONT = "14px " + FONT_FACE;
  var ZONE_TITLE_COLOR = "#334155";
  var ZONE_HINT_COLOR = "#64748b";
  var COLOR_SMALL = "#64748b";
  var LAYOUT_ASPECT_BIAS = 1.6;
  var BUS_PREFIX_TEXT = "共通に使う式";
  var NAME_FONT = "bold 21px " + FONT_FACE;
  var NAME_LINE_H = 26;
  var COLOR_MARK_NEUTRAL = "#64748b";
  var ELLIPSIS = "…";

  var COLOR_MODULE_BG = "#f8fafc";
  var COLOR_MODULE_BORDER = "#64748b";
  var COLOR_SINK_BG = "#ecfeff";
  var COLOR_SINK_BORDER = "#0891b2";
  var COLOR_BUS_BG = "#f1f5f9";
  var COLOR_BUS_BORDER = "#94a3b8";
  var COLOR_TEXT = "#0f172a";
  var COLOR_ZONE = "#94a3b8";
  var COLOR_EDGE = "#64748b";
  var COLOR_BUS_EDGE = "#94a3b8";

  // ------------------------------------------------------------------------
  // helpers
  // ------------------------------------------------------------------------

  function str(value) {
    return value == null ? "" : String(value);
  }

  function isOuter(module) {
    return !!(module && module.module_key && str(module.level || "outer") !== "inner");
  }

  function extend(target, source) {
    var out = {};
    var key;
    for (key in target) { if (Object.prototype.hasOwnProperty.call(target, key)) out[key] = target[key]; }
    for (key in source) { if (Object.prototype.hasOwnProperty.call(source, key)) out[key] = source[key]; }
    return out;
  }

  function plain(text) {
    return str(text).replace(/\$/g, "").replace(/\s+/g, " ").trim();
  }

  function familyKeys() {
    var keys = [];
    for (var key in GLYPHS) {
      if (Object.prototype.hasOwnProperty.call(GLYPHS, key)) keys.push(key);
    }
    return keys;
  }

  function glyphFor(family) {
    var key = str(family);
    return Object.prototype.hasOwnProperty.call(GLYPHS, key) ? GLYPHS[key] : GLYPHS[FAMILY_OTHER];
  }

  function escAttr(text) {
    return str(text).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  // Inline svg for the detail pane and the legend. Unknown families fall back to "other".
  function iconSvg(family, sizePx) {
    var size = parseInt(sizePx, 10);
    if (!(size > 0)) size = 16;
    return '<svg class="theory-arch-icon" width="' + size + '" height="' + size +
      '" viewBox="0 0 24 24" fill="currentColor" fill-rule="evenodd" aria-hidden="true" focusable="false">' +
      '<path d="' + escAttr(glyphFor(family)) + '"/></svg>';
  }

  // Badge outline polygon points in a 24 x 24 box (null = circle / rounded square handled by the caller).
  function shapeSvg(shape, color, sizePx) {
    var inner;
    if (shape === "square") inner = '<rect x="2" y="2" width="20" height="20" rx="5" fill="' + color + '"/>';
    else if (shape === "hexagon") inner = '<polygon points="12,1.5 21.5,6.7 21.5,17.3 12,22.5 2.5,17.3 2.5,6.7" fill="' + color + '"/>';
    else if (shape === "diamond") inner = '<polygon points="12,1.5 22.5,12 12,22.5 1.5,12" fill="' + color + '"/>';
    else inner = '<circle cx="12" cy="12" r="10.5" fill="' + color + '"/>';
    return '<svg class="theory-arch-icon" width="' + sizePx + '" height="' + sizePx +
      '" viewBox="0 0 24 24" aria-hidden="true" focusable="false">' + inner + "</svg>";
  }

  function groupStyleOf(group) {
    var key = str(group);
    return Object.prototype.hasOwnProperty.call(GROUP_STYLES, key) ? GROUP_STYLES[key] : GROUP_STYLES.other;
  }

  // family -> group key, from the DTO (no mapping table in this file). Unknown = "other".
  function groupMapOf(dto) {
    var map = {};
    var groups = (dto && dto.icon_groups) || [];
    for (var i = 0; i < groups.length; i++) {
      var fams = (groups[i] && groups[i].families) || [];
      for (var j = 0; j < fams.length; j++) map[str(fams[j])] = str(groups[i].group);
    }
    return map;
  }

  // ------------------------------------------------------------------------
  // model
  // ------------------------------------------------------------------------

  // Constants shared with the caller: which foundations become a bus bar (spec 5.2).
  // A bar is drawn only for an equation that concerns two or more outer modules
  // (producers and consumers together).
  function busFoundations(dto) {
    var outer = {};
    var modules = (dto && dto.modules) || [];
    for (var i = 0; i < modules.length; i++) {
      if (isOuter(modules[i])) outer[str(modules[i].module_key)] = true;
    }
    var list = [];
    var foundations = (dto && dto.foundations) || [];
    for (var j = 0; j < foundations.length; j++) {
      var foundation = foundations[j];
      if (!foundation) continue;
      var seen = {};
      var distinct = 0;
      var keys = (foundation.producer_module_keys || []).concat(foundation.consumer_module_keys || []);
      for (var k = 0; k < keys.length; k++) {
        var key = str(keys[k]);
        if (outer[key] && !seen[key]) { seen[key] = true; distinct += 1; }
      }
      if (distinct >= 2) list.push(foundation);
    }
    return list;
  }

  function gridCols(count) {
    if (count <= 1) return 1;
    if (count <= 4) return 2;
    return 3;
  }

  function buildModel(dto, opts) {
    opts = opts || {};
    var sinkPrefix = str(opts.sinkPrefix || "sink:");
    var busPrefix = str(opts.busPrefix || "bus:");
    var data = dto || {};
    var modules = [];
    var innerParents = {};
    var all = data.modules || [];
    var i;
    for (i = 0; i < all.length; i++) {
      var item = all[i];
      if (!item) continue;
      if (str(item.level) === "inner") {
        if (item.parent_module_key) innerParents[str(item.parent_module_key)] = true;
      } else if (isOuter(item)) {
        modules.push(item);
      }
    }
    var buses = busFoundations(data);
    var sinks = data.sinks || [];

    // zones in stage order
    var order = [];
    var seenStage = {};
    var preset = opts.stageOrder || [];
    var byStage = {};
    for (i = 0; i < modules.length; i++) {
      var stage = str(modules[i].dominant_stage || ZONE_NONE);
      if (!byStage[stage]) byStage[stage] = [];
      byStage[stage].push(modules[i]);
    }
    for (i = 0; i < preset.length; i++) {
      var presetKey = str(preset[i]);
      if (byStage[presetKey] && !seenStage[presetKey]) { seenStage[presetKey] = true; order.push(presetKey); }
    }
    for (i = 0; i < modules.length; i++) {
      var appeared = str(modules[i].dominant_stage || ZONE_NONE);
      if (!seenStage[appeared]) { seenStage[appeared] = true; order.push(appeared); }
    }

    // RT5: order the parts inside each zone by the centre of the parts they hand off to (stable,
    // two passes; parts without a counterpart keep their order and go after the connected ones).
    var neighbours = {};
    var moduleKeys = {};
    for (i = 0; i < modules.length; i++) moduleKeys[str(modules[i].module_key)] = true;
    var handoffs = data.edges || [];
    for (i = 0; i < handoffs.length; i++) {
      var hs = str(handoffs[i] && handoffs[i].source);
      var ht = str(handoffs[i] && handoffs[i].target);
      if (!moduleKeys[hs] || !moduleKeys[ht] || hs === ht) continue;
      (neighbours[hs] = neighbours[hs] || []).push(ht);
      (neighbours[ht] = neighbours[ht] || []).push(hs);
    }
    function reorderZones() {
      var pos = {};
      var zi, mi;
      for (zi = 0; zi < order.length; zi++) {
        var zl = byStage[order[zi]] || [];
        for (mi = 0; mi < zl.length; mi++) pos[str(zl[mi].module_key)] = zi * 1000 + mi;
      }
      for (zi = 0; zi < order.length; zi++) {
        var list = byStage[order[zi]] || [];
        var connected = [];
        var alone = [];
        for (mi = 0; mi < list.length; mi++) {
          var ns = neighbours[str(list[mi].module_key)] || [];
          if (!ns.length) { alone.push(list[mi]); continue; }
          var sum = 0;
          for (var ni = 0; ni < ns.length; ni++) sum += pos[ns[ni]];
          connected.push({ m: list[mi], avg: sum / ns.length, at: mi });
        }
        connected.sort(function (a, b) { return a.avg !== b.avg ? a.avg - b.avg : a.at - b.at; });
        byStage[order[zi]] = connected.map(function (c) { return c.m; }).concat(alone);
      }
    }
    reorderZones();
    reorderZones();
    // One adjacent-swap pass in the zone grid: parts handing off to each other in the same zone should
    // sit next to each other. A swap is kept only if the summed grid distance to same-zone partners
    // goes down (deterministic).
    function swapCost(list, cols) {
      var at = {};
      var total = 0;
      var li;
      for (li = 0; li < list.length; li++) at[str(list[li].module_key)] = li;
      for (li = 0; li < list.length; li++) {
        var ns = neighbours[str(list[li].module_key)] || [];
        for (var ni = 0; ni < ns.length; ni++) {
          if (at[ns[ni]] === undefined) continue;
          var pa = at[ns[ni]];
          total += Math.abs((li % cols) - (pa % cols)) + Math.abs(Math.floor(li / cols) - Math.floor(pa / cols));
        }
      }
      return total;
    }
    function swapPass() {
      for (var zi = 0; zi < order.length; zi++) {
        var list = byStage[order[zi]] || [];
        var cols = gridCols(list.length);
        for (var si = 0; si + 1 < list.length; si++) {
          var before = swapCost(list, cols);
          var tmp = list[si]; list[si] = list[si + 1]; list[si + 1] = tmp;
          if (swapCost(list, cols) >= before) { tmp = list[si]; list[si] = list[si + 1]; list[si + 1] = tmp; }
        }
      }
    }
    swapPass();

    var nodes = [];
    var nodeById = {};
    function addNode(node) {
      nodes.push(node);
      nodeById[node.id] = node;
    }

    // top rows: bus bars (those with no producing module first)
    var busOrder = [];
    for (i = 0; i < buses.length; i++) busOrder.push({ foundation: buses[i], index: i });
    busOrder.sort(function (a, b) {
      var aFirst = (a.foundation.producer_module_keys || []).length ? 1 : 0;
      var bFirst = (b.foundation.producer_module_keys || []).length ? 1 : 0;
      if (aFirst !== bFirst) return aFirst - bFirst;
      return a.index - b.index;
    });
    // Row width follows the canvas aspect ratio so the whole diagram fits the screen.
    var aspect = opts.aspect > 0 ? opts.aspect : 1.6;
    var zoneDims = [];
    var area = 0;
    var widest = CARD_W + 2 * ZONE_PAD;
    for (i = 0; i < order.length; i++) {
      var cnt = (byStage[order[i]] || []).length;
      var c0 = gridCols(cnt);
      var zw = c0 * CARD_W + (c0 - 1) * GAP_X + 2 * ZONE_PAD;
      var zh = Math.ceil(cnt / c0) * CARD_H + (Math.ceil(cnt / c0) - 1) * GAP_Y + 2 * ZONE_PAD + ZONE_LABEL_H;
      zoneDims.push({ w: zw, h: zh, cols: c0 });
      area += (zw + ZONE_GAP) * (zh + ZONE_GAP);
      if (zw > widest) widest = zw;
    }
    // Pick the wrap width whose packed result is closest to the canvas aspect. (A single
    // sqrt(area * aspect) estimate ignored the waste of row packing and the bus / sink rows, and
    // produced a tall, narrow column that shrank to a third of the canvas.)
    function packedSize(maxW) {
      var cx = 0, rowH = 0, totalH = 0, usedW = 0;
      for (var z = 0; z < zoneDims.length; z++) {
        if (cx > 0 && cx + zoneDims[z].w > maxW) { totalH += rowH + ZONE_GAP; cx = 0; rowH = 0; }
        cx += zoneDims[z].w + ZONE_GAP;
        if (cx - ZONE_GAP > usedW) usedW = cx - ZONE_GAP;
        if (zoneDims[z].h > rowH) rowH = zoneDims[z].h;
      }
      totalH += rowH;
      var perRow = Math.max(1, Math.floor((Math.max(maxW, BUS_W) + BUS_GAP) / (BUS_W + BUS_GAP)));
      var busRows = Math.ceil(busOrder.length / perRow);
      totalH += busRows * (BUS_H + BUS_GAP) + (busRows ? BAND_GAP : 0) + CARD_H + BAND_GAP;
      return { w: Math.max(usedW, widest), h: totalH };
    }
    var ROW_MAX_W = widest;
    var bestScore = Infinity;
    var totalW = 0;
    for (i = 0; i < zoneDims.length; i++) totalW += zoneDims[i].w + ZONE_GAP;
    for (var step = 0; step <= 12; step++) {
      var candidate = widest + (Math.max(totalW, widest) - widest) * step / 12;
      var size = packedSize(candidate);
      var score = Math.abs(Math.log((size.w / Math.max(1, size.h)) / aspect));
      if (score < bestScore - 1e-9) { bestScore = score; ROW_MAX_W = candidate; }
    }
    var x = 0;
    var y = busOrder.length ? BUS_HEAD_H : 0;
    for (i = 0; i < busOrder.length; i++) {
      if (x > 0 && x + BUS_W > ROW_MAX_W) { x = 0; y += BUS_H + BUS_GAP; }
      addNode({
        id: busPrefix + busOrder[i].index, kind: "bus", data: busOrder[i].foundation,
        w: BUS_W, h: BUS_H, x: x + BUS_W / 2, y: y + BUS_H / 2
      });
      x += BUS_W + BUS_GAP;
    }
    var midTop = busOrder.length ? y + BUS_H + BAND_GAP : 0;

    // middle: zones left to right, wrapping
    var zones = [];
    var cursorX = 0;
    var rowTop = midTop;
    var rowHeight = 0;
    for (i = 0; i < order.length; i++) {
      var members = byStage[order[i]] || [];
      var cols = zoneDims[i].cols;
      var zoneW = zoneDims[i].w;
      var zoneH = zoneDims[i].h;
      if (cursorX > 0 && cursorX + zoneW > ROW_MAX_W) {
        cursorX = 0;
        rowTop += rowHeight + ZONE_GAP;
        rowHeight = 0;
      }
      var ids = [];
      for (var m = 0; m < members.length; m++) {
        var col = m % cols;
        var row = Math.floor(m / cols);
        var id = str(members[m].module_key);
        ids.push(id);
        addNode({
          id: id, kind: "module", data: members[m], hasInner: !!innerParents[id],
          w: CARD_W, h: CARD_H,
          x: cursorX + ZONE_PAD + col * (CARD_W + GAP_X) + CARD_W / 2,
          y: rowTop + ZONE_PAD + ZONE_LABEL_H + row * (CARD_H + GAP_Y) + CARD_H / 2
        });
      }
      zones.push({ stage: order[i], ids: ids });
      cursorX += zoneW + ZONE_GAP;
      if (zoneH > rowHeight) rowHeight = zoneH;
    }

    // bottom: result sinks
    var sinkTop = rowTop + rowHeight + (rowHeight ? BAND_GAP : 0);
    var sx = 0;
    var sy = sinkTop;
    for (i = 0; i < sinks.length; i++) {
      if (!sinks[i]) continue;
      if (sx > 0 && sx + CARD_W > ROW_MAX_W) { sx = 0; sy += CARD_H + GAP_Y; }
      addNode({
        id: sinkPrefix + i, kind: "sink", data: sinks[i],
        w: CARD_W, h: CARD_H, x: sx + CARD_W / 2, y: sy + CARD_H / 2
      });
      sx += CARD_W + GAP_X;
    }

    // edges
    var edges = [];
    var edgeIndex = 0;
    function addEdge(source, target, label, kind) {
      if (!nodeById[source] || !nodeById[target] || source === target) return;
      edges.push({ id: "arch-edge-" + edgeIndex, from: source, to: target, title: label || "", kind: kind });
      edgeIndex += 1;
    }
    var outerEdges = data.edges || [];
    for (i = 0; i < outerEdges.length; i++) {
      var edge = outerEdges[i] || {};
      if (!nodeById[str(edge.source)] || nodeById[str(edge.source)].kind !== "module") continue;
      if (!nodeById[str(edge.target)] || nodeById[str(edge.target)].kind !== "module") continue;
      var labels = [];
      var rawLabels = (edge.visual_equation_labels && edge.visual_equation_labels.length)
        ? edge.visual_equation_labels : (edge.equation_labels || []);
      for (var l = 0; l < rawLabels.length; l++) {
        if (plain(rawLabels[l])) labels.push(plain(rawLabels[l]));
      }
      addEdge(str(edge.source), str(edge.target), labels.join("、"), "handoff");
    }
    for (i = 0; i < buses.length; i++) {
      var busId = busPrefix + i;
      var f = buses[i];
      var producers = f.producer_module_keys || [];
      var consumers = f.consumer_module_keys || [];
      var p;
      for (p = 0; p < producers.length; p++) addEdge(str(producers[p]), busId, "", "bus");
      for (p = 0; p < consumers.length; p++) addEdge(busId, str(consumers[p]), "", "bus");
    }
    for (i = 0; i < sinks.length; i++) {
      var sources = (sinks[i] && sinks[i].source_module_keys) || [];
      for (var s = 0; s < sources.length; s++) addEdge(str(sources[s]), sinkPrefix + i, "", "sink");
    }

    var groupOf = groupMapOf(data);
    for (i = 0; i < nodes.length; i++) {
      if (nodes[i].kind === "bus") continue;
      nodes[i].badgeFamily = badgeFamilyOf(nodes[i]);
      nodes[i].badgeGroup = groupOf[nodes[i].badgeFamily] || "other";
    }
    return { nodes: nodes, nodeById: nodeById, edges: edges, zones: zones, groupOf: groupOf };
  }

  // ------------------------------------------------------------------------
  // canvas drawing
  // ------------------------------------------------------------------------

  var pathCache = {};
  var markPathCache = {};

  function pathFor(family) {
    var key = str(family);
    if (!Object.prototype.hasOwnProperty.call(GLYPHS, key)) key = FAMILY_OTHER;
    if (!pathCache[key]) pathCache[key] = new window.Path2D(GLYPHS[key]);
    return pathCache[key];
  }

  function roundRectPath(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.arcTo(x + w, y, x + w, y + r, r);
    ctx.lineTo(x + w, y + h - r);
    ctx.arcTo(x + w, y + h, x + w - r, y + h, r);
    ctx.lineTo(x + r, y + h);
    ctx.arcTo(x, y + h, x, y + h - r, r);
    ctx.lineTo(x, y + r);
    ctx.arcTo(x, y, x + r, y, r);
    ctx.closePath();
  }

  function drawGlyph(ctx, family, left, top, size, color) {
    ctx.save();
    ctx.translate(left, top);
    var scale = size / 24;
    ctx.scale(scale, scale);
    ctx.fillStyle = color;
    ctx.fill(pathFor(family), "evenodd");
    ctx.restore();
  }

  function markPath(key) {
    if (!markPathCache[key]) markPathCache[key] = new window.Path2D(MARK_GLYPHS[key]);
    return markPathCache[key];
  }

  function drawMarkGlyph(ctx, key, left, top, size, color) {
    ctx.save();
    ctx.translate(left, top);
    var scale = size / 24;
    ctx.scale(scale, scale);
    ctx.fillStyle = color;
    ctx.fill(markPath(key), "evenodd");
    ctx.restore();
  }

  // Badge outline path for a group (circle / rounded square / hexagon / diamond) in a box.
  function badgeOutline(ctx, shape, left, top, d) {
    var cx = left + d / 2;
    var cy = top + d / 2;
    var r = d / 2;
    ctx.beginPath();
    if (shape === "square") {
      roundRectPath(ctx, left, top, d, d, d * 0.22);
    } else if (shape === "hexagon") {
      for (var k = 0; k < 6; k++) {
        var ang = Math.PI / 6 + k * Math.PI / 3 + Math.PI / 6;
        var px = cx + r * Math.cos(ang);
        var py = cy + r * Math.sin(ang);
        if (k === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
      }
      ctx.closePath();
    } else if (shape === "diamond") {
      ctx.moveTo(cx, top);
      ctx.lineTo(left + d, cy);
      ctx.lineTo(cx, top + d);
      ctx.lineTo(left, cy);
      ctx.closePath();
    } else {
      ctx.arc(cx, cy, r, 0, Math.PI * 2);
    }
  }

  function drawBadge(ctx, badge) {
    var st = groupStyleOf(badge.group);
    ctx.save();
    badgeOutline(ctx, st.shape, badge.left, badge.top, badge.size);
    ctx.fillStyle = st.color;
    ctx.fill();
    var inset = badge.size * (st.shape === "diamond" || st.shape === "hexagon" ? 0.24 : 0.2);
    var gs = badge.size - 2 * inset;
    if (badge.goal) drawMarkGlyph(ctx, "goal", badge.left + inset, badge.top + inset, gs, "#ffffff");
    else drawGlyph(ctx, badge.family, badge.left + inset, badge.top + inset, gs, "#ffffff");
    ctx.restore();
  }

  // 主役のバッジの角に重ねる手法の型の印（method_cards_design.md §7 / §21.5）。印の文字は DTO の
  // primary_mark.mark をそのまま描く（型 → 印の表をこの JS に持たない）。確定・語で決まった型 = 塗り、
  // AI の候補（reading === "candidate"）= 輪郭だけ。
  function drawKindMark(ctx, primaryMark, badge) {
    var text = primaryMark ? plain(primaryMark.mark) : "";
    if (!text || !badge) return;
    var candidate = str(primaryMark.reading) === "candidate";
    ctx.save();
    var size = Math.max(14, Math.round(badge.size * 0.42));
    ctx.font = "bold " + Math.round(size * 0.66) + "px " + FONT_FACE;
    var w = Math.max(size, ctx.measureText(text).width + 8);
    var right = badge.left + badge.size + Math.round(size * 0.35);
    var top = badge.top - Math.round(size * 0.35);
    roundRectPath(ctx, right - w, top, w, size, size / 2);
    ctx.fillStyle = candidate ? "#ffffff" : COLOR_TEXT;
    ctx.fill();
    ctx.lineWidth = 1.5;
    ctx.strokeStyle = candidate ? COLOR_MARK_NEUTRAL : "#ffffff";
    if (candidate && ctx.setLineDash) ctx.setLineDash([3, 2]);
    ctx.stroke();
    if (ctx.setLineDash) ctx.setLineDash([]);
    ctx.fillStyle = candidate ? COLOR_TEXT : "#ffffff";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(text, right - w / 2, top + size / 2 + 1);
    ctx.restore();
  }

  // Corner mark for the confirmation state: "？" = unconfirmed, "△" = partly confirmed.
  function drawStateMark(ctx, mark, right, top) {
    if (!mark) return;
    ctx.save();
    var cx = right - 16;
    var cy = top + 16;
    if (mark === "unconfirmed") {
      ctx.beginPath();
      ctx.arc(cx, cy, 10, 0, Math.PI * 2);
      ctx.fillStyle = COLOR_MARK_NEUTRAL;
      ctx.fill();
      ctx.fillStyle = "#ffffff";
      ctx.font = "bold 14px " + FONT_FACE;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText("？", cx, cy + 1);
    } else if (mark === "partial") {
      ctx.beginPath();
      ctx.moveTo(cx, cy - 10);
      ctx.lineTo(cx + 10, cy + 8);
      ctx.lineTo(cx - 10, cy + 8);
      ctx.closePath();
      ctx.fillStyle = "#f8fafc";
      ctx.fill();
      ctx.lineWidth = 2;
      ctx.strokeStyle = COLOR_MARK_NEUTRAL;
      ctx.lineJoin = "round";
      ctx.stroke();
    }
    ctx.restore();
  }

  // At most two lines; the last line ends with an ellipsis mark when text remains.
  function fitLines(ctx, text, maxWidth, maxLines) {
    var value = plain(text);
    var lines = [];
    var rest = value;
    while (rest && lines.length < maxLines) {
      var end = rest.length;
      while (end > 1 && ctx.measureText(rest.slice(0, end)).width > maxWidth) end -= 1;
      var last = lines.length === maxLines - 1;
      if (end < rest.length && last) {
        var cut = end;
        while (cut > 1 && ctx.measureText(rest.slice(0, cut) + ELLIPSIS).width > maxWidth) cut -= 1;
        lines.push(rest.slice(0, cut) + ELLIPSIS);
        rest = "";
      } else {
        lines.push(rest.slice(0, end));
        rest = rest.slice(end);
      }
    }
    return lines;
  }

  // Measurement context for hit areas (shared by drawing and iconAt through cardLayout).
  var scratchCtx = null;
  function measureWidth(text, font) {
    try {
      if (!scratchCtx) scratchCtx = document.createElement("canvas").getContext("2d");
      scratchCtx.font = font;
      return scratchCtx.measureText(text).width;
    } catch (e) {
      return str(text).length * 15;
    }
  }

  function cornerRadius(node) {
    return node.kind === "bus" ? Math.round(node.h / 2) : 10;
  }

  // The box actually drawn for a part. vis reports a bounding box grown by the corner radius on
  // every side (Box#updateBoundingBox adds borderRadius as a margin), so contents laid out from the
  // raw box sat on the border and bus labels started outside the bar. Shrink it back here; drawing,
  // icon hit-testing and zone frames all go through this one function.
  function visibleBox(network, node) {
    var bb = network.getBoundingBox(node.id);
    if (!bb) return null;
    var r = cornerRadius(node);
    if (bb.right - bb.left <= 2 * r || bb.bottom - bb.top <= 2 * r) return bb;
    return { left: bb.left + r, top: bb.top + r, right: bb.right - r, bottom: bb.bottom - r };
  }

  // 見出し（札で一番大きく濃い字）。モジュールは headline、水色の札は固定の見出し。
  // 日本語の説明（AI の候補を含む）から取れた見出しだけを札の見出しにする。英語の要約は札に出さない。
  function aiHeadlineOf(node) {
    var data = node.data || {};
    if (str(data.headline_source) !== "explanation") return "";
    return plain(data.headline);
  }

  // 見出し（札で一番大きく濃い字）。モジュールは日本語の説明の 1 文、無ければ「工程の言葉（2 つまで）: 記号」。
  // 水色の札は固定の見出し。
  // 名前の無い札の見出し（IK-1275）: 主役の工程の日本語 1 語 + 理論対象の記号（2 つまで）の 1 行。
  // 説明の 1 文（日本語でも英語でも）は札に載せず詳細ペインに置く — 文が札の字を潰していた。
  var CARD_SYMBOLS_MAX = 2;

  function primaryWordOf(node) {
    var data = node.data || {};
    var icons = data.process_icons || [];
    var primary = str(data.primary_family);
    for (var i = 0; i < icons.length; i++) {
      if (icons[i] && str(icons[i].family) === primary && plain(icons[i].label)) return plain(icons[i].label);
    }
    return icons.length && icons[0] ? plain(icons[0].label) : "";
  }

  function cardSymbolsOf(node) {
    var data = node.data || {};
    var text = plain(data.visual_theory_object);
    // 英語の文（A層の主張の本文）は記号ではないので札に出さない。
    if (!text || /[A-Za-z]{3,}\s+[A-Za-z]{3,}/.test(text)) return "";
    var parts = text.split("、");
    return parts.slice(0, CARD_SYMBOLS_MAX).join("、") + (parts.length > CARD_SYMBOLS_MAX ? " ほか" : "");
  }

  function headTextOf(node) {
    var data = node.data || {};
    if (node.kind === "sink") return plain(data.heading);
    if (node.kind !== "module") return "";
    var word = primaryWordOf(node);
    var symbol = cardSymbolsOf(node);
    if (word && symbol) return word + ": " + symbol;
    return word || symbol;
  }

  // 札の 2 行目は出さない（見出しに記号を織り込んだ）。
  function symbolTextOf(node) {
    return "";
  }

  // 短い名前（live な名前があるときだけ。AI の候補を含む）。
  function nameTextOf(node) {
    var data = node.data || {};
    return data.name && plain(data.name.text) ? plain(data.name.text) : "";
  }

  function badgeFamilyOf(node) {
    var data = node.data || {};
    if (node.kind === "sink") return str(data.primary_family || data.family || FAMILY_OTHER);
    var icons = data.process_icons || [];
    var first = icons.length && icons[0] ? str(icons[0].family) : "";
    return str(data.primary_family || first || FAMILY_OTHER);
  }

  // Single source of positions for the contents of a part, from its REAL vis bounding box
  // ({left, top, right, bottom} in canvas coordinates). Drawing and iconAt both use this, so a
  // drawn icon and its hit area can never disagree. hits = clickable icon areas (badge + small items).
  function cardLayout(node, box) {
    var left = box.left;
    var top = box.top;
    var w = box.right - box.left;
    var h = box.bottom - box.top;
    var hits = [];
    var badge = null;
    var textLeft = left + (node.kind === "bus" ? BUS_TEXT_LEFT : TEXT_PAD_X);
    if (node.kind !== "bus") {
      var d = Math.round(h * 0.4);
      badge = {
        left: left + BADGE_PAD, top: top + BADGE_PAD, size: d, family: node.badgeFamily,
        group: node.kind === "sink" ? "goal" : node.badgeGroup, goal: node.kind === "sink"
      };
      // The badge is the only clickable icon (the small family row is in the detail pane).
      hits.push({ left: badge.left, top: badge.top, w: d, h: d, family: node.badgeFamily });
      textLeft = left + BADGE_PAD + d + BADGE_PAD;
    }
    return {
      left: left, top: top, w: w, h: h, badge: badge, hits: hits,
      textLeft: textLeft, textW: left + w - TEXT_PAD_X - textLeft
    };
  }

  function nodeTextOf(node) {
    var data = node.data || {};
    if (node.kind === "bus") {
      // サーバが $…$ を落とした visual_label を先に使う（無い旧 DTO は表示ラベルの $ だけ外す）。
      return plain(data.visual_label) || plain(data.display_label);
    }
    if (node.kind === "sink") {
      var outs = plain(data.visual_outputs) || plain(data.visual_label);
      return outs ? SINK_OUTPUTS_PREFIX + outs : "";
    }
    var text = plain(data.visual_theory_object);
    if (!text) text = plain(data.visual_label);
    if (!text) text = plain(data.label);
    return text;
  }

  // graphView の vis ノード仕様（段階の色のグループ・裏付けの枠）を、札の見た目の指定に読み替える。
  // 色と枠の規則そのものは graphView が正本で、ここは読むだけ（AD4: 通常 / 細線 / 点線を保つ）。
  function styleFromVisSpec(spec, groups) {
    spec = spec || {};
    var group = (groups && groups[spec.group]) || {};
    var color = group.color || {};
    return {
      background: color.background || COLOR_MODULE_BG,
      border: color.border || COLOR_MODULE_BORDER,
      selectedBorder: (color.highlight && color.highlight.border) || color.border || COLOR_MODULE_BORDER,
      borderWidth: spec.borderWidth || 2,
      dashes: !!(spec.shapeProperties && spec.shapeProperties.borderDashes),
      opacity: spec.opacity,
      // The card frame is always a solid line; the confirmation state is shown as a corner mark.
      mark: (spec.shapeProperties && spec.shapeProperties.borderDashes) ? "unconfirmed"
        : ((spec.borderWidth || 2) < 2 ? "partial" : "")
    };
  }

  function styleOf(node, opts) {
    var base;
    if (node.kind === "sink") {
      base = { background: COLOR_SINK_BG, border: COLOR_SINK_BORDER, borderWidth: 2, dashes: false };
    } else if (node.kind === "bus") {
      base = { background: COLOR_BUS_BG, border: COLOR_BUS_BORDER, borderWidth: 1.5, dashes: false };
    } else {
      base = { background: COLOR_MODULE_BG, border: COLOR_MODULE_BORDER, borderWidth: 2, dashes: false };
      if (opts && typeof opts.nodeStyle === "function") {
        var given = null;
        try { given = opts.nodeStyle(node.data); } catch (e) { given = null; }
        if (given) base = extend(base, given);
      }
    }
    return base;
  }

  function drawNestedMark(ctx, right, bottom, color) {
    ctx.save();
    ctx.lineWidth = 1.4;
    ctx.strokeStyle = color;
    ctx.strokeRect(right - 20, bottom - 18, 14, 11);
    ctx.strokeRect(right - 17, bottom - 15, 8, 5);
    ctx.restore();
  }

  // Contents drawn over a plain vis box (afterDrawing). The box itself (fill, border, dashes,
  // selection frame, hit area, edge ends) is vis's own.
  function drawContents(ctx, node, box) {
    var lay = cardLayout(node, box);
    ctx.save();
    try {
      ctx.fillStyle = COLOR_TEXT;
      ctx.textBaseline = "top";
      ctx.textAlign = "left";
      var inner = lay.textW;
      var i;
      var tx = lay.textLeft;
      if (node.kind === "bus") {
        drawMarkGlyph(ctx, "rail", lay.left + 10, lay.top + lay.h / 2 - 11, 22, COLOR_BUS_BORDER);
        var busName = nameTextOf(node);
        var busHead = aiHeadlineOf(node);
        var first = busName || busHead;
        var second = busName ? (busHead || nodeTextOf(node)) : (busHead ? nodeTextOf(node) : "");
        if (first) {
          ctx.font = CARD_FONT;
          ctx.fillText(fitLines(ctx, first, inner, 1)[0] || "", tx, lay.top + 8);
          ctx.font = SMALL_FONT;
          ctx.fillStyle = COLOR_SMALL;
          ctx.fillText(fitLines(ctx, second, inner, 1)[0] || "", tx, lay.top + 32);
        } else {
          ctx.font = CARD_FONT;
          ctx.textBaseline = "middle";
          ctx.fillText(fitLines(ctx, nodeTextOf(node), inner, 1)[0] || "", tx, lay.top + lay.h / 2);
        }
      } else {
        drawBadge(ctx, lay.badge);
        if (node.kind === "module") drawKindMark(ctx, (node.data || {}).primary_mark, lay.badge);
        var y = HEAD_TOP;
        var name = nameTextOf(node);
        var reserve = (node.hasInner ? 22 : 0) + (node.drawMark ? 26 : 0);
        if (node.kind === "sink") {
          var heading = plain(node.data && node.data.heading);
          var sinkHead = aiHeadlineOf(node);
          if (name) {
            ctx.font = NAME_FONT;
            var nl = fitLines(ctx, name, inner - reserve, 2);
            for (i = 0; i < nl.length; i++) ctx.fillText(nl[i], tx, lay.top + y + i * NAME_LINE_H);
            y += nl.length * NAME_LINE_H + 4;
          } else {
            ctx.font = HEAD_FONT;
            var hl = fitLines(ctx, heading, inner - reserve, 2);
            for (i = 0; i < hl.length; i++) ctx.fillText(hl[i], tx, lay.top + y + i * HEAD_LINE_H);
            y += hl.length * HEAD_LINE_H + 4;
            if (sinkHead) {
              ctx.font = SMALL_FONT;
              ctx.fillStyle = COLOR_SMALL;
              var sl = fitLines(ctx, sinkHead, inner, 2);
              for (i = 0; i < sl.length; i++) ctx.fillText(sl[i], tx, lay.top + y + i * SMALL_LINE_H);
              y += sl.length * SMALL_LINE_H + 4;
            }
          }
          ctx.font = CARD_FONT;
          ctx.fillStyle = COLOR_SYMBOL;
          ctx.fillText(fitLines(ctx, nodeTextOf(node), inner, 1)[0] || "", tx, lay.top + y);
        } else if (name) {
          // 名前がある札は、名前（大きく・2 行まで）と記号（1 行）だけ。説明の 1 文は詳細ペインにある。
          ctx.font = NAME_FONT;
          var nameLines = fitLines(ctx, name, inner - reserve, 2);
          for (i = 0; i < nameLines.length; i++) ctx.fillText(nameLines[i], tx, lay.top + y + i * NAME_LINE_H);
          y += nameLines.length * NAME_LINE_H + 4;
          ctx.font = CARD_FONT;
          ctx.fillStyle = COLOR_SYMBOL;
          ctx.fillText(fitLines(ctx, nodeTextOf(node), inner, 1)[0] || "", tx, lay.top + y);
        } else {
          var head = headTextOf(node);
          if (head) {
            ctx.font = HEAD_FONT;
            var headLines = fitLines(ctx, head, inner - reserve, HEAD_MAX_LINES);
            for (i = 0; i < headLines.length; i++) ctx.fillText(headLines[i], tx, lay.top + y + i * HEAD_LINE_H);
            y += headLines.length * HEAD_LINE_H + 2;
          }
          var symbol = symbolTextOf(node);
          if (symbol) {
            ctx.font = CARD_FONT;
            ctx.fillStyle = COLOR_SYMBOL;
            ctx.fillText(fitLines(ctx, symbol, inner, 1)[0] || "", tx, lay.top + y);
          }
        }
        ctx.fillStyle = COLOR_TEXT;
        drawStateMark(ctx, node.drawMark, lay.left + lay.w, lay.top);
        if (node.kind === "module" && node.hasInner) {
          drawNestedMark(ctx, lay.left + lay.w, lay.top + lay.h, COLOR_CARD_BORDER);
        }
      }
    } finally {
      ctx.restore();
    }
  }

  // vis node attributes: a standard box (hit area, drag and edge ends are vis's), fixed size,
  // no vis text. Colour / border / dashes / opacity come from the style (AD4).
  function visNodeSpec(node, pos, opts) {
    var style = styleOf(node, opts);
    var bw = node.kind === "bus" ? 1.5 : 2;
    var border = node.kind === "sink" ? COLOR_SINK_BORDER : (node.kind === "bus" ? COLOR_BUS_BORDER : COLOR_CARD_BORDER);
    var bg = node.kind === "sink" ? COLOR_SINK_BG : (node.kind === "bus" ? COLOR_BUS_BG : COLOR_CARD_BG);
    var spec = {
      id: node.id,
      x: pos.x,
      y: pos.y,
      shape: "box",
      label: " ",
      margin: 2,
      widthConstraint: { minimum: node.w, maximum: node.w },
      heightConstraint: { minimum: node.h },
      borderWidth: bw,
      borderWidthSelected: bw + 2,
      shapeProperties: { borderRadius: cornerRadius(node) },
      shadow: { enabled: false },
      color: {
        background: bg,
        border: border,
        highlight: { background: bg, border: COLOR_SELECTED },
        hover: { background: bg, border: COLOR_SELECTED }
      }
    };
    // No hover tooltip on parts (it covered the diagram and repeated the side pane).
    // The frame is always solid; the confirmation state is a corner mark drawn in drawContents (IC4).
    if (style.opacity != null) spec.opacity = style.opacity;
    return spec;
  }

  // ------------------------------------------------------------------------
  // zones (drawn from the current node positions on every frame)
  // ------------------------------------------------------------------------

  function zoneBoxes(model, network) {
    var boxes = [];
    var real = {};
    var i;
    for (i = 0; i < model.nodes.length; i++) {
      var bb = visibleBox(network, model.nodes[i]);
      if (bb) real[model.nodes[i].id] = bb;
    }
    for (i = 0; i < model.zones.length; i++) {
      var zone = model.zones[i];
      var minX = Infinity;
      var minY = Infinity;
      var maxX = -Infinity;
      var maxY = -Infinity;
      var members = {};
      for (var j = 0; j < zone.ids.length; j++) {
        var b = real[zone.ids[j]];
        if (!b) continue;
        members[zone.ids[j]] = true;
        minX = Math.min(minX, b.left);
        maxX = Math.max(maxX, b.right);
        minY = Math.min(minY, b.top);
        maxY = Math.max(maxY, b.bottom);
      }
      if (minX === Infinity) continue;
      var box = {
        stage: zone.stage,
        color: zone.color || COLOR_ZONE,
        order: i,
        x: minX - ZONE_PAD, y: minY - ZONE_PAD - ZONE_LABEL_H,
        w: maxX - minX + 2 * ZONE_PAD, h: maxY - minY + 2 * ZONE_PAD + ZONE_LABEL_H
      };
      // A foreign part inside the frame makes the frame misleading: skip drawing it.
      var foreign = false;
      for (var k = 0; k < model.nodes.length && !foreign; k++) {
        var other = model.nodes[k];
        var ob = real[other.id];
        if (members[other.id] || !ob) continue;
        var overlapX = ob.right > box.x && ob.left < box.x + box.w;
        var overlapY = ob.bottom > box.y && ob.top < box.y + box.h;
        if (overlapX && overlapY) foreign = true;
      }
      if (!foreign) boxes.push(box);
    }
    return boxes;
  }

  // 帯の並びの左上に、区画名と同じ調子で小さく見出しを描く（帯があるときだけ）。
  function drawBusHeading(ctx, model, network) {
    var left = Infinity;
    var top = Infinity;
    for (var i = 0; i < model.nodes.length; i++) {
      if (model.nodes[i].kind !== "bus") continue;
      var bb = visibleBox(network, model.nodes[i]);
      if (!bb) continue;
      left = Math.min(left, bb.left);
      top = Math.min(top, bb.top);
    }
    if (left === Infinity) return;
    ctx.fillStyle = ZONE_TITLE_COLOR;
    ctx.font = ZONE_HINT_FONT;
    ctx.textBaseline = "top";
    ctx.textAlign = "left";
    ctx.fillText(BUS_PREFIX_TEXT, left + 2, top - 22);
  }

  function drawZones(ctx, model, network, opts) {
    var boxes;
    try { boxes = zoneBoxes(model, network); } catch (e) { return; }
    ctx.save();
    for (var i = 0; i < boxes.length; i++) {
      var box = boxes[i];
      roundRectPath(ctx, box.x, box.y, box.w, box.h, 14);
      // 段階の色は区画の地と枠に薄く使う（札は白に近い 1 色 = IC6）。
      ctx.globalAlpha = 0.07;
      ctx.fillStyle = box.color;
      ctx.fill();
      ctx.globalAlpha = 0.85;
      ctx.lineWidth = 2;
      ctx.strokeStyle = box.color;
      ctx.stroke();
      ctx.globalAlpha = 1;
      var label = "";
      if (opts && typeof opts.stageLabel === "function") label = str(opts.stageLabel(box.stage));
      // 読む順の印（理論の出発点から結果へ）。区画の個数ではない。区画の間に矢印は描かない。
      if (label && box.order < CIRCLED.length) label = CIRCLED.charAt(box.order) + " " + label;
      ctx.textBaseline = "top";
      ctx.textAlign = "left";
      if (label) {
        ctx.fillStyle = ZONE_TITLE_COLOR;
        ctx.font = ZONE_TITLE_FONT;
        ctx.fillText(label, box.x + 14, box.y + 8);
      }
      var hint = opts && opts.stageHints ? str(opts.stageHints[box.stage]) : "";
      if (hint) {
        ctx.fillStyle = ZONE_HINT_COLOR;
        ctx.font = ZONE_HINT_FONT;
        ctx.fillText(hint, box.x + 14, box.y + 8 + 26);
      }
    }
    drawBusHeading(ctx, model, network);
    ctx.restore();
  }

  // ------------------------------------------------------------------------
  // mount
  // ------------------------------------------------------------------------

  function canMount() {
    return !!(window.vis && window.vis.Network && window.vis.DataSet && window.Path2D &&
      typeof document !== "undefined");
  }

  // Draw every part's contents once on a throwaway canvas (Path2D glyphs and text). If anything
  // throws, drawing is not usable here and the caller must fall back (AD8).
  function probeRenderers(model, opts) {
    var canvas = document.createElement("canvas");
    canvas.width = 4;
    canvas.height = 4;
    var ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("no 2d context");
    for (var i = 0; i < model.nodes.length; i++) {
      var n = model.nodes[i];
      drawContents(ctx, n, { left: 0, top: 0, right: n.w, bottom: n.h });
    }
  }

  // vis edge spec for one model edge given the selected node id ("" = none).
  function edgeSpec(edge, selectedId, visVisible) {
    var touches = !!selectedId && (edge.from === selectedId || edge.to === selectedId);
    var handoff = edge.kind === "handoff";
    var spec = {
      id: edge.id,
      from: edge.from,
      to: edge.to,
      arrows: "to",
      // Arrows are drawn by this file's router (beforeDrawing); the library's own lines are only
      // shown when routing is unavailable (RT7 / AD8).
      hidden: !visVisible || (handoff ? false : !touches),
      color: { color: handoff ? (touches ? "#334155" : COLOR_EDGE) : COLOR_BUS_EDGE },
      width: handoff ? (touches ? 3.2 : 1.6) : 1.4,
      smooth: { type: "cubicBezier", forceDirection: "vertical", roundness: 0.4 }
    };
    return spec;
  }

  // 図全体の確認状況。全部の札が同じ状態なら角の印は描かず、凡例の先頭に 1 文だけ出す（混ざっているときだけ印）。
  // mount（印を描くか）と legendHtml（1 文を出すか）が同じ判定を通る。
  var UNIFORM_STATE_TEXTS = {
    unconfirmed: "この図の部品は、すべて原文との対応が未確認です",
    partial: "この図の部品は、すべて原文との対応が一部のみ確認です"
  };

  function stateSummary(marks) {
    var list = marks || [];
    var seen = {};
    var distinct = 0;
    for (var i = 0; i < list.length; i++) {
      var key = str(list[i]) || "confirmed";
      if (!seen[key]) { seen[key] = true; distinct += 1; }
    }
    if (distinct === 1) {
      var only = str(list[0]) || "confirmed";
      return { uniform: only, mixed: false, hasUnconfirmed: false, hasPartial: false };
    }
    return { uniform: "", mixed: distinct > 1, hasUnconfirmed: !!seen.unconfirmed, hasPartial: !!seen.partial };
  }

  function modelMarks(model) {
    var marks = [];
    for (var i = 0; i < model.nodes.length; i++) {
      if (model.nodes[i].kind === "module") marks.push(model.nodes[i].style ? model.nodes[i].style.mark : "");
    }
    return marks;
  }

  // ------------------------------------------------------------------------
  // arrows: routed polylines drawn under the parts (RT1-RT8)
  // ------------------------------------------------------------------------

  // Router tuning (one place): grid cell, part clearance, penalties, lane spacing (px) and the
  // detour factor above which a route is tried again with softer overlap penalties.
  var ROUTE_OPTS = {
    cell: 10, clearance: 10, turnCost: 4, sameDirCost: 8, crossCost: 10,
    laneStep: 6, laneMin: 3, detourFactor: 3
  };
  // Hand-off arrows get one colour per source part (calm palette, cycled in part order).
  var SOURCE_COLORS = ["#2563eb", "#dc2626", "#059669", "#d97706", "#7c3aed", "#0891b2"];
  var ARROW_WIDTH = 1.8;
  var ARROW_WIDTH_STRONG = 3;
  var ARROW_HEAD_SIZE = 11;
  var ARROW_DIM_ALPHA = 0.25;

  var ARROW_STYLES = {
    handoff: { color: COLOR_EDGE, strong: "#1e293b" },
    bus: { color: COLOR_BUS_EDGE, strong: "#475569" },
    sink: { color: COLOR_SINK_BORDER, strong: "#0e7490" }
  };

  function arrowStyleOf(kind, touches, sourceColor) {
    var st = ARROW_STYLES[kind] || ARROW_STYLES.handoff;
    var color = kind === "handoff" && sourceColor ? sourceColor : (touches ? st.strong : st.color);
    return { color: color, width: touches ? ARROW_WIDTH_STRONG : ARROW_WIDTH };
  }

  // Polyline with small rounded corners.
  function strokeRounded(ctx, pts) {
    ctx.beginPath();
    ctx.moveTo(pts[0].x, pts[0].y);
    for (var i = 1; i < pts.length - 1; i++) {
      var prev = pts[i - 1];
      var cur = pts[i];
      var next = pts[i + 1];
      var l1 = Math.abs(cur.x - prev.x) + Math.abs(cur.y - prev.y);
      var l2 = Math.abs(next.x - cur.x) + Math.abs(next.y - cur.y);
      var r = Math.min(8, l1 / 2, l2 / 2);
      ctx.arcTo(cur.x, cur.y, next.x, next.y, r);
    }
    ctx.lineTo(pts[pts.length - 1].x, pts[pts.length - 1].y);
    ctx.stroke();
  }

  // Arrow head on the end point, along the direction of the last segment.
  function drawArrowHead(ctx, pts, color) {
    var a = pts[pts.length - 2];
    var b = pts[pts.length - 1];
    var ang = Math.atan2(b.y - a.y, b.x - a.x);
    var size = ARROW_HEAD_SIZE;
    ctx.save();
    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.moveTo(b.x, b.y);
    ctx.lineTo(b.x - size * Math.cos(ang - 0.45), b.y - size * Math.sin(ang - 0.45));
    ctx.lineTo(b.x - size * Math.cos(ang + 0.45), b.y - size * Math.sin(ang + 0.45));
    ctx.closePath();
    ctx.fill();
    ctx.restore();
  }

  // Routing order: hand-offs from the shortest (Manhattan distance between the parts' centres) so short
  // lines take the straight passages, then the lines touching the selection. This is separate from the
  // drawing order (activeEdges), which puts the selected lines on top.
  function routingOrder(list, boxes) {
    var centers = {};
    for (var i = 0; i < boxes.length; i++) {
      centers[boxes[i].id] = { x: (boxes[i].left + boxes[i].right) / 2, y: (boxes[i].top + boxes[i].bottom) / 2 };
    }
    function dist(e) {
      var a = centers[e.from];
      var b = centers[e.to];
      return a && b ? Math.abs(a.x - b.x) + Math.abs(a.y - b.y) : 0;
    }
    var rows = list.map(function (e, at) { return { e: e, at: at, d: dist(e), h: e.kind === "handoff" ? 0 : 1 }; });
    rows.sort(function (p, q) {
      if (p.h !== q.h) return p.h - q.h;
      if (p.d !== q.d) return p.d - q.d;
      return p.at - q.at;
    });
    return rows.map(function (r) { return r.e; });
  }

  // The lines to draw now (RT8): hand-offs always, bus / sink wiring only for the selected part.
  // Ordinary lines first, lines touching the selection last (drawn on top).
  function activeEdges(model, selectedId) {
    var normal = [];
    var strong = [];
    for (var i = 0; i < model.edges.length; i++) {
      var edge = model.edges[i];
      var touches = !!selectedId && (edge.from === selectedId || edge.to === selectedId);
      if (edge.kind !== "handoff" && !touches) continue;
      (touches ? strong : normal).push(edge);
    }
    return normal.concat(strong);
  }

  function mount(container, dto, opts) {
    opts = opts || {};
    try {
      if (!container || !canMount()) return null;
      var aspect = container.clientWidth > 0 && container.clientHeight > 0
        ? container.clientWidth / container.clientHeight : 1.6;
      // The canvas loses height right after mount (summary band, sample strip and legend are laid
      // out around it), so the diagram came out tall and narrow with the right half empty. Aim wider
      // than the measured box; fit() still scales the result to whatever space remains.
      aspect = aspect * LAYOUT_ASPECT_BIAS;
      opts = extend(opts, { aspect: aspect, stageHints: (dto && dto.stage_hints) || {} });
      var model = buildModel(dto, opts);
      if (!model.nodes.length) return null;
      for (var si = 0; si < model.nodes.length; si++) model.nodes[si].style = styleOf(model.nodes[si], opts);
      for (var zi = 0; zi < model.zones.length; zi++) {
        var firstNode = model.nodeById[model.zones[zi].ids[0]];
        model.zones[zi].color = firstNode && firstNode.style ? firstNode.style.border : COLOR_ZONE;
      }
      var summary = stateSummary(modelMarks(model));
      for (var di = 0; di < model.nodes.length; di++) {
        var dn = model.nodes[di];
        dn.drawMark = summary.mixed && dn.kind === "module" && dn.style ? dn.style.mark : "";
      }
      probeRenderers(model, opts);

      var saved = opts.positions;
      var visNodes = [];
      for (var i = 0; i < model.nodes.length; i++) {
        var node = model.nodes[i];
        var pos = { x: node.x, y: node.y };
        if (saved && typeof saved === "object" && saved[node.id] &&
            isFinite(saved[node.id].x) && isFinite(saved[node.id].y)) {
          pos = { x: saved[node.id].x, y: saved[node.id].y };
        }
        visNodes.push(visNodeSpec(node, pos, opts));
      }
      var router = window.TheoryArchitectureRouter;
      // The library's own lines stay hidden while routing works; they come back if it does not (RT7).
      var visFallback = !(router && typeof router.route === "function");
      var visEdges = [];
      for (var j = 0; j < model.edges.length; j++) {
        visEdges.push(edgeSpec(model.edges[j], "", visFallback));
      }
      var edgeSet = new window.vis.DataSet(visEdges);

      var base = opts.baseOptions || {};
      var options = extend(base, {
        layout: { hierarchical: false },
        physics: false,
        interaction: extend(base.interaction || {}, { hover: true, tooltipDelay: 180 })
      });
      options.nodes = extend(base.nodes || {}, { shape: "box" });

      var network = new window.vis.Network(container, {
        nodes: new window.vis.DataSet(visNodes),
        edges: edgeSet
      }, options);
      var selectedNow = "";
      var routed = { paths: {}, metrics: null, boxes: [], edges: [] };
      var draggingIds = {};

      function allBoxes() {
        var list = [];
        for (var n = 0; n < model.nodes.length; n++) {
          var bb = visibleBox(network, model.nodes[n]);
          if (bb) list.push({ id: model.nodes[n].id, left: bb.left, top: bb.top, right: bb.right, bottom: bb.bottom });
        }
        return list;
      }

      // Routes are computed on mount, on a selection change and after a drag, never per frame (RT6).
      function reroute() {
        if (visFallback) return;
        try {
          var boxes = allBoxes();
          var list = activeEdges(model, selectedNow);
          var res = router.route(
            boxes,
            routingOrder(list, boxes).map(function (e) { return { id: e.id, from: e.from, to: e.to }; }),
            ROUTE_OPTS
          );
          routed = { paths: res.paths || {}, metrics: res.metrics, boxes: boxes, edges: list };
          if (res.metrics === null) switchToLibraryLines();
        } catch (err) {
          switchToLibraryLines();
        }
      }

      function switchToLibraryLines() {
        visFallback = true;
        var updates = [];
        for (var q = 0; q < model.edges.length; q++) updates.push(edgeSpec(model.edges[q], selectedNow, true));
        try { edgeSet.update(updates); } catch (e2) { /* noop */ }
      }

      function drawRoutedEdges(ctx) {
        if (visFallback) return;
        var centers = {};
        for (var b = 0; b < routed.boxes.length; b++) {
          var rb = routed.boxes[b];
          centers[rb.id] = { x: (rb.left + rb.right) / 2, y: (rb.top + rb.bottom) / 2 };
        }
        ctx.save();
        ctx.lineJoin = "round";
        ctx.lineCap = "round";
        var colorIndex = {};
        var ci = 0;
        for (var cn = 0; cn < model.nodes.length; cn++) {
          if (model.nodes[cn].kind === "module") { colorIndex[model.nodes[cn].id] = ci % SOURCE_COLORS.length; ci += 1; }
        }
        for (var k = 0; k < routed.edges.length; k++) {
          var e = routed.edges[k];
          var touches = !!selectedNow && (e.from === selectedNow || e.to === selectedNow);
          var sourceColor = colorIndex[e.from] !== undefined ? SOURCE_COLORS[colorIndex[e.from]] : "";
          var st = arrowStyleOf(e.kind, touches, sourceColor);
          // With a selection, lines that do not touch it fade back.
          ctx.globalAlpha = selectedNow && !touches ? ARROW_DIM_ALPHA : 1;
          var pts = routed.paths[e.id];
          var live = network.getPositions([e.from, e.to]);
          var dragged = draggingIds[e.from] || draggingIds[e.to];
          if (dragged || !pts || pts.length < 2) {
            // Being dragged or no route found: a straight line between the current centres (RT7).
            if (!live[e.from] || !live[e.to]) continue;
            pts = [{ x: live[e.from].x, y: live[e.from].y }, { x: live[e.to].x, y: live[e.to].y }];
          }
          ctx.strokeStyle = st.color;
          ctx.lineWidth = st.width;
          strokeRounded(ctx, pts);
          drawArrowHead(ctx, pts, st.color);
          if (e.kind === "handoff") {
            // A small dot of the same colour at the exit point: which part a line leaves from.
            ctx.beginPath();
            ctx.arc(pts[0].x, pts[0].y, 3.5, 0, Math.PI * 2);
            ctx.fillStyle = st.color;
            ctx.fill();
          }
        }
        ctx.restore();
      }

      network.on("beforeDrawing", function (ctx) {
        drawZones(ctx, model, network, opts);
        drawRoutedEdges(ctx);
      });
      network.on("dragging", function (params) {
        var ids = (params && params.nodes) || [];
        for (var d1 = 0; d1 < ids.length; d1++) draggingIds[ids[d1]] = true;
      });
      network.on("dragEnd", function () {
        draggingIds = {};
        reroute();
        try { network.redraw(); } catch (e3) { /* noop */ }
      });
      network.once("afterDrawing", function () {
        // Real boxes exist only after the first frame; route once then.
        reroute();
        // Redraw after this frame ends. Calling redraw() from inside afterDrawing nests a second
        // frame in the first one: the card contents of the outer frame were then painted without the
        // view transform (seen as a huge unscaled copy over the diagram when nothing else redrew).
        setTimeout(function () { try { network.redraw(); } catch (e4) { /* noop */ } }, 0);
      });
      // Contents are laid over each real box on every frame.
      network.on("afterDrawing", function (ctx) {
        for (var d = 0; d < model.nodes.length; d++) {
          var bb = visibleBox(network, model.nodes[d]);
          if (bb) drawContents(ctx, model.nodes[d], bb);
        }
      });
      // Only edges that touch the selected part are shown (bus / sink); handoffs touching it get bolder.
      function setSelected(nodeId) {
        var id = nodeId && model.nodeById[nodeId] ? str(nodeId) : "";
        selectedNow = id;
        var updates = [];
        for (var q = 0; q < model.edges.length; q++) {
          updates.push(edgeSpec(model.edges[q], id, visFallback));
        }
        try { edgeSet.update(updates); } catch (e) { /* noop */ }
        reroute();
        try { network.redraw(); } catch (e5) { /* noop */ }
      }
      if (opts.selectedId && model.nodeById[opts.selectedId]) {
        try { network.selectNodes([opts.selectedId]); } catch (e) { /* noop */ }
        setSelected(opts.selectedId);
      }

      return {
        network: network,
        model: model,
        setSelected: setSelected,
        // Verification only (never shown): metrics of the lines drawn now, and of the same lines
        // drawn straight between centres.
        routeMetrics: function () {
          var list = routed.edges.map(function (e) { return { id: e.id, from: e.from, to: e.to }; });
          return {
            routed: routed.metrics,
            straight: router && router.straightMetrics ? router.straightMetrics(routed.boxes, list) : null
          };
        },
        // Which icon inside a card is at a canvas point (null when none).
        iconAt: function (nodeId, point) {
          var target = model.nodeById[nodeId];
          if (!target || target.kind === "bus" || !point) return null;
          var bb = visibleBox(network, target);
          if (!bb) return null;
          var hits = cardLayout(target, bb).hits;
          for (var k = 0; k < hits.length; k++) {
            if (point.x >= hits[k].left && point.x <= hits[k].left + hits[k].w &&
                point.y >= hits[k].top && point.y <= hits[k].top + hits[k].h) {
              return hits[k].family;
            }
          }
          return null;
        },
        destroy: function () {
          try { network.destroy(); } catch (e) { /* noop */ }
        }
      };
    } catch (e) {
      return null;
    }
  }

  // ------------------------------------------------------------------------
  // legend (spec 5.4). Family names come from the DTO only.
  // ------------------------------------------------------------------------

  // 図の上の 1 行の見本の帯: 系統の色と外形 + 系統名（図に出ているものだけ）、続けて帯と水色の札。
  function samplesHtml(dto) {
    var data = dto || {};
    var groupOf = groupMapOf(data);
    var groupsPresent = {};
    var modules = data.modules || [];
    var i;
    for (i = 0; i < modules.length; i++) {
      if (!isOuter(modules[i])) continue;
      groupsPresent[groupOf[badgeFamilyOf({ kind: "module", data: modules[i] })] || "other"] = true;
    }
    var items = [];
    var groups = data.icon_groups || [];
    for (i = 0; i < groups.length; i++) {
      var g = groups[i];
      if (!g || !g.group || !groupsPresent[str(g.group)] || !plain(g.label)) continue;
      var gs = groupStyleOf(g.group);
      items.push('<span class="theory-arch-legend-item">' + shapeSvg(gs.shape, gs.color, 16) +
        "<span>" + escAttr(plain(g.label)) + "</span></span>");
    }
    if (busFoundations(data).length) {
      items.push('<span class="theory-arch-legend-mark"><span class="theory-arch-sample is-bus"></span>' +
        "横長の帯 = 複数の部品が共通に使う式</span>");
    }
    if ((data.sinks || []).length) {
      items.push('<span class="theory-arch-legend-mark"><span class="theory-arch-sample is-sink"></span>' +
        "水色の札 = 論文全体の結果</span>");
    }
    return items.length ? '<div class="theory-arch-legend-row">' + items.join("") + "</div>" : "";
  }

  // キャンバス下の凡例: 族の絵柄 + ラベル、図全体の確認状況の 1 文、角の印（混在のときだけ）、
  // 入れ子の印、AI の文。flags.marks = 各札の確認状況（mount と同じ stateSummary で判定する）。
  function legendHtml(dto, flags) {
    flags = flags || {};
    var data = dto || {};
    var present = {};
    var modules = data.modules || [];
    var i;
    for (i = 0; i < modules.length; i++) {
      if (!isOuter(modules[i])) continue;
      var icons = modules[i].process_icons || [];
      for (var j = 0; j < icons.length; j++) {
        if (icons[j] && icons[j].family) present[str(icons[j].family)] = true;
      }
    }
    var sinks = data.sinks || [];
    for (i = 0; i < sinks.length; i++) {
      if (sinks[i] && sinks[i].family) present[str(sinks[i].family)] = true;
    }
    var parts = [];
    var summary = stateSummary(flags.marks || []);
    if (UNIFORM_STATE_TEXTS[summary.uniform]) {
      parts.push('<div class="theory-arch-legend-row"><span class="theory-arch-legend-mark">' +
        escAttr(UNIFORM_STATE_TEXTS[summary.uniform]) + "</span></div>");
    }
    var families = data.icon_families || [];
    var shown = [];
    for (i = 0; i < families.length; i++) {
      var entry = families[i];
      if (!entry || !entry.family || !present[str(entry.family)] || !plain(entry.label)) continue;
      var cardRef = entry.method_card;
      if (cardRef && str(cardRef.card_key)) {
        // 手法のカードへの入口（method_cards_design.md §20.4）。開く処理は admin-graph-review.js が委譲で持つ。
        shown.push('<button type="button" class="theory-arch-legend-item mc-legend-open" data-method-card-key="' +
          escAttr(cardRef.card_key) + '" data-ui-anchor="graph-review.method-card" title="手法のカードを開く">' +
          iconSvg(entry.family, 16) + "<span>" + escAttr(plain(entry.label)) + "</span></button>");
        continue;
      }
      shown.push('<span class="theory-arch-legend-item">' + iconSvg(entry.family, 16) +
        "<span>" + escAttr(plain(entry.label)) + "</span></span>");
    }
    if (shown.length) parts.push('<div class="theory-arch-legend-row">' + shown.join("") + "</div>");
    var kindRow = kindLegendHtml(data.kind_legend);
    if (kindRow) parts.push(kindRow);
    var marks = [];
    function sample(cls, text) {
      marks.push('<span class="theory-arch-legend-mark"><span class="theory-arch-sample ' + cls + '"></span>' +
        escAttr(text) + "</span>");
    }
    function cornerSample(cls, glyph, text) {
      marks.push('<span class="theory-arch-legend-mark"><span class="theory-arch-corner ' + cls + '">' + glyph +
        "</span>" + escAttr(text) + "</span>");
    }
    if (summary.hasUnconfirmed) cornerSample("is-unconfirmed", "？", "原文との対応が未確認");
    if (summary.hasPartial) cornerSample("is-partial", "△", "一部のみ確認");
    var innerSeen = false;
    for (i = 0; i < modules.length; i++) {
      if (modules[i] && str(modules[i].level) === "inner") { innerSeen = true; break; }
    }
    if (innerSeen) sample("is-inner", "右下の二重の四角 = 内側にまとまりを持つ");
    var aiText = false;
    var textSources = modules.concat(data.foundations || []).concat(sinks);
    for (i = 0; i < textSources.length; i++) {
      var src = textSources[i];
      if (!src) continue;
      if (str(src.headline_source) === "explanation" || (src.name && plain(src.name.text))) { aiText = true; break; }
    }
    if (aiText) {
      marks.push('<span class="theory-arch-legend-mark">札の名前・見出しは AI によるもので、教員の確認前のものを含みます</span>');
    }
    if (marks.length) parts.push('<div class="theory-arch-legend-row">' + marks.join("") + "</div>");
    return '<div class="theory-arch-legend">' + parts.join("") + "</div>";
  }

  // 「この図に現れている型」（DTO の kind_legend。印 + 名前・件数なし）。押すと型のカードが開く
  // （data-method-card-key の委譲は admin-graph-review.js の wireMethodCardButtons）。空なら区画ごと出さない。
  var KIND_LEGEND_HEADING = "この図に現れている型";
  var KIND_LEGEND_CANDIDATE_NOTE = "輪郭だけの印は、AI の読み取りでまだ確認されていない型です。";
  function kindLegendHtml(list) {
    var items = [];
    var anyCandidate = false;
    var rows = list || [];
    for (var i = 0; i < rows.length; i++) {
      var ref = rows[i];
      if (!ref || !str(ref.card_key) || !plain(ref.name)) continue;
      var candidate = str(ref.reading) === "candidate";
      if (candidate) anyCandidate = true;
      var mark = plain(ref.mark);
      items.push('<button type="button" class="theory-arch-legend-item mc-legend-open mc-kind-legend-open" data-method-card-key="' +
        escAttr(ref.card_key) + '" data-ui-anchor="graph-review.method-card" title="手法のカードを開く">' +
        (mark ? '<span class="mc-step-mark' + (candidate ? " is-candidate" : "") + '">' + escAttr(mark) + "</span>" : "") +
        "<span>" + escAttr(plain(ref.name)) + "</span></button>");
    }
    if (!items.length) return "";
    // 型は種類が多いので、凡例の行を増やさないよう折りたたみにする（図の領域を狭めない）。
    var html = '<details class="mc-kind-legend"><summary class="theory-arch-legend-mark">' +
      escAttr(KIND_LEGEND_HEADING) + '</summary><div class="theory-arch-legend-row">' + items.join("") + "</div>";
    if (anyCandidate) {
      html += '<div class="theory-arch-legend-row"><span class="theory-arch-legend-mark mc-kind-legend-note">' +
        escAttr(KIND_LEGEND_CANDIDATE_NOTE) + "</span></div>";
    }
    html += "</details>";
    return html;
  }

  // 「読む順: ① … → ② … → 結果のまとめ」。区画の番号は描画（drawZones）と同じ model.zones の並び。
  var READING_ORDER_PREFIX = "読む順: ";
  var READING_ORDER_SINK = "結果のまとめ";
  function readingOrderText(model, stageLabel) {
    var parts = [];
    var zones = (model && model.zones) || [];
    for (var i = 0; i < zones.length; i++) {
      var label = typeof stageLabel === "function" ? str(stageLabel(zones[i].stage)) : "";
      if (!label || i >= CIRCLED.length) continue;
      parts.push(CIRCLED.charAt(i) + " " + label);
    }
    var nodes = (model && model.nodes) || [];
    for (var j = 0; j < nodes.length; j++) {
      if (nodes[j].kind === "sink") { parts.push(READING_ORDER_SINK); break; }
    }
    return parts.length ? READING_ORDER_PREFIX + parts.join(" → ") : "";
  }

  window.TheoryArchitecture = {
    readingOrderText: readingOrderText,
    samplesHtml: samplesHtml,
    stateSummary: stateSummary,
    styleFromVisSpec: styleFromVisSpec,
    GLYPHS: GLYPHS,
    familyKeys: familyKeys,
    iconSvg: iconSvg,
    // 系統の色と外形（手法のカードのバッジが使う。表を複製しない）。
    groupStyle: groupStyleOf,
    shapeSvg: shapeSvg,
    legendHtml: legendHtml,
    busFoundations: busFoundations,
    buildModel: buildModel,
    mount: mount
  };
})();
