import { h, icon } from "../dom.js";
import { LANGS, SOURCE, STORY, ago, badge, count, lang, stamp } from "../fmt.js";
import { button, safe } from "../forms.js";
import { read } from "../net.js";
import { choose } from "../parts.js";
import { store } from "../store.js";

const WINDOW = { hour: "Hour", day: "Day", week: "Week", month: "Month", quarter: "Quarter", year: "Year" };
const PLATFORM = { web_news: "World news", official: "Official bulletins", sky: "Sky calendar", youtube: "YouTube", tiktok: "TikTok", instagram: "Instagram", facebook: "Facebook", podcast: "Podcasts" };
const UNSURE = { high: "High", medium: "Medium", low: "Low" };
const PICK = ["platform", "category", "lang", "market", "slot"];

function item(x, now) {
  const w = x.why, n = w.numbers || {}, c = x.coverage || {};
  return h("li.opp", { key: x.id }, h("span.rank.num", { "aria-label": `Rank ${x.rank}` }, x.rank),
    h("div.grow", h("h2", { lang: x.lang }, x.title), x.story && h("div.actions", h("a.btn.small.primary", { href: `#/story/${x.story.id}` }, "Open the story", h("span.sr", ` about ${x.title}`)), badge(STORY, x.story.state)), h("p.sub", `${PLATFORM[x.platform] || x.platform}, ${lang(x.lang)}, ${x.category}. ${x.event_at > now ? "Happens" : "First seen"} ${ago(x.event_at, now)}, useful until ${stamp(x.expires_at)}.`),
      h("dl.why", h("dt", "Observed"), h("dd", w.momentum, " ", w.saturation), h("dt", "Not answered yet"), h("dd", (w.unanswered || []).length ? w.unanswered.join(", ") : "Nothing obvious"), h("dt", "Our angle"), h("dd", w.angle), h("dt", "Uncertainty"), h("dd", `${UNSURE[w.uncertainty] || w.uncertainty}. ${w.ready || ""}`)),
      h("details", { key: "d" }, h("summary", "How it was measured"), h("dl.facts", h("dt", "Score"), h("dd", `${x.score} from momentum ${n.momentum}, reach ${n.reach}, saturation ${n.saturation}, fit ${n.fit}`), h("dt", "Counted"), h("dd", `${count(n.articles || 0)} articles, ${count(n.outlets || 0)} separate reports`), h("dt", "Window"), h("dd", `${c.hours_seen ?? "?"} of ${c.hours_wanted ?? "?"} hours stored. ${c.gap || ""}`), h("dt", "Read from"), h("dd", c.source || ""), h("dt", "Fit"), h("dd", w.fit), h("dt", "Why people care"), h("dd", w.why_people_care), w.sample?.url && [h("dt", "One example"), h("dd", h("a", { href: safe(w.sample.url), target: "_blank", rel: "noopener noreferrer" }, w.sample.title || w.sample.domain, icon("external", 14)))], h("dt", "Limits"), h("dd", c.note || "")))));
}

export default {
  read(ctx) { const q = new URLSearchParams({ window: store.window, ...Object.fromEntries(PICK.filter((k) => ctx.query[k]).map((k) => [k, ctx.query[k]])) }); return read(`rising?${q}`); },
  view(ctx) {
    const d = ctx.data, now = store.now(), f = ctx.query, set = (p) => { choose(ctx, p); ctx.reload(); };
    const sel = (k, label, all, name) => h("label", label, h("select", { value: f[k] || "", onchange: (e) => set({ [k]: e.target.value }) }, h("option", { value: "" }, all), (d?.choices?.[k] || []).map((v) => h("option", { value: v, selected: f[k] === v }, name(v)))));
    return [h("div.head", { key: "h" }, h("h1", "Rising"), h("p", "Topics that are growing faster than usual. They are leads only: nothing is made before primary sources confirm it."), h("div.actions", button("source.run", {}, { label: "Read the sources now", ic: "source", perm: "source.run" }))),
      h("div.filters", { key: "f" }, h("div.tabs", { role: "group", "aria-label": "Time window" }, (d?.windows || Object.keys(WINDOW)).map((w) => h("button", { type: "button", key: w, "aria-pressed": String(store.window === w), onclick: () => { store.put({ window: w }, "window"); ctx.reload(); } }, WINDOW[w] || w))),
        sel("platform", "Source", "All that we may read", (v) => PLATFORM[v] || v), sel("category", "Category", "All", (v) => v[0].toUpperCase() + v.slice(1)), sel("lang", "Language", "All", lang), sel("market", "Market", "All", (v) => Object.values(LANGS).find((x) => x[1] === v)?.[2] || v),
        h("label", "Measured at", h("select", { value: f.slot || "", onchange: (e) => set({ slot: e.target.value }) }, h("option", { value: "" }, "Latest hour"), (d?.slots || []).map((s) => h("option", { value: s, selected: String(f.slot) === String(s) }, stamp(s)))))),
      !d ? h("p.wait", { key: "w" }, "Reading…") : [
        h("p.sub", { key: "n" }, d.slot ? `Measured to ${stamp(d.slot)}. ${d.items.length} shown of ${d.eligible} eligible. ` : "Not measured yet. ", d.note),
        d.items.length ? h("ol.opps", { key: "l" }, d.items.map((x) => item(x, now))) : h("div.empty", { key: "e" }, h("p", "Nothing is eligible for this choice."), h("p.sub", "The list is never filled up with weak topics.")),
        h("section", { key: "g" }, h("h2", "What this list does not see"), h("ul.list", d.gaps.map((g) => h("li", { key: g.source }, h("div.grow", h("strong", g.source), h("div.sub", g.why)), badge(SOURCE, g.health))), (d.not_read || []).map((g) => h("li", { key: g.subject + g.use }, h("div.grow", h("strong", { youtube: "YouTube", facebook: "Facebook", instagram: "Instagram", tiktok: "TikTok" }[g.subject.split("@")[0]] || g.subject), h("div.sub", g.conditions)), badge(SOURCE, "blocked"))))),
      ]];
  },
};
