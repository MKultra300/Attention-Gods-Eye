// The loop of the app: the most viral clip, one press, every network, the next clip. Home shows it.
import { $, h, icon } from "./dom.js";
import { LANGS, ago, count, lang, plural } from "./fmt.js";
import { barred, button, run, toast } from "./forms.js";
import { read } from "./net.js";
import { because, choose, copy, out, thumb, wait } from "./parts.js";
import { store } from "./store.js";

export const WINDOWS = { hour: "Hour", day: "Day", week: "Week", month: "Month" };
const TALL = ["tiktok", "instagram"], chosen = new Map(), gone = new Set(); // chips that were pressed count at once; so do clips that were shared or skipped just now
let now = null, last = null, playing = null, rolling = false, opened = false, busy = false, typed = null, wrong = "", hint = false;

export const names = (l) => (l.length > 1 ? `${l.slice(0, -1).join(", ")} and ${l.at(-1)}` : l[0] || "");
/** What Home asks the server for. The clip on the screen is asked for again, so a new reading of the lists never puts another one under the finger. */
export async function ask(ctx) {
  const clip = ctx.query.clip || now || "";
  return { ...(await read(`share?${new URLSearchParams({ window: ctx.query.window || "day", lang: ctx.query.lang || "", clip })}`)), asked: clip };
}
export const rest = () => { playing = now = last = typed = null; rolling = hint = false; wrong = ""; };

/** Another list: it starts with its first clip. */
const look = (ctx, p) => { now = playing = null; choose(ctx, { clip: "", ...p }); ctx.reload(); };
const show = (ctx, id) => { if (!rolling) playing = null; choose(ctx, { clip: id }); ctx.reload(); };

const nets = (x, d) => x.links.map((l) => ({ ...l, on: chosen.get(l.key) ?? d.on.includes(l.key), done: x.done.includes(l.key) }));
/** The clip that was asked for, or the first that waits. One that was skipped, or is out everywhere, makes room by itself.
 * An answer may still speak of the clip before: the one that was asked for since then stays on the screen until its own answer is here. */
export function current(d, ctx) {
  const id = ctx.query.clip, waits = (c) => !gone.has(c.id), x = (id && d.asked !== id && [...d.clips, last].find((c) => c?.id === id)) || d.clip;
  return x && (id || (waits(x) && (!x.done.length || nets(x, d).some((n) => n.on && !n.done)))) ? x : d.clips.find(waits);
}

export const why = (x, w) => (x.state === "added" ? `Added by you ${ago(x.last_seen, store.now())}.`
  : x.own ? `No. ${x.own.n} on ${x.platform_name}’s own list of the ${w}, ${lang(x.own.lang)}. ${count(x.count.total || 0)} views in all.`
    : x.count[w] ? `${plural(x.count[w], "view")} in the last ${w} on ${x.platform_name}.` : `${count(x.count.total || 0)} views in all on ${x.platform_name}.`);

function screen(x, ctx) {
  if (playing === x.id && x.player) return h("iframe", { key: "p" + x.id, keep: x.id, src: x.player, title: x.title, allow: "autoplay; encrypted-media; fullscreen; picture-in-picture", allowfullscreen: true, referrerpolicy: "strict-origin-when-cross-origin" });
  const inside = [h("span.sr", x.player ? `Watch “${x.title}”` : `Watch “${x.title}” on ${x.platform_name}`), thumb(x, 44), h("span.go", icon(x.player ? "play" : "external", 30))];
  if (!x.player) return h("a.still", { key: "s" + x.id, href: x.url, target: "_blank", rel: "noopener noreferrer" }, inside);
  return h("button.still", { key: "s" + x.id, type: "button", onclick: () => { playing = x.id; rolling = opened = true; ctx.redraw(); } }, inside);
}

function chips(x, d, ctx) {
  const flip = async (n, on) => {
    chosen.set(n.key, on);
    ctx.redraw();
    try { await run("share.to", { to: n.key, on }, { quiet: true }); } catch (e) { toast(e.message, { tone: "bad" }); } finally { chosen.delete(n.key); ctx.refresh(); }
  };
  return h("fieldset.nets", { key: "nets" }, h("legend", "Share on"), nets(x, d).map((n) => (n.done
    ? h("span.net.done", { key: n.key }, icon("check", 18), n.name, h("span.sr", ", done"))
    : h("label.net", { key: n.key, class: n.on ? "yes" : "" }, h("input", { type: "checkbox", checked: n.on, disabled: !!barred("edition.approve"), onchange: (e) => flip(n, e.target.checked) }), n.key === "repost" ? `Repost on ${n.name}` : n.name))));
}

