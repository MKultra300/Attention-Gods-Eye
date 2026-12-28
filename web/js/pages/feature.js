import { h, icon } from "../dom.js";
import { box, shut, watch } from "../box.js";
import { head } from "../parts.js";
import { store } from "../store.js";

export default {
  view(ctx) {
    const f = (store.state.features || []).find((x) => x.key === ctx.arg[0]);
    if (!f) return [head("This feature is not here"), h("div.empty", { key: "e" }, h("p", "It was switched off or removed, or it is open to other people only."), h("a.btn", { href: "#/changes" }, "See all features"))];
    if (store.history) return [head(f.title), h("p", { key: "p" }, "Added features show the present only. Go back to now to use this one.")];
    return [head(f.title, f.help, f.trial && h("span.badge.t-review", icon("eye", 16), "Your private trial"), h("a.btn", { href: `#/changes/${f.change || ""}` }, icon("change", 18), "Version and undo")),
      h("div.withfilm", { key: "w" }, f.page ? box(f) : h("div.empty", { key: "n" }, h("p", "This feature has no page. It works in the background.")), watch(ctx))];
  },
  leave: shut,
};
