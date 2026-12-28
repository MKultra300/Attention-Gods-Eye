import { h, icon } from "../dom.js";
import { ROLE, button } from "../forms.js";
import { read } from "../net.js";
import { head, wait } from "../parts.js";
import { store } from "../store.js";

let q = "";
/** The guides are plain text files with headings, lists and links. They are turned into elements here, never into markup. */
function guide(text) {
  const out = []; let list = null, para = [];
  const words = (s) => s.split(/(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\))/).map((x) => { const l = x.match(/^\[([^\]]+)\]\(([^)]+)\)$/); return l ? (l[2].startsWith("#/") ? h("a", { href: l[2] }, l[1]) : l[1]) : x.startsWith("**") ? h("strong", x.slice(2, -2)) : x.startsWith("`") ? h("code", x.slice(1, -1)) : x; });
  const flush = () => { if (para.length) out.push(h("p", words(para.join(" ")))); para = []; if (list) { out.push(h(list.tag, { class: list.tag === "ol" ? "steps" : "dots" }, list.items.map((i) => h("li", words(i))))); list = null; } };
  for (const line of text.split("\n")) {
    const hd = line.match(/^(#{1,4}) (.+)/), li = line.match(/^\s*(?:[-*]|(\d+)\.) (.+)/);
    if (hd) { flush(); if (hd[1].length > 1) out.push(h(hd[1].length === 2 ? "h3" : "h4", { id: "h-" + hd[2].toLowerCase().replace(/\W+/g, "-") }, hd[2])); }
    else if (li) { const tag = li[1] ? "ol" : "ul"; if (para.length || (list && list.tag !== tag)) flush(); list ||= { tag, items: [] }; list.items.push(li[2]); }
    else if (!line.trim()) flush();
    else if (list) list.items[list.items.length - 1] += " " + line.trim();
    else para.push(line.trim());
  }
  flush();
  return out;
}

export default {
  read: () => read("help"),
  view(ctx) {
    const d = ctx.data;
    if (!d) return [head("Help"), wait()];
    const w = q.trim().toLowerCase(), hit = (...x) => !w || x.join(" ").toLowerCase().includes(w), acts = d.actions.filter((a) => hit(a.label, a.words, a.text)), guides = d.guides.filter((g) => hit(g.title, g.text));
    const by = new Map(); for (const a of acts) { if (!by.has(a.view)) by.set(a.view, []); by.get(a.view).push(a); }
    return [head("Help", "What this app can do, who may do it, and what to do when something breaks."),
      h("div.filters", { key: "f" }, h("label", "Search", h("input", { type: "search", value: q, placeholder: "stop, voice, backup", oninput: (e) => { q = e.target.value; ctx.redraw(); } }))),
      guides.map((g) => h("section", { key: g.key }, h("details.guide", { key: "d" + (w ? 1 : 0), open: !!w }, h("summary", h("h2", g.title)), h("div.prose", guide(g.text))))),
      h("section", { key: "a" }, h("h2", `Everything you can do (${acts.length})`), h("p.sub", `This list comes from the program itself, version ${d.version}. Actions that belong to one item are found on the page of that item.`),
        [...by].map(([v, l]) => h("div", { key: v }, h("h3", h("a", { href: `#/${{ authority: "destinations" }[v] || v}` }, d.pages[v] || v)), h("ul.list", l.map((a) => h("li", { key: a.name }, h("div.grow", h("strong", a.label), a.text && h("div.sub", a.text), h("div.sub", `Needs: ${ROLE[a.role] || a.role} or higher${a.again ? ", passphrase again" : ""}.`)), a.needs_pick || !a.can ? h("span.sub", a.can ? "On the page of the item" : "Not your role") : button(a.name, {}, { label: "Do it", cls: "small" }))))))),
      !acts.length && !guides.length && h("div.empty", { key: "e" }, h("p", `Nothing about “${q}” was found.`), h("button", { type: "button", onclick: () => { q = ""; ctx.redraw(); } }, "Show everything")),
      h("section", { key: "k" }, h("h2", "Keyboard"), h("dl.facts", [["Ctrl K or ⌘ K", "Find a page or an action"], ["Tab, Enter", "Move and choose"], ["Esc", "Close a window without changing anything"], ["Arrow keys, + and −", "Turn and zoom the globe when it is focused"]].map(([k, v]) => [h("dt", k), h("dd", v)]))),
      h("section", { key: "x" }, h("h2", "Not here"), h("p", h("a", { href: "/recovery", target: "_blank", rel: "noopener" }, "The recovery page", icon("external", 14)), " works even when this app is broken. Keep its address: it is the same address with “/recovery” at the end."), store.me?.practice && h("p", "This is a practice workspace. Nothing here can reach a real platform."))];
  },
};
