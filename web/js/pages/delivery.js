import { h, icon } from "../dom.js";
import { OP, ago, badge, lang, stamp, time } from "../fmt.js";
import { button, safe } from "../forms.js";
import { read } from "../net.js";
import { because, facts, reasons, wait } from "../parts.js";
import { store } from "../store.js";

const VIS = { private: "Only you", unlisted: "People with the link", public: "Everyone" };
const PROOF = { accepted: "The platform has the file", private: "The post exists, private", unlisted: "The post exists, by link", public: "The post is public", scheduled: "The platform will publish it", withdrawn: "The post was taken down", cancelled: "The platform cancelled it", exported: "The package was written", told: "A person said that it is up" };
const say = (x) => { const d = x.detail || {}; return d.why || d.note || Object.entries(d).filter(([k]) => !["by", "codes"].includes(k)).map(([k, v]) => `${k.replaceAll("_", " ")} ${typeof v === "object" ? "" : v}`).join(", "); };

export default {
  read: (ctx) => read(`op/${ctx.arg[0]}`),
  view(ctx) {
    const d = ctx.data, now = store.now();
    if (!d) return wait();
    const o = d.observed || {}, hand = d.account.adapter === "hand", out = ["told", "private", "unlisted", "public", "scheduled"].includes(d.state), hold = d.now?.hold || [];
    return [h("a.crumb", { href: "#/deliveries", key: "c" }, "Deliveries"),
      h("div.head", { key: "h" }, h("h1", { lang: d.edition?.lang }, d.edition?.title || "Delivery"), h("p", `${{ publish: "Post", withdraw: "Take down", correct: "Correction" }[d.kind] || d.kind} to ${d.account.label}${d.account.environment === "test" ? " (practice)" : ""}. `, badge(OP, d.state)),
        h("div.actions", d.state === "ready" && h("a.btn.primary", { href: `#/post/${d.edition.id}` }, icon("send", 18), "Post it"), d.state === "told" && button("post.back", { id: d.id }, { label: "It is not up", perm: "edition.approve" }), !hand && ["held", "failed", "planned"].includes(d.state) && button("op.retry", { id: d.id }, { label: "Check again and send", perm: "edition.approve" }), ["planned", "held", "ready", "scheduled"].includes(d.state) && button("op.cancel", { id: d.id }, { label: "Cancel it", perm: "op.cancel" }), out && button("op.withdraw", { id: d.id }, { label: "Take it down", perm: "recall.write" }), d.state === "unknown" && button("op.resend", { id: d.id }, { label: "I looked: it is not there", perm: "edition.approve" }))),
      hold.length ? h("section.panel", { key: "why" }, h("h2", "Why it does not go out"), reasons(hold, { op: d.id, edition: d.edition?.id, story: d.edition?.story, account: d.account.id })) : d.now?.ok ? h("p.because.good", { key: "why" }, icon("check", 18), h("span", "Nothing stands in the way any more. A held post waits for a person all the same: check it again to send it.")) : d.hold_reason && h("div", { key: "why" }, because(d.hold_reason)),
      h("div.pair", { key: "p" },
        h("section.panel", h("h2", "What we asked for"), facts(["Edition", d.edition && h("a", { href: `#/edition/${d.edition.id}` }, `${lang(d.edition.lang)} edition`)], ["Destination", `${d.account.label}, ${d.account.external_id || "no channel yet"}`], ["Who may see it", VIS[d.visibility]], ["When", d.publish_at ? `${stamp(d.publish_at)}, ${ago(d.publish_at, now)}` : "As soon as allowed"], ["Attempts", d.attempts], ["Exact file", h("span.digest", d.digest)])),
        hand ? h("section.panel", h("h2", "What you said"), o.told_at ? facts([d.kind === "publish" ? "It is up" : "It is gone", `${d.actors[o.by] || o.by}, ${stamp(o.told_at)}`], ["Address", o.link && h("a", { href: safe(o.link), target: "_blank", rel: "noopener noreferrer" }, o.link, icon("external", 14))]) : h("p.sub", "Nothing yet."),
          h("p.sub", `The app cannot see your account at ${d.account.label}. It writes down what you say.`), d.state === "told" && h("div.actions", button("post.link", { id: d.id }, { label: o.link ? "Change the address" : "Add the link", cls: "small", perm: "edition.approve" })))
          : h("section.panel", h("h2", "What the platform shows"), Object.keys(o).length ? facts(["Channel", `${o.account || ""}${o.account && o.account !== d.account.external_id ? ", a different one than planned" : ""}`], ["Post", o.link ? h("a", { href: safe(o.link), target: "_blank", rel: "noopener noreferrer" }, o.post, icon("external", 14)) : o.post || d.provider_ref], ["Who can see it", VIS[o.visibility] || o.visibility], ["State", o.state], ["Title", o.title], ["Told to be synthetic", o.synthetic == null ? null : o.synthetic ? "Yes" : "No"], ["Carries our mark", o.marked == null ? null : o.marked ? "Yes" : "No"], ["Looked", o.at && ago(o.at, now)]) : h("p.sub", d.provider_ref ? "The platform has not answered yet." : "Nothing is there."))),
      h("section", { key: "proof" }, h("h2", "What this proves"), h("p", d.proves || "Nothing yet."), d.missing.length ? h("div", h("h3", "Evidence that is missing"), h("ul.dots", d.missing.map((m) => h("li", typeof m === "string" ? m : m.text)))) : null,
        d.receipts.length ? h("ul.list", d.receipts.map((r) => h("li", { key: r.id }, h("div.grow", h("strong", PROOF[r.kind] || r.kind), h("div.sub", `${stamp(r.at)}. ${r.body.note || ""}`), h("div.digest", `Receipt ${r.sha256}`)), h("span.badge", { class: r.environment === "live" ? "t-out" : "t-review" }, icon("check", 16), r.environment === "live" ? "Real platform" : "Practice platform")))) : h("p.sub", "There is no receipt yet.")),
      h("section", { key: "hist" }, h("h2", "Step by step"), h("ol.timeline", d.history.map((x) => h("li", { key: x.seq }, h("span.num.sub", `${time(x.at)}:${String(new Date(x.at).getUTCSeconds()).padStart(2, "0")}`), h("div", badge(OP, x.to_state), h("div.sub", `${x.detail?.by ? `${d.actors[x.detail.by] || x.detail.by}. ` : ""}${say(x)}`)))))),
    ];
  },
};
