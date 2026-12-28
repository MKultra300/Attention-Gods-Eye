// Pieces that several pages share.
import { h, icon } from "./dom.js";
import { clip, stamp } from "./fmt.js";
import { button, safe } from "./forms.js";
import { store } from "./store.js";

export const head = (title, text, ...actions) => h("div.head", { key: "h" }, h("h1", title), text && h("p", text), actions.length ? h("div.actions", actions) : null);
export const facts = (...rows) => h("dl.facts", rows.filter((r) => r && r[1] != null && r[1] !== "").map(([k, v]) => [h("dt", k), h("dd", v)]));
export const because = (text, more) => text && h("p.because", icon("warn", 18), h("span", text), more);
export const out = (url, text) => h("a", { href: safe(url), target: "_blank", rel: "noopener noreferrer" }, text, icon("external", 14));
/** What somebody picked on a page stands in its address. A reload, the way back and a saved link bring it back, and a link that asks for something else is answered. */
export function choose(ctx, p) {
  const q = Object.fromEntries(Object.entries({ ...ctx.query, ...p }).filter(([, v]) => v)), n = String(new URLSearchParams(q));
  history.replaceState(null, "", `#/${[ctx.name, ...ctx.arg.map(encodeURIComponent)].join("/")}${n && `?${n}`}`);
  Object.assign(ctx, { query: q, at: location.hash });
  ctx.redraw();
}
/** The words go to the clipboard while this page still has the focus: a new tab takes it a moment later. Says whether it worked. */
export function copy(text) {
  const t = h("textarea.sr", { readonly: true, tabindex: "-1", value: text }), at = document.activeElement;
  (document.querySelector("dialog[open]") || document.body).append(t); // behind an open dialog nothing can be marked
  t.focus({ preventScroll: true });
  t.select();
  let ok = false;
  try { ok = document.activeElement === t && document.execCommand("copy"); } catch { /* the other way follows */ }
  t.remove();
  at?.focus?.({ preventScroll: true });
  return ok || !navigator.clipboard ? Promise.resolve(ok) : navigator.clipboard.writeText(text).then(() => true, () => false);
}
export const wait = () => h("p.wait", { key: "wait", role: "status" }, "Reading…");
/** The picture of a film on the lists, with its length. */
export const thumb = (x, w) => h("div.pic", x.picture ? h("img", { loading: "lazy", src: `/api/w/${store.ws}/viral/picture/${x.id}`, alt: "", width: 320, height: 180 }) : icon("clips", w), x.seconds > 0 && h("span.long", clip(x.seconds * 1000)));
const NEED = { "edition.redo": "edition.write", resume: "resume", "op.retry": "edition.approve" }, OF = { edition: "edition", story: "story", recall: "recall", delivery: "op" };
/** What to press against one problem. The server names the remedy, this turns it into a button or a link. `at` says which edition, story, delivery or account is meant. */
export function remedy(fix, at = {}, cls = "small") {
  if (!fix?.label) return null;
  if (fix.do === "resume") {
    const s = store.state?.stop.scopes || {}, scope = ["install", `ws:${store.ws}`, `ch:${at.account}`].find((k) => s[k]?.stopped);
    return scope ? button("resume", { scope, epoch: s[scope].epoch }, { label: fix.label, cls, perm: "resume", ic: "play" }) : null;
  }
  if (fix.do) return button(fix.do, fix.do.startsWith("edition.") ? { id: at.edition, version: store.edition(at.edition)?.version } : { id: fix.ref || at.op }, { label: fix.label, cls, perm: NEED[fix.do] });
  const id = OF[fix.view] && (fix.ref || at[OF[fix.view]]);
  return h("a.btn", { class: cls, href: `#/${fix.view}${id ? `/${id}` : ""}` }, fix.label);
}
/** Every reason why something does not go out, each beside what to press against it. */
export const reasons = (hold, at) => h("ul.reasons", hold.map((x, i) => h("li", { key: x.code + i, "data-role": "reason" }, icon("hold", 16), h("span.grow", x.pre && h("strong", `${x.pre}: `), x.text), remedy(x.fix, at))));

/** Columns are [title, cell, right-aligned]. The first column names the row. */
export const table = (caption, cols, rows, key = (r, i) => r.id || i) => h("div.scroll", h("table", caption && h("caption", caption), h("thead", h("tr", cols.map(([t, , r]) => h("th", { scope: "col", class: r ? "r" : "" }, t)))), h("tbody", rows.map((x, i) => h("tr", { key: key(x, i) }, cols.map(([, f, r], j) => h(j ? "td" : "th", { scope: j ? null : "row", class: r ? "r" : "" }, f(x))))))));

/** How much of a limit is used: spent, reserved, free. The numbers stand beside it. */
export function meter(parts, total, label) {
  const sum = Math.max(total, parts.reduce((n, p) => n + p[1], 0)) || 1;
  return h("div.meter", { role: "img", "aria-label": label }, parts.filter((p) => p[1] > 0).map(([k, n]) => h("span", { class: "m-" + k, css: { width: `${(n / sum) * 100}%` } })));
}

const SLOT = { on_time: ["On time", "out"], late: ["Late", "review"], catch_up: ["Caught up later", "making"], partial: ["Partial", "review"], failed: ["Failed", "failed"], missed: ["Missed", "failed"], running: ["Running", "making"] };
/** One mark for every slot of a schedule, oldest left. Shape and height carry the state as well as colour. */
export function slots(list, every) {
  if (!list.length) return h("p.sub", "No run is due yet.");
  const state = (s) => (s.state === "failed" || s.state === "missed" ? s.state : s.state === "partial" ? "partial" : s.state === "ok" ? s.start_kind || "on_time" : "running");
  const seen = [...new Set(list.map(state))];
  return h("div.slots", h("div.slotrow", { role: "img", "aria-label": `${list.length} runs: ${seen.map((k) => `${list.filter((s) => state(s) === k).length} ${SLOT[k]?.[0].toLowerCase() || k}`).join(", ")}` }, list.map((s) => h("i", { class: `s-${state(s)} t-${SLOT[state(s)]?.[1] || "off"}`, title: `${stamp(s.slot_at)}: ${SLOT[state(s)]?.[0] || state(s)}` }))),
    h("p.sub.legend", seen.map((k) => h("span", { class: "t-" + (SLOT[k]?.[1] || "off") }, h("i", { class: `s-${k}` }), `${SLOT[k]?.[0] || k} ${list.filter((s) => state(s) === k).length}`)), h("span", `${stamp(list[0].slot_at)} to ${stamp(list[list.length - 1].slot_at)}`)));
}
export { every };
const every = (ms) => (ms % 86400000 === 0 ? (ms === 86400000 ? "every day" : `every ${ms / 86400000} days`) : ms % 3600000 === 0 ? (ms === 3600000 ? "every hour" : `every ${ms / 3600000} hours`) : `every ${Math.round(ms / 60000)} minutes`);
