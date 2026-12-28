// The outlines of the countries, and where it is night: what the globe and the flat map are drawn from.
import { sunAltitude } from "./fmt.js";

let world = null;
/** Natural Earth, read once. */
export function countries() {
  world ||= fetch("/vendor/countries-110m.json").then((x) => x.json()).catch((e) => { world = null; throw e; }); // the next picture asks again
  return world;
}

let lamps = null;
/** The places with many people, as [longitude, latitude, size] one after the other. */
export function cities() {
  lamps ||= fetch("/vendor/cities.json").then((x) => x.json()).then((x) => x.cities).catch((e) => { lamps = null; throw e; });
  return lamps;
}

/** Night as a soft shade: full where the Sun is 12 degrees or more below the horizon. `latAt` says which latitude stands at a height between 0 and 1. */
export function shade(canvas, now, latAt, left) {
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
