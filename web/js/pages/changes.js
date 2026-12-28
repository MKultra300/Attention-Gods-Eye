import { h, icon } from "../dom.js";
import { CHANGE, FEATURE, ago, badge, bytes, count, plural, stamp } from "../fmt.js";
import { button } from "../forms.js";
import { box, shut, watch } from "../box.js";
import { read, ws } from "../net.js";
import { because, facts, head, wait } from "../parts.js";
import { store } from "../store.js";
import * as updates from "../updates.js";

const OPEN = ["planned", "building", "failed", "candidate", "rejected"], OVER = ["full", "undone", "cancelled"];
const GROUP = { examples: "What you asked for", hidden: "Checks the builder does not see", security: "Safety", permission: "Permissions", recovery: "Interruptions and recovery", accessibility: "Keyboard and screen reader", dependency: "What it needs", form: "Form", time: "Time", regression: "The app itself" };
const everyone = (p) => (p === "all" ? "everyone" : p.join(", "));
const SAID = {
  asked: () => "asked for it", plan: (d) => `changed the plan${d.state ? ". The result has to be checked again" : ""}`, hidden_checks: (d) => `added ${plural(d.count, "check")} the builder does not see, written by ${d.written_by}`, cancelled: () => "cancelled it",
  continued: () => "allowed more tries", handed_out: () => "made the folder for the builder", handed_in: (d) => `handed in a result, ${bytes(d.bytes)}`, not_checked: (d) => `could not check the result: ${d.why}`,
  returned: (d) => (d.result === "candidate" ? `handed in version ${d.version}, which passed its checks` : `handed in version ${d.version}, which did not pass: ${d.failed.join("; ")}`), trial: (d) => `started a private trial of version ${d.version}`,
  sent_back: (d) => `sent it back: ${d.why}`, approved: (d) => `approved version ${d.version} for ${everyone(d.people)}`, undone: (d) => (d.version === "none" ? "took it out of use" : `went back to version ${d.version}`),
};

const went = (v, kind) => v.events.some((e) => e.kind === kind);
const tally = (t, r) => t.filter((x) => x.result === r).length;

/** The way from a wish to a feature in use. Each step says what happens, and holds the buttons that fit now. */
function way(v) {
  const s = v.state, id = v.id, t = v.evidence.tests || [], open = OPEN.includes(s), good = ["candidate", "trial", "limited", "full"].includes(s), out = went(v, "handed_out") || t.length > 0;
  const step = (n, label, done, ...body) => h("li", { key: n, class: done ? "done" : "" }, h("div.grow", h("strong", label), body), done && h("span.badge.t-out", icon("check", 16), "Done"));
  const doing = (...b) => h("div.actions", b);
  return h("section.panel", { key: "way" }, h("h2", "From a wish to a feature in use"), h("ol.path",
    step(1, "You agree on the plan", s !== "planned", h("p.sub", "Fixed rules made it from your sentences, not a language model. Correct what is wrong."), open && doing(button("change.plan", { id }, { label: "Change the plan", ic: "edit", perm: "change.propose" }))),
    step(2, "A builder gets a folder", out, h("p.sub", "A person or a program works in it. It holds the request, invented sample data and a way to try the result. No key, no account and none of your records."),
      ["planned", "building", "failed", "rejected"].includes(s) && doing(button("change.work", { id }, { label: out ? "Make the folder again" : "Make the folder", ic: "make", perm: "change.propose", done: (r) => { if (r?.file) location.assign(r.file); } }), went(v, "handed_out") && h("a.btn", { href: ws(`change/${id}/work.zip`) }, icon("download", 18), "Download it"))),
    step(3, "The result is checked in a closed box", good, s === "checking" ? h("p.sub", { role: "status" }, badge(CHANGE, "checking"), " This takes up to four minutes. You can leave this page.")
      : t.length ? h("p.sub", `Version ${v.evidence.about?.version || ""}: ${plural(tally(t, "pass"), "check")} passed, ${tally(t, "fail")} did not, ${tally(t, "note")} for you to look at.`) : h("p.sub", "Nothing the builder made runs before it has passed."),
      s === "stopped" && because("Too many tries did not pass, so nobody goes on by themselves. Change the plan, allow more tries or cancel.", button("change.go_on", { id }, { label: "Allow more tries", perm: "change.propose", cls: "small" })),
      open && doing(button("change.return", { id }, { label: t.length ? "Hand in another result" : "Hand in the result", ic: "up", perm: "change.propose", cls: out && s !== "candidate" ? "primary" : "" }), button("change.hidden", { id }, { label: "Add checks the builder does not see", perm: "change.approve" }))),
    step(4, "You try it alone", ["trial", "limited", "full"].includes(s) && went(v, "trial"), h("p.sub", s === "trial" ? "It works on a copy of its data. Nobody else sees it." : "On a copy of its data. Nobody else sees it."),
      ["candidate", "trial"].includes(s) && doing(s === "candidate" && button("change.trial", { id }, { label: "Try it, only for me", ic: "eye", perm: "change.approve", cls: "primary" }), button("change.reject", { id }, { label: "Send it back", perm: "change.approve" }))),
    step(5, "You sign, and it opens", ["limited", "full"].includes(s), v.approval ? h("p.sub", `Signed for ${everyone(v.approval.people)} until ${stamp(v.approval.until)}. A changed file, permission or person ends the signature.`) : h("p.sub", "First for some people, then for everyone. Your passphrase signs exactly this package, these permissions and these people."),
      ["candidate", "trial", "limited"].includes(s) && doing(button("change.approve", { id }, { label: s === "limited" ? "Change who gets it" : "Approve and open it", ic: "check", perm: "change.approve", cls: s === "candidate" ? "" : "primary" })),
      ["limited", "full"].includes(s) && doing(button("change.undo", { id }, { label: "Undo this change", ic: "history", perm: "change.approve" })))));
}

