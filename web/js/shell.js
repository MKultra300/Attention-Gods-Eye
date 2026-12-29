// The frame around every page: navigation, search, the live line, and the two controls that are always there.
import { $, fill, h, icon } from "./dom.js";
import { act, button, dialog, toast } from "./forms.js";
import { ago, span, stamp, time } from "./fmt.js";
import { Refused, call, read, thisDevice, touch, ws } from "./net.js";
import { store } from "./store.js";
import { NAME } from "./brand.js";
import { enter, go, travel } from "./main.js";

const P = (key, label, ic, group, words = "") => ({ key, label, icon: ic, group, words, load: () => import(`./pages/${key}.js`) });
/** Five pages are always in sight ("main"). The others stand behind "More", in three groups. */
export const PAGES = Object.fromEntries([
  P("home", "Home", "home", "main", "start overview today"), P("viral", "Viral", "viral", "main", "trending top clips hour day week month tiktok instagram facebook youtube free footage reuse"), P("post", "Post", "send", "main", "upload publish share tiktok instagram youtube facebook reels shorts"), P("money", "Costs", "money", "main", "free paid both price budget money cost revenue profit limit"), P("help", "Help", "help", "main", "guide manual how to"),
  P("clips", "Clips", "clips", "work", "video recording upload cut highlights reels shorts podcast"), P("inbox", "Inbox", "inbox", "work", "decisions todo waiting"), P("rising", "Rising", "rising", "work", "trends topics discovery ranking"), P("board", "Board", "board", "work", "2d stories languages editions matrix"), P("globe", "Globe", "globe", "work", "3d map world god’s-eye view"), P("deliveries", "Deliveries", "send", "work", "posts published queue receipts proof"),
  P("destinations", "Destinations", "destination", "set", "channels accounts youtube connect authority grants"), P("workflows", "Workflows", "flow", "set", "rules schedules routing approvals"), P("sources", "Sources", "source", "set", "data feeds noaa news"), P("rights", "Rights", "rights", "set", "terms licences permissions policy"), P("assets", "Assets", "asset", "set", "voices images music consent"), P("people", "People", "people", "set", "roles members sessions devices"), P("settings", "Settings", "settings", "set", "languages theme password"),
  P("health", "Health", "health", "care", "incidents workers schedule jobs alerts"), P("recovery", "Recovery", "recovery", "care", "backup restore"), P("changes", "Changes", "change", "care", "updates upgrades features patches"), P("checks", "Checks", "checks", "care", "tests proof acceptance go hold"), P("history", "History", "history", "care", "audit log who did what"),
  P("story", "Story", "board", ""), P("edition", "Edition", "eye", ""), P("delivery", "Delivery", "send", ""), P("recall", "Recall", "warn", ""), P("feature", "Added feature", "added", ""),
].map((p) => [p.key, p]));
const MORE = [["work", "Stories and posts"], ["set", "Set up"], ["care", "Look after"]];

export const SMALL = matchMedia("(max-width: 900px)"); // the same width as in style.css: below it the menu is a bar at the bottom
let nav = false; // the menu on a small screen
let open = localStorage.getItem("attn:more") === "1", shut = null; // "More" on a large one: opened by hand it stays open; closed by hand on a page that stands in it, it stays closed there
SMALL.addEventListener("change", () => { nav = false; store.tell("menu"); });
const close = () => { nav = false; store.tell("menu"); };
addEventListener("keydown", (e) => { if (e.key === "Escape" && nav && !$("dialog[open]")) { close(); $(".dock button")?.focus(); } });

