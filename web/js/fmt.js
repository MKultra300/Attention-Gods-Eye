// Words, times, money and states, the same on every page.
import { h, icon } from "./dom.js";

export const LANGS = { en: ["English", "US", "United States"], ko: ["Korean", "KR", "South Korea"], vi: ["Vietnamese", "VN", "Vietnam"], ja: ["Japanese", "JP", "Japan"], hi: ["Hindi", "IN", "India"] };
export const ORDER = ["en", "ko", "vi", "ja", "hi"];
export const MARKETS = {
  US: { lang: "en", name: "United States", tz: "America/New_York", lat: 38.9, lon: -77.0, city: "Washington" },
  KR: { lang: "ko", name: "South Korea", tz: "Asia/Seoul", lat: 37.6, lon: 127.0, city: "Seoul" },
  VN: { lang: "vi", name: "Vietnam", tz: "Asia/Ho_Chi_Minh", lat: 21.0, lon: 105.8, city: "Hanoi" },
  JP: { lang: "ja", name: "Japan", tz: "Asia/Tokyo", lat: 35.7, lon: 139.7, city: "Tokyo" },
  IN: { lang: "hi", name: "India", tz: "Asia/Kolkata", lat: 28.6, lon: 77.2, city: "New Delhi" },
};
export const lang = (k) => LANGS[k]?.[0] || k;
export const marketOf = (k) => LANGS[k]?.[1] || "*";

// one name, one icon and one tone for every state; the tone never stands alone
export const EDITION = {
  draft: ["Not started", "clock", "off"], queued: ["Waiting to be made", "clock", "making"], rendering: ["Being made", "make", "making"], held: ["On hold", "hold", "hold"], review: ["Needs your review", "eye", "review"],
  approved: ["Approved", "check", "approved"], superseded: ["Replaced", "history", "off"], withdrawn: ["Withdrawn", "gone", "off"], failed: ["Failed", "warn", "failed"], none: ["Not made", "minus", "off"],
};
export const OP = {
  planned: ["Queued", "clock", "making"], held: ["On hold", "hold", "hold"], dispatching: ["Being sent", "send", "making"], unknown: ["Outcome unknown", "unknown", "failed"], uploaded: ["Uploaded", "send", "making"], processing: ["Processing at the platform", "make", "making"],
  scheduled: ["Scheduled at the platform", "clock", "approved"], private: ["Out, private", "lock", "out"], unlisted: ["Out, by link only", "link", "out"], public: ["Out, public", "globe", "out"], failed: ["Failed", "warn", "failed"], cancelled: ["Cancelled", "cross", "off"], withdrawn: ["Taken down", "gone", "off"],
  ready: ["Ready for you to post", "send", "review"], told: ["Posted by you", "check", "out"],
};
export const STORY = { draft: ["Being checked", "clock", "making"], verified: ["Verified", "check", "approved"], held: ["On hold", "hold", "hold"], expired: ["Out of date", "clock", "off"], withdrawn: ["Dropped", "gone", "off"] };
export const SOURCE = { live: ["Live", "check", "out"], stale: ["Out of date", "clock", "hold"], offline: ["Not answering", "warn", "failed"], blocked: ["Not allowed yet", "lock", "hold"], off: ["Switched off", "minus", "off"], new: ["Not read yet", "clock", "making"], revoked: ["Not used any more", "gone", "off"] };
export const ACCOUNT = { connected: ["Connected", "check", "out"], not_connected: ["Not connected", "link", "hold"], revoked: ["Permission withdrawn", "warn", "failed"], blocked: ["Blocked", "warn", "failed"] };
export const MODE = { observe: "Observe", review: "Review", autopilot: "Autopilot" };
export const LEVEL = { critical: ["Critical", "warn", "failed"], high: ["Important", "warn", "hold"], normal: ["Normal", "inbox", "review"], low: ["Low", "inbox", "off"], major: ["Look at this", "eye", "review"], minor: ["Note", "eye", "off"], hold: ["On hold", "hold", "hold"] };

export const CHANGE = {
  planned: ["Planned", "edit", "making"], building: ["Being built", "make", "making"], checking: ["Being checked", "clock", "making"], failed: ["Did not pass its checks", "warn", "failed"], stopped: ["Stopped after several tries", "hold", "hold"],
  candidate: ["Ready to try", "eye", "review"], trial: ["You are trying it", "eye", "review"], rejected: ["Sent back", "left", "hold"], limited: ["Open to some people", "people", "approved"], full: ["Open to everyone", "check", "out"], undone: ["Undone", "history", "off"], cancelled: ["Cancelled", "gone", "off"],
};
export const UPDATE = {
  stranger: ["Publisher not known yet", "unknown", "hold"], checked: ["Checked", "check", "making"], rehearsing: ["Being rehearsed", "clock", "making"], failed: ["Did not pass its rehearsal", "warn", "failed"], rehearsed: ["Ready to install", "eye", "review"],
  scheduled: ["Waiting for its time", "clock", "approved"], asked: ["Being installed", "make", "making"], active: ["In use", "check", "out"], returned: ["Taken back", "history", "failed"], refused: ["Refused", "cross", "failed"], leaving: ["Going back", "make", "making"],
  undone: ["Undone", "history", "off"], cancelled: ["Called off", "gone", "off"],
};
export const FEATURE = { trial: ["Private trial", "eye", "review"], limited: ["Open to some people", "people", "approved"], enabled: ["In use", "check", "out"], disabled: ["Switched off", "pause", "off"], removed: ["Removed", "gone", "off"] };

