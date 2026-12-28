<!-- class: REFERENCE · what this is, what works, how to start it. The contract is docs/BRIEF.md. -->
# Attention God’s Eye

One app on your own computer for one loop:

1. **See** what people watch right now: by the hour, day, week and month.
2. **Re-clip** what you may use: one press fetches the film, finds its best moments, and finishes them as vertical clips with captions, cover, text and the maker's name.
3. **Look** at the finished clip.
4. **Post** it to your channels.

Beside that it writes, narrates and checks short films of its own from verified facts, in English, Korean, Vietnamese, Japanese and Hindi. Nothing goes out without a person's yes, and one button stops all publishing.

## What works, and what does not yet

State of 28 December 2026. "Tested" means automated tests on Linux; it does not mean used by real people or on a real Mac.

| Part | State |
| --- | --- |
| Viral board: Dailymotion, Wikimedia Commons, NASA and Blender | Works, read live |
| Viral board: YouTube | Built and tested with recorded answers. Needs your own free key; not yet read live |
| Viral board: TikTok, Instagram, Facebook | They give no list to an app like this. You paste a link or open their own chart |
| Clips from a film or your own recording | Works |
| Short films from facts, five languages | Works; needs people who read each language to pass them |
| Posting to YouTube by the app | Built and tested against a stand-in for YouTube on this computer. No live post has been made |
| Posting on TikTok, Instagram, YouTube and Facebook with your own last press | Works: one yes for the film, one press for each network. Tested in a browser with stand-ins for the networks' pages; not yet with a real account |
| Stop, budgets, roles, recovery, updates, added features | Built and tested |
| Installing with one line, an icon, starting by itself, updates that go back when they fail | Works on Linux, tested from an empty computer account. Not yet tried on a real Mac |

The app never downloads other people's clips from the networks. That is a rule, not a gap: it brings strikes, breaks their terms, and is not needed. Each such clip has other fast ways: ask its maker with a ready message, share or remix it in its own app, or bring a file you are allowed to use.

## Put it on your computer

You need a Mac with an Apple chip (M1 or newer, macOS 12 or newer) or a 64-bit Linux, 4 GB of free space and the internet. No administrator, no other programs.

1. Open the program **Terminal**. On a Mac: press ⌘ and the space bar, type `Terminal`, press Enter.
2. Paste this line and press Enter:

```bash
curl -fsSL https://raw.githubusercontent.com/MKultra300/attention-gods-eye/claude/nifty-volta-erbb4d/install.sh | bash
```

After a few minutes the app opens in your browser. From then on it starts by itself when you sign in to the computer, and it has an icon: on a Mac under **Applications** in your home folder, on Linux in the menu of programs. The app brings the parts for speech by itself while you already look around.

The same line brings the newest version later. If the new version does not start, the old one goes on running. This line takes the program away and keeps your work:

```bash
curl -fsSL https://raw.githubusercontent.com/MKultra300/attention-gods-eye/claude/nifty-volta-erbb4d/install.sh | bash -s -- --remove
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
.venv/bin/python -m gateway --open
```

The browser opens `http://127.0.0.1:8728`. Type your name and choose a password; the app gathers its first lists by itself. Speech and listening need two free models beside the program, in the folder `models`; without them the lists work and films wait. They come from the [sherpa-onnx releases](https://github.com/k2-fsa/sherpa-onnx/releases): `sherpa-onnx-whisper-turbo` and `sherpa-onnx-supertonic-3-tts-int8-2026-05-11`, and `silero_vad.onnx` in `models/silero`.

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

The code was written for this project. No licence has been chosen for it yet, so all rights stay with the owner of this repository. Parts of others, with their licence texts beside them: Three.js (MIT), the typefaces B612, Be Vietnam Pro, Gothic A1, Poppins and Zen Kaku Gothic New (SIL Open Font License), axe-core (MPL 2.0, used by the tests only), the face finder YuNet (MIT). Two stills in `tests/data` come from the film Spring, (CC) Blender Foundation, CC BY 4.0. The maps are Natural Earth, public domain. The voices of Supertonic 3 come under OpenRAIL-M, whose terms the owner has to accept before a public post; Whisper and Silero come under MIT.
