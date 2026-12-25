import { mount } from "./map.js";
const $ = (id) => document.getElementById(id);
const esc = (x) =>
  String(x ?? "").replace(
    /[&<>"']/g,
    (a) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        a
      ],
  );
const i = (name) =>
  '<svg aria-hidden="true"><use href="/icons.svg#' + name + '"/></svg>';
const dot = (c) => '<i class="dot ' + c + '"></i>';
const pill = (t, c = "blue", icon) =>
  '<span class="pill ' +
  c +
  '">' +
  (icon ? i(icon) : dot("")) +
  esc(t) +
  "</span>";
const tag = (icon, c) => '<span class="badge ' + c + '">' + i(icon) + "</span>";
const btn = (label, act, icon, cls = "outline", disabled = "") =>
  '<button data-act="' +
  act +
  '" class="' +
  cls +
  '" ' +
  (disabled ? 'disabled title="' + esc(disabled) + '"' : "") +
  ">" +
  (icon ? i(icon) : "") +
  esc(label) +
  "</button>";
const nav = (label, page, cls = "link", icon = "arrow-right") =>
  '<button data-page="' +
  page +
  '" class="' +
  cls +
  '">' +
  label +
  i(icon) +
  "</button>";
const card = (title, inside, action = "", icon = "") =>
  '<div class="card"><div class="cardhead bar"><h2>' +
  (icon ? i(icon) : "") +
  title +
  "</h2>" +
  action +
  "</div>" +
  inside +
  "</div>";
const box = (x) => '<div class="pad text">' + x + "</div>";
const fact = (label, val, icon, hint = "") =>
  '<div class="fact"><div class="row">' +
  i(icon) +
  esc(label) +
  '</div><div class="big">' +
  esc(val) +
  "</div>" +
  (hint ? "<small>" + esc(hint) + "</small>" : "") +
  "</div>";
const table = (head, rows) =>
  '<div class="scroll"><table><thead><tr>' +
  head.map((x) => "<th>" + x + "</th>").join("") +
  "</tr></thead><tbody>" +
  rows
    .map((r) => "<tr>" + r.map((c) => "<td>" + c + "</td>").join("") + "</tr>")
    .join("") +
  "</tbody></table></div>";
const opts = (items, v) =>
  items
    .map(
      (x) =>
        "<option " + (x === v ? "selected" : "") + ">" + esc(x) + "</option>",
    )
    .join("");
const fmt = (t) =>
  t
    ? new Date(t).toLocaleString("en-GB", {
        timeZone: "UTC",
        day: "numeric",
        month: "short",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      }) + " UTC"
    : "Unknown";
const flags = { en: "🇺🇸", ko: "🇰🇷", vi: "🇻🇳", ja: "🇯🇵", hi: "🇮🇳" };
const pages = {
  home: ["Overview", "layout-dashboard"],
  discover: ["Discovery", "radar"],
  studio: ["Studio", "clapperboard"],
  delivery: ["Delivery", "send"],
  results: ["Analytics", "chart-no-axes-combined"],
  inbox: ["Decision inbox", "inbox"],
  flow: ["Workflows", "workflow"],
  changes: ["Change Center", "blocks"],
  proof: ["Checks & proof", "shield-check"],
  system: ["System", "settings-2"],
  guide: ["Operator guide", "book-open"],
};
let S,
  C,
  P,
  cleanupMap,
  online = true,
  lastPoll = 0,
  lastToast,
  results = null,
  replay,
  frame,
  sessionID = 0;
const brand =
  '<svg viewBox="0 0 48 46" stroke="none"><defs><linearGradient id="eye"><stop stop-color="#7adeff"/><stop offset="1" stop-color="#4771ff"/></linearGradient></defs><path fill="url(#eye)" stroke="none" d="M0 23Q24 -12 48 23Q24 58 0 23M6 23Q24 47 42 23Q24 -1 6 23Z"/><circle cx="24" cy="23" r="10.7" fill="url(#eye)" stroke="none"/><circle cx="24" cy="23" r="5.4" fill="#0c111c" stroke="none"/><circle cx="27" cy="19" r="2.2" fill="white" stroke="none"/></svg><div><b>ATTENTION</b><span>GOD’S EYE</span></div>';
document
  .querySelectorAll(".brand")
  .forEach((b, n) => (b.innerHTML = brand.replaceAll("eye", "mark" + n)));
function toast(text) {
  $("toast").textContent = text;
  $("toast").hidden = false;
  clearTimeout(lastToast);
  lastToast = setTimeout(() => ($("toast").hidden = true), 4500);
}
function signout() {
  sessionID++;
  cleanupMap?.();
  $("modal").close();
  $("shell").hidden = true;
  $("signin").hidden = false;
  $("main").innerHTML = "";
  $("asidefoot").innerHTML = "";
  $("modal").innerHTML = "";
  S = C = P = results = replay = null;
}
async function api(path, data) {
  const r = await fetch(
    "/" + path,
    data
      ? {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Attention": "local",
          },
          body: JSON.stringify(data),
          signal: AbortSignal.timeout(5000),
        }
      : { signal: AbortSignal.timeout(4000) },
  );
  const out = await r.json();
  if (!r.ok) {
    if (r.status === 403 && path === "state") signout();
    throw new Error(out.error || "Unavailable");
  }
  return out;
}
function save() {
  localStorage.setItem("attention.v1." + S.space, JSON.stringify(P));
}
function status(id) {
  return !C.integrity[id] ? "Mismatch" : S.edits[id]?.status || "Review";
}
const list = () => Object.values(C.editions);
function editionBar() {
  return (
    '<div class="langs">' +
    list()
      .map(
        (e) =>
          '<button data-edition="' +
          e.lang +
          '" class="lang ' +
          (P.lang === e.lang ? "on" : "") +
          '" aria-pressed="' +
          (P.lang === e.lang) +
          '"><b>' +
          flags[e.lang] +
          "</b>" +
          e.language +
          "</button>",
      )
      .join("") +
    "</div>"
  );
}
function badgeStatus(lang) {
  return pill(status(lang), status(lang) === "Review" ? "gold" : "red");
}
const access = (a) =>
  S.allowed.includes(a) ? "" : "Requires a different role";
