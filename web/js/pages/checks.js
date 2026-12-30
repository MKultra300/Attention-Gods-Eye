import { $, h, icon } from "../dom.js";
import { ago, badge, day, plural, secs, stamp } from "../fmt.js";
import { button, dialog, toast } from "../forms.js";
import { read } from "../net.js";
import { choose, head, remedy, wait } from "../parts.js";
import { store } from "../store.js";

const CHECK = { pass: ["Passed", "check", "out"], fail: ["Failed", "warn", "failed"], blocked: ["Blocked", "lock", "hold"], untested: ["Not tested", "unknown", "off"] };
const GATE = { go: ["Go", "check", "approved"], hold: ["Hold", "hold", "hold"] };
const SHOW = [["", "All"], ["pass", "Passed"], ["fail", "Failed"], ["blocked", "Blocked"], ["untested", "Not tested"]];
const open = new Set(); // what stands open keeps its contents; the rest is drawn when somebody opens it
const about = (s) => (s < 90 ? `${s} seconds` : `${Math.round(s / 60)} minutes`);
const upper = (t) => t.charAt(0).toUpperCase() + t.slice(1);

/** A part that opens. Its contents are made only while it is open, so that 27 checks with a thousand sentences stay quick. */
const fold = (key, cls, summary, body) => h("details", { key, id: `c-${key}`, class: cls, open: open.has(key), ontoggle: (e) => { if (e.target.open === open.has(key)) return; if (e.target.open) open.add(key); else open.delete(key); store.tell("fold"); } }, h("summary", summary), open.has(key) && h("div.in", body()));

async function output(f) {
  try { const r = await read(`checks/output/${f.name}`); dialog("What the tests wrote", h("pre.log", { tabindex: "0" }, r.text), { wide: true }); } catch (e) { toast(e.message, { tone: "bad" }); }
}

/** One proof: what was tried, where, when, how long, and until when it counts. */
function fact(f, now) {
  const when = f.at ? [`${stamp(f.at)}`, f.where, f.tests && plural(f.tests, "test"), f.s && secs(f.s * 1000), f.tries > 1 && `${f.tries} tries`, f.until && `counts until ${day(f.until)}`].filter(Boolean).join(", ") : f.where || "";
  return h("li", { key: f.name + f.where, "data-role": "fact" }, h("div.row-top", badge(CHECK, f.result), h("span.sub", when)), f.say && h("p", f.say),
    f.tried?.length ? h("ul.tried", f.tried.map((t) => h("li", upper(t)))) : null,
    f.notes?.length ? h("ul.tried", f.notes.map((n) => h("li", `${n.managed} of ${n.tried} managed it, ${ago(n.at, now)}. Seen by ${n.who}.${n.text ? ` ${n.text}` : ""}`))) : null,
    f.log && h("button.small", { type: "button", onclick: () => output(f) }, "What the tests wrote"));
}

function part(c, p, d) {
  const ref = `${c.id}.${p.id}`, step = p.next;
  const go = !step ? null : step.do === "proof.run" ? null : step.do === "proof.note" ? button("proof.note", { ref }, { label: step.label, cls: "small", perm: "proof.run", ic: "edit", title: p.what }) : remedy(step);
  return h("li", { key: ref, "data-role": "part", "data-ref": ref }, h("div.row-top", h("strong.grow", p.what), badge(CHECK, p.result)),
    h("p.sub", p.built ? d.as[p.as] : "Not built yet", p.misses ? `. Failed ${p.misses === 1 ? "once" : `${p.misses} times`} before` : "", p.until && `. Counts until ${day(p.until)}`),
    p.result !== "pass" && p.say && h("p", p.say), go && h("div.actions", go),
    p.facts.length ? fold(`${ref}.f`, "proof", p.facts.some((f) => f.at) ? "Look at the proof" : "What would prove it", () => h("ul.facts2", p.facts.map((f) => fact(f, store.now())))) : null);
}

const check = (c, d) => fold(c.id, "check", [h("span.code", c.id), h("strong.grow", c.title), h("span.sub", `${c.done} of ${c.of} proven`), badge(CHECK, c.result)], () => [h("p", c.ask), h("ul.parts", c.parts.map((p) => part(c, p, d)))]);

