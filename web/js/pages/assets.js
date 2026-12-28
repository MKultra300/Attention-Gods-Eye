import { h } from "../dom.js";
import { badge, plural, stamp } from "../fmt.js";
import { button } from "../forms.js";
import { read } from "../net.js";
import { because, facts, head, out, wait } from "../parts.js";

const KIND = { voice: "Voice", art: "Drawings", font: "Typeface", music: "Music", image: "Pictures", data: "Data", model: "Model", sound: "Sound", map: "Map" };
const ORIGIN = { original: "Made here", licensed: "Licensed", public_domain: "Public domain", generated: "Generated here" };
const OK = { ok: ["May be used", "check", "out"], problem: ["May not be used", "warn", "failed"] };

export default {
  read: () => read("assets"),
  view(ctx) {
    const d = ctx.data;
    if (!d) return [head("Assets"), wait()];
    return [head("Assets", "Voices, pictures, music and typefaces, with the proof that we may use them. When a consent ends, every video that depends on it is frozen at once.", button("asset.add", {}, { label: "Add an asset", ic: "plus", perm: "rights.write" })),
      h("ul.stack", { key: "l" }, d.assets.map((a) => h("li.panel", { key: a.key }, h("div.row-top", h("h2.grow", a.title), badge(OK, a.problem ? "problem" : "ok")), a.problem && because(a.problem),
        h("div.pair", facts(["Kind", KIND[a.kind] || a.kind], ["Origin", ORIGIN[a.origin] || a.origin], ["Made by", a.creator], ["Used in", plural(a.used_in, "edition")]), facts(["Licence", a.licence_url ? out(a.licence_url, a.licence) : a.licence], ["Conditions", a.conditions], ["Where", a.territory === "*" ? "Everywhere" : a.territory], ["Must be named as", a.attribution], ["Told to viewers", a.disclosure], ["Ends", a.expires_at && stamp(a.expires_at)])),
        a.needs_consent ? h("p.sub", a.consent ? `Consent: ${a.consent.scope}. Kept at ${a.consent.evidence}.${a.consent.expires_at ? ` Ends ${stamp(a.consent.expires_at)}.` : ""}${a.consent.withdrawn_at ? ` Withdrawn ${stamp(a.consent.withdrawn_at)}.` : ""}` : "This is a real person’s voice or likeness. No signed agreement is recorded.") : null,
        h("div.actions", a.conditions && !a.confirmed && button("asset.confirm", { key: a.key }, { label: "Accept the conditions", perm: "rights.write" }), a.needs_consent && (!a.consent || a.consent.withdrawn_at) ? button("consent.give", { key: a.key }, { label: "Record a signed agreement", perm: "rights.write" }) : null, a.needs_consent && a.consent && !a.consent.withdrawn_at ? button("consent.withdraw", { key: a.key }, { label: "The person withdrew consent", perm: "recall.write" }) : null))))];
  },
};