/** The address that stands under every share. It is asked for once, where it is needed. */
function mine(d, ctx) {
  if (d.channel) return h("p.sub", { key: "mine" }, "The way to you under every share: ", h("strong", d.channel.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "")), " ", button("share.channel", {}, { label: "Change", of: "your channel", cls: "link small", perm: "settings.write" }));
  if (!store.can("settings.write")) return null;
  const go = async (e) => {
    e.preventDefault();
    try { if (await run("share.channel", { url: $("#channel").value })) { typed = null; wrong = ""; } } catch (x) { wrong = x.message; ctx.redraw(); }
  };
  return h("form.look", { key: "mine", onsubmit: go }, h("label", { for: "channel" }, "Your channel, so that people find the way to you"),
    h("div.bar", h("input#channel", { name: "url", type: "text", inputmode: "url", maxlength: 300, required: true, autocomplete: "off", spellcheck: "false", placeholder: "youtube.com/@yourname", value: typed || "", "aria-invalid": wrong ? "true" : null, oninput: (e) => { typed = e.target.value; if (wrong) { wrong = ""; ctx.redraw(); } } }), h("button", { type: "submit" }, "Save")),
    h("p.error", { role: "alert" }, wrong));
}

/** One press. The computer opens all pages itself; where it cannot, the browser opens as many as it allows and the button names the next one. */
async function give(x, d, ctx) {
  if (busy) return;
  const left = nets(x, d).filter((n) => n.on && !n.done), copied = copy(x.text); // the words first: a new tab takes the clipboard away
  let to = left;
  if (!d.opens && !d.practice) {
    to = [];
    for (const n of left) {
      const w = window.open("about:blank", "_blank");
      if (!w) break;
      w.opener = null;
      w.location.replace(n.address);
      to.push(n);
    }
    if (!to.length) { toast("Your browser let no page open. Allow pop-ups for this page: the sign stands at the end of the address bar.", { tone: "bad" }); return; }
    hint = hint || to.length < left.length;
  }
  busy = true;
  try {
    const all = to.length === left.length, r = await run("share.out", { id: x.id, to: to.map((n) => n.key), open: !!d.opens }, { quiet: true });
    if (!r) return;
    if (all) next(x);
    choose(ctx, { clip: all ? "" : x.id });
    if (!(await copied)) toast("The text could not be copied. It stands below the button.", { tone: "bad" });
    else if (all) toast(d.practice ? "This is practice, so nothing opened." : `${r.said} Press the last button there.`, { undo: () => back(x, r, ctx), ms: 15000 });
  } catch (e) { toast(e.message, { tone: "bad" }); if (e.code === "browser") d.opens = false; } finally { busy = false; ctx.refresh(); }
}
const next = (x) => { gone.add(x.id); now = null; if (!rolling) playing = null; };
const back = (x, r, ctx) => run(r.undo.do, r.undo.args, { quiet: true }).then(() => { gone.delete(x.id); show(ctx, x.id); }).catch((e) => toast(e.message, { tone: "bad" }));

async function skip(x, ctx) {
  if (busy) return;
  busy = true;
  try {
    const r = await run("share.skip", { id: x.id }, { quiet: true });
    if (!r) return;
    next(x);
    choose(ctx, { clip: "" });
    toast(r.said, { undo: () => back(x, r, ctx), ms: 12000 });
  } catch (e) { toast(e.message, { tone: "bad" }); } finally { busy = false; ctx.refresh(); }
}

function bar(d, ctx) {
  return h("div.filters", { key: "bar" }, h("div.tabs", { role: "group", "aria-label": "How far back" }, Object.entries(WINDOWS).map(([k, t]) => h("button", { type: "button", key: k, "aria-pressed": String(d.window === k), onclick: () => look(ctx, { window: k === "day" ? "" : k }) }, t))),
    h("label", h("span.sr", "Language"), h("select", { name: "lang", value: d.lang, onchange: (e) => look(ctx, { lang: e.target.value }) }, h("option", { value: "" }, "All languages"), Object.entries(LANGS).map(([k, v]) => h("option", { value: k, selected: d.lang === k }, v[0])))));
}