export function frame(ctx, body) {
  const s = store.state, posts = (s?.inbox || []).filter((x) => x.next_action?.view === "post");
  const wait = { inbox: s?.inbox.length, health: s?.incidents.length, post: posts.reduce((k, x) => k + (x.editions?.length || 1), 0), more: (s?.inbox.length || 0) - posts.length };
  const here = { story: "board", edition: ctx.data?.script?.kind === "clip" ? "clips" : "board", delivery: "deliveries", recall: "deliveries" }[ctx.name] || ctx.name;
  const inside = MORE.some(([g]) => PAGES[here].group === g), all = SMALL.matches || open || (inside && shut !== ctx.at);
  const flip = () => { if (all) { open = false; shut = ctx.at; } else if (inside) shut = null; else open = true; localStorage.setItem("attn:more", open ? "1" : "0"); ctx.redraw(); };
  const count = (k) => (wait[k] ? h("span.n", wait[k], h("span.sr", k === "health" ? " open" : " waiting")) : null);
  const how = { free: "Free", paid: "Paid", both: "Both" }[s?.costs]; // the position of the switch stands beside the page where it is changed
  const link = (p, cls = "") => h("a", { href: `#/${p.key}`, key: p.key, class: cls, "aria-current": p.key === here ? "page" : null, onclick: close }, icon(p.icon, 19), h("span", p.label), p.key === "money" && how ? h("span.pos", how) : count(p.key));
  const group = (g) => h("ul", { key: g }, Object.values(PAGES).filter((p) => p.group === g).map((p) => h("li", { key: p.key, class: TABS.includes(p.key) ? "tabbed" : "" }, link(p))));
  return [
    h("header.top", { key: "top" },
      h("a.brand", { href: "#/home", "aria-label": `${NAME}, Home` }, h("img", { src: "/icon.svg", width: 28, height: 28, alt: "" }), h("span", NAME)),
      workspaces("span.ws"),
      store.me?.practice && h("span.tag", { key: "tag", title: "Nothing in this workspace can reach a real channel." }, "Practice"),
      h("button.find", { type: "button", onclick: find, "aria-keyshortcuts": "Control+K Meta+K" }, icon("search", 18), h("span", "Find a page or an action"), h("kbd", /Mac/.test(navigator.userAgent) ? "⌘K" : "Ctrl K")),
      lineState(),
      h("div.halt", { key: "halt" }, control("pause", "Pause a channel", "Pause", pausePick), control("stop", "Stop all publishing", "Stop all", () => stop()))),
    h("div.under", { key: "under" }, notices(ctx)),
    h("nav#pages.side", { key: "side", "aria-label": "Pages", class: nav ? "open" : "" },
      h("button.search", { key: "find", type: "button", onclick: find }, icon("search", 19), h("span", "Find a page or an action")),
      group("main"), added(), workspaces("div.wslow"),
      h("button.more", { key: "more", type: "button", "aria-expanded": String(all), "aria-controls": "rest", onclick: flip }, icon(all ? "up" : "down", 19), h("span", "More"), count("more")),
      h("div#rest", { key: "rest", hidden: !all }, all && MORE.map(([g, name]) => h("section", { key: g }, h("h2.sidehead", name), group(g))))),
    h("main#main", { key: "main", class: "p-" + ctx.name, tabindex: "-1", inert: nav, "data-at": ctx.at, "aria-busy": ctx.busy ? "true" : null }, body),
    h("nav.dock", { key: "dock", "aria-label": "Main pages" }, TABS.map((k) => link(PAGES[k])),
      h("button", { key: "more", type: "button", "aria-expanded": String(nav), "aria-controls": "pages", "aria-current": inside || here === "help" ? "true" : null, onclick: () => { nav = !nav; ctx.redraw(); if (nav) setTimeout(() => $("nav.side button")?.focus(), 60); } }, icon("menu", 19), h("span", "More"), count("more"))),
  ];

  function added() {
    const list = store.history ? [] : (s?.features || []).filter((f) => f.page);
    return list.length ? h("div", { key: "added" }, h("h2.sidehead", "Added here"), h("ul", list.map((f) => h("li", { key: f.key }, h("a", { href: `#/feature/${f.key}`, "aria-current": ctx.name === "feature" && ctx.arg[0] === f.key ? "page" : null, onclick: close }, icon("added", 19), h("span", f.trial ? `${f.title} (trial)` : f.title)))))) : null;
  }
}
const TABS = ["home", "viral", "post"]; // on a small screen these three stand in the bar at the bottom

/** One of the two controls that are always in sight. On a small screen it shows the short word and still carries the whole name. */
const control = (cls, full, brief, press) => h(`button.${cls}`, { key: cls, type: "button", "aria-label": full, "aria-haspopup": cls === "pause" ? "dialog" : null, onclick: press }, icon(cls, 19), h("span.full", full), h("span.brief", brief));

