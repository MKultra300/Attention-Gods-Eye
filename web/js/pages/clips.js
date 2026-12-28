// Clips: a recording goes in, its best moments come out finished for the phone.
import { $, h, icon } from "../dom.js";
import { EDITION, OP, ago, badge, bytes, clip, day, plural, span } from "../fmt.js";
import { button, dialog } from "../forms.js";
import { ACCEPT, take } from "../film.js";
import { read } from "../net.js";
import { because, facts, out, wait } from "../parts.js";
import { store } from "../store.js";

const file = (id, n) => `/api/w/${store.ws}/file/${id}/${n}`;
const MAKING = ["draft", "queued", "rendering"];
let playing = null, opened = false; // the one clip that plays on the sheet

/** The large place where a recording goes in. It stays on top, small, once there is something to see. */
function door(small) {
  const pick = h("input#recording.sr", { type: "file", accept: ACCEPT, multiple: true, onchange: (e) => { take(e.target.files); e.target.value = ""; } });
  return h("section.drop", { key: "door", class: small ? "small-drop" : "", "aria-label": "Add a recording" }, icon("clips", small ? 28 : 52),
    h("div.grow", h("p.big", small ? "Drop another recording here" : "Drop a video here"), h("p.sub", small ? "Long ones are fine." : "A podcast, a stream, a talk, a match: anything you made yourself. The app finds the best moments and finishes them for the phone. Long ones are fine.")),
    h("div.actions", pick, h("label.btn", { for: "recording", class: small ? "" : "primary" }, "Choose a file")),
    !small && h("details", h("summary", "My video is already on YouTube, TikTok, Instagram or Facebook"),
      h("p", "Get your own original back there, then drop it here. On YouTube: open YouTube Studio, choose Content, point at the video, open its menu and press Download. ", out("https://support.google.com/youtube/answer/56100?hl=en", "YouTube’s own guide")),
      h("p", "In the other apps, open your own video and save it to the phone. The file from your camera is better if you still have it: it is sharper and carries no logo."),
      h("p", "Videos of other people belong to them. The app does not download them.")));
}

function screen(c, ctx) {
  if (!c.film) {
    const making = MAKING.includes(c.state), [ic, text] = making ? ["make", "Being made"] : ["hold", "Not finished"];
    return h("div.noplay", { key: "none", class: making ? "t-making" : "t-hold" }, icon(ic, 28), h("p", text));
  }
  if (playing === c.edition) return h("video", { key: "v" + c.digest, keep: c.digest, src: file(c.edition, "video.mp4"), poster: file(c.edition, "cover.jpg"), controls: true, autoplay: true, playsinline: true, "aria-label": c.title });
  return h("button.still", { key: "s" + c.digest, type: "button", "aria-label": `Watch “${c.title}”, ${clip(c.duration_ms || 0)}`, onclick: () => { playing = c.edition; opened = true; ctx.redraw(); } },
    h("img", { src: file(c.edition, "cover.jpg"), alt: "", width: 1080, height: 1920 }), h("span.go", icon("play", 26)), h("span.long", clip(c.duration_ms || 0)));
}

/** Where it stands, only when that is not simply "ready to watch". */
function stands(c) {
  if (c.ops.length) return h("ul.where", c.ops.map((o) => h("li", { key: o.id }, h("a", { href: `#/delivery/${o.id}` }, o.label), badge(OP, o.state))));
  if (c.state === "held" || c.state === "failed") return h("p.sub", c.why_held || "It could not be made.");
  return c.state === "approved" && badge(EDITION, "approved");
}

function card(c, ctx) {
  const busy = MAKING.includes(c.state), stuck = ["held", "failed"].includes(c.state), a = { id: c.edition, version: c.version }, why = c.why[0];
  return h("li.clipcard", { key: c.story, "data-role": "clip" }, h("div.screen", { key: "screen" }, screen(c, ctx)),
    h("div.about", { key: "about" }, h("h3", { lang: c.lang }, c.title), why && h("p.sub", `${why[0].toUpperCase()}${why.slice(1)}.`), stands(c)),
    h("div.actions", { key: "do" }, c.film && !c.ops.length && !stuck && h("a.btn.primary.small", { href: `#/edition/${c.edition}` }, icon("send", 16), "Post"),
      stuck && button("edition.redo", a, { label: "Make it again", cls: "small", perm: "edition.write" }),
      !busy && button("clip.edit", a, { label: "Change", cls: "small", perm: "edition.write", title: "Change this clip" }),
      !c.ops.length && button("clip.drop", { id: c.edition }, { label: "Throw away", cls: "small", perm: "story.write" })));
}

