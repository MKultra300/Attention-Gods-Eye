import { h } from "../dom.js";
import { SOURCE, ago, badge, count, span, stamp } from "../fmt.js";
import { button } from "../forms.js";
import { read } from "../net.js";
import { because, facts, head, out, wait } from "../parts.js";
import { store } from "../store.js";

export default {
  read: () => read("sources"),
  view(ctx) {
    const d = ctx.data, now = store.now();
    if (!d) return [head("Sources"), wait()];
    const order = ["offline", "stale", "live", "new", "off", "blocked", "revoked"], list = [...d.sources].sort((a, b) => order.indexOf(a.health) - order.indexOf(b.health));
    return [head("Sources", "Where facts and topics come from. A source is read only when its terms allow it. If one fails, the others go on.", button("source.run", {}, { label: "Read all now", ic: "source", perm: "source.run" })),
      h("ul.stack", { key: "l" }, list.map((s) => h("li.panel", { key: s.key }, h("div.row-top", h("h2.grow", s.name), badge(SOURCE, s.health)), s.health !== "live" && because(s.why),
        h("div.pair", facts(["Last good read", s.last_ok_at ? `${stamp(s.last_ok_at)}, ${ago(s.last_ok_at, now)}` : "Never"], ["Newest item", s.last_event_at && ago(s.last_event_at, now)], ["Counts as out of date after", span(s.fresh_ms)], ["Address", /^https:/.test(s.url) && out(s.url, new URL(s.url).hostname)]),
          facts(["Records kept", count(s.records.n || 0)], ["Arrived late", s.records.late || null], ["Corrected by the source", s.records.replaced || null], ["Deleted", s.records.gone || null], ["Next deletion due", s.records.next && stamp(s.records.next)], ["Recent hours", s.coverage?.length ? `${s.coverage.filter((c) => c.state === "ok").length} complete, ${s.coverage.filter((c) => c.state === "partial").length} partial, ${s.coverage.filter((c) => c.state === "failed").length} failed of ${s.coverage.length}` : null])),
        h("div.actions", s.health === "revoked" ? null : button("source.toggle", { key: s.key, on: !s.enabled }, { label: s.enabled ? "Switch off" : "Switch on", perm: "source.run", why: !s.enabled && s.health === "blocked" ? s.why : "" }), s.health !== "revoked" && button("source.revoke", { key: s.key }, { label: "Stop using it and delete its data", perm: "rights.write" }), h("a.btn", { href: `#/rights?q=${encodeURIComponent(s.key)}` }, `Terms (${s.rights.length})`)))))];
  },
};
