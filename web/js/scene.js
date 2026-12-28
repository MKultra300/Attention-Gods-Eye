// The Earth with everything that has a verified place on it. Drawn only when something changes.
// Two ways to draw the same picture: the turning globe, and a flat map for devices without 3D. Labels are ordinary buttons in both.
// Home shows it as the iris of an eye: there the page makes the labels itself (`hooks.pin`), and they stand in the white of the eye.
import { $, fill, h, icon } from "./dom.js";
import { countries, shade } from "./land.js";
import { EDITION, SOURCE, subsolar, sunAltitude, time, toneOf } from "./fmt.js";

const rad = Math.PI / 180, STACK = 10;
export const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const TONES = ["making", "review", "hold", "approved", "out", "failed", "off"];
const LABEL = 236, LEAST = 150, dot = (x, y) => `M${(x - 4).toFixed(1)} ${y.toFixed(1)}a4 4 0 1 0 8 0a4 4 0 1 0-8 0`; // the labels of Home, in pixels: this wide at most, and with less room than that they stand in a list
const byKeys = (e) => e.target.matches(":focus-visible"); // a press with the mouse gives the focus too, and nothing may move away under it

/** Blocks of one market. One block is one edition; when there are too many, one block stands for several, and the legend says so. */
export const perBlock = (markets) => Math.max(1, Math.ceil(Math.max(0, ...markets.map((m) => m.eds.length)) / STACK));
function blocks(m, per) {
  const out = [];
  for (const t of TONES) { const l = m.eds.filter((e) => e.tone === t); for (let i = 0; i < l.length; i += per) { const g = l.slice(i, i + per); out.push({ tone: t, ids: g.map((e) => e.id), on: g.some((e) => e.on), dim: g.every((e) => e.dim) }); } }
  return out;
}

class Stage {
  constructor(root, hooks) {
    this.root = root; this.hooks = hooks; this.pic = null; this.size = [1, 1]; this.pulses = []; this.frames = 0;
    this.canvas = h("canvas", { tabindex: 0, role: "img" });
    this.leads = h("svg:svg", { class: "leads", "aria-hidden": "true" });
    this.pins = h("div.pins");
    this.lids = hooks.pin ? h("svg:svg", { class: "lids", "aria-hidden": "true" }) : null;
    root.replaceChildren(h("div.sky", this.lids, this.canvas, this.leads, this.pins));
    this.watch = new ResizeObserver(() => { const b = this.canvas.getBoundingClientRect(); if (b.width && b.height) { this.size = [b.width, b.height]; this.resize(); this.draw(); } });
    this.watch.observe(this.canvas);
    this.keys = (e) => {
      const k = { ArrowLeft: [-12, 0], ArrowRight: [12, 0], ArrowUp: [0, 10], ArrowDown: [0, -10] }[e.key];
      if (k) this.turn(...k); else if (e.key === "+" || e.key === "=") this.zoom(0.8); else if (e.key === "-") this.zoom(1.25); else if (e.key === "Home" || e.key === "0") this.all(); else return;
      e.preventDefault();
    };
    this.canvas.addEventListener("keydown", this.keys);
  }

  /** Move slowly for a while and count the frames of every second. Returns the list, one number per second. */
  async measure(seconds, tick) {
    const list = [], t0 = performance.now(); let on = true, n = this.frames;
    const go = () => { if (on) { this.step(); requestAnimationFrame(go); } }; go();
    for (let s = 1; s <= seconds && !document.hidden; s++) { await new Promise((r) => setTimeout(r, Math.max(0, t0 + s * 1000 - performance.now()))); list.push(this.frames - n); n = this.frames; tick?.(s, list); }
    on = false; this.draw();
    return list;
  }

  /** What to show, computed by the page from the shared store. */
  update(pic) {
    this.pic = pic;
    this.per = perBlock(pic.markets);
    this.canvas.setAttribute("aria-label", pic.label);
    this.groups();
    this.paint();
    this.draw();
  }

  draw() { if (this.queued || this.gone) return; this.queued = true; requestAnimationFrame((t) => { this.queued = false; if (this.gone || !this.pic) return; this.frames++; const more = this.render(t); this.labels(); if (more) this.draw(); }); }

  step() { this.draw(); }

  /** Markets that would cover each other become one label. Zooming in separates them again. */
  groups() {
    const near = this.near(), out = [];
    for (const m of this.pic.markets) { const g = !this.hooks.pin && out.find((x) => this.gap(m, x[0]) < near); g ? g.push(m) : out.push([m]); }
    this.clusters = out;
    this.build();
  }

