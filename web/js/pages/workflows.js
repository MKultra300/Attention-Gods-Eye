// The rules as a map of routes: stories on the left, languages in the middle, destinations on the right. Between them stand the checks
// that every film passes and nobody can take out. Whatever can be drawn can also be ticked in the panel beside it.
import { $, $$, h, icon } from "../dom.js";
import { ACCOUNT, ORDER, badge, money, plural, stamp } from "../fmt.js";
import { ROLE, button, dialog, field, toast, values } from "../forms.js";
import { call, read, ws } from "../net.js";
import { because, head, wait } from "../parts.js";
import { store } from "../store.js";

let pick = "", leave = new Set(), trial = null, refused = null, drag = null, dropped = 0; // what this person is looking at
let todo = [], line = Promise.resolve(), saves = 0; // changes on their way to the server, in order

// the drawing ------------------------------------------------------------------------------------------------------------
const has = (g, a, b) => g.edges.some(([x, y]) => x === a && y === b);
const link = (g, a, b, on) => { g.edges = g.edges.filter(([x, y]) => x !== a || y !== b); if (on) g.edges.push([a, b]); };
const at = (g, id) => g.steps.find((s) => s.id === id);
const all = (g, kind) => g.steps.filter((s) => s.kind === kind).map((s) => s.of);
const split = (id) => { const i = id.indexOf("."); return [id.slice(0, i), id.slice(i + 1)]; };
const PARTS = { story: ["story", "verify"], lang: ["lang", "check", "review"] };
const copy = (x) => JSON.parse(JSON.stringify(x));
const LEFT = { story: "verify", lang: "review", to: "to" }; // the last step before a route leaves; the check in between belongs to it

/** What the server confirmed, with the changes that are still on their way. */
function drawing(d) {
  const g = copy((d.one || d.draft || d.now).graph);
  if (!d.one) for (const f of todo) f(g);
  return g;
}

/** Every change goes to the server at once and is kept in the draft. The server has the last word, and says why when it refuses. */
function change(ctx, f, [a, b] = []) {
  todo.push(f); refused = null; ctx.redraw();
  line = line.then(async () => {
    const d = ctx.data, g = copy((d.draft || d.now).graph);
    f(g);
    try { ctx.data = await call("POST", ws("workflow"), { graph: g, expect: d.draft?.sha || "" }); trial = null; leave = new Set([...leave].filter((x) => ctx.data.draft?.differences.some((y) => y.id === x))); }
    catch (e) { refused = { text: e.message, a, b }; if (e.code === "stale") { todo = []; saves++; await ctx.reload(); } }
    saves++;
    todo = todo.filter((x) => x !== f);
    ctx.redraw();
  });
}

function drop(g, id) {
  const [k, o] = split(id), mine = PARTS[k].map((x) => `${x}.${o}`);
  g.steps = g.steps.filter((s) => !mine.includes(s.id));
  g.edges = g.edges.filter(([a, b]) => !mine.includes(a) && !mine.includes(b));
}
function bring(g, from, id) {
  const [k, o] = split(id), mine = PARTS[k].map((x) => `${x}.${o}`);
  g.steps.push(...copy(from.steps.filter((s) => mine.includes(s.id))));
  g.edges.push(...copy(from.edges.filter(([a, b]) => (mine.includes(a) || mine.includes(b)) && at(g, a) && at(g, b) && !has(g, a, b))));
}
const NEW = {
  story: (g, o, d) => { g.steps.push({ id: `story.${o}`, kind: "story", of: o, gap_h: d.usual_gap_h[o] || 24, texts: {} }, { id: `verify.${o}`, kind: "verify", of: o }); g.edges.push(["find", `story.${o}`], [`story.${o}`, `verify.${o}`]); },
  lang: (g, o, d) => {
    g.steps.push({ id: `lang.${o}`, kind: "language", of: o, voice: (d.voices[o].find((v) => !v.why) || d.voices[o][0] || { value: "voice:house" }).value }, { id: `check.${o}`, kind: "check", of: o }, { id: `review.${o}`, kind: "review", of: o, every: true });
    g.edges.push([`lang.${o}`, `check.${o}`], [`check.${o}`, `review.${o}`]);
  },
};

// words ----------------------------------------------------------------------------------------------------------------------------
const WHO = { nobody: ["Nobody: it is only watched", "eye"], person: ["A person, for every film", "user"], autopilot: ["Autopilot, within a signed authorization", "send"] };
const WHO_SHORT = { nobody: "Only watched", person: "A person approves", autopilot: "Autopilot approves" };
const SEE = { private: "Private: only you", unlisted: "Unlisted: anyone with the link", public: "Public: everyone" };
const REACH = { private: "Private only", unlisted: "At most unlisted", public: "May be public" };
const hours = (n) => (n >= 48 && n % 24 === 0 ? `${n / 24} days` : plural(n, "hour"));
const list = (x) => (x.length < 2 ? x.join("") : `${x.slice(0, -1).join(", ")} and ${x.at(-1)}`);
const when = (h) => (h[0] === "00:00" && h[1] === "24:00" ? "at any hour" : `between ${h[0]} and ${h[1]}`);
const GATES = {
  facts: ["Facts checked", "Every statement is checked against its source before a word is written. When sources contradict each other, the story waits until that is resolved."],
  film: ["Film checked", "The app inspects every finished film: numbers and names against the facts, captions, sound, length, rights and the notes that have to be shown. One critical finding stops it."],
  last: ["Last check", "At the moment of sending, the app looks once more at the exact file, the approval, your signed authorization, the limits, the rights and Stop. One no is enough."],
};
const byOrder = (x) => [...x].sort((a, b) => (ORDER.indexOf(a) + 99) % 99 - (ORDER.indexOf(b) + 99) % 99);
const label = (d, a) => d.dests.find((x) => x.id === a)?.label || "A removed destination";
const title = (d, id) => { const [k, o] = split(id); return k === "story" ? d.kinds[o] : k === "lang" ? d.langs[o] : k === "to" ? label(d, o) : id === "find" ? "For all stories" : GATES[o]?.[0] || ""; };

