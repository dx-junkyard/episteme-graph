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

  // 24 x 24 stroke drawings. Each string is valid for both Path2D (canvas) and an SVG path.
  var GLYPHS = {
    // tag
    defines: "M4 4h9l7 7-9 9-7-7z M8.5 8.5h.01",
    // stacked blocks
    constructs: "M4 14h7v6H4z M13 14h7v6h-7z M8.5 6h7v6h-7z",
    // ruler
    normalizes: "M3 9h18v6H3z M7 9v3 M11 9v4 M15 9v3",
    // a curve bending toward a straight line
    linearizes: "M4 20L20 4 M4 15c3-5 5-5 8-1",
    // wavy lines
    approximates: "M3 9q2.5-3 5 0t5 0 5 0 M3 16q2.5-3 5 0t5 0 5 0",
    // two arrows swapping places
    substitutes: "M4 8h13 M14 4l4 4-4 4 M20 16H7 M10 12l-4 4 4 4",
    // equal sign
    solves: "M5 9h14 M5 15h14",
    // funnel
    eliminates: "M4 5h16l-6 8v6l-4-2v-4z",
    // branching arrow
    derives: "M4 12h6 M10 12L19 6 M10 12l9 6 M15 5.5l4.5.5-1 4.5 M15 18.5l4.5-.5-1-4.5",
    // brackets around a bar
    constrains: "M7 4H4v16h3 M17 4h3v16h-3 M9 12h6",
    // magnifier
    diagnoses: "M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13z M15.5 15.5L20 20",
    // balance
    compares: "M12 4v16 M6 20h12 M5 8h14 M5 8l-2.5 6h5z M19 8l-2.5 6h5z",
    // diamond with a centre dot
    other: "M12 3l9 9-9 9-9-9z M12 12h.01"
  };

  var FAMILY_OTHER = "other";

  var ZONE_NONE = "";
  var CARD_W = 196;
  var CARD_H = 96;
  var BUS_W = 300;
  var BUS_H = 34;
  var GAP_X = 28;
  var GAP_Y = 30;
  var ZONE_PAD = 20;
  var ZONE_LABEL_H = 26;
  var ZONE_GAP = 40;
  var ROW_MAX_W = 1500;
  var ICON_SIZE = 24;
  var ICON_STEP = 30;
  var ICON_PAD_X = 10;
  var ICON_PAD_Y = 8;
  var TEXT_TOP = 42;
  var TEXT_PAD_X = 10;
  // 全体を画面に収めた縮尺でも札の文字が読める大きさにする（実物の論文で確認: 12px では潰れた）。
  var CARD_FONT = "15px -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif";
  var CARD_LINE_H = 19;
  var BUS_PREFIX_TEXT = "共通に使う式: ";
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
      '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" ' +
      'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' +
      '<path d="' + escAttr(glyphFor(family)) + '"/></svg>';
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
    var x = 0;
    var y = 0;
    for (i = 0; i < busOrder.length; i++) {
      if (x > 0 && x + BUS_W > ROW_MAX_W) { x = 0; y += BUS_H + 14; }
      addNode({
        id: busPrefix + busOrder[i].index, kind: "bus", data: busOrder[i].foundation,
        w: BUS_W, h: BUS_H, x: x + BUS_W / 2, y: y + BUS_H / 2
      });
      x += BUS_W + 14;
    }
    var midTop = busOrder.length ? y + BUS_H + 60 : 0;

    // middle: zones left to right, wrapping
    var zones = [];
    var cursorX = 0;
    var rowTop = midTop;
    var rowHeight = 0;
    for (i = 0; i < order.length; i++) {
      var members = byStage[order[i]] || [];
      var cols = gridCols(members.length);
      var rows = Math.ceil(members.length / cols);
      var zoneW = cols * CARD_W + (cols - 1) * GAP_X + 2 * ZONE_PAD;
      var zoneH = rows * CARD_H + (rows - 1) * GAP_Y + 2 * ZONE_PAD + ZONE_LABEL_H;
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
    var sinkTop = rowTop + rowHeight + (rowHeight ? 60 : 0);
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

    return { nodes: nodes, nodeById: nodeById, edges: edges, zones: zones };
  }

  // ------------------------------------------------------------------------
  // canvas drawing
  // ------------------------------------------------------------------------

  var pathCache = {};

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
    ctx.lineWidth = 1.8;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.strokeStyle = color;
    ctx.stroke(pathFor(family));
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

  function iconFamiliesOf(node) {
    var out = [];
    if (node.kind === "sink") {
      out.push(str((node.data && node.data.family) || FAMILY_OTHER));
      return out;
    }
    var icons = (node.data && node.data.process_icons) || [];
    for (var i = 0; i < icons.length; i++) {
      if (icons[i] && icons[i].family) out.push(str(icons[i].family));
    }
    if (!out.length) out.push(FAMILY_OTHER);
    return out;
  }

  // Single source of positions for the contents of a part, from its REAL vis bounding box
  // ({left, top, right, bottom} in canvas coordinates). Drawing and iconAt both use this, so a
  // drawn icon and its hit area can never disagree. When the icons do not all fit, the last slot
  // becomes an ellipsis mark (no count).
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

  function cardLayout(node, box) {
    var left = box.left;
    var top = box.top;
    var w = box.right - box.left;
    var h = box.bottom - box.top;
    var slots = [];
    if (node.kind !== "bus") {
      var families = iconFamiliesOf(node);
      var capacity = Math.max(1, Math.floor((w - 2 * ICON_PAD_X) / ICON_STEP));
      var overflow = families.length > capacity;
      var shown = overflow ? capacity - 1 : families.length;
      for (var i = 0; i < shown; i++) {
        slots.push({ family: families[i], left: left + ICON_PAD_X + i * ICON_STEP, top: top + ICON_PAD_Y, size: ICON_SIZE });
      }
      if (overflow) {
        slots.push({ family: "", ellipsis: true, left: left + ICON_PAD_X + shown * ICON_STEP, top: top + ICON_PAD_Y, size: ICON_SIZE });
      }
    }
    return { left: left, top: top, w: w, h: h, slots: slots };
  }

  function nodeTextOf(node) {
    var data = node.data || {};
    if (node.kind === "bus") {
      // サーバが $…$ を落とした visual_label を先に使う（無い旧 DTO は表示ラベルの $ だけ外す）。
      return BUS_PREFIX_TEXT + (plain(data.visual_label) || plain(data.display_label));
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
      opacity: spec.opacity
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
      ctx.font = CARD_FONT;
      ctx.textBaseline = "top";
      ctx.textAlign = "left";
      if (node.kind === "bus") {
        ctx.textBaseline = "middle";
        var busLines = fitLines(ctx, nodeTextOf(node), lay.w - 2 * TEXT_PAD_X, 1);
        ctx.fillText(busLines[0] || "", lay.left + TEXT_PAD_X, lay.top + lay.h / 2);
      } else {
        for (var i = 0; i < lay.slots.length; i++) {
          if (lay.slots[i].ellipsis) {
            ctx.font = "16px sans-serif";
            ctx.fillText(ELLIPSIS, lay.slots[i].left, lay.slots[i].top);
            ctx.font = CARD_FONT;
          } else {
            drawGlyph(ctx, lay.slots[i].family, lay.slots[i].left, lay.slots[i].top, lay.slots[i].size, COLOR_TEXT);
          }
        }
        var lines = fitLines(ctx, nodeTextOf(node), lay.w - 2 * TEXT_PAD_X, 2);
        for (var j = 0; j < lines.length; j++) {
          ctx.fillText(lines[j], lay.left + TEXT_PAD_X, lay.top + TEXT_TOP + j * CARD_LINE_H);
        }
        if (node.kind === "module" && node.hasInner) {
          drawNestedMark(ctx, lay.left + lay.w, lay.top + lay.h, styleOf(node, null).border);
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
    var bw = style.borderWidth || 2;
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
        background: style.background,
        border: style.border,
        highlight: { background: style.background, border: style.selectedBorder || style.border },
        hover: { background: style.background, border: style.selectedBorder || style.border }
      },
      title: nodeTitle(node, opts)
    };
    if (style.dashes) spec.shapeProperties.borderDashes = [6, 5];
    if (style.opacity != null) spec.opacity = style.opacity;
    return spec;
  }

  function nodeTitle(node, opts) {
    if (node.kind === "module" && opts && typeof opts.nodeTitle === "function") {
      try {
        var given = opts.nodeTitle(node.data);
        if (given) return str(given);
      } catch (e) { /* fall through */ }
    }
    if (node.kind === "sink") return "結果をまとめる手順";
    if (node.kind === "bus") return "複数のまとまりが共通に使う式";
    var parts = [];
    if (opts && typeof opts.stageLabel === "function") {
      var label = str(opts.stageLabel(str(node.data && node.data.dominant_stage)));
      if (label) parts.push(label);
    }
    return parts.join("\n");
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

  function drawZones(ctx, model, network, opts) {
    var boxes;
    try { boxes = zoneBoxes(model, network); } catch (e) { return; }
    ctx.save();
    for (var i = 0; i < boxes.length; i++) {
      var box = boxes[i];
      roundRectPath(ctx, box.x, box.y, box.w, box.h, 14);
      ctx.lineWidth = 1.5;
      ctx.strokeStyle = COLOR_ZONE;
      ctx.setLineDash([8, 6]);
      ctx.stroke();
      ctx.setLineDash([]);
      var label = "";
      if (opts && typeof opts.stageLabel === "function") label = str(opts.stageLabel(box.stage));
      if (label) {
        ctx.fillStyle = COLOR_ZONE;
        ctx.font = CARD_FONT;
        ctx.textBaseline = "top";
        ctx.textAlign = "left";
        ctx.fillText(label, box.x + 12, box.y + 6);
      }
    }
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
  function edgeSpec(edge, selectedId) {
    var touches = !!selectedId && (edge.from === selectedId || edge.to === selectedId);
    var handoff = edge.kind === "handoff";
    var spec = {
      id: edge.id,
      from: edge.from,
      to: edge.to,
      arrows: "to",
      hidden: handoff ? false : !touches,
      color: { color: handoff ? (touches ? "#334155" : COLOR_EDGE) : COLOR_BUS_EDGE },
      width: handoff ? (touches ? 3.2 : 1.6) : 1.4,
      smooth: { type: "cubicBezier", forceDirection: "vertical", roundness: 0.4 }
    };
    if (edge.title) spec.title = edge.title;
    return spec;
  }

  function mount(container, dto, opts) {
    opts = opts || {};
    try {
      if (!container || !canMount()) return null;
      var model = buildModel(dto, opts);
      if (!model.nodes.length) return null;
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
      var visEdges = [];
      for (var j = 0; j < model.edges.length; j++) {
        var edge = model.edges[j];
        // Bus and sink wiring is hidden by default (it was unreadable when all drawn);
        // handoffs are always drawn, without a line label (the equations go in the tooltip).
        var spec = edgeSpec(edge, "");
        visEdges.push(spec);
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
      network.on("beforeDrawing", function (ctx) {
        drawZones(ctx, model, network, opts);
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
        var updates = [];
        for (var q = 0; q < model.edges.length; q++) {
          updates.push(edgeSpec(model.edges[q], id));
        }
        try { edgeSet.update(updates); } catch (e) { /* noop */ }
      }
      if (opts.selectedId && model.nodeById[opts.selectedId]) {
        try { network.selectNodes([opts.selectedId]); } catch (e) { /* noop */ }
        setSelected(opts.selectedId);
      }

      return {
        network: network,
        model: model,
        setSelected: setSelected,
        // Which icon inside a card is at a canvas point (null when none).
        iconAt: function (nodeId, point) {
          var target = model.nodeById[nodeId];
          if (!target || target.kind === "bus" || !point) return null;
          var bb = visibleBox(network, target);
          if (!bb) return null;
          var slots = cardLayout(target, bb).slots;
          for (var k = 0; k < slots.length; k++) {
            if (slots[k].ellipsis) continue;
            if (point.x >= slots[k].left && point.x <= slots[k].left + slots[k].size &&
                point.y >= slots[k].top && point.y <= slots[k].top + slots[k].size) {
              return slots[k].family;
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
    var families = data.icon_families || [];
    var shown = [];
    for (i = 0; i < families.length; i++) {
      var entry = families[i];
      if (!entry || !entry.family || !present[str(entry.family)] || !plain(entry.label)) continue;
      shown.push('<span class="theory-arch-legend-item">' + iconSvg(entry.family, 16) +
        "<span>" + escAttr(plain(entry.label)) + "</span></span>");
    }
    if (shown.length) parts.push('<span class="theory-arch-legend-group">' + shown.join("") + "</span>");
    var marks = [];
    if (busFoundations(data).length) {
      marks.push("横長の帯: 複数のまとまりが共通に使う式");
    }
    marks.push("点線で囲んだ区画: 同じ段階のまとまり");
    if (busFoundations(data).length || (data.sinks || []).length) {
      marks.push("共通に使う式・結果のまとめとのつながりは、部品を選ぶと表示されます");
    }
    var innerSeen = false;
    for (i = 0; i < modules.length; i++) {
      if (modules[i] && str(modules[i].level) === "inner") { innerSeen = true; break; }
    }
    if (innerSeen) marks.push("重なった四角: 内側にまとまりを持つ");
    if (sinks.length) marks.push("水色の札: 論文全体の結果をまとめる手順");
    if (flags.hasThin) marks.push("細い枠: 部分的に出典あり");
    if (flags.hasDashed) marks.push("点線の枠: 要確認");
    for (i = 0; i < marks.length; i++) {
      parts.push('<span class="theory-arch-legend-mark">' + escAttr(marks[i]) + "</span>");
    }
    return '<div class="theory-arch-legend">' + parts.join("") + "</div>";
  }

  window.TheoryArchitecture = {
    styleFromVisSpec: styleFromVisSpec,
    GLYPHS: GLYPHS,
    familyKeys: familyKeys,
    iconSvg: iconSvg,
    legendHtml: legendHtml,
    busFoundations: busFoundations,
    buildModel: buildModel,
    mount: mount
  };
})();
