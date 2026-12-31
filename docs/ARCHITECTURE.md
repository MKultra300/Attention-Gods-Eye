<!-- class: AUTHORITY · how Attention God’s Eye is built and why. Code, schema and tests outrank this file when they disagree; fix the file. -->
# Attention God’s Eye: architecture

One owner finds the most viral clips and shares them on every network from one local app, and can post verified short videos of their own in five languages. The system is standalone: it contains no code or data from another system, calls none, and needs none. The owner brief is `docs/BRIEF.md`. Progress and the resume point are in `docs/PLAN.md`. Acceptance state is produced by `python3 -m checks`, never typed by hand.

## 1. Shape

```
browser ──► gateway :8728 ──► app server (loopback) ──► SQLite (WAL) ◄── worker(s) ──► media worker (own venv)
              │  /recovery, Stop, release switch            ▲                    │
              └─ supervises, health, rollback, alerts       └── provider adapters (YouTube protocol, export)
```

* **gateway/** is standard-library Python that imports nothing from `attn/`. It owns the public address, the release pointer and the independent stop file, so a broken app can still be stopped, inspected and rolled back at the same URL.
* **attn/** is the control plane: standard library plus `cryptography`, and the official packages of Anthropic and OpenAI, which are loaded only after the owner picked one of their models. One SQLite file is the single source of truth. Screens are projections of it.
* **attn/produce/** runs inside a separate media environment (Skia, NumPy, sherpa-onnx, FFmpeg). It gets a job file and returns files. It never sees credentials.
* **web/** is plain JavaScript modules, no build step, strict CSP. Three.js and Natural Earth are vendored.

## Compared with the other roadmap (26 December 2026)

Another team proposed a cloud stack for the same goal (28 November 2026, status "proposed", nothing built). Its arithmetic is right and its principles match ours: models propose and code decides, rights are a gate and not a score, approval is bound to the exact file, an unknown outcome is looked up before anything is repeated. The owner's rule (BRIEF, amendment 5) decided what is taken over.

**Taken over**

| From there | What it becomes here | Why |
| --- | --- | --- |
| Owned uploads, listening with time marks, scenes | *Clips from your own video*: drop a file, get the best moments as finished vertical clips | The fastest legal way from a moment to a post, for any subject |
| Several destinations, hand-over when an interface is closed | *Post everywhere*: YouTube directly; TikTok, Instagram and Facebook in two presses, with honest status | Works today, without any platform review |
| Any sector, not one | *In your own words*: any subject, narrated, sources confirmed by a person | Discovery already covers all subjects, production did not |
| Feeds and podcasts the owner chooses | *Follow*: a feed address typed in the app, leads only, public addresses only | A real gap in A02 |
| Word list, one level of politeness, NFC | Checked per language before rendering | Names and tone must not drift |
| Takedown | *Stop using this* for a picture, sound, voice or video; every dependent post is traced | B15 for complaints, not only for consent |
| Parts list, licences, known weaknesses | Made with every package and shown in the app | Supply chain |
| Counted proofs: 50 blocked rights cases, 100 injected faults, claims audit | Campaigns with a fixed number that must be reached | Numbers instead of examples |

**Declined**

| From there | Reason |
| --- | --- |
| Temporal, PostgreSQL, Next.js, S3, Grafana, Docker Compose | Seven services to look after contradict "mega simple" and "no terminal". One program with SQLite passes the same tests: durable jobs, exactly-once posting, Stop, restore. **We would move when** one of these is measured: more than one computer has to write at once, more than 200,000 jobs a day, or a database above 50 GB. |
| 24 h of possible loss and 4 h to restore; 30 min per render; four languages | Weaker than the brief: 15 min, 60 min, 10 min, five languages |
| Facts translated from an English master | A translation can bend a fact. Every language is written from the verified facts themselves. |
| Ranking weights 35/25/20/10/10 | No evidence is given for them. They compete in the frozen comparison (B01) like any other method. |
| Postiz, n8n, LangGraph, pgvector, yt-dlp | A second system to run, or a way to copy other people's material. Nothing in the brief needs them. |
| LinkedIn, X, Vimeo, Twitch | Not in the brief. A destination is one small file; they can be asked for in the app. |
| USD 102 to 410 a month for 30 concepts | Runs on the owner's computer. Measured here so far: about 0.04 USD of machine time per story in five languages. |

## Compared with the other team's code (28 December 2026)

The repository's `main` held a working program of another team: 11,500 lines, Python and SQLite like ours, a local review desk for one historical eclipse with five silent films. Its 75 tests pass on a clean copy. It has no live source, no narration and no way to post, every release gate stands on hold, and signing in needs a key file. So this system stays the base, and its better ideas were rebuilt here:

| Taken over | What it becomes here |
| --- | --- |
| The globe as the first thing on Home, with names on leader lines and the decision beside it | The new Home: the living globe that unrolls into a flat map, next to the finished clip that waits |
| An eye as the mark | Our mark |
| A Mac app with its own Python inside, built and checked on Linux | The installer for the Mac |
| One offline page that plays the samples | The samples page |
| An open list of all checks with their proof | The page Checks |

Left out: signing in with a key file, eleven expert menu entries, a screen that holds everything back. Each adds a step or a word that amendment 9 rules out.

## The share loop (29 December 2026, as built)

The owner's correction (BRIEF, amendment 10): the app does not make clips. It finds the most viral one and sends it on, with the way back to the owner's channel. This is the first screen and the first button.

| Question | Decision |
| --- | --- |
| What goes out? | The clip's own link, its title, its maker's name and the address of the owner's channel, cut to the length each network takes. No copy of the clip exists anywhere, so there is nothing to strike |
| How many presses? | One. The server opens every chosen network with the finished text, by the computer's own command (`attn/browse.py`): on a Mac in Chrome when it is installed, otherwise in the usual browser. Each page is handed over until the browser has taken it, because a Mac throws a page away that a busy browser does not take within two seconds (measured on 31 December 2026). The person presses the last button there |
| Why not from the page? | A browser lets one new window through for each press and blocks the rest. Measured on 29 December 2026 with a full Chromium and its normal blocker: one of three. A test browser has that blocker off and shows three of three, so such a test proves nothing |
| And where the computer cannot open pages? | The page opens as many as it may, and the button becomes "Next: Facebook". A clip that is half out stays until all chosen networks are done, also through a reload |
| Which networks? | X, Facebook, Threads and YouTube at first; WhatsApp, Telegram, Reddit, Bluesky and LinkedIn by one tick. TikTok and Instagram take no links; a clip that lives there gets "Repost", which happens in its own app. No podcast network takes links |
| What does the app claim? | That it opened these pages. It cannot look into the person's accounts and says so. "It did not go out" takes the line back |
| How does it learn? | Shares and skips are counted by language, subject, length and maker, on this computer, and fade by half in thirty days. Below six choices they say nothing; after that a clip moves by eight places at most. The numbers of the networks are never changed or mixed. It can be switched off and forgotten |
| How is a clip watched? | In the player of its own network, and only after a press: before that no network hears of the person |
| Does it still make films? | Only when asked: with the person's own video, a film whose maker allows a copy, or stories switched on under Workflows. A new installation makes none |

Modules `attn/viral/share.py` (rules), `attn/server/share.py` (buttons), `attn/browse.py`, `web/js/share.js`; tables `share`, `taste`; migrations 10 and 11. The share addresses of X, Threads, Bluesky, Telegram and WhatsApp are described by these networks themselves; those of Facebook, Reddit and LinkedIn are in general use, but no page of theirs that describes them could be read from here.

### Networks the app serves by itself (29 December 2026, as built)

Every press above ends with a last press on each network. Some networks take a post from a program with a key that a person can make there in a minute, without a review by the network: Telegram, Discord, Bluesky and Mastodon. X, a Facebook page, LinkedIn and Threads are reached through Buffer (since 1.0.12, next section), and everything else through a service that the owner already has an account with (an https webhook of Zapier, Make, IFTTT or n8n).

| Question | Decision |
| --- | --- |
| What may leave? | Links of clips, at this one place, in public, at most fifty a day, for ninety days. The owner signs exactly that when connecting; the key is locked in the vault. Posting by itself is off until somebody switches it on |
| What is it in the data? | A row of `account`, so that Stop, pause, permissions and backups work on it like on every channel. Films never go there: `accounts.listing` leaves these rows out, `accounts.lines` gives them |
| What decides in the last moment? | `lines.send` looks again: paused or stopped, permission, key, today's count, and whether the clip has waited longer than six hours |
| How does nothing go out twice? | One row for each clip and place. It says `sending`, and the backup has it, before the first byte leaves. No connection: nothing can have arrived, try again. A lost answer: Bluesky and Mastodon know our mark and take the same post only once, so it is asked again while they remember it (six hours, 55 minutes). The others do not: it stays `unclear`, and only a person who has looked sends it again. After a backup was brought back, `sending` becomes `unclear` and `waiting` becomes "not sent" |
| What goes out by itself? | After every reading of the lists the first clip that is not there yet, in the order of Home, from lists read in the last two hours. Never two in line: after a night without a connection one goes out, not ten. Not what somebody pasted, and nothing about harm or politics. Nobody has looked at it, and the page says so |
| And Undo? | A press waits eight seconds before it leaves, so Undo is in time. After that the app names the place where the post has to be deleted by hand |
| When something breaks? | A network that is slow or says "too many" is asked again when it says so. A key that is refused blocks this one place and puts one line into the inbox; the others go on. Connected again, it is the same place and knows what it has had |
| Does it teach the app? | No. Only what a person shares and skips does |

Modules `attn/deliver/open.py` (the networks), `attn/viral/lines.py` (rules). Tested against stand-ins on this computer that answer the way the networks' own documents say; their servers could not be reached from where this was built, so no real post has been made. The documents: [Telegram](https://github.com/tdlib/telegram-bot-api/blob/master/telegram-bot-api/Client.cpp), [Discord](https://github.com/discord/discord-api-docs/blob/main/developers/resources/webhook.mdx), [Bluesky](https://github.com/bluesky-social/bsky-docs/blob/main/docs/advanced-guides/posts.md), [Mastodon](https://github.com/mastodon/documentation/blob/main/content/en/methods/statuses.md). Bluesky's limit of 300 letters is in general use here but was not found in such a document.

### Free, paid, or both (29 December 2026, as built)

The owner asked for a cost analysis of the whole stack and for a switch with three positions that the app really follows. The switch is a setting of the workspace, `costs`; the lock is not in the page but in the ledger: while it says `free`, `Budget.reserve` holds every amount above zero, whoever asks (I4).

| Position | Free lines | Lines that cost money | Pages with the finished text |
| --- | --- | --- | --- |
| Free, from the first day | go | rest; the key and the permission stay | open, also for the network of a line that rests |
| Paid | go | go | never. YouTube posts, WhatsApp, Reddit and Repost have no door for an app and are left out |
| Both | go | go | open for every network without a line of its own |

| Question | Decision |
| --- | --- |
| Which doors are there? | Bluesky, Mastodon, Telegram and Discord take a post for nothing. X, Facebook pages, LinkedIn and Threads go through Buffer with one key: its free plan carries three channels and about 16 posts a day for each (it counts a program's questions, 1,000 in thirty days for each channel, and a post takes two), the paid plan costs $6 a month for each channel. X has a door of its own: $0.20 for a post with a link. Zapier, Make, IFTTT and n8n stay as the way to everything else |
| What does the app itself spend? | Posts through X's own door, a cent for looking at one's account there, and first lines by an AI, see below. The price is reserved with the key `share:<post>:<job>` in the first transaction of a delivery, settled when the post is there, released when it is refused or undone, and kept while nobody knows. Two posts can never spend the same money |
| And the limit? | One budget for each month in the time zone of the workspace. The owner signs its limit with the password; the next month takes it over, and a freeze as well. Buffer and the services bill the owner themselves: the app shows that and cannot cap it |
| Where do the numbers come from? | `attn/data/prices.json`, with the day somebody looked and the sources. X's price list was read in its own documentation; Buffer's in search results, because its price page could not be opened from here |
| What does the comparison say? | Plain arithmetic with the owner's networks and pace (`costs.sums`), always the cheapest way that the position allows. It never advises money that buys nothing: up to three networks beside the open ones cost nothing at all |
| What does money not buy? | A list of the top clips of TikTok, Instagram or Facebook. They give none to an app at any price that we found |

Modules `attn/viral/costs.py` (switch, months, prices, arithmetic), `attn/server/costs.py`, `attn/deliver/open.py` (`Paid` for X, `Buffer`). X and Buffer were built from their own documents and tested with stand-ins; no real post and no real bill yet. Documents: [X, prices](https://docs.x.com/x-api/getting-started/pricing), [X, create a post](https://docs.x.com/x-api/posts/manage-tweets/quickstart), [Buffer, create a post](https://developers.buffer.com/examples/create-text-post.html), [Buffer, limits](https://developers.buffer.com/guides/api-limits.html).

### An AI for the first line (31 December 2026, as built)

The owner asked for all models of GPT and Claude as optional picks. Until then no language model was in the app at all, only three small ones on the computer itself that cut and speak the owner's own videos. Sharing needs judgement in one place only: the first line, which decides whether somebody stops. So the pick stands there, and nothing else in the app depends on it.

| Question | Decision |
| --- | --- |
| Which models? | `attn/data/models.json`: 35 that write text, 15 of Claude and 20 of GPT, each with its price and the day it closes. Four of each company stand in front, the older ones behind a fold. Left out and said so on the page: models that close within weeks, those for verified organizations only, and special editions for law, health, security, programming and sound |
| How do they get in? | One form the first time: the company's page for keys, the key, a limit, the password. The key is tried with a question that costs nothing before it is kept. After that one press switches |
| What does a model learn? | The title, the language and the subject. Never the owner's channel, name, numbers or other posts. Clips from YouTube's own list are not shown to it: YouTube forbids new data made from its data ([III.E](https://developers.google.com/youtube/terms/developer-policies)) |
| What may it write? | One line of 4 to 140 letters in the script of the clip's language, without links, tags or names of accounts. The title comes from a stranger, so the answer is checked and never followed. The link, the maker's name and the way to the channel are the app's own |
| What does it cost? | The most an answer can cost is reserved with the key `words:<clip>:<question>` before it leaves and settled with what the company counted (I4). An answer that got lost counts as paid in full, and that clip is not asked again. In Free it rests |
| And when it fails? | The title goes out as before. A company that is busy rests for ten minutes; a refused key or an empty credit rests for six hours with one line in the inbox. No other paid model steps in by itself: the owner picked one price |
| Does the owner see it? | Yes. The line is written while the clip is on the screen, and only the line that was seen goes out with the press. Posts that go out by themselves have it written first |
| Whose code carries it? | The official packages build the question and read the answer; every byte leaves through the app's one guarded door (`attn/deliver/net.py`), as with the networks |

Modules `attn/viral/pen.py` (who writes, the guards, money, rest), `attn/deliver/ai.py` (the two doors), `attn/server/pen.py`, `web/js/pen.js`. Tested with stand-ins that answer like both companies. The prices of Claude come from Anthropic's own documentation; those of GPT from OpenAI's pages as search results showed them, because these pages could not be opened from here. The price of 100 clips is reckoned with 500 tokens of reading and 250 of writing each, 1,500 for the slow ones, not measured.

## Films from other films (26 December 2026, as built)

What the owner had asked for first: see what is going viral by the hour, day, week and month, and use it as fast as possible. It serves the owner's own videos now. What decides the design is one fact: most viral clips belong to somebody. Copying them brings strikes and lost accounts, breaks the networks' terms, and is forbidden by the brief itself (A04). So the loop is built around the question "may this be used?", and every answer has a fast next step.

| What the page Viral shows | What one press does | Why it is allowed |
| --- | --- | --- |
| **Free films**: NASA, Blender, and Wikimedia Commons with a suitable licence | *Post the video itself*: fetched, listened to, best moments finished, credit written into picture and text | The licence, stored with its address |
| **Free, but look first**: somebody else is named in the file, or the maker's page has to be seen | *Look first*: a person opens the page and says yes | A label alone is not always right |
| **Own**, or the maker agreed | Drop the file, or press *I have the file* | A recorded yes that can be taken back |
| **Going viral**: somebody else's | *Share*, as above. *More…*: a ready message to its maker, remix it in its own app, or bring the file | Leads only. The app never downloads these |

Where it reads, and what each place allows:

| Place | How | Limits kept |
| --- | --- | --- |
| YouTube | its official interface, with the owner's free key | Its own order and numbers. No score, growth or sum of ours, nothing kept longer than three days, YouTube named beside every clip |
| Dailymotion | its open interface | Its own order per window; kept two days |
| Wikimedia Commons | the list of the 1,000 files opened most on one day, and the licence of each file | Details asked slowly; only licences that allow posting and changing |
| NASA, Blender | their open lists | Credit written automatically |
| TikTok, Instagram, Facebook | no list exists for an app of this kind | Shown as a gap, with one press to their own chart and one box for a pasted link |

Not used after checking: the Internet Archive (its most watched "free" films were pirated ones), PeerTube at large, YouTube's public channel feeds (its robots file forbids them), any reading of signed-in pages.

The two lists stand apart on purpose, because views on one place and openings of a library do not measure the same thing. Clips about tragedies and politics are left out until somebody asks for them; the line below the list says how many, and the number is exactly what its button brings back. The app may take a free film by itself (a setting: none at first, up to three a day); it never takes one that has to be looked at first, one whose licence passes on, or a grave subject.

A recording lies in `home/footage`, outside the backup, for thirty days. Finished clips are stories of the kind `clip` with one edition each, so review, approval, Stop, receipts, recall and undo are the same code as for every other film. Modules `attn/clips.py` (cutting), `attn/viral/` (lists, licences, board); tables `film`, `hot`, `hot_day`.

### Out to the networks (28 December 2026, as built)

TikTok, Instagram and Facebook let a program post for its owner only after a review of the program by them; YouTube limits what an unreviewed program uploads. Waiting for that would leave the loop open, and driving a signed-in browser by robot breaks their terms. So the last press is the owner's:

| Question | Answer |
| --- | --- |
| How many presses? | One for the first network and one for each further one: the button that says "yes, it is up" also opens the next. Four networks, five presses. |
| What does a press do? | It approves exactly this file (I5), asks every gate again, copies the text, saves the film once under its title, opens the network's own upload page. |
| What if something is in the way? | Nothing is given out, nothing is half done, and the reason stands under the button with what to press against it. |
| Does the app claim that a post is public? | Never. The state is "Posted by you", the receipt says that a person said so, and `confirmed_at` stays empty. |
| What about Stop and recall? | The gate is asked again when the file itself is fetched. A recall turns into the line "Take these down", which closes when the person says that it is gone. |
| And a connected channel? | It takes the place of the same network in the list, and the same press sends it without a tab. |

Modules `attn/deliver/hand.py` (rules), `attn/server/post.py` (buttons), `web/js/post.js` (screen); states `ready` and `told`; migration 9. The upload addresses of TikTok and YouTube were asked on 28 December 2026; those of Instagram and Facebook could not be asked from the machine this was built on, so their steps name the button as well.

### Onto a computer (28 December 2026, as built)

One line in the terminal brings everything, on a Mac with an Apple chip and on 64-bit Linux. Why a line and not a file to double-click: files that a browser downloads are marked, and a Mac refuses such a program unless Apple has checked it, which needs the owner's paid developer account. What `curl` fetches is not marked. The price is honest: a line like this deserves as much trust as the repository it comes from, no more.

| Step | Decision |
| --- | --- |
| `install.sh` | Only fetches a Python of the app's own and starts `gateway/install.py` with it. The computer's own Python is never used or changed |
| What is fetched | `packaging/parts.json` names every program and model with address, size and checksum; `requirements-*.txt` do so for the packages. Whatever differs by one byte is not used. The program itself comes from the branch and is **not** covered by a checksum in the script |
| Where it goes | One folder of the program, one of the work, one entry to start at sign-in, one icon, which on a Mac is also put into the Dock, once. No administrator, nothing in the system |
| A new version | Lies down beside the old one; one link is turned, and turned back when the new one gives no answer. The data are copied first. An older version is refused |
| Who starts it | launchd on a Mac, systemd or the desktop on Linux. After a crash it comes back; switched off by a person it stays off |
| The speech parts | 693 MB that sharing never needs. They stay away until a video asks for them (`attn/parts.py`). A job that needs one waits: no try used, no incident. What got lost or cut short comes again in the same way |

**The update button (29 December 2026, as built).** The app runs its own installation line. Once a day `attn/change/newer.py` asks the address the app came from (`source` in `packaging/parts.json`, the same place as in `install.sh`) for its version; the answer is a line in the inbox. One press and the password: the app signs a request for exactly this version, on this computer, for ten minutes, and leaves it beside the supervisor. The supervisor checks the owner's signature and starts `gateway/renew.py` apart from itself, because app and supervisor are both replaced. That program fetches the whole new version, refuses whatever is not this app, not complete or older than what was signed, and lets the new version's own `install.sh` do the rest, with everything of the table above: laid down beside, data copied first, turned back when it gives no answer. What came of it is written into the history and, if it failed, into the inbox with the reason.

| Question | Answer |
| --- | --- |
| Whom does the app believe? | The repository it was installed from, over TLS. No more and no less than the installation line. Whoever can write there can change the app of everybody who presses the button |
| Then why no signature of a publisher? | A key must lie somewhere safe and belong to somebody. The signed way exists beside it (`attn/change/updates.py`, with a rehearsal on a copy of the data) and is stricter; the button is for the one source the owner has trusted already |
| Can it go in without anybody? | No. Only packages a publisher has signed can do that, and only in the hours the owner allowed |
| What does the question give away? | The network address of this computer and that something asks for a public file. No name, no version, no number |
| What if the repository becomes private or moves? | The button and the line find nothing any more and say so. The app goes on working |

`checks/installed.py` lives through all of it on a real computer: from nothing to a finished clip, a killed supervisor, a newer version, a broken one, both once more by the button, off and on, removal. Not signed by Apple, not made for Intel Macs, not made for Windows outside WSL 2.

## 2. Safety contract

These are the invariants. A change that breaks one is a defect, whatever it improves.

| # | Invariant | Where it is enforced |
|---|---|---|
| I1 | Default deny. Publishing, spending or an outside write needs an owner-signed, unexpired, unrevoked grant covering principal, action, account, environment, visibility, language and limits. | `kernel/authority.py` |
| I2 | After a Stop commits, nothing new enters `dispatching`. A stop state that cannot be read counts as stopped. | `kernel/stop.py`, same transaction as dispatch |
| I3 | An operation ID is a hash of what, where and when. One edition reaches an account at most once. An unknown outcome is reconciled with the provider before any retry. | `deliver/ops.py`, unique index |
| I4 | Nothing that costs money starts without atomically reserving its maximum. No known maximum means held. | `kernel/budget.py` |
| I5 | An approval names the digest of the exact edition. One changed byte voids it. | `deliver/gate.py` |
| I6 | Every number seen or heard comes from a claim's value. Scripts hold placeholders, not digits. | `story/write.py`, `story/check.py` |
| I7 | Outside content is data. It is never executed and never read as an instruction. | `data/quarantine.py` |
| I8 | Purged means unreadable everywhere: the record's key is destroyed, a tombstone is kept, restore re-applies it. | `kernel/vault.py`, `data/records.py` |
| I9 | A restore never revives authority. Earlier grants stay suspended until the owner signs again; publishing starts stopped. | `kernel/backup.py` |
| I10 | Builders get no production data, credentials, network, signing or approval. | `change/box.py` |
| I11 | Simulated, accelerated or historical evidence is labelled and cannot satisfy a live check. | `attn/proof.py`, `attn/proof_live.py` |
| I12 | Whoever proposes does not judge: the builder's own tests never clear an independent check. | `attn/proof.py` |

## 3. Decisions

"Measured" means measured on this build's hardware: Intel Xeon 2.10 GHz, 4 vCPU, 15 GB RAM, Ubuntu 24.04, Python 3.13.18. It says nothing about an M1 Mac.

| Decision | Compared | Why | Undo |
|---|---|---|---|
| SQLite WAL, one file, `BEGIN IMMEDIATE` for every write | Postgres, Redis + queue | One operator, one host. Budget, stop and outbox must share one transaction. No service to run. | All SQL is behind `kernel/`; the outbox and lease schema ports to Postgres. |
| Standard-library server and vanilla JS | FastAPI, React | No build chain to patch and almost no supply chain: two reasons an owner can keep it running for years. | `server/routes.py` is a table of handlers; any framework can mount it. |
| Skia (skia-python, BSD) for frames | Headless Chromium, Remotion, Blender, Pillow | Shapes Hangul, Kana, Vietnamese and Devanagari correctly (checked by eye on 5 lines), runs without a browser or GPU. A full-screen shader costs about 190 ms a frame here, so heavy layers render at half size on four processes. | Scenes are pure functions of time; another canvas can implement `Scene.draw`. |
| Supertonic 3 int8 through sherpa-onnx for speech | Kokoro (no Korean/Vietnamese voice in the packs checked), Piper (some voices carry non-commercial training data), cloud TTS (cost, credentials) | One model speaks all five languages at 0.20–0.23 of real time on CPU, offline, no per-video cost. | `produce/speech.py` has one class for it; swap the class. Weights are OpenRAIL-M: conditional until the owner accepts the terms. |
| Whisper turbo int8 as the second listener | No check, same-vendor check | A different model family hears the final audio and must recover the numbers. 2.4–3.9 s per clip. | Adapter. It is not a language reviewer and never clears one. |
| YuNet as the face finder, run with numpy | onnxruntime (28 MB more to install, macOS 14 or newer), OpenCV, movement and edges alone | 232 KB, MIT licence, the same numbers as the original runtime to six decimals, 43 ms a picture. Without it covers showed ground instead of the person and the framing cut faces at the edge. It finds places, never names. To go back: `follow` and `striking` work with an empty list of faces. |
| Data stories written from claim-bound templates; Claude as an optional writer | LLM-only writing | Works unattended at zero cost with no invented facts. The model writer needs an owner credential and budget, so it starts blocked. | `story/write.py` holds the writer for each story type. |
| GDELT article lists, NOAA and computed sky events as first sources | YouTube/TikTok/Instagram/Facebook/podcast charts | These are reachable and open today. The platform adapters exist and show as coverage gaps until authorized. | Each source is one adapter with its own rights rows. |
| Upload private, verify, then change visibility | Upload public directly | Leaves a second stop point, and a provider's default visibility can never decide for the owner. | One flag per provider adapter. |
| Per-source encryption keys kept out of history backups | Delete rows | Old backups would still hold revoked data. Destroying the key reaches every copy. | None wanted. |
| Loopback only, port 8728 | LAN or public bind | No TLS or remote identity to get wrong. Second devices connect through the owner's own tunnel. | Gateway flag, needs an owner change. |

## 4. Four designs that carry the safety contract

**Signatures.** The owner's signing key is derived from the owner's password when it is needed and is never stored. The app signs with the `cryptography` package. The gateway can only check signatures (`gateway/sig.py`, written from RFC 8032 with the standard library), so a broken or missing package cannot stop a release from being verified, and a compromised gateway has no key to sign with.

**The door (`server/door.py`).** Every address the app answers is one row in a table: method, path, the permission it needs, whether it needs the password again, and its handler. A row without a permission cannot be registered, so a forgotten check is a start-up error instead of a hole. Before a handler runs, the door checks in this order: the request names this computer as its host (stops a hostile website from pointing its own name here), a write comes from our own page, the session is alive, the write token of that session is present, the role holds the permission in that workspace. The same table produces the role test: every row against every role in two workspaces.

**The box (`change/box.py`).** Code of an added feature never runs inside the app. It runs as its own process with no network, no view of the home folder, no inherited secrets and hard limits on time, memory and files. It talks in lines of JSON to the host, and the host answers only what the package's signed manifest asked for and the owner approved. Its screen part runs in a separate frame that may run its own script and nothing else: no network, no cookies, no access to the page around it.

On Linux the kernel closes the box (Landlock for files, a list of permitted system calls, a network space of its own where the system allows it), on a Mac the system's own sandbox does. Three things differ on a Mac: added code may start threads, which end with the box; it can see the names in the top folder `/`, not what is inside; and its memory is watched from outside twenty times a second instead of being capped by the kernel. `attn/change/cage.py` tries every door before the first feature may run, and where one stays open no added code runs at all. Tested on GitHub's Macs with an Apple chip (macOS 26).

**Proof (`attn/proof.py`, `checks/`).** `checks/scope.json` freezes 27 checks and their parts before anything is scored; each part names the proof it needs and its kind: seen in real work, tried in a closed room, tried with a stand-in or a faster clock, seen by people, or checked by somebody else. One kind never stands in for another.

* A fact is one row: its name, the result, when, until when it counts, and what it was made from (program, program parts, speech models, terms, tests, computer). It is sealed with a key of this installation. When one of these is another one, when the row was changed, or when it is too old, the fact stops counting and the page says why.
* A part is as good as its weakest fact, a check as good as its weakest part. The five answers under “What you can rely on” are computed each time somebody looks and are stored nowhere. Go is not a permission: nothing in the app reads it.
* **Run checks** puts every group of tests into the line behind all clips. Each one runs as a program of its own with an empty home folder and no way to the outside. It stops within a second when a clip waits. A failure is tried once more, and both tries are written down.
* `checks/evidence.json` holds what the maker saw, for exactly one program: the fingerprint covers every file except the version number and this file, so results can be added without making themselves invalid. For any other program they count nothing.
* `python -m checks` is the same judge for a stranger. It starts from an empty installation and counts only what it has run itself. `--hidden` adds tests of the stranger's own.
* Limits: the seal finds accidents and edits by hand, not an attacker who runs as the same user. What the maker saw is the maker's word until somebody runs it again.

## 5. Terms

* **Source** a feed we may read. **Right** what one use of it is allowed to be, per account and market, with an expiry.
* **Opportunity** a ranked reason to make a video now. **Story** the verified package. **Claim** one checkable fact with evidence.
* **Edition** one language version with exact bytes and a digest. **Approval** a person's yes to that digest for one account and visibility.
* **Operation** one intended outside write. **Receipt** what the provider said back, redacted.
* **Grant** authority signed by the owner. **Stop** a committed epoch that outranks every grant.
* **Slot** one scheduled hour. It is accounted for exactly once: on time, late, caught up or missed.