/** Why nothing can be changed at the moment, or nothing. */
const closed = (d) => (d.one ? "This is an earlier version. Use it as a draft to change it." : store.history ? "You are looking at the past. Go back to now first." : store.line === "offline" ? "The app does not answer, so nothing can be saved."
  : store.can("workflow.write") ? "" : `Your role is ${ROLE[store.me?.role] || "limited"}. Changing the workflow needs Operator or Owner.`);

// the page ----------------------------------------------------------------------------------------------------------------------------
function choose(ctx, id) {
  if (performance.now() - dropped < 120) return; // the end of a drag is not a click
  pick = pick === id ? "" : id;
  history.replaceState(null, "", `#/${["workflows", ...ctx.arg].join("/")}${pick ? `?step=${encodeURIComponent(pick)}` : ""}`);
  ctx.redraw();
  if (pick && innerWidth < 1100) setTimeout(() => $("#main .sidepanel")?.scrollIntoView({ block: "nearest" }), 80);
}

/** The routes: [from, to, first step, second step]. */
const routes = (g) => [...all(g, "story").flatMap((k) => all(g, "language").filter((l) => has(g, `verify.${k}`, `lang.${l}`)).map((l) => [`story.${k}`, `lang.${l}`, `${k}>${l}`])),
  ...all(g, "language").flatMap((l) => all(g, "destination").filter((a) => has(g, `review.${l}`, `approve.${a}`)).map((a) => [`lang.${l}`, `to.${a}`, `${l}>${a}`])),
  ...all(g, "destination").flatMap((a) => all(g, "destination").filter((b) => has(g, `to.${a}`, `to.${b}`)).map((b) => [`to.${a}`, `to.${b}`, `${a}>${b}`]))];

