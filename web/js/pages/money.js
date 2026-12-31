// Costs: free, paid, or both. One switch, what each position costs with your own networks, what this month cost, and the books below.
import { h, icon } from "../dom.js";
import { cents, count, day, money, plural, span, stamp } from "../fmt.js";
import { barred, button, run, toast } from "../forms.js";
import { read } from "../net.js";
import { because, choose, facts, head, meter, out, table, wait } from "../parts.js";
import { section } from "../pen.js";
import { connect, names } from "../share.js";
import { store } from "../store.js";

const KIND = { revenue: "Income", actual: "Bill", late_bill: "Late bill", credit: "Money back", shared: "Shared cost", overhead: "Overhead", estimate: "Estimate" };
const HOLD = { reserved: "Put aside", held: "Held: not enough money", settled: "Paid", released: "Given back", refused: "Refused" };
const presses = (n) => plural(n, "press", "presses");

/** Who carries the posts in this position, and for how much. */
function way(k, p, d) {
  if (!p.passed) return "";
  if (p.way === "x") return `X at ${money(d.x_post)} for each post${p.passed > 1 ? ", the others on Buffer’s free plan" : ""}.`;
  return p.way === "buffer" ? `Buffer’s paid plan: ${plural(p.passed, "network")} at ${money(d.buffer_month)} each.` : `Buffer’s free plan carries ${p.passed > 1 ? "them" : "it"}${d.lines.some((l) => l.kind === "buffer") ? "" : ", once you have connected Buffer"}.`;
}

/** One position of the switch. */
function position(k, d, ctx) {
  const m = d.modes[k], p = d.plans[k], on = d.how === k, say = (l) => names(l.map((n) => d.names[n])), by = way(k, p, d);
  const small = p.small && ` Buffer’s free plan carries about ${d.buffer_day} clips a day.`;
  const row = (t, text, more) => h("div", { key: t }, h("dt", t), h("dd", text, more && h("span.sub", ` ${more}`)));
  const free = () => (barred("budget.write") ? toast(barred("budget.write"), { tone: "bad" }) : run("costs.choose", { to: "free" }).then(() => ctx.reload()).catch((e) => toast(e.message, { tone: "bad" })));
  return h("li", { key: k, "data-role": "mode", class: on ? "yes" : "" }, h("h2", m.name), h("p.price", h("strong", cents(p.month + p.ai)), " a month"),
    h("dl", p.alone.length > 0 && row("Goes by itself", `${say(p.alone)}.`, by), p.hand.length > 0 && row("You press the last button", `${say(p.hand)}.`, `${presses(p.presses)} a day.${small || ""}`), p.out.length > 0 && row("Left out", `${say(p.out)}.`, "No money opens a door there."),
      d.ai.id && (k === "free" ? row("First line", "The title of the clip.", `${d.ai.name} rests.`) : row("First line", `By ${d.ai.name}.`, `About ${cents(p.ai)} of that.`))),
    on ? h("p.now", icon("check", 18), "The app works like this now") : k === "free" ? h("button", { type: "button", "aria-disabled": barred("budget.write") ? "true" : null, title: barred("budget.write") || null, onclick: free }, "Choose Free")
      : button("costs.choose", { to: k }, { label: `Choose ${m.name}`, title: `Set the app to ${m.name}`, press: `Set to ${m.name}`, perm: "budget.write", done: () => ctx.reload() }));
}

/** What the comparison comes to, in one sentence. */
function tip(d) {
  const { free: f, both: b, best } = d.plans;
  if (best === "both") return `Both saves you ${presses(f.presses - b.presses)} a day for ${money(b.month)} a month.`;
  if (!d.nets.length) return "Choose networks on Home first. Then the comparison is about yours.";
  if (!f.passed) return "The networks you chose need no money, or no money opens a door there. Free does all that can be done.";
  return `With the networks you chose, paying saves you nothing: Buffer’s free plan carries up to ${d.buffer_free} of them. It starts to pay with one more.`;
}

