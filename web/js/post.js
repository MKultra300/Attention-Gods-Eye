// The last step of the loop: watch one finished film, say yes, and each network takes one more press. The page Post and Home both show it.
import { $, h, icon } from "./dom.js";
import { ago, clip, lang, plural } from "./fmt.js";
import { barred, button, run, toast } from "./forms.js";
import { because, reasons } from "./parts.js";
import { store } from "./store.js";

// "unknown" and the states on the way belong to channels that the app serves by itself: there is nothing left to press for them.
const OUT = ["told", "private", "unlisted", "public", "scheduled", "uploaded", "processing", "dispatching", "unknown"], MINI = 12;
const chosen = new Map(), refused = new Map(), played = new Map(); // chips pressed for one film, why a press was refused, how much was watched
const here = new Set(JSON.parse(localStorage.getItem("attn:saved") || "[]")); // films that this browser has saved already
let now = null, playing = null, rolling = false, opened = false, busy = false, last = "";

const cover = (x) => `/api/w/${store.ws}/file/${x.id}/cover.jpg`;
export const show = (id) => { if (id !== now) { now = id; playing = null; last = ""; } };
const quick = (label, name, args, { cls = "", of = "", after } = {}) => h("button", { type: "button", class: cls, onclick: () => (barred() ? toast(barred(), { tone: "bad" }) : run(name, args).then((r) => r && after?.()).catch((e) => toast(e.message, { tone: "bad" }))) }, label, of && h("span.sr", ` “${of}”`));

/** The words go to the clipboard while this page still has the focus: the new tab takes it a moment later. */
function copy(text) {
  const t = h("textarea.sr", { readonly: true, tabindex: "-1", value: text }), at = document.activeElement;
  document.body.append(t);
  t.select();
  let ok = false;
  try { ok = document.execCommand("copy"); } catch { /* the other way follows */ }
  t.remove();
  at?.focus?.({ preventScroll: true });
  return ok || !navigator.clipboard ? Promise.resolve(ok) : navigator.clipboard.writeText(text).then(() => true, () => false);
}
const again = async (text) => toast((await copy(text)) ? "The text is copied." : "This browser does not let the app copy. Mark the text below and copy it yourself.", {});

/** The browser puts the film into its Downloads. Its name is the title, because YouTube takes the title from there. */
function save(x, address) {
  const a = h("a", { href: address, download: x.name, hidden: true });
  document.body.append(a);
  a.click();
  a.remove();
  here.add(x.digest);
  localStorage.setItem("attn:saved", JSON.stringify([...here].slice(-60)));
}

function screen(x, ctx) {
  const film = `/api/w/${store.ws}/file/${x.id}/video.mp4`, heard = (e) => { const v = e.target, r = v.played; let n = 0; for (let i = 0; i < r.length; i++) n += r.end(i) - r.start(i); if (v.duration > 0) played.set(x.digest, Math.min(100, Math.round((n / v.duration) * 100))); };
  if (playing === x.id) return h("video", { key: "v" + x.digest, keep: x.digest, src: film, poster: cover(x), controls: true, autoplay: true, playsinline: true, "aria-label": x.title, ontimeupdate: heard, onended: heard });
  return h("button.still", { key: "s" + x.digest, type: "button", "aria-label": `Watch “${x.title}”, ${clip(x.duration_ms || 0)}`, onclick: () => { playing = x.id; rolling = opened = true; ctx.redraw(); } },
    h("img", { src: cover(x), alt: "", width: 1080, height: 1920 }), h("span.go", icon("play", 30)), h("span.long", clip(x.duration_ms || 0)));
}

/** How one film stands with every network. A chip that was pressed counts for this film at once; the app remembers it for the next ones. */
function standing(x, d) {
  return d.networks.map((n) => {
    const hand = n.how === "hand", o = x.ops[hand ? n.platform : n.account];
    return { ...n, hand, op: o?.op, out: !!o && (OUT.includes(o.state) || (!hand && o.state !== "held")), asks: hand && o?.state === "ready" && o.handed, older: !!x.older[n.account], on: chosen.get(`${x.id} ${n.account}`) ?? (n.on && !x.left.includes(n.platform) && !x.older[n.account]) };
  });
}

function chips(x, nets, ctx) {
  const flip = async (n, on) => {
    const k = `${x.id} ${n.account}`;
    chosen.set(k, on);
    ctx.redraw();
    try { await run("post.to", { to: n.account, on, id: x.id }, { quiet: true }); } catch (e) { chosen.delete(k); toast(e.message, { tone: "bad" }); ctx.redraw(); }
  };
  return h("fieldset.nets", { key: "nets" }, h("legend", "Post on"), nets.map((n) => (n.out
    ? h("span.net.done", { key: n.account }, icon("check", 18), n.name, h("span.sr", n.hand ? ", posted" : ", the app takes care of it"))
    : h("label.net", { key: n.account, class: n.on ? "yes" : "" }, h("input", { type: "checkbox", checked: n.on, disabled: n.asks || !!barred("edition.approve"), onchange: (e) => flip(n, e.target.checked) }), n.name))));
}

