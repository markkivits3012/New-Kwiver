// Kwiver Golf course admin: library, build/import, and per-course preview,
// scorecard, keep-out areas and management. Hash routes:
//   #/  library   #/add  build or import   #/carts
//   #/course/<id>/preview|scorecard|nogo|manage
"use strict";
const $ = (id) => document.getElementById(id);
const main = $("main");
let me = null;
let leaveGuard = null;   // () => true when the page has unsaved changes
let timers = [];
let curMap = null;

// ---- helpers ---------------------------------------------------------------------------
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const h = (html) => { const t = document.createElement("template"); t.innerHTML = html.trim(); return t.content; };

const api = async (path, body, raw) => {
  const opts = body === undefined ? {} : {
    method: "POST",
    headers: { "Content-Type": raw || "application/json", "X-Trolley-Client": "1" },
    body: raw ? body : JSON.stringify(body),
  };
  const r = await fetch(path, opts);
  if (r.status === 401) { me = null; render(); throw new Error("sign in first"); }
  if (r.status === 413) throw new Error("that file is too big");
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`);
  return r.json();
};

let toastTimer = null;
const toast = (text, bad) => {
  const t = $("toast");
  t.textContent = text;
  t.className = "toast show" + (bad ? " bad" : "");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.className = "toast"; }, bad ? 6000 : 3000);
};

const every = (fn, ms) => timers.push(setInterval(fn, ms));
const stopTimers = () => { timers.forEach(clearInterval); timers = []; };

const okCount = (c) => (c.checks || []).filter((x) => x.ok).length;
const ICON = {
  preview: '<svg viewBox="0 0 24 24"><path d="M3 6l6-2 6 2 6-2v14l-6 2-6-2-6 2z M9 4v14 M15 6v14"/></svg>',
  card: '<svg viewBox="0 0 24 24"><rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 10h18 M9 10v9 M15 10v9"/></svg>',
  nogo: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="8"/><path d="M6.5 6.5l11 11"/></svg>',
  gear: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M12 2v3 M12 19v3 M2 12h3 M19 12h3 M4.9 4.9l2.1 2.1 M17 17l2.1 2.1 M4.9 19.1L7 17 M17 7l2.1-2.1"/></svg>',
  plus: '<svg viewBox="0 0 24 24"><path d="M12 5v14 M5 12h14"/></svg>',
  scan: '<svg viewBox="0 0 24 24"><path d="M4 8V5a1 1 0 011-1h3 M16 4h3a1 1 0 011 1v3 M20 16v3a1 1 0 01-1 1h-3 M8 20H5a1 1 0 01-1-1v-3 M8 9h8 M8 12h8 M8 15h5"/></svg>',
  zoom: '<svg viewBox="0 0 24 24"><circle cx="11" cy="11" r="6"/><path d="M20 20l-4.5-4.5"/></svg>',
  cart: '<svg viewBox="0 0 24 24"><path d="M4 18h12 M7 18l3-12h6 M14 6l3 9"/><circle cx="6" cy="19" r="1.5"/><circle cx="17" cy="19" r="1.5"/></svg>',
};

// ---- shell -------------------------------------------------------------------------------
const route = () => {
  const parts = location.hash.replace(/^#\/?/, "").split("/").filter(Boolean);
  return { page: parts[0] || "home", id: parts[1], tab: parts[2] || "preview" };
};

let lastHash = location.hash;
window.addEventListener("hashchange", () => {
  if (leaveGuard && leaveGuard() && !confirm("You have unsaved changes on this page. Leave without saving?")) {
    history.replaceState(null, "", lastHash || "#/");
    return;
  }
  lastHash = location.hash;
  render();
});
window.addEventListener("beforeunload", (e) => { if (leaveGuard && leaveGuard()) e.preventDefault(); });

const render = async () => {
  stopTimers();
  leaveGuard = null;
  if (curMap) { curMap.destroy(); curMap = null; }
  document.onkeydown = null;
  document.body.classList.toggle("signin", !me);
  $("nav").hidden = !me;
  $("who").textContent = me ? me : "";
  if (!me) return signIn();
  const r = route();
  document.querySelectorAll("#nav a").forEach((a) =>
    a.classList.toggle("on", a.dataset.page === (r.page === "course" ? "home" : r.page)));
  try {
    if (r.page === "add") return await addPage();
    if (r.page === "carts") return await cartsPage();
    if (r.page === "course" && r.id) return await coursePage(r.id, r.tab);
    return await homePage();
  } catch (e) {
    if (me) main.replaceChildren(h(`<div class="panel"><p class="bad">${esc(e.message)}</p></div>`));
  }
};

// ---- sign in -----------------------------------------------------------------------------
let canRegister = true;
const signIn = () => {
  main.replaceChildren(h(`
    <div class="login">
      <img src="/img/kwiver-badge-navy-reversed.svg" alt="Kwiver Golf" class="badge">
      <form id="authForm" class="panel">
        <h1>Course Admin</h1>
        <label>User name <input id="user" autocomplete="username" required></label>
        <label>Password <input id="pw" type="password" autocomplete="current-password" required></label>
        <button type="submit" class="primary wide">Sign in</button>
        ${canRegister ? '<button type="button" id="registerBtn" class="link">New here? Create an account</button>' : ""}
        <p id="authMsg" class="bad"></p>
      </form>
    </div>`));
  const auth = async (path) => {
    $("authMsg").textContent = "";
    try {
      const r = await api(path, { user: $("user").value.trim().toLowerCase(), password: $("pw").value });
      if (!r.ok) { $("authMsg").textContent = r.msg; return; }
      me = r.msg;
      render();
    } catch (e) { $("authMsg").textContent = e.message; }
  };
  $("authForm").addEventListener("submit", (e) => { e.preventDefault(); auth("/api/login"); });
  if (canRegister) $("registerBtn").addEventListener("click", () => auth("/api/register"));
  $("user").focus();
};

$("logout").addEventListener("click", async () => { await api("/api/logout", {}); me = null; render(); });

// ---- library (home) -----------------------------------------------------------------------
const homePage = async () => {
  const [courses, jobs] = await Promise.all([api("/api/courses"), api("/api/jobs")]);
  const running = jobs.filter((j) => j.status === "queued" || j.status === "running");
  const attention = courses.filter((c) => c.checks && okCount(c) < c.checks.length).length;
  main.replaceChildren(h(`
    <div class="pagehead">
      <div><h1>Course library</h1>
        <p class="muted">Every course built or imported here. Open one to preview it, complete its scorecard or fence off ground the cart must avoid.</p></div>
      <a class="btn primary" href="#/add">${ICON.plus} Add a course</a>
    </div>
    <div class="stats">
      <div class="stat"><b>${courses.length}</b><span>courses</span></div>
      <div class="stat"><b>${attention}</b><span>missing information</span></div>
      <div class="stat"><b>${running.length}</b><span>builds running</span></div>
    </div>
    ${running.length ? `<div class="panel running">${running.map((j) => `<div>⏳ <b>${esc(j.name)}</b> ${j.kind === "update" ? "updating" : "building"}: ${esc(j.step || j.status)}</div>`).join("")}</div>` : ""}
    <div class="grid" id="cards"></div>`));
  if (!courses.length) {
    $("cards").replaceChildren(h(`<div class="panel empty"><h2>No courses yet</h2>
      <p>Build one from OpenStreetMap, or import the courses already in the repo.</p>
      <a class="btn primary" href="#/add">${ICON.plus} Add a course</a></div>`));
  }
  courses.forEach((c) => $("cards").append(courseCard(c)));
  if (running.length) every(async () => {
    const j = await api("/api/jobs");
    if (!j.some((x) => x.status === "queued" || x.status === "running")) render();
  }, 4000);
};

const courseCard = (c) => {
  const ok = okCount(c), n = (c.checks || []).length;
  const missing = (c.checks || []).filter((x) => !x.ok);
  const base = `#/course/${c.id}`;
  return h(`
    <article class="card course">
      <a class="thumb" href="${base}/preview" style="${c.thumb ? `background-image:url('/api/courses/${c.id}/app/${esc(c.thumb)}')` : ""}">
        ${c.busy ? '<span class="tag busy">Updating…</span>' : ""}
        <span class="holes">${c.holes ?? "?"} holes${c.par ? ` · par ${c.par}` : ""}</span>
      </a>
      <div class="body">
        <h3><a href="${base}/preview">${esc(c.name)}</a></h3>
        <div class="muted small">${esc(c.id)}${c.built ? ` · built ${esc(c.built)}` : ""}${c.meta && c.meta.built_by ? ` by ${esc(c.meta.built_by)}` : ""}</div>
        ${c.error ? `<p class="bad small">${esc(c.error)}</p>` : `
        <div class="meter" title="${ok} of ${n} complete"><i style="width:${n ? 100 * ok / n : 0}%"></i></div>
        <div class="small ${missing.length ? "warn" : "good"}">${missing.length ? `${missing.length} to complete: ${esc(missing.slice(0, 2).map((x) => x.text).join("; "))}${missing.length > 2 ? "…" : ""}` : "Complete"}</div>`}
      </div>
      <nav class="actions">
        <a href="${base}/preview" title="Preview hole by hole">${ICON.preview}<span>Preview</span></a>
        <a href="${base}/scorecard" title="Scorecard">${ICON.card}<span>Scorecard</span></a>
        <a href="${base}/nogo" title="Map edits: cart paths and keep-out areas">${ICON.nogo}<span>Map edits</span></a>
        <a href="${base}/manage" title="Manage">${ICON.gear}<span>Manage</span></a>
      </nav>
    </article>`);
};

