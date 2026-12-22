// Owner area: sign in, my carts, ask for courses; staff also make invite links.
const $ = (id) => document.getElementById(id), main = $("main");
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const h = (html) => { const t = document.createElement("template"); t.innerHTML = html; return t.content; };
let me = null, toastT;

const toast = (msg, bad) => {
  $("toast").textContent = msg;
  $("toast").className = `toast on${bad ? " err" : ""}`;
  clearTimeout(toastT);
  toastT = setTimeout(() => ($("toast").className = "toast"), 5000);
};

// {ok, msg}; a lost connection is an answer too. Signed out elsewhere: back to the sign-in form.
const api = async (path, body) => {
  try {
    const r = await fetch(path, body === undefined ? {} : { method: "POST",
      headers: { "Content-Type": "application/json", "X-Trolley-Client": "1" }, body: JSON.stringify(body) });
    const d = await r.json();
    if (r.status === 401 && me) { me = null; render(); }
    return d;
  } catch { return { ok: false, msg: "No connection to Kwiver. Check your internet and try again." }; }
};

// a form's submit: the button waits, the error shows in the form
const onSubmit = (form, fn) => form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const b = form.querySelector("[type=submit]"), err = form.querySelector(".err");
  b.disabled = true;
  err.textContent = "";
  const msg = await fn(Object.fromEntries(new FormData(form)));
  b.disabled = false;
  if (msg) err.textContent = msg;
});

const day = (s) => (s ? new Date(s.replace(" ", "T")).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "never");
const until = (t) => new Date(t * 1000).toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" });

// ---- signing in ---------------------------------------------------------------------------
const signIn = () => {
  main.replaceChildren(h(`<form class="card narrow">
    <h1>Owner sign-in</h1>
    <label>Email <input name="email" type="email" autocomplete="username" required></label>
    <label>Password <input name="password" type="password" autocomplete="current-password" required></label>
    <p class="err" role="alert"></p>
    <button class="btn" type="submit">Sign in</button>
    <p class="small muted">Accounts are by invitation. Forgot your password? Ask Kwiver for a new link.</p></form>`));
  onSubmit(main.querySelector("form"), async (f) => {
    const r = await api("/api/login", f);
    if (!r.ok) return r.msg;
    await start();
  });
};

