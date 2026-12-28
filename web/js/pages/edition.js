import { $, h, icon } from "../dom.js";
import { EDITION, LANGS, LEVEL, OP, ago, badge, bytes, clip, lang, secs, span, stamp } from "../fmt.js";
import { button, safe } from "../forms.js";
import { read } from "../net.js";
import { reasons } from "../parts.js";
import { store } from "../store.js";

const file = (d, n, dl) => `/api/w/${store.ws}/file/${d.id}/${n}${dl ? "?download=1" : ""}`;
const FILES = { video: ["video.mp4", "Video"], cover: ["cover.jpg", "Cover picture"], subtitles: ["subtitles.srt", "Subtitles"], qc: ["quality.json", "Check report"] };
const SCORES = { accuracy: "Accuracy", naturalness: "Natural language", promise: "Title keeps its promise", payoff: "Payoff", originality: "Originality", timing: "Timing", readability: "Readable text", pronunciation: "Pronunciation" };

const jump = (t) => { const v = $("#film"); if (!v) return; v.currentTime = Math.max(0, t); v.play().catch(() => {}); v.scrollIntoView({ block: "nearest" }); };

function player(d) {
  const gone = d.meta?.film_deleted;
  if (gone) return h("div.noplay", { key: "gone" }, icon("gone", 30), h("p", `The film was deleted on ${stamp(gone.at)}, because something it was made from may no longer be used. ${gone.why}`));
  if (!d.files.video) return h("div.noplay", { key: "none" }, icon(d.state === "failed" || d.state === "held" ? "hold" : "make", 30), h("p", { failed: "The video could not be made.", held: "This edition is on hold and has no video yet.", queued: "The video waits for its turn.", rendering: "The video is being made. This takes a few minutes.", draft: "No video yet." }[d.state] || "No video yet."));
  return h("div.player", { key: "p" + d.digest }, h("video#film", { controls: true, playsinline: true, preload: "metadata", poster: file(d, "cover.jpg"), src: file(d, "video.mp4"), keep: d.digest, "aria-label": `${lang(d.lang)} video: ${d.meta.title}` }, h("p", "Your browser cannot play this video. Download it instead.")));
}

const SEEN = { private: "only you", unlisted: "people with the link", public: "everyone" };
/** One entry per destination. What stands against every audience is said once; what stands against one audience names it. */
function places(gates) {
  const by = new Map();
  for (const g of gates) by.set(g.account, [...(by.get(g.account) || []), { ...g, hold: [...g.hold, ...(g.hold.length ? [] : g.authority.map((text) => ({ code: "authority", text, fix: { label: "Allow posting", view: "destinations" } })))] }]);
  return [...by.values()].map((l) => {
    const all = l[0].hold.filter((x) => l.every((g) => g.hold.some((y) => y.text === x.text)));
    return { ...l[0], ready: l.filter((g) => !g.hold.length).map((g) => g.visibility), hold: [...all, ...l.flatMap((g) => g.hold.filter((x) => !all.some((y) => y.text === x.text)).map((x) => ({ ...x, pre: `For ${SEEN[g.visibility]}` })))], wait: Math.min(...l.map((g) => g.wait || Infinity)) < Infinity ? Math.min(...l.map((g) => g.wait || Infinity)) : null };
  });
}

