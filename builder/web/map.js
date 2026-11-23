// Course map for the admin pages: aerial photo, course shapes, the cart's
// keep-out overlay, cart routes and hand-drawn keep-out areas on a canvas.
// Pan by dragging, zoom with the wheel; a click without a drag goes to onClick.
"use strict";

const STYLE = {
  fairway: "#5fa04e", rough: "#4a8740", water: "#3b7fc4", bunker: "#eadfa6",
  tee: "#8fd06f", green: "#7fdc69", building: "#8b6d4f",
};
const ORDER = ["fairway", "rough", "water", "bunker", "tee", "green", "building"];
const YD = 1.09361;

// d: a course from GET /api/courses/<id> (course, aerial, grid, routes)
const makeMap = (canvas, d, base) => {
  const C = d.course;
  const ctx = canvas.getContext("2d");
  const all = C.outline.length ? C.outline : C.holes.flatMap((h) => h.line);
  const lat0 = all.reduce((s, p) => s + p[0], 0) / all.length;
  const lon0 = all.reduce((s, p) => s + p[1], 0) / all.length;
  const kx = 111320 * Math.cos(lat0 * Math.PI / 180), ky = 110540;
  const xy = (p) => ({ x: (p[1] - lon0) * kx, y: (p[0] - lat0) * ky });
  const ll = (q) => [+(lat0 + q.y / ky).toFixed(7), +(lon0 + q.x / kx).toFixed(7)];
  const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);

  const m = {
    layers: { aerial: true, shapes: true, keepout: false, routes: true, holes: true, nogo: true },
    hole: null,          // hole number in hole view, null for the whole course
    zones: [],           // [{name, pts: [[lat, lon]]}]
    drawn: [],           // cart paths drawn by hand: [{name, pts: [[lat, lon]]}]
    draftLine: false,    // the draft is a path (open line), not an area
    selected: -1,
    draft: null,         // corners of an area being drawn
    stops: [],           // [{p: [lat, lon], kind: "tee" | "green" | "aim", hand: bool, on: bool}]
    routeEdits: {},      // cart routes drawn by hand, not yet saved: {route id: [[lat, lon]]}
    selRoute: null,      // id of the route being edited (drawn on top, white)
    draftColor: null,
    hover: null,
    onClick: null,
  };
  let W = 0, H = 0, dpr = 1;
  const v = { cx: 0, cy: 0, s: 1, r: 0 };

  // ---- images ----------------------------------------------------------------
  const img = (src, smooth = true) => {
    const i = new Image();
    i.onload = () => m.draw();
    i.src = src;
    i.smooth = smooth;
    return i;
  };
  const tiles = ((d.aerial && d.aerial.tiles) || [])
    .sort((a, b) => (b.src.includes("wide") ? 1 : 0) - (a.src.includes("wide") ? 1 : 0))
    .map((t) => ({ ...t, a: xy([t.north, t.west]), b: xy([t.south, t.east]), img: img(`${base}/app/${t.src}`) }));
  let keep = null;
  m.reloadKeepout = (grid) => {
    const g = grid || d.grid;
    if (!g) { keep = null; return; }
    const w = g.lon0 + g.x0 / g.kx, e = g.lon0 + (g.x0 + g.w * g.cell) / g.kx;
    const s = g.lat0 + g.y0 / g.ky, n = g.lat0 + (g.y0 + g.h * g.cell) / g.ky;
    keep = { a: xy([n, w]), b: xy([s, e]), img: img(`${base}/app/${g.overlay}?t=${Date.now()}`, false) };
  };
  m.reloadKeepout();

  // ---- geometry ----------------------------------------------------------------
  const feats = C.features.filter((f) => f.kind === "poly" && STYLE[f.layer])
    .sort((a, b) => ORDER.indexOf(a.layer) - ORDER.indexOf(b.layer))
    .map((f) => ({ layer: f.layer, rings: f.rings.map((r) => r.map(xy)) }));
  // mapped (OpenStreetMap) cart paths; hand-drawn ones are drawn from m.drawn so edits show at once
  const paths = C.features.filter((f) => f.kind === "line" && f.layer === "cartpath" && !f.drawn).map((f) => f.pts.map(xy));
  const outline = C.outline.map(xy);
  const holes = C.holes.map((h) => ({
    no: h.no, line: h.line.map(xy), pin: xy(h.pin || h.line[h.line.length - 1]),
    tees: (h.tees || []).map(xy), green: (h.green || []).map(xy),
  }));
  const routes = (d.routes || []).map((r) => ({ id: r.id, hole: r.hole, pts: r.pts.map(xy), flagged: r.flags.length > 0, hand: r.hand }));
  const holeOf = (id) => +(/^h(\d+)-/.exec(id) || [])[1];

  const toScreen = (q) => {
    const dx = q.x - v.cx, dy = q.y - v.cy, c = Math.cos(v.r), s = Math.sin(v.r);
    return { x: W / 2 + v.s * (dx * c - dy * s), y: H / 2 - v.s * (dx * s + dy * c) };
  };
  const toLocal = (sx, sy) => {
    const dx = (sx - W / 2) / v.s, dy = -(sy - H / 2) / v.s, c = Math.cos(v.r), s = Math.sin(v.r);
    return { x: v.cx + dx * c + dy * s, y: v.cy - dx * s + dy * c };
  };
  m.toLatLon = (sx, sy) => ll(toLocal(sx, sy));
  m.screenOf = (p) => toScreen(xy(p));

  // fit points (local meters) with rotation r; pad in screen pixels
  const fit = (pts, r, pad = 40) => {
    if (!pts.length || !W) return;
    v.r = r;
    const c = Math.cos(r), s = Math.sin(r);
    const rx = pts.map((p) => p.x * c - p.y * s), ry = pts.map((p) => p.x * s + p.y * c);
    const x0 = Math.min(...rx), x1 = Math.max(...rx), y0 = Math.min(...ry), y1 = Math.max(...ry);
    v.s = Math.min((W - 2 * pad) / Math.max(x1 - x0, 20), (H - 2 * pad) / Math.max(y1 - y0, 20));
    const mx = (x0 + x1) / 2, my = (y0 + y1) / 2;
    v.cx = mx * c + my * s;
    v.cy = -mx * s + my * c;
  };
  m.showHole = (no) => {
    m.hole = no;
    const h = holes.find((x) => x.no === no);
    if (h) {
      const a = h.tees.length ? h.tees[0] : h.line[0];
      const ang = Math.atan2(h.pin.y - a.y, h.pin.x - a.x);
      fit([...h.line, ...h.tees, ...h.green], Math.PI / 2 - ang, 50);
    }
    m.draw();
  };
  m.showAll = () => {
    m.hole = null;
    fit(outline.length ? outline : holes.flatMap((h) => h.line), 0, 24);
    m.draw();
  };
  m.zoomTo = (pts) => { fit(pts.map(xy), v.r, 80); m.draw(); };

  // ---- drawing ---------------------------------------------------------------------
  const pathOf = (pts, close) => {
    ctx.beginPath();
    pts.forEach((p, i) => { const s = toScreen(p); i ? ctx.lineTo(s.x, s.y) : ctx.moveTo(s.x, s.y); });
    if (close) ctx.closePath();
  };
  const image = (t, alpha = 1) => {
    if (!t.img.complete || !t.img.naturalWidth) return;
    const a = toScreen(t.a), c = Math.cos(v.r), s = Math.sin(v.r);
    ctx.save();
    ctx.globalAlpha = alpha;
    ctx.imageSmoothingEnabled = t.img.smooth;
    // map the image's x (east) and y (south) axes onto the screen
    const w = t.b.x - t.a.x, h = t.a.y - t.b.y;
    ctx.setTransform(dpr * v.s * c, -dpr * v.s * s, dpr * v.s * s, dpr * v.s * c, dpr * a.x, dpr * a.y);
    ctx.drawImage(t.img, 0, 0, w, h);
    ctx.restore();
  };
  const label = (text, s, opts = {}) => {
    ctx.font = `${opts.bold ? "700" : "600"} ${opts.size || 12}px system-ui, sans-serif`;
    const w = ctx.measureText(text).width + 10, h = (opts.size || 12) + 8;
    ctx.fillStyle = opts.bg || "rgba(22,38,74,.85)";
    ctx.beginPath();
    ctx.roundRect(s.x - w / 2, s.y - h / 2, w, h, h / 2);
    ctx.fill();
    ctx.fillStyle = opts.fg || "#fff";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(text, s.x, s.y + 0.5);
  };

  m.draw = () => {
    if (!W) return;
    const L = m.layers;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = "#24361f";
    ctx.fillRect(0, 0, W, H);
    if (L.aerial) tiles.forEach((t) => image(t));
    if (L.shapes) {
      ctx.globalAlpha = L.aerial ? 0.35 : 1;
      if (!L.aerial && outline.length) { pathOf(outline, true); ctx.fillStyle = "#3d6b35"; ctx.fill(); }
      for (const f of feats) {
        ctx.beginPath();
        for (const r of f.rings) {
          r.forEach((p, i) => { const s = toScreen(p); i ? ctx.lineTo(s.x, s.y) : ctx.moveTo(s.x, s.y); });
          ctx.closePath();
        }
        ctx.fillStyle = STYLE[f.layer];
        ctx.fill("evenodd");
      }
      ctx.globalAlpha = 1;
      ctx.strokeStyle = "rgba(220,220,210,.7)";
      ctx.lineWidth = 2;
      paths.forEach((p) => { pathOf(p); ctx.stroke(); });
    }
    if (outline.length) {
      pathOf(outline, true);
      ctx.strokeStyle = "rgba(255,255,255,.6)";
      ctx.lineWidth = 1.5;
      ctx.setLineDash([6, 4]);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    if (L.keepout && keep) image(keep, 0.85);
    if (L.routes || m.selRoute) {
      // hand-drawn (saved or not) in green, flagged in orange, the one being edited white on top
      const E = m.routeEdits;
      const list = routes.filter((r) => !(r.id in E)).map((r) => ({ ...r, color: r.flagged ? "#ffb347" : r.hand ? "#9be37a" : "#6EC1EA" }))
        .concat(Object.entries(E).filter(([, pts]) => pts).map(([id, pts]) => ({ id, hole: holeOf(id), pts: pts.map(xy), color: "#9be37a" })));
      for (const r of list) {
        const sel = r.id === m.selRoute;
        if ((m.hole != null && r.hole !== m.hole && !sel) || (!L.routes && !sel)) continue;
        pathOf(r.pts);
        ctx.strokeStyle = sel ? "#ffffff" : r.color;
        ctx.lineWidth = sel ? 4 : 2.5;
        ctx.lineCap = "round";
        ctx.lineJoin = "round";
        ctx.stroke();
      }
    }
    if (L.nogo) drawZones();
    drawDrawn();
    if (L.holes) drawHoles();
    drawStops();
    drawDraft();
  };

  const drawDrawn = () => {
    m.drawn.forEach((z, i) => {
      pathOf(z.pts.map(xy));
      ctx.strokeStyle = i === m.selectedPath ? "#ffffff" : "#6EC1EA";
      ctx.lineWidth = i === m.selectedPath ? 6 : 4;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      ctx.stroke();
    });
  };

  // a click near a cart path (mapped or drawn) lands on it, so a drawn path joins up
  m.snap = (p, px = 12) => {
    const q = xy(p), lim = px / v.s;
    let best = null;
    const lines = paths.concat(m.drawn.map((z) => z.pts.map(xy)));
    for (const line of lines) {
      for (let i = 1; i < line.length; i++) {
        const a = line[i - 1], b = line[i], dx = b.x - a.x, dy = b.y - a.y, L = dx * dx + dy * dy;
        const t = L ? Math.max(0, Math.min(1, ((q.x - a.x) * dx + (q.y - a.y) * dy) / L)) : 0;
        const s = { x: a.x + t * dx, y: a.y + t * dy }, d = dist(q, s);
        if (d <= lim && (!best || d < best.d)) best = { d, s };
      }
    }
    return best ? ll(best.s) : null;
  };

  // the way along the cart paths (mapped and drawn) between two points on them,
  // as [lat, lon] points, or null when they don't join (or only by a long way
  // round): so a cart route drawn from click to click along a path follows it
  m.pathBetween = (pa, pb) => {
    const lines = paths.concat(m.drawn.map((z) => z.pts.map(xy)));
    const nodes = new Map();  // "x,y" -> {q, adj: Map(key -> meters)}
    const node = (q) => {
      const k = `${q.x.toFixed(1)},${q.y.toFixed(1)}`;
      if (!nodes.has(k)) nodes.set(k, { q, adj: new Map() });
      return k;
    };
    const link = (u, v) => {
      if (u === v) return;
      const d = dist(nodes.get(u).q, nodes.get(v).q);
      nodes.get(u).adj.set(v, d);
      nodes.get(v).adj.set(u, d);
    };
    const segs = [];
    for (const line of lines) {
      for (let i = 1; i < line.length; i++) {
        const u = node(line[i - 1]), v = node(line[i]);
        link(u, v);
        segs.push([u, v]);
      }
    }
    // a path that stops just short of another joins it (the cart's planner does the same, 6 m)
    for (const [k, n] of nodes) {
      if (n.adj.size !== 1) continue;
      let best = null;
      for (const [k2, n2] of nodes) {
        const d = dist(n.q, n2.q);
        if (k2 !== k && !n.adj.has(k2) && d <= 6 && (!best || d < best.d)) best = { d, k2 };
      }
      if (best) link(k, best.k2);
    }
    const attach = (p) => {
      const q = xy(p);
      let best = null;
      for (const [u, v] of segs) {
        const a = nodes.get(u).q, b = nodes.get(v).q, dx = b.x - a.x, dy = b.y - a.y, L = dx * dx + dy * dy;
        const t = L ? Math.max(0, Math.min(1, ((q.x - a.x) * dx + (q.y - a.y) * dy) / L)) : 0;
        const s = { x: a.x + t * dx, y: a.y + t * dy }, d = dist(q, s);
        if (!best || d < best.d) best = { d, u, v, s };
      }
      if (!best || best.d > 2) return null;
      const k = node(best.s);
      link(k, best.u);
      link(k, best.v);
      return { k, seg: best.u + best.v };
    };
    const A = attach(pa), B = attach(pb);
    if (!A || !B) return null;
    if (A.seg === B.seg) link(A.k, B.k);
    const D = new Map([[A.k, 0]]), prev = new Map(), done = new Set();
    for (;;) {
      let u = null;
      for (const [k, dk] of D) if (!done.has(k) && (u === null || dk < D.get(u))) u = k;
      if (u === null || u === B.k) break;
      done.add(u);
      for (const [v, w] of nodes.get(u).adj) {
        if (!done.has(v) && D.get(u) + w < (D.has(v) ? D.get(v) : Infinity)) { D.set(v, D.get(u) + w); prev.set(v, u); }
      }
    }
    if (!D.has(B.k) || D.get(B.k) > 3 * dist(xy(pa), xy(pb)) + 50) return null;
    const out = [B.k];
    while (out[out.length - 1] !== A.k) out.push(prev.get(out[out.length - 1]));
    return out.reverse().map((k) => ll(nodes.get(k).q));
  };

  const drawZones = () => {
    m.zones.forEach((z, i) => {
      const pts = z.pts.map(xy);
      pathOf(pts, true);
      const sel = i === m.selected;
      ctx.fillStyle = sel ? "rgba(224,53,143,.45)" : "rgba(224,53,143,.28)";
      ctx.fill();
      ctx.strokeStyle = "#e0358f";
      ctx.lineWidth = sel ? 3 : 2;
      ctx.stroke();
      if (z.name) {
        const c = pts.reduce((a, p) => ({ x: a.x + p.x / pts.length, y: a.y + p.y / pts.length }), { x: 0, y: 0 });
        label(z.name, toScreen(c), { bg: "rgba(224,53,143,.9)", size: 11 });
      }
    });
  };

  const drawHoles = () => {
    for (const h of holes) {
      const mine = m.hole == null || h.no === m.hole;
      if (!mine) continue;
      pathOf(h.line);
      ctx.strokeStyle = "rgba(255,255,255,.9)";
      ctx.lineWidth = 2;
      ctx.setLineDash([8, 6]);
      ctx.stroke();
      ctx.setLineDash([]);
      h.tees.forEach((t) => {
        const s = toScreen(t);
        ctx.fillStyle = "#16264A";
        ctx.strokeStyle = "#fff";
        ctx.lineWidth = 2;
        ctx.beginPath();
        ctx.arc(s.x, s.y, 5, 0, 7);
        ctx.fill();
        ctx.stroke();
      });
      const p = toScreen(h.pin);
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(p.x, p.y);
      ctx.lineTo(p.x, p.y - 22);
      ctx.stroke();
      ctx.fillStyle = "#e53935";
      ctx.beginPath();
      ctx.moveTo(p.x, p.y - 22);
      ctx.lineTo(p.x + 13, p.y - 17);
      ctx.lineTo(p.x, p.y - 12);
      ctx.fill();
      if (m.hole == null) {
        label(String(h.no), toScreen(h.tees[0] || h.line[0]), { bold: true, size: 12, bg: "#6EC1EA", fg: "#16264A" });
      } else {
        // yards along each leg of the hole line
        h.line.slice(1).forEach((b, i) => {
          const a = h.line[i];
          label(`${Math.round(dist(a, b) * YD)} yd`, toScreen({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }));
        });
      }
    }
  };

  // cart stops: T = tee stop, G = green-side stop (before the next hole), small dot = target;
  // a hand-set stop has a light blue ring, the one being edited is larger
  const drawStops = () => {
    for (const st of m.stops) {
      const s = toScreen(xy(st.p));
      const r = st.kind === "aim" ? 5 : st.on ? 13 : 10;
      ctx.beginPath();
      ctx.arc(s.x, s.y, r, 0, 7);
      ctx.fillStyle = st.kind === "aim" ? "#fff" : "#16264A";
      ctx.fill();
      ctx.lineWidth = st.hand ? 4 : 2;
      ctx.strokeStyle = st.hand ? "#6EC1EA" : "#fff";
      ctx.stroke();
      if (st.kind !== "aim") {
        ctx.fillStyle = "#fff";
        ctx.font = `700 ${st.on ? 13 : 11}px system-ui, sans-serif`;
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(st.kind === "tee" ? "T" : "G", s.x, s.y + 0.5);
      }
    }
  };

  const drawDraft = () => {
    if (!m.draft || !m.draft.length) return;
    const pts = m.draft.map(xy);
    const col = m.draftColor || (m.draftLine ? "#6EC1EA" : "#e0358f");
    pathOf(m.hover ? [...pts, xy(m.hover)] : pts);
    ctx.strokeStyle = col;
    ctx.lineWidth = 2.5;
    ctx.setLineDash([6, 4]);
    ctx.stroke();
    ctx.setLineDash([]);
    pts.forEach((p, i) => {
      const s = toScreen(p);
      const first = i === 0 && !m.draftLine;
      ctx.fillStyle = first ? "#fff" : col;
      ctx.strokeStyle = col;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(s.x, s.y, first ? 7 : 4.5, 0, 7);
      ctx.fill();
      ctx.stroke();
    });
  };

  // ---- input -------------------------------------------------------------------------
  let drag = null;
  canvas.addEventListener("pointerdown", (e) => {
    canvas.setPointerCapture(e.pointerId);
    drag = { x: e.offsetX, y: e.offsetY, cx: v.cx, cy: v.cy, moved: false };
  });
  canvas.addEventListener("pointermove", (e) => {
    if (m.draft) { m.hover = m.toLatLon(e.offsetX, e.offsetY); if (!drag) m.draw(); }
    if (!drag) return;
    const dx = e.offsetX - drag.x, dy = e.offsetY - drag.y;
    if (!drag.moved && Math.hypot(dx, dy) < 5) return;
    drag.moved = true;
    canvas.classList.add("dragging");
    const c = Math.cos(v.r), s = Math.sin(v.r), mx = dx / v.s, my = -dy / v.s;
    v.cx = drag.cx - (mx * c + my * s);
    v.cy = drag.cy - (-mx * s + my * c);
    m.draw();
  });
  canvas.addEventListener("pointerup", (e) => {
    const d0 = drag;
    drag = null;
    canvas.classList.remove("dragging");
    if (d0 && !d0.moved && m.onClick) m.onClick(m.toLatLon(e.offsetX, e.offsetY), e);
  });
  canvas.addEventListener("pointerleave", () => { if (m.hover) { m.hover = null; m.draw(); } });
  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    const before = toLocal(e.offsetX, e.offsetY);
    v.s = Math.min(Math.max(v.s * Math.exp(-e.deltaY * 0.0015), 0.05), 40);
    const after = toLocal(e.offsetX, e.offsetY);
    v.cx += before.x - after.x;
    v.cy += before.y - after.y;
    m.draw();
  }, { passive: false });
  m.zoom = (f) => { v.s = Math.min(Math.max(v.s * f, 0.05), 40); m.draw(); };

  const resize = () => {
    const r = canvas.getBoundingClientRect();
    if (!r.width) return;
    const first = !W;
    dpr = window.devicePixelRatio || 1;
    W = r.width;
    H = r.height;
    canvas.width = Math.round(W * dpr);
    canvas.height = Math.round(H * dpr);
    if (first) (m.hole == null ? m.showAll() : m.showHole(m.hole));
    else m.draw();
  };
  const ro = new ResizeObserver(resize);
  ro.observe(canvas);
  m.destroy = () => ro.disconnect();
  m.yards = (a, b) => Math.round(dist(xy(a), xy(b)) * YD);
  return m;
};
