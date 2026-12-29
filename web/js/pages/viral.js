// Viral: everything the app found, by hour, day, week and month. Any clip goes into the share loop with one press.
import { $, h, icon } from "../dom.js";
import { LANGS, SOURCE, ago, badge, lang, plural } from "../fmt.js";
import { button, dialog, run, toast } from "../forms.js";
import { ACCEPT, take } from "../film.js";
import { read } from "../net.js";
import { choose, copy, out, thumb, wait } from "../parts.js";
import { WINDOWS, why } from "../share.js";
import { store } from "../store.js";

const FEW = 12, ROWS = 20;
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

/** Another choice: the list starts from its top. */
function look(ctx, p) { rows = ROWS; choose(ctx, p); ctx.reload(); }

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
  if (x.reuse === "free" || x.reuse === "check" || again) return [again && h("p.sub", x.film_why), button("viral.clip", { id: x.id }, { label: again ? "Try again" : x.reuse === "check" ? "Look first" : "Post the video itself", of, cls: "small", perm: "story.write", title: "Post the video itself" })];
  return h("button.small", { type: "button", onclick: () => use(x) }, "More…", h("span.sr", ` for “${of}”`));
}
/** The loop starts here for any clip of the list. */
const share = (x, w) => h("a.btn.small.primary", { href: `#/home?${new URLSearchParams({ ...(w && w !== "day" && { window: w }), clip: x.id })}` }, icon("send", 16), "Share", h("span.sr", ` “${x.title}”`));
const hide = (x) => store.can("story.write") && button("viral.hide", { id: x.id }, { label: h("span.sr", `Hide “${x.title}”`), ic: "cross", cls: "ghost small" });

function film(x) {
  return h("li.freecard", { key: x.id, "data-role": "free" }, thumb(x, 30), h("h3", x.title),
    h("div.sub", { key: "sub" }, x.why && h("p", x.why), h("p", out(x.url, x.platform_name), `, ${x.licence}`), x.note && x.reuse === "free" && h("p", x.note)),
    h("div.actions", { key: "do" }, share(x), press(x), hide(x)));
}

function line(x, d) {
  return h("li.hotline", { key: x.id, "data-role": "viral" }, h("span.rank.num", x.place ? { "aria-label": `Number ${x.place}` } : { "aria-hidden": "true" }, x.place || ""), thumb(x, 22),
    h("div.grow", h("h3", { lang: x.lang || null }, out(x.url, x.title)), h("p.sub", [x.creator, x.lang && lang(x.lang), x.published_at && `published ${ago(x.published_at, store.now())}`].filter(Boolean).join(", ")), h("p", why(x, d.window)), x.note && h("p.sub", x.note)),
    h("div.actions", share(x, d.window), press(x), hide(x)));
}

/** A clip that belongs to somebody else. It is never copied; beside sharing it these ways are fine, and each has one button. */
function use(x) {
  const [title, how, help] = OWN[x.platform] || OWN.web, ask = h("div.stack"), pick = h("input#original.sr", { type: "file", accept: ACCEPT, onchange: (e) => { const f = [...e.target.files]; d.close(); take(f, { hot: x.id, credit: x.creator }); } });
  const way = (ic, name, text, more) => h("section.way", icon(ic, 24), h("div.stack", h("h3", name), h("p", text), more));
  ask.append(h("div.actions", h("button", { type: "button", onclick: message }, "See the message")));
  const d = dialog("More ways", h("div.stack", h("p.lead", h("strong", { lang: x.lang || null }, x.title), h("br"), `It belongs to ${x.creator || "its maker"}. Posting a copy can bring your channel a strike, so the app does not download it. These ways bring the video itself to your channel:`),
    store.can("story.write") && way("send", "Ask the maker", "A short message asks for the file and for a yes. It is already written.", ask),
    way("link", title, how, h("div.actions", h("a.btn", { href: x.url, target: "_blank", rel: "noopener noreferrer" }, "Open the clip", icon("external", 14)), help && out(help, "How it works"))),
    store.can("story.write") && way("clips", "I have the file", "It is your own clip, or its maker said yes.", h("div.actions", pick, h("label.btn", { for: "original" }, "Choose the file")))), { label: "this dialog" });

  async function message() {
    let m;
    try { m = await read(`viral/ask/${x.id}`); } catch (e) { toast(e.message, { tone: "bad" }); return; }
    const t = h("textarea", { rows: 9, readonly: true, lang: m.lang, "aria-label": "The message", value: m.text }), to = m.creator_url || m.url;
    const give = async () => { const ok = await copy(m.text); if (!ok) t.select(); toast(ok ? "Copied. Paste it in a message to the maker." : "Press Ctrl or Cmd and C to copy the marked text."); };
    ask.replaceChildren(t, h("div.actions", h("button.primary", { type: "button", onclick: give }, "Copy the message"), h("a.btn", { href: to, target: "_blank", rel: "noopener noreferrer" }, m.creator_url ? "Open the maker’s page" : "Open the clip", icon("external", 14))));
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
      if (r?.words) look(ctx, { find: r.words }); else if (r) { $("#look").value = typed = ""; if (r.go !== "#/viral") ctx.go(r.go.slice(2)); else look(ctx, { platform: "", lang: "" }); }
    } catch (x) { wrong = x.message; } finally { looking = false; ctx.redraw(); }
  };
  return h("form.look", { key: "look", onsubmit: go }, h("label", { for: "look" }, "Paste a link, or type a subject"),
    h("div.bar", h("input#look", { name: "text", type: "text", maxlength: 2000, required: true, autocomplete: "off", spellcheck: "false", value: typed || ctx.query.find || "", "aria-invalid": wrong ? "true" : null, oninput: (e) => { typed = e.target.value; if (wrong) { wrong = ""; ctx.redraw(); } } }),
      h("button.primary", { type: "submit", disabled: looking }, looking ? "Looking…" : "Go")), h("p.error", { role: "alert" }, wrong));
}

