// Post: what is finished waits here, one after the other, with exactly one next step.
import { read } from "../net.js";
import { head, wait } from "../parts.js";
import { asked, down, drawn, panel, posted, rest, show } from "../post.js";

export default {
  read: () => read("post"),
  enter(ctx) { if (ctx.arg[0]) show(ctx.arg[0]); },
  view(ctx) {
    const d = ctx.data, top = head("Post", "Watch it and press Post. You say yes once, and each network takes one more press.");
    return d ? [top, panel(d, ctx), asked(d), down(d), posted(d)] : [top, wait()];
  },
  drawn,
  leave: rest,
};
