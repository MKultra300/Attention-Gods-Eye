// Home: the Earth as the iris of an eye, one film with one button, four answers, and one line about the app itself.
import { h, icon } from "../dom.js";
import { ACCEPT, take } from "../film.js";
import { LANGS, MARKETS, ago, bytes, count, lang, plural, span, stamp, time } from "../fmt.js";
import { button } from "../forms.js";
import { read } from "../net.js";
import { thumb, wait } from "../parts.js";
import { drawn, panel, rest } from "../post.js";
import { Holder } from "../scene.js";
import { SMALL } from "../shell.js";
import { store } from "../store.js";

const earth = new Holder();
let nth = 0, flat = false, fresh = true; // which free film is shown, the flat map instead of the globe, the eye has not opened yet

// the one next step -----------------------------------------------------------------------------------------------------
const own = () => [h("input#own.sr", { type: "file", accept: ACCEPT, multiple: true, onchange: (e) => { take(e.target.files); e.target.value = ""; } }), h("label.btn.huge.quiet", { for: "own" }, "Use my own video")];
const step = (role, picture, ...kids) => h("section.posting", { key: "posting", "data-role": role, "aria-label": "What to do next" }, picture && h("div.shown", { key: "shown" }, picture), h("div.todo", { key: "todo" }, kids));

function next(d, ctx) {
  const st = store.state, v = st.viral || {}, busy = st.films.filter((f) => f.state === "fetching" || f.state === "listening" || f.making), free = (v.free || []).filter((x) => x.reuse === "free");
  if (store.history) return null; // what was waiting then cannot be posted now
  if (!d) return h("section.posting", { key: "posting" }, wait());
  if (d.clips.length) return panel(d, ctx);
  if (busy.length) return making(busy);
  if (free.length) return first(free, st.films, ctx);
  if (!v.at || st.queue?.["viral.hour"]) return step("looking", null, h("h2", "The app is looking at what the world watches"), h("p", "The first films are here in a few seconds. You can also begin with a video of your own."), h("div.actions", own()));
  return step("idle", null, h("h2", "Nothing waits for you"), h("p", "The lists are read again every hour, and the next clips appear here by themselves."), h("div.actions", h("a.btn.primary.huge", { href: "#/viral" }, icon("viral", 22), "See what is viral"), own()));
}

/** The film that is furthest on. Three steps, and the bar shows all of them. */
function making(busy) {
  const f = busy.at(-1), n = f.state === "fetching" ? 0 : f.state === "listening" ? 1 : 2, done = n < 2 ? f.done || 0 : 0;
  const what = n === 0 ? "Fetching the film" : n === 1 ? f.step || "Looking for the best moments" : `Finishing the first of ${plural(f.clips, "clip")}`, way = n === 1 && f.step?.startsWith("Waiting for the part") ? store.state.parts?.done : done;
  const say = `Step ${n + 1} of 3: ${what}${way ? `, ${Math.round(way * 100)} %` : ""}`;
  return step("making", f.hot && thumb({ id: f.hot, picture: true, seconds: f.seconds }, 30), h("h2", "Your clips are being made"), h("p", { "data-role": "film" }, h("strong", { lang: f.lang || null }, f.title)),
    h("div.hearing", h("progress", { max: 3, value: n + done, "aria-label": say }), h("p", say)), h("p.sub", `The first one appears here by itself.${busy.length > 1 ? ` ${plural(busy.length - 1, "more film")} ${busy.length === 2 ? "waits" : "wait"} behind it.` : ""} You can close this window, the work goes on.`));
}