function films(d, ctx) {
  const find = d.find, q = find ? d.found || [] : d.free, few = all || find ? q : q.slice(0, FEW), day = ["no film", "one film a day", "two films a day", "three films a day"][d.auto] || `${d.auto} films a day`;
  return h("section", { key: "free", "aria-labelledby": "free" }, h("div.row-top", h("h2#free.grow", find ? `Free films about “${find}”` : "Free films"), find ? h("button.small", { type: "button", onclick: () => { typed = ""; look(ctx, { find: "" }); } }, "Back to all free films") : q.length > FEW && h("button.small", { type: "button", onclick: () => { all = !all; ctx.redraw(); } }, all ? "Show fewer" : `Show all ${q.length}`)),
    h("p.sub", "The makers of these allow a copy. Share the link as always, or post the video itself: the app fetches it, makes it fit the phone and names the maker."),
    q.length ? h("ul.strip", { class: all || find ? "all" : "scroll" }, few.map(film)) : h("p.empty", find ? "Nothing free was found. Try one plain English word." : "Nothing free is on the lists right now."),
    !find && d.auto > 0 && h("p.sub.auto", `The app takes ${day} by itself. The clips wait for your look.`, button("viral.auto", {}, { label: "Change", cls: "link small", perm: "workflow.write" })));
}

function leads(d, ctx) {
  const from = d.places.filter((p) => ["youtube", "dailymotion"].includes(p.platform) && p.at), at = Math.max(0, ...from.map((p) => p.at)), pick = (k, label, any, list) => h("label", label, h("select", { name: k, value: ctx.query[k] || "", onchange: (e) => look(ctx, { [k]: e.target.value }) }, h("option", { value: "" }, any), list.map(([v, t]) => h("option", { value: v, selected: ctx.query[k] === v }, t))));
  return h("section", { key: "viral", "aria-labelledby": "going" }, h("h2#going", "Going viral"), h("p.sub", `Share sends the link of the clip with its maker’s name and the way to your channel.${at ? ` Read ${ago(at, store.now())}.` : ""}`),
    h("div.filters#viral-filters", h("div.tabs", { role: "group", "aria-label": "How far back" }, Object.entries(WINDOWS).map(([k, t]) => h("button", { type: "button", key: k, "aria-pressed": String(d.window === k), onclick: () => look(ctx, { window: k === "day" ? "" : k }) }, t))),
      from.length > 1 && pick("platform", "Place", "All places", from.map((p) => [p.platform, p.platform_name])), pick("lang", "Language", "All five", Object.entries(LANGS).map(([k, v]) => [k, v[0]]))),
    d.viral.length ? h("ol.hotlist", d.viral.slice(0, rows).map((x) => line(x, d))) : h("p.empty", "Nothing is on this list right now. Try a longer time or another language."),
    h("div.actions", d.viral.length > rows && h("button", { type: "button", onclick: () => { rows = 999; ctx.redraw(); } }, `Show ${d.viral.length - rows} more`)),
    (d.left_out > 0 || ctx.query.calm) && h("p.sub", ctx.query.calm ? "Clips about tragedies and politics are on the list as well. " : `${plural(d.left_out, "clip")} about tragedies and politics ${d.left_out === 1 ? "is" : "are"} left out. `, h("button.link.small", { type: "button", onclick: () => look(ctx, { calm: ctx.query.calm ? "" : "0" }) }, ctx.query.calm ? "Leave them out" : "Show them")));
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
    const d = ctx.data, top = h("div.head", { key: "h" }, h("h1", "Viral"), h("p", "Everything the app found. Home shows the best one first; here you choose yourself."));
    if (!d) return [top, wait()];
    const order = ["youtube", "tiktok", "instagram", "facebook", "dailymotion", "commons", "nasa", "blender"], none = !d.places.some((p) => p.at);
    return [top, store.can("story.write") && box(ctx), none && h("p.notice", { key: "none", role: "status" }, icon("clock", 18), "The lists are being read for the first time. The first ones are here in a few seconds, and the page fills by itself."),
      d.find && films(d, ctx), (!none || d.viral.length > 0) && leads(d, ctx), !none && !d.find && films(d, ctx),
      h("section", { key: "places", "aria-labelledby": "places" }, h("div.row-top.spaced", h("h2#places.grow", "Where this comes from"), button("viral.now", {}, { label: "Read the lists now", ic: "make", cls: "small", perm: "source.run" })),
        h("ul.list", [...d.places].sort((a, b) => order.indexOf(a.platform) - order.indexOf(b.platform)).map(place)), h("p.sub", "The lists are read every hour, in English, Korean, Vietnamese, Japanese and Hindi. They are a part of the world, not all of it."))];
  },
  leave() { all = false; rows = ROWS; typed = wrong = ""; },
};
