// The day line: where it is day and night right now, with the five markets and their local time.
import { h } from "./dom.js";
import { MARKETS, ORDER, LANGS, quietNow, sunAltitude, time, day } from "./fmt.js";
import { store } from "./store.js";

const TOP = 62, LOW = -13, LEFT = -168, W = 1000, r = Math.PI / 180;
const y0 = Math.sin(TOP * r), y1 = Math.sin(LOW * r), H = Math.round(W * (y0 - y1) / (2 * Math.PI));
export const mapX = (lon) => ((lon - LEFT + 720) % 360) / 360 * W;
export const mapY = (lat) => (y0 - Math.sin(Math.max(-89, Math.min(89, lat)) * r)) / (y0 - y1) * H;

let land = null, world = null;
/** The land outlines, drawn once. Rings that cross the edge of the map are cut there. */
export async function countries() {
  if (!world) world = fetch("/vendor/countries-110m.json").then((x) => x.json());
  return world;
}
async function outline() {
  if (land) return land;
  const w = await countries();
  let d = "";
  for (const c of w.countries) for (const ring of c.rings) {
    let last = null;
    for (const [lon, lat] of ring) {
      const x = mapX(lon), y = mapY(lat);
      d += last === null || Math.abs(x - last) > W / 2 ? `M${x.toFixed(1)} ${y.toFixed(1)}` : `L${x.toFixed(1)} ${y.toFixed(1)}`;
      last = x;
    }
  }
  return (land = d);
}

/** Night as a soft shade: full where the Sun is 12 degrees or more below the horizon. */
export function shade(canvas, now, latAt = (v) => Math.asin(y0 - v * (y0 - y1)) / r, left = LEFT) {
  const w = canvas.width, hgt = canvas.height, g = canvas.getContext("2d"), img = g.createImageData(w, hgt);
  const [R, G, B] = getComputedStyle(document.documentElement).getPropertyValue("--night").split(",").map(Number);
  for (let j = 0; j < hgt; j++) {
    const lat = latAt((j + 0.5) / hgt);
    for (let i = 0; i < w; i++) {
      const alt = sunAltitude(lat, left + (i + 0.5) / w * 360, now), a = Math.max(0, Math.min(1, (2 - alt) / 14)), k = (j * w + i) * 4;
      img.data[k] = R; img.data[k + 1] = G; img.data[k + 2] = B; img.data[k + 3] = Math.round(176 * a * a * (3 - 2 * a));
    }
  }
  g.putImageData(img, 0, 0);
}

let drawn = "";
export function dayline() {
  const now = store.now(), sel = store.filter.market;
  const marks = ORDER.map((l) => LANGS[l][1]).sort((a, b) => mapX(MARKETS[a].lon) - mapX(MARKETS[b].lon));
  return h("figure.dayline", { key: "dayline" },
    h("div.dl-map", { key: "map" },
      h("svg:svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", "aria-hidden": "true", key: "land" }, h("svg:path.dl-land", { d: land || "" })),
      h("canvas", { width: 360, height: 72, key: "night", "aria-hidden": "true", keep: "night" }),
      h("svg:svg", { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: "none", "aria-hidden": "true", key: "lead" },
        marks.map((m, i) => { const c = MARKETS[m]; return h("svg:path.dl-lead", { d: `M${mapX(c.lon).toFixed(1)} ${mapY(c.lat).toFixed(1)}V${(H * (0.5 + i * 0.1)).toFixed(1)}H${(W * (i / marks.length + 0.019)).toFixed(1)}V${H}` }); }),
        ["ring", "dot"].map((k) => marks.map((m) => h("svg:path", { class: `dl-${k}${sel === m ? " on" : ""}`, d: `M${mapX(MARKETS[m].lon).toFixed(1)} ${mapY(MARKETS[m].lat).toFixed(1)}h.01` }))))),
    h("figcaption.sr", "Day and night on the Earth right now, with the local time in the five markets."),
    h("div.dl-marks", { key: "marks", role: "group", "aria-label": "Markets. Choose one to see only its editions on the board." }, marks.map((m) => {
      const c = MARKETS[m], alt = sunAltitude(c.lat, c.lon, now), quiet = store.state.accounts.some((a) => quietNow(a.quiet, c.tz, now) && (a.market === m || a.market === "*"));
      return h("button", { type: "button", key: m, "aria-pressed": String(sel === m), onclick: () => store.put({ filter: { ...store.filter, market: sel === m ? "*" : m } }) },
        h("span.t.num", time(now, c.tz)), h("span", c.city), h("span.sub", `${day(now, c.tz).split(" ")[0]}, ${alt > 0 ? "day" : alt > -12 ? "twilight" : "night"}${quiet ? ", quiet hours" : ""}`));
    })));
}

export async function draw() {
  const c = document.querySelector(".dl-map canvas");
  if (!land) { await outline(); store.tell("map"); return; }
  const now = store.now(), k = `${Math.round(now / 60000)}${document.documentElement.dataset.theme}`;
  if (c && (drawn !== k || !c._done)) { shade(c, now); drawn = k; c._done = true; }
}
