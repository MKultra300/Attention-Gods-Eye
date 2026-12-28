import { h, icon } from "../dom.js";
import { ACCOUNT, MODE, ago, badge, lang, span, stamp } from "../fmt.js";
import { button } from "../forms.js";
import { read } from "../net.js";
import { facts, head, out, wait } from "../parts.js";
import { store } from "../store.js";

const VIS = { private: "Only you", unlisted: "People with the link", public: "Everyone" };
const RIGHT = { allowed: ["Allowed", "check", "out"], conditional: ["Needs your confirmation", "lock", "hold"], denied: ["Not allowed", "cross", "failed"], unknown: ["Not known", "unknown", "hold"] };
const USE = { access: "Read", storage: "Keep data", analysis: "Analyse", rendering: "Use in a video", scheduling: "Plan posts", publishing: "Publish", analytics: "Measure" };
const GRANT = { publish: "Publish", withdraw: "Take posts down", approve: "Approve clean editions", spend: "Spend", schedule: "Plan posts" };
const STATE = { active: ["In force", "check", "out"], revoked: ["Taken back", "gone", "off"], expired: ["Ended", "clock", "off"], suspended: ["Suspended after a restore", "hold", "hold"], future: ["Starts later", "clock", "making"], broken: ["Signature does not match", "warn", "failed"] };

function destination(a, d) {
  const now = store.now(), stop = store.state.stop.scopes[`ch:${a.id}`], active = a.grants.filter((g) => g.state === "active");
  return h("section.panel", { key: a.id }, h("div.row-top", h("h2.grow", a.label), a.environment === "test" && h("span.tag", "Practice"), stop?.stopped ? h("span.badge.t-hold", icon("pause", 16), "Paused") : badge(ACCOUNT, a.status)), h("p", a.status_detail),
    a.adapter !== "export" && a.status !== "connected" ? h("div.actions", button("account.connect", { id: a.id }, { label: "Connect it", perm: "account.write", cls: "primary" }), h("p.sub", "You sign in at the platform itself. This app never sees your password.")) : null,
    h("div.pair", h("div", h("h3", "How it works"), facts(["Mode", MODE[a.mode] || a.mode], ["Channel", a.external_id], ["Languages", a.langs.map(lang).join(", ")], ["Widest audience", VIS[a.visibility_max]], ["Distance between posts", a.spacing_ms ? span(a.spacing_ms) : "None"], ["Posts a day", `${a.sent_today} of ${a.daily_cap} used`], ["Quiet hours", a.quiet?.length ? `${a.quiet.map((q) => q.join(" to ")).join(", ")} (${a.tz.replaceAll("_", " ")})` : "None"]), h("div.actions", button("account.update", { id: a.id, version: a.version }, { label: "Change these rules", perm: "account.write" }), a.adapter !== "export" && a.status === "connected" && button("account.disconnect", { id: a.id }, { label: "Disconnect", perm: "account.write" }))),
      h("div", h("h3", "What you allowed"), a.grants.length ? h("ul.list", a.grants.map((g) => h("li", { key: g.id }, h("div.grow", h("strong", `${GRANT[g.doc?.action] || g.action}, ${(g.doc?.visibility || []).map((v) => VIS[v]?.toLowerCase()).join(" or ")}`), h("div.sub", `${g.who}. ${(g.doc?.languages || []).map((l) => (l === "*" ? "All languages" : lang(l))).join(", ")}. ${g.doc?.limits?.per_day ? `At most ${g.doc.limits.per_day} a day. ` : ""}Ends ${stamp(g.doc?.expires_at || g.expires_at)}.`)), badge(STATE, g.state), g.state === "active" && button("grant.revoke", { id: g.id }, { label: "Take back", perm: "grant.revoke", cls: "small" })))) : h("p.sub", "Nothing. Without your signed permission no post leaves this app."), h("div.actions", button("grant.issue", { account: a.id }, { label: active.length ? "Allow something else" : "Allow posting", perm: "grant.issue", cls: active.length ? "" : "primary" })))),
    h("details", { key: "r" }, h("summary", "What the platform’s terms allow"), h("ul.list", a.rights.map((r) => h("li", { key: r.use }, h("div.grow", h("strong", USE[r.use] || r.use), h("div.sub", r.conditions, " ", r.terms_url && out(r.terms_url, "Terms")), h("div.sub", `Checked ${stamp(r.checked_at)}, again due ${ago(r.recheck_at, now)}.`)), badge(RIGHT, r.status === "conditional" && r.confirmed_by ? "allowed" : r.status))))));
}

export default {
  read: () => read("destinations"),
  view(ctx) {
    const d = ctx.data;
    if (!d) return [head("Destinations"), wait()];
    const hand = d.accounts.filter((a) => a.adapter === "hand");
    return [head("Destinations", "Where your films go. On the first four you press the last button yourself, so they need no setting up. A connected channel is served by the app alone, within the limits you sign.", button("account.add", {}, { label: "Connect a channel", ic: "plus", perm: "account.write" })),
      h("section", { key: "hand" }, h("div.row-top", h("h2.grow", "You post there yourself"), h("a.btn.small", { href: "#/post" }, icon("send", 16), "Open Post")), h("ul.list", hand.map((a) => { const stop = store.state.stop.scopes[`ch:${a.id}`];
        return h("li", { key: a.id }, h("div.grow", h("strong", a.label), h("div.sub", `${a.sent_today ? `${a.sent_today} handed out today. ` : ""}${d.not_built[a.platform] || "You can also connect your channel, then the app posts there by itself."}`)), stop?.stopped && h("span.badge.t-hold", icon("pause", 16), "Paused"),
          button("account.update", { id: a.id, version: a.version }, { label: "Rename", of: a.label, cls: "small", perm: "account.write" })); }))),
      d.accounts.filter((a) => a.adapter !== "hand").map((a) => destination(a, d))];
  },
};
