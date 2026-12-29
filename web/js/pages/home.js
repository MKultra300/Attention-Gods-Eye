// Home: the Earth as the iris of an eye, the most viral clip with one button, four answers, and one line about the app itself.
import { h, icon } from "../dom.js";
import { LANGS, MARKETS, ago, bytes, count, lang, plural, span, stamp, time } from "../fmt.js";
import { button } from "../forms.js";
import { Holder } from "../scene.js";
import { ask, current, drawn, panel, rest } from "../share.js";
import { SMALL } from "../shell.js";
import { store } from "../store.js";

const LOW = matchMedia("(max-height: 610px)"), SLIM = matchMedia("(max-width: 1200px)"), earth = new Holder(), OF = { hour: "this hour", day: "today", week: "this week", month: "this month" };
let flat = false, fresh = true, at = "", win = "day"; // the flat map instead of the globe, the eye has not opened yet, the place it looks at, how far back

LOW.addEventListener("change", () => store.tell("menu"));

// four answers and one line -------------------------------------------------------------------------------------------------
function answers() {
  const st = store.state, H = st.home, now = store.now(), top = st.viral?.viral?.[0], lines = st.inbox, posts = lines.some((x) => x.next_action?.view === "post"), other = lines.some((x) => x.next_action?.view !== "post");
  const hot = top && { title: top.title, la: top.lang, sub: top.own ? `No. ${top.own.n} of the day on ${top.platform_name}, ${lang(top.own.lang)}` : `${count(top.count.day || 0)} views in the last day on ${top.platform_name}` };
  const one = (q, title, sub, to, la, more) => h("li", { key: q }, h("a", { href: to }, h("span.q", q), h("strong", { lang: la || null }, title), sub && h("span.sub", sub, more && h("span.more", ` ${more}`)))); // `more` is left out where only one line fits
  return h("ul.answers", { key: "answers", "aria-label": "At a glance" },
    hot ? one("What is rising?", hot.title, hot.sub, "#/viral", hot.la) : one("What is rising?", H.rising.title, H.rising.text, "#/rising"),
    one("What ships next?", H.ships.title, [H.ships.at && `${stamp(H.ships.at)}, ${ago(H.ships.at, now)}.`, H.ships.text].filter(Boolean).join(" "), H.ships.ids.length ? `#/delivery/${H.ships.ids[0]}` : other && !posts && lines.some((x) => x.kind === "review") ? "#/inbox" : "#/post", null, H.ships.note),
    one("What needs a decision?", H.decide.title, [H.decide.deadline && `Decide ${H.decide.deadline > now ? `within ${span(H.decide.deadline - now)}` : "now, the time has passed"}.`, H.decide.text].filter(Boolean).join(" "), posts && !other ? "#/post" : "#/inbox", null, H.decide.note),
    one("How are audience and costs changing?", H.change.title, H.change.text, "#/money", null, H.change.note));
}

const PART = { "worker-data": "reads the lists", "worker-media": "makes the videos", "worker-delivery": "posts", "worker-all": "does the work" };
/** One sentence, and at most one thing to press. It claims nothing that the app has not confirmed. */
function health() {
  const st = store.state, care = st.care || {}, way = st.parts, dead = st.workers.filter((w) => !w.ok), open = st.incidents.filter((i) => i.state === "open"), again = st.incidents.length - open.length, may = store.can("backup");
  const say = (ic, tone, text, go) => h("div.howitis", { key: "health", "data-role": "health", class: "t-" + tone }, icon(ic, 20), h("p", text), go), look = h("a.btn.small", { href: "#/health" }, "Look");
  if (dead.length || !st.workers.length) return say("warn", "failed", `The part of the app that ${PART[dead[0]?.name] || "does the work"} does not answer.`, look);
  if (way?.wanted.length && way.why) return say("warn", "hold", `The speech parts cannot be fetched at the moment. ${way.why} The app goes on trying by itself.`, look);
  if (open.length) return say("warn", "hold", `${plural(open.length, "thing")} ${open.length === 1 ? "needs" : "need"} attention: ${open[0].title}`, look);
  if (again) return say("make", "making", `${plural(again, "thing")} ${again === 1 ? "is" : "are"} being repaired by the app right now.`, look);
  if (way?.wanted.length) return say("make", "making", `The speech parts are coming: ${Math.round(way.done * 100)} % of ${bytes(way.bytes)}. Films with speech wait for them, everything else goes on.`);
  if (may && (care.copy === "none" || care.copy === "same")) return say("check", "out", `Everything runs. ${care.copy === "none" ? "Your work has no second copy yet." : "The second copy of your work is on the same disk."}`, button("backup.protect", {}, { label: "Choose a backup folder", cls: "small", perm: "backup" }));
  return say("check", "out", `Everything runs.${care.healed ? ` ${plural(care.healed, "thing")} repaired ${care.healed === 1 ? "itself" : "themselves"} in the last 24 hours.` : ""}`);
}

