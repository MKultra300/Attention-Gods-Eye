// Dialogs and actions. The server describes every form, so the page cannot offer what the server would not check.
import { $, $$, h, icon } from "./dom.js";
import { Refused, call, newId, read, send, touch, ws } from "./net.js";
import { store } from "./store.js";

// short messages ---------------------------------------------------------------------------------------
export function toast(text, { tone = "ok", go = null, undo = null, ms = 7000 } = {}) {
  const box = $("#toasts"), t = h("div.toast", { class: "t-" + tone, role: tone === "bad" ? "alert" : "status" }, icon(tone === "bad" ? "warn" : "check", 18), h("span", text),
    go && h("a", { href: go.href, onclick: () => t.remove() }, go.label), undo && h("button.small", { type: "button", onclick: () => { t.remove(); undo(); } }, "Undo"), h("button.ghost.small", { type: "button", "aria-label": "Close this message", onclick: () => t.remove() }, icon("cross", 16)));
  if (tone === "ok") for (const old of box.querySelectorAll(".t-ok:not([data-stays])")) old.remove(); // the newest takes the place of the one before, so they never cover the page
  if (!ms) t.dataset.stays = "";
  box.append(t);
  while (box.children.length > 4) box.firstChild.remove();
  if (ms) setTimeout(() => t.remove(), tone === "bad" ? ms * 2 : ms);
  return t;
}

/** A native dialog: the browser keeps the focus inside, Escape closes it, and the focus returns to where it was. */
export function dialog(title, body, { wide = false, onclose, label } = {}) {
  const id = "d" + newId().slice(0, 8);
  const d = h("dialog.dialog", { class: wide ? "wide" : "", "aria-labelledby": id, onclose: () => { d.remove(); onclose?.(); }, onclick: (e) => { if (e.target === d) d.close(); } },
    h("div.dialog-in", h("header.dialog-head", h("h2", { id, tabindex: "-1" }, title), h("button.ghost", { type: "button", "aria-label": `Close ${label || title}`, onclick: () => d.close() }, icon("cross"))), body));
  document.body.append(d);
  d.showModal();
  return d;
}

export function askPhrase(why = "This step needs your password again.") {
  return new Promise((done) => {
    let ok = false;
    const err = h("p.error", { role: "alert", hidden: true });
    const form = h("form.form", {
      onsubmit: async (e) => {
        e.preventDefault();
        const b = $("button.primary", form);
        b.disabled = true;
        try { await stepUp($("input[name=phrase]", form).value); ok = true; d.close(); } catch (x) { err.textContent = x.message; err.hidden = false; $("input[name=phrase]", form).select(); } finally { b.disabled = false; }
      },
    }, h("p", why), field({ name: "phrase", label: "Your password", type: "passphrase", required: true }), err, h("div.actions", h("button.primary", { type: "submit" }, "Continue"), h("button", { type: "button", onclick: () => d.close() }, "Cancel")));
    const d = dialog("Confirm that it is you", form, { onclose: () => done(ok) });
    $("input", form).focus();
  });
}
async function stepUp(phrase) {
  const r = await call("POST", "/api/step_up", { phrase });
  store.session.stepup_until = r.until;
}

// fields -------------------------------------------------------------------------------------------------
const uid = (() => { let n = 0; return () => `f${++n}`; })();