export function badge(table, k, extra) {
  const [label, ic, tone] = table[k] || [String(k || "unknown").replaceAll("_", " "), "unknown", "off"];
  return h("span.badge", { class: "t-" + tone }, icon(ic, 16), h("span", extra ? `${label} ${extra}` : label));
}
export const toneOf = (table, k) => (table[k] || [])[2] || "off";

const cache = new Map();
function dtf(opts) {
  const k = JSON.stringify(opts);
  if (!cache.has(k)) cache.set(k, new Intl.DateTimeFormat("en-GB", opts));
  return cache.get(k);
}
export const time = (ms, tz) => dtf({ hour: "2-digit", minute: "2-digit", timeZone: tz }).format(ms);
export const day = (ms, tz) => dtf({ weekday: "short", day: "numeric", month: "short", timeZone: tz }).format(ms);
export const stamp = (ms, tz) => ms == null ? "" : `${day(ms, tz)}, ${time(ms, tz)}`;
export const full = (ms, tz) => ms == null ? "" : dtf({ weekday: "long", day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit", timeZone: tz, timeZoneName: "short" }).format(ms);
export const hour = (ms, tz) => Number(dtf({ hour: "2-digit", hourCycle: "h23", timeZone: tz }).format(ms)) + Number(dtf({ minute: "2-digit", timeZone: tz }).format(ms)) / 60;

export function span(ms) {
  const s = Math.round(Math.abs(ms) / 1000);
  if (s < 60) return `${s} s`;
  if (s < 5400) return `${Math.round(s / 60)} min`;
  if (s < 129600) { const n = s / 3600, x = n < 10 ? Math.round(n * 10) / 10 : Math.round(n); return `${x} hour${x === 1 ? "" : "s"}`; }
  const d = Math.round(s / 8640) / 10;
  return `${d >= 10 ? Math.round(d) : d} day${d === 1 ? "" : "s"}`;
}
export const ago = (ms, now) => ms == null ? "never" : ms > now + 1000 ? `in ${span(ms - now)}` : now - ms < 5000 ? "just now" : `${span(now - ms)} ago`;
export const secs = (ms) => ms == null ? "" : `${(ms / 1000).toFixed(1)} s`;
export const clip = (ms) => `${Math.floor(ms / 60000)}:${String(Math.floor(ms / 1000) % 60).padStart(2, "0")}`;
export const money = (micro, cur = "USD") => micro == null ? "unknown" : new Intl.NumberFormat("en-US", { style: "currency", currency: cur, minimumFractionDigits: 2, maximumFractionDigits: Math.abs(micro) < 1e5 && micro !== 0 ? 4 : 2 }).format(micro / 1e6);
/** For a person who reckons with it: whole cents, never less than what it is, and nothing only where it is nothing. */
export const cents = (micro) => money(Math.ceil(micro / 1e4) * 1e4);
export const count = (n) => new Intl.NumberFormat("en-US").format(n);
export const bytes = (n) => n == null ? "" : n > 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n > 1e6 ? `${(n / 1e6).toFixed(n < 1e7 ? 1 : 0)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`;
export const plural = (n, one, many = one + "s") => `${count(n)} ${n === 1 ? one : many}`;

/** Where the Sun stands overhead right now, good to a fraction of a degree. Used for the day line and the daylight on the globe. */
export function subsolar(ms) {
  const d = ms / 86400000 + 2440587.5 - 2451545.0, r = Math.PI / 180;
  const g = (357.529 + 0.98560028 * d) * r, L = (280.459 + 0.98564736 * d + 1.915 * Math.sin(g) + 0.02 * Math.sin(2 * g)) * r, e = (23.439 - 0.00000036 * d) * r;
  const ra = Math.atan2(Math.cos(e) * Math.sin(L), Math.cos(L)) / r, dec = Math.asin(Math.sin(e) * Math.sin(L)) / r;
  const gmst = (280.46061837 + 360.98564736629 * d) % 360;
  return { lat: dec, lon: ((ra - gmst + 540) % 360 + 360) % 360 - 180 };
}
export function sunAltitude(lat, lon, ms) {
  const s = subsolar(ms), r = Math.PI / 180;
  return Math.asin(Math.sin(lat * r) * Math.sin(s.lat * r) + Math.cos(lat * r) * Math.cos(s.lat * r) * Math.cos((lon - s.lon) * r)) / r;
}
export function quietNow(quiet, tz, ms) {
  if (!quiet?.length) return false;
  const t = hour(ms, tz), n = (s) => Number(s.slice(0, 2)) + Number(s.slice(3, 5)) / 60;
  return quiet.some(([a, b]) => n(a) <= n(b) ? t >= n(a) && t < n(b) : t >= n(a) || t < n(b));
}