// ---- add a course ----------------------------------------------------------------------------
const addPage = async () => {
  main.replaceChildren(h(`
    <div class="pagehead"><div><h1>Add a course</h1>
      <p class="muted">Build a new course from OpenStreetMap (a few minutes, needs internet), or import one that's already built.</p></div></div>
    <div class="cols">
      <section class="panel">
        <h2>Build from OpenStreetMap</h2>
        <form id="searchForm" class="row">
          <input id="q" placeholder="Course name, town state (e.g. Whitney Farms, Monroe CT)" required>
          <button type="submit" class="primary">Search</button>
        </form>
        <p id="searchMsg" class="muted small"></p>
        <ul id="results" class="list"></ul>
      </section>
      <section class="panel">
        <h2>Import</h2>
        <p class="muted small">A course file (.zip) from this site or the old builder:</p>
        <label class="drop" id="zipDrop"><input type="file" id="zipFile" accept=".zip" hidden>
          <span>Drop a course file here, or <u>choose one</u></span></label>
        <p class="muted small">Courses in the repo's <code>courses/</code> folder:</p>
        <ul id="repo" class="list"></ul>
      </section>
    </div>
    <section class="panel">
      <h2>Builds and updates</h2>
      <ul id="jobs" class="list"></ul>
    </section>`));

  $("searchForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    $("results").replaceChildren();
    $("searchMsg").textContent = "Searching OpenStreetMap…";
    try {
      const r = await api("/api/search?q=" + encodeURIComponent($("q").value));
      if (!r.ok) { $("searchMsg").textContent = r.msg; return; }
      $("searchMsg").textContent = r.msg.length ? `${r.msg.length} found` :
        "No golf course found. Add the town and state, or check the course is mapped at openstreetmap.org.";
      r.msg.forEach((hit) => $("results").append(resultRow(hit)));
    } catch (err) { $("searchMsg").textContent = err.message; }
  });

  const upload = async (file) => {
    if (!file) return;
    toast(`Importing ${file.name}…`);
    try {
      const r = await api("/api/import", file, "application/zip");
      if (!r.ok) return toast(r.msg, true);
      toast(`Imported ${r.msg}`);
      location.hash = `#/course/${r.msg}/preview`;
    } catch (e) { toast(e.message, true); }
  };
  $("zipFile").addEventListener("change", (e) => upload(e.target.files[0]));
  const drop = $("zipDrop");
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); upload(e.dataTransfer.files[0]); });

  const repo = await api("/api/repo");
  $("repo").replaceChildren(...(repo.length ? repo.map((c) => {
    const li = h(`<li><div class="grow"><b>${esc(c.name)}</b> <span class="muted small">${esc(c.id)}</span></div>
      ${c.in_library ? '<span class="muted small">in the library</span>' : '<button class="quiet">Import</button>'}</li>`);
    const b = li.querySelector("button");
    if (b) b.addEventListener("click", async () => {
      b.disabled = true;
      b.textContent = "Importing…";
      try {
        const r = await api("/api/import", { repo: c.id });
        if (!r.ok) { toast(r.msg, true); b.disabled = false; b.textContent = "Import"; return; }
        toast(`Imported ${c.name}`);
        b.replaceWith(h('<span class="muted small">in the library</span>'));
      } catch (e) { toast(e.message, true); }
    });
    return li;
  }) : [h('<li class="muted small">None to import.</li>')]));

  const loadJobs = async () => {
    const jobs = await api("/api/jobs");
    $("jobs").replaceChildren(...(jobs.length ? jobs.slice(0, 30).map(jobRow) : [h('<li class="muted small">Nothing yet.</li>')]));
    return jobs;
  };
  await loadJobs();
  every(async () => {
    if (document.querySelector("#jobs .running, #jobs .queued")) await loadJobs();
  }, 3000);
};

const resultRow = (hit) => {
  const li = h(`<li class="hit">
    <div class="grow"><b>${esc(hit.name)}</b><div class="muted small">${esc(hit.place)}</div>
      ${hit.in_library.length ? `<div class="warn small">Already in the library as ${esc(hit.in_library.join(", "))}</div>` : ""}</div>
    <label class="small muted">id <input class="cid" value="${esc(hit.id)}" title="Course id: its folder name; lowercase letters, digits, - and _"></label>
    <button class="primary">Build</button>
    <div class="msg small"></div></li>`);
  const btn = li.querySelector("button"), msg = li.querySelector(".msg"), id = li.querySelector(".cid");
  btn.addEventListener("click", async () => {
    btn.disabled = true;
    try {
      const r = await api("/api/build", { osm: hit.osm, id: id.value.trim() });
      msg.textContent = r.ok ? "Queued: it appears in the library when it's done (a few minutes)" : r.msg;
      msg.className = "msg small " + (r.ok ? "good" : "bad");
      if (r.ok) setTimeout(render, 600);
    } catch (err) { msg.textContent = err.message; }
    btn.disabled = false;
  });
  return li;
};

const jobRow = (j) => {
  const what = j.kind === "update" ? `Update (${esc(j.why || "rebuild")})` : "Build";
  const status = j.status === "running" ? `${j.step || "starting"}…` : j.status;
  const li = h(`<li class="job ${j.status}">
    <span class="dot"></span>
    <div class="grow"><b>${esc(j.name)}</b> <span class="muted small">${esc(j.course)} · ${what} · ${esc(j.user)} · ${esc(j.created)}</span>
      <div class="small status">${esc(status)}${j.error ? `: ${esc(j.error)}` : ""}${j.warnings ? ` · <span class="warn">${j.warnings} warnings</span>` : ""}</div></div>
    <a class="btn quiet small" href="/api/jobs/${j.id}/log" target="_blank">Log</a>
    ${j.status === "done" && j.kind === "build" ? `<a class="btn quiet small" href="/api/jobs/${j.id}/check.png" target="_blank">Terrain check</a>` : ""}
    ${j.in_library ? `<a class="btn quiet small" href="#/course/${j.course}/preview">Open</a>`
      : j.status === "done" && j.kind === "build" ? '<button class="quiet small adopt">Add to library</button>' : ""}
  </li>`);
  // one OSM golf course holding several courses (e.g. Bethpage Black, Red...): build each
  if (j.courses && j.courses.length) {
    const box = h(`<div class="split-courses"><span class="small">Build one course:</span>
      ${j.courses.map((c) => (j.split || {})[c]
        ? `<a class="btn quiet small" href="#/add" title="${esc(j.split[c])}">${esc(c)} ✓</a>`
        : `<button class="small primary" data-course="${esc(c)}">Build ${esc(c)}</button>`).join("")}</div>`);
    box.querySelectorAll("[data-course]").forEach((btn) => btn.addEventListener("click", async () => {
      btn.disabled = true;
      try {
        const r = await api(`/api/jobs/${j.id}/split`, { course: btn.dataset.course });
        if (!r.ok) { toast(r.msg, true); btn.disabled = false; return; }
        toast(`Building ${r.msg.name} as ${r.msg.course}`);
        render();
      } catch (e) { toast(e.message, true); btn.disabled = false; }
    }));
    li.firstChild.append(box);
  }
  const b = li.querySelector(".adopt");
  if (b) b.addEventListener("click", async () => {
    const r = await api(`/api/jobs/${j.id}/adopt`, {});
    if (!r.ok) return toast(r.msg, true);
    toast(`Added ${r.msg} to the library`);
    render();
  });
  return li;
};

// ---- carts: pairing codes, courses per cart, what's published (DELIVERY.md) -------------------
// A cart only gets a course once it's published here: publishing packs the
// course as it is now, so edits in progress never reach a cart.
const when = (s) => (s ? String(s).replace("T", " ").slice(0, 16) : "—");
const changedSince = (c, p) => p && c.meta && c.meta.updated && c.meta.updated > when(p.version);
const until = (t) => new Date(t * 1000).toLocaleString([], { weekday: "short", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });

const cartsPage = async () => {
  const [v, courses] = await Promise.all([api("/api/carts"), api("/api/courses")]);
  const name = (id) => (courses.find((c) => c.id === id) || {}).name || id;
  const pub = v.published;
  const picker = (sel, key) => `<div class="pick">${courses.map((c) => `<label class="ck">
      <input type="checkbox" data-${key}="${esc(c.id)}"${sel.includes(c.id) ? " checked" : ""}>
      ${esc(c.name)}${pub[c.id] ? "" : ' <span class="muted small">(not published)</span>'}</label>`).join("")
    || '<p class="muted small">The library is empty.</p>'}</div>`;
  const picked = (root, key) => [...root.querySelectorAll(`input[data-${key}]:checked`)].map((i) => i.dataset[key]);
  // each assigned course: up to date, an update waiting, not yet on the cart, or not published
  const state = (cart, id) => {
    const p = pub[id], have = (cart.installed || {})[id];
    if (!p) return ["bad", "not published"];
    if (!have) return ["warn", "not on the cart yet"];
    return have === p.sha256 ? ["good", "up to date"] : ["warn", "update waiting"];
  };
  const cartRow = (c) => `<li class="cart" data-cart="${esc(c.id)}">
      <div class="grow"><div><code class="cartid">${esc(c.id)}</code> <b>${esc(c.owner)}</b>${c.account ? ` <span class="muted small">${esc(c.account)}</span>` : ""}</div>
        <div class="muted small">Paired ${esc(when(c.paired))} · last checked ${esc(when(c.last_seen))}</div>
        <ul class="assigned">${(c.courses || []).map((id) => { const [k, t] = state(c, id);
          return `<li>${esc(name(id))} <span class="small ${k}">${t}</span></li>`; }).join("")
          || '<li class="muted small">No courses assigned.</li>'}</ul></div>
      <div class="row"><button class="quiet small" data-edit>Edit</button><button class="del small" data-unpair>Unpair</button></div>
    </li>`;
  const published = courses.filter((c) => pub[c.id]).length;
  // requests from the Kwiver website: an owner asks for courses for their cart, or for a new one
  const reqs = v.requests || [];
  const waiting = reqs.filter((r) => r.status === "new" || r.status === "code expired");
  const reqState = (r) => ({
    ready: ["good", "Done: on the cart's list, it downloads them at its next check"],
    code: ["good", `Done: pairing code ${r.code}, shown to the owner on the website, until ${until(r.code_expires)}`],
    paired: ["good", `Done: cart ${r.cart} paired`],
    declined: ["muted", `Declined: ${r.answer}`],
    cancelled: ["muted", "Cancelled by the owner"],
    "code expired": ["warn", `Code ${r.code} expired unused: approve again for a new one`],
  }[r.status] || ["warn", "Waiting"]);
  const reqRow = (r) => { const [k, t] = reqState(r), open = r.status === "new" || r.status === "code expired";
    return `<li class="req" data-req="${esc(r.id)}"><div class="grow">
      <div><b>${esc(r.owner)}</b> <span class="muted small">${esc(r.account)} · ${esc(when(r.made))}</span></div>
      <div class="small">For ${r.cart ? `cart <code class="cartid">${esc(r.cart)}</code>` : `<b>a new cart</b>${open ? " (approving makes its pairing code)" : ""}`}</div>
      ${r.courses.length ? `<div class="small">Asks for: ${r.courses.map((id) => esc(r.course_names[id] || name(id))).join(", ")}</div>` : ""}
      ${r.wish ? `<div class="small">Wishes for: <b>${esc(r.wish)}</b>${open ? ' <span class="muted">(build and publish it, then tick it below)</span>' : ""}</div>` : ""}
      ${r.note ? `<div class="small muted">“${esc(r.note)}”</div>` : ""}
      ${open ? `<p class="muted small">Courses to give${r.cart ? " (added to the cart's list)" : ""}:</p>${picker(r.courses, "req")}
        <div class="row"><button class="primary small" data-approve>Approve</button><button class="del small" data-decline>Decline</button></div>`
        : `<div class="small ${k}">${esc(t)}${r.done_by ? ` · by ${esc(r.done_by)}` : ""}</div>`}
      ${r.status === "code expired" ? `<div class="small warn">${esc(t)}</div>` : ""}
    </div></li>`; };
  main.replaceChildren(h(`
    <div class="pagehead"><div><h1>Carts</h1>
      <p class="muted">Carts paired with Kwiver, the courses each one gets, and which courses are published for carts.
        A cart downloads its courses when its owner taps <b>Check for updates</b> on the cart (Settings › Course updates).</p></div></div>
    <div class="stats">
      <div class="stat"><b>${v.carts.length}</b><span>carts paired</span></div>
      <div class="stat"><b>${v.codes.length}</b><span>pairing codes open</span></div>
      <div class="stat"><b>${published} / ${courses.length}</b><span>courses published</span></div>
      <div class="stat"><b>${waiting.length}</b><span>requests waiting</span></div>
    </div>
    <section class="panel">
      <h2>Requests from the Kwiver website</h2>
      <p class="muted small">Owners ask for courses on the Kwiver website. Approving adds them to the owner's cart, or for a new cart
        makes a pairing code (a week) that the website shows them.${v.site_key ? "" : ' <span class="warn">The website has no key yet: on the server, <code>builder.py --work … --new-site-key</code> (HOSTING.md).</span>'}</p>
      <ul class="list" id="reqList">${reqs.map(reqRow).join("") || '<li class="muted small">No requests yet.</li>'}</ul>
    </section>
    <div class="cols">
      <div>
        <section class="panel">
          <h2>Paired carts</h2>
          <ul class="list" id="cartList">${v.carts.map(cartRow).join("") || '<li class="muted">No carts paired yet. Make a pairing code to add one.</li>'}</ul>
        </section>
        <section class="panel">
          <h2>Published for carts</h2>
          <p class="muted small">Publish again after editing a course; carts pick up the new version at their next check.</p>
          <ul class="list">${courses.map((c) => { const p = pub[c.id];
            return `<li><div class="grow"><b>${esc(c.name)}</b>
              <div class="small ${!p ? "muted" : changedSince(c, p) ? "warn" : "muted"}">${!p ? "Not published"
                : `Published ${esc(when(p.version))} · ${(p.size / 1e6).toFixed(1)} MB${changedSince(c, p) ? " · changed since: publish again" : ""}`}</div></div>
              <button class="${p ? "quiet " : ""}small" data-publish="${esc(c.id)}"${c.busy ? " disabled title=\"Updating…\"" : ""}>${p ? "Publish again" : "Publish"}</button></li>`; }).join("")}</ul>
        </section>
      </div>
      <div>
        <section class="panel">
          <h2>Pair a new cart</h2>
          <p class="muted small">Makes a one-time code for the owner to type on the cart (Settings › Course updates › Pair). It works for a day.</p>
          <label>Owner <input id="owner" maxlength="60" placeholder="Name of the cart's owner"></label>
          <p class="muted small">Courses for this cart:</p>
          ${picker([], "new")}
          <div class="row"><button id="makeCode" class="primary">Make pairing code</button></div>
          <div id="newCode"></div>
        </section>
        <section class="panel">
          <h2>Open pairing codes</h2>
          <ul class="list">${v.codes.map((c) => `<li><div class="grow"><code class="code">${esc(c.code)}</code> <b>${esc(c.owner)}</b>
              <div class="muted small">${c.courses.map(name).map(esc).join(", ") || "No courses"} · until ${esc(until(c.expires))} · by ${esc(c.by)}${c.request ? " · from a website request" : ""}</div></div></li>`).join("")
            || '<li class="muted small">None.</li>'}</ul>
        </section>
      </div>
    </div>`));

  $("makeCode").addEventListener("click", async () => {
    const r = await api("/api/carts/code", { owner: $("owner").value, courses: picked(main, "new") });
    if (!r.ok) return toast(r.msg, true);
    $("newCode").replaceChildren(h(`<div class="codebox"><span class="muted small">Pairing code for ${esc(r.msg.owner)}</span>
      <b>${esc(r.msg.code)}</b><span class="muted small">Works once, until ${esc(until(r.msg.expires))}.</span>
      <button class="quiet small" id="codeDone">Done</button></div>`));
    $("codeDone").addEventListener("click", render);
  });
  main.querySelectorAll("[data-publish]").forEach((b) => b.addEventListener("click", async () => {
    b.disabled = true;
    b.textContent = "Publishing…";
    const r = await api(`/api/courses/${b.dataset.publish}/publish`, {});
    if (!r.ok) { toast(r.msg, true); return render(); }
    toast(`${r.msg.name} published`);
    render();
  }));
  main.querySelectorAll("li.req").forEach((li) => {
    const r = reqs.find((x) => x.id === li.dataset.req);
    const ok = li.querySelector("[data-approve]");
    if (!ok) return;
    ok.addEventListener("click", async () => {
      const res = await api(`/api/requests/${r.id}/approve`, { courses: picked(li, "req") });
      if (!res.ok) return toast(res.msg, true);
      toast(r.cart ? `Added to ${r.cart}: it gets them at its next check` : "Pairing code made: the owner sees it on the website");
      render();
    });
    li.querySelector("[data-decline]").addEventListener("click", async () => {
      const answer = prompt(`Decline ${r.owner}'s request? Say why (the owner sees this):`);
      if (answer === null) return;
      const res = await api(`/api/requests/${r.id}/decline`, { answer });
      if (!res.ok) return toast(res.msg, true);
      toast("Declined");
      render();
    });
  });
  main.querySelectorAll("li.cart").forEach((li) => {
    const c = v.carts.find((x) => x.id === li.dataset.cart);
    li.querySelector("[data-unpair]").addEventListener("click", async () => {
      if (!confirm(`Unpair ${c.id} (${c.owner})? It keeps the courses it has, but gets no more until it's paired again with a new code.`)) return;
      const r = await api(`/api/carts/${c.id}/unpair`, {});
      if (!r.ok) return toast(r.msg, true);
      toast(`${c.id} unpaired`);
      render();
    });
    li.querySelector("[data-edit]").addEventListener("click", () => {
      li.replaceChildren(h(`<div class="grow"><div><code class="cartid">${esc(c.id)}</code></div>
          <label>Owner <input data-owner value="${esc(c.owner)}" maxlength="60"></label>
          ${picker(c.courses || [], "edit")}
          <div class="row"><button class="primary small" data-save>Save</button><button class="quiet small" data-cancel>Cancel</button></div></div>`));
      li.querySelector("[data-cancel]").addEventListener("click", render);
      li.querySelector("[data-save]").addEventListener("click", async () => {
        const r = await api(`/api/carts/${c.id}/assign`, { owner: li.querySelector("[data-owner]").value, courses: picked(li, "edit") });
        if (!r.ok) return toast(r.msg, true);
        toast("Saved: the cart gets them at its next check");
        render();
      });
    });
  });
};

// ---- one course -------------------------------------------------------------------------------
const TABS = [["preview", "Preview", ICON.preview], ["scorecard", "Scorecard", ICON.card],
  ["nogo", "Map edits", ICON.nogo], ["manage", "Manage", ICON.gear]];

const coursePage = async (id, tab) => {
  const d = await api(`/api/courses/${id}`);
  main.replaceChildren(h(`
    <div class="pagehead course">
      <div><a href="#/" class="crumb">← Course library</a><h1>${esc(d.name)}</h1>
        <p class="muted">${d.holes} holes${d.par ? ` · par ${d.par}` : ""} · ${esc(d.id)}${d.built ? ` · built ${esc(d.built)}` : ""}</p></div>
    </div>
    <div id="busy" class="panel running" ${d.busy ? "" : "hidden"}>⏳ Updating this course (rebuilding the map and cart routes)… the page refreshes when it's done.</div>
    <nav class="tabs">${TABS.map(([k, t, i]) => `<a href="#/course/${id}/${k}" class="${k === tab ? "on" : ""}">${i}${t}</a>`).join("")}</nav>
    <div id="tab"></div>`));
  if (d.busy) watchBusy(id);
  const pages = { preview: previewTab, scorecard: scorecardTab, nogo: nogoTab, manage: manageTab };
  await (pages[tab] || previewTab)(d);
};

const watchBusy = (id) => every(async () => {
  const d = await api(`/api/courses/${id}`);
  if (d.busy) return;
  stopTimers();
  const last = d.last_update;
  if (last && last.status === "failed") toast(`Update failed: ${last.error}. See Add a course → Builds and updates for the log.`, true);
  else toast("Course updated");
  if (!leaveGuard || !leaveGuard()) render();
}, 3000);

