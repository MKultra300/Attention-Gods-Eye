import { h, icon } from "../dom.js";
import { LEVEL, ago, badge, bytes, plural, stamp } from "../fmt.js";
import { button } from "../forms.js";
import { read } from "../net.js";
import { because, every, facts, head, slots, table, wait } from "../parts.js";
import { store } from "../store.js";

export const JOB = { "proof.run": "Try one group of tests", "discover.hour": "Look for rising topics", "edition.render": "Make a video", "op.dispatch": "Send a post", "backup.make": "Back up", "data.purge": "Delete data that is due", "story.refresh": "Check the stories again", "goes.day": "Fetch pictures of the Sun", "goes.backfill": "Fetch earlier pictures of the Sun", "op.reconcile": "Compare with the platform", "metrics.pull": "Read audience numbers", "forecast.score": "Compare forecasts with what happened", "alert.send": "Send you a message", "share.send": "Send a link to a network", "viral.hour": "Read what people watch", "clip.find": "Find the best moments", "feature.run": "Work of an added feature", "change.check": "Check a change", "update.rehearse": "Rehearse an update", "proof.run": "Run a check" };
const STATE = { queued: ["Waiting", "clock", "making"], leased: ["Running", "make", "making"], done: ["Done", "check", "out"], failed: ["Failed", "warn", "failed"], held: ["On hold", "hold", "hold"], cancelled: ["Cancelled", "cross", "off"] };
const INC = { open: ["Open", "warn", "failed"], recovering: ["Being tried again", "make", "making"], resolved: ["Solved", "check", "out"] };
const PART = { "worker-data": "Topics, stories and backups", "worker-media": "Videos", "worker-delivery": "Posts", "worker-all": "All work" };
const WAY = { desktop: ["This computer", "home"], phone: ["Your phone", "inbox"], web: ["A web address", "link"] };
const name = (k) => JOB[k] || k;

const told = (i, alerts) => i.alerts.filter((a) => a.told).map((a) => `${(WAY[alerts.find((x) => x.id === a.route)?.kind] || ["an address that was removed"])[0]}, ${stamp(a.sent_at)}`).join("; ") || "Nobody was told outside the app";

function incident(i, now, alerts) {
  return h("li.panel", { key: i.id }, h("div.row-top", h("h3.grow", i.title), badge(INC, i.state), badge(LEVEL, i.severity)),
    facts(["Cause", i.detail?.message || i.cause_key], ["Found", `${stamp(i.detected_at)}, ${ago(i.detected_at, now)}`], ["Affects", i.jobs.length ? plural(i.jobs.length, "job") : "No job waits for it"], ["Handled by", { system: "The app itself", operator: "An operator", owner: "The owner" }[i.owner] || i.owner], ["Next step", i.next_action?.label], ["Told", told(i, alerts)]),
    i.jobs.length ? h("details", { key: "j" }, h("summary", "All jobs of this incident"), table(null, [["Job", (j) => name(j.kind)], ["State", (j) => badge(STATE, j.state)], ["Tries", (j) => j.retries, true], ["Error", (j) => j.error || ""]], i.jobs)) : null,
    i.state !== "resolved" && h("div.actions", button("incident.retry", { id: i.id }, { label: "Try again now", perm: "incident.write", cls: "primary" }), button("incident.close", { id: i.id }, { label: "Close it", perm: "incident.write" })));
}

/** What became of every time a schedule was due. The parts add up to the whole. */
function count(a) {
  const say = [[a.on_time, "started on time"], [a.late, "started late"], [a.catch_up, "caught up after a pause"], [a.missed, "skipped, because one run after a pause was enough"]].filter(([n]) => n).map(([n, t]) => `${n} ${t}`);
  const rest = a.slots - a.on_time - a.late - a.catch_up - a.missed;
  if (rest > 0) say.push(`${rest} not started yet`);
  return `${plural(a.slots, "run")} due so far: ${say.join(", ")}.${a.gaps ? ` ${plural(a.gaps, "gap")} in the record.` : ""}${a.real < a.slots ? ` ${a.real ? `${a.slots - a.real} of them` : "All of them"} on a practice clock.` : ""}`;
}

/** The large files for listening and speaking, which the app fetches by itself after it was installed. */
const parts = (p) => !p ? "Complete" : p.why || (p.wanted.length ? `${Math.round(p.done * 100)} % of ${bytes(p.bytes)} have arrived` : `Not needed so far. They come by themselves when a video of yours needs them (${bytes(p.bytes)}).`);

