// The panel beside the board and the globe. Both views show exactly this for the same selection.
import { h, icon } from "./dom.js";
import { ACCOUNT, EDITION, LANGS, MARKETS, MODE, OP, ORDER, SOURCE, STORY, ago, badge, lang, plural, quietNow, secs, span, stamp, time } from "./fmt.js";
import { button } from "./forms.js";
import { store } from "./store.js";

export const link = (kind, id, text) => h("a", { href: `#/${kind}/${id}` }, text);
const pick = (kind, id, body, cls = "") => h("button.pick", { type: "button", class: cls, onclick: () => store.pick(kind, id) }, body);
const facts = (...rows) => h("dl.facts", rows.filter((r) => r && r[1] != null && r[1] !== "").map(([k, v]) => [h("dt", k), h("dd", v)]));
/** Why something stands still, as a list that starts from the cause. */
const why = (text) => text && h("p.because", icon("warn", 18), h("span", text));

function editionPanel(e) {
  const s = store.story(e.story), ops = store.state.ops.filter((o) => o.edition === e.id), now = store.now();
  return [h("p.sub", `${lang(e.lang)} edition for ${LANGS[e.lang]?.[2]}`), h("h2", { lang: e.lang }, e.title || s?.title), badge(EDITION, e.state), why(e.why),
    e.digest && h("button.cover", { type: "button", onclick: () => (location.hash = `#/edition/${e.id}`), "aria-label": `Open and play the ${lang(e.lang)} video` }, h("img", { src: `/api/w/${store.ws}/file/${e.id}/cover.jpg`, alt: "", loading: "lazy", width: 108, height: 192 }), h("span", icon("play", 26), secs(e.duration_ms))),
    facts(["Story", s && pick("story", s.id, s.title)], ["Checks", e.verdict === "clean" ? "No problem found by the automatic checks" : e.problems?.length ? e.problems.join(" ") : e.verdict || "Not run yet"], ["Voice", e.voice_title], ["Revision", e.revision], ["Changed", ago(e.updated_at, now)], ["Story ends", s?.expires_at && `${stamp(s.expires_at)}, ${ago(s.expires_at, now)}`]),
    ops.length ? h("div", h("h3", "Deliveries"), h("ul.list", ops.map((o) => h("li", h("div.grow", pick("account", o.account, o.to), h("div", badge(OP, o.state)), o.why && h("div.sub", o.why)), h("a.btn.small", { href: `#/delivery/${o.id}` }, "Record"))))) : null,
    h("div.actions", h("a.btn.primary", { href: `#/edition/${e.id}` }, e.state === "review" ? "Review it" : "Open the edition"), button("edition.voice", { id: e.id, version: e.version }, { label: "Change the voice", perm: "edition.write" }))];
}

function storyPanel(s) {
  const eds = ORDER.map((l) => s.editions[l]).filter(Boolean), now = store.now();
  return [h("p.sub", "Story"), h("h2", s.title), badge(STORY, s.state), why(s.why), s.angle && h("p", s.angle),
    facts(["Happens", s.event_at && `${stamp(s.event_at)}, ${ago(s.event_at, now)}`], ["Out of date", s.expires_at && `${stamp(s.expires_at)}, ${ago(s.expires_at, now)}`], ["Checked with", (s.sources || []).length ? s.sources.map((k, i) => [i ? ", " : "", pick("source", k, store.source(k)?.name || k)]) : "No source is linked yet"]),
    h("h3", "Editions"), h("ul.list", eds.map((e) => h("li", h("div.grow", pick("edition", e.id, lang(e.lang)), e.why && h("div.sub", e.why)), badge(EDITION, e.state)))), !eds.length && h("p.sub", "No edition is made yet."),
    h("div.actions", h("a.btn.primary", { href: `#/story/${s.id}` }, "Open the story"), button("story.withdraw", { id: s.id }, { label: "Drop the story", perm: "story.write" }))];
}

