// One shared memory for all screens: what the server confirmed, and what this person selected.
// The 2D board, the globe and the side panel all read it, so they cannot show different things.

const KEEP = ["sel", "filter", "at", "view", "window"];

class Store {
  session = null; ws = null; state = null; moments = [];
  line = "connecting"; quit = false; seen = 0; shift = 0;
  sel = null; filter = { market: "*", state: "*", q: "" }; at = null; view = "board"; window = "day";
  subs = new Set(); stops = []; ask = 0;

  on(f) { this.subs.add(f); return () => this.subs.delete(f); }
  tell(why) { for (const f of [...this.subs]) f(why); }
  now() { return Date.now() + this.shift; }
  can(p) { return !!this.session?.workspaces?.find((w) => w.id === this.ws)?.can.includes(p); }
  get me() { return this.session?.workspaces?.find((w) => w.id === this.ws); }
  get history() { return this.at != null; }

  restore(ws) {
    this.ws = ws; this.state = null; this.moments = [];
    this.sel = null; this.filter = { market: "*", state: "*", q: "" }; this.at = null; this.window = "day";
    try { for (const [k, v] of Object.entries(JSON.parse(localStorage.getItem(`attn:${ws}`) || "{}"))) if (KEEP.includes(k)) this[k] = v; } catch { /* a damaged memory is simply not used */ }
    localStorage.setItem("attn:ws", ws);
  }
  keep() { if (this.ws) localStorage.setItem(`attn:${this.ws}`, JSON.stringify(Object.fromEntries(KEEP.map((k) => [k, this[k]])))); }

  /** A new picture from the server. A film that got a new version stays picked: the new one takes its place. */
  take(s) {
    this.state = s;
    this.shift = s.now - Date.now();
    if (s.me && this.me) Object.assign(this.me, s.me); // what this person may do and which languages they read can change while the page is open
    const x = this.sel?.kind === "edition" && !this.edition(this.sel.id) && this.editions().find((e) => e.was?.includes(this.sel.id));
    if (x) { this.sel = { kind: "edition", id: x.id }; this.keep(); }
  }

  /** A change made by the person: selection, filter or time. Other windows of the same browser follow. */
  put(patch, why = "pick") {
    Object.assign(this, patch);
    this.keep();
    this.tell(why);
  }
  pick(kind, id) { this.put({ sel: kind ? { kind, id } : null }); }

  signedOut() {
    this.session = { ...this.session, signed_in: false };
    this.state = null;
    this.tell("signed_out");
  }

  // lookups ------------------------------------------------------------------------------------------
  stories() { return this.state?.stories || []; }
  editions() { return [...this.stories().flatMap((s) => Object.values(s.editions)), ...(this.state?.clips || [])]; }
  edition(id) { return this.editions().find((e) => e.id === id); }
  story(id) { return this.stories().find((s) => s.id === id); }
  account(id) { return this.state?.accounts.find((a) => a.id === id); }
  op(id) { return this.state?.ops.find((o) => o.id === id); }
  source(key) { return this.state?.sources.find((s) => s.key === key); }

  /** The part of the picture that passes the filters. Both views use this and nothing else. */
  shown() {
    const f = this.filter, q = f.q.trim().toLowerCase();
    return this.stories().filter((s) => {
      const eds = Object.values(s.editions);
      if (q && !`${s.title} ${s.kind} ${eds.map((e) => e.title).join(" ")}`.toLowerCase().includes(q)) return false;
      if (f.market !== "*" && !eds.some((e) => e.market === f.market) && f.state !== "*") return false;
      if (f.state !== "*" && !eds.some((e) => e.state === f.state && (f.market === "*" || e.market === f.market))) return false;
      return true;
    });
  }

  /** What stands still, grouped by its reason, the one that stops most first. */
  causes() {
    const st = this.state, by = new Map(), at = (text, kind) => { if (!by.has(text)) by.set(text, { id: text, text, kind, editions: [], stories: [] }); return by.get(text); };
    if (!st) return [];
    for (const s of st.stories) {
      if (s.state === "held") at(s.why || "On hold", "story").stories.push(s);
      for (const e of Object.values(s.editions)) if (e.state === "held" || e.state === "failed") at(e.why || s.why || "On hold", "edition").editions.push(e);
    }
    for (const x of st.sources) if (["stale", "offline"].includes(x.health)) { const c = at(`${x.name}: ${x.why}`, "source"); c.source = x.key; for (const s of st.stories) if ((s.sources || []).includes(x.key) && s.state === "held") c.stories.push(s); }
    for (const a of st.accounts) if (st.stop.scopes[`ch:${a.id}`]?.stopped) { const c = at(`${a.label} is paused`, "account"); c.account = a.id; for (const o of st.ops) if (o.account === a.id && ["planned", "held"].includes(o.state)) { const e = this.edition(o.edition); if (e && !c.editions.includes(e)) c.editions.push(e); } }
    return [...by.values()].sort((a, b) => b.editions.length - a.editions.length || b.stories.length - a.stories.length);
  }

  /** Everything that belongs together with the selection: its story, languages, sources, destinations and deliveries. */
  related() {
    const r = { stories: new Set(), editions: new Set(), accounts: new Set(), sources: new Set(), ops: new Set(), markets: new Set() }, s = this.sel;
    if (!s || !this.state) return null;
    const ops = this.state.ops;
    const edition = (e) => { r.editions.add(e.id); r.stories.add(e.story); r.markets.add(e.market); ops.filter((o) => o.edition === e.id).forEach((o) => { r.ops.add(o.id); r.accounts.add(o.account); }); };
    const story = (x, down = true) => { r.stories.add(x.id); (x.sources || []).forEach((k) => r.sources.add(k)); if (down) Object.values(x.editions).forEach(edition); };
    if (s.kind === "story") { const x = this.story(s.id); if (x) story(x); }
    else if (s.kind === "edition") { const e = this.edition(s.id); if (e) { edition(e); const x = this.story(e.story); if (x) story(x, false); } }
    else if (s.kind === "source") { r.sources.add(s.id); this.stories().filter((x) => (x.sources || []).includes(s.id)).forEach((x) => story(x)); }
    else if (s.kind === "account") { r.accounts.add(s.id); ops.filter((o) => o.account === s.id).forEach((o) => { r.ops.add(o.id); const e = this.edition(o.edition); if (e) { r.editions.add(e.id); r.stories.add(e.story); r.markets.add(e.market); } }); }
    else if (s.kind === "cause") { const c = this.causes().find((x) => x.id === s.id); c?.editions.forEach((e) => { edition(e); const x = this.story(e.story); if (x) story(x, false); }); c?.stories.forEach((x) => story(x, false)); if (c?.source) r.sources.add(c.source); if (c?.account) r.accounts.add(c.account); }
    else if (s.kind === "market") { r.markets.add(s.id); this.editions().filter((e) => e.market === s.id).forEach((e) => { edition(e); const x = this.story(e.story); if (x) story(x, false); }); }
    return r;
  }
}
export const store = new Store();
window.addEventListener("storage", (e) => {
  if (e.key !== `attn:${store.ws}` || !e.newValue) return;
  try { const v = JSON.parse(e.newValue); for (const k of KEEP) if (k in v) store[k] = v[k]; store.tell("pick"); } catch { /* ignore */ }
});
