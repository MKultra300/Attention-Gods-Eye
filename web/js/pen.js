// Who writes the first line of a post: the app itself, with the title of the clip, or a model of Claude or GPT that the owner has picked.
import { h, icon } from "./dom.js";
import { cents, day, plural } from "./fmt.js";
import { act, barred, button, dialog, run, toast } from "./forms.js";
import { read } from "./net.js";
import { because } from "./parts.js";

const no = () => barred("budget.write"), bad = (e) => toast(e.message, { tone: "bad" });
let told = "", timer = 0;

/** The app itself, today’s models of both companies, and the older ones folded away. A press asks for what is missing and for nothing else. */
export async function pick() {
  if (no()) return toast(no(), { tone: "bad" });
  let d;
  try { d = await read("ai"); } catch (e) { return bad(e); }
  const row = (id, name, ...says) => {
    const on = id === (d.id || "app");
    return h("li", { key: id }, h("button", { type: "button", "aria-current": on ? "true" : null, onclick: () => { box.close(); act("ai.choose", { to: id }, { title: `Let ${name} write`, press: "Let it write" }); } }, h("strong", name, on && icon("check", 16)), h("span.sub", says)));
  };
  const model = (m) => row(m.id, m.name, m.now && `${m.now}. `, h("b", `${cents(m.hundred)} for 100 clips.`), m.until && ` Closes on ${day(Date.parse(`${m.until}T12:00`))}.`);
  const box = dialog("Who writes the first line?", h("div.minds", h("p", "The first line decides whether people stop. An AI can write it, in the language of the clip and in place of its title. It is told the title, the language and the subject, nothing else."),
    h("ul.list.picks", row("app", "The app itself", "The title of the clip. ", h("b", "Free."))),
    h("div.pair", d.makers.map((k) => h("section", { key: k.key }, h("h3", `${k.name}, by ${k.company}`), h("ul.list.picks", k.models.filter((m) => m.now).map(model)), h("details", h("summary", `Older ${k.name} models`), h("ul.list.picks", k.models.filter((m) => !m.now).map(model)))))),
    h("p.sub", `Reckoned with the prices of ${day(Date.parse(`${d.checked}T12:00`))}. The bill of the company is what counts. ${d.left_out}`)), { wide: true });
}

/** What stands at the head of the post, above the button: nobody sends a line that they have not seen. It keeps its room, so the button stays where it is when the line comes. */
export function hook(x, d) {
  const w = d.pen;
  if (!w.id) return null;
  const box = (cls, ...kids) => h("div.hook", { key: "hook", "data-role": "hook", class: cls, "aria-live": "polite" }, kids), change = w.can && h("button.link.small", { type: "button", onclick: pick }, "Change");
  if (x.by) return box("", h("p.first", { lang: x.lang || null }, x.hook), h("p.sub", `First line by ${w.name}. `, !barred("edition.approve") && h("button.link.small", { type: "button", onclick: () => run("share.plain", { id: x.id }, { quiet: true }).catch(bad) }, "Use the title instead")));
  if (x.wish) return box("", h("p.first.coming", { "aria-hidden": "true" }), h("p.sub", `${w.name} writes the first line. Until it stands here, Share takes the title.`));
  return box("calm", h("p.sub", x.kept || (w.why ? `${w.name} rests, so the title is the first line. ${w.why} ` : "The title is the first line of this one. "), change));
}

/** While nobody has picked a model, one sentence says that it can be done. */
export const offer = (d) => !d.pen.id && d.pen.can && !d.practice && h("p.sub", { key: "pen" }, "The first line is the title of the clip. ", h("button.link.small", { type: "button", onclick: pick }, "Let an AI write it"));

/** Whoever looks at a clip for a moment gets its line. The next one in line is asked for as soon as this one has its own. */
export function wish(x, d, next) {
  const w = x.wish ? x : next?.wish ? next : null;
  if (!w || w.id === told || !d.pen.id || d.pen.why || barred("edition.approve")) return;
  clearTimeout(timer);
  timer = setTimeout(() => { told = w.id; run("share.words", { ids: [w.id] }, { quiet: true }).catch(() => { told = ""; }); }, x.wish ? 700 : 200);
}

/** The page Costs: who writes, what that took this month, and the way to another one. */
export function section(d) {
  const a = d.ai, shut = no(), press = (text, go) => h("button", { type: "button", "aria-disabled": shut ? "true" : null, title: shut || null, onclick: () => (shut ? toast(shut, { tone: "bad" }) : go()) }, text);
  return h("section", { key: "pen", "data-role": "pen" }, h("h2", "Who writes the first line"),
    h("p", { key: "who" }, a.id ? `${a.name}, for about ${cents(a.each * 100)} per 100 clips.` : "The app itself. Every post begins with the title of its clip, and that costs nothing."), a.why && because(a.why),
    a.lines > 0 && h("p.sub", { key: "sum" }, `${plural(a.lines, "first line")} this month, ${cents(a.spent)} in all.`),
    h("div.actions", { key: "do" }, press(a.id ? "Another model" : "Let an AI write it", pick), a.id && press("The app itself", () => act("ai.choose", { to: "app" }))),
    a.keys.length > 0 && h("p.sub", { key: "keys" }, a.keys.map((k) => h("span", { key: k.key }, `The key from ${k.company} is on this computer. `, button("ai.forget", { maker: k.key }, { label: "Delete it", of: `the key from ${k.company}`, cls: "link small", perm: "budget.write" }), " "))));
}
