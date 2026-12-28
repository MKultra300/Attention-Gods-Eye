// Viral: what the world watches by hour, day, week and month, and what may be used. From here one press leads to finished clips.
import { $, h, icon } from "../dom.js";
import { LANGS, SOURCE, ago, badge, clip, count, lang, plural } from "../fmt.js";
import { button, dialog, run, toast } from "../forms.js";
import { ACCEPT, take } from "../film.js";
import { read } from "../net.js";
import { out, wait } from "../parts.js";
import { store } from "../store.js";

const WINDOWS = { hour: "Hour", day: "Day", week: "Week", month: "Month" }, FEW = 12, ROWS = 20;
// What each network itself offers for building on a clip of somebody else. The steps are those of its own help page.
const OWN = {
  tiktok: ["Stitch or Duet it in TikTok", "Open the clip in the app on your phone, press Share, then Stitch or Duet. If these buttons are missing, its maker does not want it.", "https://support.tiktok.com/en/using-tiktok/creating-videos/stitch"],
  youtube: ["Remix it in YouTube", "Open the clip in the app on your phone and press Remix. On a long video press Share first. YouTube links to its maker by itself.", "https://support.google.com/youtube/answer/10623810?hl=en"],
  instagram: ["Remix it in Instagram", "Open the reel in the app on your phone and choose Remix. If it is missing, its maker does not want it.", "https://help.instagram.com/139004934231412/"],
  facebook: ["Remix it in Facebook", "Open the reel in the app on your phone and choose Remix, if its maker allows it."],
  dailymotion: ["Share it in Dailymotion itself", "Share the original from its own page. The views stay with its maker."],
  web: ["Share its page", "Share the address of the page. The views stay with its maker."],
};
let all = false, rows = ROWS, typed = "", wrong = "", looking = false;

/** The choice stands in the address, so a reload or a saved link brings it back. The page itself stays where it is. */
function choose(ctx, p) {
  const q = Object.fromEntries(Object.entries({ ...ctx.query, ...p }).filter(([, v]) => v));
  history.replaceState(null, "", `#/viral${Object.keys(q).length ? `?${new URLSearchParams(q)}` : ""}`);
  Object.assign(ctx, { query: q, at: location.hash });
  rows = ROWS;
  ctx.reload();
}

const thumb = (x, w) => h("div.pic", x.picture ? h("img", { loading: "lazy", src: `/api/w/${store.ws}/viral/picture/${x.id}`, alt: "", width: 320, height: 180 }) : icon("clips", w), x.seconds > 0 && h("span.long", clip(x.seconds * 1000)));

/** What the app is doing with a film, or the one thing to press. */
function press(x) {
  const of = x.title;
  if (["fetching", "listening"].includes(x.film_state)) {
    const n = Math.round((x.film_done || 0) * 100), what = x.film_state === "fetching" ? "Fetching the film" : x.film_step || "Listening";
    return h("div.hearing", h("progress", { max: 100, value: n, "aria-label": `${what}: ${of}` }), h("p.sub", `${what}${n ? `, ${n} %` : ""}`));
  }
  if (x.film_state === "ready") {
    const some = x.ready || x.clips;
    return h("a.btn.small", { href: `#/clips/${x.film}` }, icon("clips", 16), some ? `See the ${plural(some, "clip")}` : "See how far it is", h("span.sr", ` from ${of}`));
  }
  const again = x.film_state === "failed";
  if (x.reuse === "free" || x.reuse === "check" || again) return [again && h("p.sub", x.film_why), button("viral.clip", { id: x.id }, { label: again ? "Try again" : x.reuse === "check" ? "Look first" : "Re-clip", of, cls: `small ${x.reuse === "check" ? "" : "primary"}`, perm: "story.write", title: "Re-clip" })];
  return h("button.small", { type: "button", onclick: () => use(x) }, "Use it…", h("span.sr", ` “${of}”`));
}
const hide = (x) => store.can("story.write") && button("viral.hide", { id: x.id }, { label: h("span.sr", `Hide “${x.title}”`), ic: "cross", cls: "ghost small" });

function film(x) {
  return h("li.freecard", { key: x.id, "data-role": "free" }, thumb(x, 30), h("h3", x.title),
    h("div.sub", { key: "sub" }, x.why && h("p", x.why), h("p", out(x.url, x.platform_name), `, ${x.licence}`), x.note && x.reuse === "free" && h("p", x.note)),
    h("div.actions", { key: "do" }, press(x), hide(x)));
}

function line(x, d) {
  const n = x.count[d.window], own = x.own, total = x.count.total;
  const why = x.state === "added" ? `Added by you ${ago(x.last_seen, store.now())}.` : own ? `No. ${own.n} on YouTube’s list of the ${d.window}, ${lang(own.lang)}. ${count(total || 0)} views in all.` : `${plural(n || 0, "view")} in the last ${d.window}.`;
  return h("li.hotline", { key: x.id, "data-role": "viral" }, h("span.rank.num", x.place ? { "aria-label": `Number ${x.place}` } : { "aria-hidden": "true" }, x.place || ""), thumb(x, 22),
    h("div.grow", h("h3", { lang: x.lang || null }, out(x.url, x.title)), h("p.sub", [x.platform_name, x.creator, x.lang && lang(x.lang), x.published_at && `published ${ago(x.published_at, store.now())}`].filter(Boolean).join(", ")), h("p", why), x.note && h("p.sub", x.note)),
    h("div.actions", press(x), hide(x)));
}