export function field(f) {
  const id = uid(), hint = f.hint ? `${id}h` : null, common = { id, name: f.name, required: f.required, "aria-describedby": hint };
  const wrap = (control, extra) => h("div.field", { "data-name": f.name, "data-type": f.type }, h("label", { for: id }, f.label, !f.required && h("span.opt", " (optional)")), control, extra, f.hint && h("p.hint", { id: hint }, f.hint));
  const group = (kind, opts, cls = "") => h("fieldset.field", { "data-name": f.name, "data-type": f.type, class: cls }, h("legend", f.label, !f.required && kind !== "radio" && h("span.opt", " (choose any)")),
    h("div.options", opts.map((o) => { const i = uid(); return h("div.option", { class: o.disabled ? "is-off" : "" }, h("input", { type: kind, id: i, name: f.name, value: o.value, checked: kind === "radio" ? String(o.value) === String(f.value) : (f.value || []).includes(o.value), disabled: !!o.disabled, "data-off": o.disabled ? "1" : null, required: kind === "radio" && f.required, "aria-describedby": o.why ? i + "w" : null }), h("label", { for: i }, o.label, o.why && h("span.why", { id: i + "w" }, o.why))); })));
  const mark = (e) => { const i = e.currentTarget; requestAnimationFrame(() => { if (i.value === String(f.value ?? "") && i.selectionStart === i.selectionEnd) i.select(); }); }; // a frame later: only after the click does the browser let go of what was marked
  switch (f.type) {
    case "hidden": return h("input", { type: "hidden", name: f.name, value: f.value });
    case "longtext": return wrap(h("textarea", { ...common, rows: Math.min(8, Math.max(3, Math.ceil(String(f.value || "").length / 60))), maxlength: f.max, value: f.value || "" }));
    case "number": return wrap(h("input", { ...common, type: "number", min: f.min, max: f.max, step: 1, inputmode: "numeric", value: f.value ?? "" }));
    case "money": return wrap(h("input", { ...common, type: "text", inputmode: "decimal", autocomplete: "off", value: f.value ?? "", onfocus: mark, onclick: mark })); // typing replaces the amount that stands there
    case "time": return wrap(h("input", { ...common, type: "datetime-local", value: f.value ? local(f.value) : "" }));
    case "clock": return wrap(h("input", { ...common, type: "time", value: f.value || "" }));
    case "secret": return wrap(h("input", { ...common, type: "password", autocomplete: "off", maxlength: f.max }));
    case "passphrase": return wrap(h("input", { ...common, type: "password", autocomplete: f.fresh ? "new-password" : "current-password" }), h("button.link.small", { type: "button", onclick: (e) => { const i = document.getElementById(id), show = i.type === "password"; i.type = show ? "text" : "password"; e.currentTarget.textContent = show ? "Hide it" : "Show it"; } }, "Show it"));
    case "address": return wrap(h("input", { ...common, type: "url", inputmode: "url", maxlength: f.max, value: f.value ?? "", autocomplete: "off", spellcheck: "false" }));
    case "link": return h("div.field", { "data-name": f.name, "data-type": f.type }, h("span.label", f.label), h("a.out", { href: safe(f.value), target: "_blank", rel: "noopener noreferrer" }, f.value, icon("external", 16)), h("input", { type: "hidden", name: f.name, value: f.value }));
    case "file": return wrap(h("input", { ...common, type: "file", accept: f.accept }));
    case "note": return h("div.field.signed", h("span.label", f.label), h("ul", f.value.map((x) => h("li", x))));
    case "bool": return h("div.field.check", { "data-name": f.name, "data-type": f.type }, h("div.option", h("input", { type: "checkbox", id, name: f.name, checked: !!f.value, required: f.required }), h("label", { for: id }, f.label)));
    case "choices": return group("checkbox", f.options, "cols");
    case "score": return h("fieldset.field.score", { "data-name": f.name, "data-type": f.type }, h("legend", f.label), h("div.scale", [1, 2, 3, 4, 5].map((n) => { const i = uid(); return h("span", h("input", { type: "radio", id: i, name: f.name, value: n, required: f.required, checked: f.value === n }), h("label", { for: i, title: ["Very poor", "Poor", "Fair", "Good", "Very good"][n - 1] }, n, h("span.sr", ` ${["very poor", "poor", "fair", "good", "very good"][n - 1]}`))); })));
    case "choice":
      if (f.options.length <= 6) return group("radio", f.options);
      return wrap(h("select", { ...common, value: f.value ?? "" }, !f.value && h("option", { value: "" }, "Choose"), f.options.map((o) => h("option", { value: o.value, disabled: !!o.disabled, selected: o.value === f.value }, o.why ? `${o.label} (${o.why})` : o.label))));
    default: return wrap(h("input", { ...common, type: "text", maxlength: f.max, value: f.value ?? "", autocomplete: "off", spellcheck: f.type === "text" ? "true" : "false" }));
  }
}
const local = (ms) => new Date(ms - new Date(ms).getTimezoneOffset() * 60000).toISOString().slice(0, 16);
export const safe = (u) => { try { const x = new URL(u); return /^https?:$/.test(x.protocol) ? x.href : "about:blank"; } catch { return "about:blank"; } };