function map(ctx, d, g) {
  const old = d.one ? null : d.now.graph, no = closed(d), diff = (d.one ? d.changed || d.one.changed : d.draft?.differences) || [];
  const mine = routes(g), before = old ? routes(old) : [], isNew = (id) => (d.one ? diff.some((x) => x.to != null && x.from == null && `${x.id.split("/")[1]}>${x.id.split("/")[3]}` === id) : !before.some((r) => r[2] === id));
  const ghosts = (k) => (old ? all(old, k).filter((o) => !all(g, k).includes(o)) : []);
  const gone = before.filter((r) => !mine.some((m) => m[2] === r[2]));
  const touches = (r) => !pick || r[0] === pick || r[1] === pick || `way.${r[2]}` === pick;
  const changed = (id) => { const [k, o] = split(id); return diff.some((x) => { const p = x.id.split("/"); return p[0] === { story: "kind", lang: "lang", to: "dest" }[k] && p[1] === o && !["in", "to", "after"].includes(p[2]); }); };
  const near = new Set(pick ? [pick, ...mine.filter(touches).flatMap((r) => [r[0], r[1]])] : []);

  const step = (id, name, lines, leads, ghost) => {
    const fresh = old && !ghost && !at(old, id), tag = ghost ? ["Taken out", "gone"] : fresh ? ["New", "plus"] : changed(id) ? ["Changed", "edit"] : null;
    return h("li", { key: id }, h("button.node.step", {
      type: "button", "data-step": id, "aria-pressed": String(pick === id), class: `${ghost ? "ghost" : ""} ${pick && !near.has(id) ? "far" : ""} ${drag && drag.id !== id && can(drag.id, id) ? "can" : ""} ${drag?.over === id ? "over" : ""}`,
      onclick: () => choose(ctx, id),
    }, h("span.name", name), lines, tag && h("span.tag2", icon(tag[1], 14), tag[0]), h("span.leads2", leads), !no && !ghost && h("span.port", { "aria-hidden": "true", ...pull(ctx, id) })));
  };
  const add = (text, kind, options, what) => options.length > 0 && !no && h("button.small.addstep", { type: "button", onclick: () => more(ctx, text, what, kind, options) }, icon("plus", 16), text);
  const gate = (k, cls = "") => h("button.gate", { key: `g${k}`, type: "button", "aria-pressed": String(pick === `gate.${k}`), "data-step": `gate.${k}`, class: cls, onclick: () => choose(ctx, `gate.${k}`) }, h("span", icon("lock", 15), GATES[k][0]));
  const langs = byOrder(all(g, "language")), acc = d.dests.filter((x) => at(g, `to.${x.id}`)).map((x) => x.id).concat(all(g, "destination").filter((a) => !d.dests.some((x) => x.id === a)));
  const F = at(g, "find") && g.limits, serial = mine.some((r) => r[0].startsWith("to.")) || gone.some((r) => r[0].startsWith("to."));

  return h("div.routes", { key: "routes", role: "group", "aria-label": "The workflow as a drawing", class: `${serial ? "serial" : ""} ${drag ? "pulling" : ""}`, "aria-busy": todo.length ? "true" : null },
    h("svg:svg.ways", { key: "ways", "aria-hidden": "true" },
      gone.map((r) => h("svg:path.way.gone", { key: `x${r[2]}`, "data-gone": r[2], "data-a": r[0], "data-b": r[1] })),
      mine.map((r) => [h("svg:path.way", { key: `w${r[2]}`, "data-way": r[2], "data-a": r[0], "data-b": r[1], class: `${isNew(r[2]) ? "new" : ""} ${pick ? (touches(r) ? "lit" : "dim2") : ""}` }),
        h("svg:path.hit", { key: `h${r[2]}`, "data-a": r[0], "data-b": r[1], onclick: () => choose(ctx, `way.${r[2]}`) })]),
      refused?.a && at(g, refused.a) && at(g, refused.b) && h("svg:path.way.no", { key: "no", "data-a": refused.a, "data-b": refused.b }),
      drag && h("svg:path.way.pull", { key: "pull" })),
    refused?.a && h("div.refused", { key: "refused", role: "alert", "data-role": "refused" }, because(refused.text, h("button.ghost.small", { type: "button", "aria-label": "Close this message", onclick: () => { refused = null; ctx.redraw(); } }, icon("cross", 16)))),
    h("div.col", { key: "c1" }, h("h2", "Stories"),
      h("button.node.step.flat", { type: "button", "data-step": "find", "aria-pressed": String(pick === "find"), onclick: () => choose(ctx, "find") }, h("span", F && `At most ${F.stories_per_day} new a day, ${when(F.hours)}`)),
      h("ul", Object.keys(d.kinds).filter((k) => at(g, `story.${k}`)).map((k) => { const s = at(g, `story.${k}`), to = langs.filter((l) => has(g, `verify.${k}`, `lang.${l}`)); return step(`story.${k}`, d.kinds[k], h("span.sub", s.gap_h ? `${hours(s.gap_h)} apart` : "No pause between them"), to.length ? `Made in ${list(to.map((l) => d.langs[l]))}` : "Leads nowhere yet"); }),
        ghosts("story").map((k) => step(`story.${k}`, d.kinds[k], null, "Taken out in the draft", true))),
      add("Add a kind of story", "story", Object.entries(d.kinds).filter(([k]) => !at(g, `story.${k}`)).map(([value, label]) => ({ value, label })), "Which kind?")),
    h("div.between", { key: "b1" }, gate("facts")),
    h("div.col", { key: "c2" }, h("h2", "Languages"),
      h("ul", langs.map((l) => {
        const s = at(g, `lang.${l}`), r = at(g, `review.${l}`), v = d.voices[l]?.find((x) => x.value === s.voice), to = acc.filter((a) => has(g, `review.${l}`, `approve.${a}`));
        return step(`lang.${l}`, d.langs[l], [h("span.sub", `Voice: ${v?.label || "not found"}`), h("span.sub", r?.every === false ? "Not every film is watched" : "A reader watches every film")], to.length ? `Goes to ${list(to.map((a) => label(d, a)))}` : "Goes nowhere yet");
      }), ghosts("language").map((l) => step(`lang.${l}`, d.langs[l], null, "Taken out in the draft", true))),
      add("Add a language", "lang", byOrder(Object.keys(d.langs)).filter((l) => !at(g, `lang.${l}`)).map((l) => ({ value: l, label: d.langs[l] })), "Which language?")),
    h("div.between.two", { key: "b2" }, gate("film"), gate("last")),
    h("div.col", { key: "c3" }, h("h2", "Destinations"),
      h("ul", acc.map((a) => {
        const s = at(g, `to.${a}`), w = at(g, `approve.${a}`), x = d.dests.find((y) => y.id === a), first = acc.filter((b) => has(g, `to.${b}`, `to.${a}`));
        return step(`to.${a}`, label(d, a), [x && x.status !== "connected" && badge(ACCOUNT, x.status), h("span.sub", WHO_SHORT[w?.who]), h("span.sub", x?.adapter === "export" ? "Files for you to download" : `${REACH[s.visibility]}, at most ${s.daily} a day`)], first.length ? `After ${list(first.map((b) => label(d, b)))}` : "");
      })),
      !d.one && h("a.sub", { href: "#/destinations" }, "Add or connect a destination")));
}

const can = (a, b) => { const x = split(a)[0], y = split(b)[0]; return (x === "story" && y === "lang") || (x === "lang" && y === "to") || (x === "to" && y === "to"); };