/** Which workspace this is. It stands in the top bar, and on a small screen in the menu. */
function workspaces(el) {
  const all = store.session.workspaces;
  if (all.length < 2) return h(el, { key: "ws" }, store.me?.name);
  return h(el, { key: "ws" }, h("label", h("span.sr", "Workspace"), h("select", { value: store.ws, onchange: (e) => { nav = false; location.hash = "#/home"; enter(e.target.value); } }, all.map((w) => h("option", { value: w.id, selected: w.id === store.ws }, w.practice ? `${w.name} (practice)` : w.name)))));
}

function lineState() {
  const l = store.line, live = l === "live", n = Date.now() - store.seen;
  const [ic, text, tone] = store.history ? ["history", "Past, read only", "review"] : live ? ["check", "Live", "out"] : l === "offline" ? ["warn", `Offline, last word ${span(n)} ago`, "failed"] : ["clock", "Connecting", "making"];
  return h("span.line", { key: "line", class: "t-" + tone, role: "status", title: live ? "Changes appear here within two seconds." : "What you see may be out of date." }, icon(ic, 16), h("span", text));
}

// stop and pause ------------------------------------------------------------------------------------------------
let halt = null; // the stop that this window asked for, until it is confirmed and read

export async function stop(account = null) {
  const at = performance.now(), mine = (halt = { account, at, tries: 0, state: "sending" });
  nav = false; // the answer stands on the page
  store.tell("halt");
  while (halt === mine && mine.state !== "done") {
    mine.tries++;
    try {
      const r = await call("POST", ws(account ? "do/stop.channel" : "do/stop.all"), { ...(account ? { id: account.id } : {}), reason: `Pressed on ${thisDevice}` }, { timeout: 2500 });
      Object.assign(mine, { state: "done", ms: performance.now() - at, answer: r });
      store.tell("acted");
      return;
    } catch (e) {
      if (e.code !== "offline") { mine.state = "refused"; mine.why = e.message; store.tell("halt"); return; }
      mine.state = "unconfirmed";
      store.tell("halt");
      await new Promise((k) => setTimeout(k, 1000));
    }
  }
}

/** Everything that can be paused by itself: the channels for films, and the networks that take links from the app. */
const channels = (s) => [...s.accounts, ...(s.lines || [])];

function pausePick() {
  const s = store.state;
  if (!s) return;
  const list = channels(s).map((a) => {
    const x = s.stop.scopes[`ch:${a.id}`];
    return h("li.row", h("div.grow", h("strong", a.label), h("div.sub", x?.stopped ? `Paused ${stamp(x.at)}` : a.adapter === "export" ? "Saves files on this computer" : a.adapter === "hand" ? "You post there yourself" : `${a.environment === "test" ? "Practice channel" : "Real channel"}, ${a.status === "connected" ? "sending is possible" : "not connected"}`)),
      x?.stopped ? button("resume", { scope: `ch:${a.id}`, epoch: x.epoch }, { label: "Resume", perm: "resume", ic: "play", done: () => d.close() }) : h("button", { type: "button", onclick: () => { d.close(); stop(a); } }, icon("pause", 18), "Pause"));
  });
  const d = dialog("Pause a channel", h("div", h("p", "Nothing new goes to a paused channel. Everything else goes on."), h("ul.list", list)));
}