/** The film that waits first, or the one that was chosen, with exactly one next step. */
export function panel(d, ctx) {
  const x = d.clips.find((c) => c.id === now) || d.clips[0];
  if (!x) return nothing(d);
  if (now !== x.id) { show(x.id); if (rolling) playing = x.id; } // whoever has started to watch goes on watching
  const nets = standing(x, d), asks = nets.find((n) => n.asks && n.account === last) || nets.find((n) => n.asks), rest = nets.filter((n) => n.on && !n.out && !n.asks), next = rest.find((n) => n.hand) || rest[0];
  const out = nets.filter((n) => n.out && n.hand), old = nets.filter((n) => n.older && !n.out).map((n) => n.name), role = barred("edition.approve"), bad = refused.get(x.id), la = lang(x.lang);

  const give = async (e, n, done) => {
    if (busy || e.detail > 1) { e.preventDefault(); return; } // a double click is one press
    busy = true;
    refused.delete(x.id);
    const copied = n.hand && copy(x.text[n.platform]);
    try {
      const r = await run("post.give", { id: x.id, digest: x.digest, to: n.account, every: rest.map((k) => k.account), ...(done && { done }), ...(played.has(x.digest) && { watched: played.get(x.digest) }) }, { quiet: n.hand });
      if (!r) return;
      last = n.account;
      if (r.file && !here.has(x.digest)) save(x, r.file);
      if (n.hand && !(await copied)) toast("The text could not be copied. Press “Copy the text”.", { tone: "bad" });
    } catch (err) { refused.set(x.id, err); } finally { busy = false; ctx.redraw(); }
  };
  const go = (n, label, done) => {
    const why = role || (x.hold.length ? "This cannot go out right now. The reason stands below." : "");
    if (why || !n.address) return h("button.primary.huge", { key: "go", type: "button", "aria-disabled": why ? "true" : null, onclick: (e) => (why ? toast(why, { tone: "bad" }) : give(e, n, done)) }, icon("send", 22), label);
    return h("a.btn.primary.huge", { key: "go", href: n.address, target: "_blank", rel: "noopener noreferrer", onclick: (e) => give(e, n, done) }, icon("external", 22), label);
  };
  const finish = async (n) => {
    if (busy) return;
    busy = true;
    refused.delete(x.id);
    try { await run("post.up", { id: n.op }); } catch (err) { refused.set(x.id, err); } finally { busy = false; ctx.redraw(); }
  };

  const question = () => h("div.ask", { key: "ask" }, h("p", asks.practice ? `This is practice, so nothing opened. In a real workspace the page of ${asks.name} would be open now.` : [`The film is in your Downloads as “${x.name}”, and the text is copied. `, h("a", { href: asks.address, target: "_blank", rel: "noopener noreferrer" }, `Open ${asks.name} again`)]),
    h("ol.path", asks.steps.map((t, i) => h("li", { key: i }, h("div.grow", h("p", t)), i === 0 && h("button.small", { type: "button", onclick: () => save(x, `/api/w/${store.ws}/post/${asks.op}/video`) }, "Save the film again"), i === 1 && h("button.small", { type: "button", onclick: () => again(x.text[asks.platform]) }, "Copy the text")))),
    x.label && because(x.label), h("h3", `Is it up on ${asks.name}?`),
    h("div.actions", next ? go(next, `Yes, next: ${next.name}`, asks.op) : h("button.primary.huge", { key: "end", type: "button", onclick: () => finish(asks) }, icon("check", 22), "Yes, done"),
      quick(`Leave out ${asks.name}`, "post.leave", { id: asks.op }, { cls: "huge quiet", after: () => { chosen.delete(`${x.id} ${asks.account}`); } })));
  const reader = () => h("div.ask", { key: "reader" }, h("h3", `Do you understand ${la}?`), h("p", `The people in this clip speak ${la}. Posting it means that you stand behind what they say.${store.me?.role === "owner" ? "" : " Ask the owner to add this language to your name."}`),
    h("div.actions", store.me?.role === "owner" && quick("Yes, I do", "post.reads", { lang: x.lang }, { cls: "primary huge" }), skip()));
  const skip = () => quick(out.length ? "That is enough" : "Skip", "post.skip", { id: x.id }, { cls: "huge quiet" });
  const post = () => h("div.ask", { key: "post" }, h("div.actions", next ? go(next, `Post on ${next.name}`) : h("p", "Choose at least one network."), skip(), !out.length && x.kind === "clip" && button("clip.edit", { id: x.id, version: x.version }, { label: "Change", cls: "huge quiet", perm: "edition.write", title: "Change this clip" })),
    x.hold.length > 0 && reasons(x.hold, { edition: x.id }),
    next && !x.hold.length && h("p.sub", next.hand ? `The text is copied and the film is saved. ${next.practice ? "This is practice: no page opens." : `${next.name} opens in a new tab, where you press the last button.`}` : `The app posts it on ${next.name} by itself.`), x.label && because(x.label));

  const more = d.clips.filter((c) => c !== x), n = more.length + d.more;
  return h("section.posting", { key: "posting", "data-role": "posting", "aria-label": "The next film" },
    h("div.screen", { key: "screen" }, screen(x, ctx)),
    h("div.todo", { key: "todo" }, h("div", { key: "what" }, h("h2", { lang: x.lang }, x.title), h("p.sub", [clip(x.duration_ms || 0), la, x.film && `from “${x.film}”`].filter(Boolean).join(", "))),
      chips(x, nets, ctx), old.length > 0 && h("p.sub", { key: "old" }, `An older version is on ${old.join(" and ")}. Take it down there first, or leave it as it is.`),
      h("p.sr", { key: "says", role: "status" }, asks ? `${asks.name} is open in another tab. Is it up on ${asks.name}?` : ""),
      asks ? question() : x.reads ? post() : reader(),
      h("div", { key: "bad", role: "alert" }, bad && (bad.detail?.reasons?.length ? [h("p", "Not yet. This is in the way:"), reasons(bad.detail.reasons, { edition: x.id })] : because(bad.message))),
      h("details", { key: "words" }, h("summary", "The text"), h("p.pre", { lang: x.lang }, x.text[(asks || next || nets[0])?.platform] || x.text.tiktok))),
    n > 0 && h("div.queue", { key: "queue" }, h("h3", `${plural(n, "more film")} ${n === 1 ? "waits" : "wait"}`), h("ul.scroll", more.slice(0, MINI).map((c) => h("li", { key: c.id }, h("button.still", { type: "button", "aria-label": `Show “${c.title}”`, onclick: () => { show(c.id); ctx.redraw(); scrollTo(0, 0); } }, h("img", { src: cover(c), alt: "", width: 1080, height: 1920 })))))));
}