function sourcePanel(x) {
  const st = store.stories().filter((s) => (s.sources || []).includes(x.key)), now = store.now();
  return [h("p.sub", "Source"), h("h2", x.name), badge(SOURCE, x.health), why(x.health !== "live" && x.why),
    facts(["Last good read", ago(x.last_ok_at, now)], ["Newest item", x.last_event_at ? ago(x.last_event_at, now) : "none"], ["Place", x.place], ["Used by", st.length ? st.map((s, i) => [i ? ", " : "", pick("story", s.id, s.title)]) : "No open story"]),
    h("div.actions", h("a.btn", { href: "#/sources" }, "All sources"), button("source.run", {}, { label: "Read all sources now", perm: "source.run" }))];
}

function accountPanel(a) {
  const ops = store.state.ops.filter((o) => o.account === a.id), stop = store.state.stop.scopes[`ch:${a.id}`], now = store.now();
  return [h("p.sub", a.environment === "test" ? "Practice destination" : "Destination"), h("h2", a.label), stop?.stopped ? h("span.badge.t-hold", icon("pause", 16), "Paused") : badge(ACCOUNT, a.status), h("p", a.status_detail),
    facts(["How it works", `${MODE[a.mode] || a.mode}. ${{ observe: "It only finds and ranks topics.", review: "Every post waits for your approval.", autopilot: "Clean editions are approved within your limits." }[a.mode] || ""}`], ["Languages", a.langs.map(lang).join(", ")], ["Widest audience", { private: "Only you", unlisted: "People with the link", public: "Everyone" }[a.visibility_max]], ["Distance between posts", a.spacing_ms ? span(a.spacing_ms) : "none"], ["Posts a day", a.daily_cap], ["Quiet hours", a.quiet?.length ? `${a.quiet.map((q) => q.join(" to ")).join(", ")}${quietNow(a.quiet, a.tz, now) ? ", now" : ""}` : "none"]),
    h("h3", "Deliveries"), ops.length ? h("ul.list", ops.slice(0, 8).map((o) => h("li", h("div.grow", pick("edition", o.edition, `${lang(o.lang)}: ${o.title}`), o.why && h("div.sub", o.why)), badge(OP, o.state)))) : h("p.sub", "Nothing was sent here yet."),
    h("div.actions", h("a.btn", { href: "#/destinations" }, "Settings and permissions"))];
}

function marketPanel(m) {
  const c = MARKETS[m], eds = store.editions().filter((e) => e.market === m), now = store.now();
  return [h("p.sub", "Market"), h("h2", c.name), h("p", `It is ${time(now, c.tz)} in ${c.city}.`), h("ul.list", eds.map((e) => h("li", h("div.grow", pick("edition", e.id, h("span", { lang: e.lang }, e.title || store.story(e.story)?.title)), e.why && h("div.sub", e.why)), badge(EDITION, e.state)))), !eds.length && h("p.sub", "No edition for this market yet."),
    h("div.actions", h("a.btn", { href: `#/rising?market=${m}` }, icon("rising", 18), "What is rising here"))];
}

function causePanel(c) {
  const eds = c.editions, marks = [...new Set(eds.map((e) => MARKETS[e.market]?.name))];
  return [h("p.sub", "What stands still"), h("h2", c.text), h("p", eds.length ? `It stops ${plural(eds.length, "edition")} in ${marks.join(", ")}.` : c.stories.length ? `It stops ${plural(c.stories.length, "story", "stories")}.` : "It stops nothing that is open."),
    c.stories.length ? h("ul.list", c.stories.map((s) => h("li", h("div.grow", pick("story", s.id, s.title)), badge(STORY, s.state)))) : null,
    eds.length ? h("ul.list", eds.map((e) => h("li", h("div.grow", pick("edition", e.id, `${lang(e.lang)}: ${store.story(e.story)?.title || ""}`)), badge(EDITION, e.state)))) : null,
    h("div.actions", h("a.btn.primary", { href: "#/inbox" }, "Open the inbox"), c.source && h("a.btn", { href: "#/health" }, "Open health"))];
}