  build() {
    const p = this.pic, now = p.now;
    if (this.hooks.pin) {
      fill(this.pins, this.clusters.map((g) => this.hooks.pin(g[0], { onfocus: (e) => byKeys(e) && this.reach(g) })));
      this.nodes = this.clusters.map((g, i) => ({ g, at: g[0], el: this.pins.children[i] }));
      return;
    }
    const pin = (g) => {
      const eds = g.flatMap((m) => m.eds), n = {}, one = g.length === 1 ? g[0] : null;
      for (const e of eds) n[e.state] = (n[e.state] || 0) + 1;
      const bad = eds.some((e) => e.state === "held" || e.state === "failed"), on = g.some((m) => m.on);
      return h("button.pin", { key: g.map((m) => m.id).join("+"), type: "button", class: `${on ? "on" : ""} ${bad ? "bad" : ""}`, "aria-pressed": String(!!on), onfocus: (e) => byKeys(e) && this.reach(g), onclick: () => (one ? this.hooks.pick("market", one.id) : this.near2(g)) },
        h("strong", g.map((m) => m.city).join(", ")), h("span.farside", "Far side"), one ? h("span.num.local", `${time(now, one.tz)}, ${sunAltitude(one.lat, one.lon, now) > 0 ? "day" : "night"}${one.quiet ? ", quiet hours" : ""}`) : h("span.local", "Zoom in to separate"),
        h("span.counts", Object.entries(n).map(([k, c]) => h("span", { class: "t-" + toneOf(EDITION, k) }, icon(EDITION[k]?.[1], 15), h("span.sr", `${EDITION[k]?.[0]}: `), c)), !eds.length && h("span", p.filtered ? "nothing fits the filter" : "no edition")));
    };
    fill(this.pins, this.clusters.map(pin), p.sources.map((s) => h("button.pin.src", { key: "s:" + s.key, type: "button", class: `t-${toneOf(SOURCE, s.health)} ${s.on ? "on" : ""}`, "aria-pressed": String(!!s.sel), onfocus: (e) => byKeys(e) && this.reach([s]), onclick: () => this.hooks.pick("source", s.key) }, icon(s.kind === "satellite" ? "source" : "destination", 16), h("strong", s.name), h("span", icon(SOURCE[s.health]?.[1], 14), SOURCE[s.health]?.[0]))));
    this.nodes = [...this.clusters.map((g) => ({ g, at: g[0], tall: Math.min(STACK, Math.max(...g.map((m) => blocks(m, this.per).length))) })), ...p.sources.map((s) => ({ g: [s], at: s, src: true }))].map((x, i) => ({ ...x, el: this.pins.children[i] }));
  }

  /** Put every label beside its place: to the right if there is room, otherwise left, above or below, otherwise at the nearest free spot. Never over another one. */
  labels() {
    const [W, H] = this.size, used = [], over = (a, b, w, t, m = 4) => a < 4 || b < 4 || a + w > W - 4 || b + t > H - 4 || used.some((u) => a < u[2] + m && a + w > u[0] - m && b < u[3] + m && b + t > u[1] - m);
    let lines = "", dots = "", x0 = 4, y0 = H - 4, tall = 0;
    this.root.classList.toggle("narrow", W < 560);
    for (const n of this.nodes) { const s = this.spot(n); n.el.classList.toggle("far", !s.seen); if (s.seen && this.hooks.pin) dots += dot(s.x, s.y); }
    if (this.hooks.pin && this.list(W < 700)) { this.lines("", dots); return; }
    const put = (n, a, b, w, t) => { used.push([a, b, a + w, b + t]); n.el.style.transform = `translate(${Math.round(a)}px, ${Math.round(b)}px)`; };
    const shelf = (n) => { // the places on the far side stand in rows at the bottom
      const w = n.el.offsetWidth, t = n.el.offsetHeight;
      if (x0 + w > W - 4 && x0 > 4) { x0 = 4; y0 -= tall + 5; tall = 0; }
      put(n, x0, y0 - t, w, t); x0 += w + 6; tall = Math.max(tall, t);
    };
    this.nodes.filter((n) => n.el.classList.contains("far")).forEach(shelf);
    for (const n of [...this.nodes].sort((a, b) => (b.at.on ? 1 : 0) - (a.at.on ? 1 : 0) || (a.src ? 1 : 0) - (b.src ? 1 : 0))) {
      const p = this.spot(n), el = n.el;
      if (!p.seen) continue;
      const w = el.offsetWidth, t = el.offsetHeight, x = p.x, y = p.y, right = x >= W / 2, g = 16, beside = right ? x + g : x - g - w, across = right ? x - g - w : x + g;
      const tries = [[beside, y - t / 2], [across, y - t / 2], [x - w / 2, y - t - g], [x - w / 2, y + g + 6], [beside, y - t - g], [beside, y + g], [beside, y - 2.2 * t], [beside, y + 1.4 * t], [across, y - t - g], [across, y + g]];
      let at = tries.find(([a, b]) => !over(a, b, w, t));
      if (!at) {
        let best = Infinity;
        for (let b = 4; b <= H - 4 - t; b += 6) for (let a = 4; a <= W - 4 - w; a += 6) {
          const d = Math.hypot(Math.max(a - x, 0, x - a - w), Math.max(b - y, 0, y - b - t));
          if (d < best && d > 6 && !over(a, b, w, t, 3)) { best = d; at = [a, b]; }
        }
      }
      if (!at) { el.classList.add("far"); shelf(n); continue; }
      const [a, b] = at;
      put(n, a, b, w, t);
      const ex = Math.max(a, Math.min(a + w, x)), ey = Math.max(b, Math.min(b + t, y));
      lines += `M${x.toFixed(1)} ${y.toFixed(1)}L${ex.toFixed(1)} ${ey.toFixed(1)}`;
    }
    this.lines(lines, dots);
  }
  /** Leader lines and dots, over the picture. */
  lines(lines, dots = "") { this.leads.setAttribute("viewBox", `0 0 ${this.size.join(" ")}`); fill(this.leads, this.hooks.pin && h("svg:path.halo", { key: "halo", d: lines }), h("svg:path", { key: "lines", d: lines }), dots && h("svg:path.dots", { key: "dots", d: dots })); }
  /** With little room the labels stand below the picture, one under the other. */
  list(yes) { this.root.classList.toggle("list", yes); if (yes) for (const n of this.nodes) n.el.style.transform = ""; return yes; }

