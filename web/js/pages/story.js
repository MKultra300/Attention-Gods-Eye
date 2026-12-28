import { h, icon } from "../dom.js";
import { EDITION, ORDER, STORY, ago, badge, lang, stamp } from "../fmt.js";
import { button, safe } from "../forms.js";
import { read } from "../net.js";
import { store } from "../store.js";

const CLAIM = { supported: ["Confirmed", "check", "approved"], summary: ["Second-hand", "unknown", "hold"], disputed: ["Sources disagree", "warn", "hold"], unverified: ["Not confirmed", "unknown", "review"], corrected: ["Corrected", "history", "review"], withdrawn: ["Withdrawn", "gone", "off"], expired: ["Out of date", "clock", "off"], refuted: ["Wrong", "warn", "failed"] };
const HOW = { computed: "Calculated here", measured: "Measured here", reported: "Read from the source", secondhand: "Known only from a search summary", owner: "Entered by a person" };
const show = (v) => { try { const o = typeof v === "string" ? JSON.parse(v) : v; return o && typeof o === "object" ? Object.entries(o).map(([k, x]) => `${k.replaceAll("_", " ")}: ${/(^|_)at$/.test(k) && x > 1e12 ? stamp(x) : typeof x === "object" ? JSON.stringify(x) : x}`).join(", ") : String(o); } catch { return String(v); } };

function claim(c, now) {
  const past = c.expires_at && c.expires_at <= now;
  return h("li.claim", { key: c.id, class: c.blocked || c.only_summary ? "open" : "" },
    h("div.claim-top", h("p.grow", c.text), badge(CLAIM, past ? "expired" : c.only_summary && c.status === "supported" ? "summary" : c.status)),
    c.blocked && h("p.because", icon("warn", 18), h("span", c.blocked)),
    c.only_summary && h("div.because", icon("warn", 18), h("div", h("p", "This rests on a search summary. A person has to open the page and confirm what it says before anything public uses it."), button("claim.confirm", { id: c.id }, { label: "Open the page and confirm", perm: "story.write", cls: "small" }))),
    h("details", { key: "d" }, h("summary", `${c.evidence.length} ${c.evidence.length === 1 ? "source" : "sources"}, revision ${c.revision}`),
      h("ul.evidence", c.evidence.map((e) => h("li", h("a", { href: safe(e.url), target: "_blank", rel: "noopener noreferrer" }, e.origin, icon("external", 14)), h("span.sub", ` ${HOW[e.method] || e.method}${e.stance === "contradicts" ? ", says something else" : ""}. ${e.locator || ""} Read ${stamp(e.retrieved_at)}.`), h("p.sub.value", show(e.value))))),
      c.history.length > 1 && h("div", h("h4", "Earlier versions"), h("ul", c.history.map((x) => h("li.sub", `${stamp(x.at)}: ${show(x.value)}`)))),
      c.expires_at && h("p.sub", `Valid until ${stamp(c.expires_at)}.`),
      h("div.actions", button("claim.correct", { id: c.id }, { label: "Correct or withdraw this", perm: "story.write", cls: "small" }))));
}

export default {
  read: (ctx) => read(`story/${ctx.arg[0]}`),
  view(ctx) {
    const d = ctx.data, now = store.now();
    if (!d) return h("p.wait", { role: "status" }, "Reading the story…");
    const need = d.claims.filter((c) => c.blocked || c.only_summary), rest = d.claims.filter((c) => !need.includes(c));
    return [h("a.crumb", { href: "#/board", key: "c" }, "Board"),
      h("div.head", { key: "h" }, h("h1", d.title), badge(STORY, d.state), h("p", d.angle), h("div.actions", button("story.withdraw", { id: d.id }, { label: "Drop the story", perm: "story.write" }))),
      d.hold_reason && h("p.because", { key: "w" }, icon("warn", 18), h("span", d.hold_reason)),
      h("section", { key: "ed" }, h("h2", "Editions"), h("ul.list", ORDER.map((l) => { const e = d.editions[l]; return h("li", { key: l }, h("div.grow", e ? h("a", { href: `#/edition/${e.id}` }, h("strong", lang(l)), " ", h("span", { lang: l }, e.title)) : h("strong", lang(l)), e?.why && h("div.sub", e.why)), badge(EDITION, e?.state || "none"), !e && button("edition.start", { story: d.id, lang: l }, { label: "Make it", perm: "edition.write", cls: "small" })); }))),
      need.length ? h("section", { key: "need" }, h("h2", `${need.length} ${need.length === 1 ? "statement needs" : "statements need"} a person`), h("ul.claims", need.map((c) => claim(c, now)))) : null,
      h("section", { key: "ok" }, h("h2", "What the story says, and how we know"), h("ul.claims", rest.map((c) => claim(c, now)))),
      h("section", { key: "f" }, h("h2", "About this story"), h("dl.facts", h("dt", "Happens"), h("dd", d.event_at ? `${stamp(d.event_at)}, ${ago(d.event_at, now)}` : "No fixed time"), h("dt", "Out of date"), h("dd", d.expires_at ? `${stamp(d.expires_at)}, ${ago(d.expires_at, now)}` : "Never"), h("dt", "Started"), h("dd", stamp(d.created_at)), d.recalls?.length ? [h("dt", "Recalls"), h("dd", d.recalls.map((r) => h("a", { href: `#/recall/${r.id}` }, r.reason)))] : null))];
  },
};