/** Pull a route from the dot of a step. The server decides; the picture only shows where it could go. */
function pull(ctx, id) {
  const over = (e) => document.elementFromPoint(e.clientX, e.clientY)?.closest?.("[data-step]")?.dataset.step;
  return {
    onpointerdown: (e) => { if (e.button) return; e.preventDefault(); e.stopPropagation(); e.currentTarget.setPointerCapture?.(e.pointerId); drag = { id, x: e.clientX, y: e.clientY }; refused = null; ctx.redraw(); },
    onpointermove: (e) => { if (!drag) return; const o = over(e); Object.assign(drag, { x: e.clientX, y: e.clientY }); if (o !== drag.over) { drag.over = o; ctx.redraw(); } else lines(); },
    onpointerup: (e) => {
      if (!drag) return;
      const to = over(e), from = drag.id;
      drag = null; ctx.redraw();
      if (!to || to === from || to === "find" || to.startsWith("gate.")) return;
      dropped = performance.now();
      const [ka, a] = split(from), [kb, b] = split(to), x = `${LEFT[ka]}.${a}`, y = kb === "to" && ka !== "to" ? `approve.${b}` : to;
      if (has(drawing(ctx.data), x, y)) return void toast("These two are connected already.");
      change(ctx, (g) => link(g, x, y, true), [from, to]);
    },
    onpointercancel: () => { drag = null; ctx.redraw(); },
  };
}
const escape = (e) => { if (e.key === "Escape" && drag) { drag = null; dropped = performance.now(); here?.redraw(); } };
let here = null, eyes = null;

/** The routes follow the boxes, wherever those stand. */
function lines() {
  const box = $("#main .routes");
  if (!box) return;
  const o = box.getBoundingClientRect(), where = (id) => { const r = $(`[data-step="${CSS.escape(id)}"]`, box)?.getBoundingClientRect(); return r && { l: r.left - o.left, r: r.right - o.left, y: r.top - o.top + r.height / 2 }; };
  const bend = (x1, y1, x2, y2) => { const m = Math.max(24, (x2 - x1) / 2); return `M${x1} ${y1}C${x1 + m} ${y1} ${x2 - m} ${y2} ${x2} ${y2}`; };
  for (const p of $$("path[data-a]", box)) {
    const a = where(p.dataset.a), b = where(p.dataset.b), side = p.dataset.a.startsWith("to.") && p.dataset.b.startsWith("to.");
    if (!a || !b) p.removeAttribute("d");
    else p.setAttribute("d", side ? `M${a.r} ${a.y}C${a.r + 34} ${a.y} ${b.r + 34} ${b.y + (b.y > a.y ? -9 : 9)} ${b.r + 1} ${b.y + (b.y > a.y ? -9 : 9)}` : b.l > a.l ? bend(a.r, a.y, b.l, b.y) : `M${a.l} ${a.y}C${a.l - 40} ${a.y} ${b.r + 40} ${b.y} ${b.r} ${b.y}`);
  }
  const p = $("path.pull", box), a = drag && where(drag.id), say = $(".refused", box), t = refused?.b && $(`[data-step="${CSS.escape(refused.b)}"]`, box)?.getBoundingClientRect();
  if (say && t) { say.style.top = `${t.bottom - o.top + 8}px`; say.style.left = `${Math.max(0, Math.min(t.left - o.left, o.width - say.offsetWidth))}px`; }
  if (p && a) p.setAttribute("d", bend(a.r, a.y, drag.x - o.left, drag.y - o.top));
}

function more(ctx, name, what, kind, options) {
  const form = h("form.form", { onsubmit: (e) => { e.preventDefault(); const v = values(form).what; if (!v) return; d.close(); change(ctx, (g) => at(g, `${kind}.${v}`) || NEW[kind](g, v, ctx.data)); pick = ""; choose(ctx, `${kind}.${v}`); } },
    field({ name: "what", label: what, type: "choice", options, required: true, value: options[0].value }), h("div.actions", h("button.primary", { type: "submit" }, "Add it"), h("button", { type: "button", onclick: () => d.close() }, "Cancel")));
  const d = dialog(name, form);
  ($("input:checked, select", form) || form).focus();
}