/** What is selected, or how to begin. */
export function side() {
  const s = store.sel, st = store.state;
  let body = null;
  if (s) {
    const x = { story: () => store.story(s.id), edition: () => store.edition(s.id), source: () => store.source(s.id), account: () => store.account(s.id), market: () => MARKETS[s.id], cause: () => store.causes().find((c) => c.id === s.id) }[s.kind]?.();
    if (x) body = { story: storyPanel, edition: editionPanel, source: sourcePanel, account: accountPanel, market: () => marketPanel(s.id), cause: causePanel }[s.kind](x);
    else body = [h("h2", "This is not here any more"), h("p", store.history ? "It did not exist at this time." : "It was replaced or removed since you selected it."), h("button", { type: "button", onclick: () => store.pick(null) }, "Clear the selection")];
  }
  const held = store.editions().filter((e) => e.state === "held").length + st.stories.filter((x) => x.state === "held").length, stuck = store.causes();
  return h("aside.sidepanel", { key: "sidepanel", "aria-label": "Details of the selection" },
    body ? [h("button.ghost.close", { type: "button", "aria-label": "Clear the selection", onclick: () => store.pick(null) }, icon("cross")), h("div", { key: `${s.kind}:${s.id}` }, body)]
      : [h("h2", "Select anything"), h("p", "You see what it depends on, what depends on it, and what you can do."), facts(["Stories", plural(st.stories.length, "story", "stories")], ["Editions", store.editions().length], ["Waiting for you", store.editions().filter((e) => e.state === "review").length], ["On hold", held], ["Sources live", `${st.sources.filter((x) => x.health === "live").length} of ${st.sources.length}`]), h("h3", "What stands still"), stuck.length ? h("ul.list", stuck.slice(0, 8).map((c) => h("li", { key: c.id }, h("div.grow", pick("cause", c.id, c.text), h("div.sub", c.editions.length ? `${plural(c.editions.length, "edition")}, ${plural(new Set(c.editions.map((e) => e.market)).size, "market")}` : c.stories.length ? plural(c.stories.length, "story", "stories") : "Nothing open depends on it")), icon("warn", 18)))) : h("p.sub", "Nothing is on hold.")]);
}

/** Filters, view switch and time, the same on both views. */
export function controls(ctx, view) {
  const f = store.filter, set = (p) => store.put({ filter: { ...store.filter, ...p } }); // as it is at the press: a second choice may come before the page is drawn again
  const near = store.moments.length ? store.moments : [];
  return h("div.filters", { key: "filters" },
    h("div.tabs", { role: "group", "aria-label": "View" }, h("button", { type: "button", "aria-pressed": String(view === "board"), onclick: () => ctx.go("board") }, icon("board", 18), "Board"), h("button", { type: "button", "aria-pressed": String(view === "globe"), onclick: () => ctx.go("globe") }, icon("globe", 18), "Globe")),
    h("label", "Market", h("select", { value: f.market, onchange: (e) => set({ market: e.target.value }) }, h("option", { value: "*" }, "All five"), ORDER.map((l) => h("option", { value: LANGS[l][1], selected: f.market === LANGS[l][1] }, LANGS[l][2])))),
    h("label", "State", h("select", { value: f.state, onchange: (e) => set({ state: e.target.value }) }, h("option", { value: "*" }, "Any"), Object.entries(EDITION).filter(([k]) => k !== "none").map(([k, v]) => h("option", { value: k, selected: f.state === k }, v[0])))),
    h("label", "Words", h("input", { type: "search", value: f.q, placeholder: "Title or topic", oninput: (e) => set({ q: e.target.value }) })),
    h("label", "Time", h("select", { value: store.at ?? "", onchange: (e) => ctx.travel(e.target.value ? Number(e.target.value) : null), onfocus: () => ctx.moments?.() }, h("option", { value: "" }, "Now"), near.map((m) => h("option", { value: m, selected: m === store.at }, stamp(m))), store.at && !near.includes(store.at) && h("option", { value: store.at, selected: true }, stamp(store.at)))),
    (f.market !== "*" || f.state !== "*" || f.q) && h("button", { type: "button", onclick: () => set({ market: "*", state: "*", q: "" }) }, "Clear filters"));
}