const mapPane = (d, extra = "") => h(`
  <div class="mapwrap">
    <canvas id="map"></canvas>
    <div class="maptools">
      <button data-z="1.4" title="Zoom in">+</button><button data-z="0.7" title="Zoom out">−</button>
    </div>
    <div class="legend">
      <label><input type="checkbox" data-l="aerial"> Aerial</label>
      <label><input type="checkbox" data-l="shapes"> Map</label>
      <label><input type="checkbox" data-l="routes"> Cart routes</label>
      <label><input type="checkbox" data-l="keepout"> Cart keep-out</label>
      <label><input type="checkbox" data-l="nogo"> Drawn areas</label>
      ${extra}
    </div>
  </div>`);

const wireMap = (d, root) => {
  const m = makeMap(root.querySelector("#map"), d, `/api/courses/${d.id}`);
  root.querySelectorAll("[data-l]").forEach((cb) => {
    cb.checked = m.layers[cb.dataset.l];
    if (cb.dataset.l === "keepout" && !d.grid) { cb.disabled = true; cb.parentElement.title = "No cart routes built yet"; }
    cb.addEventListener("change", () => { m.layers[cb.dataset.l] = cb.checked; m.draw(); });
  });
  root.querySelectorAll("[data-z]").forEach((b) => b.addEventListener("click", () => m.zoom(+b.dataset.z)));
  m.zones = (d.config.nogo || []).map((z) => ({ ...z }));
  curMap = m;
  return m;
};

