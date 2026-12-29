// Start, addresses and the update loop. Pages are small modules that turn the shared store into elements.
import { $, fill, h } from "./dom.js";
import { Line, get, read, touch } from "./net.js";
import { store } from "./store.js";
import { toast } from "./forms.js";
import { PAGES, frame } from "./shell.js";
import { cursor, door } from "./start.js";
import { theme } from "./pages/settings.js";
import { NAME } from "./brand.js";
import { dropping, pasting } from "./film.js";

theme();
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { theme(); store.tell("theme"); });
dropping();
pasting();
const app = $("#app");
let page = null, ctx = null, loading = false, more = false, again = false, opened = 0;

const line = new Line((what, data) => {
  if (what === "live" || what === "beat") { renewed(data?.version); store.seen = Date.now(); if (data?.now) store.shift = data.now - Date.now(); if (store.line !== "live") { store.line = "live"; store.quit = false; store.tell("line"); } }
  else if (what === "change" || what === "resync") { store.seen = Date.now(); refresh(); }
  else if (what === "lost") { if (store.line === "live") { store.line = "lost"; store.tell("line"); setTimeout(() => { if (store.line === "lost") { store.line = "offline"; store.tell("line"); } }, 2500); } }
  else if (what === "reopen") back();
});

/** The app was renewed while this page was open, so its own files are old. It loads itself again, but never over something that is being typed. */
let born = "", fresh = "", told = false;
function renewed(version) {
  if (version && born && version !== born) fresh = version;
  if (!fresh) return;
  const at = document.activeElement;
  if (!document.querySelector("dialog[open]") && !(at?.matches("textarea, input:not([type=checkbox]):not([type=radio])") && at.value)) return location.reload();
  if (!told) toast("A new version of the app runs. This page loads itself again when you have finished here.", { ms: 0 });
  told = true;
}

async function back() {
  try {
    await load();
    line.open(store.state.cursor);
  } catch (e) {
    if (e.code !== "signed_out") line.again();
  }
}

/** Fetch the picture again. Many changes at once lead to one or two requests, never to a storm. */
let busy = null;
export function refresh() {
  if (busy) { again = true; return busy; }
  busy = (async () => {
    await new Promise((r) => setTimeout(r, 40));
    do { again = false; try { await load(); } catch { /* the live line reports it */ } } while (again);
    busy = null;
  })();
  return busy;
}

async function load() {
  if (store.history) return;
  const s = await read("state");
  store.take(s);
  store.tell("state");
}

/** Look at a stored picture of an earlier time, or go back to now with null. */
export async function travel(at) {
  if (at == null) {
    store.put({ at: null }, "time");
    await load();
    line.open(store.state.cursor);
    return;
  }
  const s = await read(`state?at=${at}`);
  store.state = s;
  store.put({ at: s.at }, "time");
}

