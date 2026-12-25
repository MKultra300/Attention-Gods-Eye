// Orthographic unit sphere. Natural Earth land, representative city coordinates.
// Lines connect editions to the common story, never to measured viewer traffic.
const points = {
  en: [-96.797, 32.777, "United States", 65, 18],
  vi: [105.834, 21.028, "Vietnam", -42, 63],
  hi: [77.209, 28.614, "India", -88, -8],
  ko: [126.978, 37.567, "South Korea", -40, -70],
  ja: [139.692, 35.69, "Japan", 37, 26],
};
const rad = Math.PI / 180,
  clamp = (x, a, b) => Math.min(b, Math.max(a, x));
let dots;
async function loadLand() {
  if (dots) return dots;
  const res = await fetch("/land.json"),
    polys = await res.json();
  const c = document.createElement("canvas");
  c.width = 2160;
  c.height = 1080;
  const ctx = c.getContext("2d", { willReadFrequently: true });
  for (const poly of polys) {
    ctx.beginPath();
    for (const [x, y] of poly) ctx.lineTo((x + 180) * 6, (90 - y) * 6);
    ctx.closePath();
    ctx.fill();
  }
  const data = ctx.getImageData(0, 0, 2160, 1080).data;
  const land = [];
  for (let lat = -87; lat < 86; lat += 0.89) {
    const h = Math.cos(lat * rad),
      v = Math.sin(lat * rad);
    for (let lon = -180; lon < 180; lon += 0.94 / h) {
      const i =
        4 * (Math.floor((90 - lat) * 6) * 2160 + Math.floor((lon + 180) * 6)) +
        3;
      if (data[i] > 86)
        land.push([
          h * Math.cos(lon * rad),
          v,
          h * Math.sin(lon * rad),
          !data[i + 16] || !data[i - 16] || !data[i + 25920] || !data[i - 25920]
            ? 1
            : 0,
        ]);
    }
  }
  return (dots = land);
}
export function mount(el, prefs, save, status) {
  const canvas = el.querySelector("canvas"),
    ctx = canvas.getContext("2d"),
    labels = el.querySelector(".maplabels");
  let { lon = 158, lat = 43, zoom = 1 } = prefs.globe || {};
  let w,
    h,
    r,
    x,
    y,
    drag,
    frame = 0,
    dead = false,
    land = [];
  const nodes = {};
  for (const [id, [, , name]] of Object.entries(points)) {
    const b = (nodes[id] = document.createElement("button"));
    b.className = "pin" + (id === prefs.lang ? " selected" : "");
    b.dataset.edition = id;
    b.title = "Open " + name + " edition · " + status(id);
    b.innerHTML =
      '<i class="dot ' +
      (status(id) === "Review" ? "gold" : "red") +
      '"></i>' +
      name;
    labels.append(b);
  }
  function paint() {
    frame = 0;
    if (dead) return;
    const dpr = Math.min(devicePixelRatio, 2);
    w = el.clientWidth;
    h = el.clientHeight;
    if (!w || !h) return;
    if (
      canvas.width !== Math.floor(w * dpr) ||
      canvas.height !== Math.floor(h * dpr)
    ) {
      canvas.width = w * dpr;
      canvas.height = h * dpr;
    }
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);
    r = Math.min(w * 0.34, h * 0.425) * zoom;
    x = w * 0.5;
    y = h * 0.515;
    const s = Math.sin(lon * rad),
      c = Math.cos(lon * rad),
      a = Math.sin(lat * rad),
      b = Math.cos(lat * rad);
    function pos(l, t) {
      const H = Math.cos(t * rad),
        V = Math.sin(t * rad),
        f = H * Math.cos((l - lon) * rad);
      return [
        x + r * H * Math.sin((l - lon) * rad),
        y + r * (f * a - V * b),
        f * b + V * a,
      ];
    }
    function circle(X, Y, R, col, stroke = false) {
      ctx.beginPath();
      ctx.arc(X, Y, R, 0, 2 * Math.PI);
      if (stroke) {
        ctx.strokeStyle = col;
        ctx.stroke();
      } else {
        ctx.fillStyle = col;
        ctx.fill();
      }
    }
    function glow(X, Y, R, col) {
      const g = ctx.createRadialGradient(X, Y, 0, X, Y, R);
      g.addColorStop(0, col);
      g.addColorStop(1, col.slice(0, 7) + "00");
      circle(X, Y, R, g);
    }
    let rand = 658;
    const next = () => {
      rand = (rand * 16807) % 2147483647;
      return rand / 2147483647;
    };
    for (let i = 0; i < 950; i++) {
      ctx.fillStyle = "rgba(156,196,255," + (0.12 + next() * 0.53) + ")";
      const size = 0.28 + next() * 1.05;
      ctx.fillRect(next() * w, next() * h, size, size);
    }
    let g = ctx.createRadialGradient(x, y, r * 0.88, x, y, r * 1.42);
    g.addColorStop(0, "#2579fba6");
    g.addColorStop(0.25, "#166cff4a");
    g.addColorStop(1, "#2468de00");
    circle(x, y, r * 1.42, g);
    ctx.lineWidth = 0.7;
    for (let i = 0; i < 3; i++) {
      ctx.beginPath();
      ctx.ellipse(
        x,
        y,
        r * (1.38 + i * 0.21),
        r * (0.49 + i * 0.24),
        -0.39 + i * 0.1,
        0,
        Math.PI * 2,
      );
      ctx.strokeStyle = ["#4167a84f", "#486da542", "#496eb032"][i];
      ctx.stroke();
    }
    g = ctx.createRadialGradient(x - r * 0.18, y - r * 0.13, 0, x, y, r);
    for (const [at, col] of [
      [0, "#06162e"],
      [0.68, "#0b2552"],
      [0.93, "#123a7a"],
      [0.98, "#1753a5"],
      [1, "#4799f3"],
    ])
      g.addColorStop(at, col);
    circle(x, y, r, g);
    ctx.strokeStyle = "#689aff38";
    ctx.lineWidth = 0.7;
    function grid(fn) {
      ctx.beginPath();
      let seen = false;
      for (let t = -180; t <= 180; t += 2) {
        const [X, Y, Z] = fn(t);
        if (Z >= 0) {
          if (seen) ctx.lineTo(X, Y);
          else ctx.moveTo(X, Y);
        }
        seen = Z >= 0;
      }
      ctx.stroke();
    }
    for (let i = -75; i <= 75; i += 15) grid((t) => pos(t, i));
    for (let i = 0; i < 180; i += 15) grid((t) => pos(i, t));
    const colors = [
      "#216aca",
      "#317ce5",
      "#4390f4",
      "#579fff",
      "#74b9ff",
      "#a1dbff",
    ];
    for (const [u, v, q, edge] of land) {
      const f = u * c + q * s,
        z = f * b + v * a;
      if (z <= 0) continue;
      const X = x + r * (q * c - u * s),
        Y = y + r * (f * a - v * b);
      const intensity = next(),
        size = Math.max(0.8, r * 0.009) * (0.55 + 0.45 * z + 0.25 * intensity);
      ctx.fillStyle =
        colors[
          edge
            ? 5
            : clamp(Math.floor(intensity * 3 + 1.6 - ((Y - y) / r) * 1.8), 0, 4)
        ];
      ctx.fillRect(X - size / 2, Y - size / 2, size, size);
    }
    ctx.lineWidth = 1.1;
    circle(x, y, r, "#8dc5ffb8", true);
    glow(x - r * 0.6, y - r * 0.78, r * 0.42, "#4c9fff80");
    const p = Object.fromEntries(
      Object.entries(points).map(([k, v]) => [k, pos(v[0], v[1])]),
    );
    const [ex, ey, ez] = p.en;
    if (ez >= 0)
      for (const [i, id] of ["hi", "ko", "ja", "vi"].entries()) {
        const [X, Y, Z] = p[id];
        if (Z < 0) continue;
        const bend = r * [0.71, 0.46, 0.26, 0.1][i];
        ctx.beginPath();
        ctx.moveTo(ex, ey);
        ctx.quadraticCurveTo((X + ex) / 2, (Y + ey) / 2 - bend, X, Y);
        ctx.strokeStyle = ["#72b7ffda", "#aed4ffe0", "#67aeffbf", "#589cffad"][
          i
        ];
        ctx.lineWidth = 1.1;
        ctx.stroke();
      }
    const boxes = [];
    for (const [id, [X, Y, Z]] of Object.entries(p)) {
      const node = nodes[id];
      node.hidden = Z < 0 || X < 0 || Y < 0 || X > w || Y > h;
      if (node.hidden) continue;
      const size = node.offsetWidth / 2,
        factor = clamp(w / 585, 0.75, 1.25);
      let left = clamp(X + points[id][3] * factor, size + 7, w - size - 7),
        top = clamp(
          Y +
            points[id][4] * factor +
            (w < 480 ? { ja: 22, hi: 20, en: -32 }[id] || 0 : 0),
          77,
          h - 55,
        );
      for (
        let n = 0;
        n < 7 &&
        boxes.some(
          ([L, T, S]) =>
            Math.abs(T - top) < 32 && Math.abs(L - left) < size + S + 5,
        );
        n++
      )
        top += top < h - 87 ? 32 : -97;
      boxes.push([left, top, size]);
      node.style.left = left + "px";
      node.style.top = top + "px";
      ctx.beginPath();
      ctx.moveTo(X, Y);
      ctx.lineTo(left, top);
      ctx.strokeStyle = "#8dbaffb0";
      ctx.lineWidth = 1;
      ctx.stroke();
      const col = status(id) === "Review" ? "#ffc273" : "#ff7879";
      glow(X, Y, 22, col + "88");
      circle(X, Y, 10, col + "42");
      circle(X, Y, 6, col);
      circle(X, Y, 3, "#fff8e7");
    }
  }
  const repaint = () => {
    if (!frame) frame = requestAnimationFrame(paint);
  };
  const persist = () => {
    prefs.globe = { lon, lat, zoom };
    save();
  };
  canvas.onpointerdown = (e) => {
    drag = [e.clientX, e.clientY, lon, lat];
    canvas.setPointerCapture(e.pointerId);
  };
  canvas.onpointermove = (e) => {
    if (drag) {
      lon = drag[2] - (e.clientX - drag[0]) * 0.36;
      lat = clamp(drag[3] + (e.clientY - drag[1]) * 0.32, -78, 78);
      repaint();
    }
  };
  canvas.onpointercancel = canvas.onpointerup = () => {
    drag = null;
    persist();
  };
  function move(k) {
    if (k === "reset") {
      lon = 158;
      lat = 43;
      zoom = 1;
    }
    if (k === "+" || k === "-")
      zoom = clamp(zoom + (k === "+" ? 0.16 : -0.16), 0.6, 1.7);
    if (k === "ArrowRight" || k === "ArrowLeft")
      lon += k === "ArrowRight" ? 10 : -10;
    if (k === "ArrowUp" || k === "ArrowDown")
      lat = clamp(lat + (k === "ArrowUp" ? 10 : -10), -78, 78);
    repaint();
    persist();
  }
  canvas.onkeydown = (e) => {
    if (
      [
        "ArrowRight",
        "ArrowLeft",
        "ArrowDown",
        "ArrowUp",
        "+",
        "-",
        "Home",
      ].includes(e.key)
    ) {
      move(e.key === "Home" ? "reset" : e.key);
      e.preventDefault();
    }
  };
  el.querySelectorAll("[data-map]").forEach(
    (btn) => (btn.onclick = () => move(btn.dataset.map)),
  );
  const observer = new ResizeObserver(repaint);
  observer.observe(el);
  loadLand()
    .then((v) => {
      if (!dead) {
        land = v;
        repaint();
      }
    })
    .catch(() => {
      el.querySelector(".tiny").textContent = "Map unavailable · use 2D";
    });
  return () => {
    dead = true;
    observer.disconnect();
    cancelAnimationFrame(frame);
  };
}