/** A clip that belongs to somebody else. It is never copied; these ways are fine, and each has one button. */
function use(x) {
  const [title, how, help] = OWN[x.platform] || OWN.web, ask = h("div.stack"), pick = h("input#original.sr", { type: "file", accept: ACCEPT, onchange: (e) => { const f = [...e.target.files]; d.close(); take(f, { hot: x.id, credit: x.creator }); } });
  const way = (ic, name, text, more) => h("section.way", icon(ic, 24), h("div.stack", h("h3", name), h("p", text), more));
  ask.append(h("div.actions", h("button", { type: "button", onclick: message }, "See the message")));
  const d = dialog("Use this clip", h("div.stack", h("p.lead", h("strong", { lang: x.lang || null }, x.title), h("br"), `It belongs to ${x.creator || "its maker"}. Posting a copy can bring your channel a strike, so the app does not download it. These ways are fine:`),
    store.can("story.write") && way("send", "Ask the maker", "A short message asks for the file and for a yes. It is already written.", ask),
    way("link", title, how, h("div.actions", h("a.btn", { href: x.url, target: "_blank", rel: "noopener noreferrer" }, "Open the clip", icon("external", 14)), help && out(help, "How it works"))),
    store.can("story.write") && way("clips", "I have the file", "It is your own clip, or its maker said yes.", h("div.actions", pick, h("label.btn", { for: "original" }, "Choose the file")))), { label: "this dialog" });

  async function message() {
    let m;
    try { m = await read(`viral/ask/${x.id}`); } catch (e) { toast(e.message, { tone: "bad" }); return; }
    const t = h("textarea", { rows: 9, readonly: true, lang: m.lang, "aria-label": "The message", value: m.text }), to = m.creator_url || m.url;
    const copy = async () => { try { await navigator.clipboard.writeText(m.text); toast("Copied. Paste it in a message to the maker."); } catch { t.select(); toast("Press Ctrl or Cmd and C to copy the marked text."); } };
    ask.replaceChildren(t, h("div.actions", h("button.primary", { type: "button", onclick: copy }, "Copy the message"), h("a.btn", { href: to, target: "_blank", rel: "noopener noreferrer" }, m.creator_url ? "Open the maker’s page" : "Open the clip", icon("external", 14))));
    t.focus();
  }
}

/** One box for both: a link goes on the list, a subject finds free films. */
function box(ctx) {
  const go = async (e) => {
    e.preventDefault();
    if (looking) return;
    const text = $("#look").value;
    looking = true; wrong = ""; ctx.redraw();
    try {
      const r = await run("viral.look", { text });
      if (r?.words) choose(ctx, { find: r.words }); else if (r) { $("#look").value = typed = ""; choose(ctx, { platform: "", lang: "" }); }
    } catch (x) { wrong = x.message; } finally { looking = false; ctx.redraw(); }
  };
  return h("form.look", { key: "look", onsubmit: go }, h("label", { for: "look" }, "Paste a link, or type a subject"),
    h("div.bar", h("input#look", { name: "text", type: "text", maxlength: 2000, required: true, autocomplete: "off", spellcheck: "false", value: typed || ctx.query.find || "", "aria-invalid": wrong ? "true" : null, oninput: (e) => { typed = e.target.value; if (wrong) { wrong = ""; ctx.redraw(); } } }),
      h("button.primary", { type: "submit", disabled: looking }, looking ? "Looking…" : "Go")), h("p.error", { role: "alert" }, wrong));
}

function films(d, ctx) {
  const find = d.find, q = find ? d.found || [] : d.free, few = all || find ? q : q.slice(0, FEW), day = ["no film", "one film a day", "two films a day", "three films a day"][d.auto] || `${d.auto} films a day`;
  return h("section", { key: "free", "aria-labelledby": "free" }, h("div.row-top", h("h2#free.grow", find ? `Free films about “${find}”` : "Free to re-clip now"), find ? h("button.small", { type: "button", onclick: () => { typed = ""; choose(ctx, { find: "" }); } }, "Back to all free films") : q.length > FEW && h("button.small", { type: "button", onclick: () => { all = !all; ctx.redraw(); } }, all ? "Show fewer" : `Show all ${q.length}`)),
    h("p.sub", "One press: the app fetches the film, cuts its best moments and names the maker for you."),
    q.length ? h("ul.strip", { class: all || find ? "all" : "scroll" }, few.map(film)) : h("p.empty", find ? "Nothing free was found. Try one plain English word." : "Nothing free is on the lists right now."),
    !find && h("p.sub.auto", `The app takes ${day} by itself.${d.auto ? " The clips wait for your look." : ""}`, button("viral.auto", {}, { label: "Change", cls: "link small", perm: "workflow.write" })));
}

