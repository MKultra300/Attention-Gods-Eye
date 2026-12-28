import { h, icon } from "../dom.js";
import { LEVEL, ago, badge, money, span, stamp } from "../fmt.js";
import { act } from "../forms.js";
import { remedy } from "../parts.js";
import { store } from "../store.js";

const WHO = { owner: "The owner decides this.", operator: "An operator can do this.", reviewer: "A reviewer can do this." };

/** What to press for one line of the inbox. The server names the next action; this turns it into a button. */
function next(i) {
  const n = i.next_action || {};
  if (n.do?.split(".")[0] === i.ref_kind) return h("button.primary", { type: "button", onclick: () => act(n.do, { id: n.ref || i.ref }) }, n.label);
  const o = i.ref_kind === "op" ? store.op(i.ref) : null, at = { [i.ref_kind]: i.ref, ...(o && { edition: o.edition, account: o.account, story: store.edition(o.edition)?.story }) };
  if (n.view || n.do) { const b = remedy(n, at, "primary"); if (b) return b; }
  return h("a.btn.primary", { href: i.ref_kind === "op" ? `#/delivery/${i.ref}` : ["edition", "story", "recall"].includes(i.ref_kind) ? `#/${i.ref_kind}/${i.ref}` : "#/health" }, n.label || "Open");
}

export default {
  view() {
    const list = store.state.inbox, now = store.now();
    return [h("div.head", { key: "h" }, h("h1", "Inbox"), h("p", list.length ? "The most urgent line stands first. Everything else goes on while you decide." : "Work goes on without you. When something needs a decision it appears here.")),
      list.length ? h("ul.inbox", { key: "l" }, list.map((i) => h("li.panel", { key: i.id },
        h("div.row-top", badge(LEVEL, i.severity), h("span.sub", `Since ${stamp(i.opened_at)}`), i.deadline && h("span.sub.due", { class: i.deadline - now < 7200e3 ? "soon" : "" }, icon("clock", 16), i.deadline > now ? `Decide within ${span(i.deadline - now)}` : `The time passed ${ago(i.deadline, now)}`)),
        h("h2", i.title),
        h("dl.facts", h("dt", "Cause"), h("dd", i.cause), h("dt", "Effect"), h("dd", i.impact || "None on other work."), i.cost_micro != null && [h("dt", "Cost"), h("dd", money(i.cost_micro))], h("dt", "Next step"), h("dd", `${i.next_action?.label || "Open it"}. ${WHO[i.next_action?.needs] || ""}`)),
        h("div.actions", next(i), i.ref_kind === "op" && h("a.btn", { href: `#/delivery/${i.ref}` }, "See the whole record"))))) : h("div.empty", { key: "e" }, h("p.big", "Nothing needs a decision."), h("a.btn", { href: "#/board" }, "Look at the board"))];
  },
};