function notices(ctx) {
  const s = store.state, out = [];
  if (halt) out.push(haltBox());
  if (!s) return out;
  const all = [["install", s.stop.scopes.install], [`ws:${store.ws}`, s.stop.scopes[`ws:${store.ws}`]]].find(([, x]) => x?.stopped), one = channels(s).filter((a) => s.stop.scopes[`ch:${a.id}`]?.stopped);
  if (!s.stop.verified) out.push(h("div.notice.t-failed", { key: "unverified", role: "alert" }, icon("warn"), h("p", h("strong", "Publishing is held. "), `The stop record cannot be verified. ${s.stop.problem || ""}`)));
  if (all && halt?.state !== "done") out.push(h("div.notice.t-failed", { key: "stopped" }, icon("stop"), h("p", h("strong", "All publishing is stopped "), `since ${stamp(all[1].at)}. ${all[1].reason || ""}`), button("resume", { scope: all[0], epoch: all[1].epoch }, { label: "Resume publishing", perm: "resume", ic: "play" })));
  for (const a of all ? [] : one) out.push(h("div.notice.t-hold", { key: "p" + a.id }, icon("pause"), h("p", h("strong", `${a.label} is paused `), `since ${stamp(s.stop.scopes[`ch:${a.id}`].at)}.`), button("resume", { scope: `ch:${a.id}`, epoch: s.stop.scopes[`ch:${a.id}`].epoch }, { label: "Resume", perm: "resume", ic: "play" })));
  if (s.mode === "recovering") out.push(h("div.notice.t-hold", { key: "rec" }, icon("recovery"), h("p", h("strong", "Brought back from a backup. "), "Everything is read-only until you finish the recovery."), h("a.btn", { href: "#/recovery" }, "Continue the recovery")));
  if (s.mode === "replaced") out.push(h("div.notice.t-failed", { key: "rep" }, icon("warn"), h("p", h("strong", "Another computer took over this installation. "), "This copy can be read but never publishes.")));
  if (store.line === "offline" && store.quit) out.push(h("div.notice.t-off", { key: "quit", role: "status" }, icon("minus"), h("p", h("strong", "The app is switched off. "), "Its icon on this computer starts it again, and this page goes on by itself.")));
  else if (store.line === "offline") out.push(h("div.notice.t-failed", { key: "off", role: "alert" }, icon("warn"), h("p", h("strong", "The app does not answer. "), `You see what it confirmed ${ago(store.seen, Date.now())}. Posts may have gone out since then.`), h("a.btn", { href: "/recovery", target: "_blank", rel: "noopener" }, "Open the recovery page")));
  if (store.history) out.push(h("div.notice.t-review", { key: "past" }, icon("history"), h("p", h("strong", `You are looking at ${stamp(store.at)}. `), "This is what the screens showed then. Nothing can be changed here."), h("button", { type: "button", onclick: () => travel(null) }, "Back to now")));
  if (s.workspace.practice && ctx.name === "home") out.push(h("div.notice.quiet", { key: "practice" }, icon("help"), h("p", h("strong", "Practice workspace. "), "Nothing here can reach a real channel, so you can try everything.")));
  return out;
}

function haltBox() {
  const x = halt, who = x.account ? x.account.label : "All publishing", close = h("button.ghost", { type: "button", "aria-label": "Close this message", onclick: () => { halt = null; store.tell("halt"); } }, icon("cross"));
  if (x.state === "sending") return h("div.notice.big.t-hold", { key: "halt", role: "alert" }, icon("stop", 28), h("p", h("strong", "Stopping… "), "Waiting for the app to confirm."));
  if (x.state === "refused") return h("div.notice.big.t-failed", { key: "halt", role: "alert" }, icon("warn", 28), h("p", h("strong", "Not stopped. "), x.why), close);
  if (x.state === "unconfirmed") return h("div.notice.big.t-failed", { key: "halt", role: "alert" }, icon("warn", 28), h("div.grow", h("p", h("strong", "The stop is not confirmed. "), `The app has not answered for ${span(performance.now() - x.at)}. Posts may still go out. This window keeps trying every second.`), h("p", "On the computer that runs the app you can also use the recovery page. Its stop works without the app.")), h("a.btn", { href: "/recovery", target: "_blank", rel: "noopener" }, "Open the recovery page"), close);
  const f = x.answer.in_flight || [], n = f.length;
  return h("div.notice.big.t-out", { key: "halt", role: "alert" }, icon("stop", 28), h("div.grow", h("p", h("strong", `${who} ${x.account ? "is paused" : "is stopped"}. `), `The app confirmed it at ${time(x.answer.committed_at)}, ${(x.ms / 1000).toFixed(1)} s after you pressed. Nothing new is sent.`),
    n ? h("p", `${n} ${n === 1 ? "post was" : "posts were"} already with a platform: `, f.map((o, i) => [i ? ", " : "", h("a", { href: `#/${o.at || `delivery/${o.op}`}` }, o.title || o.op)]), ". Each one is followed until its outcome is known.") : h("p", "Nothing was on its way.")), close);
}