function decision(d) {
  const mine = store.me, machine = d.reviews.filter((r) => r.current && r.reviewer_kind === "machine")[0], human = d.reviews.filter((r) => r.current && r.reviewer_kind === "human" && r.verdict === "pass")[0], ap = d.approvals.filter((a) => a.current !== false && !a.revoked_at);
  const step = (n, label, done, body) => h("li", { key: n, class: done ? "done" : "" }, h("div.grow", h("strong", label), body), done && h("span.badge.t-out", icon("check", 16), "Done"));
  if (["superseded", "withdrawn"].includes(d.state)) return h("section.panel", { key: "dec" }, h("h2", d.state === "superseded" ? "A newer revision replaced this one" : "This edition was withdrawn"), d.revisions[0] && d.revisions[0].id !== d.id && h("a.btn", { href: `#/edition/${d.revisions[0].id}` }, "Open the newest revision"));
  const speaks = d.wordless || mine?.langs?.includes(d.lang), film = d.digest && d.files.video && ["review", "approved"].includes(d.state), own = mine?.role === "owner", no = d.meta?.film_deleted && h("p.sub", "The film was deleted. Make it again, then it can be judged.");
  return h("section.panel", { key: "dec" }, h("h2", "From video to post"), h("ol.path",
    step(1, "Automatic checks", d.quality?.verdict === "clean", h("p.sub", machine ? `${d.quality.findings.length ? `${d.quality.findings.length} notes, none blocks it` : "Nothing found"}. A machine cannot judge whether it sounds natural.` : d.why || "Not run yet.")),
    step(2, `A person who reads ${lang(d.lang)} passes it`, !!human, human ? h("p.sub", `${human.reviewer || "A reviewer"}, ${stamp(human.at)}${human.note ? `: ${human.note}` : ""}`) : no || [h("p.sub", speaks ? "Watch it once to the end, then record what you think." : `Your profile does not list ${lang(d.lang)}. ${own ? "If you do not read it well yourself, ask someone who does." : "Ask someone who reads it well."}`),
      film && (speaks ? button("edition.review", { id: d.id, digest: d.digest }, { label: "Record a review", perm: "review.write", cls: "primary" }) : own && button("post.reads", { lang: d.lang }, { label: `I read ${lang(d.lang)} well`, perm: "review.write", cls: "primary" }))]),
    step(3, "You approve it for one destination", ap.length > 0, [ap.length ? h("ul", ap.map((a) => h("li.sub", `${store.account(a.account_id)?.label || a.account || "A destination"}: ${a.visibility || ""} ${a.publish_at ? stamp(a.publish_at) : ""}`))) : h("p.sub", "Approval is for this exact file. A later change needs a new one."), film && button("edition.approve", { id: d.id, digest: d.digest }, { label: ap.length ? "Approve for another destination" : "Approve for a destination", perm: "edition.approve", cls: human && !ap.length ? "primary" : "" })]),
    step(4, "It goes out", d.ops.some((o) => ["told", "private", "unlisted", "public"].includes(o.state)), d.ops.length ? h("ul", d.ops.map((o) => h("li", h("a", { href: `#/delivery/${o.id}` }, o.to || store.account(o.account || o.account_id)?.label || "Delivery"), " ", badge(OP, o.state)))) : h("p.sub", "Nothing is sent before the three steps above."))),
  d.gates.length && h("details", { key: "g", open: d.state === "approved" }, h("summary", "What each destination still needs"), h("ul.list", places(d.gates).map((g) => h("li", { key: g.account }, h("div.grow", h("strong", g.label), h("span.sub", `${g.environment === "test" ? " practice" : ""}${g.ready.length ? `. Ready as ${g.ready.map((v) => SEEN[v]).join(", ")}` : ""}`), g.hold.length ? reasons(g.hold, { edition: d.id, story: d.story.id, account: g.account }) : null, g.wait && h("div.sub", `It waits until ${stamp(g.wait)}.`)), g.ready.length ? h("span.badge.t-out", icon("check", 16), "Ready") : h("span.badge.t-hold", icon("hold", 16), "Not ready"))))));
}

function findings(d) {
  const q = d.quality;
  if (!q?.verdict && !d.why) return null;
  return h("section", { key: "find" }, h("h2", "What the checks found"), d.why && h("p.because", icon("warn", 18), h("span", d.why)),
    q?.findings?.length ? h("ul.list", q.findings.map((f, i) => h("li", { key: i }, badge(LEVEL, f.level), h("div.grow", f.detail), typeof f.at === "number" && h("button.small", { type: "button", onclick: () => jump(f.at) }, icon("play", 16), clip(f.at * 1000))))) : q?.verdict && h("p", "Nothing was found."),
    q?.sound && h("p.sub", `Loudness ${q.sound.lufs} LUFS${q.sound.true_peak != null ? `, highest peak ${q.sound.true_peak} dBTP` : ""}. ${q.container ? `${q.container.width} × ${q.container.height}, ` : ""}${secs(d.duration_ms)}.`));
}

/** Only the newest version of a film can be changed. */
const newest = (d) => !d.revisions[0] || d.revisions[0].id === d.id;

function words(d) {
  const heard = d.quality?.heard || [], last = newest(d);
  if (d.script?.kind === "clip") return d.script.said && h("section", { key: "words" }, h("div.row-top", h("h2.grow", "What is said"), last && button("clip.edit", { id: d.id, version: d.version }, { label: "Change this clip", ic: "edit", perm: "edition.write" })), h("p", { lang: d.lang }, d.script.said));
  return h("section", { key: "words" }, h("div.row-top", h("h2.grow", "What is said"), last && [button("edition.edit", { id: d.id, version: d.version }, { label: "Change the text", ic: "edit", perm: "edition.write" }), button("edition.voice", { id: d.id, version: d.version }, { label: "Change the voice", ic: "asset", perm: "edition.write" })]),
    h("p.sub", "The left line is the script. The right line is what a second, independent program heard in the finished sound."),
    heard.length ? h("div.scroll", h("table.said", h("thead", h("tr", h("th", "At"), h("th", "Script"), h("th", "Heard"), h("th.r", "Difference"))), h("tbody", heard.map((x, i) => h("tr", { key: i }, h("td", h("button.small", { type: "button", "aria-label": `Play from ${clip(x.t0 * 1000)}`, onclick: () => jump(x.t0) }, clip(x.t0 * 1000))), h("td", { lang: d.lang }, x.meant), h("td", { lang: d.lang }, x.heard), h("td.r", `${Math.round(x.distance * 100)} %`)))))) : h("ol.script", (d.script.read || []).map((t, i) => h("li", { lang: d.lang, key: i }, t.replaceAll(" / ", " ")))));
}

