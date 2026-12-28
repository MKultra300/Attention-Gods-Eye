import { $, h, icon } from "../dom.js";
import { ACCOUNT, EDITION, LANGS, MARKETS, OP, ORDER, SOURCE, ago, badge, lang, plural, quietNow, stamp, time, toneOf } from "../fmt.js";
import { read, touch } from "../net.js";
import { openStage } from "../scene.js";
import { controls, side } from "../side.js";
import { store } from "../store.js";

let stage = null, opening = null, before = null, news = [], play = 0, flat = localStorage.getItem("attn:flat") === "1", measured = null;
const pick = (kind, id) => (store.sel?.kind === kind && store.sel.id === id ? store.pick(null) : store.pick(kind, id));

/** The picture of this moment, from the same filters and the same selection as the board. */
function picture() {
  const st = store.state, f = store.filter, rel = store.related(), now = store.at ?? store.now(), rows = store.shown();
  const eds = rows.flatMap((s) => Object.values(s.editions)).filter((e) => (f.market === "*" || e.market === f.market) && (f.state === "*" || e.state === f.state)).map((e) => ({ id: e.id, story: e.story, lang: e.lang, market: e.market, state: e.state, tone: toneOf(EDITION, e.state), on: !!rel?.editions.has(e.id), dim: !!rel && !rel.editions.has(e.id) }));
  const markets = ORDER.map((l) => LANGS[l][1]).filter((m) => f.market === "*" || f.market === m).map((m) => ({ id: m, ...MARKETS[m], on: rel ? rel.markets.has(m) : false, quiet: st.accounts.some((a) => quietNow(a.quiet, MARKETS[m].tz, now) && (a.market === m || a.market === "*")), eds: eds.filter((e) => e.market === m) }));
  const sources = st.sources.filter((s) => s.lat != null).map((s) => ({ ...s, on: !!rel?.sources.has(s.key), sel: store.sel?.kind === "source" && store.sel.id === s.key }));
  const links = [];
  for (const s of rows) for (const k of s.sources || []) {
    const from = sources.find((x) => x.key === k);
    if (!from) continue;
    for (const e of eds.filter((x) => x.story === s.id)) {
      const to = markets.find((m) => m.id === e.market), stuck = e.state === "held" || e.state === "failed", bad = ["stale", "offline", "revoked"].includes(from.health), on = !!rel && rel.editions.has(e.id) && rel.sources.has(k);
      if (!to || (rel && !on) || (!rel && !stuck && !bad)) continue;
      const same = links.find((l) => l.from === from && l.to === to);
      if (same) { same.on ||= on; if (stuck || bad) same.tone ||= bad ? "failed" : "hold"; } else links.push({ from, to, on, tone: bad ? "failed" : stuck ? "hold" : null });
    }
  }
  const n = markets.map((m) => `${m.name} ${m.eds.length}`).join(", ");
  return { now, markets, sources, links, filtered: f.market !== "*" || f.state !== "*" || !!f.q, label: `The Earth with ${eds.length} editions: ${n}. Turn it with the arrow keys, plus and minus change the size. Every place is also a button.` };
}

/** Compare two confirmed pictures. Only what really changed between them is shown as movement. */
function changes(a, b) {
  const out = [], was = new Map(a.stories.flatMap((s) => Object.values(s.editions)).map((e) => [e.id, e])), ops = new Map(a.ops.map((o) => [o.id, o])), src = new Map(a.sources.map((s) => [s.key, s]));
  for (const s of b.stories) for (const e of Object.values(s.editions)) { const o = was.get(e.id); if (!o || o.state !== e.state) out.push({ id: e.id + e.state, at: e.updated_at, tone: toneOf(EDITION, e.state), place: MARKETS[e.market], badge: badge(EDITION, e.state), text: `${lang(e.lang)}: ${s.title}`, pick: ["edition", e.id] }); }
  for (const x of b.ops) { const o = ops.get(x.id); if (!o || o.state !== x.state) out.push({ id: x.id + x.state, at: x.updated_at, tone: toneOf(OP, x.state), place: MARKETS[LANGS[x.lang]?.[1]], badge: badge(OP, x.state), text: `${lang(x.lang)} to ${x.to}`, pick: ["edition", x.edition] }); }
  for (const x of b.sources) { const o = src.get(x.key); if (o && o.health !== x.health) out.push({ id: x.key + x.health, at: b.now, tone: toneOf(SOURCE, x.health), place: x.lat != null ? x : null, badge: badge(SOURCE, x.health), text: x.name, pick: ["source", x.key] }); }
  return out.sort((p, q) => q.at - p.at);
}