// the panel: the same drawing in words and boxes to tick -------------------------------------------------------------------------------------
function panel(ctx, d, g) {
  const no = closed(d), id = pick || "find", [k, o] = split(id);
  const tick = (name, text, on, f, extra) => h("div.option", { key: name, class: no ? "is-off" : "" }, h("input", { type: "checkbox", id: `w-${name}`, name, checked: on, disabled: !!no, onchange: (e) => { const v = e.target.checked; change(ctx, (x) => f(x, v)); } }), h("label", { for: `w-${name}` }, text), extra);
  const radio = (name, text, opts, now, f) => h("fieldset.field", { key: name }, h("legend", text), h("div.options", opts.map(([v, t, why]) => h("div.option", { key: v, class: no || why ? "is-off" : "" }, h("input", { type: "radio", id: `w-${name}-${v}`, name, value: String(v), checked: String(now) === String(v), disabled: !!(no || why), onchange: () => change(ctx, (x) => f(x, v)) }),
    h("label", { for: `w-${name}-${v}` }, t, why && h("span.why", why))))));
  const number = (name, text, v, min, max, f, hint) => h("div.field", { key: name }, h("label", { for: `w-${name}` }, text), h("input", { type: "number", id: `w-${name}`, name, min, max, step: 1, inputmode: "numeric", value: v, disabled: !!no, onchange: (e) => { if (e.target.value !== "" && e.target.reportValidity()) { const n = Number(e.target.value); change(ctx, (x) => f(x, n)); } } }), hint && h("p.hint", hint));
  const clock = (name, text, v, set) => h("div.field", { key: name }, h("label", { for: `w-${name}` }, text), h("input", { type: "time", id: `w-${name}`, name, value: v, disabled: !!no, onchange: set }));
  const two = (name, a, b, f) => { const both = () => { const x = $(`[name="${name}-a"]`).value, y = $(`[name="${name}-b"]`).value; if (!!x === !!y && x !== y || (!x && !y)) change(ctx, (g2) => f(g2, x, y)); }; return h("div.pair2", { key: name }, clock(`${name}-a`, "From", a, both), clock(`${name}-b`, "Until", b, both)); };
  const group = (text, ...rows) => h("fieldset.field", { key: text }, h("legend", text), h("div.options", rows));
  const out = (id2, text) => !no && h("button.small", { key: "out", type: "button", onclick: () => { const x = pick; pick = ""; change(ctx, (y) => drop(y, x)); } }, icon("gone", 16), text);
  const body = [];
  const s = at(g, id), was = d.now.graph;

  if (k === "gate") body.push(h("p", GATES[o][1]), h("p.sub", "Nobody can take this check out, also not by drawing around it."));
  else if (k === "way") {
    const [a, b] = o.split(">"), kind = d.kinds[a], x = kind ? [`verify.${a}`, `lang.${b}`] : d.langs[a] ? [`review.${a}`, `approve.${b}`] : [`to.${a}`, `to.${b}`];
    body.push(h("p", kind ? `Stories about “${kind}” are made in ${d.langs[b]}.` : d.langs[a] ? `Films in ${d.langs[a]} go to “${label(d, b)}”.` : `“${label(d, b)}” gets a film only after it is out on “${label(d, a)}”.`),
      kind && button("workflow.text", { kind: a, lang: b }, { label: "Change the words", ic: "edit", perm: "workflow.write", done: () => ctx.reload() }),
      !no && h("button.small", { type: "button", onclick: () => { pick = ""; change(ctx, (y) => link(y, ...x, false)); } }, icon("gone", 16), "Take this route out"));
  } else if (!s && at(was, id)) body.push(h("p", "This is in force, but the draft takes it out."), !no && h("button", { type: "button", onclick: () => change(ctx, (x) => bring(x, was, id)) }, icon("history", 18), "Bring it back"));
  else if (k === "story" && s) {
    const texts = Object.keys(s.texts || {});
    body.push(group("Make them in", byOrder(all(g, "language")).map((l) => { const on = has(g, `verify.${o}`, `lang.${l}`); return tick(`to.${l}`, d.langs[l], on, (x, v) => { link(x, `verify.${o}`, `lang.${l}`, v); if (!v) delete at(x, id).texts[l]; }, on && !d.one && button("workflow.text", { kind: o, lang: l }, { label: texts.includes(l) ? "Your words" : "Words", cls: "link small", perm: "workflow.write", done: () => ctx.reload() })); })),
      number("gap", "Hours between two of these, at least", s.gap_h, 0, 8760, (x, v) => { at(x, id).gap_h = v; }, s.gap_h >= 48 && `That is ${hours(s.gap_h)}. The same kind too often tires an audience.`), out(id, "Take this kind out"));
  } else if (k === "lang" && s) {
    const n = d.readers[o] ?? 0, r = at(g, `review.${o}`);
    body.push(group("Stories", Object.keys(d.kinds).filter((x) => at(g, `story.${x}`)).map((x) => tick(`from.${x}`, d.kinds[x], has(g, `verify.${x}`, `lang.${o}`), (y, v) => { link(y, `verify.${x}`, `lang.${o}`, v); if (!v) delete at(y, `story.${x}`).texts[o]; }))),
      h("div.field", { key: "voice" }, h("label", { for: "w-voice" }, "Voice"), h("select", { id: "w-voice", name: "voice", value: s.voice, disabled: !!no, onchange: (e) => { const v = e.target.value; change(ctx, (x) => { at(x, id).voice = v; }); } }, (d.voices[o] || []).map((v) => h("option", { key: v.value, value: v.value, selected: v.value === s.voice, disabled: !!v.why }, v.why ? `${v.label} (${v.why})` : v.label))), h("p.hint", h("a", { href: "#/assets" }, "Voices and consents"))),
      radio("every", "Who watches the films?", [[true, "A reader watches every film"], [false, "Autopilot may send a film nobody watched", n >= d.need ? "" : `Possible after ${d.need} films in a row were passed by a person who reads ${d.langs[o]}. So far ${n}.`]], r?.every !== false, (x, v) => { at(x, `review.${o}`).every = v; }),
      group("Goes to", d.dests.filter((x) => at(g, `to.${x.id}`)).map((x) => tick(`to.${x.id}`, x.label, has(g, `review.${o}`, `approve.${x.id}`), (y, v) => link(y, `review.${o}`, `approve.${x.id}`, v)))), out(id, "Take this language out"));
  } else if (k === "to" && s) {
    const x = d.dests.find((y) => y.id === o), pack = x?.adapter === "export", set = (f) => (y, v) => { at(y, id)[f] = v; };
    body.push(x && h("p.sub", { key: "s" }, badge(ACCOUNT, x.status), " ", h("a", { href: "#/destinations" }, "Connection and authorization")),
      radio("who", "Who approves?", Object.entries(WHO).filter(([w]) => !(pack && w === "autopilot")).map(([w, [t]]) => [w, t]), at(g, `approve.${o}`)?.who, (y, v) => { at(y, `approve.${o}`).who = v; }),
      group("Languages", byOrder(all(g, "language")).map((l) => tick(`from.${l}`, d.langs[l], has(g, `review.${l}`, `approve.${o}`), (y, v) => link(y, `review.${l}`, `approve.${o}`, v)))),
      !pack && radio("visibility", "Who may see it, at most?", ["private", "unlisted", "public"].filter((v) => !x || x.visibility.includes(v)).map((v) => [v, SEE[v]]), s.visibility, set("visibility")),
      !pack && number("daily", "Posts a day, at most", s.daily, 0, 50, set("daily")), !pack && number("spacing", "Hours between two posts, at least", s.spacing_h, 0, 168, set("spacing_h")),
      !pack && group("Usual posting times", s.times.map((t, i) => h("div.timerow", { key: i }, h("input", { type: "time", name: `time-${i}`, "aria-label": `Posting time ${i + 1}`, value: t, disabled: !!no, onchange: (e) => { const v = e.target.value; if (v) change(ctx, (y) => { at(y, id).times = [...new Set(at(y, id).times.map((z) => (z === t ? v : z)))].sort(); }); } }), !no && h("button.ghost.small", { type: "button", "aria-label": `Remove ${t}`, onclick: () => change(ctx, (y) => { at(y, id).times = at(y, id).times.filter((z) => z !== t); }) }, icon("cross", 16)))),
        !s.times.length && h("p.sub", { key: "none" }, "None: a post goes out as soon as everything allows it."), !no && s.times.length < 12 && h("button.small", { key: "more", type: "button", onclick: () => change(ctx, (y) => { const z = at(y, id).times; at(y, id).times = [...new Set([...z, ["18:00", "12:00", "20:00", "08:00", "21:00", "07:00"].find((q) => !z.includes(q)) || "16:00"])].sort(); }) }, icon("plus", 16), "Add a time")),
      !pack && h("fieldset.field", { key: "quiet" }, h("legend", "Quiet hours"), two("quiet", s.quiet[0]?.[0] || "", s.quiet[0]?.[1] || "", (y, a, b) => { at(y, id).quiet = a ? [[a, b], ...at(y, id).quiet.slice(1)] : at(y, id).quiet.slice(1); }), h("p.hint", `Nothing is posted then. The times are those of ${x?.tz || "the destination"}.`)),
      !pack && d.dests.some((y) => y.id !== o && y.adapter !== "export") && group("Only after it is out on", d.dests.filter((y) => y.id !== o && y.adapter !== "export" && at(g, `to.${y.id}`)).map((y) => tick(`after.${y.id}`, y.label, has(g, `to.${y.id}`, id), (z, v) => link(z, `to.${y.id}`, id, v)))));
  } else {
    const [a, b] = g.limits.hours, any = a === "00:00" && b === "24:00";
    body.push(number("stories", "New stories a day, at most", g.limits.stories_per_day, 0, 20, (x, v) => { x.limits.stories_per_day = v; }, "Fewer is always fine. A correction does not count."),
      group("When films are made", tick("anytime", "At any hour", any, (x, v) => { x.limits.hours = v ? ["00:00", "24:00"] : ["06:00", "22:00"]; })),
      !any && two("hours", a, b === "24:00" ? "00:00" : b, (x, p, q) => { if (p) x.limits.hours = [p, q === "00:00" ? "24:00" : q]; }));
  }
  const bad = !d.one && d.draft?.problems.filter((p) => p.at.some((x) => x === id || (PARTS[k] || (k === "to" ? ["to", "approve"] : [])).some((y) => x === `${y}.${o}`)));
  return h("aside.sidepanel", { key: "panel", "aria-label": `Settings: ${title(d, id) || "For all stories"}` }, h("h2", k === "way" ? "Route" : title(d, id) || "For all stories"),
    !pick && h("p.sub", "Select a step to change it. Pull a line from a dot to connect two steps."), pick && h("button.ghost.close", { type: "button", "aria-label": "Close these settings", onclick: () => choose(ctx, pick) }, icon("cross", 18)),
    refused && !refused.a && h("div", { key: "refused", role: "alert", "data-role": "refused" }, because(refused.text)), no && because(no), bad?.length ? h("ul", bad.map((p) => h("li", { key: p.text }, because(p.text)))) : null, body);
}