// the eye --------------------------------------------------------------------------------------------------------------------
/** The one place where all these clips are watched. When there are several, each label names its own. */
const source = (d) => { const all = new Set((d?.world || []).map((w) => w.platform_name)); return all.size === 1 ? [...all][0] : ""; };
/** What people watch most, for each language at the place where most of its speakers live. The place of the clip on the screen is marked. */
function picture(d, x) {
  const now = store.now(), one = source(d), markets = (d?.world || []).map((w) => ({ id: w.for, ...MARKETS[LANGS[w.for][1]], hot: w, one, eds: [], on: w.for === x?.lang }));
  return { now, markets, sources: [], links: [], label: `The Earth as the Sun lights it now${markets.length ? `, with the most watched clip in ${markets.map((m) => lang(m.id)).join(", ")}` : ""}. Turn it with the arrow keys. Every place is also a link.` };
}
const pin = (m, more) => h("a.pin.hot", { key: m.id, class: m.on ? "yes" : "", "aria-current": m.on ? "true" : null, href: `#/home?${new URLSearchParams({ ...(win !== "day" && { window: win }), lang: m.id, clip: m.hot.id })}`, ...more }, m.hot.picture && h("img", { src: `/api/w/${store.ws}/viral/picture/${m.hot.id}`, alt: "", width: 320, height: 180 }),
  h("span.city", m.one ? [`${lang(m.id)}, ${m.city} `, h("span.num", time(store.now(), m.tz))] : `${lang(m.id)}, no. ${m.hot.n} on ${m.hot.platform_name}`), h("strong", { lang: m.hot.lang || null }, m.hot.title));

function eye(ctx) {
  const d = ctx.data, turn = (l, i, x) => h("button.ghost", { type: "button", key: l, "aria-label": l, title: l, onclick: () => earth.stage?.turn(x, 0) }, icon(i, 20));
  const view = (label, yes) => h("button", { type: "button", key: label, "aria-pressed": String(flat === yes), onclick: () => { flat = yes; localStorage.setItem("attn:flat", yes ? "1" : "0"); ctx.redraw(); } }, label);
  return h("section.eye", { key: "eye", "aria-labelledby": "watched", class: fresh ? "opening" : "" },
    h("div.eyebar", { key: "bar" }, h("div", h("h2#watched", `Most watched ${OF[d?.window || "day"]}`), h("p.sub", store.history ? "Numbers of other people’s pages are not kept." : d?.at ? `${source(d) ? `${source(d)},` : "Read"} ${ago(d.at, store.now())}` : "The lists are being read")),
      h("div.zoom", { role: "group", "aria-label": "The Earth" }, turn("Turn left", "left", -25), turn("Turn right", "right", 25), !earth.plain && h("div.tabs", view("Globe", false), view("Map", true)))),
    h("div.stage", { key: "stage", id: "stage", keep: "stage" }));
}

export default {
  read: ask,
  enter() { flat = localStorage.getItem("attn:flat") === "1"; },
  leave() { rest(); earth.close(); fresh = false; at = ""; },
  view(ctx) {
    const parts = [!store.history && panel(ctx.data, ctx), h("div.glance", { key: "glance" }, answers(), health())], world = eye(ctx); // the order for the eye is the order for the keyboard. Where the window is small or very low, the clip comes first
    return [h("h1.sr", { key: "h" }, "Home"), h("div.homegrid", { key: "grid" }, SMALL.matches || LOW.matches ? [...parts, world] : [world, ...parts])];
  },
  drawn(ctx) {
    drawn();
    const root = document.getElementById("stage"), d = store.history ? null : ctx.data, x = d && current(d, ctx), to = x && LANGS[x.lang] ? MARKETS[LANGS[x.lang][1]] : null;
    win = d?.window || "day";
    earth.at(root, { pin, pick: () => {}, top: () => (earth.plain || SLIM.matches || root.classList.contains("list") ? 0 : 52), lost: () => ctx.redraw() }, flat).then((made) => made && ctx.redraw());
    earth.stage?.update(picture(d, x));
    if (!flat && !earth.plain && earth.stage && to && at !== to.city) { at = to.city; earth.stage.show([to]); } // the Earth turns to where the clip on the screen comes from
  },
};