function leads(d, ctx) {
  const from = d.places.filter((p) => ["youtube", "dailymotion"].includes(p.platform) && p.at), at = Math.max(0, ...from.map((p) => p.at)), pick = (k, label, any, list) => h("label", label, h("select", { name: k, value: ctx.query[k] || "", onchange: (e) => choose(ctx, { [k]: e.target.value }) }, h("option", { value: "" }, any), list.map(([v, t]) => h("option", { value: v, selected: ctx.query[k] === v }, t))));
  return h("section", { key: "viral", "aria-labelledby": "going" }, h("h2#going", "Going viral"), h("p.sub", `These clips belong to other people. “Use it” shows what you may do with each.${at ? ` Read ${ago(at, store.now())}.` : ""}`),
    h("div.filters#viral-filters", h("div.tabs", { role: "group", "aria-label": "How far back" }, Object.entries(WINDOWS).map(([k, t]) => h("button", { type: "button", key: k, "aria-pressed": String(d.window === k), onclick: () => choose(ctx, { window: k === "day" ? "" : k }) }, t))),
      from.length > 1 && pick("platform", "Place", "All places", from.map((p) => [p.platform, p.platform_name])), pick("lang", "Language", "All five", Object.entries(LANGS).map(([k, v]) => [k, v[0]]))),
    d.viral.length ? h("ol.hotlist", d.viral.slice(0, rows).map((x) => line(x, d))) : h("p.empty", "Nothing is on this list right now. Try a longer time or another language."),
    h("div.actions", d.viral.length > rows && h("button", { type: "button", onclick: () => { rows = 999; ctx.redraw(); } }, `Show ${d.viral.length - rows} more`)),
    (d.left_out > 0 || ctx.query.calm) && h("p.sub", ctx.query.calm ? "Clips about tragedies and politics are on the list as well. " : `${plural(d.left_out, "clip")} about tragedies and politics ${d.left_out === 1 ? "is" : "are"} left out. `, h("button.link.small", { type: "button", onclick: () => choose(ctx, { calm: ctx.query.calm ? "" : "0" }) }, ctx.query.calm ? "Leave them out" : "Show them")));
}

function place(p) {
  const by_hand = ["tiktok", "instagram", "facebook"].includes(p.platform), yt = p.key === "youtube_trends";
  return h("li", { key: p.key, "data-place": p.key }, h("div.grow", h("strong", p.platform_name), h("div.sub", p.needs === "key" ? "YouTube shows its list to an app only with a free key of your own." : by_hand ? `${p.platform_name} gives no list of its viral clips to an app like this. Open it, copy the link of a clip you like, and paste it here.` : p.health === "live" && p.at ? `Read ${ago(p.at, store.now())}.` : p.why),
    yt && !p.needs && h("div.sub", out("https://www.youtube.com/t/terms", "YouTube’s terms"), " and ", out("https://policies.google.com/privacy", "Google’s privacy policy"), " apply.")),
    by_hand ? h("a.btn.small", { href: p.open, target: "_blank", rel: "noopener noreferrer" }, `Open ${p.platform_name}`, icon("external", 14))
      : p.needs === "key" ? button("source.key", { key: p.key }, { label: "Connect YouTube’s list", cls: "small", perm: "secret.write" }) : [badge(SOURCE, p.health), yt && button("source.forget", { key: p.key }, { label: "Remove the key", cls: "small", perm: "secret.write" })]);
}

export default {
  read: (ctx) => { const { window = "day", platform = "", lang: la = "", find = "", calm = "1" } = ctx.query; return read(`viral?${new URLSearchParams({ window, platform, lang: la, find, calm })}`); },
  view(ctx) {
    const d = ctx.data, top = h("div.head", { key: "h" }, h("h1", "Viral"), h("p", "What people watch right now, and what you may use."));
    if (!d) return [top, wait()];
    const order = ["youtube", "tiktok", "instagram", "facebook", "dailymotion", "commons", "nasa", "blender"], none = !d.places.some((p) => p.at);
    return [top, store.can("story.write") && box(ctx), none && h("p.notice", { key: "none", role: "status" }, icon("clock", 18), "The lists are being read for the first time. The first ones are here in a few seconds, and the page fills by itself."),
      (!none || d.find) && films(d, ctx), (!none || d.viral.length > 0) && leads(d, ctx),
      h("section", { key: "places", "aria-labelledby": "places" }, h("div.row-top.spaced", h("h2#places.grow", "Where this comes from"), button("viral.now", {}, { label: "Read the lists now", ic: "make", cls: "small", perm: "source.run" })),
        h("ul.list", [...d.places].sort((a, b) => order.indexOf(a.platform) - order.indexOf(b.platform)).map(place)), h("p.sub", "The lists are read every hour, in English, Korean, Vietnamese, Japanese and Hindi. They are a part of the world, not all of it."))];
  },
  leave() { all = false; rows = ROWS; typed = wrong = ""; },
};