function first(free, films, ctx) {
  const x = free[nth % free.length], bad = films[0]?.state === "failed" ? films[0] : null;
  return step("first", thumb(x, 30), h("div", { key: "what" }, h("h2", films.length ? "Make the next clips" : "Make your first clips"), h("p", { "data-role": "film" }, h("strong", x.title)), h("p.sub", x.why && `${x.why}. `, `Free to use, from ${x.platform_name}.`)),
    h("p", { key: "how" }, "One press: the app fetches this film, cuts its best moments and names the maker for you."),
    h("div.actions", { key: "do" }, button("viral.clip", { id: x.id }, { label: "Re-clip this film", ic: "clips", cls: "primary huge", perm: "story.write" }), free.length > 1 && h("button.huge.quiet", { type: "button", onclick: () => { nth++; ctx.redraw(); } }, "Another film"), own()),
    bad && h("p.sub", { key: "bad" }, `“${bad.title}” did not work: ${bad.why} `, h("a", { href: "#/clips" }, "Look")));
}

// four answers and one line -------------------------------------------------------------------------------------------------
function answers() {
  const st = store.state, H = st.home, now = store.now(), top = st.viral?.viral?.[0], lines = st.inbox, posts = lines.some((x) => x.next_action?.view === "post"), other = lines.some((x) => x.next_action?.view !== "post");
  const hot = top && { title: top.title, la: top.lang, sub: top.own ? `No. ${top.own.n} of the day on ${top.platform_name}, ${lang(top.own.lang)}` : `${count(top.count.day || 0)} views in the last day on ${top.platform_name}` };
  const one = (q, title, sub, to, la) => h("li", { key: q }, h("a", { href: to }, h("span.q", q), h("strong", { lang: la || null }, title), sub && h("span.sub", sub)));
  return h("ul.answers", { key: "answers", "aria-label": "At a glance" },
    hot ? one("What is rising?", hot.title, hot.sub, "#/viral", hot.la) : one("What is rising?", H.rising.title, H.rising.text, "#/rising"),
    one("What ships next?", H.ships.title, [H.ships.at && `${stamp(H.ships.at)}, ${ago(H.ships.at, now)}.`, H.ships.text, H.ships.note].filter(Boolean).join(" "), H.ships.ids.length ? `#/delivery/${H.ships.ids[0]}` : other && !posts && lines.some((x) => x.kind === "review") ? "#/inbox" : "#/post"),
    one("What needs a decision?", H.decide.title, [H.decide.deadline && `Decide ${H.decide.deadline > now ? `within ${span(H.decide.deadline - now)}` : "now, the time has passed"}.`, H.decide.text, H.decide.note].filter(Boolean).join(" "), posts && !other ? "#/post" : "#/inbox"),
    one("How are audience and costs changing?", H.change.title, [H.change.text, H.change.note].filter(Boolean).join(" "), "#/money"));
}

const PART = { "worker-data": "reads the lists", "worker-media": "makes the videos", "worker-delivery": "posts", "worker-all": "does the work" };
/** One sentence, and at most one thing to press. It claims nothing that the app has not confirmed. */
function health() {
  const st = store.state, care = st.care || {}, way = st.parts, dead = st.workers.filter((w) => !w.ok), open = st.incidents.filter((i) => i.state === "open"), again = st.incidents.length - open.length, may = store.can("backup");
  const say = (ic, tone, text, go) => h("div.howitis", { key: "health", "data-role": "health", class: "t-" + tone }, icon(ic, 20), h("p", text), go), look = h("a.btn.small", { href: "#/health" }, "Look");
  if (dead.length || !st.workers.length) return say("warn", "failed", `The part of the app that ${PART[dead[0]?.name] || "does the work"} does not answer.`, look);
  if (way?.why) return say("warn", "hold", `The speech parts cannot be fetched at the moment. ${way.why} The app goes on trying by itself.`, look);
  if (open.length) return say("warn", "hold", `${plural(open.length, "thing")} ${open.length === 1 ? "needs" : "need"} attention: ${open[0].title}`, look);
  if (again) return say("make", "making", `${plural(again, "thing")} ${again === 1 ? "is" : "are"} being repaired by the app right now.`, look);
  if (way) return say("make", "making", `The speech parts are coming: ${Math.round(way.done * 100)} % of ${bytes(way.bytes)}. Films with speech wait for them, everything else goes on.`);
  if (may && (care.copy === "none" || care.copy === "same")) return say("check", "out", `Everything runs. ${care.copy === "none" ? "Your work has no second copy yet." : "The second copy of your work is on the same disk."}`, button("backup.protect", {}, { label: "Choose a backup folder", cls: "small", perm: "backup" }));
  return say("check", "out", `Everything runs.${care.healed ? ` ${plural(care.healed, "thing")} repaired ${care.healed === 1 ? "itself" : "themselves"} in the last 24 hours.` : ""}`);
}