function pace(d, ctx) {
  const to = (n) => { if (n >= 1 && n <= 50) { choose(ctx, { pace: n }); ctx.reload(); } };
  return h("div.pace", { key: "pace" }, h("span", "Reckoned with"), h("button.ghost", { type: "button", "aria-label": "One clip a day less", "aria-disabled": d.pace <= 1 ? "true" : null, onclick: () => to(d.pace - 1) }, icon("minus", 18)),
    h("strong", { "aria-live": "polite" }, String(d.pace)), h("button.ghost", { type: "button", "aria-label": "One clip a day more", "aria-disabled": d.pace >= 50 ? "true" : null, onclick: () => to(d.pace + 1) }, icon("plus", 18)),
    h("span", `${d.pace === 1 ? "clip" : "clips"} a day${d.measured ? ", as many as you shared lately" : ""}, on the networks you chose on `, h("a", { href: "#/home" }, "Home"), "."));
}

/** This month: what the app itself has spent, and what every connected network costs. */
function month(d) {
  const b = d.budget, costs = (l) => (l.asleep ? "Rests while the app is set to Free. Its key stays." : l.post ? `${money(l.post)} a post, about ${money(l.month)} a month like this.` : l.month ? `${money(l.month)} a month, billed by ${l.kind === "buffer" ? "Buffer" : "the service"}.` : "Costs nothing.");
  return h("section", { key: "month", "data-role": "month" }, h("h2", "This month"),
    b.limit > 0 ? [meter([["spent", b.spent], ["reserved", b.reserved]], b.limit, `${cents(b.spent)} spent and ${cents(b.reserved)} put aside of ${money(b.limit)}`),
      h("p", { key: "sum" }, `The app itself has spent ${cents(b.spent)}${b.reserved ? ` and put ${cents(b.reserved)} aside` : ""}. ${d.how === "free" ? "In Free it spends nothing more." : `${money(Math.max(0, b.available))} of ${money(b.limit)} are left until ${day(b.ends_at - 1)}.`}`)]
      : h("p", { key: "sum" }, d.how === "free" ? "Nothing spent. In Free the app cannot spend anything." : "Your limit is nothing, so the app itself spends nothing."),
    d.how !== "free" && h("p.sub", { key: "who" }, "The limit holds for posts through X’s own door and for first lines by an AI. Buffer and other services bill you themselves."),
    b.frozen_reason && because(`${b.frozen_reason} Look at the bill, then set the limit again.`),
    d.lines.length ? h("ul.list", { key: "lines" }, d.lines.map((l) => h("li", { key: l.id, "data-role": "cost" }, h("div.grow", h("strong", l.label), h("div.sub", costs(l)))))) : h("p.sub", { key: "none" }, "No network is connected yet. Connect Buffer once, and up to three networks go by themselves for nothing."),
    h("div.actions", { key: "do" }, d.kinds.length > 0 && store.can("account.write") && h("button", { type: "button", onclick: () => connect(d.kinds) }, "Connect a network"),
      d.how !== "free" && button("costs.choose", { to: d.how }, { label: "Change the limit", title: "The limit of a month", press: "Keep this limit", perm: "budget.write" })));
}

