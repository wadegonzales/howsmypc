"use strict";
const $ = (id) => document.getElementById(id);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const store = {
  get(key, fallback) { try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; } },
  set(key, value) { try { localStorage.setItem(key, JSON.stringify(value)); } catch {} },
  clear() { try { localStorage.clear(); } catch {} },
};

async function api(path, body) {
  const res = await fetch("/api/" + path, {
    method: body ? "POST" : "GET",
    headers: body ? { "Content-Type": "application/json" } : {},
    body: body && JSON.stringify(body),
    signal: AbortSignal.timeout(8000),
  });
  const data = await res.json();
  if (!res.ok) throw Object.assign(new Error(data.error || "That didn't work."), { status: res.status });
  return data;
}

/* ---------------------------------------------------------------- wording */

const time = (ts) => new Date(ts * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
const midnight = (offset = 0) => { const d = new Date(); d.setHours(0, 0, 0, 0); d.setDate(d.getDate() + offset); return d / 1000; };

function when(ts) {
  if (ts >= midnight()) return time(ts);
  if (ts >= midnight(-1)) return `yesterday, ${time(ts)}`;
  const date = new Date(ts * 1000);
  const day = ts >= midnight(-6) ? date.toLocaleDateString([], { weekday: "long" })
    : date.toLocaleDateString([], { month: "short", day: "numeric" });
  return `${day}, ${time(ts)}`;
}
function span(seconds) {
  const m = Math.round(seconds / 60);
  if (m < 1) return "0m";
  return m < 60 ? `${m}m` : `${Math.floor(m / 60)}h ${m % 60}m`;
}
const gb = (n) => { const g = n / 1024 ** 3; return g >= 1000 ? `${(g / 1024).toFixed(1)} TB` : `${g.toFixed(g < 10 ? 1 : 0)} GB`; };

/* ---------------------------------------------------------------- pages */

let page = "";
let timer;
let misses = 0;
let last = store.get("last", null);

function show(name) {
  page = name;
  $("login").hidden = name !== "login";
  $("home").hidden = name !== "home";
  if (name === "login") { document.body.classList.remove("off"); $("password").focus(); }
}

async function poll() {
  clearTimeout(timer);
  try {
    const s = await api("status");
    misses = 0;
    last = s;
    store.set("last", s);
    if (page !== "home") show("home");
    renderOn(s);
  } catch (err) {
    if (err.status === 401) { store.clear(); last = null; closeView(); hangUp(); return show("login"); }
    misses += 1;
    // One slow answer on mobile data isn't "off", so check twice.
    if (misses >= 2 || page === "") {
      if (page !== "home") show("home");
      renderOff();
    }
  }
  if (!document.hidden) timer = setTimeout(poll, misses === 1 ? 1500 : 10000);
}
document.addEventListener("visibilitychange", () => {
  if (document.hidden) { clearTimeout(timer); return; }
  if (page === "home") poll();
});

/* ---------------------------------------------------------------- home */

function renderOn(s) {
  document.body.classList.remove("off");
  $("pc-name").textContent = s.name;
  $("headline").textContent = `On since ${when(s.since)}`;

  const { active, locked, idle, user } = s.session;
  let detail, label, look = "lit", can = true;
  if (!active && user) {
    detail = `${user} is signed in, but the part that shows the screen isn't running.`
      + (s.session.problem ? ` It said: ${s.session.problem}` : "");
    label = "Run Install.bat again on the PC"; look = "dim"; can = false;
  } else if (!active) {
    detail = "Nobody has signed in to Windows yet.";
    label = "The screen shows once someone signs in"; look = "dim"; can = false;
  } else if (locked) {
    detail = `Signed in as ${user}, but locked.`;
    label = "Locked, so the screen can't be shown"; look = "dim"; can = false;
  } else {
    detail = idle < 60 ? `Signed in as ${user}. Someone is using it right now.`
      : `Signed in as ${user}. Not touched for ${span(idle)}.`;
    label = "Open and control";
  }
  if (s.battery && !s.battery.charging) detail += ` On battery, ${s.battery.percent}% left.`;
  $("detail").textContent = detail;
  $("window-label").textContent = label;
  view.can = can;
  view.look = look;
  $("window").disabled = !can;
  showPreview();
  connect();

  $("meters").hidden = $("power").hidden = $("alerts").hidden = $("signout").hidden = false;
  $("cpu").textContent = `${Math.round(s.cpu)}%`; $("cpu-bar").value = s.cpu;
  $("mem").textContent = `${gb(s.memory.used)} of ${gb(s.memory.total)}`; $("mem-bar").value = s.memory.percent;
  $("disk").textContent = `${gb(s.disk.free)} free`; $("disk-bar").value = s.disk.percent;
  document.querySelector("[data-power=lock]").disabled = !active || locked;
  $("alerts-on").checked = s.alerts.on;
  $("alerts-how").hidden = !s.alerts.on;
  $("topic").textContent = s.alerts.topic;
  renderWeek(s.history);
}

function renderOff() {
  const noNet = navigator.onLine === false;
  document.body.classList.add("off");
  $("pc-name").textContent = last ? last.name : "Your PC";
  $("headline").textContent = noNet ? "This phone is offline" : "Off or out of reach";
  $("detail").textContent = (last ? `Last seen ${when(last.now)}. ` : "")
    + (noNet ? "Connect to the internet to check on your PC."
      : "It's probably off or asleep. If you think it's on, check that Tailscale is connected on this device.");
  $("window-label").textContent = noNet ? "Can't check right now" : "Checking again every 10 seconds";
  view.can = false;
  view.look = "";
  $("window").disabled = true;
  showPreview();
  hangUp();
  $("meters").hidden = $("power").hidden = $("alerts").hidden = $("signout").hidden = true;
  renderWeek(last ? last.history : []);
}

function renderWeek(history) {
  const rows = [];
  for (let back = 0; back < 7; back++) {
    const from = midnight(-back), to = midnight(-back + 1);
    let total = 0;
    const row = document.createElement("div");
    row.className = "day";
    const name = document.createElement("span");
    name.textContent = back === 0 ? "Today" : new Date(from * 1000).toLocaleDateString([], { weekday: "short" });
    const track = document.createElement("div");
    track.className = "track";
    for (const [a, b] of history) {
      const start = Math.max(a, from), end = Math.min(b, to);
      if (end <= start) continue;
      total += end - start;
      const bar = document.createElement("i");
      bar.style.left = `${(start - from) / (to - from) * 100}%`;
      bar.style.width = `${(end - start) / (to - from) * 100}%`;
      bar.title = `${time(start)} to ${time(end)}`;
      track.append(bar);
    }
    const sum = document.createElement("span");
    sum.textContent = total ? span(total) : "Off";
    row.append(name, track, sum);
    rows.push(row);
  }
  $("days").replaceChildren(...rows);
}

/* ---------------------------------------------------------------- actions */

function toast(text) {
  const el = $("toast");
  el.textContent = text;
  el.hidden = false;
  clearTimeout(toast.t);
  toast.t = setTimeout(() => { el.hidden = true; }, 5000);
}

const POWER = {
  lock: ["Lock the PC?", "You can't unlock it from here. The live screen stays unavailable until someone signs in at the PC.", "Lock", "Locked"],
  sleep: ["Put the PC to sleep?", "You can't wake it from here. Someone has to press a key or the power button at home.", "Sleep", "Going to sleep"],
  restart: ["Restart the PC?", "Unsaved work will be lost. The live screen comes back once someone signs in at the PC.", "Restart", "Restarting"],
  shutdown: ["Shut down the PC?", "Unsaved work will be lost, and you can't turn it back on from here.", "Shut down", "Shutting down"],
};
$("power").addEventListener("click", async (e) => {
  const action = e.target.dataset.power;
  if (!action) return;
  const [title, text, yes, done] = POWER[action];
  $("confirm-title").textContent = title;
  $("confirm-text").textContent = text;
  $("confirm-yes").textContent = yes;
  const box = $("confirm");
  box.returnValue = "no";
  box.showModal();
  await new Promise((r) => box.addEventListener("close", r, { once: true }));
  if (box.returnValue !== "yes") return;
  try { await api("power", { action }); toast(done); setTimeout(poll, 2500); }
  catch (err) { toast(err.message); }
});

$("alerts-on").addEventListener("change", async (e) => {
  try { const r = await api("alerts", { on: e.target.checked }); $("alerts-how").hidden = !r.on; if (last) last.alerts.on = r.on; }
  catch (err) { e.target.checked = !e.target.checked; toast(err.message); }
});
$("test").addEventListener("click", async () => {
  $("test-result").textContent = "Sending";
  try { await api("alerts", { test: true }); $("test-result").textContent = "Sent. Check your phone."; }
  catch { $("test-result").textContent = "The PC couldn't reach ntfy.sh."; }
});
$("copy").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText($("topic").textContent); toast("Copied"); }
  catch { toast("Press and hold the topic to copy it"); }
});

