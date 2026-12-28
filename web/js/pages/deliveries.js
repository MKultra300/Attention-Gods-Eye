import { h, icon } from "../dom.js";
import { OP, ago, badge, lang, stamp } from "../fmt.js";
import { read } from "../net.js";
import { head, wait } from "../parts.js";
import { store } from "../store.js";

const GROUPS = [["Your turn", ["ready"]], ["Needs attention", ["held", "unknown", "failed"]], ["On the way", ["planned", "dispatching", "uploaded", "processing", "scheduled"]], ["Out", ["told", "private", "unlisted", "public"]], ["Ended", ["cancelled", "withdrawn"]]];
const row = (o, now) => h("li", { key: o.id }, h("div.grow", h("a", { href: `#/delivery/${o.id}` }, h("strong", { lang: o.lang }, o.title || o.id)), h("div.sub", `${lang(o.lang)} to ${o.to}${o.environment === "test" ? " (practice)" : ""}. ${o.kind === "publish" ? "" : `${{ withdraw: "Take down", correct: "Correct" }[o.kind] || o.kind}. `}${o.confirmed_at ? `Confirmed ${stamp(o.confirmed_at)}.` : o.publish_at && o.publish_at > now ? `Planned for ${stamp(o.publish_at)}, ${ago(o.publish_at, now)}.` : `Changed ${ago(o.updated_at, now)}.`}`), o.why && h("div.sub.warnline", icon("warn", 14), o.why)), badge(OP, o.state));

export default {
  read: () => read("deliveries"),
  view(ctx) {
    const d = ctx.data, now = store.now();
    if (!d) return [head("Deliveries"), wait()];
    return [head("Deliveries", "Every post with its own number. The app says “out” only when the platform has confirmed it, and “private” never counts as public."),
      d.recalls.length ? h("section", { key: "r" }, h("h2", "Recalls"), h("ul.list", d.recalls.map((r) => h("li", { key: r.id }, h("div.grow", h("a", { href: `#/recall/${r.id}` }, h("strong", r.reason)), h("div.sub", `Started ${stamp(r.opened_at)}`)), h("span.badge", { class: r.closed_at ? "t-out" : "t-hold" }, icon(r.closed_at ? "check" : "warn", 16), r.closed_at ? "Finished" : "Open"))))) : null,
      d.ops.length ? GROUPS.map(([t, states]) => { const l = d.ops.filter((o) => states.includes(o.state)); return l.length ? h("section", { key: t }, h("h2", `${t} (${l.length})`), h("ul.list", l.map((o) => row(o, now)))) : null; }) : h("div.empty", { key: "e" }, h("p", "Nothing has been sent yet. A post starts when you approve an edition for a destination."), h("a.btn", { href: "#/board" }, "Open the board"))];
  },
};
