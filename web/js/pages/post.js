// Post: what went out, and videos of your own that wait for one yes.
import { read } from "../net.js";
import { head, wait } from "../parts.js";
import { asked, down, drawn, panel, posted, rest, show } from "../post.js";
import { book, lines, taste } from "../share.js";

export default {
  read: () => read("post"),
  enter(ctx) { if (ctx.arg[0]) show(ctx.arg[0]); },
  view(ctx) {
    const d = ctx.data, top = head("Post", "What you shared, and videos of your own that wait for you.");
    if (!d) return [top, wait()];
    const own = d.clips.length > 0 || d.making > 0 || !(d.shared.length || d.lines.length); // with nothing at all it says where to begin
    return [top, own && panel(d, ctx), asked(d), down(d), book(d), lines(d), posted(d), taste(d)];
  },
  drawn,
  leave: rest,
};