// ---- preview -------------------------------------------------------------------------------------
const previewTab = (d) => {
  const holes = d.course.holes;
  const sc = d.scorecard || {};
  const tees = sc.tees || [];
  let cur = 0;
  $("tab").replaceChildren(h(`
    <div class="split">
      <div id="mapHost"></div>
      <aside class="panel side">
        <div class="holegrid">${holes.map((x, i) => `<button data-i="${i}">${x.no}</button>`).join("")}<button data-i="-1" class="allbtn">All</button></div>
        <div id="holeInfo"></div>
        <div class="row nav2"><button id="prev" class="quiet">← Prev</button><button id="next" class="quiet">Next →</button></div>
        <p class="muted small">Arrow keys move between holes. Drag to pan, scroll to zoom.</p>
      </aside>
    </div>`));
  const host = $("mapHost");
  host.append(mapPane(d));
  const m = wireMap(d, host);
  // cart stops: where the cart waits at each tee ("tee:N") and beside each green
  // before the next hole ("green:N"); hand-set ones override the worked-out ones
  const saved = { ...(d.config.stops || {}) };
  const edits = { ...saved };
  let picking = null;
  const dirty = () => JSON.stringify(Object.entries(edits).sort()) !== JSON.stringify(Object.entries(saved).sort());
  // cart routes drawn by hand ({route id: [[lat, lon]]}): each replaces the
  // planned route for its leg, approved, so the cart drives it
  const rSaved = Object.fromEntries(Object.entries(d.config.routes || {}).map(([id, r]) => [id, r.pts]));
  const rEdits = { ...rSaved };
  // {id, leg, pts, marks: [point count after each click], chain: legs still to draw ("Draw whole hole")}
  let drawing = null;
  const rDirty = () => Object.keys({ ...rSaved, ...rEdits }).some((id) => rEdits[id] !== rSaved[id]);
  leaveGuard = () => dirty() || rDirty() || !!drawing;
  const stopPos = (key) => edits[key] || d.stops[key];
  const markStops = () => {
    const keys = new Set([...Object.keys(d.stops), ...Object.keys(edits)]);
    m.stops = [...keys].map((key) => ({ p: stopPos(key), kind: key.split(":")[0], hand: key in edits, on: key === picking }))
      .filter((st) => st.p)
      .sort((a, b) => (a.kind === "aim" ? 0 : 1) - (b.kind === "aim" ? 0 : 1));  // tee/green stops on top
    host.querySelector("canvas").classList.toggle("drawing", !!picking || !!drawing);
    m.draw();
  };
  const syncRoutes = () => {
    const E = { ...rEdits };
    Object.keys(rSaved).forEach((id) => { if (!(id in rEdits)) E[id] = null; });  // back to planned: hide the old one
    // while drawing, hide the planned (or old) line of this leg and of the hole's legs still to come
    if (drawing) [drawing.leg, ...drawing.chain].forEach((g) => { E[g.id] = null; });
    m.routeEdits = E;
    m.selRoute = drawing ? drawing.id : null;
    m.draft = drawing ? drawing.pts : null;
    m.draftLine = true;
    m.draftColor = "#ffffff";
    m.hover = null;
    markStops();
  };
  const nextNo = (no) => holes[(holes.findIndex((x) => x.no === no) + 1) % holes.length].no;
  const stopBox = (no) => {
    if (no == null || !$("stopBox")) return;
    if (!d.config.bbox) {
      $("stopBox").innerHTML = '<p class="muted small">Cart stops can only be set on courses built from OpenStreetMap.</p>';
      return;
    }
    const row = (key, label) => `<div class="stoprow ${picking === key ? "picking" : ""}">
        <i class="stopdot">${key[0].toUpperCase()}</i>
        <div class="grow"><b>${label}</b><div class="small muted">${picking === key ? "Click the map where the cart should wait"
          : key in edits ? "Set by hand" : stopPos(key) ? "Automatic" : "None: no route"}</div></div>
        <button class="small ${picking === key ? "primary" : "quiet"}" data-set="${key}">${picking === key ? "Cancel" : "Set"}</button>
        <button class="small quiet" data-auto="${key}" ${key in edits ? "" : "disabled"} title="Go back to the worked-out stop">Auto</button>
      </div>`;
    $("stopBox").innerHTML = `<h3>Cart stops</h3>
      ${row(`tee:${no}`, "Tee stop")}
      ${row(`green:${no}`, `Green stop (before hole ${nextNo(no)})`)}
      ${dirty() ? `<div class="row stopsave"><button id="stopRevert" class="quiet small">Revert</button>
        <button id="stopSave" class="primary small" ${d.busy ? "disabled" : ""}>Save stops and rebuild routes</button></div>
        <p class="small warn">Unsaved stop changes (all holes).</p>` : ""}`;
    $("stopBox").querySelectorAll("[data-set]").forEach((b) => b.addEventListener("click", () => {
      picking = picking === b.dataset.set ? null : b.dataset.set;
      drawing = null;
      stopBox(no);
      syncRoutes();
    }));
    $("stopBox").querySelectorAll("[data-auto]").forEach((b) => b.addEventListener("click", () => {
      delete edits[b.dataset.auto];
      picking = null;
      stopBox(no);
      markStops();
    }));
    const save = $("stopSave");
    if (save) save.addEventListener("click", async () => {
      save.disabled = true;
      try {
        const r = await api(`/api/courses/${d.id}/stops`, { stops: edits });
        if (!r.ok) { toast(r.msg, true); save.disabled = false; return; }
        Object.keys(saved).forEach((k) => delete saved[k]);
        Object.assign(saved, edits);
        toast("Stops saved: rebuilding the cart routes…");
        render();
      } catch (e) { toast(e.message, true); save.disabled = false; }
    });
    const rev = $("stopRevert");
    if (rev) rev.addEventListener("click", () => {
      Object.keys(edits).forEach((k) => delete edits[k]);
      Object.assign(edits, saved);
      picking = null;
      stopBox(no);
      markStops();
    });
    routeBox(no);
  };

  // ---- cart routes drawn by hand: one leg at a time, from its stop to the next
  const legName = (g) => {
    const f = (key) => {
      const [kind, hole, t] = key.split(":");
      return kind === "aim" ? `Target ${t}` : kind === "green" ? "Green" : +hole === g.hole ? "Tee" : `Hole ${hole} tee`;
    };
    return `${f(g.from)} → ${f(g.to)}`;
  };
  const routeBox = (no) => {
    const box = $("routeBox");
    if (no == null || !box) return;
    const legs = (d.legs || []).filter((g) => g.hole === no);
    if (!d.config.bbox || !legs.length) { box.innerHTML = ""; return; }
    const built = (id) => d.routes.find((r) => r.id === id);
    const drawable = (g) => d.stops[g.from] && d.stops[g.to];
    const state = (g) => {
      const r = built(g.id), fl = r && r.flags.length ? ` · <span class="warn">${esc(r.flags.join("; "))}</span>` : "";
      if (drawing && drawing.id === g.id) return "Click along the way the cart should go (clicks on a path follow it), then click the end stop or <b>Finish</b>.";
      if (drawing && drawing.chain.includes(g)) return "Drawn next";
      if (g.id in rEdits) return rEdits[g.id] === rSaved[g.id] ? `Drawn by hand${fl}` : "Drawn by hand (not saved)";
      if (g.id in rSaved) return "Back to planned (not saved)";
      if (!d.stops[g.from] || !d.stops[g.to]) return "No stop to draw from";
      return r ? `Planned${fl}` : '<span class="bad">No route: draw one</span>';
    };
    const row = (g) => {
      const on = drawing && drawing.id === g.id;
      const can = drawable(g) && !dirty() && !d.busy;
      return `<div class="stoprow ${on ? "picking" : ""}">
        <div class="grow"><b>${legName(g)}</b><div class="small muted">${state(g)}</div></div>
        ${on ? `<button class="small quiet" data-undo ${drawing.marks.length > 1 ? "" : "disabled"}>Undo</button>
          <button class="small primary" data-finish>Finish</button>
          ${drawing.chain.length ? '<button class="small quiet" data-skip title="Leave this leg as it was and draw the next">Skip</button>' : ""}
          <button class="small quiet" data-cancel title="Stop drawing this leg (legs already finished stay drawn, not saved)">Cancel</button>`
        : `<button class="small quiet" data-draw="${g.id}" ${can && !drawing ? "" : "disabled"}
            title="${dirty() ? "Save the stop changes first" : "Draw this route by hand"}">Draw</button>
          <button class="small quiet" data-plan="${g.id}" ${g.id in rEdits && !drawing ? "" : "disabled"} title="Go back to the planned route">Auto</button>`}
      </div>`;
    };
    const canAll = !drawing && !dirty() && !d.busy && legs.some(drawable);
    const anyHand = legs.some((g) => g.id in rEdits);
    box.innerHTML = `<h3>Cart routes</h3>
      <p class="small muted">A route drawn by hand replaces the planned one, and the cart drives it.</p>
      <div class="row wholehole">
        <button class="small" id="drawHole" ${canAll ? "" : "disabled"}
          title="${dirty() ? "Save the stop changes first" : "Hide this hole's planned routes and draw them all, one leg after the other"}">Draw whole hole</button>
        <button class="small quiet" id="autoHole" ${anyHand && !drawing ? "" : "disabled"}
          title="Throw away this hole's hand-drawn routes: the planner works them out again on save">Auto whole hole</button>
      </div>
      ${legs.map(row).join("")}
      ${rDirty() ? `<div class="row stopsave"><button id="routeRevert" class="quiet small">Revert</button>
        <button id="routeSave" class="primary small" ${d.busy || drawing ? "disabled" : ""}>Save routes and rebuild</button></div>
        <p class="small warn">Unsaved route changes (all holes).</p>` : ""}`;
    const redo = () => { routeBox(no); syncRoutes(); };
    const start = (list) => {
      picking = null;
      startLeg(list[0], list.slice(1));
      stopBox(no);
      syncRoutes();
    };
    box.querySelectorAll("[data-draw]").forEach((b) => b.addEventListener("click", () => start([legs.find((x) => x.id === b.dataset.draw)])));
    $("drawHole").addEventListener("click", () => start(legs.filter(drawable)));
    $("autoHole").addEventListener("click", () => { legs.forEach((g) => delete rEdits[g.id]); redo(); });
    box.querySelectorAll("[data-plan]").forEach((b) => b.addEventListener("click", () => { delete rEdits[b.dataset.plan]; redo(); }));
    const q = (sel) => box.querySelector(sel);
    if (q("[data-skip]")) q("[data-skip]").addEventListener("click", () => { startLeg(drawing.chain[0], drawing.chain.slice(1)); redo(); });
    if (q("[data-undo]")) q("[data-undo]").addEventListener("click", () => {
      drawing.marks.pop();
      drawing.pts = drawing.pts.slice(0, drawing.marks[drawing.marks.length - 1]);
      redo();
    });
    if (q("[data-finish]")) q("[data-finish]").addEventListener("click", () => finishRoute());
    if (q("[data-cancel]")) q("[data-cancel]").addEventListener("click", () => { drawing = null; redo(); });
    if ($("routeRevert")) $("routeRevert").addEventListener("click", () => {
      Object.keys(rEdits).forEach((k) => delete rEdits[k]);
      Object.assign(rEdits, rSaved);
      drawing = null;
      redo();
    });
    const save = $("routeSave");
    if (save) save.addEventListener("click", async () => {
      save.disabled = true;
      try {
        const r = await api(`/api/courses/${d.id}/routes`, { routes: rEdits });
        if (!r.ok) { toast(r.msg, true); save.disabled = false; return; }
        Object.keys(rSaved).forEach((k) => delete rSaved[k]);
        Object.assign(rSaved, rEdits);
        toast("Routes saved: rebuilding the cart routes…");
        render();
      } catch (e) { toast(e.message, true); save.disabled = false; }
    });
  };
  // a click on a cart path continues along the path from the last point, if that's on one too
  const addPoint = (p) => {
    const sp = m.snap(p), last = drawing.pts[drawing.pts.length - 1];
    const along = sp && m.pathBetween(last, sp);
    drawing.pts = drawing.pts.concat(along ? along.slice(1) : [sp || p]);
    drawing.marks.push(drawing.pts.length);
  };
  const startLeg = (g, chain) => { drawing = { id: g.id, leg: g, pts: [d.stops[g.from]], marks: [1], chain }; };
  // a leg is done; "Draw whole hole" goes straight on to the next one, from the stop just reached
  const finishRoute = () => {
    const end = d.stops[drawing.leg.to], last = drawing.pts[drawing.pts.length - 1];
    const along = m.pathBetween(last, end);
    rEdits[drawing.id] = drawing.pts.concat(along ? along.slice(1, -1) : [], [end]);
    const chain = drawing.chain;
    drawing = null;
    if (chain.length) startLeg(chain[0], chain.slice(1));
    routeBox(holes[cur].no);
    syncRoutes();
  };

  m.onClick = (p, e) => {
    if (drawing) {
      const end = m.screenOf(d.stops[drawing.leg.to]);
      if (Math.hypot(end.x - e.offsetX, end.y - e.offsetY) <= 14) finishRoute();
      else { addPoint(p); routeBox(holes[cur].no); syncRoutes(); }
      return;
    }
    if (!picking) return;
    edits[picking] = p;
    picking = null;
    stopBox(cur < 0 ? null : holes[cur].no);
    markStops();
  };
  // par / stroke index for hole i: the card's course-wide row, else the map's,
  // else the tees' own rows (the same number, or a range when they differ)
  const fact = (key, i) => {
    const one = (sc[key] && sc[key][i]) || holes[i][key];
    if (one) return { v: one, byTee: false };
    const vals = [...new Set(tees.filter((t) => t[key] && t[key][i]).map((t) => t[key][i]))];
    if (!vals.length) return { v: null, byTee: false };
    return { v: vals.length === 1 ? vals[0] : `${Math.min(...vals)}–${Math.max(...vals)}`, byTee: true };
  };

  const show = (i) => {
    cur = i;
    picking = null;
    drawing = null;
    syncRoutes();
    document.querySelectorAll(".holegrid button").forEach((b) => b.classList.toggle("on", +b.dataset.i === i));
    if (i < 0) {
      m.showAll();
      const total = holes.reduce((s, x) => s + (x.yards || 0), 0);
      $("holeInfo").innerHTML = `<h2>Whole course</h2>
        <dl class="facts"><dt>Holes</dt><dd>${holes.length}</dd><dt>Par</dt><dd>${d.par || "—"}</dd>
        <dt>Map length</dt><dd>${total.toLocaleString()} yd</dd><dt>Keep-out areas</dt><dd>${(d.config.nogo || []).length}</dd><dt>Drawn paths</dt><dd>${(d.config.paths || []).length}</dd></dl>
        ${checklist(d.checks)}`;
      return;
    }
    const x = holes[i];
    m.showHole(x.no);
    const issues = [];
    const par = fact("par", i), si = fact("hcp", i);
    if (!par.v) issues.push("No par: add it on the Scorecard tab");
    if (!x.tees || !x.tees.length) issues.push("No tee box mapped (measured from the start of the hole line)");
    if (!si.v) issues.push("No stroke index");
    const routes = d.routes.filter((r) => r.hole === x.no);
    const flagged = routes.filter((r) => r.flags.length);
    $("holeInfo").innerHTML = `
      <h2>Hole ${x.no}</h2>
      <div class="bigfacts"><div><b>${par.v || "?"}</b><span>par${par.byTee ? " (by tee)" : ""}</span></div>
        <div><b>${si.v || "—"}</b><span>stroke index${si.byTee ? " (by tee)" : ""}</span></div>
        <div><b>${x.yards || "?"}</b><span>yd (map)</span></div></div>
      <div id="stopBox"></div>
      <div id="routeBox"></div>
      ${tees.length ? `<table class="tees"><tbody>${tees.map((t) => `<tr><td><i class="sw" style="background:${esc(t.color || "#ccc")}"></i>${esc(t.name)}</td>
        <td>${t.yards[i]} yd</td><td class="muted">${t.par ? `par ${t.par[i]}` : ""}${t.hcp ? ` · SI ${t.hcp[i]}` : ""}</td></tr>`).join("")}</tbody></table>`
        : '<p class="muted small">No scorecard yet: yards come from the map.</p>'}
      <p class="small muted">${routes.length} cart route${routes.length === 1 ? "" : "s"}${flagged.length ? ` · <span class="warn">${flagged.length} flagged</span>` : ""}</p>
      ${flagged.map((r) => `<p class="small warn">• ${esc(r.flags.join("; "))}</p>`).join("")}
      ${issues.map((t) => `<p class="small bad">• ${esc(t)}</p>`).join("")}`;
    stopBox(x.no);
  };
  document.querySelectorAll(".holegrid button").forEach((b) => b.addEventListener("click", () => show(+b.dataset.i)));
  const step = (k) => show(cur < 0 ? (k > 0 ? 0 : holes.length - 1) : (cur + k + holes.length) % holes.length);
  $("prev").addEventListener("click", () => step(-1));
  $("next").addEventListener("click", () => step(1));
  document.onkeydown = (e) => {
    if (e.target.matches("input, textarea")) return;
    if (e.key === "Escape" && (picking || drawing)) { picking = null; drawing = null; stopBox(holes[cur].no); syncRoutes(); }
    if (e.key === "ArrowRight") step(1);
    if (e.key === "ArrowLeft") step(-1);
  };
  m.layers.keepout = false;
  requestAnimationFrame(() => show(0));
};

const checklist = (checks) => `<ul class="checks">${checks.map((c) =>
  `<li class="${c.ok ? "good" : "warn"}"><span>${c.ok ? "✓" : "!"}</span>${esc(c.text)}</li>`).join("")}</ul>`;

// ---- scorecard ------------------------------------------------------------------------------------
const TEE_COLORS = { black: "#222222", blue: "#2f6fe0", white: "#ffffff", gold: "#d4a017", yellow: "#f2d21b",
  red: "#d93a3a", green: "#2e9b4f", silver: "#b8bec7", orange: "#f08a24", purple: "#7d4fc9" };