/** What is left to say below: the last share with its way back, and what is missing. */
function foot(d) {
  const r = d.recent[0], fresh = r && store.now() - r.at < 3_600_000;
  return [fresh && h("p.sub", { key: "last" }, "Last shared: ", h("span", { lang: r.lang || null }, `“${r.title}”`), ` on ${names(r.to)}, ${ago(r.at, store.now())}. `, h("a", { href: "#/post" }, d.today.clips > 1 ? `All ${d.today.clips} of today` : "See it")),
    d.needs.includes("youtube_trends") && store.can("secret.write") && h("p.sub", { key: "key" }, "YouTube’s own list is missing. It needs a free key of yours. ", button("source.key", { key: "youtube_trends" }, { label: "Connect it", of: "YouTube’s list", cls: "link small", perm: "secret.write" }))];
}

const step = (role, ...kids) => h("section.sharing", { key: "sharing", "data-role": role, "aria-label": "The next clip" }, kids);
/** The panel of Home. */
export function panel(d, ctx) {
  if (!d) return step("looking", wait());
  const x = current(d, ctx), first = !d.at || store.state.queue?.["viral.hour"];
  if (!x) {
    return step(first ? "looking" : "through", bar(d, ctx), h("div.todo", { key: "none" }, h("h2", first ? "The app is looking at what the world watches" : "You are through"),
      h("p", first ? "The first clips are here in a few seconds." : "Every clip on this list is shared or skipped. The lists are read again every hour."), !first && h("div.actions", d.window !== "week" && h("button.primary.huge", { type: "button", onclick: () => look(ctx, { window: "week" }) }, "Show the week"), h("a.btn.huge.quiet", { href: "#/viral" }, "See all lists")), mine(d, ctx), foot(d)));
  }
  last = x;
  if (now !== x.id) { now = x.id; playing = rolling && x.player ? x.id : null; } // whoever has started to watch goes on watching
  const all = nets(x, d), left = all.filter((n) => n.on && !n.done), part = x.done.length > 0 && left.length > 0, role = barred("edition.approve"), stopped = ["install", `ws:${store.ws}`].some((k) => store.state.stop.scopes[k]?.stopped);
  const no = role || (stopped ? "Everything is stopped. Start again first." : left.length || x.done.length ? "" : "Choose at least one network."), paste = left.filter((n) => n.paste).map((n) => n.name), more = d.clips.filter((c) => c.id !== x.id && !gone.has(c.id)).slice(0, 8);
  const done = x.done.length > 0 && !left.length;
  return step("share", bar(d, ctx),
    h("div.screen.wide", { key: "screen", class: playing === x.id && TALL.includes(x.platform) ? "tall" : "" }, screen(x, ctx)),
    h("div.todo", { key: "todo" }, h("div", { key: "what" }, h("h2", { lang: x.lang || null }, out(x.url, x.title)), h("p", why(x, d.window)), h("p.sub", [x.creator && `By ${x.creator}`, x.lang && lang(x.lang), x.published_at && `published ${ago(x.published_at, store.now())}`].filter(Boolean).join(", "))),
      x.because && h("p.sub", { key: "because" }, x.because), !d.channel && mine(d, ctx),
      h("div.actions", { key: "do" }, done ? h("button.primary.huge", { key: "go", type: "button", onclick: () => look(ctx, {}) }, icon("right", 22), "Next clip")
        : h("button.primary.huge", { key: "go", type: "button", "aria-disabled": no ? "true" : null, onclick: () => (no ? toast(no, { tone: "bad" }) : give(x, d, ctx)) }, icon("send", 22), part ? `Next: ${left[0].name}` : "Share"),
      !done && h("button.huge.quiet", { key: "skip", type: "button", "aria-disabled": barred("story.write") ? "true" : null, onclick: () => (barred("story.write") ? toast(barred("story.write"), { tone: "bad" }) : part ? look(ctx, {}) : skip(x, ctx)) }, part ? "That is enough" : "Skip"),
      navigator.share && !d.practice && h("button.huge.quiet", { key: "apps", type: "button", onclick: () => navigator.share({ text: x.text }).catch(() => {}) }, "Other apps…")),
      h("p.sub", { key: "how" }, no || (done ? `It is out on ${names(all.filter((n) => n.done).map((n) => n.name))}.` : d.practice ? "This is practice: nothing opens." : [`${names(left.map((n) => n.name))} ${left.length === 1 ? "opens" : "open"} with the text and the link.`, paste.length > 0 && ` On ${names(paste)} you paste it, it is already copied.`, " You press the last button there."])),
      hint && part && because("Your browser opens one page for each press. To open all at once, allow pop-ups for this page: the sign stands at the end of the address bar."),
      h("details", { key: "words" }, h("summary", "The text"), h("p.pre", { lang: x.lang || null }, x.text), h("p.sub", "TikTok, Instagram and YouTube Shorts take no links from elsewhere. Clips that live on TikTok or Instagram can be reposted there: such a clip shows that button here.")),
      foot(d)),
    h("div.nethere", { key: "nets" }, chips(x, d, ctx), d.channel && mine(d, ctx)),
    more.length > 0 && h("div.upnext", { key: "next" }, h("h3", d.more + d.clips.length - 1 > more.length ? `Next, ${d.more + d.clips.length - 1} in line` : "Next"), h("ul.scroll", more.map((c) => h("li", { key: c.id }, h("button.still", { type: "button", onclick: () => show(ctx, c.id) }, thumb(c, 26), h("span.clip", { lang: c.lang || null }, c.title)))))));
}

