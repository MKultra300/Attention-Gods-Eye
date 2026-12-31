<!-- class: REFERENCE · what this is, what works, how to start it. The contract is docs/BRIEF.md. -->
# Attention God’s Eye

One app on your own computer for one loop:

1. **See** the clip that people watch most right now, by the hour, day, week or month, on a living globe.
2. **Share** it with one press. Every network you chose opens with the finished text: the clip's own link, its maker's name, and the way to your channel. Networks that you have connected get it without another press.
3. **Next.** The next clip is there at once. If you like, the best clip of every hour goes out by itself, day and night.

The app learns from what you share and skip, repairs itself when something breaks, and is updated from inside. Nothing is downloaded or copied, and one button stops everything.

Beside that it can post videos of your own: it finds the best moments, finishes them as vertical clips with captions, and takes them to TikTok, Instagram, YouTube and Facebook. It does this only when you ask for it.

## What works, and what does not yet

State of 31 December 2026. "Tested" means automated tests; it does not mean used by real people.

| Part | State |
| --- | --- |
| Lists: Dailymotion, Wikimedia Commons, NASA and Blender | Work, read live |
| List: YouTube | Built and tested with recorded answers. Needs your own free key; not yet read live |
| TikTok, Instagram, Facebook | They give no list to an app like this. You paste a link, anywhere in the app, and it is ready to share |
| Sharing on X, Facebook, Threads, YouTube, WhatsApp, Telegram, Reddit, Bluesky, LinkedIn | Built and tested in a browser with stand-ins for the networks' pages; not yet with real accounts. You press the last button on each network yourself |
| Posting by itself: X, Facebook pages, LinkedIn and Threads through Buffer; Telegram, Discord, Bluesky and Mastodon directly; X through its own paid door; others through Zapier, Make, IFTTT or n8n | Built and tested with stand-ins that answer like these networks; no real post has been made yet. You connect each one once |
| Free, paid, or both | One switch on the page Costs, with a limit for each month that the app never passes. In Free nothing can cost money. The prices are those of 29 December 2026 |
| An AI for the first line of a post, if you want one | All current Claude and GPT models to pick from, each with its price. It takes a key of your own from Anthropic or OpenAI, and never more than your limit. Built with the official packages of both and tested with stand-ins that answer like these companies; no real answer has been paid for yet. Without it the app writes the post itself, for nothing |
| Sharing on TikTok, Instagram and YouTube Shorts | They take no links from elsewhere. A clip that lives on TikTok or Instagram gets a button for the repost in its own app |
| Podcasts | Not covered: no podcast network takes links |
| Learning from what you share and skip | Works; can be switched off and forgotten |
| Posting videos of your own | One yes for the film, one press for each network. Tested with stand-ins; not yet with a real account. Posting to YouTube by the app itself is built and has never been live |
| Stop, budgets, roles, recovery, updates, added features | Built and tested |
| Installing with one line, an icon, starting by itself, updates by one press that go back when they fail | Works on Linux and on GitHub's Macs with an Apple chip. Not yet tried on a Mac at home |

The app never downloads other people's clips from the networks. That is a rule, not a gap: it brings strikes, breaks their terms, and is not needed. A shared link brings the same moment to the same people in seconds.

## Put it on your computer

You need a Mac with an Apple chip (M1 or newer, macOS 12 or newer) or a 64-bit Linux, 2 GB of free space and the internet. No administrator, no other programs.

1. Open the program **Terminal**. On a Mac: press ⌘ and the space bar, type `Terminal`, press Enter.
2. Paste this line and press Enter:

```bash
curl -fsSL https://raw.githubusercontent.com/MKultra300/attention-gods-eye/main/install.sh | bash
```

A Mac may answer **Possible malware, Paste blocked**. Apple shows this to people who seldom use Terminal, whatever they paste. Press **Paste Anyway**. If it says **Malware Detected** or **Malicious Script Blocked** instead, stop: then something is wrong with the line or with its address.

After a few minutes the app opens by itself: on a Mac in Google Chrome, and without Chrome in your usual browser. From then on it starts by itself when you sign in to the computer, and it has an icon: on a Mac under **Applications** in your home folder, on Linux in the menu of programs. Only when you bring a video of your own does the app fetch its speech parts (about 700 MB) by itself.

Later the app says itself when a newer version is there, and one press brings it. If the new version does not work, the old one comes back. The same line repairs the program. This line takes the program away and keeps your work:

```bash
curl -fsSL https://raw.githubusercontent.com/MKultra300/attention-gods-eye/main/install.sh | bash -s -- --remove
```

## Start it from the source

For people who change the program. You need Python 3.12 or newer, ffmpeg, and on Linux the packages `libegl1 libgl1 libgles2`.

```bash
python3 -m venv .venv && .venv/bin/pip install --require-hashes -r packaging/requirements-core.txt
```

```bash
python3 -m venv .venv-media && .venv-media/bin/pip install --require-hashes -r packaging/requirements-media.txt
```

```bash
mkdir -p models
```

```bash
.venv/bin/python -m gateway --open
```

The browser opens `http://127.0.0.1:8728`. Type your name and choose a password; the app gathers its first lists by itself. With the empty folder `models` beside it, the app fetches its speech parts when a video needs them; without that folder films with speech wait.

## Find your way

| Document | What it is |
| --- | --- |
| [docs/BRIEF.md](docs/BRIEF.md) | The owner's contract: 27 requirements and the amendments since |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Decisions, safety contract, what was compared and why |
| [docs/OPERATOR.md](docs/OPERATOR.md) | How to run it, also shown in the app |
| [docs/RECOVERY.md](docs/RECOVERY.md) | What to do when something breaks, also shown in the app |

`attn/` is the app, `gateway/` the small independent program in front of it that installs updates and keeps a recovery page alive, `web/` the screens, `tests/` the tests.

```bash
.venv/bin/python -m tests.run -j 3
```

## Whose work is in it

The code was written for this project. No licence has been chosen for it yet, so all rights stay with the owner of this repository. Parts of others, with their licence texts beside them: Three.js (MIT), the typefaces B612, Be Vietnam Pro, Gothic A1, Poppins and Zen Kaku Gothic New (SIL Open Font License), axe-core (MPL 2.0, used by the tests only), the face finder YuNet (MIT). The installer fetches the Python packages with a checksum for each: `packaging/core.in` names them, among them the official ones of Anthropic and OpenAI (both Apache 2.0), which the app loads only after you picked one of their models. Two stills in `tests/data` come from the film Spring, (CC) Blender Foundation, CC BY 4.0. The maps are Natural Earth, public domain. The voices of Supertonic 3 come under OpenRAIL-M, whose terms the owner has to accept before a public post; Whisper and Silero come under MIT.