// the eye --------------------------------------------------------------------------------------------------------------------
/** What people watch most today, for each language at the place where most of its speakers live. */
function picture() {
  const now = store.now(), markets = (store.state.viral?.world || []).map((x) => ({ id: x.for, ...MARKETS[LANGS[x.for][1]], hot: x, eds: [], on: false }));
  return { now, markets, sources: [], links: [], label: `The Earth as the Sun lights it now${markets.length ? `, with the most watched clip in ${markets.map((m) => lang(m.id)).join(", ")}` : ""}. Turn it with the arrow keys. Every place is also a link.` };
}
const pin = (m, more) => h("a.pin.hot", { key: m.id, href: `#/viral?lang=${m.id}`, ...more }, m.hot.picture && h("img", { src: `/api/w/${store.ws}/viral/picture/${m.hot.id}`, alt: "", width: 320, height: 180 }),
  h("span.city", `${m.city}, `, h("span.num", time(store.now(), m.tz))), h("strong", { lang: m.hot.lang || null }, m.hot.title), h("span.sub", `No. ${m.hot.n} in ${lang(m.id)} on ${m.hot.platform_name}`));

function eye(ctx) {
  const at = store.state.viral?.at, turn = (l, i, x) => h("button.ghost", { type: "button", key: l, "aria-label": l, title: l, onclick: () => earth.stage?.turn(x, 0) }, icon(i, 20));
  const view = (label, yes) => h("button", { type: "button", key: label, "aria-pressed": String(flat === yes), onclick: () => { flat = yes; localStorage.setItem("attn:flat", yes ? "1" : "0"); ctx.redraw(); } }, label);
  return h("section.eye", { key: "eye", "aria-labelledby": "watched", class: fresh ? "opening" : "" },
    h("div.eyebar", { key: "bar" }, h("div", h("h2#watched", "Most watched today"), h("p.sub", store.history ? "Numbers of other people’s pages are not kept." : at ? `Read ${ago(at, store.now())}` : "The lists are being read")),
      h("div.zoom", { role: "group", "aria-label": "The Earth" }, turn("Turn left", "left", -25), turn("Turn right", "right", 25), !earth.plain && h("div.tabs", view("Globe", false), view("Map", true)))),
    h("div.stage", { key: "stage", id: "stage", keep: "stage" }));
}

export default {
  read: () => read("post"),
  enter() { flat = localStorage.getItem("attn:flat") === "1"; },
  leave() { rest(); earth.close(); fresh = false; nth = 0; },
  view(ctx) {
    const parts = [next(ctx.data, ctx), h("div.glance", { key: "glance" }, answers(), health())], world = eye(ctx); // the order for the eye is the order for the keyboard
    return [h("h1.sr", { key: "h" }, "Home"), h("div.homegrid", { key: "grid" }, SMALL.matches ? [...parts, world] : [world, ...parts])];
  },
  drawn(ctx) {
    drawn();
    const root = document.getElementById("stage");
    earth.at(root, { pin, pick: () => {}, top: () => (earth.plain || root.classList.contains("list") ? 0 : 52), lost: () => ctx.redraw() }, flat).then((made) => made && ctx.redraw());
    earth.stage?.update(picture());
  },
};