function plan(v) {
  const p = v.plan, a = p.assignment, own = p.criteria.filter((c) => c.from !== "standard"), std = p.criteria.filter((c) => c.from === "standard");
  const points = (l) => h("ul.dots", l.map((c) => h("li", { key: c.id }, c.text, c.how === "you" && h("span.sub", " (you judge this yourself)"))));
  return h("section", { key: "plan" }, h("h2", "The plan"), h("div.pair", h("div", h("h3", "It is done when"), points(own), h("details", h("summary", `And what every feature has to do (${std.length})`), points(std))),
    facts(["You will see", p.examples.join("\n") && h("ul", p.examples.map((x) => h("li", x)))], ["It may", h("ul", p.permissions.map((x) => h("li", x.why)))], ["Risks", p.risks.join(" ")], ["Interruption", p.downtime_s ? `${p.downtime_s} s` : "None"], ["Cost", v.cost_cap_micro ? null : "None from this app. What a builder charges is between you and them."],
      ["Needs", p.depends.join(". ")], ["Built by", `${a.builder || "Not named yet"}. Back within ${plural(a.hours, "hour")}${a.until ? `, by ${stamp(a.until)}` : ""}, at most ${plural(a.max_tries, "failed try", "failed tries")}.`], ["Builder may change", a.may_change], ["You can stop", p.cancel], ["Undo", p.undo], ["Notes", p.notes])));
}

function tests(v) {
  const t = v.evidence.tests || [];
  if (!t.length) return null;
  const line = (x) => h("li", { key: x.id }, h("span", { class: `badge t-${{ pass: "out", fail: "failed", note: "review" }[x.result]}` }, icon({ pass: "check", fail: "cross", note: "eye" }[x.result], 16), { pass: "Passed", fail: "Failed", note: "Look at this" }[x.result]), h("div.grow", h("strong", x.title), x.detail && h("div.sub", x.detail)));
  const first = t.filter((x) => x.result !== "pass"), by = Object.entries(GROUP).map(([k, n]) => [n, t.filter((x) => x.group === k)]).filter(([, l]) => l.length);
  return h("section", { key: "tests" }, h("h2", "What the checks found"), first.length ? h("ul.list", first.map(line)) : h("p", `All ${t.length} checks passed.`),
    h("details", { key: "all" }, h("summary", `Every check (${t.length})`), by.map(([n, l]) => h("div", { key: n }, h("h3", n), h("ul.list", l.map(line))))),
    v.evidence.hidden_count ? h("p.sub", `${plural(v.evidence.hidden_count, "check")} of these ${v.evidence.hidden_count === 1 ? "was" : "were"} written by ${v.evidence.hidden_by || "somebody else"}. The builder never sees them.`) : null);
}