// the draft: what it changes, what follows from that, and the decision ----------------------------------------------------------------------------------
function change1(x, extra) { return h("li", { key: x.id }, extra, h("div.grow", x.text), x.wider && h("span.badge.t-review", { title: "More can go out because of this." }, icon("warn", 16), "Allows more")); }

function draft(ctx, d) {
  const v = d.draft, n = v.differences.length, take = v.differences.filter((x) => !leave.has(x.id)), part = take.length < n, e = v.effects, no = closed(d);
  const few = (x, one, many) => x.length > 0 && h("li", h("strong", plural(x.length, one, many)), h("span.sub", ` ${x.slice(0, 4).map((y) => (y.label ? `${y.title}, ${d.langs[y.lang]}, to “${y.label}”` : `${y.title}, ${d.langs[y.lang]}`)).join("; ")}${x.length > 4 ? ` and ${x.length - 4} more` : ""}`));
  const j = e?.jobs, still = j && !["wait", "back", "posts_wait", "posts_back", "start"].some((k) => j[k].length), [f0, f1] = e?.spend.editions_a_day || [0, 0], [p0, p1] = e?.spend.paid_micro || [0, 0];
  const say = (a) => (a.who === "nobody" ? "Nothing goes there" : `${WHO_SHORT[a.who]}. ${REACH[a.visibility]}, at most ${a.daily} a day. ${a.langs.length ? list(a.langs.map((l) => d.langs[l])) : "No language"}`);
  return h("section.panel", { key: "draft", "data-role": "draft" }, h("h2", n ? `Draft: ${plural(n, "change")}, not in force` : "Draft, not finished"), h("p.sub", `Last changed by ${v.by}, ${stamp(v.at)}. What is in force keeps working until the owner decides.`),
    v.stale && because("Something else came into force since this draft was started.", button("workflow.renew", { expect: v.sha }, { label: "Bring it up to date", cls: "small", perm: "workflow.write", done: () => ctx.reload() })),
    v.problems.length ? h("ul.stack", { "data-role": "problems" }, v.problems.map((p) => h("li", { key: p.text }, because(p.text, p.at.some((x) => at(v.graph, x)) && h("button.small", { type: "button", onclick: () => { const [k, o] = split(p.at[0]); pick = ""; choose(ctx, k === "verify" ? `story.${o}` : ["check", "review"].includes(k) ? `lang.${o}` : k === "approve" ? `to.${o}` : p.at[0]); } }, "Show it"))))) : null,
    n ? h("ul.list", { "data-role": "changes" }, v.differences.map((x) => change1(x, n > 1 && h("input", { type: "checkbox", "aria-label": `Include: ${x.text}`, checked: !leave.has(x.id), onchange: (ev) => { ev.target.checked ? leave.delete(x.id) : leave.add(x.id); ctx.redraw(); } })))) : null,
    part && h("p.sub", { key: "part" }, "Changes without a tick stay in the draft. The effects below are those of the whole draft."),
    e && h("div.effects", { key: "effects" },
      h("div", h("h3", "Films and posts"), still ? h("p", "Nothing that waits is affected.") : h("ul", few(j.start, "film starts at once:", "films start at once:"), few(j.back, "film comes back:", "films come back:"), few(j.wait, "waiting film is put aside:", "waiting films are put aside:"), few(j.posts_back, "post is planned again:", "posts are planned again:"), few(j.posts_wait, "planned post is held:", "planned posts are held:"))),
      h("div", h("h3", "Cost"), h("p", f0 === f1 ? `At most ${plural(f1, "film")} a day, as before.` : `At most ${f0} → ${plural(f1, "film")} a day.`), h("p.sub", [e.spend.minutes_each ? `A film takes about ${e.spend.minutes_each} minutes of this computer.` : "How long a film takes is not measured here yet.", p0 || p1 ? ` Paid services: ${money(p0)} → ${money(p1)} a day.` : " No paid service is used."])),
      h("div", h("h3", "Permission"), e.authority.missing.length ? h("ul", e.authority.missing.slice(0, 4).map((m) => h("li", { key: m.account + m.lang + m.action }, h("strong", `${m.label}, ${d.langs[m.lang]}: `), m.text)), h("li", h("a", { href: "#/destinations" }, "Sign an authorization"))) : h("p", "Nothing is missing."), h("p.sub", e.authority.needs)),
      e.accounts.length > 0 && h("div.wide2", h("h3", "Destinations before and after"), h("div.scroll", h("table", h("thead", h("tr", h("th", { scope: "col" }, "Destination"), h("th", { scope: "col" }, "In force"), h("th", { scope: "col" }, "Draft"))), h("tbody", e.accounts.map((a) => h("tr", { key: a.id }, h("th", { scope: "row" }, a.label), h("td", say(a.before)), h("td", say(a.after))))))))),
    h("div.actions", { key: "do" },
      n > 0 && button("workflow.activate", { expect: v.sha, ...(part ? { only: take.map((x) => x.id) } : {}) }, { label: `Put ${plural(take.length, "change")} in force`, cls: "primary", perm: "workflow.activate", why: v.problems[0] ? `Not yet: ${v.problems[0].text}` : v.stale ? "Bring the draft up to date first." : take.length ? "" : "Tick at least one change.", done: (r) => { toast(r.said); leave = new Set(); trial = null; ctx.reload(); } }),
      h("button", { type: "button", onclick: () => look(ctx) }, icon("history", 18), "Try both on the last 7 days"),
      !no && button("workflow.discard", { expect: v.sha }, { label: "Throw the draft away", ic: "gone", perm: "workflow.write", done: (r) => { toast(r.said); trial = null; ctx.reload(); } })),
    trial && replay(d));
}