export default {
  read: (ctx) => read(`edition/${ctx.arg[0]}`),
  view(ctx) {
    const d = ctx.data;
    if (!d) return h("p.wait", { role: "status" }, "Reading the edition…");
    const now = store.now(), m = d.meta || {}, voice = d.voices?.find((v) => v.current), bad = d.voices?.filter((v) => v.current && v.problem);
    return [h("p.crumb", { key: "c" }, d.script?.kind === "clip" ? h("a", { href: "#/clips" }, "Clips") : [h("a", { href: "#/board" }, "Board"), "/", h("a", { href: `#/story/${d.story.id}` }, d.story.title)]),
      h("div.head", { key: "h" }, h("h1", { lang: d.lang }, m.title || d.script?.title || "Edition without a title"), h("p", `${lang(d.lang)} for ${LANGS[d.lang]?.[2]}, revision ${d.revision}. `, badge(EDITION, d.state), ` changed ${ago(d.updated_at, now)}`)),
      bad?.length ? h("p.because", { key: "v" }, icon("warn", 18), h("span", `The voice may not be used: ${bad[0].problem} `), button("edition.voice", { id: d.id, version: d.version }, { label: "Choose another voice", perm: "edition.write", cls: "small" })) : null,
      h("div.review", { key: "r" }, h("div.watch", player(d), h("div.files", Object.entries(FILES).filter(([k]) => d.files[k]).map(([k, [n, label]]) => h("a", { href: file(d, n, 1), key: k }, icon("download", 16), `${label}, ${bytes(d.files[k])}`)))),
        h("div", decision(d), findings(d))),
      words(d),
      h("section", { key: "meta" }, h("h2", "What the platform gets"), h("dl.facts", h("dt", "Title"), h("dd", { lang: d.lang }, m.title), h("dt", "Description"), h("dd.pre", { lang: d.lang }, m.description), h("dt", "Tags"), h("dd", { lang: d.lang }, (m.tags || []).join(", ")), h("dt", "Told to viewers"), h("dd", { lang: d.lang }, m.disclosures?.text), h("dt", "Marked as"), h("dd", m.disclosures?.ai_voice ? "Contains an AI voice" : "No synthetic media"), h("dt", "Voice"), h("dd", voice ? `${voice.title}. ${voice.conditions || ""}` : d.voice?.asset || ""), h("dt", "Sources named"), h("dd", (m.sources || []).map((x, i) => [i ? ", " : "", h("a", { href: safe(x.url), target: "_blank", rel: "noopener noreferrer" }, x.origin)])))),
      h("section", { key: "hist" }, h("h2", "Revisions and reviews"), h("ul.list", d.revisions.map((r) => h("li", { key: r.id }, h("div.grow", r.id === d.id ? h("strong", `Revision ${r.revision}, this one`) : h("a", { href: `#/edition/${r.id}` }, `Revision ${r.revision}`), h("div.sub", `${stamp(r.created_at)}${r.hold_reason ? `. ${r.hold_reason}` : ""}`)), badge(EDITION, r.state))), d.reviews.map((r) => h("li", { key: r.id }, h("div.grow", h("span", r.reviewer_kind === "machine" ? "Automatic checks" : r.reviewer || "A reviewer"), h("div.sub", `${stamp(r.at)}${r.current ? "" : ", for an earlier file"}${r.note ? `. ${r.note}` : ""}`), Object.keys(r.scores || {}).length ? h("div.sub", Object.entries(r.scores).map(([k, v]) => `${SCORES[k] || k} ${v}`).join(", ")) : null), h("span.badge", { class: r.verdict === "pass" ? "t-out" : "t-hold" }, icon(r.verdict === "pass" ? "check" : "warn", 16), r.verdict === "pass" ? "Passed" : r.verdict === "fail" ? "Sent back" : r.verdict)))), h("p.sub.digest", `File ${d.digest || "not made yet"}`), newest(d) && h("div.actions", button("edition.redo", { id: d.id, version: d.version }, { label: "Make it again", perm: "edition.write" }))),
    ];
  },
};