const joinPage = async (token) => {
  const r = await api("/api/link", { token });
  if (!r.ok) return main.replaceChildren(h(`<div class="card narrow"><h1>That link doesn't work</h1><p>${esc(r.msg)}</p>
    <p><a href="#/">Go to sign-in</a></p></div>`));
  const x = r.msg;
  main.replaceChildren(h(`<form class="card narrow">
    <h1>${x.kind === "invite" ? `Welcome, ${esc(x.name)}` : "Choose a new password"}</h1>
    <p>${x.kind === "invite" ? "Choose a password to finish your Kwiver account." : `For ${esc(x.name)}'s account.`}</p>
    <label>Email <input type="email" name="email" value="${esc(x.email)}" autocomplete="username" readonly></label>
    <label>Password <input name="password" type="password" autocomplete="new-password" minlength="10" maxlength="200" required></label>
    <p class="small muted">At least 10 characters.</p>
    <p class="err" role="alert"></p>
    <button class="btn" type="submit">${x.kind === "invite" ? "Create my account" : "Save password"}</button></form>`));
  onSubmit(main.querySelector("form"), async (f) => {
    const j = await api("/api/join", { token, password: f.password });
    if (!j.ok) return j.msg;
    history.replaceState(null, "", "/owner#/");  // the link is spent: keep it out of the history
    await start();
  });
};

// ---- my carts -------------------------------------------------------------------------------
const STATE = { "on the cart": ["good", "On the cart"], "update waiting": ["warn", "New version waiting"],
  "waiting to download": ["warn", "Waiting to download"], "not ready": ["muted", "Being prepared"] };

const reqHtml = (r) => {
  const names = r.courses.map((c) => r.course_names[c] || c), what = [...names, r.wish].filter(Boolean).join(", ");
  const s = {
    new: ["warn", "Waiting for Kwiver"],
    ready: ["good", "Ready: tap Check for updates on the cart"],
    code: ["good", "Approved: pair your cart"],
    "code expired": ["warn", "Your code ran out. Ask Kwiver for a new one"],
    paired: ["good", `Cart ${r.cart} paired`],
    declined: ["muted", "Not this time"],
    cancelled: ["muted", "Cancelled"],
  }[r.status] || ["muted", r.status];
  return `<li><div><b>${esc(what)}</b><div class="small muted">${r.cart ? `For ${esc(r.cart)}` : "For a new cart"} · asked ${esc(day(r.made))}</div>
    <div class="small ${s[0]}">${esc(s[1])}</div>
    ${r.status === "declined" ? `<div class="small">Kwiver says: ${esc(r.answer)}</div>` : ""}</div>
    ${r.status === "new" ? `<button class="btn quiet" data-cancel="${esc(r.id)}">Cancel</button>` : ""}</li>`;
};

const cartsPage = async () => {
  const r = await api("/api/home");
  if (!me || location.hash.length > 2) return;
  if (!r.ok) {
    main.replaceChildren(h(`<h1>My carts</h1><div class="card"><p>${esc(r.msg)}</p><button class="btn" id="again">Try again</button></div>`));
    return $("again").addEventListener("click", render);
  }
  const { carts, requests, courses } = r.msg;
  const codes = requests.filter((x) => x.status === "code");
  courses.sort((a, b) => a.name.localeCompare(b.name));
  main.replaceChildren(h(`<h1>My carts</h1>
    ${codes.map((x) => `<section class="card code"><h2>Pair your new cart</h2>
      <p>On the cart, open <b>Settings › Updates</b>, tap <b>Pair</b> and type this code:</p>
      <output>${esc(x.code.slice(0, 3))} ${esc(x.code.slice(3))}</output>
      <p class="small">Works once, until ${esc(until(x.code_expires))}. The cart needs Wi-Fi or your phone's hotspot.</p></section>`).join("")}
    ${carts.map((c) => `<section class="card"><h2>Cart <span class="mono">${esc(c.cart)}</span></h2>
      <p class="small muted">Last checked for updates: ${esc(day(c.last_seen))}</p>
      <ul class="rows">${c.courses.map((k) => { const [cls, t] = STATE[k.state] || ["muted", k.state];
        return `<li><b>${esc(k.name)}</b><span class="small ${cls}">${esc(t)}</span></li>`; }).join("") || '<li class="muted">No courses yet.</li>'}</ul>
      ${c.courses.some((k) => k.state.includes("waiting")) ? '<p class="small">To download, connect the cart to Wi-Fi and tap <b>Settings › Updates › Check for updates</b>.</p>' : ""}
      </section>`).join("")}
    ${carts.length || codes.length ? "" : '<section class="card"><p>No cart on your account yet. Ask for your first course below, and Kwiver will send you a pairing code here.</p></section>'}
    <form class="card" id="ask"><h2>Ask for a course</h2>
      <label>For <select name="cart">${carts.map((c) => `<option value="${esc(c.cart)}">Cart ${esc(c.cart)}</option>`).join("")}<option value="">A new cart</option></select></label>
      <fieldset><legend>Ready now</legend><div class="picks">${courses.map((c) => `<label class="ck" data-id="${esc(c.id)}"><input type="checkbox" value="${esc(c.id)}">
        <span>${esc(c.name)} <small class="muted">${c.holes} holes</small></span></label>`).join("") || '<p class="muted small">None at the moment.</p>'}</div></fieldset>
      <label>Not in the list? Name the course and town <input name="wish" maxlength="200" placeholder="Oak Hills Park, Norwalk CT"></label>
      <label>Anything else? <textarea name="note" maxlength="500" rows="2"></textarea></label>
      <p class="err" role="alert"></p>
      <button class="btn" type="submit">Send request</button></form>
    <section class="card"><h2>My requests</h2><ul class="rows">${requests.map(reqHtml).join("") || '<li class="muted">None yet.</li>'}</ul></section>`));

  // courses the chosen cart already gets can't be asked for again
  const form = $("ask"), sel = form.elements.cart;
  const gray = () => {
    const has = (carts.find((c) => c.cart === sel.value) || { courses: [] }).courses.map((k) => k.id);
    form.querySelectorAll("[data-id]").forEach((l) => {
      const i = l.querySelector("input");
      i.disabled = has.includes(l.dataset.id);
      if (i.disabled) i.checked = false;
      l.classList.toggle("off", i.disabled);
    });
  };
  sel.addEventListener("change", gray);
  gray();
  onSubmit(form, async (f) => {
    const picked = [...form.querySelectorAll("[data-id] input:checked")].map((i) => i.value);
    if (!picked.length && !f.wish.trim()) return "Pick a course, or name the one you'd like.";
    // a text box sends line breaks; the admin site takes one line
    const a = await api("/api/requests", { cart: f.cart || null, courses: picked, wish: f.wish.trim(), note: f.note.replace(/\s+/g, " ").trim() });
    if (!a.ok) return a.msg;
    toast("Request sent to Kwiver");
    render();
  });
  main.querySelectorAll("[data-cancel]").forEach((b) => b.addEventListener("click", async () => {
    b.disabled = true;
    const a = await api(`/api/requests/${b.dataset.cancel}/cancel`, {});
    toast(a.ok ? "Request cancelled" : a.msg, !a.ok);
    render();
  }));
};

// ---- account --------------------------------------------------------------------------------
const accountPage = () => {
  main.replaceChildren(h(`<h1>Account</h1>
    <section class="card narrow"><p><b>${esc(me.name)}</b><br>${esc(me.email)}</p><button class="btn quiet" id="out">Sign out</button></section>
    <form class="card narrow"><h2>Change password</h2>
      <input type="email" name="email" value="${esc(me.email)}" autocomplete="username" hidden>
      <label>Current password <input name="old" type="password" autocomplete="current-password" required></label>
      <label>New password <input name="new" type="password" autocomplete="new-password" minlength="10" maxlength="200" required></label>
      <p class="small muted">At least 10 characters. Your other devices are signed out.</p>
      <p class="err" role="alert"></p><button class="btn" type="submit">Change password</button></form>`));
  $("out").addEventListener("click", async () => { await api("/api/logout", {}); me = null; location.hash = "#/"; render(); });
  const form = main.querySelector("form");
  onSubmit(form, async (f) => {
    const r = await api("/api/password", { old: f.old, new: f.new });
    if (!r.ok) return r.msg;
    form.reset();
    toast("Password changed");
  });
};

// ---- owners (staff) ---------------------------------------------------------------------------
const ownersPage = async () => {
  const r = await api("/api/owners");
  if (!me) return;
  if (!r.ok) return main.replaceChildren(h(`<div class="card"><p>${esc(r.msg)}</p></div>`));
  const { owners, links } = r.msg;
  main.replaceChildren(h(`<h1>Owners</h1>
    <form class="card"><h2>Invite an owner</h2>
      <p class="small muted">Makes a link for you to send them. They choose their own password. It works once, for 14 days.</p>
      <div class="two"><label>Name <input name="name" maxlength="60" required></label><label>Email <input name="email" type="email" required></label></div>
      <p class="err" role="alert"></p><button class="btn" type="submit">Make invite link</button></form>
    <div id="made"></div>
    <section class="card"><h2>Accounts</h2><ul class="rows">${owners.map((o) => `<li><div><b>${esc(o.name)}</b>${o.staff ? ' <span class="tag">Staff</span>' : ""}${o.off ? ' <span class="tag off">Off</span>' : ""}
      <div class="small muted">${esc(o.email)} · ${esc(o.id)} · last signed in ${esc(day(o.last))}</div></div>
      <div class="acts"><button class="btn quiet" data-reset="${esc(o.id)}">Reset link</button>${o.email === me.email ? "" : `<button class="btn quiet" data-off="${esc(o.id)}">${o.off ? "Turn on" : "Turn off"}</button>`}</div></li>`).join("")}</ul></section>
    <section class="card"><h2>Links not used yet</h2><ul class="rows">${links.map((x) => `<li><div><b>${esc(x.name)}</b> <span class="small muted">${esc(x.email)}</span>
      <div class="small muted">${x.kind === "invite" ? "Invite" : "Password reset"}, until ${esc(until(x.expires))}</div></div>
      <button class="btn quiet" data-drop="${esc(x.id)}">Cancel link</button></li>`).join("") || '<li class="muted">None.</li>'}</ul></section>`));
  const show = async (x) => {
    await ownersPage();
    const url = `${location.origin}/owner#/join/${x.token}`;
    $("made").replaceChildren(h(`<section class="card code"><h2>${x.kind === "invite" ? "Invite" : "Reset"} link for ${esc(x.name)}</h2>
      <p>Send this to <b>${esc(x.email)}</b>. It's shown only now, and anyone who has it can use it.</p>
      <div class="linkbox"><input readonly value="${esc(url)}" aria-label="Link"><button class="btn" id="copy">Copy</button></div></section>`));
    const i = $("made").querySelector("input");
    $("copy").addEventListener("click", async () => {
      i.select();
      try { await navigator.clipboard.writeText(url); toast("Link copied"); } catch { toast("Press Ctrl+C to copy the link"); }
    });
    $("made").scrollIntoView({ block: "center" });
  };
  onSubmit(main.querySelector("form"), async (f) => {
    const a = await api("/api/owners/invite", f);
    if (!a.ok) return a.msg;
    await show(a.msg);
  });
  const act = (sel, fn) => main.querySelectorAll(sel).forEach((b) => b.addEventListener("click", () => fn(b)));
  act("[data-reset]", async (b) => {
    const a = await api(`/api/owners/${b.dataset.reset}/reset`, {});
    a.ok ? show(a.msg) : toast(a.msg, true);
  });
  act("[data-off]", async (b) => {
    const o = owners.find((x) => x.id === b.dataset.off);
    if (!o.off && !confirm(`Turn off ${o.name}'s account? They're signed out and can't sign in. Their carts keep working.`)) return;
    const a = await api(`/api/owners/${o.id}/off`, { off: !o.off });
    if (!a.ok) return toast(a.msg, true);
    ownersPage();
  });
  act("[data-drop]", async (b) => { await api(`/api/links/${b.dataset.drop}/cancel`, {}); ownersPage(); });
};

// ---- pages ------------------------------------------------------------------------------------
const render = () => {
  const [, page = "", arg] = location.hash.split("/");
  $("nav").hidden = !me || page === "join";
  if (page === "join") return joinPage(arg);
  if (!me) return signIn();
  $("navOwners").hidden = !me.staff;
  document.querySelectorAll("#nav [data-page]").forEach((a) => a.classList.toggle("on", a.dataset.page === page));
  if (page === "account") return accountPage();
  if (page === "owners" && me.staff) return ownersPage();
  return cartsPage();
};
const start = async () => { me = (await api("/api/me")).user || null; render(); };
addEventListener("hashchange", render);
start();
