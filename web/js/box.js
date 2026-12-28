// The frame an added feature lives in. It has no network, no cookies and no way into this page. It can ask, and the app decides.
import { $$, h, icon } from "./dom.js";
import { clip, lang } from "./fmt.js";
import { toast } from "./forms.js";
import { call, ws } from "./net.js";
import { store } from "./store.js";

let film = null, said = 0, again = null; // what a feature asked to show, and who draws it

/** The page of a feature. `keep` lets it survive every redraw of the page around it. */
export const box = (f, title) => h("div.boxed", { key: "b" + f.key }, h("iframe", { keep: `${f.key} ${f.version}`, src: `/feature/${store.ws}/${encodeURIComponent(f.key)}`, sandbox: "allow-scripts", referrerpolicy: "no-referrer", title: title || f.title, "data-key": f.key, "data-title": f.title }));

/** The app's own player beside the feature. The feature only names an edition and a second. */
export function watch(ctx) {
  again = ctx.redraw;
  if (!film) return null;
  const e = store.edition(film.id), src = `/api/w/${store.ws}/file/${film.id}/`;
  return h("aside.beside", { key: "film", "aria-label": "The edition this feature points to" },
    h("div.row-top", h("strong.grow", { lang: e?.lang }, e ? `${lang(e.lang)}: ${e.title}` : "An edition"), h("button.ghost.small", { type: "button", "aria-label": "Close the player", onclick: () => { film = null; ctx.redraw(); } }, icon("cross", 18))),
    h("div.player", { key: "p" + film.id }, h("video#side-film", { controls: true, playsinline: true, preload: "metadata", poster: `${src}cover.jpg`, src: `${src}video.mp4`, keep: "film" + film.id, "aria-label": e?.title || "Edition" })),
    h("p.sub", { role: "status" }, `Shown from ${clip(film.at * 1000)}. `, h("a", { href: `#/edition/${film.id}` }, "Open this edition")));
}
export const shut = () => { film = null; again = null; };

function show(id, at) {
  film = { id, at };
  again?.();
  requestAnimationFrame(() => requestAnimationFrame(() => { // the page draws itself in the next frame
    const v = document.getElementById("side-film");
    if (!v) return;
    const jump = () => { v.pause(); v.currentTime = at; }, r = v.getBoundingClientRect();
    if (v.readyState >= 1) jump(); else v.addEventListener("loadedmetadata", jump, { once: true });
    if (r.top < 0 || r.bottom > innerHeight) v.scrollIntoView({ block: "nearest" });
  }));
}

addEventListener("message", async (e) => {
  const m = e.data, f = $$("iframe[data-key]").find((x) => x.contentWindow === e.source);
  if (!f || !m || typeof m !== "object" || m.attn !== 1) return; // not one of our frames, or not in our words
  if (typeof m.size === "number") { f.style.height = `${Math.min(20000, Math.max(120, Math.ceil(m.size)))}px`; return; }
  if (typeof m.play === "string") { if (/^[a-z0-9_]{4,60}$/.test(m.play)) show(m.play, Math.max(0, Number(m.at) || 0)); return; }
  if (typeof m.say === "string") { if (Date.now() - said > 1200) { said = Date.now(); toast(`${f.dataset.title}: ${m.say.slice(0, 200)}`); } return; }
  if (typeof m.call !== "string" || typeof m.id !== "number") return;
  const back = (x) => e.source?.postMessage({ attn: 1, id: m.id, ...x }, "*"); // the frame has no origin of its own that could be named
  if (store.history) { back({ error: "You are looking at the past. Go back to now first." }); return; }
  try { back({ value: (await call("POST", ws(`feature/${encodeURIComponent(f.dataset.key)}/call`), { name: m.call, data: m.data || {} })).value }); } catch (x) { back({ error: x.message }); }
});