function decisions() {
  const unsafe = list().filter(
    (e) => !C.integrity[e.lang] || status(e.lang) === "Recalled",
  );
  const listItems = [
    [
      "languages",
      "gold",
      "Review five editions",
      "Language sign-off is missing for all five silent previews.",
      "studio",
      "Editorial reviewer",
      "Before any release",
      "Open each video and check meaning, timing, readability and pronunciation if narration is added.",
    ],
    [
      "unplug",
      "blue",
      "Connect a destination",
      "YouTube Shorts has no authorized account. Delivery is blocked.",
      "delivery",
      "Account owner",
      "Before scheduling",
      "Verify account, current terms, requested visibility and audience. No provider writes are available in this build.",
    ],
    [
      "radio-tower",
      "violet",
      "Verify source access",
      "No live feeds are connected. Rising stories are unknown.",
      "discover",
      "Data owner",
      "Before the next hourly run",
      "Document permitted access, retention, market and expiry for each source. The replay runs on test data only.",
    ],
  ];
  if (unsafe.length)
    listItems.unshift([
      "shield-alert",
      "red",
      "Inspect frozen media",
      unsafe.length + " editions need isolation.",
      "proof",
      "Owner",
      "Immediately",
      "Match the release to a trusted reference before restoring access.",
    ]);
  if (S.observation.health === "lost" || S.observation.health === "unavailable")
    listItems.unshift([
      "triangle-alert",
      "red",
      "Restore hourly checks",
      "The collector is unavailable.",
      "system",
      "Operator",
      "Within 5 minutes",
      "Restart the local service and inspect missed slots.",
    ]);
  return listItems;
}
function chrome() {
  const stopped = S.safe.stopped,
    paused = S.safe.paused.includes(S.config.channel);
  $("nav").innerHTML = Object.entries(pages)
    .map(
      ([k, [label, icon]]) =>
        (["home", "inbox", "system"].includes(k)
          ? '<div class="navtitle eyebrow">' +
            { home: "Workspace", inbox: "Operations", system: "Support" }[k] +
            "</div>"
          : "") +
        '<button data-page="' +
        k +
        '" class="navbtn ' +
        (P.page === k ? "active" : "") +
        '" ' +
        (P.page === k ? 'aria-current="page"' : "") +
        ">" +
        i(icon) +
        label +
        (k === "inbox"
          ? '<span class="count">' + decisions().length + "</span>"
          : "") +
        "</button>",
    )
    .join("");
  $("asidefoot").innerHTML =
    '<div class="local"><div class="row">' +
    dot(online ? "green" : "red") +
    "<b>" +
    (online ? "Local studio" : "Connection lost") +
    '</b></div>Publishing & spend off</div><button class="user" data-act="account"><span class="avatar">' +
    S.role[0].toUpperCase() +
    '</span><span class="grow">' +
    (S.space === "lab" ? "Trial" : "Main") +
    " studio<small>" +
    S.role +
    "</small></span>" +
    i("chevrons-up-down") +
    "</button>";
  $("mode").innerHTML = i("shield-check") + S.config.mode + " mode";
  $("search").innerHTML =
    i("search") + "<span>Search workspace</span> <kbd>Ctrl K</kbd>";
  $("search").setAttribute("aria-label", "Search workspace Ctrl K");
  $("menubtn").innerHTML = i("menu");
  $("pause").innerHTML = i("pause") + (paused ? "Paused" : "Pause channel");
  $("pause").disabled = !!access("pause") || paused || !online;
  $("pause").title = access("pause") || S.config.channel;
  $("stop").innerHTML =
    i("square") + (stopped ? "Stopped" : "Stop all publishing");
  $("stop").disabled = !!access("stop") || stopped;
  $("stop").title = access("stop") || "Stop all publishing";
  $("alert").hidden = online && !stopped && !paused;
  $("alert").textContent = !online
    ? "Offline · Stop and provider state unconfirmed. Reconnect to verify."
    : stopped
      ? "Stop committed · Publishing remains off across restart. See Delivery for receipts."
      : paused
        ? S.config.channel +
          " paused · Authorization required before any release."
        : "";
  $("main").setAttribute("aria-label", pages[P.page][0]);
}
function clock() {
  return (
    '<span class="clock">' +
    i("clock-3") +
    '<time id="clock">' +
    fmt(S.time) +
    "</time></span>"
  );
}
function heading(t, sub, action = clock()) {
  return (
    '<div class="bar heading"><div><h1>' +
    t +
    '</h1><p class="muted">' +
    sub +
    "</p></div>" +
    action +
    "</div>"
  );
}
function mapBlock() {
  return (
    '<div class="card map" id="world"><div class="bar cardhead"><h2>' +
    i("earth") +
    'Edition map</h2><div class="tabs"><button data-act="3d" class="' +
    (P.view === "3d" ? "on" : "") +
    '">' +
    i("globe") +
    '3D</button><button data-act="2d" class="' +
    (P.view === "2d" ? "on" : "") +
    '">' +
    i("list") +
    "2D</button></div></div>" +
    (P.view === "3d"
      ? '<span class="tiny">5 target markets</span><canvas tabindex="0" role="img" aria-label="Globe of five edition markets. Drag or use arrows to rotate, plus and minus to zoom. Home to reset."></canvas><div class="maplabels"></div><div class="maptools">' +
        [
          ["+", "plus", "Zoom in"],
          ["-", "minus", "Zoom out"],
          ["reset", "locate-fixed", "Reset globe"],
        ]
          .map(
            ([k, icon, l]) =>
              '<button class="icon" data-map="' +
              k +
              '" aria-label="' +
              l +
              '" title="' +
              l +
              '">' +
              i(icon) +
              "</button>",
          )
          .join("") +
        "</div>"
      : '<div class="maptable">' +
        list()
          .map(
            (e) =>
              '<button data-edition="' +
              e.lang +
              '">' +
              flags[e.lang] +
              " " +
              e.market +
              '<span class="muted">' +
              e.language +
              '</span><span class="spacer"></span>' +
              badgeStatus(e.lang) +
              i("chevron-right") +
              "</button>",
          )
          .join("") +
        "</div>") +
    '<div class="legend"><span class="row">' +
    dot("gold") +
    'In review</span><span class="row">' +
    dot("red") +
    'Needs attention</span><span class="spacer"></span>' +
    btn("Map key", "mapkey", "circle-help", "link") +
    "</div></div>"
  );
}
function inboxBlock() {
  return (
    '<div class="card inbox"><div class="bar cardhead"><h2>' +
    i("inbox") +
    'Decision inbox</h2><span class="count">' +
    decisions().length +
    "</span></div>" +
    decisions()
      .slice(0, 3)
      .map(
        ([icon, c, title, sub], n) =>
          '<button class="decision" data-act="decision-' +
          n +
          '">' +
          tag(icon, c) +
          '<div class="grow"><h3>' +
          title +
          "</h3><p>" +
          sub +
          "</p></div>" +
          i("chevron-right") +
          "</button>",
      )
      .join("") +
    '<div class="foot">' +
    nav("View all decisions", "inbox") +
    "</div></div>"
  );
}
function home() {
  const e = C.editions[P.lang];
  return (
    heading(
      "Command center",
      "One story across five markets. Nothing is scheduled to publish.",
    ) +
    '<div class="stack"><div class="grid overview">' +
    mapBlock() +
    inboxBlock() +
    "</div>" +
    card(
      "In production",
      '<div class="story"><button class="thumb" data-page="studio" aria-label="Preview video 0:37">' +
        (valid(e.lang) ? '<img src="/media/' + P.lang + '.jpg" alt="">' : "") +
        '<span class="play">' +
        i("play") +
        '</span><small>0:37</small></button><div class="grow"><h3>Why Dallas went dark for almost four minutes</h3><div class="row muted wrap spaced">' +
        badgeStatus(P.lang) +
        "<span>Science</span> · <span>9:16 short</span> · <span>5 editions</span></div>" +
        editionBar() +
        "</div>" +
        nav("Open studio", "studio", "primary", "arrow-right") +
        "</div>",
      nav("View evidence", "proof"),
    ) +
    '<div class="facts card">' +
    fact("Rising stories", "Unknown", "trending-up", "No live feeds") +
    fact("Scheduled", "0", "calendar-clock", "No connected accounts") +
    fact("Audience growth", "Unknown", "users", "No verified metrics") +
    fact("Reserved spend", "$0.00", "wallet", "Zero spending limit") +
    "</div></div>"
  );
}
function inbox() {
  return (
    heading("Decision inbox", "Resolve blockers without releasing anything.") +
    '<div class="stack">' +
    decisions()
      .map(
        ([ic, c, t, sub, page, owner, when, next]) =>
          '<div class="pad card"><div class="bar wrap"><div class="row">' +
          tag(ic, c) +
          "<h2>" +
          t +
          "</h2></div>" +
          nav("Open " + pages[page][0].toLowerCase(), page) +
          '</div><div class="text mt"><p>' +
          sub +
          " " +
          next +
          "</p><p><strong>" +
          owner +
          "</strong> · " +
          when +
          " · No spend authorized</p></div></div>",
      )
      .join("") +
    "</div>"
  );
}
function valid(lang) {
  return C.integrity[lang] && status(lang) !== "Recalled";
}
function renderPanel(lang) {
  const job = S.renders.jobs.find((j) => j.lang === lang);
  if (!S.renders.available)
    return '<p class="small muted">Full-resolution exports are included. Rebuilding previews requires the optional Linux render worker.</p>';
  if (job?.status === "ready")
    return (
      '<a class="btn outline" href="/preview/' +
      lang +
      '.mp4" download>Save rebuilt 360p preview</a>'
    );
  const running = ["queued", "rendering"].includes(job?.status);
  return (
    "<div>" +
    btn(
      job?.status === "failed"
        ? "Retry preview"
        : running
          ? "Preview · " + job.status
          : "Rebuild 360p preview",
      "render",
      "video",
      "outline",
      access("render") ||
        (running
          ? "In progress"
          : job?.attempts >= 4
            ? "Retry limit reached"
            : ""),
    ) +
    '<p class="small muted">Uses the original script. Zero provider charges.</p></div>'
  );
}
function studio() {
  const lang = P.lang,
    e = C.editions[lang],
    edit = S.edits[lang],
    can = valid(lang);
  const target = S.offer?.config.feature
    ? S.offer.config.captionSpeed
    : S.config.feature
      ? S.config.captionSpeed
      : 12;
  const speed = (seg) =>
    Array.from(seg.text.replaceAll("\n", " ")).length / (seg.end - seg.start);
  return (
    heading(
      "Edition studio",
      "Historical explainer · Dallas, Texas · 8 April 2024",
      nav("Delivery settings", "delivery", "outline"),
    ) +
    '<div class="stack">' +
    editionBar() +
    '<div class="preview"><div class="stack"><div class="player">' +
    (can
      ? '<video controls playsinline preload="metadata" poster="/media/' +
        lang +
        '.jpg" src="/media/' +
        lang +
        '.mp4" aria-label="' +
        e.language +
        ' silent short with embedded captions"></video>'
      : "<p>Frozen · " + status(lang) + "</p>") +
    "</div>" +
    (can
      ? '<div class="actions"><a class="primary btn" href="/media/' +
        lang +
        '.mp4?download" download>' +
        i("download") +
        'Save MP4</a><a class="btn outline" href="/media/' +
        lang +
        '.vtt?download" download>Captions</a><a class="btn outline" href="/media/' +
        lang +
        '.jpg?download" download>Cover</a></div>'
      : "") +
    '<p class="small muted">Silent review copy · H.264 · 720 × 1280<br>Exports contain original sample media. Title edits stay in the draft.</p>' +
    renderPanel(lang) +
    '</div><div class="stack">' +
    card(
      flags[lang] + " " + e.language + " · " + e.market,
      box(
        '<h2 lang="' +
          lang +
          '">' +
          esc(edit?.title || e.title) +
          '</h2><p lang="' +
          lang +
          '">' +
          esc(e.description) +
          "</p><hr><p>Human review pending · Silent track · No voice grant</p><p>" +
          (edit
            ? "Draft v" +
              (edit.version + 1) +
              " · Edited metadata requires new review."
            : "Original illustrated reconstruction. Visuals are schematic.") +
          '</p><div class="actions mt">' +
          btn(
            "Correct edition",
            "correct",
            "settings-2",
            "primary",
            access("correct") || (!can ? "Frozen" : ""),
          ) +
          btn("Hold", "hold", "pause", "outline", access("hold")) +
          btn(
            "Flag issue",
            "note",
            "triangle-alert",
            "outline",
            access("note"),
          ) +
          btn("Recheck files", "integrity", "refresh-cw") +
          "</div>",
      ),
      badgeStatus(lang),
    ) +
    card(
      "Caption speed",
      box(
        "<p>Baseline 16 characters/s · " +
          (S.offer?.config.feature
            ? "Private trial"
            : S.config.feature
              ? "Applied rule"
              : "Comparison") +
          " " +
          target +
          ' characters/s. Select a cue to jump to it.</p><div class="mt">' +
          e.segments
            .map(
              (seg) =>
                '<button class="segment" data-jump="' +
                seg.start +
                '"><time>0:' +
                String(seg.start).padStart(2, "0") +
                '</time><span lang="' +
                lang +
                '">' +
                esc(seg.text.replaceAll("\n", " ")) +
                '</span><b class="' +
                (speed(seg) > target ? "gold" : "green") +
                '">' +
                (speed(seg) > target ? "Over · " : "") +
                speed(seg).toFixed(1) +
                "/s</b></button>",
            )
            .join("") +
          "</div>",
      ),
      nav("Change speed rule", "changes"),
    ) +
    card(
      "Verification record",
      box(
        "<p>Exact sample set</p><code>" +
          esc(e.hash) +
          '</code><p>Edited titles are separate and unapproved. Language quality, rights, disclosure and consent remain open.</p><div class="actions mt">' +
          btn("Check evidence", "story", "file-check-2") +
          btn(
            "Freeze all editions",
            "recall",
            "shield-alert",
            "danger",
            access("recall"),
          ) +
          "</div>",
      ),
    ) +
    "</div></div></div>"
  );
}
function discover() {
  const test = P.source === "test",
    r = test ? replay : S.observation;
  const data = r?.items || [];
  return (
    heading(
      "Discovery",
      "Hourly collector · up to ten distinct opportunities per view",
      '<div class="tabs">' +
        btn("Local", "local", "radio", test ? "" : "on") +
        btn("Test replay", "test", "flask-conical", test ? "on" : "") +
        "</div>",
    ) +
    '<div class="stack">' +
    card(
      test ? "Synthetic replay" : "Source coverage",
      box(
        "<p>" +
          (test
            ? "Simulated signals only · " + fmt(r.as_of)
            : "No external access is configured. This build records empty hourly slots without inventing trends.") +
          "</p><p>Coverage gaps · " +
          esc(r.coverage_gaps?.join(", ") || "Unknown") +
          "</p><p>" +
          esc(r.method) +
          "</p>",
      ),
      pill(test ? "Test data" : "No live feeds", "gold"),
    ) +
    (test
      ? '<div class="actions"><label>Window<select id="window">' +
        opts(
          ["hour", "day", "week", "month", "quarter", "year"],
          P.filters.window,
        ) +
        "</select></label>" +
        ["platform", "category", "language", "market"]
          .map(
            (k) =>
              "<label>" +
              k[0].toUpperCase() +
              k.slice(1) +
              '<select data-filter="' +
              k +
              '">' +
              opts(
                [
                  "All",
                  ...new Set(C.replay.items.map((x) => x[k])),
                  ...(k === "platform" ? ["Facebook", "Other"] : []),
                ],
                P.filters[k],
              ) +
              "</select></label>",
          )
          .join("") +
        "</div>"
      : "") +
    card(
      data.length + " eligible " + (test ? "test stories" : "stories"),
      data.length
        ? data
            .map(
              (x) =>
                "<details><summary>#" +
                x.rank +
                " · " +
                esc(x.title) +
                " · " +
                esc(x.platform) +
                " / " +
                esc(x.market) +
                " · " +
                esc(x.score) +
                "/100</summary><p>" +
                esc(x.category) +
                " · " +
                esc(x.language) +
                " · " +
                esc(x.source_ids.join(", ")) +
                " · " +
                esc(x.age_minutes) +
                " min old at replay time</p><p>Observation · " +
                esc(x.observation) +
                "</p><p>Momentum " +
                x.momentum +
                " · Saturation " +
                x.saturation +
                " · Fit " +
                x.fit +
                "</p><p>Prediction · " +
                esc(x.prediction) +
                " · " +
                esc(x.uncertainty) +
                "</p><p>Hypothesis · " +
                esc(x.hypothesis) +
                "</p><p>Question · " +
                esc(x.question) +
                "</p><p>Original angle · " +
                esc(x.angle) +
                "</p></details>",
            )
            .join("")
        : box(
            "<p>No eligible sources in this selection.</p>" +
              (test
                ? ""
                : btn(
                    "Explore test replay",
                    "test",
                    "flask-conical",
                    "primary",
                  )),
          ),
    ) +
    card(
      "Verified archive",
      box(
        '<h3>Why Dallas went dark for almost four minutes</h3><p>Two astronomical calculations checked this historical story. It has no measured trend score.</p><div class="actions mt">' +
          btn("Inspect calculations", "story", "file-check-2") +
          nav("Open preview", "studio") +
          "</div>",
      ),
    ) +
    "</div>"
  );
}
function delivery() {
  const s = S.safe;
  return (
    heading(
      "Delivery",
      "No destination can publish. Local review and file export remain available.",
    ) +
    '<div class="stack">' +
    card(
      "Publishing controls",
      box(
        '<div class="actions">' +
          pill(s.stopped ? "Stop committed" : "Writes off", "red") +
          pill(S.config.mode, "blue") +
          pill("No live grant", "gold") +
          '</div><p class="mt">Paused channels · ' +
          esc(s.paused.join(", ") || "None") +
          ". Resume only clears the Stop latch. It cannot authorize a post or unpause a channel.</p><p>Local in-flight " +
          s.inFlight.length +
          " · Scheduled " +
          s.scheduled.length +
          " · Confirmed cancellations " +
          s.cancelled.length +
          " · External state unknown</p>" +
          (s.stopped
            ? btn(
                "Resume review",
                "resume",
                "play",
                "outline",
                access("resume"),
              )
            : "") +
          '<div class="actions">' +
          s.paused
            .map((c) =>
              btn(
                "Clear " + c + " pause",
                "unpause-" + C.channels.indexOf(c),
                "play",
                "outline",
                access("unpause"),
              ),
            )
            .join("") +
          "</div><p>Provider account, consent, visibility, post ID and analytics are missing.</p>",
      ),
      nav("Edit workflow", "flow"),
    ) +
    card(
      "Destination access",
      table(
        ["Channel", "Market", "Mode", "Access", "Action"],
        C.channels.map((c) => [
          c,
          C.editions[P.lang].market,
          c === S.config.channel ? S.config.mode : "Review",
          pill("Blocked", "gold"),
          btn(
            "Requirements",
            "route-" + C.channels.indexOf(c),
            "lock-keyhole",
            "link",
          ),
        ]),
      ),
    ) +
    card(
      "Local receipts",
      s.receipts.length
        ? table(
            ["Action", "Channel", "Received UTC", "Committed UTC", "Epoch"],
            s.receipts.map((r) => [
              esc(r.kind),
              esc(r.channel || "All"),
              esc(r.receivedAt),
              esc(r.committedAt),
              r.epoch,
            ]),
          )
        : box(
            "<p>No control receipts yet. Local receipts do not prove delivery.</p>",
          ),
      pill("No provider receipts", "gold"),
    ) +
    "</div>"
  );
}
function resultsPage() {
  return (
    heading(
      "Analytics",
      "Only confirmed provider events and settled costs count.",
    ) +
    '<div class="stack"><div class="card facts">' +
    fact("Released", "0", "send") +
    fact("Returning viewers", "Unknown", "users") +
    fact("Reserved", "$0.00", "wallet") +
    fact("Net profit", "Unknown", "chart-line") +
    '</div><div class="grid">' +
    card(
      "Forecast evaluation",
      box(
        "<p>No prospective pool has been scored. Hit rate, median lead time and lift versus popularity are inconclusive.</p><p>Freeze the pool, breakout threshold and observation window before collecting future outcomes.</p>",
      ),
      pill("No cohort", "gold"),
    ) +
    card(
      "Revenue & cost",
      box(
        "<p>Budget $0 · Reserved $0 · Available $0</p><p>Local compute and operator time are unpriced. Invoices, revenue, shared cost, overhead and contribution are unknown.</p>",
      ),
    ) +
    "</div>" +
    card(
      "Human comparison",
      table(
        [
          "Age",
          "Retention",
          "Completion",
          "Net followers",
          "Distribution",
          "Delay",
          "Cost",
        ],
        [7, 28].map((n) => [n + " days", ...Array(6).fill("No data")]),
      ),
    ) +
    "</div>"
  );
}
function offer() {
  const o = S.offer;
  if (!o) return "";
  const changed = Object.keys(o.config).filter(
    (k) => JSON.stringify(o.config[k]) !== JSON.stringify(S.config[k]),
  );
  return card(
    "Private proposal",
    table(
      ["Setting", "Current v" + S.version, "Proposed"],
      changed.map((k) => [esc(k), esc(S.config[k]), esc(o.config[k])]),
    ) +
      '<div class="pad text"><p>Scope · ' +
      S.space +
      " only. " +
      o.config.languages.length +
      " selected language routes. Zero pending dispatches, no accounts, no spend, no downtime. Requires owner reauthentication. Undo restores the previous config without dispatch.</p><p>Expires " +
      fmt(o.expires * 1000) +
      " · " +
      o.proof.slice(0, 12) +
      '</p><div class="actions mt">' +
      (o.config.feature ? nav("Preview captions", "studio", "outline") : "") +
      btn("Reject", "reject", "x", "outline", access("reject")) +
      btn("Apply to workspace", "apply", "check", "primary", access("apply")) +
      "</div></div>",
    pill("Review", "gold"),
  );
}
function history() {
  return card(
    "Change history",
    S.history.length
      ? table(
          ["Recorded UTC", "Actor", "Action", "Scope"],
          S.history
            .slice(0, 15)
            .map((r) => [fmt(r.at), r.actor, esc(r.action), esc(r.detail)]),
        )
      : box("<p>No edits in this workspace.</p>"),
    btn(
      "Undo configuration",
      "undo",
      "rotate-ccw",
      "outline",
      access("undo") || (!S.prior ? "No previous configuration" : ""),
    ),
  );
}
function flow() {
  const c = S.config;
  return (
    heading(
      "Workflows",
      "Version " +
        S.version +
        " · Routing plan only. No execution or spending rights.",
    ) +
    '<div class="stack">' +
    offer() +
    '<div class="grid">' +
    card(
      "Review route",
      box(
        '<form id="route"><label>Destination<select name="channel">' +
          opts(C.channels, c.channel) +
          '</select></label><label>Mode<select name="mode">' +
          opts(["Observe", "Review"], c.mode) +
          "</select></label><fieldset><legend>Language routes</legend>" +
          list()
            .map(
              (e) =>
                '<label><input type="checkbox" name="languages" value="' +
                e.lang +
                '" ' +
                (c.languages.includes(e.lang) ? "checked" : "") +
                ">" +
                e.language +
                " · " +
                e.market +
                "</label>",
            )
            .join("") +
          '</fieldset><div class="grid"><label>Planned hour (0–23)<input name="hour" type="number" min="0" max="23" value="' +
          c.hour +
          '" required></label><label>Time zone<select name="zone">' +
          opts(
            [
              "UTC",
              "America/Chicago",
              "Asia/Seoul",
              "Asia/Ho_Chi_Minh",
              "Asia/Tokyo",
              "Asia/Kolkata",
            ],
            c.zone,
          ) +
          '</select></label></div><button class="primary" ' +
          (access("propose") ? "disabled" : "") +
          ">Preview changes</button></form>",
      ),
    ) +
    card(
      "Required checks",
      box(
        "<p>Observe is for discovery. Review keeps drafts available for correction. Autopilot has no verified route and stays off.</p><p>Source permission → claim verification → asset and voice consent → language review → owner sign-off → account and policy recheck.</p><p>Posting limit 0 · Budget $0. No channel account, time slot or approval can override this.</p>",
      ),
      pill("Locked", "gold"),
    ) +
    "</div>" +
    history() +
    "</div>"
  );
}
function auditBlock() {
  const a = S.audit;
  const command = (label, op, icon, cls = "outline") =>
    btn(label, "audit-" + op, icon, cls, access("audit"));
  const actions =
    command(
      a.enabled ? "Change limit" : a.removed ? "Reinstall" : "Enable",
      "enable",
      "captions",
    ) +
    (a.enabled
      ? command("Check five editions", "queue", "list-checks", "primary") +
        command("Disable", "disable", "pause")
      : "") +
    (!a.removed ? command("Remove", "remove", "x") : "");
  const jobs = a.jobs
    .slice(0, 10)
    .map((j) => [
      esc(C.editions[j.lang].language),
      esc(j.status),
      esc(j.threshold),
      j.over.length
        ? j.over
            .map(
              (o) =>
                '<button class="link" data-auditjump="' +
                j.lang +
                '" data-offset="' +
                Number(o.start) +
                '">' +
                esc(o.width) +
                " columns at " +
                esc(o.start) +
                "s</button>",
            )
            .join(" · ")
        : "—",
    ]);
  return card(
    "Caption line audit",
    box(
      "<p>Check every caption for long lines in the background. The limit is " +
        esc(a.threshold) +
        ' display columns. This catches potential crowding, not exact font fit. Previous results stay in the history.</p><p>Owner approval required. Local only · No charge · No rights change.</p><div class="actions mt">' +
        actions +
        "</div>",
    ) +
      (jobs.length
        ? table(["Edition", "Job", "Limit", "Jump to long lines"], jobs)
        : ""),
    pill(
      a.enabled ? "Enabled" : a.removed ? "Removed" : "Disabled",
      a.enabled ? "green" : "gold",
    ),
  );
}
function changes() {
  return (
    heading(
      "Change Center",
      "Try a local rule, compare the result and request owner approval.",
    ) +
    '<div class="stack">' +
    offer() +
    '<div class="grid">' +
    card(
      "Describe a change",
      box(
        '<p>The local rule editor understands caption speed requests between 5 and 30 characters per second. Other requests stay blocked.</p><form id="trial"><label>Feature request<input name="request" required maxlength="200" value="Flag captions over 12 cps"></label><button class="primary" ' +
          (access("trial") ? "disabled" : "") +
          ">Create private trial</button></form><hr><p>Acceptance test · Open the English preview and select the last caption. At 12 characters/s the last line is flagged. Confirm the player jumps to 0:31.</p><p>Only the comparison threshold changes. No external code runs. Rejection discards the trial.</p>",
      ),
      pill("Local", "blue"),
    ) +
    card(
      "Renderer comparison",
      box(
        "<p>40 successful encodes on an Intel Xeon Platinum 8573C, four CPU quota. Twenty matched configurations of one story. No independent quality judgment.</p>" +
          table(
            ["Preset", "Median", "p95", "Size¹"],
            [
              ["veryfast", "7.66 s", "13.57 s", "1.11 MB"],
              ["ultrafast", "6.76 s", "12.52 s", "4.53 MB"],
            ],
          ) +
          "<p>¹ Median preview bytes. Retain veryfast for smaller files. Billing, approval delay and delivery cost are unknown.</p>",
      ),
      pill("Baseline kept", "green"),
    ) +
    "</div>" +
    auditBlock() +
    card(
      "Patches & upgrades",
      box(
        '<p>Production installs are locked. The Linux rehearsal requires OpenSSL 3. It uses throwaway Ed25519 keys and a disposable database. It tests tampering, failed upgrades and rollback. A trusted release identity, external builder, independent tests and approved package are still missing.</p><div class="actions mt">' +
          btn(
            "Rehearse locally",
            "rehearse",
            "flask-conical",
            "outline",
            access("trial") ||
              (!S.rehearsal ? "Requires Linux with OpenSSL 3" : ""),
          ) +
          nav("Check release gates", "proof") +
          "</div>",
      ),
    ) +
    history() +
    "</div>"
  );
}
function checksPage() {
  return (
    heading(
      "Checks & proof",
      "All five release gates are on HOLD. A local pass never grants authority.",
      '<div class="actions">' +
        btn("Run checks", "checks", "list-checks", "primary", access("trial")) +
        '<a class="btn outline" href="/proof" download>' +
        i("download") +
        "Export proof</a></div>",
    ) +
    '<div class="stack">' +
    (results
      ? card(
          "Local smoke checks",
          table(
            ["Check", "Expected", "Actual", "Time"],
            results.checks.map((r) => [
              esc(r.name),
              "Pass",
              pill(r.actual ? "Pass" : "Fail", r.actual ? "green" : "red"),
              r.ms + " ms",
            ]),
          ) +
            box(
              "<p>Run " +
                fmt(results.time) +
                " · local only · expires in one hour or on revision change.</p><code>" +
                results.revision +
                "</code>",
            ),
        )
      : "") +
    card(
      "Acceptance register",
      box(
        "<p>27 checks · No independent acceptance. Expand a row for the evidence location, accountable role and next action. Export includes the route and control inventory, build digest, revision binding, receipts and open risks.</p>",
      ) +
        C.checks
          .map(
            (r) =>
              "<details><summary>" +
              esc(r.id) +
              " · " +
              esc(r.name) +
              " &nbsp; " +
              pill(r.result, r.result === "fail" ? "red" : "gold") +
              "</summary><p>" +
              esc(r.build) +
              " · " +
              esc(r.owner) +
              " · " +
              esc(r.evidence) +
              " evidence</p><p>Unaccepted · No valid approval or expiry. Register viewed " +
              fmt(S.time) +
              "</p><p>" +
              esc(r.next) +
              "</p><code>" +
              esc(r.proof) +
              "</code></details>",
          )
          .join(""),
    ) +
    card(
      "25 destination routes",
      table(
        ["Destination", "Market", "Language", "Account", "State"],
        C.routes.map((r) => [
          esc(r.destination),
          esc(r.market),
          esc(r.language),
          "None",
          pill("Blocked", "gold"),
        ]),
      ),
    ) +
    "</div>"
  );
}
function system() {
  const o = S.observation;
  return (
    heading(
      "System",
      "Local review host · one SQLite authority store per control domain.",
    ) +
    '<div class="stack">' +
    '<div class="facts card">' +
    fact("Hourly slots", o.slots, "clock") +
    fact("Collector", o.health, "activity") +
    fact("Missed hours", o.gaps ?? "Unknown", "history") +
    fact("Retries", o.retries ?? "Unknown", "refresh-cw") +
    "</div>" +
    card(
      "Observation",
      box(
        "<p>Last slot " +
          fmt(o.lastRun) +
          " · Next slot " +
          fmt(o.nextRun) +
          "</p><p>Heartbeat " +
          fmt(o.heartbeat) +
          " · No authorized provider. An hourly start can end without collecting any stories.</p>",
      ) +
        table(
          [
            "Hours",
            "Observed",
            "On time",
            "Success",
            "Partial",
            "Failed",
            "No source",
          ],
          (o.periods || []).map((p) => [
            p.hours,
            p.observedHours,
            p.onTime,
            p.successful,
            p.partial,
            p.failed,
            p.unconfigured,
          ]),
        ),
    ) +
    '<div class="grid">' +
    card(
      "Recovery",
      box(
        '<p>Save a local editorial snapshot. It contains version history, titles and holds. Credentials and permissions are excluded. Snapshots can be inspected read-only.</p><div class="actions mt">' +
          btn("Save snapshot", "backup", "save", "primary", access("backup")) +
          '<a class="btn outline" href="/recover">Recovery page</a></div>',
      ),
    ) +
    card(
      "Workspace access",
      box(
        "<p>Signed in as " +
          S.role +
          " in " +
          S.space +
          '. Sessions last eight hours. Owner, operator, reviewer and viewer keys are separate. Service access is health-only.</p><div class="actions mt">' +
          btn("Switch role", "logout", "log-out") +
          btn(
            "Rotate key",
            "revoke",
            "lock-keyhole",
            "outline",
            access("revoke"),
          ) +
          "</div>",
      ),
    ) +
    "</div>" +
    history() +
    "</div>"
  );
}
function guide() {
  return (
    heading(
      "Operator guide",
      "This build is for local review. Keep real credentials and customer records out.",
    ) +
    '<div class="stack">' +
    [
      [
        "1 · Find a story",
        "Open Discovery and select Test replay for the ranking exercise. The historical eclipse is the only real story. The globe connects its five target markets, with no measured audience.",
        "discover",
      ],
      [
        "2 · Review a cut",
        "Choose a market or edition, press Play and jump to captions. Use Correct edition to change its draft title or keep a silent track. Recheck files compares the original bundle. No voice has been licensed.",
        "studio",
      ],
      [
        "3 · Hold or stop",
        "Hold changes one draft. Freeze all editions is a shared recall drill. Stop all publishing is immediate and durable. If offline, assume provider status is unknown. Never retry an uncertain upload.",
        "delivery",
      ],
      [
        "4 · Test a change",
        "Use a caption speed request, preview it and reject or revise it. The owner can apply or undo a config with fresh authentication. No arbitrary code or upgrades are enabled.",
        "changes",
      ],
      [
        "5 · Save your work",
        "Save a snapshot, check the recovery screen, then export proof. Sign out to switch workspaces. Never share local key files.",
        "system",
      ],
    ]
      .map(([t, p, k]) => card(t, box("<p>" + p + "</p>"), nav(pages[k][0], k)))
      .join("") +
    "</div>"
  );
}
const renderers = {
  home,
  discover,
  studio,
  delivery,
  results: resultsPage,
  inbox,
  flow,
  changes,
  proof: checksPage,
  system,
  guide,
};
function draw() {
  if (!S || !P) return;
  cleanupMap?.();
  cleanupMap = null;
  chrome();
  $("main").innerHTML = "<section>" + renderers[P.page]() + "</section>";
  if ($("world") && P.view === "3d")
    cleanupMap = mount($("world"), P, save, status);
}
function go(page) {
  if (!Object.hasOwn(pages, page)) return;
  $("modal").close();
  document.body.classList.remove("expanded");
  P.page = page;
  save();
  draw();
  window.scrollTo(0, 0);
  $("main").focus({ preventScroll: true });
}
function dialog(title, body, form, submit = "Confirm") {
  const m = $("modal");
  m.innerHTML =
    '<div class="bar"><h2 id="dtitle">' +
    esc(title) +
    '</h2><button class="icon flat" data-act="close" aria-label="Close">' +
    i("x") +
    '</button></div><div class="text mt">' +
    (form
      ? '<form id="dialogform">' +
        body +
        '<div class="actions"><button class="primary">' +
        esc(submit) +
        '</button></div><p id="formerror" role="alert" class="red"></p></form>'
      : body) +
    "</div>";
  m.setAttribute("aria-labelledby", "dtitle");
  if (form) {
    const epoch = S.safe.epoch,
      version = S.version;
    $("dialogform").onsubmit = async (e) => {
      e.preventDefault();
      const data = Object.fromEntries(new FormData(e.target));
      try {
        await form(data, epoch, version);
        m.close();
      } catch (err) {
        if ($("formerror")) $("formerror").textContent = err.message;
      }
    };
  }
  if (!m.open) m.showModal();
  if (S && !S.safe.stopped && !access("stop")) {
    const safety = document.createElement("div");
    safety.className = "actions mt";
    safety.innerHTML =
      btn(
        "Pause channel",
        "pause",
        "pause",
        "outline",
        access("pause") ||
          (S.safe.paused.includes(S.config.channel) ? "Already paused" : ""),
      ) + btn("Stop all publishing", "stop", "square", "danger");
    m.append(safety);
  }
}
function search() {
  dialog(
    "Find a control",
    '<input id="find" type="search" aria-label="Search controls" placeholder="Try captions, Stop, Vietnam or backup"><div id="found" class="mt"></div>',
  );
  $("find").oninput = () => {
    const q = $("find").value.toLowerCase();
    const terms = {
      home: "globe map 3D 2D markets",
      studio:
        "video play caption edit correct hold preview Dallas voice story export",
      proof: "export run checks safety evidence",
      changes: "trial patch feature caption speed upgrade rollback undo",
      system: "recovery backup restore role sign out account test service",
      delivery:
        "stop pause resume grants permission destination channel receipt",
      results: "audience revenue finance spending costs",
      discover: "feeds replay rising source",
    };
    $("found").innerHTML =
      Object.entries(pages)
        .filter(([k, [l]]) =>
          (l + " " + (terms[k] || "")).toLowerCase().includes(q),
        )
        .map(([k, [l, ic]]) => nav(l, k, "navbtn", ic))
        .join("") +
        list()
          .filter((e) =>
            (e.market + " " + e.language).toLowerCase().includes(q),
          )
          .map(
            (e) =>
              '<button class="navbtn" data-edition="' +
              e.lang +
              '">' +
              flags[e.lang] +
              " " +
              e.market +
              " · " +
              e.language +
              "</button>",
          )
          .join("") || "<p>No matches</p>";
  };
  $("find").focus();
  $("find").oninput();
}
async function poll(force = false) {
  const id = sessionID,
    order = ++lastPoll;
  try {
    const s = await api("state");
    if (id !== sessionID || order !== lastPoll) return;
    if (!S || S.role !== s.role || S.space !== s.space) {
      C = await api("catalog");
      if (id !== sessionID) return;
      P = {
        page: "home",
        lang: "en",
        view: "3d",
        filters: { window: "hour" },
        source: "local",
      };
      try {
        Object.assign(
          P,
          JSON.parse(localStorage.getItem("attention.v1." + s.space) || "{}"),
        );
      } catch {}
      if (!Object.hasOwn(renderers, P.page)) P.page = "home";
      if (!Object.hasOwn(C.editions, P.lang)) P.lang = "en";
      replay = C.replay;
      if (P.source === "test")
        replay = await api("replay?" + new URLSearchParams(P.filters));
      $("shell").hidden = false;
      $("signin").hidden = true;
      force = true;
    }
    const changed =
      force ||
      JSON.stringify(s.renders.jobs) !== JSON.stringify(S?.renders.jobs) ||
      (P.page === "changes" && S?.audit.pending !== s.audit.pending) ||
      s.safe.epoch !== S?.safe.epoch ||
      s.observation.health !== S?.observation.health ||
      s.observation.lastRun !== S?.observation.lastRun ||
      !online;
    if (S && S.safe && S.safe.epoch !== s.safe.epoch && $("modal").open) {
      $("modal").close();
    }
    S = s;
    online = true;
    if (changed) {
      if (results && results.binding !== s.binding) results = null;
      draw();
    } else if ($("clock")) $("clock").textContent = fmt(S.time);
  } catch (err) {
    if (S) {
      online = false;
      chrome();
    } else $("signin").hidden = false;
    if (force) throw err;
  }
}
async function action(action, data = {}, message = "Saved") {
  if (!online && action !== "stop")
    throw new Error("Reconnect and verify current state first.");
  const out = await api("action", {
    action,
    epoch: S.safe.epoch,
    version: S.version,
    ...data,
  });
  await poll(true);
  toast(message);
  return out;
}
async function act(a) {
  if (a.startsWith("audit-")) {
    const op = a.slice(6);
    const what = {
      enable: "Enable or revise audit",
      disable: "Pause pending jobs",
      queue: "Check five editions",
      remove: "Remove audit and cancel pending jobs",
    }[op];
    return dialog(
      what,
      "<p>Applies to " +
        S.space +
        " only. No media is changed. Audit history is retained.</p>" +
        (op === "enable"
          ? '<label>Column limit<input type="number" name="threshold" min="8" max="64" required value="' +
            S.audit.threshold +
            '"></label>'
          : "") +
        '<label>Owner key<input name="key" type="password" autocomplete="off" required></label>',
      (x, epoch, version) =>
        action(
          "audit",
          {
            op,
            key: x.key,
            epoch,
            version,
            threshold: x.threshold ? Number(x.threshold) : null,
          },
          "Audit updated",
        ),
    );
  }
  if (a === "close") return $("modal").close();
  if (a.startsWith("decision-")) {
    const [, c, t, sub, page, owner, when, next] =
      decisions()[+a.split("-")[1]];
    return dialog(
      t,
      "<p>" +
        sub +
        "</p><p>" +
        next +
        "</p><p>" +
        owner +
        " · " +
        when +
        ' · $0 authorized</p><div class="mt">' +
        nav("Open " + pages[page][0], page, "primary") +
        "</div>",
    );
  }
  if (a.startsWith("route-"))
    return dialog(
      C.channels[+a.split("-")[1]],
      "<p>Access, storage, analysis, rendering, scheduling, publishing and analytics are unverified for this account and market.</p><p>Verify current terms and data retention, app eligibility, quotas, account identity, granted scopes, consent, expiry, exact files and visibility. No provider callback or token is accepted here.</p><p>Use the studio for a local review export. Provider handoff is blocked.</p>",
    );
  if (a === "3d" || a === "2d") {
    P.view = a;
    save();
    draw();
    return;
  }
  if (a === "test" || a === "local") {
    P.source = a;
    save();
    draw();
    return;
  }
  if (a === "render")
    return action("render", { lang: P.lang }, "Local preview queued");
  if (a.startsWith("unpause-")) {
    const channel = C.channels[+a.split("-")[1]];
    return dialog(
      "Clear pause for " + channel,
      '<p>Publishing remains disabled.</p><label>Owner key<input type="password" name="key" required></label>',
      (x, epoch, version) =>
        action(
          "unpause",
          { ...x, channel, epoch, version },
          "Channel pause cleared",
        ),
    );
  }
  if (a === "hold") return action("hold", { lang: P.lang }, "Edition held");
  if (a === "pause")
    return action(a, { channel: S.config.channel }, "Channel paused");
  if (a === "stop") {
    $("modal").close();
    try {
      const state = await action(a, {}, "Stop committed · No live routes");
      if (!state.stopped) throw new Error("Unconfirmed");
    } catch {
      if (S) {
        online = false;
        chrome();
      }
      toast("Stop unconfirmed. Reconnect and verify the receipt.");
    }
    return;
  }
  if (a === "reject") return action(a, {}, "Private proposal discarded");
  if (a === "backup") {
    const b = await action(a, {}, "Snapshot saved");
    return dialog(
      "Local snapshot",
      "<p>" +
        fmt(b.at) +
        "</p><code>" +
        b.hash +
        "</code><p>Keep this fingerprint separately for emergency recovery. Stored on this device only.</p>",
    );
  }
  if (a === "account")
    return dialog(
      "Workspace access",
      "<p>" +
        S.space +
        " · " +
        S.role +
        '</p><div class="actions mt">' +
        nav("Manage access", "system", "outline") +
        btn("Sign out", "logout", "log-out") +
        "</div>",
    );
  if (a === "logout") {
    await api("logout", {});
    return signout();
  }
  if (a === "checks") {
    results = await api("checks", {});
    draw();
    return toast(
      results.checks.every((x) => x.actual)
        ? "Local checks passed · Gates stay held"
        : "Check failed · Inspect proof",
    );
  }
  if (a === "integrity") {
    C.integrity = await api("integrity");
    draw();
    return dialog(
      "File verification",
      "<p>" +
        list()
          .map(
            (e) =>
              e.language +
              " · " +
              (C.integrity[e.lang] ? "Matched" : "MISMATCH"),
          )
          .join("<br>") +
        "</p><p>Compared MP4, captions, thumbnail and original metadata. No edited title or editorial approval was validated.</p>",
    );
  }
  if (a === "story")
    return dialog(
      "Why Dallas went dark",
      "<p>" +
        esc(C.story.story) +
        "</p><p>At 32.7767° N, 96.797° W, Astronomy Engine estimates " +
        C.story.astronomy_engine_seconds +
        " seconds of totality. Skyfield with JPL DE421 gives " +
        C.story.de421_dallas.seconds +
        " seconds at one-second resolution. Both support “just under four minutes.”</p><p>A control point west of the path saw a geometric partial eclipse. These calculations make no claim about clouds or actual visibility.</p><p>Illustrative ratios · Diameter " +
        C.story.diameter_ratio +
        "×, distance " +
        C.story.de421_dallas.sun_moon_distance_ratio +
        "×. The short rounds both to about 400.</p><p>" +
        C.story.references
          .slice(0, 3)
          .map(
            (u, n) =>
              '<a href="' +
              esc(u) +
              '" target="_blank" rel="noreferrer">' +
              ["Astronomy Engine", "Skyfield", "Ephemeris data"][n] +
              "</a>",
          )
          .join(" · ") +
        "</p>",
    );
  if (a === "mapkey")
    return dialog(
      "Edition map",
      "<p>Lines connect the Dallas story to five intended review markets. Pins use Dallas, New Delhi, Hanoi, Seoul and Tokyo. They represent target editions, not measured audiences or published posts.</p><p>Natural Earth land boundaries. Drag or use arrow keys to rotate, + and − to zoom, Home to reset. Switch to 2D for the full list.</p><p>Gold means in review. Red marks a hold, an edit or a mismatch.</p>",
    );
  if (a === "correct") {
    const lang = P.lang;
    return dialog(
      "Correct " + C.editions[lang].language + " edition",
      '<label>Draft title<input name="title" required maxlength="110" value="' +
        esc(S.edits[lang]?.title || C.editions[lang].title) +
        '"></label><label>Voice track<select name="voice"><option value="silent">Silent · no licensed voice</option></select></label><p>Only this local title and review state change. No voice was recorded. The other four editions stay unchanged.</p>',
      (x, epoch, version) =>
        action(
          a,
          { lang, ...x, epoch, version },
          "Correction saved · Recheck required",
        ),
      "Save correction",
    );
  }
  if (a === "recall")
    return dialog(
      "Freeze all five editions?",
      "<p>All five previews and in-app downloads will be held for this shared claim. No live posts exist here. This build cannot lift a recall. Previously saved files remain outside app control.</p>",
      (_, epoch, version) =>
        action(a, { epoch, version }, "All five previews frozen"),
      "Freeze editions",
    );
  if (a === "note")
    return dialog(
      "Flag for review",
      '<label>Reason<select name="reason">' +
        opts([
          "Accuracy",
          "Timing",
          "Language",
          "Consent",
          "Originality",
          "Readability",
        ]) +
        "</select></label>",
      (x, epoch, version) =>
        action(a, { ...x, lang: P.lang, epoch, version }, "Concern recorded"),
      "Record concern",
    );
  if (a === "rehearse") {
    if (!S.rehearsal) {
      toast("Requires the OpenSSL 3 rehearsal host. No patch was installed.");
      return;
    }
    const r = await api("rehearse", {});
    return dialog(
      "Disposable release rehearsal",
      '<p>Temporary fixture only. No install or independent approval.</p><pre style="white-space:pre-wrap;overflow-wrap:anywhere">' +
        esc(JSON.stringify(r, null, 2)) +
        "</pre>",
    );
  }
  if (["apply", "undo", "resume", "revoke"].includes(a)) {
    const proof = S.offer?.proof;
    return dialog(
      "Confirm " + a,
      "<p>Local workspace only. Publishing and spending remain disabled.</p>" +
        (a === "revoke"
          ? '<label>Revoke sessions and rotate key<select name="role">' +
            opts(["operator", "reviewer", "viewer", "service", "owner"]) +
            "</select></label>"
          : "") +
        '<label>Fresh owner key<input type="password" autocomplete="off" required name="key"></label>',
      (x, epoch, version) =>
        action(a, { ...x, proof, epoch, version }, "Owner action recorded"),
    );
  }
}
document.addEventListener("click", async (e) => {
  if (!S) return;
  if (!e.target.closest("aside,#menubtn"))
    document.body.classList.remove("expanded");
  const b = e.target.closest("button");
  if (!b) return;
  const { page, act: op, edition, jump } = b.dataset;
  try {
    if (b.dataset.auditjump) {
      P.lang = b.dataset.auditjump;
      go("studio");
      const v = document.querySelector("video");
      if (v) v.currentTime = Number(b.dataset.offset);
    }
    if (page) go(page);
    if (op) await act(op);
    if (edition) {
      P.lang = edition;
      go("studio");
    }
    if (jump !== undefined) {
      const v = document.querySelector("video");
      if (v) {
        v.currentTime = Number(jump);
        v.focus();
      } else toast("Media frozen");
    }
  } catch (err) {
    toast(err.message);
  }
});
document.addEventListener("submit", async (e) => {
  if (!["trial", "route"].includes(e.target.id)) return;
  e.preventDefault();
  const f = new FormData(e.target);
  try {
    if (e.target.id === "trial")
      await action(
        "trial",
        { request: f.get("request") },
        "Private comparison ready",
      );
    else
      await action(
        "propose",
        {
          changes: {
            ...Object.fromEntries(f),
            languages: f.getAll("languages"),
            hour: Number(f.get("hour")),
          },
        },
        "Review proposed routes",
      );
  } catch (err) {
    toast(err.message);
  }
});
document.addEventListener("change", async (e) => {
  const k =
    e.target.dataset.filter || (e.target.id === "window" ? "window" : null);
  if (k) {
    if (e.target.value === "All") delete P.filters[k];
    else P.filters[k] = e.target.value;
    save();
    try {
      replay = await api("replay?" + new URLSearchParams(P.filters));
      draw();
    } catch {
      toast("Replay unavailable");
    }
  }
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") document.body.classList.remove("expanded");
  if (
    S &&
    (e.ctrlKey || e.metaKey) &&
    e.key === "k" &&
    !e.target.matches("input,textarea,select") &&
    !$("modal").open
  ) {
    e.preventDefault();
    search();
  }
});
$("search").onclick = search;
$("menubtn").onclick = () => document.body.classList.toggle("expanded");
$("pause").dataset.act = "pause";
$("stop").dataset.act = "stop";
$("pick").onchange = async (e) => {
  const f = e.target.files[0];
  if (f && f.size < 512)
    $("login").elements.key.value = (await f.text()).trim();
};
$("login").onsubmit = async (e) => {
  e.preventDefault();
  $("loginerror").textContent = "";
  try {
    await api("login", Object.fromEntries(new FormData(e.target)));
    e.target.reset();
    await poll(true);
  } catch (err) {
    $("loginerror").textContent = err.message;
  }
};
window.addEventListener("offline", () => {
  if (S) {
    online = false;
    chrome();
  }
});
window.addEventListener("online", () => poll());
window.addEventListener("hashchange", () => {
  if (location.hash.startsWith("#open=")) location.reload();
});
async function start() {
  if (location.hash.startsWith("#open=")) {
    const ticket = location.hash.slice(6);
    window.history.replaceState(null, "", location.pathname);
    try {
      await api("desktop", { ticket });
    } catch (err) {
      $("loginerror").textContent = err.message;
    }
  }
  await poll();
  setInterval(() => {
    if (S) poll();
  }, 1100);
}
start();