// the page Post: the book of what went out, and what the app made of it -----------------------------------------------------------
export function book(d) {
  const of = (x) => h("span.sr", ` for “${x.title}”`), back = (x) => run("share.undo", { id: x.id, to: x.keys }).catch((e) => toast(e.message, { tone: "bad" })), no = barred("edition.approve"), today = d.shared.filter((x) => x.at > store.now() - 86_400_000);
  if (!d.shared.length) return null;
  return h("section", { key: "book" }, h("h2", "What you shared"), h("p.sub", `${today.length ? `${plural(today.length, "clip")} on ${plural(today.reduce((n, x) => n + x.to.length, 0), "network")} in the last day. ` : ""}The app opened these pages for you. It does not look into your accounts.`),
    h("ul.list", d.shared.map((x) => h("li", { key: x.url, "data-role": "shared" }, h("div.grow", h("strong", { lang: x.lang || null }, out(x.url, x.title)), h("div.sub", `${names(x.to)}, ${ago(x.at, store.now())}.`)),
      h("div.actions", x.there && !no && h("a.btn.small", { href: `#/home?clip=${x.id}` }, "More networks", of(x)), x.there && !no && h("button.small.ghost", { type: "button", onclick: () => back(x) }, "It did not go out", of(x)))))));
}

export function taste(d) {
  const l = d.learned, on = (v) => run("share.learn", { on: v }).catch((e) => toast(e.message, { tone: "bad" })), few = l.choices < l.least;
  const says = !l.on ? "Learning is switched off. The lists keep their own order." : few ? `The app learns from what you share and what you skip, and brings clips like those you share to the front. It starts after ${l.least} choices${l.choices ? `; you made ${l.choices}` : ""}.`
    : `From ${plural(l.choices, "choice")}: ${l.more.length ? `clips ${names(l.more)} come earlier` : "nothing stands out yet"}${l.less.length ? `, clips ${names(l.less)} come later` : ""}. A clip moves by a few places at most, and the counts stay on this computer.`;
  return h("section", { key: "taste", "data-role": "learned" }, h("h2", "It learns what works for you"), h("p", says), store.can("workflow.write") && h("div.actions", h("button.small", { type: "button", onclick: () => on(!l.on) }, l.on ? "Switch it off" : "Switch it on"), l.choices > 0 && button("share.forget", {}, { label: "Forget it", cls: "small ghost", perm: "workflow.write" })));
}

/** The film was opened by a press: the keyboard goes along. */
export function drawn() {
  const v = opened && $("#main .sharing iframe");
  if (v) { opened = false; v.focus(); }
}