const scorecardTab = (d) => {
  const holes = d.course.holes, n = holes.length;
  const src = d.scorecard || {};
  const copy = (a) => (Array.isArray(a) ? a.slice() : null);
  // the model the table edits; per-hole arrays may hold nulls while editing
  const card = {
    tees: (src.tees || []).map((t) => ({ ...t, yards: copy(t.yards), par: copy(t.par), hcp: copy(t.hcp), own: !!(t.par || t.hcp) })),
    par: copy(src.par) || holes.map((x) => x.par || null),
    hcp: copy(src.hcp) || (holes.every((x) => x.hcp) ? holes.map((x) => x.hcp) : Array(n).fill(null)),
    default_tee: src.default_tee || "",
  };
  let parFromMap = !src.par;
  let dirty = false;
  leaveGuard = () => dirty;
  let photo = d.photos[d.photos.length - 1] || null;

  $("tab").replaceChildren(h(`
    <div class="cols card2">
      <section class="panel photos">
        <h2>Scorecard photos</h2>
        <p class="muted small">Kept on this site for reference only; they don't go to the cart.</p>
        <div class="viewer" id="viewer"></div>
        <div class="thumbs" id="thumbs"></div>
        <label class="drop" id="photoDrop"><input type="file" id="photoFile" accept="image/jpeg,image/png,image/webp" multiple hidden>
          <span>Drop photos here, or <u>choose files</u></span></label>
        <div id="reader" class="reader"></div>
      </section>
      <section class="panel">
        <div class="row between"><h2>Scorecard</h2>
          <div class="row"><button id="revert" class="quiet">Revert</button><button id="save" class="primary">Save scorecard</button></div></div>
        <p class="muted small">Real card values win over the map. Tees run back to front. Leave a tee's own par / stroke index off unless they differ from the course's.</p>
        <div id="teeList"></div>
        <button id="addTee" class="quiet small">${ICON.plus} Add a tee</button>
        <div class="tablewrap"><table class="sc" id="sc"></table></div>
        <p id="scMsg" class="small"></p>
      </section>
    </div>`));

  // photos
  const showPhotos = () => {
    $("viewer").innerHTML = photo ? `<a href="/api/courses/${d.id}/photos/${encodeURIComponent(photo)}" target="_blank" title="Open full size">
      <img src="/api/courses/${d.id}/photos/${encodeURIComponent(photo)}" alt="Scorecard photo"></a>
      <button class="quiet small" id="delPhoto">Delete this photo</button>` : '<div class="muted empty">No photos yet</div>';
    $("thumbs").replaceChildren(...d.photos.map((p) => {
      const b = h(`<button class="${p === photo ? "on" : ""}"><img src="/api/courses/${d.id}/photos/${encodeURIComponent(p)}" alt=""></button>`);
      b.firstChild.addEventListener("click", () => { photo = p; showPhotos(); });
      return b;
    }));
    const del = $("delPhoto");
    if (del) del.addEventListener("click", async () => {
      if (!confirm("Delete this photo?")) return;
      const r = await api(`/api/courses/${d.id}/photos/delete`, { name: photo });
      if (!r.ok) return toast(r.msg, true);
      d.photos = r.msg;
      photo = d.photos[d.photos.length - 1] || null;
      showPhotos();
      reader();
    });
  };
  const upload = async (files) => {
    for (const f of files) {
      toast(`Uploading ${f.name}…`);
      try {
        const r = await api(`/api/courses/${d.id}/photos?name=${encodeURIComponent(f.name)}`, f, f.type || "application/octet-stream");
        if (!r.ok) { toast(r.msg, true); continue; }
        d.photos = r.msg;
        photo = d.photos[d.photos.length - 1];
      } catch (e) { toast(e.message, true); }
    }
    showPhotos();
    reader();
    toast("Photos saved");
  };
  $("photoFile").addEventListener("change", (e) => upload([...e.target.files]));

  // read the card from the photos with Claude; the result fills the grid unsaved
  const reader = () => {
    const cr = d.card_reader || {};
    if (!cr.ok) {
      $("reader").innerHTML = `<p class="muted small">To read cards from photos automatically: ${esc(cr.why)}.</p>`;
      return;
    }
    $("reader").innerHTML = `<button id="readBtn" class="primary wide" ${d.photos.length ? "" : "disabled"}>${ICON.scan} Read from photos</button>
      <p class="muted small">Claude reads tees, yards, par, stroke index, rating and slope from ${d.photos.length > 1 ? `all ${d.photos.length} photos` : "the photo"} into the grid,
        for you to check before saving. Takes up to a minute; the photos are sent to Anthropic.</p>`;
    $("readBtn").addEventListener("click", readCard);
  };
  const readCard = async () => {
    if ((dirty || card.tees.length) && !confirm("Replace what's in the grid with what's read from the photos? Nothing is saved until you press Save.")) return;
    const btn = $("readBtn");
    btn.disabled = true;
    btn.innerHTML = '<span class="spin"></span> Reading the card…';
    try {
      const r = await api(`/api/courses/${d.id}/read-card`, { photos: d.photos });
      if (!r.ok) { toast(r.msg, true); return; }
      const c = r.msg;
      card.tees = c.tees.map((t) => {
        const named = TEE_COLORS[t.name.trim().toLowerCase()];
        return { ...t, color: t.color || named || "#cccccc", colorSet: !!t.color, own: !!(t.par || t.hcp) };
      });
      if (c.par) { card.par = c.par; parFromMap = false; }
      if (c.hcp) card.hcp = c.hcp;
      if (!card.tees.some((t) => t.name === card.default_tee)) card.default_tee = "";
      touch();
      teeList();
      table();
      const nbad = check();
      $("scMsg").innerHTML = `<b>Read from the photo${d.photos.length > 1 ? "s" : ""}: check every number against the card before saving.</b>
        ${nbad ? ` ${nbad} box${nbad > 1 ? "es" : ""} couldn't be read (red).` : ""}
        ${c.holes_on_card && c.holes_on_card !== n ? ` The card shows ${c.holes_on_card} holes; the map has ${n}.` : ""}
        ${c.notes ? `<br>Notes: ${esc(c.notes)}` : ""}`;
      $("scMsg").className = "small warn";
      toast("Card read: check it, then save");
    } catch (e) { toast(e.message, true); }
    finally { reader(); }
  };
  const drop = $("photoDrop");
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => { e.preventDefault(); drop.classList.remove("over"); upload([...e.dataTransfer.files]); });
  showPhotos();
  reader();

  // tees list
  const touch = () => { dirty = true; $("scMsg").textContent = "Unsaved changes"; $("scMsg").className = "small warn"; };
  const teeList = () => {
    $("teeList").replaceChildren(...card.tees.map((t, k) => {
      const row = h(`<div class="teerow">
        <input type="color" value="${esc(t.color || "#cccccc")}" title="Colour">
        <input class="tname" value="${esc(t.name || "")}" placeholder="Name" maxlength="20">
        <label>Rating <input class="num" data-f="rating" value="${t.rating ?? ""}" inputmode="decimal" placeholder="—"></label>
        <label>Slope <input class="num" data-f="slope" value="${t.slope ?? ""}" inputmode="numeric" placeholder="—"></label>
        <label title="Picked until the golfer chooses"><input type="radio" name="deftee" ${card.default_tee && card.default_tee === t.name ? "checked" : ""}> Default</label>
        <label title="This tee has its own par and stroke index"><input type="checkbox" class="own" ${t.own ? "checked" : ""}> Own par/SI</label>
        <span class="grow"></span>
        <button class="icon" data-mv="-1" title="Move back" ${k ? "" : "disabled"}>↑</button>
        <button class="icon" data-mv="1" title="Move forward" ${k < card.tees.length - 1 ? "" : "disabled"}>↓</button>
        <button class="icon del" title="Remove tee">✕</button></div>`).firstChild;
      const [color, name] = row.querySelectorAll("input");
      color.addEventListener("input", () => { t.color = color.value; touch(); table(); });
      name.addEventListener("input", () => {
        const was = t.name;
        t.name = name.value;
        if (card.default_tee === was) card.default_tee = t.name;
        if (!t.colorSet && TEE_COLORS[t.name.trim().toLowerCase()]) { t.color = TEE_COLORS[t.name.trim().toLowerCase()]; color.value = t.color; }
        touch();
        table();
      });
      color.addEventListener("change", () => { t.colorSet = true; });
      row.querySelectorAll("[data-f]").forEach((inp) => inp.addEventListener("input", () => {
        const v = inp.value.trim();
        t[inp.dataset.f] = v === "" ? null : Number(v);
        touch();
      }));
      row.querySelector("[type=radio]").addEventListener("change", () => { card.default_tee = t.name; touch(); });
      row.querySelector(".own").addEventListener("change", (e) => {
        t.own = e.target.checked;
        if (t.own) { t.par = t.par || card.par.slice(); t.hcp = t.hcp || card.hcp.slice(); }
        touch();
        table();
      });
      row.querySelectorAll("[data-mv]").forEach((b) => b.addEventListener("click", () => {
        const j = k + +b.dataset.mv;
        [card.tees[k], card.tees[j]] = [card.tees[j], card.tees[k]];
        touch(); teeList(); table();
      }));
      row.querySelector(".del").addEventListener("click", () => {
        if (!confirm(`Remove the ${t.name || "unnamed"} tee?`)) return;
        card.tees.splice(k, 1);
        if (card.default_tee === t.name) card.default_tee = "";
        touch(); teeList(); table();
      });
      return row;
    }));
  };
  $("addTee").addEventListener("click", () => {
    card.tees.push({ name: "", color: "#cccccc", rating: null, slope: null, yards: Array(n).fill(null), par: null, hcp: null, own: false });
    touch(); teeList(); table();
    $("teeList").lastChild.querySelector(".tname").focus();
  });

  // the hole-by-hole table
  const sum = (a, i0, i1) => a.slice(i0, i1).reduce((s, x) => s + (Number(x) || 0), 0);
  const split = n === 18;
  const rows = () => {
    const r = [{ key: "par", label: parFromMap ? "Par <small>(map)</small>" : "Par", arr: card.par, total: true }];
    r.push({ key: "hcp", label: "Stroke index", arr: card.hcp });
    card.tees.forEach((t, k) => {
      r.push({ key: `y${k}`, label: `<i class="sw" style="background:${esc(t.color || "#ccc")}"></i>${esc(t.name || "Tee " + (k + 1))}`, arr: t.yards, total: true, tee: true });
      if (t.own) {
        // a tee may have its own stroke index but not its own par (or the
        // other way round): an all-blank row is left out when saving
        t.par = t.par || Array(n).fill(null);
        t.hcp = t.hcp || Array(n).fill(null);
        r.push({ key: `p${k}`, label: `↳ par`, arr: t.par, total: true, sub: true });
        r.push({ key: `h${k}`, label: `↳ stroke idx`, arr: t.hcp, sub: true });
      }
    });
    return r;
  };
  const tot = (row) => (split ? [sum(row.arr, 0, 9), sum(row.arr, 9, 18), sum(row.arr, 0, 18)] : [sum(row.arr, 0, n)]);
  const table = () => {
    const nums = holes.map((x) => x.no);
    const head = split ? [...nums.slice(0, 9), "Out", ...nums.slice(9), "In", "Tot"] : [...nums, "Tot"];
    const cells = (row) => {
      const c = row.arr.map((v, i) => `<td><input data-r="${row.key}" data-i="${i}" value="${v ?? ""}" inputmode="numeric"></td>`);
      const t = row.total ? tot(row).map((x) => `<td class="tot">${x || ""}</td>`) : (split ? ["<td></td>", "<td></td>", "<td></td>"] : ["<td></td>"]);
      return split ? [...c.slice(0, 9), t[0], ...c.slice(9), t[1], t[2]] : [...c, t[0]];
    };
    $("sc").innerHTML = `<thead><tr><th>Hole</th>${head.map((x) => `<th>${x}</th>`).join("")}</tr></thead>
      <tbody>${rows().map((row) => `<tr class="${row.tee ? "tee" : ""} ${row.sub ? "sub" : ""}" data-row="${row.key}"><th>${row.label}</th>${cells(row).join("")}</tr>`).join("")}</tbody>`;
  };
  const arrOf = (key) => {
    if (key === "par") return card.par;
    if (key === "hcp") return card.hcp;
    const t = card.tees[+key.slice(1)];
    return { y: t.yards, p: t.par, h: t.hcp }[key[0]];
  };
  $("sc").addEventListener("input", (e) => {
    const inp = e.target;
    if (!inp.dataset.r) return;
    const v = inp.value.replace(/\D/g, "");
    if (v !== inp.value) inp.value = v;
    const arr = arrOf(inp.dataset.r);
    arr[+inp.dataset.i] = v === "" ? null : +v;
    inp.classList.remove("bad");
    touch();
    const tr = inp.closest("tr");
    const row = rows().find((r) => r.key === tr.dataset.row);
    if (row && row.total) tr.querySelectorAll(".tot").forEach((td, k) => { td.textContent = tot(row)[k] || ""; });
  });
  // Enter / arrow keys move along the row like a spreadsheet
  $("sc").addEventListener("keydown", (e) => {
    const inp = e.target;
    if (!inp.dataset.r) return;
    const all = [...$("sc").querySelectorAll("input")];
    const k = all.indexOf(inp);
    const per = n;
    const go = { Enter: 1, ArrowRight: 1, ArrowLeft: -1, ArrowDown: per, ArrowUp: -per }[e.key];
    if (go === undefined || ((e.key === "ArrowRight" || e.key === "ArrowLeft") && inp.selectionStart !== inp.selectionEnd)) return;
    const nx = all[k + go];
    if (nx) { e.preventDefault(); nx.focus(); nx.select(); }
  });
  $("sc").addEventListener("focusin", (e) => { if (e.target.select) e.target.select(); });

  const check = () => {
    $("sc").querySelectorAll("input.bad").forEach((x) => x.classList.remove("bad"));
    const bad = [];
    const need = (key, arr, lo, hi, all) => {
      if (!arr) return;
      const filled = arr.filter((x) => x != null).length;
      if (!filled && !all) return;
      arr.forEach((x, i) => {
        if (x == null || x < lo || x > hi) bad.push([key, i]);
      });
    };
    need("par", card.par, 3, 6);
    need("hcp", card.hcp, 1, Math.max(n, 18));
    card.tees.forEach((t, k) => {
      need(`y${k}`, t.yards, 30, 999, true);
      if (t.own) { need(`p${k}`, t.par, 3, 6); need(`h${k}`, t.hcp, 1, Math.max(n, 18)); }
    });
    bad.forEach(([key, i]) => {
      const inp = $("sc").querySelector(`[data-r="${key}"][data-i="${i}"]`);
      if (inp) inp.classList.add("bad");
    });
    return bad.length;
  };
  const full = (a) => (a && a.some((x) => x != null) ? a : null);

  $("save").addEventListener("click", async () => {
    if (card.tees.some((t) => !t.name || !t.name.trim())) return toast("Give every tee a name", true);
    const nbad = check();
    if (nbad) { $("scMsg").textContent = `${nbad} box${nbad > 1 ? "es" : ""} empty or out of range (marked red). Par 3–6, stroke index 1–${Math.max(n, 18)}, yards 30–999.`; $("scMsg").className = "small bad"; return; }
    const body = {
      tees: card.tees.map((t) => ({
        name: t.name.trim(), color: t.color, rating: t.rating ?? null, slope: t.slope ?? null, yards: t.yards,
        par: t.own ? full(t.par) : null, hcp: t.own ? full(t.hcp) : null,
      })),
      par: full(card.par), hcp: full(card.hcp), default_tee: card.default_tee || null,
    };
    try {
      const r = await api(`/api/courses/${d.id}/scorecard`, body);
      if (!r.ok) { $("scMsg").textContent = r.msg; $("scMsg").className = "small bad"; return; }
      dirty = false;
      toast("Scorecard saved");
      render();
    } catch (e) { toast(e.message, true); }
  });
  $("revert").addEventListener("click", () => { if (!dirty || confirm("Throw away your changes?")) { dirty = false; render(); } });

  teeList();
  table();
  if (parFromMap && card.par.some((x) => x != null)) {
    $("scMsg").textContent = "Par is filled in from the map: check it against the card.";
    $("scMsg").className = "small muted";
  }
};