function compare(v, ctx) {
  const k = v.keys, seen = (store.state.features || []).find((f) => f.key === k?.after);
  if (!seen || !["trial", "limited"].includes(v.state) || store.history) return null;
  const one = (title, key, version) => h("div", { key }, h("h3", `${title}, version ${version}`), box({ key, version, title: v.evidence.about.title }, `${title}, version ${version}`));
  return h("section", { key: "try" }, h("h2", v.state === "trial" ? "Your private trial" : "In use now"), h("div.withfilm", h("div.pair.grow", k.before && one("As it is now", k.before, v.evidence.replaces), one(v.state === "trial" ? "New" : "For the people you chose", k.after, seen.version)), watch(ctx)));
}

function differences(v) {
  const d = v.differences || [];
  if (!d.length) return null;
  return h("section", { key: "diff" }, h("h2", "What really changed"), h("p.sub", v.evidence.replaces ? `Compared with version ${v.evidence.replaces}, line by line.` : "It is new, so every line is."), d.map((f) => h("details", { key: f.file }, h("summary", h("strong", f.file), ` ${{ new: "new", gone: "removed", changed: "changed" }[f.what]}, ${plural(f.added, "line")} added, ${count(f.removed)} removed`),
    h("div.diff", { tabindex: 0, role: "region", "aria-label": `Changes in ${f.file}` }, f.lines.map((l, i) => h("div", { key: i, class: l.startsWith("@@") ? "at" : l[0] === "+" ? "add" : l[0] === "-" ? "del" : "" }, l || " "))), f.cut && h("p.sub", "The rest is left out here. The package holds everything."))));
}

const history = (v) => h("section", { key: "log" }, h("h2", "History"), h("ul.timeline", [...v.events].reverse().map((e) => h("li", { key: e.seq }, h("span.when.sub", stamp(e.at)), h("div.grow", h("strong", e.actor), " ", SAID[e.kind]?.(e.detail) || e.kind.replaceAll("_", " "))))));

function one(ctx) {
  const v = ctx.data;
  if (!v) return wait();
  if (v.kind === "patch" || v.kind === "upgrade") return updates.one(v);
  const f = v.evidence.about, live = ["limited", "full"].includes(v.state) && (store.state.features || []).find((x) => x.key === v.keys?.after);
  return [h("p.crumb", { key: "c" }, h("a", { href: "#/changes" }, "Changes"), "/", h("span", "Feature")),
    h("div.head", { key: "h" }, h("h1", v.title), h("p", badge(CHANGE, v.state), ` ${v.created_by} asked for it ${ago(v.created_at, store.now())}.`), h("div.actions", live && h("a.btn.primary", { href: `#/feature/${live.key}` }, icon("added", 18), `Open ${f.title}`), [...OPEN, "stopped", "checking", "trial"].includes(v.state) && button("change.cancel", { id: v.id }, { label: "Cancel this change", perm: "change.propose" }))),
    h("section", { key: "ask" }, h("h2", "In your words"), h("p.pre", v.request)),
    compare(v, ctx), way(v), tests(v), plan(v), differences(v), history(v)];
}

function feature(f, now) {
  const trial = f.key.endsWith("~trial"), jobs = f.jobs.filter((j) => ["queued", "leased", "held"].includes(j.state));
  return h("li.panel", { key: f.key }, h("div.row-top", h("h3.grow", f.title), badge(FEATURE, f.state), h("span.sub", `Version ${f.version}, ${trial ? "since" : "installed"} ${ago(f.installed_at, now)}`)), f.help && h("p.sub", f.help), because(f.blocked), f.state === "disabled" && because(`Switched off${f.why ? `: ${f.why}` : "."}`),
    facts(["Who can use it", f.people === "all" ? "Everyone who may use features" : f.people.join(", ")], ["Work in the background", jobs.length ? `${plural(jobs.length, "job")} ${f.state === "disabled" ? "waiting until it is switched on" : "under way or waiting"}` : "None"], ["What it keeps", f.entries ? `${plural(f.entries, "entry", "entries")}, ${bytes(f.bytes)}` : "Nothing yet"]),
    h("div.actions", f.state !== "disabled" && f.state !== "removed" && (store.state.features || []).some((x) => x.key === f.key) && h("a.btn", { href: `#/feature/${f.key}` }, "Open"), f.change && h("a.btn", { href: `#/changes/${f.change}` }, trial ? "Finish the trial" : "Version and undo"),
      !trial && ["enabled", "limited"].includes(f.state) && button("feature.off", { key: f.key }, { label: "Switch it off", ic: "pause", perm: "change.propose" }), f.state === "disabled" && button("feature.on", { key: f.key }, { label: "Switch it on", ic: "play", perm: "change.approve" }),
      f.entries > 0 && h("a.btn", { href: ws(`feature/${encodeURIComponent(f.key)}/export`) }, icon("download", 18), "Save its entries"), !trial && f.state !== "removed" && button("feature.remove", { key: f.key }, { label: "Remove it", perm: "change.approve" })));
}