$("login-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  $("login-error").textContent = "";
  try { await api("login", { password: $("password").value }); $("password").value = ""; await poll(); }
  catch (err) { $("login-error").textContent = err.status ? err.message : "Can't reach the PC. Check your connection."; }
});
$("peek").addEventListener("click", () => {
  const hidden = $("password").type === "password";
  $("password").type = hidden ? "text" : "password";
  $("peek").textContent = hidden ? "Hide" : "Show";
});
$("signout").addEventListener("click", async () => {
  try { await api("logout", {}); } catch { return toast("Can't sign out while the PC is out of reach."); }
  clearTimeout(timer); hangUp(); store.clear(); last = null; show("login");
});

/* ---------------------------------------------------------------- live view */

const canvas = $("canvas"), ctx = canvas.getContext("2d"), preview = $("preview"), stage = $("stage"), picture = $("picture");
const view = { open: false, ws: null, control: false, bytes: 0, monitors: [], monitor: 0, can: false, look: "", fit: 1, zoom: 1, x: 0, y: 0, got: false };
const coarse = matchMedia("(pointer: coarse)").matches;
$("quality").value = store.get("quality", coarse ? "saver" : "balanced");

const say = (msg) => { if (view.ws && view.ws.readyState === 1) view.ws.send(JSON.stringify(msg)); };
let outbox = [], flushing = false;
function input(event) {
  if (!view.control) return;
  const prev = outbox[outbox.length - 1];
  if (event.k === "move" && prev && prev.k === "move") outbox[outbox.length - 1] = event; // only the latest position matters
  else outbox.push(event);
  if (!flushing) { flushing = true; setTimeout(() => { flushing = false; say({ t: "in", e: outbox }); outbox = []; }, 25); }
}