async function mount(ctx) {
  const root = $("#stage");
  if (!root || stage?.root === root || opening) return;
  stage?.close(); stage = null;
  opening = openStage(root, { pick, lost: () => { flat = true; stage?.close(); stage = null; ctx.redraw(); } }, flat);
  try { stage = await opening; } finally { opening = null; }
  if (!$("#stage") || $("#stage") !== root) { stage.close(); stage = null; return; }
  root.dataset.kind = stage.kind;
  stage.update(picture()); look(false);
  if (ctx.query.measure) measure(ctx);
  ctx.redraw();
}
const look = (soft) => { const r = store.related(), p = stage.pic; if (r) stage.show([...p.markets.filter((m) => r.markets.has(m.id)), ...(r.markets.size ? [] : p.sources.filter((s) => r.sources.has(s.key)))]); else if (soft) stage.all(); };

async function measure(ctx) {
  const n = Math.max(5, Math.min(120, Number(ctx.query.measure) || 60));
  measured = { left: n, list: [] }; ctx.redraw();
  const list = await stage.measure(n, (s, l) => { measured = { left: n - s, list: l }; ctx.redraw(); });
  const ok = list.filter((x) => x >= 30).length;
  measured = { left: 0, list, share: ok / list.length, done: true };
  touch("frames", stage.kind, Math.round(measured.share * 1000));
  ctx.redraw();
}

async function replay(ctx) {
  if (play) { play = 0; ctx.redraw(); return; }
  const mine = (play = Date.now()), list = [...store.moments].sort((a, b) => a - b), from = list.findIndex((m) => m === store.at);
  ctx.redraw();
  for (const m of list.slice(from < 0 ? Math.max(0, list.length - 24) : from + 1)) { if (play !== mine) return; await ctx.travel(m); await new Promise((r) => setTimeout(r, 700)); }
  if (play === mine) { play = 0; await ctx.travel(null); }
}