  /** Something the server confirmed just now at this place. Nothing else ever moves by itself. */
  pulse(at, tone) { this.pulses.push({ ...at, tone, t0: performance.now(), ms: calm() ? 6000 : 1600 }); this.draw(); if (calm()) setTimeout(() => this.draw(), 6100); }
  live() { const t = performance.now(); this.pulses = this.pulses.filter((p) => t - p.t0 < p.ms); return this.pulses; }
  close() { this.gone = true; this.watch.disconnect(); }
}

// the globe -------------------------------------------------------------------------------------------------
const VERT = "varying vec2 uv1; varying vec3 n1; varying vec3 v1; void main() { uv1 = uv; n1 = normalize(position); vec4 p = modelViewMatrix * vec4(position, 1.0); v1 = normalize(-p.xyz); gl_Position = projectionMatrix * p; }";
const FRAG = "uniform sampler2D map; uniform vec3 sun; uniform vec3 night; uniform float deep; varying vec2 uv1; varying vec3 n1; varying vec3 v1; void main() { vec3 c = texture2D(map, uv1).rgb; float alt = dot(normalize(n1), sun); float d = smoothstep(-0.21, 0.035, alt); c = mix(mix(c, night, deep), c, d); float e = dot(normalize(mat3(viewMatrix) * n1), v1); c = mix(night, c, smoothstep(0.0, 0.22, e)); gl_FragColor = vec4(c, 1.0); }";