/** What the person filled in, in the types the server expects. */
export function values(form) {
  const out = {};
  for (const w of $$("[data-name], input[type=hidden][name]", form)) {
    if (w.nodeName === "INPUT") { if (!w.closest("[data-name]")) out[w.name] = /^\d+$/.test(w.value) ? Number(w.value) : w.value; continue; }
    const n = w.dataset.name, t = w.dataset.type, c = $(`[name="${CSS.escape(n)}"]`, w);
    if (t === "file") continue; // a file is sent on its own, before the rest
    if (t === "choices") out[n] = $$("input:checked", w).map((x) => x.value);
    else if (t === "choice" && c?.type === "radio") { const x = $("input:checked", w); if (x) out[n] = x.value; } else if (t === "score") { const x = $("input:checked", w); if (x) out[n] = Number(x.value); } else if (t === "bool") out[n] = c.checked;
    else if (t === "number") { if (c.value !== "") out[n] = Number(c.value); } else if (t === "time") { if (c.value) out[n] = new Date(c.value).getTime(); } else if (c.value !== "" || ["longtext", "text", undefined].includes(t)) out[n] = c.value;
  }
  return out;
}

// actions ------------------------------------------------------------------------------------------------------
/** Do one thing on the server. After a lost answer the same request id is used again, so nothing happens twice. */
export async function run(name, body = {}, { spent = 0, id = newId(), quiet = false, label = "" } = {}) {
  for (let turn = 0; ; turn++) {
    try {
      const r = await call("POST", ws(`do/${name}`), { ...body, request_id: id, spent_ms: Math.round(spent) });
      const undo = r.undo && (() => run(r.undo.do, r.undo.args).catch((e) => toast(e.message, { tone: "bad" })));
      if (!quiet) toast(r.said || label || "Done.", { go: r.see, ...(undo && { undo, ms: 12000 }) });
      store.tell("acted");
      return r;
    } catch (e) {
      if (e.code === "step_up" && turn === 0 && (await askPhrase())) continue;
      if (e.code === "step_up") return null;
      if (e.code === "offline" && turn < 2) { await new Promise((k) => setTimeout(k, 600 * (turn + 1))); continue; }
      throw e;
    }
  }
}

