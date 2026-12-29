// New versions of the app itself: which one runs, whom you trust, and the way of one update from the file to its use and back.
import { h, icon } from "./dom.js";
import { UPDATE, ago, badge, bytes, plural, stamp } from "./fmt.js";
import { button } from "./forms.js";
import { because, facts, table } from "./parts.js";
import { store } from "./store.js";

const DONE = ["undone", "cancelled", "returned", "refused"];
const GROUP = { texts: "Scripts in five languages", films: "Judging finished films", safety: "Money, Stop and permissions", ranking: "Finding what rises" };
const RISK = { low: "Low, says the publisher", normal: "Normal, says the publisher", high: "High, says the publisher" };
const SAID = {
  taken: (d) => `handed in version ${d.version}`, recognised: () => "had it checked, after its publisher came on the list", rehearsing: () => "started the rehearsal", rehearsed: (d) => (d.result === "rehearsed" ? `rehearsed it in ${Math.round(d.seconds)} seconds, and it passed` : `rehearsed it, and it did not pass: ${d.failed.join("; ")}`),
  signed: (d) => `signed it for ${stamp(d.at)}`, asked_for: (d) => (d.do === "back" ? "asked for the version before" : d.unattended ? "sent it to be installed, as you allowed in advance" : "sent it to be installed"), cancelled: (d) => (d.why ? `ended it. ${d.why}` : "called it off"), not_installed: (d) => `did not install it. ${d.why}`,
  installed: (d) => `installed version ${d.version}`, went_back: (d) => `went back to version ${d.version}`, came_back: (d) => `took it back. ${d.why}`, refused: (d) => `refused it. ${d.why}`,
};
const night = ([a, b]) => (a === 0 && b === 24 ? "at any time" : `between ${a}:00 and ${b}:00`);
const ms = (x) => (x < 1 ? "under 1 ms" : `${x.toFixed(0)} ms`);
const away = (ms) => `${(ms / 1000).toFixed(1)} seconds`;

/** The newest version: what the app knows about it, and the one thing to press. */
function newest(a) {
  const n = a.newer, v = a.version || store.session.version;
  if (n.way) return [h("h3", { key: "v" }, `Version ${n.way.version} is on its way`), h("p", { key: "say", role: "status" }, n.way.phase === "installing" ? "It is being put in place. The app is away for some seconds, and this page comes back by itself." : "It is being fetched. You can go on working.")];
  if (n.newer) return [h("h3", { key: "v" }, `Version ${n.newer} is ready`), n.failed && because(`It did not go in. ${n.failed}`), n.news.length > 0 && h("ul", { key: "news" }, n.news.map((x, i) => h("li", { key: i }, x))),
    h("div.actions", { key: "do" }, button("update.renew", {}, { label: "Update now", ic: "download", perm: "change.approve", cls: "primary" })), h("p.sub", { key: "have" }, `You use version ${v}. If the new one does not work, it comes back by itself.`)];
  const say = !n.can ? (a.supervised ? "This copy of the app cannot renew itself. Run the installation line again: it brings the newest version, and your work stays." : "") : n.why ? `The app could not look for a newer one. ${n.why}` : n.at ? `The newest one. The app looked ${ago(n.at, store.now())}.` : "Once a day the app looks for a newer one.";
  return [h("h3", { key: "v" }, `Version ${v}`), say && h("p.sub", { key: "say" }, say), n.can && h("div.actions", { key: "do" }, button("update.look", {}, { label: "Look now", cls: "small", perm: "change.propose" }))];
}