// search ------------------------------------------------------------------------------------------------------------
let actions = null;
export async function find() {
  if ($("dialog.finder")) return;
  const t0 = performance.now();
  if (!actions || actions.ws !== store.ws) actions = { ws: store.ws, list: await read("commands").then((r) => r.actions).catch(() => []) };
  const input = h("input#find", { type: "text", role: "combobox", "aria-expanded": "true", "aria-controls": "found", "aria-autocomplete": "list", "aria-label": "Find a page or an action", placeholder: "Try “limit”, “voice”, “Vietnam” or “stop”", autocomplete: "off", spellcheck: "false" });
  const list = h("ul#found", { role: "listbox", "aria-label": "Results" });
  let at = 0, now = [];
  const all = () => [
    { label: "Stop all publishing", words: "halt emergency", ic: "stop", do: () => stop() }, { label: "Pause a channel", words: "stop destination", ic: "pause", do: pausePick },
    ...Object.values(PAGES).filter((p) => p.group).map((p) => ({ label: p.label, words: p.words, ic: p.icon, note: "Page", do: () => go(p.key) })),
    ...actions.list.filter((a) => a.name !== "stop.all" && a.name !== "stop.channel" && a.name !== "resume").map((a) => ({ label: a.label, words: a.words, ic: a.danger ? "warn" : "edit", note: a.why || (a.needs_pick ? `On the page ${PAGES[HOME[a.view] || a.view]?.label || "Board"}` : a.text), off: a.why, do: () => (a.why ? toast(a.why, { tone: "bad" }) : a.needs_pick ? go(HOME[a.view] || a.view) : act(a.name)) })),
    ...(store.state?.features || []).filter((f) => f.page).map((f) => ({ label: f.title, words: f.help || "", ic: "added", note: "Added here", do: () => go(`feature/${f.key}`) })),
    ...store.stories().map((s) => ({ label: s.title, words: s.kind, ic: "board", note: "Story", do: () => go(`story/${s.id}`) })),
    ...store.editions().map((e) => ({ label: e.title, words: `${e.lang} ${e.market} ${NAMES[e.lang] || ""}`, ic: e.film ? "clips" : "eye", note: e.film ? "Clip" : `${NAMES[e.lang]?.split(" ")[0]} edition`, do: () => go(`edition/${e.id}`) })),
  ];
  const score = (x, words) => { const l = x.label.toLowerCase(), w = `${l} ${x.words.toLowerCase()}`; let n = 0; for (const q of words) { if (!w.includes(q)) return 0; n += l.startsWith(q) ? 4 : l.includes(` ${q}`) || l.includes(q) ? 3 : 1; } return n; };
  const show = () => {
    const words = input.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
    now = words.length ? all().map((x) => [score(x, words), x]).filter(([n]) => n).sort((a, b) => b[0] - a[0]).slice(0, 12).map(([, x]) => x) : all().slice(0, 9);
    at = Math.min(at, Math.max(0, now.length - 1));
    fill(list, now.length ? now.map((x, i) => h("li", { id: `r${i}`, role: "option", "aria-selected": String(i === at), class: `${i === at ? "on" : ""} ${x.off ? "is-off" : ""}`, onmousemove: () => { if (at !== i) { at = i; show(); } }, onclick: () => pick(i) }, icon(x.ic, 18), h("span.grow", x.label), x.note && h("span.sub", x.note))) : h("li.none", "Nothing has this name. Try another word, or open Help."));
    input.setAttribute("aria-activedescendant", now.length ? `r${at}` : "");
    $(".on", list)?.scrollIntoView({ block: "nearest" });
  };
  const pick = (i) => { const x = now[i]; if (!x) return; d.close(); touch("search", input.value.slice(0, 60), performance.now() - t0); x.do(); };
  input.addEventListener("input", () => { at = 0; show(); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); at = (at + (e.key === "ArrowDown" ? 1 : -1) + now.length) % Math.max(1, now.length); show(); } else if (e.key === "Enter") { e.preventDefault(); if (!now.length) touch("no_result", input.value.slice(0, 60)); pick(at); }
  });
  const d = dialog("Find a page or an action", h("div", input, list));
  d.classList.add("finder");
  show();
  input.focus();
}
const HOME = { authority: "destinations", home: "home" };
const NAMES = { en: "English United States", ko: "Korean South Korea", vi: "Vietnamese Vietnam", ja: "Japanese Japan", hi: "Hindi India" };
addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k" && store.session?.signed_in) { e.preventDefault(); find(); } });
export { Refused };
