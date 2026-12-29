// A recording comes in: dropped anywhere in the app, or chosen from this computer. It starts to arrive at once, and a tick about the rights is all that is asked.
import { $, $$, h, icon } from "./dom.js";
import { bytes } from "./fmt.js";
import { dialog, field, run, toast } from "./forms.js";
import { go } from "./main.js";
import { read, send } from "./net.js";
import { store } from "./store.js";

export const ACCEPT = "video/*,audio/*,.mkv,.mts,.m2ts,.avi,.flac,.opus";

/** Ask for the tick while the files are on their way, then start listening. `hot` is the line of the page Viral that the file belongs to. */
export async function take(files, { hot = "", credit: maker = "" } = {}) {
  const list = [...files].filter((f) => f.size || f.type);
  if (!list.length || $("dialog.taking")) return;
  let f;
  try { f = await read("form/film.add"); } catch (e) { toast(e.message, { tone: "bad" }); return; }
  if (!f.allowed) { toast(f.why, { tone: "bad" }); return; }
  const stop = new AbortController(), ask = Object.fromEntries(f.fields.map((x) => [x.name, x])), err = h("p.error", { role: "alert", hidden: true });
  const rows = list.map((file) => {
    const bar = h("progress", { max: 1, value: 0, "aria-label": `${file.name} is arriving` }), note = h("span.sub", bytes(file.size));
    return { file, bar, note, up: null, here: false, done: false, el: h("li", { "data-role": "file" }, icon("clips"), h("div.grow", h("strong", file.name), bar, note)) };
  });
  const many = rows.length > 1, start = h("button.primary", { type: "submit" }, many ? `Make clips from ${rows.length} recordings` : "Make clips");
  const form = h("form.form", { onsubmit: begin }, h("ul.arriving", rows.map((r) => r.el)), field(ask.mine), field({ ...ask.credit, value: maker }), err, h("div.actions", start, h("button", { type: "button", onclick: () => d.close() }, "Cancel")));
  const d = dialog(many ? `${rows.length} recordings` : "Make clips from this recording", form, { onclose: () => stop.abort(), label: "this dialog" });
  d.classList.add("taking");
  $("input[name=mine]", form).focus();

  async function begin(e) {
    e.preventDefault();
    if (start.disabled) return;
    start.disabled = true;
    err.hidden = true;
    const mine = $("input[name=mine]", form).checked, credit = $("input[name=credit]", form).value;
    let said = "", why = "";
    for (const r of rows.filter((x) => !x.done)) {
      start.textContent = r.here ? "Starting…" : "Waiting for the file…";
      try {
        const out = await run("film.add", { upload: await (r.up ||= arrive(r)), name: r.file.name, mine, credit, ...(hot && { hot }) }, { quiet: true });
        if (!out) break;
        r.done = true;
        said = out.said;
      } catch (x) {
        if (x.code === "aborted") return;
        why = many ? `${r.file.name}: ${x.message}` : x.message;
        if (!r.here || ["not_found", "offline"].includes(x.code)) { r.up = null; r.here = false; } // it has to be sent again
      }
    }
    if (rows.every((r) => r.done)) {
      d.close();
      go("clips");
      toast(many ? "The app is listening to all of them. The best moments are finished first." : said);
      return;
    }
    err.textContent = why;
    err.hidden = !why;
    start.textContent = "Try again";
    start.disabled = false;
  }

  async function arrive(r) {
    const free = await read("clips").then((x) => x.free, () => null), needs = bytes(r.file.size);
    if (free != null && free < r.file.size + 6e8) throw Object.assign(new Error(`This computer has too little free space. The recording needs ${needs} and ${bytes(free)} are left.`), { code: "space" });
    const id = await send(r.file, { to: "film", stop: stop.signal, on: (x) => { r.bar.value = x; r.note.textContent = `${Math.round(x * 100)} % of ${needs}`; } });
    r.here = true;
    r.bar.value = 1;
    r.note.textContent = `${needs}, arrived`;
    return id;
  }

  for (const r of rows) { // one after the other, while the tick is being read
    r.up = arrive(r);
    try { await r.up; } catch (e) {
      if (e.code === "aborted") return;
      r.note.textContent = e.message;
      r.note.classList.add("error");
    }
  }
}

/** A link or a film that was copied somewhere else can be pasted anywhere in the app, without looking for a box. */
export function pasting() {
  addEventListener("paste", async (e) => {
    if (!store.session?.signed_in || $("dialog[open]") || e.target.closest?.("input, textarea, select")) return;
    const files = [...(e.clipboardData?.files || [])].filter((f) => /^(video|audio)\//.test(f.type)), text = (e.clipboardData?.getData("text") || "").trim();
    if (files.length) { e.preventDefault(); take(files); return; }
    if (!/https?:\/\/\S+\.\S+/i.test(text) || !store.can("story.write")) return;
    e.preventDefault();
    try { const r = await run("viral.look", { text }); if (r?.go) go(r.go.slice(2)); } catch (x) { toast(x.message, { tone: "bad" }); }
  });
}

/** A file that is dropped on the app belongs to the app. Without this the browser would leave the app and open the film itself. */
export function dropping() {
  const veil = h("div.veil", { hidden: true, "aria-hidden": "true" }, h("div", icon("clips", 44), h("strong", "Drop it anywhere"), h("span", "The app finds the best moments and finishes them for the phone.")));
  let timer = 0;
  const films = (e) => [...(e.dataTransfer?.types || [])].includes("Files") && !e.target.closest?.("input[type=file]"), free = () => store.session?.signed_in && !$$("dialog[open]").length;
  const off = () => { clearTimeout(timer); veil.hidden = true; };
  document.body.append(veil);
  addEventListener("dragover", (e) => {
    if (!films(e)) return;
    e.preventDefault();
    if (!free()) return;
    veil.hidden = false;
    clearTimeout(timer);
    timer = setTimeout(off, 500);
  });
  addEventListener("drop", (e) => {
    if (!films(e)) return;
    e.preventDefault();
    off();
    if (free()) take(e.dataTransfer.files);
  });
}