/** On the list of changes: the version in use and the newest one. What only a publisher or an expert needs stands behind one more press. */
export function app(d, ctx) {
  const a = d.app, now = store.now(), take = button("update.take", {}, { label: "Hand in an update", ic: "up", perm: "change.propose", cls: "small", done: (r) => { if (r?.change) ctx.go(`changes/${r.change}`); } });
  const row = (c) => h("li", { key: c.id }, h("div.grow", h("a", { href: `#/changes/${c.id}` }, h("strong", c.title)), h("div.sub", c.run_at ? `It goes in on ${stamp(c.run_at)}.` : `Last change ${ago(c.updated_at, now)}.`)), badge(UPDATE, c.state));
  const open = d.changes.filter((c) => !DONE.includes(c.state)), over = d.changes.filter((c) => DONE.includes(c.state));
  return h("section", { key: "app" }, h("h2", "This app"), h("div.panel", { key: "newest", "data-role": "newest" }, newest(a)),
    !a.supervised && because("The program that starts and watches the app is not running, so an update can be prepared but not installed. Start the app the usual way."),
    open.length ? h("ul.list", open.map(row)) : null, over.length ? h("details", { key: "over" }, h("summary", `Earlier updates (${over.length})`), h("ul.list", over.map(row))) : null,
    h("details", { key: "packages" }, h("summary", "Packages from a publisher"), h("p.sub", "Another way for an update: a file that somebody you trust has signed. It is rehearsed on a copy of your data before you say yes."),
      facts(["The version before", a.previous && `${a.previous} is kept on this computer`],
        ["Publishers you trust", a.publishers.length ? h("ul.plain", a.publishers.map((p) => h("li", { key: p.id }, `${p.name}, key ${p.public.slice(0, 8)}…, until ${stamp(p.until)}`))) : "Nobody yet. The first package asks you."],
        ["Small patches", a.standing ? `Go in on their own ${night(a.standing.hours)}, from ${a.standing.publishers.join(", ")}, until ${stamp(a.standing.until)}` : "Each one waits for you"]),
      h("div.actions", take, button("update.trust", {}, { label: "Trust a publisher", perm: "change.approve", cls: "small" }), a.publishers.length > 0 && button("update.standing", {}, { label: "Small patches on their own", perm: "change.approve", cls: "small" }),
        a.publishers.length > 0 && button("update.distrust", {}, { label: "Stop trusting a publisher", perm: "change.approve", cls: "small" }))));
}

/** Four steps. Each says what is true now and holds the button that fits. */
function way(v) {
  const p = v.plan, s = v.state, id = v.id, r = v.evidence.rehearsal, o = v.evidence.outcome, who = p.publisher.name || `“${p.publisher.id}”`, ran = ["active", "undone", "leaving"].includes(s);
  const step = (n, label, done, ...body) => h("li", { key: n, class: done ? "done" : "" }, h("div.grow", h("strong", label), body), done && h("span.badge.t-out", icon("check", 16), "Done"));
  const doing = (...b) => h("div.actions", b), good = r?.tests.filter((t) => t.result === "pass").length;
  return h("section.panel", { key: "way" }, h("h2", "From the file to its use"), h("ol.path",
    step(1, "The package is genuine", s !== "stranger", h("p.sub", s === "stranger" ? `It says that ${who} made it. You have not put them on your list, so nobody has checked it yet.` : `Signed by ${who}. Every file is the one they signed, and it is newer than the version you use.`),
      s === "stranger" && doing(button("update.trust", { id }, { label: "Trust this publisher", ic: "check", perm: "change.approve", cls: "primary" }))),
    step(2, "It is rehearsed on a copy of your data", !!r?.ok && s !== "rehearsing", s === "rehearsing" ? h("p.sub", { role: "status" }, badge(UPDATE, "rehearsing"), " One to three minutes. The app keeps working, and you can leave this page.")
      : h("p.sub", r ? `${plural(good, "check")} passed, ${r.tests.filter((t) => t.result === "fail").length} did not. ${r.cases.n ? `${r.cases.n} frozen cases done by both versions.` : ""}` : "It takes over a copy, starts, passes the safety tests of the version you use, does the same work, and gives the data back."),
      ["checked", "failed", "rehearsed"].includes(s) && doing(button("update.rehearse", { id }, { label: r ? "Rehearse it again" : "Rehearse it", ic: "make", perm: "change.propose", cls: s === "checked" ? "primary" : "" }))),
    step(3, "You sign, and it goes in", ran, s === "asked" ? h("p.sub", { role: "status" }, badge(UPDATE, "asked"), " The app is away for a moment. This page comes back by itself.") : s === "scheduled" ? h("p", `Signed. It goes in on ${stamp(p.run_at)}.`)
      : o && !ran ? because(o.text || "It did not go in.") : ran ? h("p.sub", o?.down_ms ? `The app was away for ${away(o.down_ms)}.` : "It went in.") : h("p.sub", `About ${plural(p.downtime_s, "second")} without the app. If it does not answer afterwards, version ${p.from} comes back by itself.`),
      s === "rehearsed" && doing(button("update.approve", { id }, { label: "Install this version", ic: "check", perm: "change.approve", cls: "primary" }))),
    step(4, "You can go back", s === "undone", h("p.sub", !r?.back ? "The rehearsal shows whether the version before can read the data afterwards." : r.back === "code" ? `Version ${p.from} reads the data as it will be then. Nothing done in between is lost.` : `Version ${p.from} can open only the copy from just before the update. What was done since would be missing, so this is asked separately, on the recovery page.`),
      s === "active" && v.running && doing(r?.back === "backup" ? h("a.btn", { href: "/recovery" }, "Open the recovery page") : button("update.back", { id }, { label: `Go back to version ${p.from}`, ic: "history", perm: "change.approve" })))));
}

