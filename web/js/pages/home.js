import { h, icon } from "../dom.js";
import { dayline, draw } from "../dayline.js";
import { ago, span, stamp } from "../fmt.js";
import { button } from "../forms.js";
import { store } from "../store.js";

/** Four questions, four answers. The question stands left, the answer is the largest thing in the row. */
function row(key, question, x, go, when) {
  return h("section.q", { key, "aria-label": question }, h("h2", question),
    h("div", h("p.a", x.title), x.text && h("p", x.text), (x.note || when) && h("p.sub", when, when && x.note ? " " : "", x.note)),
    h("div.actions", go));
}

function first() {
  const st = store.state, ed = store.editions(), live = st.accounts.filter((a) => a.environment === "live" && !["export", "hand"].includes(a.adapter) && a.status === "connected");
  const steps = [
    ["Watch one finished video", ed.some((e) => e.reviewed), h("a.btn", { href: next() ? `#/edition/${next().id}` : "#/board" }, "Open it")],
    ["Protect your work with a backup folder", !!st.backup, button("backup.protect", {}, { label: "Choose a folder", perm: "backup" })],
    ["Connect a channel", live.length > 0, h("a.btn", { href: "#/destinations" }, "Destinations")],
    ["Allow the first post", st.ops.some((o) => ["told", "private", "unlisted", "public"].includes(o.state)), h("a.btn", { href: "#/destinations" }, "Permissions")],
  ];
  const open = steps.filter(([, done]) => !done).length;
  if (!open || localStorage.getItem(`attn:${store.ws}:started`)) return null;
  return h("section.panel.starter", { key: "starter" }, h("div.row", h("h2.grow", "Getting started"), h("button.ghost", { type: "button", "aria-label": "Hide these steps", onclick: () => { localStorage.setItem(`attn:${store.ws}:started`, "1"); store.tell("starter"); } }, icon("cross"))),
    h("ol", steps.map(([label, done, go]) => h("li", { class: done ? "done" : "", key: label }, h("span.grow", label), done ? h("span.badge.t-out", icon("check", 16), "Done") : go))));
}
const next = () => store.editions().filter((e) => e.state === "review").sort((a, b) => ["en", "ko", "vi", "ja", "hi"].indexOf(a.lang) - ["en", "ko", "vi", "ja", "hi"].indexOf(b.lang))[0];

export default {
  view() {
    const H = store.state.home, now = store.now(), due = store.state.inbox[0], first_ = next();
    return [dayline(), h("h1.sr", { key: "h" }, "Home"),
      h("div", { key: "questions" },
        row("rising", "What is rising?", H.rising, h("a.btn", { href: "#/rising" }, H.rising.n ? `See all ${H.rising.n}` : "Open Rising")),
        row("ships", "What ships next?", H.ships, H.ships.ids?.length ? h("a.btn", { href: `#/delivery/${H.ships.ids[0]}` }, "Open the delivery") : first_ ? h("a.btn", { href: `#/edition/${first_.id}` }, "Review the first one") : h("a.btn", { href: "#/deliveries" }, "Deliveries"), H.ships.at ? `${stamp(H.ships.at)}, ${ago(H.ships.at, now)}.` : ""),
        row("decide", "What needs a decision?", H.decide, due ? h("a.btn.primary", { href: "#/inbox" }, H.decide.n > 1 ? `Open the inbox (${H.decide.n})` : "Decide") : h("a.btn", { href: "#/inbox" }, "Open the inbox"), H.decide.deadline ? `Decide ${H.decide.deadline > now ? `within ${span(H.decide.deadline - now)}` : "now, the time has passed"}.` : ""),
        row("change", "How are audience and costs changing?", H.change, h("a.btn", { href: "#/money" }, "Open Money"))),
      first(),
    ];
  },
  drawn: draw,
};