// addresses ------------------------------------------------------------------------------------------------
const where = () => { const [p, q = ""] = location.hash.replace(/^#\/?/, "").split("?"), [name, ...arg] = p.split("/"); return { name: name || "home", arg: arg.map(decodeURIComponent), query: Object.fromEntries(new URLSearchParams(q)) }; };
export const go = (to) => { if (location.hash === `#/${to}`) open(); else location.hash = `#/${to}`; };

async function open() {
  if (!store.session?.signed_in) return;
  const w = where(), def = PAGES[w.name] || PAGES.home;
  if (page?.leave) page.leave(ctx);
  if (page && opened) touch("open", ctx.name, performance.now() - opened);
  opened = performance.now();
  page = null;
  const mine = { ...w, name: def.key, at: location.hash || "#/home", data: null, error: null, store, go, travel, refresh, redraw: draw, reload };
  ctx = mine;
  draw();
  try { const m = await def.load(); if (ctx !== mine) return; page = m.default; } catch (e) { if (ctx === mine) { mine.error = e; draw(); } return; }
  draw();
  page.enter?.(ctx);
  await reload();
  const t = $("#main h1");
  if (t && ctx === mine) { t.tabIndex = -1; t.focus({ preventScroll: true }); scrollTo(0, 0); }
}

/** Pages with details of their own ask for them here. The last good answer stays on the screen while the next one loads.
 * Something may change while an answer is on its way. That answer is already old, so the page asks once more. */
async function reload() {
  const mine = ctx;
  if (!page?.read) return;
  if (loading === mine) { more = true; return; }
  loading = mine;
  do {
    more = false;
    try { const d = await page.read(mine); if (ctx === mine) { mine.data = d; mine.error = null; } } catch (e) { if (ctx === mine) mine.error = e; }
    if (ctx !== mine) break;
    draw();
  } while (more);
  if (loading === mine) loading = false;
}

let queued = false;
function draw() {
  if (queued) return;
  queued = true;
  requestAnimationFrame(() => {
    queued = false;
    if (!store.session?.signed_in) { document.title = NAME; fill(app, door(start)); cursor(); return; }
    if (!ctx) return;
    const body = ctx.error && !ctx.data ? h("div.empty", h("h1", "This page could not be loaded"), h("p", ctx.error.message), h("div.actions", h("button", { type: "button", onclick: () => reload() }, "Try again")))
      : page && store.state ? page.view(ctx) : h("p.wait", { role: "status" }, "Reading…");
    ctx.busy = !ctx.error && (!page || !store.state || (!!page.read && !ctx.data));
    fill(app, ...frame(ctx, body));
    const t = $("#main h1")?.textContent || PAGES[ctx.name].label;
    document.title = `${t} | ${NAME}`;
    page?.drawn?.(ctx);
    for (const x of document.querySelectorAll("#main .scroll")) if (x.scrollWidth > x.clientWidth + 1) x.tabIndex = 0; // what can be scrolled can be scrolled with the keyboard as well
  });
}
setTimeout(() => draw(), 0);

store.on((why) => {
  if (why === "signed_out") { line.close(); page?.leave?.(ctx); page = null; ctx = null; }
  draw();
  if ((why === "state" || why === "acted") && page?.read) reload();
  if (why === "acted") refresh();
  if (why === "pick" || why === "time") page?.picked?.(ctx, why);
});
setInterval(() => { if (store.state && !document.hidden) draw(); }, 20000);
document.addEventListener("visibilitychange", () => { if (!document.hidden && store.line !== "live" && store.ws) back(); });
addEventListener("hashchange", open);
addEventListener("online", () => store.ws && back());

/** Decide what this person sees first: the first start, the sign-in page, or the workspace. */
export async function start() {
  let s;
  try { s = await get("/api/session"); } catch (e) { fill(app, h("main.lone", h("h1", "The app does not answer"), h("p", "The computer that runs it may be off or restarting. This page tries again by itself."), h("p", h("a.btn", { href: "/recovery" }, "Open the recovery page")))); setTimeout(start, 2000); return; }
  if (born && s.version !== born) return location.reload();
  born = s.version;
  store.session = s;
  store.shift = s.now - Date.now();
  if (!s.signed_in) { line.close(); ctx = null; draw(); return; }
  const last = localStorage.getItem("attn:ws");
  await enter(s.workspaces.find((w) => w.id === last)?.id || s.workspaces[0]?.id);
}

export async function enter(ws) {
  if (!ws) return;
  line.close();
  store.restore(ws);
  try {
    if (store.at != null) { try { store.state = await read(`state?at=${store.at}`); } catch { store.put({ at: null }, "time"); } }
    if (store.at == null) await load();
  } catch (e) { if (e.code === "signed_out") return; setTimeout(() => enter(ws), 1500); return; }
  store.line = "live"; store.seen = Date.now();
  line.open(store.state.cursor || 0);
  await open();
}
start();
