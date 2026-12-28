import { h, icon } from "../dom.js";
import { plural, stamp } from "../fmt.js";
import { button } from "../forms.js";
import { call, read, thisDevice } from "../net.js";
import { facts, head, wait } from "../parts.js";
import { store } from "../store.js";

export function theme(t) {
  if (t) localStorage.setItem("attn:theme", t);
  const v = localStorage.getItem("attn:theme") || "auto", dark = v === "dark" || (v === "auto" && matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  return v;
}

export default {
  read: () => read("settings"),
  view(ctx) {
    const d = ctx.data, now = theme(), t = d?.staffing.v;
    if (!d) return [head("Settings"), wait()];
    return [head("Settings"),
      h("section", { key: "r" }, h("h2", "What is made and where it goes"), h("p", "Stories, languages, voices, destinations, posting times and who approves are drawn as one workflow. Every version is kept."), h("div.actions", h("a.btn", { href: "#/workflows" }, icon("flow", 18), d.workflow.draft ? "Open the workflow and its draft" : "Open the workflow"))),
      h("section", { key: "w" }, h("h2", "Your time"), facts(["You want to spend", `At most ${plural(t.minutes_a_day, "minute")} a day`], ["A decision may wait", plural(t.decision_age_hours, "hour")], ["Steps by hand", `At most ${t.interventions_per_100} for 100 editions`]),
        h("p.sub", d.staffing.at ? `Changed by ${d.staffing.by}, ${stamp(d.staffing.at)}. ` : "These are the values it came with. ", h("a", { href: "#/money" }, "Money shows what it really takes.")), h("div.actions", button("setting.set", { k: "staffing" }, { label: "Change these limits", ic: "edit", perm: "settings.write", done: () => ctx.reload() }))),
      h("section", { key: "l" }, h("h2", "Look"), h("div.tabs", { role: "group", "aria-label": "Colours" }, [["auto", "Like this device"], ["light", "Light"], ["dark", "Dark"]].map(([k, l]) => h("button", { type: "button", key: k, "aria-pressed": String(now === k), onclick: () => { theme(k); store.tell("theme"); } }, l)))),
      h("section", { key: "m" }, h("h2", "You"), facts(["Signed in as", store.session.name], ["This device", thisDevice], ["Version", store.session.version]), h("div.actions", h("a.btn", { href: "#/people" }, "Passphrase and devices"), h("button", { type: "button", onclick: async () => { try { await call("POST", "/api/logout"); } finally { store.signedOut(); } } }, "Sign out"))),
      h("section", { key: "s" }, h("h2", "First steps"), h("button", { type: "button", onclick: () => { localStorage.removeItem(`attn:${store.ws}:started`); ctx.go("home"); } }, "Show “Getting started” again"))];
  },
};
