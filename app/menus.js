// Menu (course and tees), Score (handicap, hole-by-hole score, past rounds) and
// Settings (GPS and remote status, My Bag, Wi-Fi, Course updates) screens, the banner that offers to
// switch course when the GPS is at another installed course, and the club
// suggestion under the Center yardage. Talks to the server's /api/courses,
// /api/course, /api/courses/hidden, /api/player, /api/round, /api/rounds and /api/bag (store.py),
// /api/remote and /api/screen (remote.py), /api/wifi (wifi.py) and /api/updates (updates.py);
// reads the map's state through window.APP (end of app.js).
(function () {
  "use strict";
  const A = window.APP, C = window.COURSE;
  if (!A) return;
  const $ = id => document.getElementById(id);
  const N = A.holes.length;
  const HERE_M = 300;          // within this of a course's box counts as "at" it
  const DETECT_EVERY_MS = 20000;
  const SAVE_DELAY_MS = 400;   // score taps are saved after this pause
  const SCORE_IDLE_MS = 15000; // Score / Past rounds untouched this long: back to the map
  const HIST_PAGE = 6;         // past rounds listed per page
  const COURSE_PAGE = 4;       // courses listed per page on the Menu
  const FIND_LEN = 20;
  const CLUBS = ["Driver", "3 wood", "5 wood", "7 wood", "2 hybrid", "3 hybrid", "4 hybrid", "5 hybrid",
                 "3 iron", "4 iron", "5 iron", "6 iron", "7 iron", "8 iron", "9 iron", "PW", "GW", "SW", "LW"];
  const CLUB_MIN_YD = 20;      // nearer the pin than this: no club suggested (putting)
  const CLUB_SLACK_YD = 3;     // a club this much short of the distance still counts as reaching
  const MAX_CUSTOM = 10;       // own clubs ("52°", "Chipper") on top of CLUBS; the grid fits 30 tiles
  const NAME_LEN = 12;

  // ---- state ---------------------------------------------------------------------
  let courses = [];            // /api/courses: [{id, name, holes, par, bbox}]
  let hidden = [];             // ids taken off the course list (store.py hidden.json)
  let coursePage = 0, courseFind = "", courseEdit = false; // Menu: page, search text, hide mode
  let current = null;          // id of the course on screen
  let player = { hcp: null, tees: {} };
  let card = null;             // this course's scorecard.json, or null
  let teeSets = A.mapTeeSets(); // [{name, frac, yards[], color?, rating?, slope?, est?}]
  let tee = 0;                 // index into teeSets
  let round = null;            // {course, tee, hcp, scores: [n or null per hole]}
  let open = null;             // "menu" | "score" | "history" | "settings" | "bag" | "speed" | "wifi" | "updates" | null
  let sel = 0;                 // hole picked on the score screen
  let history = null;          // /api/rounds: finished rounds, newest first
  let histSel = 0, histPage = 0;
  let bag = { clubs: {} };     // /api/bag: {club: carry yards}
  let remote = null;           // /api/remote: the handheld remote's link
  let upd = null;              // /api/updates: cart id, pairing, download progress, while Course updates is open
  let pairBuf = "";
  let lastDetect = 0;
  const dismissed = {};        // courses the golfer said "not now" to

  const HDR = { "Content-Type": "application/json", "X-Trolley-Client": "1" };
  function api(url, body) {
    const opt = body === undefined ? {} : { method: "POST", headers: HDR, body: JSON.stringify(body) };
    // GETs answer with the data; POSTs with {ok, msg}, where msg is the saved data or a message
    return fetch(url, opt).then(r => r.json().catch(() => ({})).then(j =>
      (r.ok ? (body === undefined ? j : j.msg) : Promise.reject(j.msg || r.status))));
  }
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);

  // ---- course data: par, stroke index, handicap ---------------------------------------
  // par and stroke index can differ by tee (scorecard.json: per tee, then for
  // the whole course, then the map)
  const fromCard = (key, i) => {
    const t = teeSets[tee];
    return (t && t[key] && t[key][i]) || (card && Array.isArray(card[key]) && card[key][i]) || null;
  };
  const par = i => fromCard("par", i) || A.holes[i].par;
  const strokeIndex = i => fromCard("hcp", i) || A.holes[i].hcp || null;
  const parTotal = () => A.holes.reduce((s, h, i) => s + (par(i) || 0), 0);
  const fmtHcp = h => (h == null ? "None" : h < 0 ? `+${(-h).toFixed(1)}` : h.toFixed(1));
  const fmtPar = d => (d === 0 ? "E" : d > 0 ? `+${d}` : `${d}`);

  // Course handicap (WHS): index x slope / 113 + (rating - par). Without a
  // slope and rating, the index itself, scaled for courses under 18 holes.
  function courseHcp() {
    const h = round ? round.hcp : player.hcp;
    if (h == null) return null;
    const t = teeSets[tee];
    if (t && t.slope && t.rating) return Math.round(h * t.slope / 113 + (t.rating - parTotal()));
    return Math.round(h * N / 18);
  }
  // Strokes received on hole i: the course handicap spread by stroke index
  // (1 = hardest). Plus handicaps give strokes back on the easiest holes.
  function strokesOn(i, ch) {
    const si = strokeIndex(i);
    if (ch == null || !si) return 0;
    if (ch >= 0) return Math.floor(ch / N) + (si <= ch % N ? 1 : 0);
    return -(Math.floor(-ch / N) + (si > N - (-ch % N) ? 1 : 0));
  }
  function totals() {
    const s = round ? round.scores : [];
    const played = s.map((v, i) => (v == null ? null : i)).filter(i => i != null);
    const gross = played.reduce((t, i) => t + s[i], 0);
    const toPar = played.reduce((t, i) => t + s[i] - (par(i) || 0), 0);
    const ch = courseHcp();
    let net = null;
    if (ch != null && played.length) {
      if (A.holes.every((h, i) => strokeIndex(i))) net = gross - played.reduce((t, i) => t + strokesOn(i, ch), 0);
      else if (played.length === N) net = gross - ch; // no stroke index: only the full round
    }
    return { played: played.length, gross, toPar, net, ch };
  }

  // ---- tees ------------------------------------------------------------------------
  function teeSetsFor(c) {
    if (!c || !Array.isArray(c.tees) || !c.tees.length) return A.mapTeeSets();
    const holes = a => (Array.isArray(a) && a.length === N ? a : null);
    const sets = c.tees.map((t, k, all) => ({
      name: String(t.name), color: t.color, rating: t.rating, slope: t.slope,
      yards: holes(t.yards), par: holes(t.par), hcp: holes(t.hcp),
      frac: all.length === 1 ? 0 : k / (all.length - 1),
    }));
    // which mapped tee box to measure from: by length when every set has yards
    // (two sets of the same length share a box), else by order back to front
    const len = sets.map(teeTotal);
    if (len.every(Boolean) && Math.max(...len) > Math.min(...len)) {
      const hi = Math.max(...len), lo = Math.min(...len);
      sets.forEach((s, k) => { s.frac = (hi - len[k]) / (hi - lo); });
    }
    return sets;
  }
  function applyTee() { A.setTees(teeSets[tee]); }
  function chooseTee(k) {
    tee = k;
    applyTee();
    const name = teeSets[k].name;
    api("/api/player", { tees: { [current]: name } }).then(p => { player = p; }).catch(() => {});
    if (round) { round.tee = name; saveRound(); }
    draw();
  }
  // the 2D map: aerial photo, or drawn shapes (easier to read in bright sun)
  const mapStyle = () => (A.hasPhoto && player.map !== "drawn" ? "photo" : "drawn");
  function chooseMap(s) {
    const was = player.map;
    const use = m => { player.map = m; A.setMapStyle(mapStyle()); draw(); };
    use(s);
    api("/api/player", { map: s }).then(p => { player = p; }, () => { use(was); toast("Couldn't save the map choice."); });
  }
  // the cart's top speeds, mph (server/store.py checks the same limits)
  const SPEEDS = { hand: ["Joystick", 0.5, 4], self: ["Self-driving", 0.5, 3] };
  const speed = k => (player.speeds || {})[k] ?? 1.5;
  let speedSave = Promise.resolve(), speedTap = 0;
  function stepSpeed(k, by) {
    const [, lo, hi] = SPEEDS[k], v = Math.min(hi, Math.max(lo, speed(k) + by)), tap = ++speedTap;
    player.speeds = { ...player.speeds, [k]: v };
    draw();
    // one after the other, so the last tap is the one that's kept; then show what was saved
    speedSave = speedSave.then(() => api("/api/player", { speeds: { [k]: v } }))
      .catch(() => { toast("Couldn't save the speed."); return api("/api/player"); })
      .then(p => { if (tap === speedTap) { player.speeds = p.speeds; if (open === "speed") draw(); } }, () => {});
  }
  const teeTotal = t => (t.yards ? t.yards.reduce((s, y) => s + y, 0) : null);

  // ---- round -----------------------------------------------------------------------
  let saveTimer = null;
  // the course name and pars travel with the round, for the history
  const stamped = r => ({ ...r, name: C.name, par: A.holes.map((h, i) => par(i) || null) });
  function saveRound() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => api("/api/round", stamped(round)).catch(e => toast(`Score not saved: ${e}`)), SAVE_DELAY_MS);
  }
  function setScore(i, v) {
    if (!round) round = { course: current, tee: teeSets[tee].name, hcp: player.hcp, scores: Array(N).fill(null) };
    round.scores[i] = v == null ? null : Math.max(1, Math.min(30, v));
    saveRound();
    badge();
    draw();
  }
  function finishRound(save) {
    clearTimeout(saveTimer);
    const had = round;
    round = null;
    badge();
    if (!had) return Promise.resolve();
    // a pending save may not have gone out yet: send the last state, then finish
    history = null; // fetched again when next shown
    return api("/api/round", stamped(had)).catch(() => {})
      .then(() => api("/api/round/finish", { save }))
      .then(msg => toast(msg), e => toast(`Not saved: ${e}`));
  }

  // ---- course switching and detection -------------------------------------------------
  function distTo(c, lat, lon) {
    const [s, w, n, e] = c.bbox;
    const kx = 111320 * Math.cos(lat * Math.PI / 180), ky = 110540;
    return Math.hypot(Math.max(w - lon, 0, lon - e) * kx, Math.max(s - lat, 0, lat - n) * ky);
  }
  const distYd = (a, b) => Math.hypot((a.lon - b.lon) * 111320 * Math.cos(a.lat * Math.PI / 180),
                                      (a.lat - b.lat) * 110540) * A.YD;
  // the course whose holes are nearest (within HERE_M); courses side by side
  // (Fairchild Wheeler Red and Black) overlap, and a tie keeps the current one
  function courseAt(lat, lon) {
    let best = null, bd = HERE_M;
    for (const c of courses) {
      if (hidden.includes(c.id)) continue;
      const d = distTo(c, lat, lon);
      if (d < bd || (d === bd && c.id === current)) { best = c; bd = d; }
    }
    return best;
  }
  A.hooks.fix = f => {
    if (!courses.length || Date.now() - lastDetect < DETECT_EVERY_MS) return;
    lastDetect = Date.now();
    const at = courseAt(f.lat, f.lon);
    banner(at && at.id !== current && !dismissed[at.id] ? at : null);
  };
  let bannerFor = null;
  function banner(c) {
    bannerFor = c;
    $("coursebanner").hidden = !c;
    if (c) $("coursebannertext").innerHTML = `GPS says you're at<b>${esc(c.name)}</b>`;
    updBanner();
  }

  // The cart checks for course updates by itself (updates.py). If the course on screen
  // was updated it's never swapped on its own: this offers the restart. "Not now" holds
  // until another update arrives. The course banner goes first: one banner at a time.
  let updReady = false, updSeen = null, updDismissed = null;
  function updBanner() {
    $("updbanner").hidden = !(updReady && updDismissed !== updSeen && $("coursebanner").hidden && !open);
  }
  function watchUpdates() {
    if (!location.protocol.startsWith("http") || open === "updates") return;
    api("/api/updates").then(r => {
      updReady = !!r.restart;
      if (updReady && r.t && (r.installed || []).length) updSeen = r.t;
      listInstalled(r);
      updBanner();
    }, () => {});
  }
  // new courses join the Menu's list, however they came (the button, or a check the
  // cart made by itself): each install has its own time
  let listAt = null;
  function listInstalled(r) {
    if (r.state !== "done" || !(r.installed || []).length || r.t === listAt) return;
    listAt = r.t;
    api("/api/courses").then(cs => { courses = cs.courses; hidden = cs.hidden || []; }, () => {});
  }
  function restartForUpdate() {
    modal(`<h2>Restarting…</h2><p>One moment.</p>`, true);
    return api("/api/updates/restart", {}).then(() => {
      // like a course switch: reload once the server is back with the new copy
      const t0 = Date.now();
      const poll = () => api("/api/updates")
        .then(r => (!r.restart || Date.now() - t0 > 30000 ? location.reload() : setTimeout(poll, 800)))
        .catch(() => setTimeout(poll, 800));
      setTimeout(poll, 1200);
    }, e => { closeModal(); toast(String(e)); });
  }

  function askSwitch(c) {
    const scored = round && round.scores.some(s => s != null);
    modal(`<h2>Switch to ${esc(c.name)}?</h2>
      <p>The screen reloads with the new course.${scored ? ` Your round at ${esc(C.name)} is saved and ended.` : ""}</p>
      <div class="mrow"><button class="tbtn" data-act="close">Cancel</button>
      <button class="tbtn go" data-act="switch" data-arg="${esc(c.id)}">Switch</button></div>`);
  }
  function switchCourse(id) {
    const c = courses.find(x => x.id === id);
    modal(`<h2>Loading ${esc(c ? c.name : id)}…</h2><p>One moment.</p>`, true);
    const go = round && round.scores.some(s => s != null) ? finishRound(true) : finishRound(false);
    go.then(() => api("/api/course", { id }))
      .then(() => {
        // the server restarts on the new course; reload once it answers for it
        const t0 = Date.now();
        const poll = () => api("/api/courses")
          .then(r => (r.current === id || Date.now() - t0 > 30000 ? location.reload() : setTimeout(poll, 800)))
          .catch(() => setTimeout(poll, 800));
        setTimeout(poll, 1200);
      })
      .catch(e => modal(`<h2>Couldn't switch</h2><p>${esc(e)}</p>
        <div class="mrow"><button class="tbtn" data-act="close">OK</button></div>`));
  }

  // ---- sheets (full-screen panels) ---------------------------------------------------
  function show(which) {
    if (which === "score" && open !== "history") sel = holeNow();
    if (which === "menu" && open !== "menu") { coursePage = 0; courseFind = ""; courseEdit = false; }
    if (which === "history" && !history) {
      histSel = histPage = 0;
      api("/api/rounds").then(r => { history = r; draw(); }, e => toast(`Couldn't load rounds: ${e}`));
    }
    open = which;
    $("sheet").hidden = !which;
    updBanner();
    draw();
    armIdle();
  }
  // Scores go in between shots, then the player wants the map and yardages back
  // without hunting for the close button. A question on screen (End round?) waits.
  let idleTimer = null;
  function armIdle() {
    clearTimeout(idleTimer);
    if (open !== "score" && open !== "history") return;
    idleTimer = setTimeout(() => ($("modal").hidden ? show(null) : armIdle()), SCORE_IDLE_MS);
  }
  document.addEventListener("pointerdown", armIdle, true);  // any touch counts as activity
  function draw() {
    if (!open) return;
    $("sheettitle").textContent = { menu: "Menu", score: "Score", history: "Past rounds", settings: "Settings", bag: "My Bag", speed: "Top speed",
      wifi: "Wi-Fi", updates: "Course updates" }[open];
    const stop = A.trolley() ? `<button class="tbtn stop" data-act="stop">STOP</button>` : "";
    const back = (to, label) => `<button class="chipbtn" data-act="${to}">‹ <b>${label}</b></button>`;
    const [tools, body] = {
      menu: () => [menuTools(), menuHtml()],
      score: () => [scoreTools(), scoreHtml()],
      history: () => [back("btnscore", "Score"), historyHtml()],
      settings: () => [CREDITS, settingsHtml()],
      bag: () => [`<span class="chipinfo">Tap a club to set its carry</span>` + back("btnsettings", "Settings"), bagHtml()],
      wifi: () => [wifiTools(), wifiHtml()],
      speed: () => [back("btnsettings", "Settings"), speedHtml()],
      updates: () => [back("btnsettings", "Settings"), updatesHtml()],
    }[open]();
    $("sheettools").innerHTML = tools + stop;
    $("sheetbody").innerHTML = body;
  }

  // The hole to score when the Score screen opens: the one the GPS puts the
  // cart on (else the one on screen). At a tee with that hole and the one
  // before both blank, it's the hole just finished that wants its score.
  function holeNow() {
    const g = A.gpsHole();
    const i = g == null ? A.hole() : g;
    const s = round ? round.scores : [];
    if (g != null && i > 0 && A.atTee(i) && s[i] == null && s[i - 1] == null) return i - 1;
    return i;
  }

  function menuTools() {
    const find = courseFind
      ? `<button class="chipbtn" data-act="find">Search <b>${esc(courseFind)}</b></button>
         <button class="chipbtn" data-act="findclear">✕</button>`
      : `<button class="chipbtn" data-act="find">Search</button>`;
    return find + `<button class="chipbtn${courseEdit ? " finish" : ""}" data-act="courseedit">${courseEdit ? "Done" : "Hide courses"}</button>`;
  }

  // The course on screen first, then nearest first (by name without a fix).
  // Hidden courses only show while hiding/showing them.
  function courseRows(f, fresh, find) {
    const q = find.toLowerCase();
    const d = c => (fresh ? distTo(c, f.lat, f.lon) : 0);
    return courses
      .filter(c => (courseEdit || c.id === current || !hidden.includes(c.id)) && (!q || c.name.toLowerCase().includes(q)))
      .sort((a, b) => (b.id === current) - (a.id === current) || d(a) - d(b) || a.name.localeCompare(b.name));
  }

  function menuHtml() {
    const f = A.fix();
    const fresh = f && Date.now() - f.t < A.STALE_MS;
    const rows = courseRows(f, fresh, courseFind);
    const pages = Math.max(1, Math.ceil(rows.length / COURSE_PAGE));
    coursePage = Math.min(coursePage, pages - 1);
    const list = rows.slice(coursePage * COURSE_PAGE, (coursePage + 1) * COURSE_PAGE).map(c => {
      let where = "";
      if (fresh) {
        const d = distTo(c, f.lat, f.lon);
        where = d < HERE_M ? "You're here" : `${(d / 1609.34).toFixed(d < 16093 ? 1 : 0)} mi away`;
      }
      const off = hidden.includes(c.id);
      return `<button class="item${c.id === current ? " on" : ""}${off ? " off" : ""}" data-act="course" data-arg="${esc(c.id)}">
        <span class="itemname">${esc(c.name)}</span>
        <span class="itemsub">${c.holes} holes · par ${c.par || "?"}${where ? ` · ${where}` : ""}</span>
        ${c.id === current ? `<span class="tag">Playing</span>` : off ? `<span class="tag">Hidden</span>` : ""}</button>`;
    }).join("") || `<p class="note">${courses.length ? `No course matches “${esc(courseFind)}”.` : "Course list unavailable."}</p>`;
    const pager = pages > 1 ? `<div class="mrow">
        <button class="tbtn" data-act="coursepage" data-arg="${coursePage - 1}"${coursePage ? "" : " disabled"}>‹ Back</button>
        <span class="pageno">${coursePage + 1} / ${pages}</span>
        <button class="tbtn" data-act="coursepage" data-arg="${coursePage + 1}"${coursePage < pages - 1 ? "" : " disabled"}>More ›</button></div>` : "";
    const left = `<div class="col"><div class="eyebrow">COURSE${rows.length > COURSE_PAGE ? ` · ${rows.length}` : ""}</div>
      <div class="list">${list}</div>${pager}</div>`;
    if (courseEdit) {
      const n = hidden.filter(id => courses.some(c => c.id === id)).length;
      return `<div class="cols">${left}
        <div class="col"><div class="eyebrow">HIDE COURSES</div>
          <p class="note">Tap a course to take it off the list, or tap a hidden one to bring it back.
          ${n ? `${n} hidden.` : "None hidden."} The GPS won't offer a hidden course either.</p>
          <p class="note">Hiding keeps the course on the cart. To remove it for good, delete it on the PC and update the cart by USB (see BUILDING.md).</p>
        </div></div>`;
    }
    const tees = teeSets.map((t, k) => {
      const yds = teeTotal(t);
      const sub = [yds ? `${yds.toLocaleString("en-US")} yds` : null,
                   t.rating && t.slope ? `${t.rating} / ${t.slope}` : null].filter(Boolean).join(" · ");
      return `<button class="item${k === tee ? " on" : ""}" data-act="tee" data-arg="${k}">
        <span class="itemname">${t.color ? `<i class="teedot" style="background:${esc(t.color)}"></i>` : ""}${esc(t.name)}</span>
        <span class="itemsub">${sub}</span></button>`;
    }).join("");
    const est = teeSets[0] && teeSets[0].est;
    return `<div class="cols">${left}
      <div class="col"><div class="eyebrow teehead">TEES<span class="credits">Map © OpenStreetMap contributors · USDA NAIP · USGS</span></div><div class="list">${tees}</div>
        ${est ? `<p class="note">Tees and yards are estimated from the map. Add this course's scorecard for exact yards, slope and rating.</p>` : ""}
      </div></div>`;
  }

  function askHide(c) {
    if (c.id === current) return toast("The course you're playing can't be hidden.");
    const off = hidden.includes(c.id);
    modal(off
      ? `<h2>Show ${esc(c.name)} again?</h2><p>It goes back on the course list.</p>
        <div class="mrow"><button class="tbtn" data-act="close">Cancel</button>
        <button class="tbtn go" data-act="unhide" data-arg="${esc(c.id)}">Show it</button></div>`
      : `<h2>Hide ${esc(c.name)}?</h2><p>It comes off the course list and the GPS won't offer it. Its files stay on the cart, so you can bring it back from Hide courses.</p>
        <div class="mrow"><button class="tbtn" data-act="close">Cancel</button>
        <button class="tbtn danger" data-act="hide" data-arg="${esc(c.id)}">Hide it</button></div>`);
  }
  function saveHidden(list) {
    api("/api/courses/hidden", { courses: list })
      .then(h => { hidden = h.courses; closeModal(); draw(); }, e => toast(String(e)));
  }

  function scoreTools() {
    return `<button class="chipbtn" data-act="hcp">HCP <b>${fmtHcp(round ? round.hcp : player.hcp)}</b></button>
      <span class="chipinfo">${esc(teeSets[tee].name)} tees</span>
      <button class="chipbtn" data-act="history">Past rounds</button>
      <button class="chipbtn finish" data-act="finish"${round ? "" : " disabled"}>Finish round</button>`;
  }

  // Card across the full width, totals under it, and the hole picker and
  // score stepper in one bar along the bottom.
  function scoreHtml() {
    const s = round ? round.scores : Array(N).fill(null);
    const ch = courseHcp();
    const p = par(sel), v = s[sel], si = strokeIndex(sel), got = strokesOn(sel, ch);
    const dots = got > 0 ? `<span class="dots">${"●".repeat(got)}</span>` : got < 0 ? `<span class="dots">+${-got}</span>` : "";
    const grid = cardGrid(s, A.holes.map((h, i) => par(i)), A.holes.map(h => h.no), sel);
    const t = totals();
    const sum = `<div class="totals">
      <div><span>Gross</span><b>${t.played ? t.gross : "–"}</b></div>
      <div><span>To par</span><b>${t.played ? fmtPar(t.toPar) : "–"}</b></div>
      <div><span>Net${ch != null ? ` (CH ${ch})` : ""}</span><b>${t.net ?? "–"}</b></div>
      <div><span>Thru</span><b>${t.played}</b></div></div>`;
    const bar = `<div class="scorebar">
      <button class="nav small" data-act="sel" data-arg="${sel - 1}">‹</button>
      <div class="barhole"><div class="eyebrow">HOLE</div><div class="bigno">${A.holes[sel].no}</div></div>
      <button class="nav small" data-act="sel" data-arg="${sel + 1}">›</button>
      <div class="holeinfo">Par ${p ?? "?"}${si ? `<br>SI ${si}` : ""} ${dots}</div>
      <div class="stepper">
        <button class="step" data-act="minus">−</button>
        <div class="stepval ${cls(v, p)}">${v ?? "–"}</div>
        <button class="step" data-act="plus">+</button>
      </div></div>`;
    return `<div class="scorewrap"><div class="card18">${grid}</div>${sum}${bar}</div>`;
  }
  // the card: rows of up to 9 holes, each with its subtotal. With sel, the
  // cells are buttons that pick the hole; without, it's for looking only.
  function cardGrid(s, pars, nos, sel) {
    const n = s.length, tag = sel == null ? "div" : "button";
    let grid = "";
    for (let a = 0; a < n; a += 9) {
      const idx = [...Array(Math.min(9, n - a)).keys()].map(k => a + k);
      const sub = idx.reduce((t, i) => t + (s[i] || 0), 0), subPar = idx.reduce((t, i) => t + (pars[i] || 0), 0);
      const label = n <= 9 ? "Tot" : a === 0 ? "Out" : "In";
      grid += `<div class="cardrow">${idx.map(i => `<${tag} class="cell${i === sel ? " sel" : ""}"${sel == null ? "" : ` data-act="sel" data-arg="${i}"`}>
          <span class="ch">${nos[i] ?? i + 1}</span><span class="cp">${pars[i] ?? ""}</span>
          <span class="cs ${cls(s[i], pars[i])}">${s[i] ?? ""}</span></${tag}>`).join("")}
        <div class="cell sum"><span class="ch">${label}</span><span class="cp">${subPar || ""}</span><span class="cs">${sub || ""}</span></div></div>`;
    }
    return grid;
  }

  // ---- past rounds -----------------------------------------------------------------
  const roundName = r => r.name || (courses.find(c => c.id === r.course) || {}).name || r.course;
  // pars saved with the round; older rounds from this course use today's card
  const roundPars = r => (Array.isArray(r.par) ? r.par
    : r.course === current && r.scores.length === N ? A.holes.map((h, i) => par(i)) : r.scores.map(() => null));
  function roundSum(r) {
    const pars = roundPars(r);
    const played = r.scores.map((v, i) => i).filter(i => r.scores[i] != null);
    const gross = played.reduce((t, i) => t + r.scores[i], 0);
    const toPar = played.every(i => pars[i]) ? played.reduce((t, i) => t + r.scores[i] - pars[i], 0) : null;
    return { played: played.length, gross, toPar };
  }
  const BIN = `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/></svg>`;
  const fmtDate = iso => {
    const d = new Date(iso);
    return isNaN(d) ? "" : d.toLocaleDateString("en-US", { month: "short", day: "numeric", year: "numeric" });
  };
  function historyHtml() {
    if (!history) return `<p class="note">Loading…</p>`;
    if (!history.length) return `<p class="note">No finished rounds yet. Finish a round on the Score screen and it's kept here.</p>`;
    const pages = Math.ceil(history.length / HIST_PAGE);
    const items = history.slice(histPage * HIST_PAGE, (histPage + 1) * HIST_PAGE).map((r, k) => {
      const i = histPage * HIST_PAGE + k, t = roundSum(r), n = r.scores.length;
      // the bin is its own target inside the card (onRelease takes the innermost data-act)
      return `<button class="item histitem${i === histSel ? " on" : ""}" data-act="hist" data-arg="${i}">
        <span class="histtext"><span class="itemname"><span class="grow">${esc(roundName(r))}</span><span class="itemscore">${t.gross}</span></span>
        <span class="itemsub">${fmtDate(r.started)} · ${t.played === n ? `${n} holes` : `${t.played} of ${n}`}${t.toPar != null ? ` · ${fmtPar(t.toPar)}` : ""}</span></span>
        <span class="itemdel" data-act="histdel" data-arg="${i}" aria-label="Delete round">${BIN}</span></button>`;
    }).join("");
    const r = history[histSel], t = roundSum(r), pars = roundPars(r);
    const nos = r.course === current ? A.holes.map(h => h.no) : [];
    const kv = (k, v) => `<div><span>${k}</span><b>${v}</b></div>`;
    return `<div class="cols">
      <div class="col histlist"><div class="list">${items}</div>
        <div class="mrow"><button class="tbtn" data-act="histpage" data-arg="${histPage - 1}"${histPage ? "" : " disabled"}>‹ Newer</button>
          <span class="pageno">${histPage + 1} / ${pages}</span>
          <button class="tbtn" data-act="histpage" data-arg="${histPage + 1}"${histPage < pages - 1 ? "" : " disabled"}>Older ›</button></div></div>
      <div class="col"><div class="histhead"><b>${esc(roundName(r))}</b>
          <span>${fmtDate(r.started)}${r.tee ? ` · ${esc(r.tee)} tees` : ""}${r.hcp != null ? ` · HCP ${fmtHcp(r.hcp)}` : ""}</span></div>
        ${cardGrid(r.scores, pars, nos, null)}
        <div class="totals">${kv("Gross", t.played ? t.gross : "–")}${kv("To par", t.toPar != null && t.played ? fmtPar(t.toPar) : "–")}${kv("Holes", t.played)}</div>
      </div></div>`;
  }

  function cls(v, p) {
    if (v == null || !p) return "";
    const d = v - p;
    return d <= -2 ? "eagle" : d === -1 ? "birdie" : d === 0 ? "par" : d === 1 ? "bogey" : "double";
  }

  const CREDITS = `<span class="credits">Map data © OpenStreetMap contributors<br>Imagery: USDA NAIP · Terrain: USGS</span>`;

  function settingsHtml() {
    const rx = A.rx(), f = A.fix(), now = Date.now();
    const fresh = f && now - f.t < A.STALE_MS;
    let state, dot;
    if (!rx) [state, dot] = ["Waiting for the map server", "bad"];
    else if (rx.sim) [state, dot] = ["Simulated GPS", "ok"];
    else if (!rx.gpsd) [state, dot] = ["GPS service not running", "bad"];
    else if (!rx.device) [state, dot] = ["No GPS receiver plugged in", "bad"];
    else if (fresh && rx.mode >= 3) [state, dot] = ["3D fix", "ok"];
    else if (fresh) [state, dot] = ["2D fix (weak)", "weak"];
    else [state, dot] = ["Searching for satellites", "weak"];
    const acc = fresh && f.acc ? `±${Math.round(f.acc * A.YD)} yd` : "–";
    const age = f ? `${Math.round((now - f.t) / 1000)} s ago` : "Never";
    const pos = fresh ? `${f.lat.toFixed(5)}, ${f.lon.toFixed(5)}` : "–";
    const sats = rx && !rx.sim && rx.seen != null ? `${rx.used ?? 0} used of ${rx.seen} seen` : "–";
    const row = (k, v) => `<div class="kv"><span>${k}</span><b>${v}</b></div>`;
    const R = remote || { state: "off" };
    const [rstate, rdot] = {
      off: ["Not paired", "off"], nobridge: ["Radio bridge not connected", "bad"], waiting: ["Waiting for the remote", "weak"],
      linked: [R.mock ? "Mock (testing)" : "Connected", "ok"], lost: ["No contact", "bad"],
    }[R.state] || ["Unknown", "off"];
    const rf = R.fix;
    const rgps = !rf ? "No fix" : `${rf.q === 2 ? "DGPS" : "Fix"}${rf.sats != null ? `, ${rf.sats} sats` : ""}${rf.acc != null ? `, ±${Math.round(rf.acc * A.YD)} yd` : ""}`;
    const rgap = rf && fresh ? `${Math.round(distYd(f, rf))} yd` : "–";
    const rseen = R.seen ? `${Math.max(0, Math.round(R.t - R.seen))} s ago` : "Never";
    const remoteCard = R.state === "off"
      ? `${row("Link", rstate)}<p class="note">Make the pairing key with pi/pair-remote.sh (see remote/README.md).</p>`
      : R.state === "nobridge"
      ? `${row("Link", rstate)}<p class="note">The remote talks to the cart through a small ESP32 wired to the Pi's pins 27/28; check its wires and power (see bridge/README.md).</p>`
      : `${row("Link", rstate)}${row("Last seen", rseen)}${row("Remote GPS", rgps)}${row("From cart", rgap)}${row("Battery", R.bat != null ? `${R.bat}%` : "–")}`;
    const T = A.trolley();
    const tlost = T && (T.lost || T.state === "none");
    const trolley = T ? `<div class="card"><div class="cardhead"><i class="sdot ${tlost ? "bad" : "ok"}"></i>${T.hand ? "Motors" : "Trolley"}</div>
      ${row("Link", tlost ? "No contact" : T.mock ? "Mock (testing)" : "Connected")}
      ${tlost ? "" : row("Doing", esc(T.msg)) + (T.battery != null ? row("Battery", `${T.battery}%${T.volts != null ? ` · ${T.volts.toFixed(1)} V` : ""}`) : "")}</div>` : "";
    return `<div class="cols">
      <div class="col"><div class="card"><div class="cardhead"><i class="sdot ${dot}"></i>GPS</div>
        ${row("Status", state)}${row("Satellites", sats)}${row("Accuracy", acc)}${row("Last fix", age)}${row("Position", pos)}</div>
        <div class="card"><div class="cardhead">Map</div>
          <div class="mrow">${[["photo", "Satellite"], ["drawn", "Drawn"]].map(([s, name]) =>
            `<button class="tbtn${mapStyle() === s ? " on" : ""}" data-act="mapstyle" data-arg="${s}"${s === "photo" && !A.hasPhoto ? " disabled" : ""}>${name}</button>`).join("")}</div>
        </div>
        ${T ? `<div class="mrow"><button class="tbtn" data-act="btnspeed">Cart speed: ${speed("hand").toFixed(1)} mph</button></div>` : ""}</div>
      <div class="col"><div class="card"><div class="cardhead"><i class="sdot ${rdot}"></i>Remote control</div>
        ${remoteCard}</div>
        ${trolley}
        <div class="mrow"><button class="tbtn" data-act="btnbag">My Bag</button>
          <button class="tbtn" data-act="btnwifi">Wi-Fi</button>
          <button class="tbtn" data-act="btnupdates">Updates</button>
          <button class="tbtn" data-act="touch">Touch</button></div>
      </div></div>`;
  }

  function speedHtml() {
    const T = A.trolley(), hand = T && T.hand;
    const card = (k, note) => {
      const [name, lo, hi] = SPEEDS[k], v = speed(k);
      return `<div class="col"><div class="card"><div class="cardhead">${name}</div>
        <div class="speed"><button class="step" data-act="slower" data-arg="${k}"${v <= lo ? " disabled" : ""}>−</button>
          <div><b>${v.toFixed(1)}</b><span>mph</span></div>
          <button class="step" data-act="faster" data-arg="${k}"${v >= hi ? " disabled" : ""}>+</button></div>
        <p class="note">${note}</p></div></div>`;
    };
    return `<div class="cols">
      ${card("hand", `With the stick pushed all the way. Half of this in reverse. From ${SPEEDS.hand[1]} to ${SPEEDS.hand[2]} mph.`)}
      ${card("self", `${hand && !T.self ? "Saved for later: the cart can't drive itself yet."
        : hand ? "When the cart drives itself to a spot: 1 mph at most while it's being tested."
        : "When the cart drives itself to a spot."} From ${SPEEDS.self[1]} to ${SPEEDS.self[2]} mph.`)}
      </div>`;
  }

  // ---- course updates: the cart's id, pairing with the Kwiver site, downloads ---------------
  // The course on screen is never swapped on its own: after it's updated the
  // player is offered a restart (CLAUDE.md: never switch without asking).
  function updatesHtml() {
    const row = (k, v) => `<div class="kv"><span>${k}</span><b>${v}</b></div>`;
    if (!upd) return `<p class="note">Loading…</p>`;
    const busy = ["checking", "downloading", "installing"].includes(upd.state);
    const pct = upd.size ? Math.min(100, Math.round(100 * upd.got / upd.size)) : 0;
    const mb = n => (n / 1e6).toFixed(1);
    const progress = upd.state === "downloading"
      ? `<div class="bar"><i style="width:${pct}%"></i></div><p class="note">${mb(upd.got)} of ${mb(upd.size)} MB</p>` : "";
    const msg = upd.msg ? `<p class="updmsg ${upd.state === "error" ? "bad" : ""}">${esc(upd.msg)}</p>` : "";
    const list = (upd.downloads || []).map(d => row(esc(d.name), esc((d.version || "").replace("T", " ").slice(0, 16)))).join("")
      || `<p class="note">None yet.</p>`;
    const restart = upd.restart
      ? `<p class="updmsg">The course you're playing was updated. Restart to load it.</p>` : "";
    return `<div class="cols">
      <div class="col"><div class="card"><div class="cardhead"><i class="sdot ${upd.paired ? "ok" : "weak"}"></i>This cart</div>
        ${row("Cart ID", `<span class="cartid">${esc(upd.cart)}</span>`)}
        ${row("Kwiver account", upd.paired ? esc(upd.owner || "Paired") : "Not paired")}
        ${row("Wi-Fi", !wifi ? "–" : wifi.connected ? `${esc(wifi.connected)}${wifi.internet ? "" : " (no internet)"}` : "Not connected")}
        ${upd.server ? "" : `<p class="note">No update server set up (--updates-url).</p>`}
        <p class="note">To get courses, the Kwiver team gives you a 6-digit pairing code for this cart.
          The cart needs Wi-Fi or a phone hotspot to check.</p></div>
        <div class="card"><div class="cardhead">Downloaded courses</div>${list}</div>
      </div>
      <div class="col"><div class="card"><div class="cardhead">Updates</div>
        ${msg || `<p class="note">Courses assigned to this cart download here; the ones you have stay.</p>`}${progress}${restart}</div>
        <div class="mrow"><button class="tbtn" data-act="btnwifi">Wi-Fi</button>
          <button class="tbtn" data-act="pair"${busy || !upd.server ? " disabled" : ""}>${upd.paired ? "Pair again" : "Pair"}</button>
          ${upd.restart ? `<button class="tbtn go" data-act="upd-restart">Restart now</button>` : ""}
          <button class="tbtn go" data-act="upd-check"${busy || !upd.paired ? " disabled" : ""}>${busy ? "Checking…" : "Check for updates"}</button></div>
      </div></div>`;
  }
  function pollUpdates() {
    api("/api/updates").then(r => {
      listInstalled(r);
      upd = r;
    }, () => {});
  }
  function pairPad() {
    const keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "⌫"];
    modal(`<h2>Pairing code</h2>
      <div class="padval">${pairBuf.padEnd(6, "·")}</div>
      <div class="pad">${keys.map(k => `<button class="tbtn" data-act="pkey" data-arg="${k}">${k}</button>`).join("")}</div>
      <div class="mrow"><button class="tbtn" data-act="close">Cancel</button>
        <button class="tbtn go" data-act="pair-go"${pairBuf.length === 6 ? "" : " disabled"}>Pair</button></div>`, true);
  }
  function pairGo() {
    modal(`<h2>Pairing…</h2><p>Asking the Kwiver site.</p>`, true);
    api("/api/updates/pair", { code: pairBuf })
      .then(r => { upd = { ...upd, ...r }; closeModal(); toast(`Paired with ${r.owner || "Kwiver"}.`); draw(); },
        e => modal(`<h2>Not paired</h2><p>${esc(e)}</p>
          <div class="mrow"><button class="tbtn" data-act="close">OK</button></div>`));
  }

  // ---- Wi-Fi: the networks in range, join one, forget one -----------------------------------
  // The server can't touch NetworkManager (sandboxed); pi/wifi_helper.py does, as root,
  // and the server relays (/api/wifi). Joining takes a few seconds, so the screen polls.
  const WIFI_PAGE = 4;
  let wifi = null, wifiPage = 0, wifiSel = null, wifiBusyWas = false;
  let pwBuf = "", pwShift = false, pwSym = false, pwShow = true;
  const bars = s => `<span class="bars">${[25, 50, 75].map((t, i) => `<i class="b${i}${s >= t - 10 ? " on" : ""}"></i>`).join("")}</span>`;
  function wifiTools() {
    const busy = wifi && wifi.busy;
    return `<button class="chipbtn" data-act="wifiscan"${busy ? " disabled" : ""}>${busy && wifi.cmd === "scan" ? "Scanning…" : "Scan"}</button>`
      + `<button class="chipbtn" data-act="btnsettings">‹ <b>Settings</b></button>`;
  }
  function wifiHtml() {
    const row = (k, v) => `<div class="kv"><span>${k}</span><b>${v}</b></div>`;
    if (!wifi) return `<p class="note">Loading…</p>`;
    const W = wifi;
    const doing = W.busy ? { scan: "Looking for networks…", connect: "Joining…", forget: "Forgetting…" }[W.cmd] || "Working…" : "";
    const dot = W.connected ? (W.internet ? "ok" : "weak") : "bad";
    const msg = doing ? `<p class="updmsg">${doing}</p>`
      : W.msg ? `<p class="updmsg${W.ok === false ? " bad" : ""}">${esc(W.msg)}</p>` : "";
    const nets = W.networks || [];
    const pages = Math.max(1, Math.ceil(nets.length / WIFI_PAGE));
    wifiPage = Math.min(wifiPage, pages - 1);
    const list = nets.slice(wifiPage * WIFI_PAGE, (wifiPage + 1) * WIFI_PAGE).map(n =>
      `<button class="item wifinet${n.active ? " on" : ""}" data-act="wifinet" data-arg="${esc(n.ssid)}"${W.busy ? " disabled" : ""}>
        ${bars(n.signal)}<span class="itemname">${esc(n.ssid)}</span>
        <span class="itemsub">${n.secure ? "🔒 Password" : "Open"}${n.saved && !n.active ? " · Saved" : ""}</span>
        ${n.active ? `<span class="tag">Connected</span>` : ""}</button>`).join("")
      || `<p class="note">${W.busy ? "Looking…" : W.helper ? "No networks found. Tap Scan." : "Tap Scan to look for networks."}</p>`;
    const pager = pages > 1 ? `<div class="mrow">
        <button class="tbtn" data-act="wifipage" data-arg="${wifiPage - 1}"${wifiPage ? "" : " disabled"}>‹ Back</button>
        <span class="pageno">${wifiPage + 1} / ${pages}</span>
        <button class="tbtn" data-act="wifipage" data-arg="${wifiPage + 1}"${wifiPage < pages - 1 ? "" : " disabled"}>More ›</button></div>` : "";
    return `<div class="cols">
      <div class="col wifistat"><div class="card"><div class="cardhead"><i class="sdot ${dot}"></i>Wi-Fi</div>
        ${row("Network", W.connected ? esc(W.connected) : "Not connected")}
        ${row("Internet", W.connected ? (W.internet ? "Yes" : "No") : "–")}
        ${msg}</div>
        <p class="note">Join your home Wi-Fi or your phone's hotspot so the cart can download its courses
          (Settings › Course updates). Saved networks join again by themselves.</p></div>
      <div class="col wifilist">${list}${pager}</div></div>`;
  }
  function pollWifi() {
    api("/api/wifi").then(r => {
      // a join that just finished and failed: say so where the player is looking
      if (wifiBusyWas && !r.busy && r.cmd === "connect" && r.ok === false) toast(r.msg);
      else if (wifiBusyWas && !r.busy && r.cmd === "connect" && r.ok) toast(r.msg);
      wifiBusyWas = r.busy;
      wifi = r;
    }, () => {});
  }
  function wifiSend(body) {
    closeModal();
    return api("/api/wifi", body).then(r => { wifi = r; wifiBusyWas = r.busy; draw(); }, e => toast(String(e)));
  }
  function wifiNet(ssid) {
    const n = (wifi.networks || []).find(x => x.ssid === ssid);
    if (!n) return;
    wifiSel = ssid;
    if (n.secure && !n.saved) { pwBuf = ""; pwShift = pwSym = false; return pwKeyboard(); }
    const forget = n.saved ? `<button class="tbtn" data-act="wififorget">Forget</button>` : "";
    modal(`<h2>${esc(ssid)}</h2><p>${n.active ? "The cart is on this network." : n.saved ? "Saved on this cart." : "An open network: no password."}</p>
      <div class="mrow">${forget}<button class="tbtn" data-act="close">${n.active ? "Close" : "Cancel"}</button>
        ${n.active ? "" : `<button class="tbtn go" data-act="wifijoin">Join</button>`}
        ${n.saved && !n.active ? `<button class="tbtn" data-act="wifinewpw">New password</button>` : ""}</div>`);
  }
  // a full keyboard: passwords mix cases, digits and symbols. Shift is for one letter.
  function pwKeyboard() {
    const rows = pwSym ? ["!@#$%^&*()", "-_=+[]{};:", "'\",.<>/?\\|", "~`"]
      : ["1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm"].map(r => (pwShift ? r.toUpperCase() : r));
    const keyBtn = k => `<button class="tbtn" data-act="pwkey" data-arg="${esc(k)}">${esc(k)}</button>`;
    const last = rows.length - 1;
    const shown = pwShow ? esc(pwBuf) : "•".repeat(pwBuf.length);
    modal(`<h2>Password for ${esc(wifiSel)}</h2>
      <div class="padval namebuf pwbuf">${shown || "&nbsp;"}</div>
      <div class="kbd">${rows.map((r, i) => `<div class="kbdrow">${i === last && !pwSym ? `<button class="tbtn${pwShift ? " on" : ""}" data-act="pwshift">⇧</button>` : ""}${[...r].map(keyBtn).join("")}${i === last ? `<button class="tbtn" data-act="pwkey" data-arg="⌫">⌫</button>` : ""}</div>`).join("")}
        <div class="kbdrow"><button class="tbtn wide2" data-act="pwsym">${pwSym ? "abc" : "#+="}</button>
          <button class="tbtn space" data-act="pwkey" data-arg=" ">Space</button>
          <button class="tbtn wide2" data-act="pwshow">${pwShow ? "Hide" : "Show"}</button></div></div>
      <div class="mrow"><button class="tbtn" data-act="close">Cancel</button>
        <button class="tbtn go" data-act="wifipw"${pwBuf.length >= 8 ? "" : " disabled"}>${pwBuf.length >= 8 ? "Join" : "At least 8 characters"}</button></div>`, true);
    $("modalbox").classList.add("kbdbox");
  }
  function pwKey(k) {
    if (k === "⌫") pwBuf = pwBuf.slice(0, -1);
    else if (pwBuf.length < 63) { pwBuf += k; pwShift = false; }
    pwKeyboard();
  }

  // ---- my bag and the club suggestion ---------------------------------------------------
  // the golfer's own clubs: any in the bag that aren't in CLUBS, longest first
  const customClubs = () => Object.keys(bag.clubs).filter(c => !CLUBS.includes(c))
    .sort((a, b) => bag.clubs[b] - bag.clubs[a]);
  function bagHtml() {
    const custom = customClubs();
    const tiles = CLUBS.concat(custom).map(c => {
      const y = bag.clubs[c];
      return `<button class="club${y ? " on" : ""}" data-act="club" data-arg="${esc(c)}">
        <span class="clubname">${esc(c)}</span><span class="clubyd">${y ? `${y} yds` : "+ Add"}</span></button>`;
    }).join("");
    const add = custom.length < MAX_CUSTOM
      ? `<button class="club add" data-act="custom"><span class="clubname">+ Custom</span><span class="clubyd">Name your own</span></button>` : "";
    return `<div class="clubgrid">${tiles}${add}</div>`;
  }

  // on-screen keyboard (the kiosk has no keyboard) for a custom club's name or
  // a course search. Club names: each word starts with a capital; Shift makes
  // the next letter a capital too. Searches are lowercase and count matches as you type.
  let nameBuf = "", nameShift = false, kbdFor = "club";
  function nameKeyboard() {
    if (kbdFor === "find") return findKeyboard();
    const rows = ["1234567890", "QWERTYUIOP", "ASDFGHJKL°", "ZXCVBNM-"];
    const keyBtn = k => `<button class="tbtn" data-act="nkey" data-arg="${esc(k)}">${esc(k)}</button>`;
    modal(`<h2>Custom club name</h2>
      <div class="padval namebuf">${esc(nameBuf) || "&nbsp;"}</div>
      <div class="kbd">${rows.map((r, i) => `<div class="kbdrow">${i === 3 ? `<button class="tbtn${nameShift ? " on" : ""}" data-act="nshift">⇧</button>` : ""}${[...r].map(keyBtn).join("")}${i === 3 ? `<button class="tbtn" data-act="nkey" data-arg="⌫">⌫</button>` : ""}</div>`).join("")}
        <div class="kbdrow"><button class="tbtn space" data-act="nkey" data-arg=" ">Space</button></div></div>
      <div class="mrow"><button class="tbtn" data-act="close">Cancel</button>
        <button class="tbtn go" data-act="nnext"${nameBuf.trim() ? "" : " disabled"}>Next: yards</button></div>`, true);
    $("modalbox").classList.add("kbdbox");
  }
  function findKeyboard() {
    const n = courseRows(null, false, nameBuf.trim()).length;
    const rows = ["1234567890", "QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM-"];
    const keyBtn = k => `<button class="tbtn" data-act="nkey" data-arg="${esc(k)}">${esc(k)}</button>`;
    modal(`<h2>Search courses</h2>
      <div class="padval namebuf">${esc(nameBuf) || "&nbsp;"}</div>
      <div class="kbd">${rows.map((r, i) => `<div class="kbdrow">${[...r].map(keyBtn).join("")}${i === 3 ? `<button class="tbtn" data-act="nkey" data-arg="⌫">⌫</button>` : ""}</div>`).join("")}
        <div class="kbdrow"><button class="tbtn space" data-act="nkey" data-arg=" ">Space</button></div></div>
      <div class="mrow"><button class="tbtn" data-act="close">Cancel</button>
        <button class="tbtn go" data-act="nfind"${n ? "" : " disabled"}>${n ? `Show ${n} course${n === 1 ? "" : "s"}` : "No match"}</button></div>`, true);
    $("modalbox").classList.add("kbdbox");
  }
  function nameKey(k) {
    if (k === "⌫") nameBuf = nameBuf.slice(0, -1);
    else if (kbdFor === "find") {
      if (nameBuf.length < FIND_LEN && !(k === " " && (!nameBuf || nameBuf.endsWith(" ")))) nameBuf += k.toLowerCase();
    }
    else if (nameBuf.length < NAME_LEN && !(k === " " && (!nameBuf || nameBuf.endsWith(" ")))) {
      const wordStart = !nameBuf || nameBuf.endsWith(" ");
      nameBuf += wordStart || nameShift ? k : k.toLowerCase();
      nameShift = false;
    }
    nameKeyboard();
  }
  function nameDone() {
    const name = nameBuf.trim();
    const taken = CLUBS.concat(Object.keys(bag.clubs)).find(c => c.toLowerCase() === name.toLowerCase());
    if (taken) return toast(`${taken} is already in the list: tap it to set its yards.`);
    clubPad(name);
  }
  function saveBag(clubs) {
    api("/api/bag", { clubs }).then(b => { bag = b; closeModal(); draw(); suggestClub(); }, e => toast(String(e)));
  }
  // the shortest club in the bag that carries the distance (else the longest)
  function clubFor(yds) {
    const list = Object.entries(bag.clubs).sort((a, b) => a[1] - b[1]);
    if (!list.length || !(yds >= CLUB_MIN_YD)) return null;
    return list.find(([, c]) => c >= yds - CLUB_SLACK_YD) || list[list.length - 1];
  }
  function suggestClub() {
    const s = A.nextShot(), c = clubFor(s.yds), el = $("club");
    el.hidden = !c;
    if (c) el.innerHTML = `${esc(c[0])} <span>· ${s.aim ? `aim ${s.yds}` : c[1]}</span>`;
  }

  // ---- keypad: handicap index, or a club's carry yards -------------------------------------
  let pad = "";
  let padPlus = false;
  let padClub = null;          // the club being set, or null for the handicap
  function keypad() {
    const h = round ? round.hcp : player.hcp;
    padClub = null;
    padPlus = h != null && h < 0;
    pad = h == null ? "" : Math.abs(h).toFixed(1).replace(/\.0$/, "");
    drawPad();
  }
  function clubPad(c) {
    padClub = c;
    pad = bag.clubs[c] ? String(bag.clubs[c]) : "";
    drawPad();
  }
  function drawPad() {
    if (padClub) {
      const keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0", "⌫"];
      return modal(`<h2>${esc(padClub)}: carry yards</h2>
        <div class="padval">${pad || "&nbsp;"}</div>
        <div class="pad">${keys.map(k => `<button class="tbtn" data-act="key" data-arg="${k}">${k}</button>`).join("")}</div>
        <div class="mrow"><button class="tbtn" data-act="club-remove"${bag.clubs[padClub] ? "" : " disabled"}>Not in bag</button>
          <button class="tbtn" data-act="close">Cancel</button>
          <button class="tbtn go" data-act="club-save">Save</button></div>`, true);
    }
    const keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9", ".", "0", "⌫"];
    modal(`<h2>Handicap index</h2>
      <div class="padval">${padPlus ? "+" : ""}${pad || "&nbsp;"}</div>
      <div class="pad">${keys.map(k => `<button class="tbtn" data-act="key" data-arg="${k}">${k}</button>`).join("")}</div>
      <div class="mrow"><button class="tbtn${padPlus ? " on" : ""}" data-act="plus-hcp">Plus</button>
        <button class="tbtn" data-act="no-hcp">None</button>
        <button class="tbtn" data-act="close">Cancel</button>
        <button class="tbtn go" data-act="save-hcp">Save</button></div>`, true);
  }
  function key(k) {
    if (k === "⌫") pad = pad.slice(0, -1);
    else if (padClub) { if (pad.length < 3 && (pad || k !== "0")) pad += k; }
    else if (k === "." ? !pad.includes(".") : !/\.\d$/.test(pad) && pad.replace(".", "").length < 3) pad += k;
    drawPad();
  }
  function saveHcp(v) {
    if (v != null && !(v >= -10 && v <= 54)) return toast("Handicap must be between +10 and 54.");
    api("/api/player", { hcp: v }).then(p => {
      player = p;
      if (round) { round.hcp = p.hcp; saveRound(); }
      closeModal();
      draw();
      badge();
    }, e => toast(String(e)));
  }

  // ---- modal and toast ---------------------------------------------------------------
  function modal(html, wide) {
    $("modalbox").className = wide ? "wide" : "";
    $("modalbox").innerHTML = html;
    $("modal").hidden = false;
  }
  function closeModal() { $("modal").hidden = true; }
  let toastTimer = null;
  function toast(text) {
    let t = $("toast");
    if (!t) { t = document.createElement("div"); t.id = "toast"; document.body.appendChild(t); }
    t.textContent = text;
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.hidden = true; }, 3500);
  }

  // Score button: how the round stands, without opening the page
  function badge() {
    const t = totals(), el = $("scoreinfo");
    el.className = t.played ? "" : "none";
    el.innerHTML = !t.played ? "No scores yet"
      : `<span class="${t.toPar > 0 ? "over" : t.toPar < 0 ? "under" : ""}">${fmtPar(t.toPar)}</span> Through ${t.played}<br>Gross ${t.gross}`
        + (t.net == null ? "" : `<br>Net <small>(HCP ${t.ch < 0 ? `+${-t.ch}` : t.ch})</small> ${t.net}`);
  }

  // ---- input: buttons fire on release (resistive screen, see onTap in app.js) ---------
  function onRelease(root, fn) {
    let down = null;
    root.addEventListener("pointerdown", e => {
      down = e.target.closest("[data-act], .toolbtn, #sheetclose");
      if (!down) return;
      if (down.dataset.act === "stop") { A.stopTrolley(); down = null; return; } // on touch-down, like the bar
      root.setPointerCapture(e.pointerId);
    });
    root.addEventListener("pointerup", () => {
      const el = down;
      down = null;
      if (el && !el.disabled) fn(el.dataset.act || el.id, el.dataset.arg);
    });
    root.addEventListener("pointercancel", () => { down = null; });
  }
  function act(a, arg) {
    const s = round ? round.scores[sel] : null;
    switch (a) {
      case "btnmenu": return show(open === "menu" ? null : "menu");
      case "btnscore": return show(open === "score" ? null : "score");
      case "btnsettings": return show(open === "settings" ? null : "settings");
      case "mapstyle": return chooseMap(arg);
      case "slower": return stepSpeed(arg, -0.5);
      case "faster": return stepSpeed(arg, 0.5);
      case "btnspeed": return show("speed");
      case "btnbag": return show("bag");
      case "btnupdates": upd = null; pollUpdates(); pollWifi(); return show("updates");
      case "btnwifi": wifiPage = 0; pollWifi(); show("wifi"); return wifiSend({ cmd: "scan" });
      case "wifiscan": return wifiSend({ cmd: "scan" });
      case "wifipage": wifiPage = +arg; return draw();
      case "wifinet": return wifiNet(arg);
      case "wifijoin": return wifiSend({ cmd: "connect", ssid: wifiSel, password: null });
      case "wififorget": return wifiSend({ cmd: "forget", ssid: wifiSel });
      case "wifinewpw": pwBuf = ""; pwShift = pwSym = false; return pwKeyboard();
      case "wifipw": return wifiSend({ cmd: "connect", ssid: wifiSel, password: pwBuf }).then(() => { pwBuf = ""; });
      case "pwkey": return pwKey(arg);
      case "pwshift": pwShift = !pwShift; return pwKeyboard();
      case "pwsym": pwSym = !pwSym; return pwKeyboard();
      case "pwshow": pwShow = !pwShow; return pwKeyboard();
      case "pair": pairBuf = ""; return pairPad();
      case "pkey": pairBuf = arg === "⌫" ? pairBuf.slice(0, -1) : (pairBuf + arg).slice(0, 6); return pairPad();
      case "pair-go": return pairGo();
      case "upd-check": return api("/api/updates/check", {}).then(r => { upd = { ...upd, ...r }; draw(); }, e => toast(String(e)));
      case "upd-restart": return restartForUpdate();
      case "updbannergo":
        return modal(`<h2>Restart with the updated course?</h2>
          <p>Takes a few seconds. Your scores are kept; the cart stops while it restarts.</p>
          <div class="mrow"><button class="tbtn" data-act="close">Not now</button>
          <button class="tbtn go" data-act="upd-restart">Restart</button></div>`);
      case "updbannerno": updDismissed = updSeen; return updBanner();
      case "history": return show("history");
      case "hist": histSel = +arg; return draw();
      case "histpage": histPage = +arg; histSel = histPage * HIST_PAGE; return draw();
      case "histdel": {
        const r = history[+arg], t = roundSum(r);
        return modal(`<h2>Delete this round?</h2><p>${esc(roundName(r))}, ${fmtDate(r.started)}${t.played ? `, ${t.gross} gross` : ""}. It's removed from Past rounds. This can't be undone.</p>
          <div class="mrow"><button class="tbtn" data-act="close">Cancel</button>
          <button class="tbtn danger" data-act="histdel-yes" data-arg="${arg}">Delete round</button></div>`, true);
      }
      case "histdel-yes": {
        const r = history[+arg];
        closeModal();
        return api("/api/rounds/delete", { started: r.started, finished: r.finished }).then(h => {
          history = h;
          histSel = Math.max(0, Math.min(+arg, h.length - 1));
          histPage = Math.floor(histSel / HIST_PAGE);
          draw();
        }, e => toast(`Round not deleted: ${e}`));
      }
      case "club": return clubPad(arg);
      case "custom": nameBuf = ""; nameShift = false; kbdFor = "club"; return nameKeyboard();
      case "find": nameBuf = courseFind; kbdFor = "find"; return nameKeyboard();
      case "nfind": courseFind = nameBuf.trim(); coursePage = 0; closeModal(); return draw();
      case "findclear": courseFind = ""; coursePage = 0; return draw();
      case "coursepage": coursePage = +arg; return draw();
      case "courseedit": courseEdit = !courseEdit; coursePage = 0; return draw();
      case "hide": return saveHidden(hidden.concat(arg));
      case "unhide": return saveHidden(hidden.filter(id => id !== arg));
      case "nkey": return nameKey(arg);
      case "nshift": nameShift = !nameShift; return nameKeyboard();
      case "nnext": return nameDone();
      case "club-remove": { const c = { ...bag.clubs }; delete c[padClub]; return saveBag(c); }
      case "club-save": {
        const y = parseInt(pad, 10);
        if (!(y >= 1 && y <= 400)) return toast("Carry must be 1 to 400 yards.");
        return saveBag({ ...bag.clubs, [padClub]: y });
      }
      case "sheetclose": return show(null);
      case "course": {
        const c = courses.find(x => x.id === arg);
        if (c && courseEdit) return askHide(c);
        return c && c.id !== current ? askSwitch(c) : undefined;
      }
      case "switch": return switchCourse(arg);
      case "tee": return chooseTee(+arg);
      case "sel": sel = (+arg + N) % N; return draw();
      case "minus": return setScore(sel, s == null ? (par(sel) || 4) - 1 : s - 1);
      case "plus": return setScore(sel, s == null ? (par(sel) || 4) + 1 : s + 1);
      case "finish": {
        const t = totals();
        return modal(`<h2>End this round?</h2><p>${t.played ? `${t.played} hole${t.played === 1 ? "" : "s"} scored, ${t.gross} gross. ` : ""}It's saved to Past rounds and the card is cleared for a new round.</p>
          <div class="mrow"><button class="tbtn" data-act="close">Keep playing</button>
          <button class="tbtn go" data-act="finish-yes">End round</button></div>
          <div class="mrow"><button class="tbtn quiet" data-act="discard-ask">Discard without saving…</button></div>`, true);
      }
      case "finish-yes": closeModal(); return finishRound(true).then(draw);
      // a second step, so the scores can't be thrown away with one stray tap
      case "discard-ask":
        return modal(`<h2>Discard this round?</h2><p>The scores are deleted and not kept in Past rounds. This can't be undone.</p>
          <div class="mrow"><button class="tbtn" data-act="close">Cancel</button>
          <button class="tbtn danger" data-act="discard">Discard round</button></div>`, true);
      case "discard": closeModal(); return finishRound(false).then(draw);
      case "hcp": return keypad();
      case "key": return key(arg);
      case "plus-hcp": padPlus = !padPlus; return drawPad();
      case "no-hcp": return saveHcp(null);
      case "save-hcp": {
        if (pad === "" || pad === ".") return saveHcp(null);
        return saveHcp((padPlus ? -1 : 1) * parseFloat(pad));
      }
      case "close": return closeModal();
      case "touch": location.href = "touchtest.html"; return;
      case "coursebannergo": return bannerFor && askSwitch(bannerFor);
      case "coursebannerno": if (bannerFor) dismissed[bannerFor.id] = true; return banner(null);
    }
  }
  onRelease($("toolbar"), act);
  onRelease($("sheet"), act);
  onRelease($("modal"), act);
  onRelease($("coursebanner"), act);
  onRelease($("updbanner"), act);

  A.hooks.render = () => { badge(); suggestClub(); };
  A.hooks.toast = toast;
  $("coursename").textContent = C.name.replace(/ Golf (Course|Club)$/, "");
  setInterval(() => {
    api("/api/remote").then(r => { remote = r; }, () => { remote = null; }).then(() => {
      const on = !!remote && remote.state === "linked";
      A.indicate("remote", on, on ? remote.bat : null);
    });
    if (open === "updates") { pollUpdates(); pollWifi(); }
    if (open === "wifi") pollWifi();
    if (open === "settings" || open === "menu" || open === "updates" || open === "wifi") draw();
  }, 1000);

  // ---- the handheld remote ------------------------------------------------------------
  // Its yardages and Next tee go by the hole shown here, and its Score screen by this
  // card. Scores entered on it come back as edits; the round stays this screen's to save.
  let started = false;
  function reportScreen() {
    if (!started || !location.protocol.startsWith("http")) return;
    const s = round ? round.scores : Array(N).fill(null);
    api("/api/screen", { hole: A.holes[A.hole()].no, par: A.holes.map((h, i) => par(i) || null), scores: s })
      .then(r => (r.edits || []).forEach(e => {
        const i = A.holes.findIndex(h => h.no === e.hole);
        if (i >= 0) setScore(i, e.strokes);
      }), () => {});
  }
  setInterval(reportScreen, 1000);
  setInterval(watchUpdates, 20000);
  setTimeout(watchUpdates, 3000);

  // ---- start ---------------------------------------------------------------------------
  Promise.all([
    api("/api/courses").catch(() => null),
    api("/api/player").catch(() => null),
    api("/api/round").catch(() => null),
    api("/api/bag").catch(() => null),
    fetch("scorecard.json").then(r => (r.ok ? r.json() : null)).catch(() => null),
  ]).then(([cs, p, r, b, sc]) => {
    if (cs) { courses = cs.courses; current = cs.current; hidden = cs.hidden || []; }
    if (p) player = { hcp: null, tees: {}, ...p };
    A.setMapStyle(mapStyle());
    card = sc;
    teeSets = teeSetsFor(card);
    const saved = teeSets.findIndex(t => t.name === (player.tees || {})[current]);
    const preset = teeSets.findIndex(t => card && t.name === card.default_tee);
    tee = saved >= 0 ? saved : preset >= 0 ? preset : Math.floor((teeSets.length - 1) / 2); // middle unless set
    applyTee();
    if (r && r.scores) {
      // a round from another course (or an older layout) can't go on here: keep it in history
      if (r.course === current && r.scores.length === N) round = r;
      else api("/api/round/finish", { save: true }).catch(() => {});
    }
    if (b) bag = b;
    started = true; // the round is loaded: remote edits can't be lost under it
    badge();
    suggestClub();
    const f = A.fix();
    if (f) A.hooks.fix(f);
  });
})();