function address(a, now) {
  const [what, ic] = WAY[a.kind] || [a.kind, "link"], l = a.last, may = store.can("settings.write");
  const how = !a.ready ? h("span.badge.t-failed", icon("warn", 16), "Enter it again") : l?.state === "failed" ? h("span.badge.t-failed", icon("warn", 16), "Does not arrive") : a.confirmed_at ? h("span.badge.t-out", icon("check", 16), "Works") : h("span.badge.t-hold", icon("clock", 16), l?.state === "sent" ? "Did it arrive?" : "Being tried");
  return h("li", { key: a.id, "data-role": "address" }, h("div.grow", h("strong", icon(ic, 18), " ", what), h("div.sub", a.shown && a.shown !== what ? `${a.shown}. ` : "", !a.ready ? "The address was not in the backup, because it is a secret." : l?.state === "sent" ? `Last message handed over ${ago(l.sent_at, now)}.` : l?.detail || "The first message is on its way.")), how,
    may && h("div.actions", a.ready && !a.confirmed_at && l?.state === "sent" && button("alert.arrived", { id: a.id }, { label: "It arrived", cls: "primary small" }), a.ready && button("alert.test", { id: a.id }, { label: "Send a test", cls: "small" }), button("alert.remove", { id: a.id }, { label: "Remove", cls: "small" })));
}

export default {
  read: () => read("health"),
  view(ctx) {
    const d = ctx.data, now = store.now();
    if (!d) return [head("Health"), wait()];
    const open = d.incidents.filter((i) => i.state !== "resolved"), old = d.incidents.filter((i) => i.state === "resolved"), busy = d.jobs.filter((j) => ["queued", "leased", "failed", "held"].includes(j.state)), may = store.can("settings.write");
    return [head("Health", "One cause is one incident, however many jobs it stops. Temporary faults are tried again by themselves, at most three times."),
      h("section", { key: "i" }, h("h2", open.length ? plural(open.length, "open incident") : "No open incident"), open.length ? h("ul.stack", open.map((i) => incident(i, now, d.alerts))) : h("p.sub", old.length ? `The last one was solved ${ago(old[0].updated_at, now)}.` : "Nothing went wrong so far."), old.length ? h("details", { key: "old" }, h("summary", `Solved (${old.length})`), h("ul.stack", old.map((i) => incident(i, now, d.alerts)))) : null),
      h("section", { key: "a", "data-role": "alerts" }, h("h2", "When the app is closed"), h("p.sub", "You are told at once when something needs you, again when nobody acts, and three times at most. Quiet matters come together at nine in the morning. A switched-off computer cannot tell anybody anything."),
        d.alerts.length ? h("ul.list", d.alerts.map((a) => address(a, now))) : because("Nobody is told yet. What needs you waits in the inbox until you open the app."),
        h("div.actions", button("alert.phone", {}, { label: "Tell my phone", cls: d.alerts.length ? "" : "primary", perm: "settings.write" }), !d.alerts.some((a) => a.kind === "desktop") && button("alert.desktop", {}, { label: "Tell me on this computer", perm: "settings.write" }), button("alert.web", {}, { label: "Tell a web address", perm: "settings.write" }))),
      h("section", { key: "w" }, h("h2", "Workers"), d.workers.length ? h("ul.list", d.workers.map((w) => h("li", { key: w.name }, h("div.grow", h("strong", PART[w.name] || w.name), h("div.sub", `Last sign of life ${ago(w.at, now)}`)), h("span.badge", { class: w.ok ? "t-out" : "t-failed" }, icon(w.ok ? "check" : "warn", 16), w.ok ? "Working" : "No answer")))) : because("No worker is running. Nothing is made or sent until one starts.")),
      h("section", { key: "s" }, h("h2", "Schedule"), h("ul.list", d.schedules.map((s) => h("li.sched", { key: s.id }, h("div.grow", h("strong", name(s.kind)), h("span.sub", ` ${every(s.every_ms)}`), slots([...s.last].reverse(), s.every_ms), s.account.slots ? h("p.sub", count(s.account)) : null), h("span.badge", { class: s.enabled ? "t-out" : "t-off" }, icon(s.enabled ? "check" : "pause", 16), s.enabled ? "On" : "Off"), button("schedule.toggle", { id: s.id, on: !s.enabled }, { label: s.enabled ? "Switch off" : "Switch on", perm: "workflow.activate", cls: "small" }))))),
      h("section", { key: "j" }, h("h2", `Work in the queue (${busy.length})`), busy.length ? table(null, [["Job", (j) => name(j.kind)], ["State", (j) => badge(STATE, j.state)], ["Since", (j) => ago(j.created_at, now)], ["Tries", (j) => j.retries, true], ["Reason", (j) => j.error || ""]], busy.slice(0, 60)) : h("p.sub", "The queue is empty.")),
      h("section", { key: "c" }, h("h2", "This computer"), facts(["Free disk space", bytes(d.disk_free)], ["Speech parts", parts(store.state.parts)], ["History of decisions", d.history || "Complete and unchanged"], ["Backup", d.backup.problem || `Last copy ${ago(d.backup.last, now)}${d.backup.same_disk ? ", on the same disk as the app" : ""}`]),
        h("div.actions", h("a.btn", { href: "#/recovery" }, "Backup and recovery"), may && button("app.restart", {}, { label: "Restart the app" }), may && button("app.quit", {}, { label: "Switch the app off" })))];
  },
};
