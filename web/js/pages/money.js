import { h } from "../dom.js";
import { count, money, span, stamp } from "../fmt.js";
import { button } from "../forms.js";
import { read } from "../net.js";
import { because, facts, head, meter, table, wait } from "../parts.js";

const KIND = { revenue: "Income", actual: "Bill", late_bill: "Late bill", credit: "Money back", shared: "Shared cost", overhead: "Overhead", estimate: "Estimate" };
const HOLD = { reserved: "Reserved", held: "Held: not enough money", settled: "Paid", released: "Given back", refused: "Refused" };

export default {
  read: async () => { const [m, w] = await Promise.all([read("money"), read("workload")]); return { ...m, work: w }; },
  view(ctx) {
    const d = ctx.data;
    if (!d) return [head("Money"), wait()];
    const s = d.statement, w = d.work, cash = (v) => (v == null ? "Unknown" : money(v, s.currency)), parts = [[s.bills, "in bills"], [s.late_bills, "in late bills"], [s.money_back, "came back"]].filter(([v]) => v);
    return [head("Money", "The highest possible cost of a job is reserved before the job starts. What cannot be paid for is held, never started.", button("money.add", {}, { label: "Record income or a bill", perm: "money.write" })),
      h("section", { key: "b" }, h("h2", "Limits"), h("ul.list", d.budgets.map((b) => h("li.budget", { key: b.id }, h("div.grow", h("div.row-top", h("strong.grow", b.name), h("span.sub", `until ${stamp(b.ends_at)}`)), meter([["spent", b.spent], ["reserved", b.reserved]], b.limit, `${money(b.spent)} spent and ${money(b.reserved)} reserved of ${money(b.limit)}`), h("p", b.limit ? `${money(b.spent)} spent, ${money(b.reserved)} reserved, ${money(b.available)} free of ${money(b.limit)}.` : "Spending is switched off. Everything that costs money is held."), b.held_count ? h("p.sub", `${b.held_count} jobs are held.`) : null, b.frozen_reason && because(b.frozen_reason)), button("budget.limit", { id: b.id, version: b.version }, { label: "Change the limit", perm: "budget.write" }))))),
      h("section", { key: "s" }, h("h2", "Last 30 days"), h("div.pair", h("div", facts(["Income", cash(s.revenue)], ["Direct costs", parts.length > 1 ? `${cash(s.direct_cost)}: ${parts.map(([v, t]) => `${cash(v)} ${t}`).join(", ")}` : cash(s.direct_cost)], ["Shared costs", cash(s.shared_cost)], ["Left after costs", cash(s.contribution)], ["Overhead", cash(s.overhead)], ["Profit", h("strong", cash(s.profit))], s.estimated > 0 && ["Estimated, no bill yet", cash(s.estimated)]),
        s.note && h("p.sub", s.note), (s.arrived_late || s.income_late) ? h("p", `For earlier months, but only arrived now: ${[s.arrived_late && `${cash(s.arrived_late)} in costs`, s.income_late && `${cash(s.income_late)} in income`].filter(Boolean).join(" and ")}.`) : null,
        s.others.map((o) => h("p", { key: o.currency }, `In ${o.currency}, not added in here: ${money(o.direct_cost + o.shared_cost + o.overhead, o.currency)} in costs, ${o.revenue == null ? "no income known" : `${money(o.revenue, o.currency)} in income, ${money(o.profit, o.currency)} profit`}.`))),
        h("div", h("h3", "Your time"), facts(["Editions made", count(w.editions)], ["Interventions per 100 editions", `${w.per_100} (limit ${w.limits.interventions_per_100})`], ["Minutes a day", `${w.minutes_a_day} (limit ${w.limits.minutes_a_day})`], ["Age of decisions", w.decision_age_ms == null ? "None was needed yet" : `${span(w.decision_age_ms)} (limit ${w.limits.decision_age_hours} hours)`]), w.practice && h("p.sub", "This is a practice workspace. These numbers say nothing about real work.")))),
      h("section", { key: "e" }, h("h2", "Entries"), d.entries.length ? table(null, [["What", (r) => r.note || KIND[r.kind] || r.kind], ["Kind", (r) => KIND[r.kind] || r.kind], ["For the day", (r) => stamp(r.event_at)], ["Arrived", (r) => stamp(r.arrived_at)], ["Number", (r) => r.ref || ""], ["Amount", (r) => money(r.micro, r.currency), true]], d.entries) : h("p.sub", "No bill and no income is recorded.")),
      h("section", { key: "r" }, h("h2", "Reservations"), d.reservations.length ? table(null, [["For", (r) => r.purpose], ["State", (r) => HOLD[r.state] || r.state], ["Changed", (r) => stamp(r.updated_at)], ["At most", (r) => money(r.max_micro), true], ["Actual", (r) => money(r.actual_micro), true]], d.reservations, (r) => r.op_key) : h("p.sub", "Nothing is reserved."))];
  },
};
