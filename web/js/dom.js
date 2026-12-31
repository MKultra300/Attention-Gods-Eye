// Building and updating the page. Text is always set as text, never as markup, so nothing that was read from outside can become code.

const SVG = "http://www.w3.org/2000/svg";
const PROPS = new Set(["value", "checked", "disabled", "selected", "open", "indeterminate", "muted", "currentTime"]);

// A picture or a film begins to load as soon as it has an address, even one that is thrown away a moment later because nothing changed.
// So it gets its address when it stands on the page.
const LATE = new Set(["src", "poster"]), MEDIA = "img, video, audio";
function later(el, k, v) {
  if (!el._late) queueMicrotask(() => arrive(el));
  (el._late ||= {})[k] = v;
}
function arrive(el) {
  if (!el._late || !el.isConnected) return;
  for (const [k, v] of Object.entries(el._late)) el.setAttribute(k, v);
  el._late = null;
}
const arrived = (n) => { if (n.nodeType === 1) for (const x of [n, ...n.querySelectorAll(MEDIA)]) arrive(x); };

function relay(e) {
  const f = this._on && this._on[e.type];
  if (f) f.call(this, e);
}

/** h("button.primary#go", {onclick, title}, "Go") */
export function h(sel, props, ...kids) {
  const [tag, ...rest] = sel.split(/(?=[.#])/);
  const svg = tag.startsWith("svg:") ? tag.slice(4) : null;
  const el = svg ? document.createElementNS(SVG, svg) : document.createElement(tag || "div");
  for (const r of rest) r[0] === "." ? el.classList.add(r.slice(1)) : (el.id = r.slice(1));
  if (props != null && (props.nodeType || typeof props !== "object" || Array.isArray(props))) { kids.unshift(props); props = null; }
  for (const [k, v] of Object.entries(props || {})) set(el, k, v);
  add(el, kids);
  if (tag === "select" && props && "value" in props) el.value = props.value;
  return el;
}

function set(el, k, v) {
  if (v == null || v === false) { if (PROPS.has(k)) el[k] = k === "value" ? "" : false; return; }
  if (k.startsWith("on")) {
    (el._on ||= {})[k.slice(2)] = v;
    el.addEventListener(k.slice(2), relay);
  } else if (k === "class") v.split(" ").filter(Boolean).forEach((c) => el.classList.add(c));
  else if (k === "css") for (const [p, x] of Object.entries(v)) p.startsWith("--") ? el.style.setProperty(p, x) : (el.style[p] = x);
  else if (k === "key") el._key = String(v);
  else if (k === "keep") el._keep = v;
  else if (PROPS.has(k)) { el[k] = v; if (k === "checked" || k === "open" || k === "disabled") el.toggleAttribute(k, !!v); }
  else if (LATE.has(k) && el.matches(MEDIA)) later(el, k, String(v));
  else el.setAttribute(k, v === true ? "" : String(v));
}

function add(el, kids) {
  for (const k of kids) {
    if (k == null || k === false || k === true) continue;
    if (Array.isArray(k)) add(el, k);
    else el.append(k.nodeType ? k : document.createTextNode(String(k)));
  }
}

/** Turn the old tree into the new one and touch only what differs, so focus, scrolling and a playing video survive an update. */
export function morph(a, b) {
  if (a._keep && a._keep === b._keep) return a;
  if (a.nodeType !== b.nodeType || a.nodeName !== b.nodeName || a._key !== b._key || a.type !== b.type) { a.replaceWith(b); arrived(b); return b; }
  if (a.nodeType === 3) { if (a.data !== b.data) a.data = b.data; return a; }
  const late = b._late || {};
  for (const { name } of [...a.attributes]) if (!b.hasAttribute(name) && !(name in late) && !(name === "open" && a.nodeName === "DETAILS")) a.removeAttribute(name);
  for (const { name, value } of [...b.attributes]) if (a.getAttribute(name) !== value && !(name === "open" && a.nodeName === "DETAILS")) name === "style" ? (a.style.cssText = value) : a.setAttribute(name, value); // the rules of the page let no style in as text
  for (const [k, v] of Object.entries(late)) if (a._late) a._late[k] = v; else if (a.getAttribute(k) !== v) a.setAttribute(k, v);
  for (const t of Object.keys(b._on || {})) if (!a._on || !a._on[t]) a.addEventListener(t, relay);
  a._on = b._on;
  if (a !== document.activeElement && "value" in b && /^(INPUT|SELECT|TEXTAREA)$/.test(a.nodeName) && a.value !== b.value) a.value = b.value;
  if ("checked" in b && a.checked !== b.checked) a.checked = b.checked;
  if ("disabled" in b && a.disabled !== b.disabled) a.disabled = b.disabled;
  kidsOf(a, [...b.childNodes]);
  return a;
}

function kidsOf(a, next) {
  // What stays is never moved: a moved element loses the focus and the pointer. So what is gone goes first, and what stands in the way after it.
  const stays = new Set(next.map((n) => n._key).filter(Boolean));
  for (const n of [...a.childNodes]) if (n._key && !stays.has(n._key)) n.remove();
  const keyed = new Map([...a.childNodes].filter((n) => n._key).map((n) => [n._key, n]));
  let at = a.firstChild;
  for (const n of next) {
    let old = at;
    while (old && !(n._key ? old._key === n._key : !old._key && old.nodeName === n.nodeName)) old = old._key ? null : old.nextSibling; // never past one with a key
    if (old) { while (at !== old) { const x = at; at = at.nextSibling; x.remove(); } at = at.nextSibling; }
    else { old = n._key && keyed.get(n._key); a.insertBefore(old || n, at); if (!old) arrived(n); }
    if (old) morph(old, n);
  }
  while (at) { const x = at; at = at.nextSibling; x.remove(); }
}

export function fill(el, ...kids) {
  const t = el.cloneNode(false);
  t._on = el._on; t._key = el._key;
  add(t, kids);
  kidsOf(el, [...t.childNodes]);
  return el;
}

export const $ = (q, el = document) => el.querySelector(q);
export const $$ = (q, el = document) => [...el.querySelectorAll(q)];

// icons ----------------------------------------------------------------------------------------------------
const P = {
  home: "M4 11.5 12 5l8 6.5M6.5 10v9h11v-9M10 19v-5h4v5",
  inbox: "M4 13.5 6.5 5h11L20 13.5V19H4zM4 13.5h4.5l1.5 2.5h4l1.5-2.5H20",
  board: "M4 5h16v14H4zM4 10h16M9.5 5v14M15 10v9",
  globe: "M12 3.5a8.5 8.5 0 1 0 0 17 8.5 8.5 0 0 0 0-17zM3.8 12h16.4M12 3.5c-5 4.6-5 12.4 0 17M12 3.500c5 4.6 5 12.4 0 17",
  clips: "M7 4h10v16H7zM7 8h10M7 16h10M4 6.500v3M4 14.500v3M20 6.500v3M20 14.500v3",
  viral: "M12.500 3c.8 3.200 4.500 5.300 4.500 10a5 5 0 0 1-10 0c0-1.700.6-3 1.600-4.100.4 1.200 1 1.900 1.900 2.200C10.200 8.300 10.700 5.300 12.500 3zM10.400 16.200a1.900 1.900 0 0 0 3.200-1.400",
  rising: "M4 18 10 11l4 3.500L20 6M15.5 6H20v4.5",
  send: "M4 12 20 5l-5 15-3.5-6.500zM11.5 13.5 20 5",
  money: "M4 7h16v10H4zM12 9.700a2.3 2.3 0 1 0 0 4.6 2.3 2.3 0 0 0 0-4.600M7 9.500v5M17 9.500v5",
  destination: "M12 20.500s6.5-6 6.5-10.500a6.5 6.5 0 1 0-13 0c0 4.5 6.5 10.5 6.5 10.500zM12 12.300a2.3 2.3 0 1 0 0-4.6 2.3 2.3 0 0 0 0 4.6",
  source: "M5 19a14 14 0 0 1 14-14M5 19a9 9 0 0 1 9-9M5 19a4 4 0 0 1 4-4M5 19h.01",
  rights: "M7 4h8l3 3v13H7zM15 4v3h3M10 11h5M10 14h5M10 17h3",
  asset: "M4 6h16v12H4zM4 15l4.5-4 4 3.5 3-2.5 4.5 4M15.5 9.500h.01",
  people: "M9 11.500a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM3.5 19c.4-3 2.7-4.5 5.5-4.500s5.1 1.5 5.5 4.500M16 11a2.5 2.5 0 1 0-1-4.800M16.5 14.300c2.2.2 3.7 1.7 4 4.2",
  flow: "M4 5h6v5H4zM14 14h6v5h-6zM7 10v6.500h7M14 5h6v5h-6zM10 7.500h4",
  change: "M5 8h11l-3-3M19 16H8l3 3",
  added: "M5 5h5.5v5.500H5zM5 13.500h5.5V19H5zM13.5 13.500H19V19h-5.500zM16.2 5v5.500M13.5 7.800H19",
  checks: "M4.5 7l1.5 1.500L8.5 6M4.5 13l1.5 1.500L8.5 12M4.5 19l1.5 1.500L8.5 18M12 7.500h8M12 13.500h8M12 19.500h8",
  health: "M3.5 12.500h4l2-6 4.5 11 2-5h4.5",
  recovery: "M5 12a7 7 0 1 1 2.2 5.100M5 17.500v-4h4M12 8.500V12l2.5 1.5",
  history: "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM12 7.500V12l3 2",
  settings: "M5 8h8M17 8h2M5 16h2M11 16h8M15 5.700a2.3 2.3 0 1 0 0 4.6 2.3 2.3 0 0 0 0-4.600M9 13.700a2.3 2.3 0 1 0 0 4.6 2.3 2.3 0 0 0 0-4.6",
  help: "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM9.7 9.800a2.4 2.4 0 1 1 3.4 2.200c-.7.4-1.1.8-1.1 1.700M12 16.500h.01",
  search: "M10.5 5a5.5 5.5 0 1 0 0 11 5.5 5.5 0 0 0 0-11zM14.5 14.5 19.5 19.5",
  stop: "M8.5 4h7L20 8.500v7L15.5 20h-7L4 15.500v-7zM9 9.500h6v5H9z",
  pause: "M8.5 6v12M15.5 6v12",
  play: "M8 5.500v13l10.5-6.500z",
  check: "M5 12.500l4.5 4.500L19 7.5",
  clock: "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM12 7.500V12h3.5",
  eye: "M3 12s3.2-6 9-6 9 6 9 6-3.2 6-9 6-9-6-9-6zM12 9.600a2.4 2.4 0 1 0 0 4.8 2.4 2.4 0 0 0 0-4.8",
  hold: "M7 11V6.500a1.5 1.5 0 0 1 3 0V11V5a1.5 1.5 0 0 1 3 0v6V6.500a1.5 1.5 0 0 1 3 0V14c0 4-2 6-5 6s-4.5-1.5-6.5-5.500c-.6-1.3 1-2.2 2-1.200L7 14.500z",
  warn: "M12 4.5 21 19.500H3zM12 10v4.500M12 17h.01",
  cross: "M6.5 6.500l11 11M17.5 6.500l-11 11",
  make: "M12 4v3M12 17v3M4 12h3M17 12h3M6.3 6.300l2.2 2.200M15.5 15.500l2.2 2.200M6.3 17.700l2.2-2.200M15.5 8.500l2.2-2.2",
  external: "M10 6H5v13h13v-5M13.5 5H19v5.500M19 5l-8.5 8.5",
  download: "M12 4v11M7.5 11l4.5 4.5 4.5-4.500M5 19.500h14",
  edit: "M5 19l1-4L16 5l3 3L9 18zM14 7l3 3",
  plus: "M12 5v14M5 12h14",
  minus: "M5 12h14",
  left: "M14.5 6 8.5 12l6 6",
  right: "M9.5 6l6 6-6 6",
  up: "M6 14.5 12 8.5l6 6",
  down: "M6 9.5l6 6 6-6",
  sun: "M12 8a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6 7 7M17 17l1.4 1.400M5.6 18.4 7 17M17 7l1.4-1.4",
  moon: "M19 14.500A7.5 7.5 0 0 1 9.5 5a7.5 7.5 0 1 0 9.5 9.500z",
  lock: "M6.5 11h11v8.500h-11zM8.5 11V8.500a3.5 3.5 0 0 1 7 0V11",
  user: "M12 11.500a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7zM5 19.500c.6-3.5 3.5-5 7-5s6.4 1.5 7 5",
  menu: "M4 7h16M4 12h16M4 17h16",
  left: "M14.5 5.5 8 12l6.5 6.5",
  right: "M9.5 5.5 16 12l-6.5 6.5",
  gone: "M5 7h14M9 7V4.500h6V7M7 7l1 12.500h8L17 7",
  unknown: "M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16zM8.5 12h.01M12 12h.01M15.5 12h.01",
  voice: "M12 4a2.5 2.5 0 0 0-2.5 2.500v5a2.5 2.5 0 0 0 5 0v-5A2.5 2.5 0 0 0 12 4zM6.5 11.500a5.5 5.5 0 0 0 11 0M12 17v3M9 20h6",
  link: "M10 14a3.5 3.5 0 0 0 5 0l3-3a3.5 3.5 0 0 0-5-5l-1 1M14 10a3.5 3.5 0 0 0-5 0l-3 3a3.5 3.5 0 0 0 5 5l1-1",
};

export function icon(name, size = 20) {
  return h("svg:svg.i", { viewBox: "0 0 24 24", width: size, height: size, "aria-hidden": "true", focusable: "false" }, h("svg:path", { d: P[name] || P.unknown }));
}
export const ICONS = Object.keys(P);