function gate(g, d) {
  const name = Object.fromEntries(d.checks.map((c) => [c.id, c.title]));
  return h("li", { key: g.key, "data-role": "gate" }, h("div.grow", h("div.row-top", h("strong", g.title), h("span.sub", g.say)),
    g.go ? h("div", "Everything it needs is proven.") : [g.why && h("div", g.why), g.missing.length ? fold(`${g.key}.m`, "lack", `${g.of - g.missing.length} of ${g.of} proven`, () => [h("p.sub", "Still missing:"), h("ul.names", g.missing.map((x) => h("li", { key: x }, h("a", { href: `#/checks/${x}`, onclick: () => show(x) }, name[x]))))]) : null]), badge(GATE, g.go ? "go" : "hold"));
}

/** Each proof and each computer is sent once. Here every part gets its own back. */
function whole(d) {
  const facts = d.facts.map((f) => ({ ...f, where: d.places[f.where] }));
  for (const p of d.checks.flatMap((c) => c.parts)) p.facts = p.facts.map((i) => facts[i]);
  return d;
}

/** Open one check and bring it into view, also when the page stands there already. */
function show(id) {
  open.add(id);
  store.tell("fold");
  setTimeout(() => { const e = document.getElementById(`c-${id}`); if (e) { e.open = true; e.scrollIntoView({ block: "start" }); $("summary", e).focus({ preventScroll: true }); } }, 60);
}

function running(r) {
  return h("div.panel", { key: "run", "data-role": "running", role: "status" }, h("div.row-top", h("strong.grow", `${r.of - r.left} of ${r.of} groups are done`), button("proof.stop", {}, { label: "Stop", cls: "small", perm: "proof.run", ic: "pause" })),
    h("progress", { max: r.of, value: r.of - r.left, "aria-label": "Checks that have run" }), h("p.sub", r.tried.length ? `Now: ${r.tried[0]}. ` : "Waiting for its turn. ", "Clips go first."));
}

export default {
  read: async () => whole(await read("checks")),
  enter: (ctx) => { if (ctx.arg[0]) show(ctx.arg[0]); },
  view(ctx) {
    const d = ctx.data;
    if (!d) return [head("Checks"), wait()];
    const want = SHOW.some(([k]) => k && k === ctx.query.show) ? ctx.query.show : "", can = d.can, todo = can.open, list = d.checks.filter((c) => !want || c.result === want);
    const run = d.run ? null : button("proof.run", { which: todo ? "open" : "all" }, { label: todo ? "Run checks" : "Run them again", cls: "primary", perm: "proof.run", ic: "play" });
    return [head("Checks", "What is proven about this app, and what is not. Without proof a question stays open."),
      h("section", { key: "do" }, d.run ? running(d.run) : h("p", todo ? `${plural(todo, "group")} of tests can run on this computer, in about ${about(can.seconds_open)}.` : `Everything that can be tried on this computer has been tried.`, " They work in empty folders of their own: nothing is posted, spent or changed, and your clips go first."),
        h("div.actions", run, store.can("export") && h("a.btn", { href: `/api/w/${store.ws}/checks/proof.zip`, download: "" }, icon("download", 18), "Export proof"))),
      h("section", { key: "g" }, h("h2", "What you can rely on"), h("p.sub", "Go means proven. It is not a permission: what the app may do is decided by you alone."), h("ul.list", d.gates.map((g) => gate(g, d)))),
      h("section", { key: "c" }, h("h2", `${d.sum.pass} of ${d.checks.length} checks passed`),
        h("div.tabs", { role: "group", "aria-label": "Show" }, SHOW.map(([k, t]) => { const n = k ? d.sum[k] : d.checks.length; return h("button", { key: k || "all", type: "button", "aria-pressed": String(want === k), disabled: !n && want !== k, onclick: () => choose(ctx, { show: k }) }, `${t} ${n}`); })),
        [...new Set(list.map((c) => c.group))].map((g) => h("div.checkgroup", { key: g }, h("h3", g), list.filter((c) => c.group === g).map((c) => check(c, d))))),
      h("p.sub", { key: "v" }, `Version ${d.version}, program ${d.program}. The list was frozen on ${d.frozen_at}, revision ${d.revision}.`)];
  },
};