function list(ctx) {
  const d = ctx.data;
  if (!d) return [head("Changes"), wait()];
  const now = store.now(), ask = (label) => button("change.ask", {}, { label, ic: "plus", cls: "primary", perm: "change.propose", done: (r) => { if (r?.change) ctx.go(`changes/${r.change}`); } });
  const open = d.changes.filter((c) => !OVER.includes(c.state)), over = d.changes.filter((c) => OVER.includes(c.state)), used = d.features.filter((f) => f.state !== "removed"), gone = d.features.filter((f) => f.state === "removed");
  const row = (c) => h("li", { key: c.id }, h("div.grow", h("a", { href: `#/changes/${c.id}` }, h("strong", c.title)), h("div.sub", `${c.result ? `Version ${c.result}. ` : ""}Last change ${ago(c.updated_at, now)}.`)), badge(CHANGE, c.state));
  return [head("Changes", "Ask for something new in your own words. Nothing is installed before you have tried it and signed, and every change can be undone.", ask("Ask for a new feature")),
    !d.box.ok && because(`Added features are switched off on this computer, because the closed box around them does not close: ${d.box.why}`),
    h("section", { key: "open" }, h("h2", "Under way"), open.length ? h("ul.list", open.map(row)) : h("div.empty", h("p", "Nothing is under way."), h("p.sub", "An example of a request: “Show me which captions are read faster than 20 characters a second, and let me jump to them.”"))),
    updates.app(d.updates, ctx),
    h("section", { key: "rules" }, h("h2", "Rules of the workflow"), d.rules.draft && h("p", h("span.badge.t-review", icon("edit", 16), "Draft"), ` ${d.rules.draft.by} is changing the rules. Nothing of it is in force yet. `, h("a", { href: "#/workflows" }, "Look at the draft")),
      h("ul.list", d.rules.versions.map((v) => h("li", { key: v.version }, h("div.grow", h("a", { href: `#/workflows/${v.version}` }, h("strong", `Version ${v.version}`)), v.note && `: ${v.note}`, h("div.sub", `${v.by}, ${stamp(v.at)}.`)), v.state === "active" && h("span.badge.t-out", icon("check", 16), "In force")))), h("p.sub", h("a", { href: "#/workflows" }, "Change, try or undo the rules"))),
    h("section", { key: "used" }, h("h2", "Features added here"), used.length ? h("ul.stack", used.map((f) => feature(f, now))) : h("p.sub", "None yet.")),
    over.length || gone.length ? h("section", { key: "over" }, h("h2", "Finished"), h("ul.list", over.map(row), gone.map((f) => h("li", { key: f.key }, h("div.grow", h("strong", f.title), h("div.sub", `Removed ${ago(f.updated_at, now)}.${f.entries ? ` ${plural(f.entries, "entry", "entries")} kept.` : ""}`)), f.entries > 0 && h("a.btn.small", { href: ws(`feature/${encodeURIComponent(f.key)}/export`) }, "Save its entries"), badge(FEATURE, "removed"))))) : null,
    d.box.ok && h("section", { key: "box" }, h("h2", "The closed box"), h("p", "Code of a feature runs in a closed box on this computer. When the app starts it tries every way out of the box itself, and features stay off if one is open."), h("details", h("summary", `What was tried (${d.box.tried.length})`), h("ul.dots", d.box.tried.map((x) => h("li", { key: x }, x)))))];
}

export default {
  read: (ctx) => read(ctx.arg[0] ? `change/${ctx.arg[0]}` : "changes"),
  view: (ctx) => (ctx.arg[0] ? one(ctx) : list(ctx)),
  leave: shut,
};