const nothing = (d) => h("section.nothing", { key: "posting" }, h("h2", "Nothing waits for you"), h("p", d.making ? `${plural(d.making, "clip")} ${d.making === 1 ? "is" : "are"} being made right now and will appear here.` : "Finished clips appear here by themselves."),
  h("div.actions", h("a.btn.primary", { href: "#/viral" }, icon("viral", 18), "See what is viral"), h("a.btn", { href: "#/clips" }, icon("clips", 18), "Use a video of your own")));

/** A film was opened by a press: the keyboard goes along. */
export function drawn() {
  const v = opened && $("#main .posting video");
  if (v) { opened = false; v.focus(); }
}
export const rest = () => { playing = null; rolling = false; };

// what is left from earlier, and what is out ---------------------------------------------------------------------
export const asked = (d) => d.asked.length > 0 && h("section", { key: "asked" }, h("h2", "Did you post these?"), h("ul.list", d.asked.map((o) => h("li", { key: o.op, "data-role": "asked" }, h("div.grow", h("strong", { lang: o.lang }, o.title), h("div.sub", `You opened ${o.to} for it. The app cannot see your account.`)),
  h("div.actions", quick("Yes, it is up", "post.up", { id: o.op }, { cls: "small", of: o.title }), quick("No", "post.leave", { id: o.op }, { cls: "small", of: o.title }))))));

export const down = (d) => d.down.length > 0 && h("section", { key: "down" }, h("h2", "Take these down"), h("ul.list", d.down.map((o) => {
  const home = d.networks.find((n) => n.platform === o.platform)?.address, to = o.link || (home && new URL(home).origin);
  return h("li", { key: o.op, "data-role": "down" }, h("div.grow", h("strong", { lang: o.lang }, o.title), h("div.sub", `On ${o.to}. ${o.why} Open the post there and delete it.`)),
    h("div.actions", to && h("a.btn.small", { href: to, target: "_blank", rel: "noopener noreferrer" }, icon("external", 16), o.link ? "Open the post" : `Open ${o.to}`), quick("It is gone", "post.up", { id: o.op }, { cls: "small", of: o.title })));
})));

const row = (o) => h("li", { key: o.op, "data-role": "posted" }, h("div.grow", h("a", { href: `#/delivery/${o.op}` }, h("strong", { lang: o.lang }, o.title)), h("div.sub", `${o.to}, ${ago(o.at, store.now())}. ${o.how === "hand" ? "You said so." : "The platform confirmed it."}`)),
  h("div.actions", o.link ? h("a.btn.small", { href: o.link, target: "_blank", rel: "noopener noreferrer" }, icon("external", 16), "Open", h("span.sr", ` “${o.title}” on ${o.to}`)) : o.how === "hand" && button("post.link", { id: o.op }, { label: "Add the link", of: o.title, cls: "small", perm: "edition.approve" }),
    button("op.withdraw", { id: o.op }, { label: "Take it down", of: o.title, cls: "small", perm: "recall.write" })));
export const posted = (d) => d.posted.length > 0 && h("section", { key: "posted" }, h("h2", "Out in the world"), h("ul.list", d.posted.map(row)));