async function look(ctx) {
  try { trial = await read("replay?days=7"); ctx.redraw(); setTimeout(() => $('#main [data-role="replay"]')?.scrollIntoView({ block: "nearest" }), 60); } catch (e) { toast(e.message, { tone: "bad" }); }
}

function replay(d) {
  const a = trial.now.made, b = trial.draft?.made, ids = [...new Set([...a, ...(b || [])].map((x) => x.story))], films = (m) => m.reduce((n, x) => n + x.langs.length, 0);
  const cell = (m) => { const x = ids && m; return x?.length ? x.map((y) => h("div", { key: y.at }, list(byOrder(y.langs).map((l) => d.langs[l])), h("span.sub", `, ${stamp(y.at)}`))) : h("span.sub", "Not made"); };
  const sum = (m) => `${plural(new Set(m.map((x) => x.story)).size, "story", "stories")}, ${plural(films(m), "film")}`;
  return h("div", { key: "replay", "data-role": "replay" }, h("h3", "The last 7 days again"), h("p.sub", `${stamp(trial.now.from)} to ${stamp(trial.now.to)}, ${plural(trial.now.stories, "story", "stories")} that could be told. This only looks at what is stored. Nothing is made or sent.`),
    ids.length ? h("div.scroll", h("table", h("thead", h("tr", h("th", { scope: "col" }, "Story"), h("th", { scope: "col" }, `In force: ${sum(a)}`), b && h("th", { scope: "col" }, `Draft: ${sum(b)}`))),
      h("tbody", ids.map((i) => { const x = [...a, ...(b || [])].find((y) => y.story === i); return h("tr", { key: i }, h("th", { scope: "row" }, x.title), h("td", cell(a.filter((y) => y.story === i))), b && h("td", cell(b.filter((y) => y.story === i)))); })))) : h("p", "No story of these days would have been made under either."),
    !b && h("p.sub", "The draft is not finished, so only the rules in force could be tried."));
}

