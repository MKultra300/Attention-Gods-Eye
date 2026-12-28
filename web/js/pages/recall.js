import { h } from "../dom.js";
import { OP, badge, lang, stamp } from "../fmt.js";
import { button } from "../forms.js";
import { read } from "../net.js";
import { wait } from "../parts.js";
import { store } from "../store.js";

const STATUS = { done: ["Frozen or down, confirmed", "check", "out"], in_progress: ["Being confirmed", "clock", "making"], needs_action: ["Still out: decide", "warn", "failed"] };

export default {
  read: (ctx) => read(`recall/${ctx.arg[0]}`),
  view(ctx) {
    const d = ctx.data;
    if (!d) return wait();
    const n = (s) => d.items.filter((i) => i.status === s).length;
    return [h("a.crumb", { href: "#/deliveries", key: "c" }, "Deliveries"),
      h("div.head", { key: "h" }, h("h1", d.closed_at ? "Recall, finished" : "Recall"), h("p", `${d.reason.replace(/[.\s]+$/, "")}. Started ${stamp(d.opened_at)}${d.closed_at ? `, finished ${stamp(d.closed_at)}` : ""}.`)),
      h("p", { key: "s" }, d.items.length ? `${d.items.length === 1 ? "1 edition depends" : `${d.items.length} editions depend`} on this: ${n("done")} frozen or taken down, ${n("in_progress")} being confirmed, ${n("needs_action")} still out and waiting for you.` : "No edition used it."),
      h("ul.list", { key: "l" }, d.items.map((i) => { const e = store.edition(i.edition); return h("li", { key: i.edition }, h("div.grow", h("a", { href: `#/edition/${i.edition}` }, h("strong", `${lang(i.lang)}, revision ${i.revision}`)), " ", h("span", { lang: i.lang }, e?.title || ""), i.ops.map((o) => h("div.sub", h("a", { href: `#/delivery/${o.op}` }, o.to || store.op(o.op)?.to || "Delivery"), " ", badge(OP, o.state))), i.action && h("div.sub", i.action.kind === "correct" ? h("span", "A corrected version is being made", i.action.edition && [": ", h("a", { href: `#/edition/${i.action.edition}` }, "open it")], ". The old post comes down when the new one is confirmed.") : "Asked to take it down.")), badge(STATUS, i.status), i.status === "needs_action" && button("recall.act", { id: d.id, edition: i.edition }, { label: "Correct or take down", perm: "recall.write", cls: "primary" })); }))];
  },
};