function rehearsal(v) {
  const r = v.evidence.rehearsal, c = r?.cases;
  if (!r) return null;
  const mark = { pass: ["out", "check", "Passed"], fail: ["failed", "cross", "Failed"], note: ["review", "eye", "Look"] };
  return h("section", { key: "tests" }, h("h2", "What the rehearsal found"), h("p.sub", `${stamp(r.at)}, on a copy of your data as it was then. It took ${Math.round(r.seconds)} seconds.`),
    h("ul.list", r.tests.map((t) => h("li", { key: t.id }, h("span", { class: `badge t-${mark[t.result][0]}` }, icon(mark[t.result][1], 16), mark[t.result][2]), h("div.grow", h("strong", t.title), t.detail && h("div.sub", t.detail))))),
    c?.n ? h("details", { key: "cases" }, h("summary", `The ${c.n} frozen cases: the same work, done by both versions`), table("Time for the same work", [["Kind of work", (x) => GROUP[x.id] || x.id], [`Version ${v.plan.from}`, (x) => ms(x.a), 1], [`Version ${v.plan.to}`, (x) => ms(x.b), 1]], Object.entries(c.ms).map(([id, [a, b]]) => ({ id, a, b }))),
      h("p.sub", `${c.same} with exactly the same result, ${c.worded.length} with another wording, ${c.changed.length} with other facts, numbers or decisions. One case of the last kind stops an update, and so does work that takes more than ${c.limit} times as long.`)) : null);
}

export function one(v) {
  const p = v.plan, open = !DONE.includes(v.state) && !["active", "asked", "leaving"].includes(v.state), data = p.migrations.length;
  return [h("p.crumb", { key: "c" }, h("a", { href: "#/changes" }, "Changes"), "/", h("span", "This app")),
    h("div.head", { key: "h" }, h("h1", v.title), h("p", badge(UPDATE, v.state), ` ${v.created_by} handed it in ${ago(v.created_at, store.now())}.`), open && h("div.actions", button("update.cancel", { id: v.id }, { label: "Call it off", perm: "change.propose" }))),
    h("section", { key: "new" }, h("h2", "What is new"), h("p.pre", p.notes || "The publisher wrote nothing about it.")), way(v), rehearsal(v),
    h("section", { key: "facts" }, h("h2", "About the package"), facts(["In place of", `Version ${p.from}`], ["Made by", `${p.publisher.name || p.publisher.id}, ${stamp(p.built_at)}`], ["Risk", RISK[p.risk]], ["Without the app", `About ${plural(p.downtime_s, "second")}`],
      ["Your data", data ? `Its form changes in ${plural(data, "step")}. ${p.migrations.every((m) => m.undo === "code") ? `Version ${p.from} can still read it.` : `Version ${p.from} cannot read it afterwards.`}` : "Keeps its form"], ["It may touch more", p.permissions.join(", ") || "Nothing more than before"],
      ["Cost", "None"], ["Size", `${bytes(p.bytes)}, ${plural(p.files, "file")}`], ["Package", h("code.digest", v.package)], ["Built from", p.commit && h("code.digest", p.commit)])),
    h("section", { key: "log" }, h("h2", "History"), h("ul.timeline", [...v.events].reverse().map((e) => h("li", { key: e.seq }, h("span.when.sub", stamp(e.at)), h("div.grow", h("strong", e.actor), " ", SAID[e.kind]?.(e.detail) || e.kind)))))];
}