// ---- keep-out areas ------------------------------------------------------------------------------
const nogoTab = (d) => {
  $("tab").replaceChildren(h(`
    <div class="split">
      <div id="mapHost"></div>
      <aside class="panel side">
        <h2>Map edits</h2>
        <p class="muted small">Fix what the map gets wrong for the cart. Saving rebuilds the course map and the cart routes on
          this PC (about a minute; no internet needed).</p>
        <div id="drawBox"></div>
        <h3 class="edhead"><i class="sw drawnpath"></i>Cart paths drawn by hand</h3>
        <p class="muted small">For paths missing from OpenStreetMap. Start and end on an existing path so they join
          (clicks within a few pixels of a path snap onto it). Routes follow them exactly, and the cart's map shows them.</p>
        <ul id="paths" class="list zones"></ul>
        <h3 class="edhead"><i class="sw nogo"></i>Keep-out areas</h3>
        <p class="muted small">Areas the cart must never drive into or plan a route through, on top of what the build found
          (greens, tees, bunkers, water, trees, steep ground, buildings, roads: turn on <b>Cart keep-out</b> to see them).
          They close cart paths too.</p>
        <ul id="zones" class="list zones"></ul>
        <div class="row"><button id="revert" class="quiet">Revert</button><button id="save" class="primary" disabled>Save and rebuild routes</button></div>
      </aside>
    </div>`));
  const host = $("mapHost");
  host.append(mapPane(d));
  const m = wireMap(d, host);
  m.drawn = (d.config.paths || []).map((z) => ({ ...z }));
  m.selectedPath = -1;
  m.layers.keepout = !!d.grid;
  m.layers.routes = false;
  host.querySelector('[data-l="keepout"]').checked = m.layers.keepout;
  host.querySelector('[data-l="routes"]').checked = false;
  let dirty = false;
  let mode = null;  // "area" or "path" while drawing
  leaveGuard = () => dirty || (m.draft && m.draft.length > 0);
  const touch = () => { dirty = true; $("save").disabled = !!d.busy; };
  const canvas = host.querySelector("canvas");

  const start = (what) => {
    mode = what;
    m.draft = [];
    m.draftLine = what === "path";
    m.selected = m.selectedPath = -1;
    drawBox(); lists(); m.draw();
  };
  const stop = () => { m.draft = null; mode = null; drawBox(); m.draw(); };
  const finish = () => {
    if (mode === "area") {
      if (!m.draft || m.draft.length < 3) return toast("An area needs at least 3 corners", true);
      m.zones.push({ name: `Area ${m.zones.length + 1}`, pts: m.draft });
      m.selected = m.zones.length - 1;
    } else {
      if (!m.draft || m.draft.length < 2) return toast("A path needs at least 2 points", true);
      m.drawn.push({ name: `Path ${m.drawn.length + 1}`, pts: m.draft });
      m.selectedPath = m.drawn.length - 1;
    }
    touch();
    stop();
    lists();
  };
  const drawBox = () => {
    canvas.classList.toggle("drawing", !!m.draft);
    if (!m.draft) {
      const off = d.config.bbox ? "" : "disabled";
      $("drawBox").innerHTML = `<div class="row drawbtns">
        <button id="drawPath" class="primary" ${off}>${ICON.plus} Draw a cart path</button>
        <button id="drawArea" class="quiet" ${off}>${ICON.plus} Draw a keep-out area</button></div>`;
      $("drawPath").addEventListener("click", () => start("path"));
      $("drawArea").addEventListener("click", () => start("area"));
      return;
    }
    const n = m.draft.length, path = mode === "path";
    $("drawBox").innerHTML = `<div class="drawing-help ${path ? "pathmode" : ""}">
      <b>Drawing a ${path ? "cart path" : "keep-out area"}: ${n} ${path ? "point" : "corner"}${n === 1 ? "" : "s"}</b>
      <p class="small">${path
        ? "Click along the real path, from where it leaves a mapped path to where it joins one. Press <b>Finish</b> (or Enter) at the end."
        : "Click the map at each corner. Click the first corner (white) or press <b>Finish</b> to close it."} Drag to pan while drawing.</p>
      <div class="row"><button id="fin" class="primary small">Finish</button><button id="undo" class="quiet small">Undo point</button><button id="cancel" class="quiet small">Cancel</button></div></div>`;
    $("fin").addEventListener("click", finish);
    $("undo").addEventListener("click", () => { m.draft.pop(); drawBox(); m.draw(); });
    $("cancel").addEventListener("click", stop);
  };
  m.onClick = (p, e) => {
    if (m.draft) {
      if (mode === "area" && m.draft.length >= 3) {
        const a = m.screenOf(m.draft[0]);
        if (Math.hypot(a.x - e.offsetX, a.y - e.offsetY) < 12) return finish();
      }
      m.draft.push(mode === "path" ? (m.snap(p) || p) : p);
      drawBox();
      m.draw();
      return;
    }
    // select the area under the click
    m.selected = m.zones.findIndex((z) => inside(p, z.pts));
    m.selectedPath = -1;
    lists();
    m.draw();
  };
  document.onkeydown = (e) => {
    if (!m.draft || e.target.matches("input, textarea")) return;
    if (e.key === "Escape") stop();
    if (e.key === "Backspace") { e.preventDefault(); m.draft.pop(); drawBox(); m.draw(); }
    if (e.key === "Enter") finish();
  };
  const listOf = (items, el, sel, setSel, what, unit, placeholder, swatch) => {
    $(el).replaceChildren(...(items.length ? items.map((z, i) => {
      const li = h(`<li class="${i === sel() ? "on" : ""}">
        <i class="sw ${swatch}"></i>
        <input class="grow" value="${esc(z.name)}" maxlength="60" placeholder="${placeholder}">
        <span class="muted small">${z.pts.length} ${unit}</span>
        <button class="icon" data-a="zoom" title="Show on map">${ICON.zoom}</button>
        <button class="icon del" data-a="del" title="Delete ${what}">✕</button></li>`).firstChild;
      li.querySelector("input").addEventListener("input", (e) => { z.name = e.target.value; touch(); m.draw(); });
      li.querySelector("input").addEventListener("focus", () => { setSel(i); m.draw(); });
      li.querySelector('[data-a="zoom"]').addEventListener("click", () => { setSel(i); lists(); m.zoomTo(z.pts); });
      li.querySelector('[data-a="del"]').addEventListener("click", () => {
        if (!confirm(`Delete "${z.name || `this ${what}`}"?`)) return;
        items.splice(i, 1);
        setSel(-1);
        touch(); lists(); m.draw();
      });
      return li;
    }) : [h(`<li class="muted small">No ${what}s drawn yet.</li>`)]));
  };
  const lists = () => {
    listOf(m.drawn, "paths", () => m.selectedPath, (i) => { m.selectedPath = i; m.selected = -1; },
      "path", "points", "Name (e.g. 11 green to 12 tee)", "drawnpath");
    listOf(m.zones, "zones", () => m.selected, (i) => { m.selected = i; m.selectedPath = -1; },
      "area", "corners", "Name (e.g. Pond bank by 7 green)", "nogo");
  };
  $("save").addEventListener("click", async () => {
    $("save").disabled = true;
    try {
      const r = await api(`/api/courses/${d.id}/nogo`, {
        zones: m.zones.map((z) => ({ name: z.name, pts: z.pts })),
        paths: m.drawn.map((z) => ({ name: z.name, pts: z.pts })),
      });
      if (!r.ok) { toast(r.msg, true); $("save").disabled = false; return; }
      dirty = false;
      toast("Saved: rebuilding the cart routes…");
      render();
    } catch (e) { toast(e.message, true); $("save").disabled = false; }
  });
  $("revert").addEventListener("click", () => { if (!dirty || confirm("Throw away your changes?")) { dirty = false; render(); } });
  if (!d.config.bbox) $("drawBox").before(h('<p class="bad small">This course has no course.json (it was not built from OpenStreetMap), so its map edits can\'t be rebuilt here.</p>'));
  drawBox();
  lists();
};