function books(d) {
  const s = d.statement, w = d.work, cash = (v) => (v == null ? "Unknown" : money(v, s.currency)), parts = [[s.bills, "in bills"], [s.late_bills, "in late bills"], [s.money_back, "came back"]].filter(([v]) => v);
  return h("details.books", { key: "books" }, h("summary", "Income, bills and your time"),
    h("div.actions", button("money.add", {}, { label: "Record income or a bill", perm: "money.write" })),
    h("section", { key: "s" }, h("h3", "Last 30 days"), h("div.pair", h("div", facts(["Income", cash(s.revenue)], ["Direct costs", parts.length > 1 ? `${cash(s.direct_cost)}: ${parts.map(([v, t]) => `${cash(v)} ${t}`).join(", ")}` : cash(s.direct_cost)], ["Shared costs", cash(s.shared_cost)], ["Left after costs", cash(s.contribution)], ["Overhead", cash(s.overhead)], ["Profit", h("strong", cash(s.profit))], s.estimated > 0 && ["Estimated, no bill yet", cash(s.estimated)]),
      s.note && h("p.sub", s.note), (s.arrived_late || s.income_late) ? h("p", `For earlier months, but only arrived now: ${[s.arrived_late && `${cash(s.arrived_late)} in costs`, s.income_late && `${cash(s.income_late)} in income`].filter(Boolean).join(" and ")}.`) : null,
      s.others.map((o) => h("p", { key: o.currency }, `In ${o.currency}, not added in here: ${money(o.direct_cost + o.shared_cost + o.overhead, o.currency)} in costs, ${o.revenue == null ? "no income known" : `${money(o.revenue, o.currency)} in income, ${money(o.profit, o.currency)} profit`}.`))),
    h("div", h("h4", "Your time"), facts(["Editions made", count(w.editions)], ["Interventions per 100 editions", w.per_100 == null ? "None was made yet" : `${w.per_100} (limit ${w.limits.interventions_per_100})`], ["Minutes a day", w.minutes_a_day == null ? "Nothing measured yet" : `${w.minutes_a_day} (limit ${w.limits.minutes_a_day})`], ["Age of decisions", w.decision_age_ms == null ? "None was needed yet" : `${span(w.decision_age_ms)} (limit ${w.limits.decision_age_hours} hours)`]), w.practice && h("p.sub", "This is a practice workspace. These numbers say nothing about real work.")))),
    h("section", { key: "e" }, h("h3", "Entries"), d.entries.length ? table(null, [["What", (r) => r.note || KIND[r.kind] || r.kind], ["Kind", (r) => KIND[r.kind] || r.kind], ["For the day", (r) => stamp(r.event_at)], ["Arrived", (r) => stamp(r.arrived_at)], ["Number", (r) => r.ref || ""], ["Amount", (r) => money(r.micro, r.currency), true]], d.entries) : h("p.sub", "No bill and no income is recorded.")),
    h("section", { key: "r" }, h("h3", "Money put aside"), d.reservations.length ? table(null, [["For", (r) => r.purpose], ["State", (r) => HOLD[r.state] || r.state], ["Changed", (r) => stamp(r.updated_at)], ["At most", (r) => money(r.max_micro), true], ["Actual", (r) => money(r.actual_micro), true]], d.reservations, (r) => r.op_key) : h("p.sub", "Nothing is put aside.")));
}

export default {
  read: async (ctx) => { const [c, m, w] = await Promise.all([read(`costs${ctx.query.pace ? `?pace=${ctx.query.pace}` : ""}`), read("money"), read("workload")]); return { ...m, ...c, work: w }; },
  view(ctx) {
    const d = ctx.data, top = head("Costs", "Finding clips and sharing them costs nothing. Pay only where it saves you work.");
    if (!d) return [top, wait()];
    return [top, h("ul.modes", { key: "modes", "aria-label": "How the app works" }, ["free", "paid", "both"].map((k) => position(k, d, ctx))), h("p.tip", { key: "tip" }, tip(d)), pace(d, ctx), h("div.pair", { key: "now" }, month(d), section(d)),
      h("details.books", { key: "stack" }, h("summary", "What each part of the app costs"), h("ul.list.stack", d.stack.map((r) => h("li", { key: r.what }, h("strong", r.what), h("p", h("span.sub", "Free "), r.free), h("p", h("span.sub", "Paid "), r.paid)))),
        h("p.sub", `Prices as of ${d.checked}. They can change, and the bill of the network is what counts.`), h("ul.dots", d.sources.map((s) => h("li", { key: s.link }, out(s.link, s.name), h("span.sub", ` ${s.says}`))))),
      books(d)];
  },
};
