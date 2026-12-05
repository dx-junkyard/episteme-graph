/**
 * Orthogonal arrow routing for the theory architecture diagram (design doc section 15, RT1-RT8).
 *
 * - ES5 / IIFE. Exposes window.TheoryArchitectureRouter. Pure functions: no DOM, no drawing library.
 * - route(boxes, edges, opts) -> {paths, metrics}. Paths are polylines of horizontal and vertical
 *   segments that go around the part boxes. Same input gives the same output (no randomness).
 * - metrics is for verification only and is never shown on screen.
 * - Never throws: on failure it returns {paths: {}, metrics: null}.
 */
(function () {
  "use strict";

  var DEFAULT_CELL = 10;
  var DEFAULT_CLEARANCE = 10;
  var MARGIN_CELLS = 4;
  var DEFAULT_TURN_COST = 4;
  var DEFAULT_SAME_DIR_COST = 8;
  var DEFAULT_CROSS_COST = 10;
  var DEFAULT_LANE_STEP = 6;
  var DEFAULT_LANE_MIN = 3;
  var DEFAULT_DETOUR_FACTOR = 3;
  var BUNDLE_CELLS = 4;
  var PORT_EDGE_FRACTION = 0.15;
  // directions: 0 right, 1 down, 2 left, 3 up
  var DX = [1, 0, -1, 0];
  var DY = [0, 1, 0, -1];

  function num(value, fallback) {
    return typeof value === "number" && isFinite(value) && value > 0 ? value : fallback;
  }

  // ------------------------------------------------------------------------
  // binary heap (own implementation; ties broken by the caller's comparator)
  // ------------------------------------------------------------------------

  function Heap(less) {
    this.items = [];
    this.less = less;
  }
  Heap.prototype.size = function () { return this.items.length; };
  Heap.prototype.push = function (item) {
    var items = this.items;
    var i = items.length;
    items.push(item);
    while (i > 0) {
      var parent = (i - 1) >> 1;
      if (!this.less(items[i], items[parent])) break;
      var tmp = items[i]; items[i] = items[parent]; items[parent] = tmp;
      i = parent;
    }
  };
  Heap.prototype.pop = function () {
    var items = this.items;
    var top = items[0];
    var last = items.pop();
    if (items.length) {
      items[0] = last;
      var i = 0;
      var n = items.length;
      for (;;) {
        var l = 2 * i + 1;
        var r = l + 1;
        var m = i;
        if (l < n && this.less(items[l], items[m])) m = l;
        if (r < n && this.less(items[r], items[m])) m = r;
        if (m === i) break;
        var t = items[i]; items[i] = items[m]; items[m] = t;
        i = m;
      }
    }
    return top;
  };

  // ------------------------------------------------------------------------
  // geometry helpers
  // ------------------------------------------------------------------------

  function centerOf(box) {
    return { x: (box.left + box.right) / 2, y: (box.top + box.bottom) / 2 };
  }

  // Segment (axis-aligned or not) against the strict interior of a rectangle (Liang-Barsky).
  function segmentHitsRect(a, b, rect) {
    var t0 = 0;
    var t1 = 1;
    var dx = b.x - a.x;
    var dy = b.y - a.y;
    var p = [-dx, dx, -dy, dy];
    var q = [a.x - rect.left, rect.right - a.x, a.y - rect.top, rect.bottom - a.y];
    for (var i = 0; i < 4; i++) {
      if (p[i] === 0) {
        if (q[i] <= 0) return false;
      } else {
        var t = q[i] / p[i];
        if (p[i] < 0) { if (t > t1) return false; if (t > t0) t0 = t; }
        else { if (t < t0) return false; if (t < t1) t1 = t; }
      }
    }
    return t1 - t0 > 1e-9;
  }

  function orient(a, b, c) {
    var v = (b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x);
    return v > 1e-9 ? 1 : (v < -1e-9 ? -1 : 0);
  }

  function properCross(a, b, c, d) {
    var o1 = orient(a, b, c);
    var o2 = orient(a, b, d);
    var o3 = orient(c, d, a);
    var o4 = orient(c, d, b);
    return o1 * o2 < 0 && o3 * o4 < 0;
  }

  function collinearOverlap(a, b, c, d) {
    if (orient(a, b, c) !== 0 || orient(a, b, d) !== 0) return 0;
    var horizontal = Math.abs(b.x - a.x) >= Math.abs(b.y - a.y);
    var a0 = horizontal ? Math.min(a.x, b.x) : Math.min(a.y, b.y);
    var a1 = horizontal ? Math.max(a.x, b.x) : Math.max(a.y, b.y);
    var c0 = horizontal ? Math.min(c.x, d.x) : Math.min(c.y, d.y);
    var c1 = horizontal ? Math.max(c.x, d.x) : Math.max(c.y, d.y);
    var len = Math.min(a1, c1) - Math.max(a0, c0);
    return len > 1e-6 ? len : 0;
  }

  function samePoint(a, b) {
    return Math.abs(a.x - b.x) < 1e-6 && Math.abs(a.y - b.y) < 1e-6;
  }

  // ------------------------------------------------------------------------
  // metrics (verification only)
  // ------------------------------------------------------------------------

  function computeMetrics(boxes, edges, paths, unrouted) {
    var boxById = {};
    var i;
    for (i = 0; i < boxes.length; i++) boxById[boxes[i].id] = boxes[i];
    var segs = [];
    var boxHits = 0;
    for (i = 0; i < edges.length; i++) {
      var edge = edges[i];
      var path = paths[edge.id];
      if (!path || path.length < 2) continue;
      for (var k = 0; k + 1 < path.length; k++) {
        segs.push({ edge: edge.id, a: path[k], b: path[k + 1] });
        for (var m = 0; m < boxes.length; m++) {
          if (boxes[m].id === edge.from || boxes[m].id === edge.to) continue;
          if (segmentHitsRect(path[k], path[k + 1], boxes[m])) boxHits += 1;
        }
      }
    }
    var overlap = 0;
    var crossings = 0;
    for (i = 0; i < segs.length; i++) {
      for (var j = i + 1; j < segs.length; j++) {
        if (segs[i].edge === segs[j].edge) continue;
        overlap += collinearOverlap(segs[i].a, segs[i].b, segs[j].a, segs[j].b);
        if (properCross(segs[i].a, segs[i].b, segs[j].a, segs[j].b)) crossings += 1;
      }
    }
    return { boxHits: boxHits, overlap: Math.round(overlap * 100) / 100, crossings: crossings, unrouted: unrouted };
  }

  function straightMetrics(boxes, edges) {
    try {
      var boxById = {};
      var i;
      for (i = 0; i < boxes.length; i++) boxById[boxes[i].id] = boxes[i];
      var paths = {};
      var unrouted = 0;
      for (i = 0; i < edges.length; i++) {
        var from = boxById[edges[i].from];
        var to = boxById[edges[i].to];
        if (!from || !to) { unrouted += 1; continue; }
        paths[edges[i].id] = [centerOf(from), centerOf(to)];
      }
      return computeMetrics(boxes, edges, paths, unrouted);
    } catch (e) {
      return null;
    }
  }

  // ------------------------------------------------------------------------
  // routing
  // ------------------------------------------------------------------------

  function route(boxes, edges, opts) {
    try {
      return routeInner(boxes || [], edges || [], opts || {});
    } catch (e) {
      return { paths: {}, metrics: null };
    }
  }

  function routeInner(boxes, edges, opts) {
    var cell = num(opts.cell, DEFAULT_CELL);
    var clearance = num(opts.clearance, DEFAULT_CLEARANCE);
    if (!boxes.length) return { paths: {}, metrics: computeMetrics(boxes, edges, {}, 0) };
    var boxById = {};
    var i;
    var minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity;
    for (i = 0; i < boxes.length; i++) {
      var b = boxes[i];
      boxById[b.id] = b;
      minX = Math.min(minX, b.left); minY = Math.min(minY, b.top);
      maxX = Math.max(maxX, b.right); maxY = Math.max(maxY, b.bottom);
    }
    var pad = MARGIN_CELLS * cell + clearance;
    var originX = Math.floor((minX - pad) / cell) * cell;
    var originY = Math.floor((minY - pad) / cell) * cell;
    var cols = Math.ceil((maxX + pad - originX) / cell) + 1;
    var rows = Math.ceil((maxY + pad - originY) / cell) + 1;
    var total = cols * rows;
    var maxExpand = num(opts.maxExpand, total * 4);
    var turnCost = num(opts.turnCost, DEFAULT_TURN_COST);
    var sameDirCost = num(opts.sameDirCost, DEFAULT_SAME_DIR_COST);
    var crossCost = num(opts.crossCost, DEFAULT_CROSS_COST);
    var laneStep = num(opts.laneStep, DEFAULT_LANE_STEP);
    var laneMin = num(opts.laneMin, DEFAULT_LANE_MIN);
    var detourFactor = num(opts.detourFactor, DEFAULT_DETOUR_FACTOR);

    function cx(col) { return originX + col * cell + cell / 2; }
    function cy(row) { return originY + row * cell + cell / 2; }
    function colOf(x) { return Math.min(cols - 1, Math.max(0, Math.floor((x - originX) / cell))); }
    function rowOf(y) { return Math.min(rows - 1, Math.max(0, Math.floor((y - originY) / cell))); }

    // blocked cells: centre inside any box grown by the clearance
    var blocked = new Uint8Array(total);
    for (i = 0; i < boxes.length; i++) {
      var bx = boxes[i];
      var c0 = colOf(bx.left - clearance - cell);
      var c1 = colOf(bx.right + clearance + cell);
      var r0 = rowOf(bx.top - clearance - cell);
      var r1 = rowOf(bx.bottom + clearance + cell);
      for (var r = r0; r <= r1; r++) {
        for (var c = c0; c <= c1; c++) {
          var px = cx(c);
          var py = cy(r);
          if (px > bx.left - clearance && px < bx.right + clearance &&
              py > bx.top - clearance && py < bx.bottom + clearance) blocked[r * cols + c] = 1;
        }
      }
    }

    // ports: one side per end, ports on a shared side spread evenly (RT4)
    var ends = [];
    for (i = 0; i < edges.length; i++) {
      var e = edges[i];
      var from = boxById[e.from];
      var to = boxById[e.to];
      if (!from || !to) { ends.push(null); continue; }
      var fc = centerOf(from);
      var tc = centerOf(to);
      var dx = tc.x - fc.x;
      var dy = tc.y - fc.y;
      var fromSide, toSide;
      if (Math.abs(dx) >= Math.abs(dy)) { fromSide = dx >= 0 ? 0 : 2; toSide = dx >= 0 ? 2 : 0; }
      else { fromSide = dy >= 0 ? 1 : 3; toSide = dy >= 0 ? 3 : 1; }
      ends.push({
        from: { box: from, side: fromSide, other: tc, edge: e.id, end: 0 },
        to: { box: to, side: toSide, other: fc, edge: e.id, end: 1 }
      });
    }
    var groups = {};
    var order = [];
    for (i = 0; i < ends.length; i++) {
      if (!ends[i]) continue;
      var pair = [ends[i].from, ends[i].to];
      for (var pi = 0; pi < 2; pi++) {
        var key = pair[pi].box.id + "|" + pair[pi].side;
        if (!groups[key]) { groups[key] = []; order.push(key); }
        groups[key].push(pair[pi]);
      }
    }
    for (var g = 0; g < order.length; g++) {
      var list = groups[order[g]];
      var horizontalSide = list[0].side === 0 || list[0].side === 2;
      list.sort(function (p, q) {
        var pv = horizontalSide ? p.other.y : p.other.x;
        var qv = horizontalSide ? q.other.y : q.other.x;
        if (pv !== qv) return pv - qv;
        if (p.edge !== q.edge) return p.edge < q.edge ? -1 : 1;
        return p.end - q.end;
      });
      var box = list[0].box;
      var lo = horizontalSide ? box.top : box.left;
      var hi = horizontalSide ? box.bottom : box.right;
      var span = hi - lo;
      var last = -Infinity;
      for (var li = 0; li < list.length; li++) {
        var t = PORT_EDGE_FRACTION + (1 - 2 * PORT_EDGE_FRACTION) * (li + 0.5) / list.length;
        var coord = lo + span * t;
        // snap to a grid line centre so the first segment needs no jog
        var snapped = horizontalSide ? cy(rowOf(coord)) : cx(colOf(coord));
        if (snapped <= last) snapped = last + cell;
        if (snapped > hi - 1) snapped = Math.min(hi - 1, last > -Infinity ? last : snapped);
        last = snapped;
        list[li].coord = snapped;
      }
    }

    function portPoint(p) {
      var box = p.box;
      if (p.side === 0) return { x: box.right, y: p.coord };
      if (p.side === 2) return { x: box.left, y: p.coord };
      if (p.side === 1) return { x: p.coord, y: box.bottom };
      return { x: p.coord, y: box.top };
    }

    // exit cell: first cell outside the grown box along the outward direction
    function exitCell(p) {
      var pt = portPoint(p);
      var d = p.side;
      var col = colOf(pt.x);
      var row = rowOf(pt.y);
      for (var guard = 0; guard < 200; guard++) {
        var x = cx(col);
        var y = cy(row);
        var inside = x > p.box.left - clearance && x < p.box.right + clearance &&
          y > p.box.top - clearance && y < p.box.bottom + clearance;
        if (!inside) break;
        col += DX[d]; row += DY[d];
        if (col < 0 || col >= cols || row < 0 || row >= rows) return null;
      }
      return { col: col, row: row };
    }

    // occupancy: per cell, passes by horizontal / vertical moves
    var occH = new Uint16Array(total);
    var occV = new Uint16Array(total);
    var bundles = {};

    var stamp = new Int32Array(total * 4);
    var gCost = new Float64Array(total * 4);
    var parent = new Int32Array(total * 4);
    var generation = 0;

    var paths = {};
    var unrouted = 0;

    // A* over (cell, direction). factor scales the same-direction / crossing penalties.
    function search(startIdx, goalIdx, sc, gc, d0, fromBundle, toBundle, factor) {
      generation += 1;
      var heap = new Heap(function (p, q) {
        if (p.f !== q.f) return p.f < q.f;
        if (p.h !== q.h) return p.h < q.h;
        return p.state < q.state;
      });
      var startState = startIdx * 4 + d0;
      stamp[startState] = generation;
      gCost[startState] = 0;
      parent[startState] = -1;
      var gcol = gc.col, grow = gc.row;
      var h0 = Math.abs(sc.col - gcol) + Math.abs(sc.row - grow);
      heap.push({ state: startState, f: h0, h: h0 });
      var expanded = 0;
      var foundState = -1;
      while (heap.size() && expanded < maxExpand) {
        var cur = heap.pop();
        var state = cur.state;
        if (cur.f - cur.h > gCost[state] + 1e-9) continue; // stale entry
        var idx = state >> 2;
        var dir = state & 3;
        if (idx === goalIdx) { foundState = state; break; }
        expanded += 1;
        var col = idx % cols;
        var row = (idx - col) / cols;
        for (var nd = 0; nd < 4; nd++) {
          if (nd === ((dir + 2) & 3)) continue;
          var nc = col + DX[nd];
          var nr = row + DY[nd];
          if (nc < 0 || nc >= cols || nr < 0 || nr >= rows) continue;
          var nIdx = nr * cols + nc;
          if (blocked[nIdx] && nIdx !== goalIdx && nIdx !== startIdx) continue;
          var step = 1 + (nd !== dir ? turnCost : 0);
          var horizontal = nd === 0 || nd === 2;
          var same = horizontal ? occH[nIdx] : occV[nIdx];
          var cross = horizontal ? occV[nIdx] : occH[nIdx];
          if (same || cross) {
            // bundling out of / into the same part is allowed for the first few cells
            var relief = fromBundle[nIdx] || toBundle[nIdx];
            if (!relief) step += (same * sameDirCost + cross * crossCost) * factor;
          }
          var ns = nIdx * 4 + nd;
          var ng = gCost[state] + step;
          if (stamp[ns] === generation && gCost[ns] <= ng) continue;
          stamp[ns] = generation;
          gCost[ns] = ng;
          parent[ns] = state;
          var nh = Math.abs(nc - gcol) + Math.abs(nr - grow);
          heap.push({ state: ns, f: ng + nh, h: nh });
        }
      }
      if (foundState < 0) return null;
      var out = [];
      var walk = foundState;
      while (walk >= 0) {
        out.push(walk >> 2);
        walk = parent[walk];
      }
      out.reverse();
      return out;
    }

    for (i = 0; i < edges.length; i++) {
      var edge = edges[i];
      var en = ends[i];
      if (!en) { unrouted += 1; continue; }
      var startPort = en.from;
      var goalPort = en.to;
      var startPt = portPoint(startPort);
      var goalPt = portPoint(goalPort);
      var sc = exitCell(startPort);
      var gc = exitCell(goalPort);
      if (!sc || !gc) { unrouted += 1; continue; }
      var startIdx = sc.row * cols + sc.col;
      var goalIdx = gc.row * cols + gc.col;
      var fromBundle = bundles[edge.from] || (bundles[edge.from] = {});
      var toBundle = bundles[edge.to] || (bundles[edge.to] = {});

      var cells = search(startIdx, goalIdx, sc, gc, startPort.side, fromBundle, toBundle, 1);
      if (!cells) { unrouted += 1; continue; }
      // A route much longer than the straight distance is tried once more with the overlap
      // penalties halved (the lane pass resolves overlaps afterwards).
      var straightCells = (Math.abs(gc.col - sc.col) + Math.abs(gc.row - sc.row)) + 1;
      if (cells.length > detourFactor * straightCells) {
        var retry = search(startIdx, goalIdx, sc, gc, startPort.side, fromBundle, toBundle, 0.5);
        if (retry && retry.length < cells.length) cells = retry;
      }

      // record occupancy and bundle cells
      for (var ci = 0; ci < cells.length; ci++) {
        var cIdx = cells[ci];
        var prev = ci > 0 ? cells[ci - 1] : -1;
        var next = ci + 1 < cells.length ? cells[ci + 1] : -1;
        var usedH = false;
        var usedV = false;
        if (prev >= 0) { if (Math.floor(prev / cols) === Math.floor(cIdx / cols)) usedH = true; else usedV = true; }
        if (next >= 0) { if (Math.floor(next / cols) === Math.floor(cIdx / cols)) usedH = true; else usedV = true; }
        if (prev < 0 && next < 0) usedH = true;
        if (usedH) occH[cIdx] += 1;
        if (usedV) occV[cIdx] += 1;
        if (ci < BUNDLE_CELLS) fromBundle[cIdx] = true;
        if (ci >= cells.length - BUNDLE_CELLS) toBundle[cIdx] = true;
      }

      // polyline: port -> exit cell ... entry cell -> port, keep only the corners
      var pts = [startPt];
      for (var pk = 0; pk < cells.length; pk++) {
        var pcol = cells[pk] % cols;
        pts.push({ x: cx(pcol), y: cy((cells[pk] - pcol) / cols) });
      }
      pts.push(goalPt);
      // make every segment axis-aligned around the stubs (ports are snapped to grid lines)
      var fixed = [pts[0]];
      for (var qk = 1; qk < pts.length; qk++) {
        var pa = fixed[fixed.length - 1];
        var pb = pts[qk];
        if (pa.x !== pb.x && pa.y !== pb.y) {
          // a stub that does not line up with its cell centre: bend once, towards the cell first
          if (qk === 1) fixed.push({ x: startPort.side === 0 || startPort.side === 2 ? pb.x : pa.x,
            y: startPort.side === 0 || startPort.side === 2 ? pa.y : pb.y });
          else fixed.push({ x: pb.x, y: pa.y });
        }
        fixed.push(pb);
      }
      paths[edge.id] = simplify(fixed);
    }

    resolveLanes(paths, boxes, boxById, edges, laneStep, laneMin);
    return { paths: paths, metrics: computeMetrics(boxes, edges, paths, unrouted) };
  }

  // ------------------------------------------------------------------------
  // lane pass: segments of different lines lying on the same axis coordinate with overlapping spans
  // are spread evenly across the passage (the bundle centre keeps the original coordinate).
  // First and last segments (touching the start / end part) are never moved: their ports differ.
  // ------------------------------------------------------------------------

  function resolveLanes(paths, boxes, boxById, edges, laneStep, laneMin) {
    var segs = [];
    var id, path, k;
    for (var ei = 0; ei < edges.length; ei++) {
      id = edges[ei].id;
      path = paths[id];
      if (!path || path.length < 2) continue;
      for (k = 0; k + 1 < path.length; k++) {
        var a = path[k];
        var b = path[k + 1];
        var horizontal = Math.abs(a.y - b.y) < 1e-9 && Math.abs(a.x - b.x) > 1e-9;
        var vertical = Math.abs(a.x - b.x) < 1e-9 && Math.abs(a.y - b.y) > 1e-9;
        if (!horizontal && !vertical) continue;
        var fixed = k === 0 || k + 2 >= path.length;
        // sort key: where the line goes after this segment (the coordinate of its neighbouring points
        // across the axis), so lines do not swap places inside the bundle
        var before = path[k - 1];
        var after = path[k + 2];
        var across = horizontal ? "y" : "x";
        var ks = [];
        if (before) ks.push(before[across]);
        if (after) ks.push(after[across]);
        var key = ks.length ? (ks[0] + (ks.length > 1 ? ks[1] : ks[0])) / 2 : (horizontal ? a.y : a.x);
        // a U-turn (both neighbours on the same side of the segment) nests: the line whose neighbours
        // are closer takes the inner lane, so the order is reversed for such bundles
        var here = horizontal ? a.y : a.x;
        var uturn = ks.length === 2 && ((ks[0] < here && ks[1] < here) || (ks[0] > here && ks[1] > here));
        segs.push({
          edge: id, path: path, k: k, horizontal: horizontal, fixed: fixed, key: key, uturn: uturn,
          coord: horizontal ? a.y : a.x,
          lo: horizontal ? Math.min(a.x, b.x) : Math.min(a.y, b.y),
          hi: horizontal ? Math.max(a.x, b.x) : Math.max(a.y, b.y)
        });
      }
    }
    var groups = {};
    var order = [];
    var i;
    for (i = 0; i < segs.length; i++) {
      var gk = (segs[i].horizontal ? "h" : "v") + Math.round(segs[i].coord * 1000);
      if (!groups[gk]) { groups[gk] = []; order.push(gk); }
      groups[gk].push(segs[i]);
    }
    var moves = [];
    for (var gi = 0; gi < order.length; gi++) {
      var list = groups[order[gi]];
      if (list.length < 2) continue;
      list.sort(function (p, q) { return p.lo !== q.lo ? p.lo - q.lo : (p.edge < q.edge ? -1 : p.edge > q.edge ? 1 : p.k - q.k); });
      var cluster = [list[0]];
      var hiMax = list[0].hi;
      var clusters = [];
      for (i = 1; i < list.length; i++) {
        if (list[i].lo < hiMax - 1e-6) { cluster.push(list[i]); if (list[i].hi > hiMax) hiMax = list[i].hi; }
        else { clusters.push(cluster); cluster = [list[i]]; hiMax = list[i].hi; }
      }
      clusters.push(cluster);
      for (var ci = 0; ci < clusters.length; ci++) {
        var cl = clusters[ci];
        var distinct = {};
        var nEdges = 0;
        for (i = 0; i < cl.length; i++) { if (!distinct[cl[i].edge]) { distinct[cl[i].edge] = true; nEdges += 1; } }
        if (nEdges < 2) continue;
        planLanes(cl, boxes, laneStep, laneMin, moves);
      }
    }
    for (i = 0; i < moves.length; i++) {
      var mv = moves[i];
      var s0 = mv.seg;
      var p0 = s0.path[s0.k];
      var p1 = s0.path[s0.k + 1];
      if (s0.horizontal) { p0.y += mv.delta; p1.y += mv.delta; } else { p0.x += mv.delta; p1.x += mv.delta; }
    }
  }

  function planLanes(cluster, boxes, laneStep, laneMin, moves) {
    var movable = [];
    var fixedCount = 0;
    var i;
    for (i = 0; i < cluster.length; i++) { if (cluster[i].fixed) fixedCount += 1; else movable.push(cluster[i]); }
    if (!movable.length) return;
    var horizontal = movable[0].horizontal;
    var coord = movable[0].coord;
    var lo = Infinity, hi = -Infinity;
    for (i = 0; i < cluster.length; i++) { lo = Math.min(lo, cluster[i].lo); hi = Math.max(hi, cluster[i].hi); }
    // room on both sides of the bundle (nearest part box across the axis within the span)
    var up = Infinity, down = Infinity;
    for (i = 0; i < boxes.length; i++) {
      var bx = boxes[i];
      var bLo = horizontal ? bx.left : bx.top;
      var bHi = horizontal ? bx.right : bx.bottom;
      if (!(bLo < hi && bHi > lo)) continue;
      var cLo = horizontal ? bx.top : bx.left;
      var cHi = horizontal ? bx.bottom : bx.right;
      if (cHi <= coord) up = Math.min(up, coord - cHi);
      else if (cLo >= coord) down = Math.min(down, cLo - coord);
    }
    var half = Math.max(0, Math.min(up, down) - 1.5);
    var lanes = movable.length + (fixedCount ? 1 : 0);
    var step = lanes > 1 ? Math.min(laneStep, (2 * half) / (lanes - 1)) : 0;
    if (step < laneMin) step = laneMin;
    // offsets: centred on the original coordinate; with a fixed segment it keeps offset 0
    var offsets = [];
    if (fixedCount) {
      offsets.push(0);
      for (i = 1; offsets.length < lanes; i++) {
        offsets.push(i * step);
        if (offsets.length < lanes) offsets.push(-i * step);
      }
      offsets.shift(); // offset 0 belongs to the fixed segment
    } else {
      for (i = 0; i < lanes; i++) offsets.push((i - (lanes - 1) / 2) * step);
    }
    offsets.sort(function (p, q) { return p - q; });
    var uturns = 0;
    for (i = 0; i < movable.length; i++) { if (movable[i].uturn) uturns += 1; }
    var sign = uturns * 2 > movable.length ? -1 : 1;
    movable.sort(function (p, q) {
      if (p.key !== q.key) return sign * (p.key - q.key);
      return p.edge < q.edge ? -1 : p.edge > q.edge ? 1 : p.k - q.k;
    });
    for (i = 0; i < movable.length; i++) {
      var delta = offsets[i];
      var seg = movable[i];
      if (!delta) continue;
      // a shifted segment must not enter a part box
      var blockedBox = false;
      var shifted = seg.coord + delta;
      for (var m = 0; m < boxes.length && !blockedBox; m++) {
        var b2 = boxes[m];
        if (horizontal) {
          if (shifted > b2.top && shifted < b2.bottom && seg.lo < b2.right && seg.hi > b2.left) blockedBox = true;
        } else if (shifted > b2.left && shifted < b2.right && seg.lo < b2.bottom && seg.hi > b2.top) blockedBox = true;
      }
      if (!blockedBox) moves.push({ seg: seg, delta: delta });
    }
  }

  // Drop repeated points and middle points of straight runs (only corners remain).
  function simplify(points) {
    var out = [];
    var i;
    for (i = 0; i < points.length; i++) {
      if (out.length && samePoint(out[out.length - 1], points[i])) continue;
      out.push({ x: points[i].x, y: points[i].y });
    }
    var result = [];
    for (i = 0; i < out.length; i++) {
      if (result.length >= 1 && i + 1 < out.length) {
        var a = result[result.length - 1];
        var b = out[i];
        var c = out[i + 1];
        if ((a.x === b.x && b.x === c.x) || (a.y === b.y && b.y === c.y)) continue;
      }
      result.push(out[i]);
    }
    return result;
  }

  window.TheoryArchitectureRouter = {
    route: route,
    straightMetrics: straightMetrics
  };
})();