class Globe extends Stage {
  constructor(root, hooks, T, world) {
    super(root, hooks);
    this.T = T; this.world = world; this.kind = "globe";
    const gl = this.canvas.getContext("webgl2", { antialias: true, alpha: true, powerPreference: "low-power" });
    if (!gl) throw new Error("no 3D");
    this.gl = new T.WebGLRenderer({ canvas: this.canvas, context: gl, antialias: true, alpha: true });
    this.gl.outputColorSpace = T.LinearSRGBColorSpace;
    this.scene = new T.Scene(); this.cam = new T.PerspectiveCamera(28, 1, 0.1, 40);
    this.lat = 24; this.lon = 100; this.dist = 5.2;
    const g = new T.BufferGeometry(), P = [], U = [], I = [], X = 144, Y = 72;
    for (let j = 0; j <= Y; j++) for (let i = 0; i <= X; i++) { P.push(...this.vec(j / Y * 180 - 90, i / X * 360 - 180)); U.push(i / X, j / Y); if (i < X && j < Y) { const a = j * (X + 1) + i; I.push(a, a + 1, a + X + 2, a, a + X + 2, a + X + 1); } }
    g.setAttribute("position", new T.Float32BufferAttribute(P, 3)); g.setAttribute("uv", new T.Float32BufferAttribute(U, 2)); g.setIndex(I);
    this.paper = h("canvas", { width: 2048, height: 1024 });
    this.map = new T.CanvasTexture(this.paper); this.map.anisotropy = 4; this.map.colorSpace = T.NoColorSpace;
    this.earth = new T.Mesh(g, new T.ShaderMaterial({ vertexShader: VERT, fragmentShader: FRAG, uniforms: { map: { value: this.map }, sun: { value: new T.Vector3() }, night: { value: new T.Vector3() }, deep: { value: 0.6 } } }));
    this.tiles = new T.InstancedMesh(new T.BoxGeometry(0.052, 0.03, 0.012), new T.MeshLambertMaterial(), 80);
    this.plates = new T.InstancedMesh(new T.PlaneGeometry(0.064, 0.042), new T.MeshBasicMaterial(), 80);
    this.tiles.frustumCulled = this.plates.frustumCulled = false;
    this.poles = new T.LineSegments(new T.BufferGeometry(), new T.LineBasicMaterial());
    this.poles.frustumCulled = false;
    this.arcs = new T.Group(); this.rings = new T.Group();
    this.key = new T.DirectionalLight(0xffffff, 2.2);
    this.scene.add(this.earth, this.plates, this.tiles, this.poles, this.arcs, this.rings, this.key, new T.AmbientLight(0xffffff, 1.4));
    this.canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); this.hooks.lost(); });
    this.mouse();
  }
  vec(lat, lon, r = 1) { return [r * Math.cos(lat * rad) * Math.sin(lon * rad), r * Math.sin(lat * rad), r * Math.cos(lat * rad) * Math.cos(lon * rad)]; }
  resize() { const [w, t] = this.size; this.gl.setPixelRatio(Math.min(devicePixelRatio, 2)); this.gl.setSize(w, t, false); this.cam.aspect = w / t; this.cam.updateProjectionMatrix(); this.fit = Math.max(1, t / w); }

  paint() {
    const T = this.T, theme = document.documentElement.dataset.theme;
    if (this.theme !== theme) {
      this.theme = theme;
      const c = this.paper.getContext("2d"), W = 2048, H = 1024;
      c.fillStyle = css("--sea"); c.fillRect(0, 0, W, H);
      c.strokeStyle = css("--edge"); c.globalAlpha = 0.28; c.lineWidth = 1; c.beginPath();
      for (let i = 0; i <= 12; i++) { c.moveTo(i * W / 12, 0); c.lineTo(i * W / 12, H); } for (let j = 1; j < 6; j++) { c.moveTo(0, j * H / 6); c.lineTo(W, j * H / 6); }
      c.stroke(); c.globalAlpha = 1; c.beginPath();
      for (const x of this.world.countries) for (const ring of x.rings) {
        let turns = 0, last = null; const open = ring.map(([lon, lat]) => { if (last !== null && Math.abs(lon - last) > 180) turns += lon < last ? 360 : -360; last = lon; return [lon + turns, lat]; }), wide = open.some(([v]) => Math.abs(v) > 180);
        for (const o of wide ? [-360, 0, 360] : [0]) open.forEach(([lon, lat], i) => c[i ? "lineTo" : "moveTo"]((lon + o + 180) / 360 * W, (90 - lat) / 180 * H));
      }
      c.fillStyle = css("--land"); c.fill("evenodd"); c.strokeStyle = css("--edge"); c.lineWidth = 1.4; c.stroke();
      this.map.needsUpdate = true;
      this.earth.material.uniforms.night.value.set(...css("--night").split(",").map((v) => v / 255));
      this.earth.material.uniforms.deep.value = theme === "dark" ? 0.42 : 0.6;
      this.color = Object.fromEntries(TONES.map((t) => [t, new T.Color().setStyle(css("--" + t), T.LinearSRGBColorSpace)]));
      this.ink = new T.Color().setStyle(css("--ink"), T.LinearSRGBColorSpace); this.soft = new T.Color().setStyle(css("--edge"), T.LinearSRGBColorSpace);
      this.poles.material.color = this.ink; this.plates.material.color = new T.Color().setStyle(css("--panel"), T.LinearSRGBColorSpace);
    }
    const s = subsolar(this.pic.now); this.earth.material.uniforms.sun.value.set(...this.vec(s.lat, s.lon));
    for (const a of [...this.arcs.children]) { a.geometry.dispose(); a.material.dispose(); this.arcs.remove(a); }
    for (const l of this.pic.links) {
      const A = new T.Vector3(...this.vec(l.from.lat, l.from.lon)), B = new T.Vector3(...this.vec(l.to.lat, l.to.lon)), ang = A.angleTo(B), pts = [], up = l.from.kind === "satellite" ? 0.42 : 0;
      for (let i = 0; i <= 40; i++) { const t = i / 40, v = A.clone().multiplyScalar(Math.sin((1 - t) * ang)).addScaledVector(B, Math.sin(t * ang)).normalize(); pts.push(v.multiplyScalar(1.004 + Math.sin(t * Math.PI) * 0.3 * ang / Math.PI + up * (1 - t))); }
      this.arcs.add(new T.Mesh(new T.TubeGeometry(new T.CatmullRomCurve3(pts), 48, l.on ? 0.0036 : 0.0026, 5), new T.MeshBasicMaterial({ color: l.tone ? this.color[l.tone] : l.on ? this.ink : this.soft })));
    }
  }

  spot(n) {
    const T = this.T, high = n.at.kind === "satellite" ? 1.42 : 1, v = new T.Vector3(...this.vec(n.at.lat, n.at.lon, high)), seen = this.over(v);
    if (n.tall) v.addScaledVector(this.lift(v), n.tall * 0.036 + 0.02);
    v.project(this.cam);
    return { x: (v.x + 1) / 2 * this.size[0], y: (1 - v.y) / 2 * this.size[1], seen };
  }
  /** The Earth seen from here, as a radius on the screen. */
  disc() { return Math.tan(Math.asin(1 / (this.dist * (this.fit || 1)))) / Math.tan(this.cam.fov / 2 * rad) * this.size[1] / 2; }

  labels() { if (this.hooks.pin) this.sides(); else super.labels(); }
  /** Home: the labels stand left and right of the Earth, each level with its place as far as there is room, and follow the round edge. */
  sides() {
    // Whether there is room follows from the window, never from the height of this picture: a list makes the picture lower, and it would change back and forth.
    const [W, H] = this.size, cx = W / 2, cy = H / 2, room = cx - 0.393 * Math.max(240, Math.min(480, innerHeight * 0.44)) - 26, few = this.list(room < LEAST), wide = Math.min(LABEL, room), R = Math.min(this.disc() + 20, cx - wide - 4), out = [];
    this.root.style.setProperty("--label", `${Math.floor(wide)}px`);
    const all = this.nodes.map((n) => ({ n, ...this.spot(n), off: ((n.at.lon - this.lon + 540) % 360 + 360) % 360 - 180 })).sort((a, b) => a.off - b.off);
    let lines = "";
    for (const p of all) { p.n.el.classList.toggle("far", !p.seen); if (p.seen) out.push(dot(p.x, p.y)); }
    const past = few ? 0 : Math.max(0, (1100 - W) * 0.25); // with less room the corners of the eye lie beyond the edge, so that the labels stay between the lids
    this.eye(W, H, past);
    if (!few) {
      const half = all.length / 2, cut = Math.max(Math.floor(half), Math.min(Math.ceil(half), all.filter((p) => p.off < 0).length));
      for (const [left, mine] of [[true, all.slice(0, cut)], [false, all.slice(cut)]]) {
        mine.sort((a, b) => (a.seen ? a.y : H + a.off) - (b.seen ? b.y : H + b.off));
        const tall = mine.map((p) => { p.n.el.classList.toggle("left", left); return p.n.el.offsetHeight; }), sum = tall.reduce((a, b) => a + b + 8, -8), most = Math.max(0, ...mine.map((p) => p.n.el.offsetWidth)), low = Math.max(4, Math.min(cy - this.half(cx - R - most + past, W + 2 * past, H) + 8, (H - sum) / 2)), top = [];
        mine.forEach((p, i) => top.push(Math.max((p.seen ? p.y : H) - tall[i] / 2, i ? top[i - 1] + tall[i - 1] + 8 : low)));
        for (let i = mine.length - 1, end = H - low; i >= 0; i--) { top[i] = Math.min(top[i], end - tall[i]); end = top[i] - 8; }
        mine.forEach((p, i) => {
          const el = p.n.el, w = el.offsetWidth, a = top[i], b = a + tall[i], dy = a <= cy && b >= cy ? 0 : Math.min(Math.abs(a - cy), Math.abs(b - cy)), dx = Math.sqrt(Math.max(0, R * R - dy * dy)), x = left ? cx - dx - w : cx + dx;
          el.style.transform = `translate(${Math.round(x)}px, ${Math.round(a)}px)`;
          if (p.seen) lines += `M${(left ? x + w + 3 : x - 3).toFixed(1)} ${(a + 11).toFixed(1)}L${p.x.toFixed(1)} ${p.y.toFixed(1)}`;
        });
      }
    }
    this.lines(lines, out.join(""));
  }
  /** How far the lids are from the middle line at this distance from the left corner. */
  half(x, W, H) { let a = 0, b = 0.5; for (let i = 0; i < 18; i++) { const t = (a + b) / 2, u = 1 - t; if (3 * u * u * u + 3 * u * u * t * W * 0.23 + 3 * u * t * t * W * 0.77 + t * t * t * (W - 3) < x) a = t; else b = t; } return (H / 2 - 5) / 0.75 * 3 * a * (1 - a); }
  /** The lids: two strokes that are thick in the middle and end in a point, and the white between them. */
  eye(W, H, past) {
    const y = H / 2, up = (y - 5) / 0.75, l = 3 - past, r = W - l, a = l + (r - l) * 0.23, b = r - (r - l) * 0.23, line = (k, back) => `C${back ? b : a} ${y - k} ${back ? a : b} ${y - k} ${back ? l : r} ${y}`;
    this.lids.setAttribute("viewBox", `0 0 ${W} ${H}`);
    fill(this.lids, h("svg:path.white", { key: "w", d: `M${l} ${y}${line(up)}${line(-up, true)}Z` }), h("svg:path.lid", { key: "u", d: `M${l} ${y}${line(up)}${line(up - 10, true)}Z` }), h("svg:path.lid", { key: "l", d: `M${l} ${y}${line(-up)}${line(-up + 5, true)}Z` }));
  }
  /** Can the camera see this point, or is the Earth in between? */
  over(v) { const c = this.cam.position, d = v.clone().sub(c), L = d.length(); d.divideScalar(L); const b = c.dot(d), disc = b * b - (c.lengthSq() - 0.985); return disc < 0 || -b - Math.sqrt(disc) > L - 0.02; }
  /** Columns stand up on the screen and lean a little outwards, so they never point straight at the eye. */
  lift(v) { return this.cam.up.clone().applyQuaternion(this.cam.quaternion).addScaledVector(v.clone().normalize(), 0.35).normalize(); }

  render(t) {
    const T = this.T, m = new T.Matrix4(), one = new T.Vector3();
    if (this.fly) {
      const k = Math.min(1, (t - this.fly.t0) / 650), e = 1 - (1 - k) ** 3, f = this.fly;
      if (t >= f.t0) { this.lat = f.a[0] + f.d[0] * e; this.lon = f.a[1] + f.d[1] * e; this.dist = f.a[2] + f.d[2] * e; }
      if (k >= 1) this.fly = null;
    }
    this.cam.position.set(...this.vec(this.lat, this.lon, this.dist * (this.fit || 1))); this.cam.up.set(0, 1, 0); this.cam.lookAt(0, 0, 0); this.cam.updateMatrixWorld();
    this.key.position.copy(this.cam.position).addScaledVector(new T.Vector3(1, 0, 0).applyQuaternion(this.cam.quaternion), -2);
    let n = 0; const lines = [], back = new T.Vector3(0, 0, 1).applyQuaternion(this.cam.quaternion).multiplyScalar(-0.004); this.hit = [];
    const put = (at, size, color, b) => { if (n >= 80) return; this.tiles.setMatrixAt(n, m.compose(at, this.cam.quaternion, size)); this.tiles.setColorAt(n, color); this.plates.setMatrixAt(n, m.compose(at.clone().add(back), this.cam.quaternion, size)); this.hit[n++] = b; };
    for (const g of this.clusters) {
      if (this.hooks.pin) break;
      const base = new T.Vector3(...this.vec(g[0].lat, g[0].lon)), up = this.lift(base), bs = g.length === 1 ? blocks(g[0], this.per) : blocks({ eds: g.flatMap((x) => x.eds) }, Math.max(this.per, Math.ceil(g.flatMap((x) => x.eds).length / STACK)));
      const top = base.clone().addScaledVector(up, bs.length * 0.036 + 0.02); lines.push(...base.toArray(), ...top.toArray());
      bs.forEach((b, i) => put(one.copy(base).addScaledVector(up, 0.03 + i * 0.036), new T.Vector3().setScalar(b.on ? 1.22 : 1), b.dim ? this.soft : this.color[b.tone], b));
    }
    for (const s of this.pic.sources) if (s.kind === "satellite") { const a = this.vec(s.lat, s.lon), b = this.vec(s.lat, s.lon, 1.42); lines.push(...a, ...b); put(one.set(...b), new T.Vector3(0.5, 1.4, 1), this.color[toneOf(SOURCE, s.health)], null); }
    this.tiles.count = this.plates.count = n; this.tiles.instanceMatrix.needsUpdate = this.plates.instanceMatrix.needsUpdate = true; if (this.tiles.instanceColor) this.tiles.instanceColor.needsUpdate = true;
    this.poles.geometry.dispose(); this.poles.geometry = new T.BufferGeometry().setAttribute("position", new T.Float32BufferAttribute(lines, 3));
    for (const r of [...this.rings.children]) { r.geometry.dispose(); r.material.dispose(); this.rings.remove(r); }
    for (const p of this.live()) { const k = calm() ? 0.5 : (performance.now() - p.t0) / p.ms, r = new T.Mesh(new T.RingGeometry(0.05 + k * 0.12, 0.062 + k * 0.12, 40), new T.MeshBasicMaterial({ color: this.color[p.tone] || this.ink, transparent: true, opacity: calm() ? 1 : 1 - k, side: T.DoubleSide, depthWrite: false })), v = new T.Vector3(...this.vec(p.lat, p.lon, 1.006)); r.position.copy(v); r.lookAt(v.clone().multiplyScalar(2)); this.rings.add(r); }
    this.gl.render(this.scene, this.cam);
    return !!this.fly || (!calm() && this.pulses.length > 0);
  }

  near() { return 0.02 + this.dist * 0.018; }
  gap(a, b) { return new this.T.Vector3(...this.vec(a.lat, a.lon)).angleTo(new this.T.Vector3(...this.vec(b.lat, b.lon))); }
  to(lat, lon, dist = this.dist) {
    lat = Math.max(-70, Math.min(70, lat)); dist = Math.max(2.3, Math.min(7.5, dist));
    const d = ((lon - this.lon + 540) % 360 + 360) % 360 - 180, was = this.dist;
    if (calm()) { this.lat = lat; this.lon += d; this.dist = dist; } else this.fly = { t0: performance.now(), a: [this.lat, this.lon, this.dist], d: [lat - this.lat, d, dist - this.dist] };
    if (Math.abs(dist - was) > 0.01) { this.dist = dist; this.groups(); if (this.fly) this.dist = was; }
    this.draw();
  }
  turn(x, y) { const k = this.dist / 5.2; this.to((this.fly ? this.fly.a[0] + this.fly.d[0] : this.lat) + y * k, (this.fly ? this.fly.a[1] + this.fly.d[1] : this.lon) + x * k); }
  zoom(f) { this.to(this.lat, this.lon, (this.fly ? this.fly.a[2] + this.fly.d[2] : this.dist) * f); }
  /** Turn so that all these places are in front, as near as they allow. */
  show(list, close = false) {
    const T = this.T, sum = new T.Vector3(), vs = list.filter((x) => x.lat != null).map((x) => new T.Vector3(...this.vec(x.lat, x.lon)));
    if (!vs.length) return;
    vs.forEach((v) => sum.add(v)); if (sum.length() < 0.25 * vs.length) sum.copy(vs[0]);
    sum.normalize(); const wide = Math.max(...vs.map((v) => v.angleTo(sum)));
    this.to(Math.asin(sum.y) / rad - 6, Math.atan2(sum.x, sum.z) / rad, this.hooks.pin ? this.dist : close ? Math.max(2.3, 2.2 + wide * 3) : Math.max(4, Math.min(5.6, 4 + wide)));
  }
  near2(g) { this.show(g, true); }
  reach(g) { const v = new this.T.Vector3(...this.vec(g[0].lat, g[0].lon)); if (!this.over(v) || !this.pins.contains(document.activeElement)) { if (!this.over(v)) this.show(g); } }
  all() { this.to(24, 100, 5.2); }

  mouse() {
    const c = this.canvas, down = new Map(); let moved = 0, wide = 0;
    c.addEventListener("pointerdown", (e) => { c.setPointerCapture(e.pointerId); down.set(e.pointerId, [e.clientX, e.clientY]); moved = 0; this.fly = null; });
    c.addEventListener("pointermove", (e) => {
      const p = down.get(e.pointerId);
      if (!p) return;
      const dx = e.clientX - p[0], dy = e.clientY - p[1]; down.set(e.pointerId, [e.clientX, e.clientY]); moved += Math.abs(dx) + Math.abs(dy);
      if (down.size === 2) { const [a, b] = [...down.values()], d = Math.hypot(a[0] - b[0], a[1] - b[1]); if (wide) { this.dist = Math.max(2.3, Math.min(7.5, this.dist * wide / d)); } wide = d; }
      else { const k = 48 * this.dist / 5.2 / this.size[1] * 2; this.lon -= dx * k; this.lat = Math.max(-70, Math.min(70, this.lat + dy * k)); }
      this.draw();
    });
    const up = (e) => { if (!down.delete(e.pointerId)) return; if (wide) { wide = 0; this.groups(); this.draw(); } else if (moved < 5 && e.type === "pointerup") this.tap(e); };
    c.addEventListener("pointerup", up); c.addEventListener("pointercancel", up);
    c.addEventListener("wheel", (e) => { if (document.activeElement !== c && !e.ctrlKey) return; e.preventDefault(); this.dist = Math.max(2.3, Math.min(7.5, this.dist * Math.exp(e.deltaY * 0.0012))); this.groups(); this.draw(); }, { passive: false });
  }
  tap(e) {
    const b = this.canvas.getBoundingClientRect(), T = this.T, r = new T.Raycaster();
    r.setFromCamera(new T.Vector2((e.clientX - b.left) / b.width * 2 - 1, 1 - (e.clientY - b.top) / b.height * 2), this.cam);
    const x = r.intersectObjects([this.tiles, this.earth])[0], hit = x?.object === this.tiles && this.hit[x.instanceId];
    if (hit) this.hooks.pick("edition", hit.ids[0]);
  }
  step() { this.lon = (this.lon + 0.25) % 360; this.draw(); }
  close() { super.close(); this.gl.dispose(); this.gl.forceContextLoss(); }
}

