// Before the workspace: the first start of a new installation, and signing in.
import { $, h, icon } from "./dom.js";
import { field, toast, values } from "./forms.js";
import { call } from "./net.js";
import { store } from "./store.js";
import { NAME } from "./brand.js";

const brand = () => h("p.brand", h("img", { src: "/icon.svg", width: 34, height: 34, alt: "" }), NAME);
let sending = false, problem = "", fresh = true;

export function door(done) {
  const setup = store.session?.setup;
  return h("main.lone#main", { key: setup ? "setup" : "in", tabindex: "-1" }, brand(), setup ? first(done) : enter(done));
}

function form(fields, path, label, done, extra) {
  return h("form.form", {
    keep: path,
    onsubmit: async (e) => {
      e.preventDefault();
      if (sending) return;
      const f = e.currentTarget, b = $("button.primary", f), out = $(".error", f);
      sending = true; b.disabled = true; out.hidden = true;
      try {
        await call("POST", path, { ...values(f), ...(extra ? extra() : {}) });
        await done();
      } catch (x) {
        out.textContent = x.message; out.hidden = false;
        ($(`[name="${x.detail?.field}"]`, f) || $("input[type=password]", f) || $("input", f)).focus();
      } finally { sending = false; b.disabled = false; }
    },
  }, fields.map(field), h("p.error", { role: "alert", hidden: true }, problem), h("div.actions", h("button.primary", { type: "submit" }, label)));
}

function enter(done) {
  return [h("h1", "Sign in"),
    form([{ name: "login", label: "Sign-in name", type: "text", required: true, max: 60 }, { name: "phrase", label: "Passphrase", type: "passphrase", required: true }], "/api/login", "Sign in", done),
    h("p.sub", "Publishing can be stopped without signing in, on the computer that runs the app: ", h("a", { href: "/recovery" }, "open the recovery page"), ".")];
}

function first(done) {
  const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  return [h("h1", "Set up your media desk"),
    h("p", "You become the owner. Only the owner connects channels, sets spending limits and allows publishing. Everything starts switched off: nothing is posted and nothing is spent until you decide it."),
    form([
      { name: "workspace", label: "Name of your workspace", type: "text", required: true, max: 60, hint: "For example the name of your channel." },
      { name: "name", label: "Your name", type: "text", required: true, max: 60 },
      { name: "login", label: "Sign-in name", type: "text", required: true, max: 60, hint: "Short and without spaces. It stays on this computer." },
      { name: "phrase", label: "Passphrase", type: "passphrase", required: true, fresh: true, hint: "At least 12 characters. Four or five random words are easy to remember and hard to guess." },
      { name: "again", label: "The passphrase once more", type: "passphrase", required: true, fresh: true },
    ], "/api/setup", "Create the workspace", done, () => ({ tz })),
    h("p.sub", `Times are shown in ${tz.replaceAll("_", " ")}. You can change that later.`),
    h("details", h("summary", "I have a backup from another computer"), h("p", "Do not set up a new workspace. Open the recovery page and choose the backup folder there. Your stories, permissions and history come back, and publishing stays off until you have checked them. ", h("a", { href: "/recovery" }, "Open the recovery page"), "."))];
}
export { icon, toast, fresh };
