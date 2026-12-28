import { h, icon } from "../dom.js";
import { stamp } from "../fmt.js";
import { read } from "../net.js";
import { choose, head, wait } from "../parts.js";

let more = [], chain = null, t = 0;
const words = (a) => a.replaceAll(".", " ").replaceAll("_", " ").replace(/^\w/, (x) => x.toUpperCase());
const detail = (b) => Object.entries(b || {}).filter(([, v]) => v != null && v !== "").map(([k, v]) => `${k.replaceAll("_", " ")}: ${typeof v === "object" ? JSON.stringify(v) : v}`).join(", ");

export default {
  read: (ctx) => { more = []; return read(`history?${new URLSearchParams({ find: ctx.query.find || "" })}`); },
  view(ctx) {
    const d = ctx.data, rows = d ? [...d.rows, ...more] : [], find = ctx.query.find || "";
    const load = async () => { const r = await read(`history?${new URLSearchParams({ find, before: rows[rows.length - 1].seq })}`); more = [...more, ...r.rows]; if (!r.rows.length) more.end = true; ctx.redraw(); };
    return [head("History", "Who did what and when. Every line is linked to the one before, so a line cannot be changed or removed without it showing.", h("button", { type: "button", onclick: async () => { chain = "…"; ctx.redraw(); chain = (await read("history?verify=1")).chain; ctx.redraw(); } }, icon("check", 18), "Check the chain")),
      chain && h("p.because", { key: "c", class: chain.ok ? "good" : "" }, icon(chain.ok ? "check" : chain === "…" ? "clock" : "warn", 18), h("span", chain === "…" ? "Checking every line…" : chain.ok ? `All ${chain.n ?? chain.rows ?? ""} lines are complete and in order.` : chain.problem || "The chain is broken.")),
      h("div.filters", { key: "f" }, h("label", "Words", h("input", { type: "search", value: find, placeholder: "stop, permission, a name", oninput: (e) => { choose(ctx, { find: e.target.value }); clearTimeout(t); t = setTimeout(() => ctx.reload(), 250); } }))),
      !d ? wait() : h("ul.list", { key: "l" }, rows.map((r) => h("li", { key: r.seq }, h("span.sub.num.when", stamp(r.at)), h("div.grow", h("strong", words(r.action)), h("span.sub", ` by ${r.actor}`), h("div.sub", detail(r.body)))))),
      d && !rows.length && h("p", "Nothing fits these words."), rows.length >= 50 && !more.end && h("div.actions", { key: "m" }, h("button", { type: "button", onclick: load }, "Show earlier lines"))];
  },
};