// the flat map ----------------------------------------------------------------------------------------------
const FW = 1000, NORTH = 80, SOUTH = -58, FH = Math.round(FW * (NORTH - SOUTH) / 360), flatX = (lon) => ((lon + 168 + 720) % 360) / 360 * FW, flatY = (lat) => (NORTH - lat) / (NORTH - SOUTH) * FH;
class Flat extends Stage {
  constructor(root, hooks, world) {
    super(root, hooks);
    this.kind = "flat"; this.mid = 0.5; this.scale = 1;
    let d = "";
    for (const c of world.countries) for (const ring of c.rings) { let last = null; for (const [lon, lat] of ring) { const x = flatX(lon), y = flatY(lat); d += `${last === null || Math.abs(x - last) > FW / 2 ? "M" : "L"}${x.toFixed(1)} ${y.toFixed(1)}`; last = x; } }
    this.land = new Path2D(d);
    this.dark = h("canvas", { width: 360, height: 138 });
    let p = null;
    this.canvas.addEventListener("pointerdown", (e) => { p = e.clientX; this.canvas.setPointerCapture(e.pointerId); });
    this.canvas.addEventListener("pointermove", (e) => { if (p === null) return; this.mid -= (e.clientX - p) / this.size[0] / this.scale; p = e.clientX; this.fix(); this.draw(); });
    this.canvas.addEventListener("pointerup", () => { p = null; });
  }
  resize() { const [w, t] = this.size, r = Math.min(devicePixelRatio, 2); this.canvas.width = w * r; this.canvas.height = t * r; }
  fix() { const half = 0.5 / this.scale; this.mid = Math.max(half, Math.min(1 - half, this.mid)); }
  xy(lat, lon) { const [w, t] = this.size, k = w / FW * this.scale; return [(flatX(lon) - this.mid * FW) * k + w / 2, (flatY(lat) - FH / 2) * k + t / 2]; }
  spot(n) { const [x, y] = this.xy(n.at.lat, n.at.lon); return { x, y: y - (n.tall ? n.tall * 11 + 6 : 0), seen: x > 0 && x < this.size[0] }; }
  near() { return 38; }
  gap(a, b) { const p = this.xy(a.lat, a.lon), q = this.xy(b.lat, b.lon); return Math.hypot(p[0] - q[0], p[1] - q[1]); }
  paint() { shade(this.dark, this.pic.now, (v) => NORTH - v * (NORTH - SOUTH), -168); }
  render() {
    const c = this.canvas.getContext("2d"), r = Math.min(devicePixelRatio, 2), [w, t] = this.size, k = w / FW * this.scale;
    c.setTransform(r, 0, 0, r, 0, 0); c.clearRect(0, 0, w, t); c.fillStyle = css("--sea"); c.fillRect(0, 0, w, t);
    c.save(); c.translate(w / 2 - this.mid * FW * k, t / 2 - FH / 2 * k); c.scale(k, k); c.fillStyle = css("--land"); c.fill(this.land, "evenodd"); c.strokeStyle = css("--edge"); c.lineWidth = 0.6 / k; c.stroke(this.land); c.drawImage(this.dark, 0, 0, FW, FH); c.restore();
    for (const l of this.pic.links) { const a = this.xy(l.from.lat, l.from.lon), b = this.xy(l.to.lat, l.to.lon); c.beginPath(); c.moveTo(...a); c.quadraticCurveTo((a[0] + b[0]) / 2, Math.min(a[1], b[1]) - Math.abs(a[0] - b[0]) * 0.22, ...b); c.strokeStyle = l.tone ? css("--" + l.tone) : css(l.on ? "--ink" : "--edge"); c.lineWidth = l.on ? 2.2 : 1.2; c.stroke(); }
    if (!this.hooks.pin) for (const g of this.clusters) { const [x, y] = this.xy(g[0].lat, g[0].lon), eds = g.flatMap((m) => m.eds), bs = blocks({ eds }, Math.max(this.per, Math.ceil(eds.length / STACK))); c.strokeStyle = css("--ink"); c.lineWidth = 1.4; c.beginPath(); c.moveTo(x, y); c.lineTo(x, y - bs.length * 11 - 4); c.stroke(); bs.forEach((b, i) => { c.fillStyle = css("--" + (b.dim ? "edge" : b.tone)); c.fillRect(x - (b.on ? 11 : 8), y - 13 - i * 11, b.on ? 22 : 16, 9); }); }
    for (const p of this.live()) { const [x, y] = this.xy(p.lat, p.lon), q = calm() ? 0.5 : (performance.now() - p.t0) / p.ms; c.globalAlpha = calm() ? 1 : 1 - q; c.strokeStyle = css("--" + p.tone); c.lineWidth = 3; c.beginPath(); c.arc(x, y, 8 + q * 26, 0, 7); c.stroke(); c.globalAlpha = 1; }
    return !calm() && this.pulses.length > 0;
  }
  turn(x) { this.mid += x / 360 / this.scale; this.fix(); this.draw(); }
  zoom(f) { this.scale = Math.max(1, Math.min(6, this.scale / f)); this.fix(); this.groups(); this.draw(); }
  show(list, close) { const xs = list.filter((x) => x.lat != null).map((x) => flatX(x.lon) / FW); if (!xs.length) return; this.mid = xs.reduce((a, b) => a + b, 0) / xs.length; this.scale = close ? Math.min(6, 0.6 / Math.max(0.1, Math.max(...xs) - Math.min(...xs))) : 1; this.fix(); this.groups(); this.draw(); }
  near2(g) { this.show(g, true); }
  reach(g) { const x = this.xy(g[0].lat, g[0].lon)[0]; if (x < 0 || x > this.size[0]) this.show(g); }
  all() { this.mid = 0.5; this.scale = 1; this.groups(); this.draw(); }
}

/** The globe where the device can draw it, otherwise the flat map with the same labels, colours and actions. */
export async function openStage(root, hooks, flat = false) {
  const world = await countries();
  if (!flat && document.createElement("canvas").getContext("webgl2")) try { return new Globe(root, hooks, await import("/vendor/three.module.js"), world); } catch { /* no 3D here: the flat map shows the same */ }
  return new Flat(root, hooks, world);
}

/** Keeps one picture for one page: made when its place stands on the page, and thrown away with it. */
export class Holder {
  stage = null; busy = false;
  /** Answers true when a new picture was made just now. */
  async at(root, hooks, flat) {
    if (!root || this.stage?.root === root || this.busy) return false;
    this.close();
    this.busy = true;
    let s;
    try { s = await openStage(root, hooks, flat); } catch { return false; } finally { this.busy = false; } // the next time the page is drawn tries again
    if ($("#stage") !== root) { s.close(); return false; }
    root.dataset.kind = s.kind;
    this.stage = s;
    return true;
  }
  close() { this.stage?.close(); this.stage = null; }
}