// point in polygon, lat/lon
const inside = (p, ring) => {
  let c = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const [yi, xi] = ring[i], [yj, xj] = ring[j];
    if ((yi > p[0]) !== (yj > p[0]) && p[1] < (xj - xi) * (p[0] - yi) / (yj - yi) + xi) c = !c;
  }
  return c;
};

// ---- manage ----------------------------------------------------------------------------------------
const manageTab = (d) => {
  const mt = d.meta || {};
  const pubd = mt.published;
  const osm = d.config.outline && /^(way|relation)\/\d+$/.test(d.config.outline) ? d.config.outline : null;
  $("tab").replaceChildren(h(`
    <div class="cols">
      <section class="panel">
        <h2>Details</h2>
        <label>Course name <input id="cname" value="${esc(d.name)}" maxlength="80" ${d.config.bbox ? "" : "disabled"}></label>
        <label>Notes <textarea id="notes" rows="5" maxlength="5000" placeholder="Anything the next person should know: contacts, what's been checked on site, quirks…">${esc(mt.notes || "")}</textarea></label>
        <div class="row"><button id="saveInfo" class="primary">Save</button><span id="infoMsg" class="small muted"></span></div>
        <dl class="facts">
          <dt>Course id</dt><dd><code>${esc(d.id)}</code></dd>
          <dt>Holes</dt><dd>${d.holes}${d.par ? `, par ${d.par}` : ""}</dd>
          <dt>Map built</dt><dd>${esc(d.built || "—")}${mt.built_by ? ` by ${esc(mt.built_by)}` : ""}</dd>
          <dt>Added</dt><dd>${esc(mt.added || "—")}${mt.added_by ? ` by ${esc(mt.added_by)}` : ""}${mt.source ? ` (${esc(mt.source)})` : ""}</dd>
          <dt>Last changed</dt><dd>${esc(mt.updated || "—")}${mt.updated_by ? ` by ${esc(mt.updated_by)}` : ""}</dd>
          ${osm ? `<dt>OpenStreetMap</dt><dd><a href="https://www.openstreetmap.org/${osm}" target="_blank" rel="noopener">${osm}</a></dd>` : ""}
          ${mt.to_repo ? `<dt>Copied to repo</dt><dd>${esc(mt.to_repo)} by ${esc(mt.to_repo_by)}</dd>` : ""}
        </dl>
      </section>
      <div>
        <section class="panel">
          <h2>What's in the course file</h2>
          ${checklist(d.checks)}
        </section>
        <section class="panel">
          <h2>Course file</h2>
          <p class="muted small">Everything the cart needs for this course, as one .zip.</p>
          <div class="row">
            <a class="btn primary" href="/api/courses/${d.id}/course.zip" download="${esc(d.id)}.zip">Download course file</a>
            <button id="toRepo" class="quiet">Copy into the repo</button>
          </div>
          <p class="muted small">Copy into the repo puts it in <code>courses/${esc(d.id)}/</code>; then commit and pack for the cart as usual.</p>
        </section>
        <section class="panel">
          <h2>${ICON.cart} Publish for carts</h2>
          <p class="muted small">Carts get the course as it was when it was last published, so edits only reach them after publishing again.
            Which carts get it: <a href="#/carts">Carts</a>.</p>
          <p class="small ${!pubd ? "muted" : mt.updated && mt.updated > when(pubd) ? "warn" : "muted"}">${!pubd ? "Not published yet."
            : `Published ${esc(when(pubd))}${mt.published_by ? ` by ${esc(mt.published_by)}` : ""}${mt.updated && mt.updated > when(pubd) ? ": changed since, publish again" : ""}`}</p>
          <div class="row"><button id="publish" class="${pubd ? "quiet" : "primary"}"${d.busy ? " disabled" : ""}>${pubd ? "Publish again" : "Publish"}</button></div>
        </section>
        <section class="panel danger">
          <h2>Delete this course</h2>
          <p class="small">Removes it from the library for everyone (a copy is kept in <code>builder/work/trash/</code>). Courses already on carts or in the repo are not touched.</p>
          <div class="row"><input id="delId" placeholder="Type ${esc(d.id)} to confirm"><button id="delBtn" class="danger" disabled>Delete</button></div>
        </section>
      </div>
    </div>`));
  let dirty = false;
  leaveGuard = () => dirty;
  ["cname", "notes"].forEach((k) => $(k).addEventListener("input", () => { dirty = true; $("infoMsg").textContent = "Unsaved changes"; }));
  $("saveInfo").addEventListener("click", async () => {
    const renamed = $("cname").value.trim() !== d.name;
    const r = await api(`/api/courses/${d.id}/info`, { name: $("cname").value, notes: $("notes").value });
    if (!r.ok) return toast(r.msg, true);
    dirty = false;
    toast(renamed ? "Saved: rebuilding the map with the new name…" : "Saved");
    render();
  });
  $("toRepo").addEventListener("click", async () => {
    let r = await api(`/api/courses/${d.id}/to-repo`, {});
    if (!r.ok && r.msg === "exists") {
      if (!confirm(`The repo already has courses/${d.id}/. Replace it with this version?`)) return;
      r = await api(`/api/courses/${d.id}/to-repo`, { force: true });
    }
    if (!r.ok) return toast(r.msg, true);
    toast(`Copied to ${r.msg}`);
  });
  $("publish").addEventListener("click", async () => {
    $("publish").disabled = true;
    const r = await api(`/api/courses/${d.id}/publish`, {});
    if (!r.ok) { $("publish").disabled = false; return toast(r.msg, true); }
    toast("Published: carts get it at their next check");
    render();
  });
  $("delId").addEventListener("input", (e) => { $("delBtn").disabled = e.target.value.trim() !== d.id; });
  $("delBtn").addEventListener("click", async () => {
    const r = await api(`/api/courses/${d.id}/delete`, { confirm: $("delId").value.trim() });
    if (!r.ok) return toast(r.msg, true);
    toast(`${d.name} deleted`);
    location.hash = "#/";
  });
};

// ---- start -------------------------------------------------------------------------------------------
api("/api/me").then((r) => { me = r.user; canRegister = r.register; render(); }).catch(() => render());
