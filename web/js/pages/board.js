import { h, icon } from "../dom.js";
import { ACCOUNT, EDITION, LANGS, MARKETS, OP, ORDER, SOURCE, STORY, ago, badge, lang, plural, stamp, time, toneOf } from "../fmt.js";
import { read } from "../net.js";
import { controls, side } from "../side.js";
import { store } from "../store.js";

/** The moments that can be looked back at. They are only asked for when someone opens the list. */
export async function moments(ctx) {
  try { const m = await read("moments"); const step = Math.max(1, Math.floor(m.at.length / 60)); store.moments = m.at.filter((_, i) => i % step === 0).reverse(); ctx.redraw(); } catch { /* the list stays short */ }
}
const mark = (rel, set, id) => (rel ? (rel[set].has(id) ? "on" : "dim") : "");
const press = (kind, id) => ({ type: "button", "aria-pressed": String(store.sel?.kind === kind && store.sel.id === id), onclick: () => (store.sel?.kind === kind && store.sel.id === id ? store.pick(null) : store.pick(kind, id)) });

function cell(s, l, rel) {
  const e = s.editions[l], f = store.filter;
  if (!e) return h("td.cell", { key: l }, h("span.tile.none", h("span.badge.t-off", icon("minus", 16), "Not made")));
  const off = f.state !== "*" && e.state !== f.state, ops = store.state.ops.filter((o) => o.edition === e.id);
  return h("td.cell", { key: l }, h("button.tile", { ...press("edition", e.id), class: `t-${toneOf(EDITION, e.state)} ${mark(rel, "editions", e.id)} ${off ? "dim" : ""}` },
    h("span.sr", `${lang(l)}, ${s.title}: `), badge(EDITION, e.state), e.why ? h("span.sub.clip", e.why) : e.digest ? h("span.sub", `${Math.round(e.duration_ms / 1000)} s, revision ${e.revision}`) : null,
    ops.map((o) => h("span.tiny", { class: `t-${toneOf(OP, o.state)}` }, icon(OP[o.state]?.[1], 14), `${o.to}: ${OP[o.state]?.[0].toLowerCase()}`))));
}

export default {
  enter(ctx) { ctx.moments = () => moments(ctx); if (!store.moments.length) moments(ctx); },
  view(ctx) {
    const st = store.state, rows = store.shown(), rel = store.related(), f = store.filter, langs = ORDER.filter((l) => f.market === "*" || LANGS[l][1] === f.market), now = store.now();
    ctx.moments ||= () => moments(ctx);
    return [h("div.head", { key: "h" }, h("h1", "Board"), h("p", "Each row is a story, each column a market. Select anything to see what belongs to it.")),
      controls(ctx, "board"),
      h("div.work", { key: "work" },
        h("div.flowmap", { key: "map" },
          h("section.lane", { key: "src", "aria-label": "Sources" }, h("h2", "Sources"), h("ul", st.sources.map((x) => h("li", { key: x.key }, h("button.node", { ...press("source", x.key), class: `t-${toneOf(SOURCE, x.health)} ${mark(rel, "sources", x.key)}` }, h("span", x.name), badge(SOURCE, x.health)))))),
          h("section.matrix", { key: "mx", "aria-label": "Stories and editions" }, h("h2", rows.length === st.stories.length ? plural(rows.length, "story", "stories") : `${rows.length} of ${st.stories.length} stories`),
            rows.length ? h("div.scroll", h("table", h("thead", h("tr", h("th", { scope: "col" }, "Story"), langs.map((l) => { const m = MARKETS[LANGS[l][1]]; return h("th", { scope: "col", key: l }, h("button.colhead", { ...press("market", LANGS[l][1]), class: mark(rel, "markets", LANGS[l][1]) }, h("span", LANGS[l][2]), h("span.sub.num", time(now, m.tz)))); }))),
              h("tbody", rows.map((s) => h("tr", { key: s.id }, h("th", { scope: "row" }, h("button.storyname", { ...press("story", s.id), class: mark(rel, "stories", s.id) }, h("span", s.title), badge(STORY, s.state), s.why ? h("span.sub.clip", s.why) : s.expires_at && h("span.sub", s.expires_at > now ? `Good until ${stamp(s.expires_at)}` : `Ended ${ago(s.expires_at, now)}`))), langs.map((l) => cell(s, l, rel))))))) :
              h("div.empty", h("p", st.stories.length ? "No story fits these filters." : "There is no story yet. The next hourly run looks for topics that can be verified."), st.stories.length ? h("button", { type: "button", onclick: () => store.put({ filter: { market: "*", state: "*", q: "" } }) }, "Clear filters") : h("a.btn", { href: "#/rising" }, "See what is rising"))),
          h("section.lane", { key: "dst", "aria-label": "Destinations" }, h("h2", "Destinations"), h("ul", st.accounts.map((a) => { const stop = st.stop.scopes[`ch:${a.id}`]?.stopped; return h("li", { key: a.id }, h("button.node", { ...press("account", a.id), class: `t-${stop ? "hold" : toneOf(ACCOUNT, a.status)} ${mark(rel, "accounts", a.id)}` }, h("span", a.label), stop ? h("span.badge.t-hold", icon("pause", 16), "Paused") : badge(ACCOUNT, a.status), a.environment === "test" && h("span.sub", "Practice"))); })))),
        side())];
  },
};