function openView() {
  view.open = true; view.bytes = 0; view.monitor = 0; $("monitor").value = 0;
  // Start from the preview, so the screen is there at once while the sharper picture loads
  if (view.got) { canvas.width = preview.width; canvas.height = preview.height; ctx.drawImage(preview, 0, 0); }
  $("viewer").hidden = false;
  setControl(false);
  history.pushState({ view: true }, "");
  layout(true);
  note(view.got ? "" : "Connecting");
  sendStream();
  connect();
}
function closeView(fromBack) {
  if (!view.open) return;
  view.open = false;
  setControl(false);
  $("viewer").hidden = true;
  view.monitor = 0;
  sendStream(); // back to the small picture for the dashboard
  if (document.fullscreenElement) document.exitFullscreen();
  if (!fromBack && history.state && history.state.view) history.back();
}
addEventListener("popstate", () => closeView(true)); // phone back button leaves the view, not the app

function connect() {
  if (!wanted()) return;
  if (view.ws && view.ws.readyState < 2) return;
  view.got = false;
  note("Connecting");
  const ws = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/view`);
  ws.binaryType = "blob";
  view.ws = ws;
  ws.onopen = () => sendStream();
  ws.onmessage = async (msg) => {
    if (typeof msg.data === "string") return onInfo(JSON.parse(msg.data));
    view.bytes += msg.data.size;
    try {
      const img = await createImageBitmap(msg.data);
      if (view.ws !== ws) return img.close();
      if (!view.open) {
        preview.width = img.width; preview.height = img.height;
        preview.getContext("2d").drawImage(img, 0, 0);
        img.close();
        view.got = true;
        showPreview();
        if (ws.readyState === 1) ws.send('{"t":"ack"}');
        return;
      }
      if (canvas.width !== img.width || canvas.height !== img.height) {
        const shape = canvas.width / canvas.height;
        canvas.width = img.width; canvas.height = img.height;
        layout(Math.abs(shape - img.width / img.height) > 0.01 || !view.got);
      }
      ctx.drawImage(img, 0, 0);
      img.close();
      if (!view.got) { view.got = true; note(""); }
    } catch {}
    if (ws.readyState === 1) ws.send('{"t":"ack"}');
    $("used").textContent = `${(view.bytes / 1048576).toFixed(1)} MB used`;
  };
  ws.onclose = async () => {
    if (view.ws !== ws) return;
    view.ws = null; view.got = false;
    showPreview();
    if (!wanted()) return;
    note("Connection lost. Trying again.");
    await sleep(2000);
    connect();
  };
}
const wanted = () => !document.hidden && (view.open || (page === "home" && view.can));
function hangUp() {
  const ws = view.ws;
  view.ws = null; view.got = false;
  if (ws) ws.close();
}
document.addEventListener("visibilitychange", () => {
  if (document.hidden) { setControl(false); hangUp(); } // don't burn data in the background
  else connect();
});
function showPreview() {
  const live = view.can && view.got;
  $("window").className = `window ${view.look}${live ? " live" : ""}`;
  preview.hidden = !live;
}

function onInfo(msg) {
  if (msg.t === "cur") {
    const c = $("cursor");
    c.hidden = msg.x < 0 || msg.x > 1 || msg.y < 0 || msg.y > 1;
    c.style.left = `${msg.x * 100}%`; c.style.top = `${msg.y * 100}%`;
  } else if (msg.t === "info") {
    if (!msg.helper) note("Nobody is signed in on the PC.");
    else if (msg.locked) note("The PC is locked or showing an admin prompt, which only someone at the PC can answer.");
    else if (view.got) note("");
    // Locked, unlocked or signed out: refresh the dashboard now, not at the next check
    const can = Boolean(msg.helper && !msg.locked);
    if (!view.open && can !== view.can) { view.got = false; poll(); }
    if (msg.monitors && msg.monitors.length !== view.monitors.length) {
      view.monitors = msg.monitors;
      $("monitor").hidden = msg.monitors.length < 2;
      $("monitor").replaceChildren(...msg.monitors.map((m, i) => new Option(`Screen ${i + 1}`, i)));
      $("monitor").value = view.monitor;
    }
  }
}
const note = (text) => { $("viewer-note").textContent = text; };
const sendStream = () => say({ t: "stream", quality: view.open ? $("quality").value : coarse ? "tiny" : "preview", monitor: view.monitor });

function setControl(on) {
  if (!on && view.control) { outbox = []; say({ t: "in", e: heldKeys().map((k) => ({ k: "keyup", ...k })) }); held.clear(); }
  view.control = on;
  $("viewer").classList.toggle("controlling", on);
  $("control").setAttribute("aria-pressed", on);
  $("show-keys").hidden = !on;
  if (!on) toggleKeys(false);
}
function toggleKeys(on) {
  $("keys").hidden = !on;
  $("show-keys").setAttribute("aria-expanded", on);
}

$("window").addEventListener("click", openView);
$("close-view").addEventListener("click", () => closeView());
$("control").addEventListener("click", () => {
  setControl(!view.control);
  $("control").blur(); // so Space and Enter go to the PC, not this button
  if (view.control && !store.get("control-tip", false)) {
    store.set("control-tip", true);
    toast(coarse ? "Tap to click. Hold for right-click, or hold and drag. Two fingers scroll or zoom."
      : "Your mouse and keyboard now control the PC. Press Control again to stop.");
  }
});
$("show-keys").addEventListener("click", () => { toggleKeys($("keys").hidden); if (!$("keys").hidden && coarse) $("type-text").focus(); });
$("quality").addEventListener("change", () => { store.set("quality", $("quality").value); sendStream(); $("quality").blur(); });
$("monitor").addEventListener("change", () => { view.monitor = Number($("monitor").value); view.got = false; sendStream(); $("monitor").blur(); });

/* zoom and pan */
function layout(reset) {
  const w = stage.clientWidth, h = stage.clientHeight;
  if (!w || !h) return;
  view.fit = Math.min(w / canvas.width, h / canvas.height);
  if (reset) view.zoom = 1;
  picture.style.width = `${canvas.width * view.fit}px`;
  picture.style.height = `${canvas.height * view.fit}px`;
  place();
}
function place() {
  const w = canvas.width * view.fit * view.zoom, h = canvas.height * view.fit * view.zoom;
  const W = stage.clientWidth, H = stage.clientHeight;
  view.x = w <= W ? (W - w) / 2 : Math.min(0, Math.max(W - w, view.x));
  view.y = h <= H ? (H - h) / 2 : Math.min(0, Math.max(H - h, view.y));
  picture.style.transform = `translate(${view.x}px, ${view.y}px) scale(${view.zoom})`;
}
function zoomAt(cx, cy, factor) {
  const box = stage.getBoundingClientRect();
  cx -= box.left; cy -= box.top;
  const next = Math.min(8, Math.max(1, view.zoom * factor)), real = next / view.zoom;
  view.x = cx - (cx - view.x) * real; view.y = cy - (cy - view.y) * real;
  view.zoom = next;
  place();
}
new ResizeObserver(() => layout(false)).observe(stage);

function spot(e) {
  const r = canvas.getBoundingClientRect();
  return { x: +((e.clientX - r.left) / r.width).toFixed(5), y: +((e.clientY - r.top) / r.height).toFixed(5) };
}

/* pointer: a mouse acts as itself, fingers get gestures */
const touches = new Map();
let g = null; // the gesture in progress
stage.addEventListener("contextmenu", (e) => e.preventDefault());
stage.addEventListener("pointerdown", (e) => {
  if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur();
  stage.setPointerCapture(e.pointerId);
  if (e.pointerType !== "touch") {
    if (view.control) { e.preventDefault(); if (e.button < 3) input({ k: "down", b: e.button, ...spot(e) }); }
    else g = { mode: "pan" };
    return;
  }
  touches.set(e.pointerId, { x: e.clientX, y: e.clientY });
  if (touches.size === 1) {
    g = { mode: "tap", x: e.clientX, y: e.clientY, at: spot(e) };
    const mine = g;
    if (view.control) g.hold = setTimeout(() => { if (g === mine && g.mode === "tap") { g.mode = "hold"; if (navigator.vibrate) navigator.vibrate(15); } }, 450);
  } else if (touches.size === 2 && g) {
    clearTimeout(g.hold);
    if (g.mode === "drag") input({ k: "up", b: 0 });
    g = { mode: "two", ...pair(), carry: 0 };
    g.d0 = g.d; g.y0 = g.y;
  }
});
stage.addEventListener("pointermove", (e) => {
  if (e.pointerType !== "touch") {
    if (view.control) input({ k: "move", ...spot(e) });
    else if (g && e.buttons) { view.x += e.movementX; view.y += e.movementY; place(); }
    return;
  }
  const t = touches.get(e.pointerId);
  if (!t || !g) return;
  const dx = e.clientX - t.x, dy = e.clientY - t.y;
  t.x = e.clientX; t.y = e.clientY;
  if (g.mode === "tap" || g.mode === "hold") {
    if (Math.hypot(e.clientX - g.x, e.clientY - g.y) < 9) return;
    clearTimeout(g.hold);
    if (g.mode === "hold") { g.mode = "drag"; input({ k: "down", b: 0, ...g.at }); }
    else g.mode = "pan";
  }
  if (g.mode === "drag") input({ k: "move", ...spot(e) });
  else if (g.mode === "pan") { view.x += dx; view.y += dy; place(); }
  else if (touches.size === 2) {
    const p = pair();
    if (g.mode === "two") {
      if (Math.abs(p.d - g.d0) > 18 || (!view.control && Math.abs(p.y - g.y0) > 10)) g.mode = "pinch";
      else if (Math.abs(p.y - g.y0) > 10) { g.mode = "scroll"; input({ k: "move", ...spot({ clientX: p.x, clientY: p.y }) }); }
    }
    if (g.mode === "pinch") { view.x += p.x - g.x; view.y += p.y - g.y; zoomAt(p.x, p.y, p.d / g.d); }
    if (g.mode === "scroll") {
      g.carry += (p.y - g.y) / 22;
      const steps = Math.trunc(g.carry);
      if (steps) { g.carry -= steps; input({ k: "wheel", dy: steps }); }
    }
    Object.assign(g, p);
  }
});
function lift(e) {
  if (e.pointerType !== "touch") {
    if (view.control) { if (e.type === "pointerup" && e.button < 3) input({ k: "up", b: e.button, ...spot(e) }); }
    else g = null;
    return;
  }
  touches.delete(e.pointerId);
  if (!g) return;
  clearTimeout(g.hold);
  if (g.mode === "drag") input({ k: "up", b: 0 });
  else if (e.type === "pointerup" && (g.mode === "tap" || g.mode === "hold")) {
    const b = g.mode === "hold" ? 2 : 0;
    input({ k: "down", b, ...g.at }); input({ k: "up", b });
  }
  g = touches.size ? { mode: "done" } : null; // the second finger lifting isn't a new gesture
}
stage.addEventListener("pointerup", lift);
stage.addEventListener("pointercancel", lift);
function pair() {
  const [a, b] = [...touches.values()];
  return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, d: Math.hypot(a.x - b.x, a.y - b.y) || 1 };
}
let wheel = 0;
stage.addEventListener("wheel", (e) => {
  e.preventDefault();
  if (!view.control) return zoomAt(e.clientX, e.clientY, Math.exp(-e.deltaY / 400));
  wheel -= e.deltaMode ? e.deltaY / 3 : e.deltaY / 100;
  const steps = Math.trunc(wheel);
  if (steps) { wheel -= steps; input({ k: "wheel", dy: steps }); }
}, { passive: false });

/* keyboard */
const held = new Map();
const heldKeys = () => [...held.values()];
const typingHere = (e) => e.target instanceof HTMLInputElement || e.target instanceof HTMLSelectElement;
addEventListener("keydown", (e) => {
  if (!view.open || !view.control || typingHere(e) || e.isComposing) return;
  e.preventDefault();
  const key = { key: e.key, code: e.code };
  held.set(e.code, key);
  input({ k: "keydown", ...key });
});
addEventListener("keyup", (e) => {
  if (!held.has(e.code)) return;
  e.preventDefault();
  held.delete(e.code);
  input({ k: "keyup", key: e.key, code: e.code });
});
addEventListener("blur", () => { // Alt+Tab away on this device: don't leave Alt held on the PC
  for (const key of held.values()) input({ k: "keyup", ...key });
  held.clear();
});
$("type-form").addEventListener("submit", (e) => {
  e.preventDefault();
  const text = $("type-text").value;
  if (text) input({ k: "text", text });
  $("type-text").value = "";
});
document.querySelector(".keyrow").addEventListener("click", (e) => {
  const combo = e.target.dataset.keys;
  if (!combo) return;
  const keys = combo.split("+").map((key) => ({ key, code: key.length === 1 ? "Key" + key.toUpperCase() : key }));
  for (const key of keys) input({ k: "keydown", ...key });
  for (const key of keys.reverse()) input({ k: "keyup", ...key });
});

/* ---------------------------------------------------------------- start */

if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
poll();
