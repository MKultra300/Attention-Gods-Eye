"""Pack the five pinned review bundles into a single offline HTML document."""

import base64
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data: blob:; media-src blob:; style-src 'unsafe-inline'; script-src 'sha256-@HASH@'; base-uri 'none'; form-action 'none'">
<title>ATTENTION · God’s Eye | Offline screening room</title>
<style>
:root{color-scheme:dark;--line:#253149;--ink:#f2f6ff;--blue:#8ec1ff;--muted:#afbed5}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at 18% 0,#12264b 0,transparent 48%),#080c14;color:var(--ink);font:15px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif}
header,main,footer{max-width:1130px;padding:0 4vw;margin:auto}header,nav,.brand,.links,.heading,.flags{display:flex;align-items:center;gap:10px}
header,.heading{justify-content:space-between}header{padding-top:21px;padding-bottom:21px;border-bottom:1px solid var(--line)}
.brand{gap:11px;line-height:1.35}.brand strong{letter-spacing:.075em;font-size:17px}.brand small{letter-spacing:.24em;display:block;color:var(--blue);font-size:11px;font-weight:650}
header img{width:46px;height:46px}header span,.hold{color:#ffca80;background:#412c1b99;border:1px solid #7653357d;padding:5px 11px;border-radius:7px;font-size:12px;font-weight:600}
.heading{margin:23px 0 18px;flex-wrap:wrap}h1,h2,h3,p{margin:0}h1{font-size:clamp(24px,3vw,31px);letter-spacing:-.035em;font-weight:640}
h2{font-size:clamp(23px,2.5vw,29px);letter-spacing:-.025em;line-height:1.25;margin:15px 0 12px}h3{font-size:16px;letter-spacing:-.015em;font-weight:610}p{color:var(--muted);font-size:14px}
button,a{font:inherit;font-size:14px;color:var(--ink);padding:10px 14px;background:#121e31;border:1px solid #30405b;border-radius:10px;cursor:pointer;text-decoration:none;text-align:center}
button:hover,a:hover{background:#223552}button[aria-pressed=true]{color:#daebff;background:#193a71;border-color:#5489ef}
button:focus-visible,a:focus-visible,video:focus-visible{outline:3px solid #8ddfff;outline-offset:3px}
nav{flex-wrap:wrap;gap:8px}nav button{flex:1;font-weight:550}nav small{font-size:11px;margin-right:8px;color:#a5bade;font-weight:700}
.grid{display:grid;grid-template-columns:minmax(250px,332px) minmax(0,1fr);gap:26px;align-items:start;margin-top:21px}
video{display:block;width:100%;aspect-ratio:9/16;background:#040810;border-radius:15px;box-shadow:0 0 0 1px #283851}
.links{margin-top:15px;gap:8px;flex-wrap:wrap}.links a{flex:1;padding:10px 8px;font-size:13px}.links a:first-child{flex:1.35;background:#2465d9;color:white;font-weight:600;border-color:#4787f7}
.links a:hover{border-color:#86bbff}
.panel{background:#101724;border:1px solid var(--line);border-radius:16px;padding:22px;margin-bottom:15px}
.flags{gap:13px;flex-wrap:wrap}.label{color:var(--blue);font-size:12px;font-weight:650;letter-spacing:.08em;text-transform:uppercase}
#cues{margin:12px -10px -10px}.cue{display:flex;gap:15px;align-items:center;text-align:left;background:none;border-color:transparent;border-top-color:#243044;border-radius:0;width:100%;padding:13px 10px}
.cue[aria-current=true],.cue:hover{border-color:#2b4e81;background:#152d50;border-radius:8px}
time{font-size:13px;min-width:32px;font-variant-numeric:tabular-nums;color:#99b5db}.cue[aria-current=true] time{color:#b1dcff}
footer{padding-top:10px;padding-bottom:38px;color:var(--muted);font-size:13px}
#error{color:#ffce91;margin-top:9px}
@media(max-width:730px){.grid{grid-template-columns:1fr;gap:20px}.film{max-width:305px;width:100%;margin:auto}.heading{margin-top:18px;gap:1px}.panel{padding:17px}nav button{flex:auto;padding:8px 11px}nav small{display:none}.brand strong{font-size:15px}.brand small{font-size:10px}header img{width:37px;height:37px}header span{font-size:11px;padding:5px 7px}.brand{gap:6px}header{padding-top:13px;padding-bottom:13px}}
</style>
</head>
<body>
<header><div class="brand"><img src="data:image/svg+xml;base64,@LOGO@" alt=""><div><strong>ATTENTION</strong><small>GOD’S EYE</small></div></div><span>Publishing blocked</span></header>
<main>
<div class="heading"><h1>Offline screening room</h1><p>Read-only · Five silent editions · 37 seconds</p></div>
<nav aria-label="Choose an edition" id="languages"></nav>
<noscript>This offline reader needs JavaScript. You can also open the five MP4 files separately.</noscript>
<div class="grid">
<section class="film" aria-label="Film preview">
<video id="player" controls playsinline preload="metadata" width="720" style="height:auto"></video>
<div id="error" role="status"></div>
<div class="links"><a id="movie">Save MP4</a><a id="caption">Captions</a><a id="cover">Cover</a></div>
</section>
<div>
<article class="panel" aria-live="polite">
<div class="flags"><span class="label" id="edition"></span><span class="hold">Human review pending</span></div>
<h2 id="title"></h2><p id="description"></p>
</article>
<section class="panel" aria-label="Caption cues">
<h3>Jump to a caption</h3>
<p>Select a line to move the player to that moment.</p><div id="cues"></div>
</section></div></div>
</main>
<footer>Local review copies only. This reader has no accounts, network access, spending or publishing controls. Commercial rights and editorial approval remain unconfirmed. Saving a file does not authorize distribution.</footer>
<script type="application/json" id="data">@DATA@</script>
<script>@SCRIPT@</script>
</body></html>
"""

SCRIPT = """'use strict';
const el = id => document.getElementById(id);
const data = JSON.parse(el('data').textContent), player = el('player');
const downloads = [['movie','mp4','video/mp4'], ['cover','jpg','image/jpeg'], ['caption','vtt','text/vtt']];
let selected, urls = [];
function choose(lang) {
  if (selected === lang) return;
  selected = lang;
  const item = data[lang];
  player.pause();
  for (const btn of el('languages').children) btn.setAttribute('aria-pressed', String(btn.dataset.lang === lang));
  el('edition').textContent = item.label + ' · ' + item.market;
  for (const id of ['title','description']) {
    el(id).textContent = item[id];
    el(id).lang = lang;
  }
  const previous = urls;
  urls = downloads.map(([id,ext,type])=>{
    const bytes = atob(item[ext]), array = new Uint8Array(bytes.length);
    for (let j=0; j<array.length; j++) array[j] = bytes.charCodeAt(j);
    const url = URL.createObjectURL(new Blob([array], {type}));
    el(id).href = url;
    el(id).download = 'Dallas-eclipse-' + lang + '.' + ext;
    return url;
  });
  el('error').textContent = '';
  player.setAttribute('aria-label', item.label + ' silent short with visible captions');
  player.poster = urls[1];
  player.src = urls[0];
  player.load();
  previous.forEach(url=>URL.revokeObjectURL(url));
  el('cues').replaceChildren();
  for (const cue of item.segments) {
    const b = document.createElement('button'), stamp = document.createElement('time'), text = document.createElement('span');
    b.className = 'cue';
    b.dataset.start = cue.start;
    b.dataset.end = cue.end;
    stamp.textContent = '0:' + String(cue.start).padStart(2,'0');
    text.textContent = cue.text.replace(/\\n/g,' ');
    text.lang = lang;
    b.append(stamp,text);
    b.onclick = () => {
      player.currentTime = cue.start;
      if (innerWidth <= 730) player.scrollIntoView({block:'center'});
      player.focus({preventScroll:true});
    };
    el('cues').append(b);
  }
  mark();
}
function mark() {
  for (const b of el('cues').children) b.setAttribute('aria-current', String(player.currentTime >= +b.dataset.start && player.currentTime < +b.dataset.end));
}
player.ontimeupdate = mark;
player.onerror = () => { el('error').textContent = 'Preview unavailable. Save the MP4 and open it in a local video player.'; };
for (const [lang,item] of Object.entries(data)) {
  const b = document.createElement('button'), code = document.createElement('small');
  b.dataset.lang = lang;
  code.textContent = lang.toUpperCase();
  b.append(code, item.label);
  b.onclick = () => choose(lang);
  el('languages').append(b);
}
choose('en');"""


def b64(raw):
    return base64.b64encode(raw).decode("ascii")


def build(path):
    pins = json.loads((ROOT / "evidence/media.json").read_bytes())
    data = {}
    for lang, label, market in [
        ("en", "English", "United States"),
        ("ko", "Korean", "South Korea"),
        ("vi", "Vietnamese", "Vietnam"),
        ("ja", "Japanese", "Japan"),
        ("hi", "Hindi", "India"),
    ]:
        parts = {ext: (ROOT / "media" / f"{lang}.{ext}").read_bytes() for ext in ("mp4", "jpg", "vtt", "json")}
        actual = hashlib.sha256(b"".join(hashlib.sha256(raw).digest() for raw in parts.values())).hexdigest()
        if actual != pins[lang]:
            raise ValueError(f"Review bundle mismatch for {lang}")
        info = json.loads(parts.pop("json"))
        data[lang] = dict(label=label, market=market, title=info["title"], description=info["description"],
                          segments=info["segments"], **{ext: b64(content) for ext, content in parts.items()})
    doc = PAGE.replace("@HASH@", b64(hashlib.sha256(SCRIPT.encode()).digest()))
    doc = doc.replace("@LOGO@", b64((ROOT / "deploy/attention.svg").read_bytes())).replace("@SCRIPT@", SCRIPT)
    doc = doc.replace("@DATA@", json.dumps(data, separators=(",", ":")).replace("<", "\\u003c"))
    path.write_bytes(doc.encode("utf-8"))


if __name__ == "__main__":
    build(Path(sys.argv[1]))
