// Talking to the server. Every write says who and which device; every page has one live line to the server.
import { store } from "./store.js";

export class Refused extends Error {
  constructor(status, body) {
    super(body?.message || "The app did not answer.");
    this.status = status; this.code = body?.error || ""; this.detail = body?.detail;
  }
}
const device = () => {
  let d = localStorage.getItem("attn:device");
  if (!d) {
    const u = navigator.userAgent, os = /iPhone|iPad/.test(u) ? "iPhone or iPad" : /Android/.test(u) ? "Android" : /Mac/.test(u) ? "Mac" : /Windows/.test(u) ? "Windows" : "Linux";
    d = `${os} ${Math.random().toString(36).slice(2, 6)}`;
    localStorage.setItem("attn:device", d);
  }
  return d;
};
export const thisDevice = device();

export async function call(method, path, body, { timeout = 30000 } = {}) {
  const c = new AbortController(), t = setTimeout(() => c.abort(), timeout);
  let r;
  try {
    r = await fetch(path, {
      method, signal: c.signal, credentials: "same-origin", cache: "no-store",
      headers: { "X-Device": thisDevice, ...(method === "GET" ? {} : { "Content-Type": "application/json", "X-Attn-Token": store.session?.csrf || "" }) },
      body: method === "GET" ? undefined : JSON.stringify(body || {}),
    });
  } catch {
    throw new Refused(0, { message: "The app does not answer. Nothing is confirmed.", error: "offline" });
  } finally { clearTimeout(t); }
  let j = null;
  try { j = await r.json(); } catch { /* an empty or broken answer is reported below */ }
  if (!r.ok) {
    if (j?.error === "signed_out" && store.session?.signed_in) store.signedOut();
    throw new Refused(r.status, j || { message: `The app answered with an error (${r.status}).` });
  }
  return j;
}
/** One file, sent as it is. The answer names it, and only the person who sent it can use that name. `on` hears how much of it has arrived, `stop` ends it. */
export function send(file, { to = "upload", on, stop } = {}) {
  return new Promise((ok, no) => {
    const x = new XMLHttpRequest(), gone = () => no(new Refused(0, { message: "Stopped.", error: "aborted" }));
    if (stop?.aborted) return gone();
    x.open("POST", ws(to));
    for (const [k, v] of Object.entries({ "X-Device": thisDevice, "Content-Type": "application/octet-stream", "X-Attn-Token": store.session?.csrf || "" })) x.setRequestHeader(k, v);
    x.responseType = "json";
    x.upload.onprogress = (e) => on?.(e.total ? e.loaded / e.total : 0);
    x.onload = () => (x.status === 200 && x.response ? ok(x.response.upload) : no(new Refused(x.status, x.response || { message: `The app answered with an error (${x.status}).` })));
    x.onerror = () => no(new Refused(0, { message: "The file did not arrive. The app does not answer.", error: "offline" }));
    x.onabort = gone;
    stop?.addEventListener("abort", () => x.abort());
    x.send(file);
  });
}
export const get = (p) => call("GET", p);
export const ws = (p) => `/api/w/${store.ws}/${p}`;
export const read = (p) => get(ws(p));
export const newId = () => crypto.randomUUID ? crypto.randomUUID() : [...crypto.getRandomValues(new Uint8Array(16))].map((x) => x.toString(16).padStart(2, "0")).join("");
export const touch = (kind, ref = "", spent = 0) => { if (store.ws && store.line !== "offline") call("POST", ws("touch"), { kind, ref, spent_ms: Math.round(spent) }).catch(() => {}); };

/** One live line. It reports what it knows about itself, because an old picture that looks live is worse than none. */
export class Line {
  constructor(on) { this.on = on; this.es = null; this.last = 0; this.cursor = 0; this.tries = 0; }

  open(cursor) {
    this.close();
    this.cursor = cursor;
    this.es = new EventSource(ws(`events?after=${cursor}`));
    const ok = (e) => { this.last = Date.now(); this.tries = 0; if (e?.lastEventId) this.cursor = Number(e.lastEventId) || this.cursor; };
    this.es.addEventListener("hello", (e) => { ok(e); this.on("live", JSON.parse(e.data)); });
    this.es.addEventListener("beat", (e) => { ok(e); this.on("beat", JSON.parse(e.data)); });
    this.es.addEventListener("change", (e) => { ok(e); this.on("change", JSON.parse(e.data)); });
    this.es.addEventListener("resync", (e) => { ok(e); this.on("resync"); });
    this.es.addEventListener("signed_out", () => { this.close(); store.signedOut(); });
    this.es.onerror = () => { this.on("lost"); if (this.es?.readyState === 2) this.again(); };
    this.watch = setInterval(() => { if (this.last && Date.now() - this.last > 13000) { this.on("lost"); this.again(); } }, 2000);
  }

  again() {
    this.close();
    const wait = Math.min(8000, 500 * 2 ** this.tries++);
    this.timer = setTimeout(() => this.on("reopen"), wait);
  }

  close() { this.es?.close(); this.es = null; clearInterval(this.watch); clearTimeout(this.timer); }
}