function versions(d) {
  const row = (v) => h("li", { key: v.version }, h("div.grow", h("a", { href: `#/workflows/${v.version}` }, `Version ${v.version}`), v.note && `: ${v.note}`, h("div.sub", `${v.by}, ${stamp(v.at)}`)), v.state === "active" && h("span.badge.t-out", icon("check", 16), "In force"));
  return h("section", { key: "versions", "data-role": "versions" }, h("h2", "Versions"), h("p.sub", "Every change of the rules is kept, also one made on another page."), h("ul.list", d.versions.slice(0, 6).map(row)), d.versions.length > 6 && h("details", h("summary", `Earlier versions (${d.versions.length - 6})`), h("ul.list", d.versions.slice(6).map(row))));
}

function version(ctx, d) {
  const o = d.one, g = drawing(d), show = (x, none) => (x.length ? h("ul.list", x.map((y) => change1(y))) : h("p.sub", none));
  return [h("a.crumb", { key: "back", href: "#/workflows" }, icon("left", 16), "Workflow"), head(`Version ${o.version}`, `${o.note ? `${o.note}. ` : ""}By ${o.by}, ${stamp(o.at)}.`, button("workflow.take", { version: o.version }, { label: "Use this version as a draft", ic: "edit", perm: "workflow.write", why: d.draft ? "There is a draft already. Put it in force or throw it away first." : o.since.length ? "" : "This version is in force.", done: (r) => { toast(r.said); ctx.go("workflows"); } })),
    h("div.work.rules", { key: "work" }, h("section.flow", { key: "flow" }, map(ctx, d, g)), panel(ctx, d, g),
      h("div.rest", { key: "rest" }, h("section", h("h2", "What this version changed"), show(o.changed, o.version > 1 ? "Nothing in the rules." : "It is the first one.")), h("section", h("h2", "What has changed since"), show(o.since, "Nothing. This is in force."))))];
}

export default {
  async read(ctx) {
    const n = saves, v = await read("workflow"), one = ctx.arg[0] ? await read(`workflow/${encodeURIComponent(ctx.arg[0])}`) : null;
    return n === saves && !todo.length ? { ...v, one } : ctx.data || { ...v, one }; // an answer from before the last change must not cover it
  },
  enter(ctx) {
    pick = ctx.query.step || ""; leave = new Set(); trial = null; refused = null; drag = null; todo = []; here = ctx;
    document.addEventListener("keydown", escape);
    eyes = new ResizeObserver(() => lines()); eyes.observe($("#main"));
  },
  leave() { document.removeEventListener("keydown", escape); eyes?.disconnect(); eyes = here = null; drag = null; },
  drawn() { lines(); },
  view(ctx) {
    const d = ctx.data;
    if (!d) return [head("Workflow"), wait()];
    if (d.one) return version(ctx, d);
    const g = drawing(d), n = d.now;
    return [head("Workflow", "What is made, in which language, who looks at it and where it goes.",
      button("workflow.undo", {}, { label: "Undo the last change", ic: "history", perm: "workflow.activate", why: d.versions.length < 2 ? "There is no earlier version." : d.draft ? "There is a draft. Put it in force or throw it away first." : "", done: (r) => { toast(r.said); ctx.reload(); } })),
    h("p.sub.state", { key: "state" }, h("span.badge.t-out", icon("check", 16), "In force"), h("span", `Version ${n.version}${n.note ? ` (${n.note})` : ""}, by ${n.by}, ${stamp(n.at)}.`), d.draft && h("button.link", { type: "button", onclick: () => $('#main [data-role="draft"]').scrollIntoView() }, `The drawing shows a draft with ${plural(d.draft.differences.length, "change")}.`)),
    h("div.work.rules", { key: "work" }, h("section.flow", { key: "flow" }, map(ctx, d, g)), panel(ctx, d, g), h("div.rest", { key: "rest" }, d.draft && draft(ctx, d), versions(d)))];
  },
};
