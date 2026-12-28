import { h, icon } from "../dom.js";
import { ago, badge, stamp } from "../fmt.js";
import { button } from "../forms.js";
import { read } from "../net.js";
import { head, out, wait } from "../parts.js";
import { store } from "../store.js";

const RIGHT = { allowed: ["Allowed", "check", "out"], conditional: ["Needs your confirmation", "lock", "hold"], confirmed: ["Confirmed by you", "check", "out"], denied: ["Not allowed", "cross", "failed"], unknown: ["Not known", "unknown", "hold"], ended: ["Ended or due again", "clock", "hold"] };
const USE = { access: "Read it", storage: "Keep its data", analysis: "Analyse it", rendering: "Use it in a video", scheduling: "Plan posts", publishing: "Publish", analytics: "Measure results" };
const NAME = { youtube: "YouTube", tiktok: "TikTok", instagram: "Instagram", facebook: "Facebook", export: "Download package", silso_sunspots: "Sunspot numbers (SILSO)" };
let q = null, only = "";
/** How many of the uses stand in which state, said in words: "5 allowed, 2 not allowed". */
const tally = (l) => h("span.tally", Object.keys(RIGHT).filter((k) => l.includes(k)).map((k) => h("span.badge", { class: "t-" + RIGHT[k][2] }, icon(RIGHT[k][1], 16), `${RIGHT[k][0]} ${l.filter((x) => x === k).length}`)));

export default {
  read: () => read("rights"),
  view(ctx) {
    const d = ctx.data, now = store.now();
    if (!d) return [head("Rights"), wait()];
    if (q === null) q = ctx.query.q || "";
    const state = (r) => ((r.expires_at && r.expires_at <= now) || (r.recheck_at && r.recheck_at <= now) ? "ended" : r.status === "conditional" && r.confirmed_by ? "confirmed" : r.status);
    const title = (r) => { const [n, env] = r.subject.split("@"); return NAME[n] ? NAME[n] + ({ test: " (practice)", hand: ", posted by you" }[env] || "") : store.source(r.subject)?.name || r.subject.replaceAll("_", " ").replace(/^\w/, (x) => x.toUpperCase()); };
    const rows = d.rights.filter((r) => (!q || `${r.subject} ${title(r)} ${USE[r.use]} ${r.conditions}`.toLowerCase().includes(q.toLowerCase())) && (!only || state(r) === only)), by = new Map();
    for (const r of rows) { const k = `${r.subject_kind}:${r.subject}`; if (!by.has(k)) by.set(k, []); by.get(k).push(r); }
    return [head("Rights", "What the terms of each platform, source and work allow, separately for every use. What nobody has checked counts as not allowed.", button("right.set", {}, { label: "Record a permission", perm: "rights.write" })),
      h("div.filters", { key: "f" }, h("label", "Words", h("input", { type: "search", value: q, oninput: (e) => { q = e.target.value; ctx.redraw(); } })), h("label", "State", h("select", { value: only, onchange: (e) => { only = e.target.value; ctx.redraw(); } }, h("option", { value: "" }, "All"), Object.entries(RIGHT).map(([k, v]) => h("option", { value: k, selected: only === k }, v[0]))))),
      d.due.length ? h("p.because", { key: "due" }, icon("clock", 18), h("span", `${d.due.length} terms are due for a new look within a week.`)) : null,
      h("div.groups", { key: "l" }, [...by].map(([k, list]) => h("details.panel", { key: k, open: !!(q || only || ctx.query.q) }, h("summary", h("strong.grow", title(list[0])), tally(list.map(state))), h("ul.list", list.map((r) => h("li", { key: r.id }, h("div.grow", h("strong", USE[r.use] || r.use), r.account_id !== "*" && h("span.sub", ` for ${store.account(r.account_id)?.label || r.account_id}`), r.market !== "*" && h("span.sub", ` in ${r.market}`), h("div.sub", r.conditions, " ", r.terms_url && out(r.terms_url, "Terms")), h("div.sub", `Checked ${stamp(r.checked_at)}${r.basis === "summary" ? " from a summary, not the page itself" : r.basis === "owner" ? " by you" : ""}. ${r.recheck_at ? `Due again ${ago(r.recheck_at, now)}.` : ""}`)), badge(RIGHT, state(r)), button("right.set", { id: r.id, version: r.version }, { label: r.status === "conditional" && !r.confirmed_by ? "Confirm" : "Change", perm: "rights.write", cls: "small" }))))))),
      !rows.length && h("div.empty", { key: "e" }, h("p", "Nothing fits."))];
  },
};