function about(f) {
  const end = () => d.close(), here = ["ready", "listening"].includes(f.state);
  const d = dialog("About this recording", h("div.stack", facts(["Name", f.title], ["Length", f.seconds > 0 && span(f.seconds * 1000)], ["Language", f.language], ["Size", bytes(f.bytes)], ["Credit", f.attribution], ["Licence", f.licence], ["Comes from", f.url && out(f.url, "Its page")],
    ["Stays on this computer until", here && day(f.keep_until)]), h("p.sub", "The app does not check whether what people say in your own recording is true."),
  h("div.actions", here && button("film.drop", { id: f.id }, { label: "Remove the recording", ic: "gone", perm: "story.write", done: end }), !f.barred && button("film.forbid", { id: f.id }, { label: "Stop using this recording", ic: "warn", perm: "recall.write", done: end }))));
}

function progress(f) {
  if (f.barred) return because(`Nothing is made from this recording any more, and its clips were deleted. ${f.why}`);
  if (f.state === "failed") return because(f.why, button("film.again", { id: f.id }, { label: "Try again", cls: "small", perm: "story.write" }));
  if (f.state !== "listening" && f.state !== "fetching") return f.why && h("p.sub", f.why);
  const n = Math.round((f.done || 0) * 100);
  return h("div.hearing", h("progress", { max: 100, value: n, "aria-label": `Listening to ${f.title}` }), h("p.sub", `${f.step || "Listening"}${n ? `, ${n} %` : ""}. You can close this page. It goes on by itself.`));
}

function recording(f, ctx) {
  const seen = f.clips.filter((c) => (f.barred ? c.ops.length : c.state !== "withdrawn")), away = f.barred ? [] : f.clips.filter((c) => c.state === "withdrawn");
  return h("section.recording", { key: f.id, "aria-label": f.title },
    h("div.row-top", { key: "top" }, h("div.grow", h("h2", f.title), h("p.sub", [f.seconds > 0 && span(f.seconds * 1000), f.language, `added ${ago(f.created_at, store.now())}`].filter(Boolean).join(", "))),
      f.state === "ready" && button("clip.new", { id: f.id }, { label: "Cut another moment", ic: "plus", cls: "small", perm: "story.write" }), h("button.small", { type: "button", onclick: () => about(f) }, "About this recording")),
    h("div", { key: "how" }, progress(f)),
    seen.length > 0 && h("ul.sheet", { key: "sheet" }, seen.map((c) => card(c, ctx))),
    away.length > 0 && h("details.away", { key: "away" }, h("summary", `${plural(away.length, "clip")} thrown away`), h("ul.list", away.map((c) => h("li", { key: c.story }, h("span.grow", { lang: c.lang }, c.title), button("clip.back", { id: c.edition }, { label: "Bring back", cls: "small", perm: "story.write" }))))));
}

export default {
  read: (ctx) => read(ctx.arg[0] ? `clips?film=${encodeURIComponent(ctx.arg[0])}` : "clips"),
  view(ctx) {
    const d = ctx.data;
    if (!d) return [h("h1", { key: "h" }, "Clips"), wait()];
    const any = d.films.length > 0, one = ctx.arg[0];
    return [h("div.head", { key: "h" }, h("h1", "Clips"), any && !one && h("p", "The best moments of your recordings, finished for the phone."), one && h("div.actions", h("a.btn", { href: "#/clips" }, "Show all recordings"))), store.can("story.write") && !one && door(any),
      one && !any && h("p.empty", { key: "none" }, "This recording is not here any more."), d.films.map((f) => recording(f, ctx))];
  },
  drawn() {
    const v = opened && $("#main .screen video");
    if (v) { opened = false; v.focus(); }
  },
  leave() { playing = null; },
};
