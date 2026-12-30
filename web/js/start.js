// Before the workspace: the first start of a new installation, and signing in.
import { $, h } from "./dom.js";
import { field, values } from "./forms.js";
import { call } from "./net.js";
import { Holder } from "./scene.js";
import { store } from "./store.js";
import { NAME } from "./brand.js";

const brand = () => h("p.brand", h("img", { src: "/icon.svg", width: 48, height: 48, alt: "" }), NAME);
const eye = new Holder();
let sending = false, problem = "", seen = null;

export function door(done) {
  if (!store.session) return h("main.lone#main", { key: "wait", tabindex: "-1", "aria-busy": "true" }); // which page it is depends on the first answer
  const setup = store.session.setup;
  return h("main.lone.door.opening#main", { key: setup ? "setup" : "in", tabindex: "-1" }, h("div.stage.look#look", { key: "look", keep: "look", "aria-hidden": "true" }), h("div.col", { key: "col" }, brand(), setup ? first(done) : enter(done)));
}

/** The app looks at you: the Earth as the Sun lights it now, turned to where you are. */
async function look() {
  const root = $("#look"), lon = -new Date().getTimezoneOffset() / 4;
  if (!root?.offsetHeight) return;
  if (!(await eye.at(root, { pin: () => null, still: true, lost: () => { root.hidden = true; } }, false))) { if (!root.isConnected) look(); return; } // the page was built anew meanwhile
  if (eye.plain) { eye.close(); root.hidden = true; return; } // without 3D the page is as useful, only plainer
  eye.stage.lon = lon - 50; eye.stage.lat = 16;
  eye.stage.update({ now: store.now(), markets: [], sources: [], links: [], label: "" });
  eye.stage.to(16, lon);
}

/** On the sign-in page there is one thing to do, so the cursor stands in the field already. */
export function cursor() {
  look();
  const f = $("#main form");
  if (!f || f === seen) return;
  seen = f;
  if (!store.session.setup) $("input", f).focus();
}

function form(fields, path, label, done, extra) {
  return h("form.form", {
    keep: path + fields.length,
    onsubmit: async (e) => {
      e.preventDefault();
      if (sending) return;
      const f = e.currentTarget, b = $("button.primary", f), out = $(".error", f);
      sending = true; b.disabled = true; out.hidden = true;
      try {
        await call("POST", path, { ...values(f), ...extra });
        problem = "";
        await done();
        eye.close();
      } catch (x) {
        const at = $(`[name="${x.detail?.field}"]`, f);
        if (x.detail?.field === "login" && !at) { problem = x.message; store.session.one = false; store.tell("door"); return; } // somebody was added while this page stood open
        out.textContent = x.message; out.hidden = false;
        (at || $("[name=phrase]", f)).focus();
      } finally { sending = false; b.disabled = false; }
    },
  }, fields.map(field), h("p.error", { role: "alert", hidden: !problem }, problem), h("div.actions", h("button.primary.huge", { type: "submit" }, label)));
}

function enter(done) {
  const name = { name: "login", label: "Your name", type: "text", required: true, max: 80 }, key = { name: "phrase", label: "Your password", type: "passphrase", required: true };
  return [h("h1", "Sign in"), form(store.session.one ? [key] : [name, key], "/api/login", "Sign in", done),
    h("p.sub", "Publishing can be stopped without signing in, on the computer that runs the app: ", h("a", { href: "/recovery" }, "open the recovery page"), ".")];
}

function first(done) {
  return [h("h1", "Welcome"),
    h("p.lead", "Everything stays on this computer. Nothing is posted and nothing is spent until you say so."),
    form([
      { name: "name", label: "Your name", type: "text", required: true, max: 60 },
      { name: "phrase", label: "Choose a password", type: "passphrase", required: true, fresh: true, hint: "At least 12 characters, for example four words. Write it down: nobody can look it up for you." },
    ], "/api/setup", "Start", done, { tz: Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC" }),
    h("details", h("summary", "I have a backup from another computer"), h("p", "Then do not start here. Open the recovery page and choose the backup folder there. Your stories, permissions and history come back, and publishing stays off until you have checked them. ", h("a", { href: "/recovery" }, "Open the recovery page"), "."))];
}