export default {
  enter(ctx) { ctx.moments = async () => { try { const m = await read("moments"); const k = Math.max(1, Math.floor(m.at.length / 60)); store.moments = m.at.filter((_, i) => i % k === 0).reverse(); ctx.redraw(); } catch { /* the list stays short */ } }; if (!store.moments.length) ctx.moments(); before = store.state; },
  leave() { play = 0; stage?.close(); stage = null; before = null; },
  picked(ctx, why) { if (why === "pick" && stage?.pic) { stage.update(picture()); look(true); } },
  view(ctx) {
    const st = store.state, now = store.at ?? store.now(), f = store.filter, eds = store.shown().flatMap((s) => Object.values(s.editions)).filter((e) => f.market === "*" || e.market === f.market), n = {}, list = [...store.moments].sort((a, b) => a - b);
    for (const e of eds) n[e.state] = (n[e.state] || 0) + 1;
    const away = st.sources.filter((s) => s.lat == null), at = store.at == null ? list.length : list.findIndex((m) => m >= store.at), old = st.sources.filter((s) => ["stale", "offline"].includes(s.health));
    return [h("div.head", { key: "h" }, h("h1", "Globe"), h("p", "The same stories and the same selection as the board, at their real places. Each block is an edition.")),
      controls(ctx, "globe"),
      h("div.work.globework", { key: "work" },
        h("div.stagebox", { key: "sb" },
          h("div.stagebar", { key: "bar" }, h("span.badge", { class: store.history ? "t-review" : store.line === "live" ? "t-out" : "t-hold" }, icon(store.history ? "history" : store.line === "live" ? "check" : "warn", 16), store.history ? `As it was ${stamp(store.at)}, read only` : store.line === "live" ? `Live, last change ${ago(Math.max(0, ...st.stories.map((s) => s.updated_at), ...eds.map((e) => e.updated_at)), store.now())}` : "Not connected: this is the last confirmed picture"),
            st.workspace.practice && h("span.tag", "Practice data"), old.length ? h("span.badge.t-hold", icon("clock", 16), `${plural(old.length, "source")} out of date`) : null, h("span.grow"),
            h("div.zoom", { role: "group", "aria-label": "Turn and zoom" }, [["Turn left", "left", () => stage?.turn(-25, 0)], ["Turn right", "right", () => stage?.turn(25, 0)], ["Turn north", "up", () => stage?.turn(0, 15)], ["Turn south", "down", () => stage?.turn(0, -15)], ["Closer", "plus", () => stage?.zoom(0.75)], ["Farther", "minus", () => stage?.zoom(1.33)]].map(([l, i, go]) => h("button.ghost", { type: "button", key: l, "aria-label": l, title: l, onclick: go }, icon(i, 18))), h("button.small", { type: "button", onclick: () => stage?.all() }, "Reset the view"))),
          h("div.stage", { key: "stage", id: "stage", keep: "stage" }),
          stage?.kind === "flat" && h("p.sub", { key: "flat" }, flat && !ctx.lost ? "The flat map shows the same places, labels and actions. " : "This device cannot draw the globe. The flat map shows the same places, labels and actions. ", h("button.link", { type: "button", onclick: () => { flat = false; localStorage.removeItem("attn:flat"); stage.close(); stage = null; $("#stage").replaceChildren(); ctx.redraw(); } }, "Try the globe")),
          measured && h("p", { key: "ms", role: "status" }, measured.done ? `${measured.list.filter((x) => x >= 30).length} of ${measured.list.length} seconds had 30 frames or more (${Math.round(measured.share * 100)} %). Lowest second: ${Math.min(...measured.list)} frames.` : `Counting frames, ${measured.left} seconds left. Keep this window in front.`),
          h("div.legend2", { key: "lg", role: "group", "aria-label": "Editions by state. Choose one to see only these." }, Object.entries(EDITION).filter(([k]) => n[k]).map(([k, v]) => h("button.small", { type: "button", key: k, "aria-pressed": String(f.state === k), class: "t-" + v[2], onclick: () => store.put({ filter: { ...f, state: f.state === k ? "*" : k } }) }, icon(v[1], 16), v[0], h("strong.num", n[k]))), stage?.per > 1 && h("span.sub", `One block stands for up to ${stage.per} editions.`), h("span.sub", store.related() ? "Lines join the sources and markets of your selection." : "Lines show sources and markets where something is stuck.")),
          h("div.timebar", { key: "tb" }, h("label.sr", { for: "when" }, "Look back in time"), h("input", { id: "when", type: "range", min: 0, max: list.length, step: 1, value: at < 0 ? list.length : at, "aria-valuetext": store.at ? stamp(store.at) : "Now", disabled: !list.length, onchange: (e) => { const i = Number(e.target.value); ctx.travel(i >= list.length ? null : list[i]); } }), h("strong.num", store.at ? stamp(store.at) : "Now"), h("button.small", { type: "button", disabled: !list.length, onclick: () => replay(ctx) }, icon(play ? "pause" : "play", 16), play ? "Stop the replay" : "Replay"), store.at != null && h("button.small", { type: "button", onclick: () => { play = 0; ctx.travel(null); } }, "Back to now")),
          h("div.pair", { key: "below" },
            h("section", h("h2", "Without a place on the map"), h("ul.chips", away.map((s) => h("li", { key: s.key }, h("button.node", { type: "button", class: `t-${toneOf(SOURCE, s.health)}`, "aria-pressed": String(store.sel?.kind === "source" && store.sel.id === s.key), onclick: () => pick("source", s.key) }, h("span", s.name), badge(SOURCE, s.health)))), st.accounts.map((a) => h("li", { key: a.id }, h("button.node", { type: "button", class: `t-${toneOf(ACCOUNT, a.status)}`, "aria-pressed": String(store.sel?.kind === "account" && store.sel.id === a.id), onclick: () => pick("account", a.id) }, h("span", a.label), st.stop.scopes[`ch:${a.id}`]?.stopped ? h("span.badge.t-hold", icon("pause", 16), "Paused") : badge(ACCOUNT, a.status)))))),
            h("section", h("h2", "Seen since you opened this page"), news.length ? h("ul.list", { role: "log" }, news.slice(0, 6).map((x) => h("li", { key: x.id }, h("span.num.sub", time(x.at)), h("div.grow", h("button.pick", { type: "button", onclick: () => store.pick(...x.pick) }, x.text)), x.badge.cloneNode(true)))) : h("p.sub", "Nothing has changed since.")))),
        side())];
  },
  drawn(ctx) {
    mount(ctx);
    if (!stage?.pic) return;
    if (before && before !== store.state) { const c = changes(before, store.state); if (c.length) { news = [...c, ...news.filter((x) => !c.some((y) => y.id === x.id))].slice(0, 30); for (const x of c.slice(0, 12)) if (x.place) stage.pulse({ lat: x.place.lat, lon: x.place.lon }, x.tone); setTimeout(() => ctx.redraw(), 50); } }
    before = store.state;
    stage.update(picture());
  },
};