/** Open the form of an action, or do it at once when it asks for nothing. Where that turns out to miss something, the form that asks for it opens in the same breath. Resolves with the answer, or null when the person changed their mind. */
export async function act(name, args = {}, { title, done, fields: preset = {}, intro, press } = {}) {
  let f, says = "";
  const get = () => read(`form/${name}?${new URLSearchParams(Object.fromEntries(Object.entries(args).filter(([, v]) => typeof v !== "object")))}`), known = () => f.fields.every((x) => x.type === "hidden" && x.name in args);
  try { f = await get(); } catch (e) { toast(e.message, { tone: "bad" }); return null; }
  if (!f.allowed) { toast(f.why, { tone: "bad" }); return null; }
  if (known() && !f.danger && !(f.passphrase && (store.session.stepup_until || 0) < store.now() + 5000)) {
    try { const r = await run(name, args); done?.(r); follow(r); return r; } catch (e) {
      says = e.message;
      try { if (e.detail?.field) f = await get(); } catch { /* what it said first counts */ }
      if (known()) { toast(says, { tone: "bad" }); return null; }
    }
  }
  const signs = f.fields.some((x) => x.name === "phrase"), stale = () => f.passphrase && (store.session.stepup_until || 0) < store.now() + 5000, needs = () => stale() && !signs;
  return new Promise((finish) => {
    const t0 = performance.now(), err = h("p.error", { role: "alert", hidden: !says }, says), ask = (l) => l.map((x) => field({ ...x, value: preset[x.name] ?? x.value }));
    let out = null, id = newId();
    const go = h("button.primary", { type: "submit", class: f.danger ? "danger" : "" }, press || (title && !f.fields.length ? title : f.label));
    const form = h("form.form", {
      onsubmit: async (e) => {
        e.preventDefault();
        if (go.disabled) return;
        go.disabled = true; err.hidden = true;
        try {
          if (stale()) await stepUp($(signs ? "input[name=phrase]" : "input[name=__phrase]", form).value); // typed once, it confirms the person and signs
          const v = values(form);
          delete v.__phrase;
          for (const i of $$("input[type=file]", form)) if (i.files[0]) v[i.name] = await send(i.files[0]);
          out = await run(name, { ...args, ...v }, { spent: performance.now() - t0, id, quiet: !!done });
          if (out === null) return;
          d.close();
          follow(out);
        } catch (x) {
          if (x.code !== "offline") id = newId();
          err.textContent = x.message; err.hidden = false;
          err.scrollIntoView({ block: "nearest" });
          touch("error", name);
        } finally { go.disabled = false; }
      },
    }, f.text && h("p.lead", f.text), intro, ask(f.fields.filter((x) => !x.more)), f.fields.some((x) => x.more) && h("details.more", h("summary", "More choices"), h("div.form", ask(f.fields.filter((x) => x.more)))), needs() && field({ name: "__phrase", label: "Your password", type: "passphrase", required: true, hint: "It is asked again for this kind of step." }), err,
    h("div.actions", go, h("button", { type: "button", onclick: () => d.close() }, "Cancel")));
    depend(form, f.fields);
    const d = dialog(title || f.label, form, { wide: f.fields.length > 9, onclose: () => { if (out === null) touch("abandoned", name, performance.now() - t0); else done?.(out); finish(out); } });
    ($("input:not([type=hidden]):not(:disabled), textarea, select", form) || go).focus();
  });
}

/** Where the answer leads: a page of the app, or an address outside. `off`: a person has just switched the app off, so silence is no fault. */
const follow = (r) => { if (r?.off) store.quit = true; if (r?.go) location.href = /^#\/[\w/-]+(\?[\w=&%.~+-]*)?$/.test(r.go) ? r.go : safe(r.go); };

/** A destination limits who may see the post. Choices that it does not allow are switched off, with the reason. */
function depend(form, fields) {
  const a = fields.find((f) => f.options?.some((o) => o.visibility)), v = fields.find((f) => f.name === "visibility");
  if (!a || !v) return;
  const apply = () => {
    const now = $(`[data-name="${a.name}"] input:checked`, form)?.value, ok = a.options.find((o) => o.value === now)?.visibility;
    for (const i of $$('[data-name="visibility"] input', form)) { i.disabled = !!ok && !ok.includes(i.value); i.closest(".option").classList.toggle("is-off", i.disabled); if (i.disabled) i.checked = false; }
  };
  form.addEventListener("change", apply);
  apply();
}

/** Why nothing can be pressed at this moment, or nothing when it can. */
export const barred = (perm) => (perm && !store.can(perm) ? `Your role is ${ROLE[store.me?.role] || "limited"}. Ask the owner.` : store.history ? "You are looking at the past. Go back to now first." : store.line === "offline" ? "The app does not answer right now." : "");

/** A button for an action. When it cannot be used it stays visible and says why. */
export function button(name, args, { label, of = "", cls = "", ic, why = "", perm, title, done, fields, press } = {}) {
  const no = why || barred(perm);
  return h("button", { type: "button", class: cls, "aria-disabled": no ? "true" : null, title: no || null, onclick: () => (no ? toast(no, { tone: "bad" }) : act(name, args, { title, done, fields, press })) }, ic && icon(ic, 18), label, of && h("span.sr", ` “${of}”`));
}
export const ROLE = { owner: "Owner", operator: "Operator", reviewer: "Reviewer", readonly: "Read-only", service: "Service" };
export { Refused };
