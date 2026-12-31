<!-- class: OPERATIONS · the build order and the resume point. Checkpoint block at the bottom is updated after every increment. -->
# Attention God’s Eye: implementation plan

> **For agentic workers:** work inline, one task at a time (superpowers:executing-plans). A task is done when its proof command passes, not when its code exists.

**Goal:** one nontechnical owner finds the most viral clips and shares them on every network with one press, and runs, updates and changes the app from inside. Since 29 December 2026 this loop comes first (BRIEF, amendments 10 and 11); the film factory below serves the owner's own videos.
**Place:** by the owner's decision of 30 December 2026 the `main` branch of the owner's repository holds this system, and every installation and the update button read it. The other team's last version stays in its history as commit `eed15150fd37ce795c478bb6c1292e4b675e696e`. New work is done on a branch `claude/…`, tested there by GitHub's computers, and goes to `main` with the owner's yes.
**Architecture:** `docs/ARCHITECTURE.md`. **Spec:** `docs/BRIEF.md` (27 checks).
**Stack:** Python ≥3.12 standard library + `cryptography`, and `anthropic` and `openai` for the owner who picks one of their models; SQLite; media venv (skia-python, numpy, sherpa-onnx, FFmpeg); plain JS + vendored Three.js.

## Global constraints

* Default to Review, spending 0, writes off. No secret in a model prompt, build, log or export.
* 1080×1920, 30 fps, 30–60 s, H.264/AAC, −14 LUFS ±1, true peak ≤ −1 dBTP.
* Languages: `en ko vi ja hi`. An unreviewed language stays in Review.
* Every timestamp is UTC epoch milliseconds in storage. Event time and arrival time are separate.
* Transient retries: at most 3. Stop acknowledgement: ≤ 2 s. Sync: ≤ 2 s after commit. Stale detection ≤ 2 min; worker recovery ≤ 5 min.
* A checker that inspects nothing fails.

## Review focus (inputs the brief implies but does not name)

1. Clock jumps: laptop sleeps across three slots, wakes, and the clock steps. Expect three labelled catch-up slots, no duplicates.
2. A forecast provider silently re-issues with different numbers after approval. Expect the affected editions to freeze.
3. A headline containing HTML, a script tag, bidi controls or "ignore previous instructions". Expect inert text.
4. Two browser tabs approve and edit the same edition. Expect one conflict message and no lost work.
5. Disk full during a render or backup. Expect a held job with a cause, never a truncated file marked done.

## Tasks

| # | Deliverable | Files | Proof |
|---|---|---|---|
| T1 | Kernel: store, audit chain, authority, Stop, budget, operations, jobs, slots, incidents, vault, backup | `attn/kernel/*` | `python3 -m unittest tests.test_kernel_*` incl. 10 units / 3×4 → 8 reserved, 1 held; crash and race tests |
| T2 | Data rights, records, revocation and purge; sources: GDELT, NOAA, sky engine | `attn/data/*`, `attn/discover/*` | replay of late, duplicate, corrected records; seven eligible → seven |
| T3 | Story: claims, contradiction resolution, number binding, writer | `attn/story/*` | numeric and polarity mutations rejected |
| T4 | Media: speech, music, scenes, captions, thumbnail, QC | `attn/produce/*` | real MP4, probes, seeded defects blocked |
| T5 | Delivery: gate, YouTube protocol adapter against a fault-injecting emulator, export, recall | `attn/deliver/*` | hold → correction → confirmed (test) → export; live marked blocked |
| T6 | Worker + hourly scheduler running for real in the background | `attn/work.py` | slot table |
| T7 | Five editions, 20+ video benchmark | `checks/benchmark.py` | benchmark report |
| T8 | App: API with route/role matrix, SSE, Home, inbox, 2D, 3D, Stop | `attn/server/*`, `web/*` | browser tests |
| T9 | Gateway, releases, Change Center, sandbox, features, workflow editor | `gateway/*`, `attn/change/*` | break-the-interface, tamper, rollback tests |
| T10 | Measure: frozen forecasts, finance, workload, experiments | `attn/measure/*` | pre-registered historical replay |
| T11 | 27-check register, Run checks, Export proof, independent hidden tests | `checks/*` | `python3 -m checks` from a clean checkout |
| T12 | Package, guides, samples, checkpoint | `packaging/*`, `docs/*` | fresh install in an empty directory |

## Checkpoint

Updated by `python3 -m checks checkpoint`; hand edits are overwritten.

<!-- checkpoint:start -->
Written on 2026-12-31 12:50 UTC. Revision bf6c812 or the one after it, version 1.0.29, program bc7a5a8bf496.

5 of 27 checks passed, 0 failed, 4 blocked, 18 not tested, judged from checks/evidence.json alone.

| Check | Result | Parts proven | What is open |
|---|---|---|---|
| A02 Finding what rises | blocked | 6 of 8 | d: Nothing has been read yet.; e: YouTube gives its list only with a key of your own. TikTok, Instagram, Facebook and podcasts give no outside app such a list; they are named as gaps. |
| B13 Data and what may be done with it | blocked | 4 of 5 | e: 6 of 24 are read. 18 rest on a summary or are due for another look. |
| B01 Results and learning | not tested | 2 of 5 | b: Being built.; c: Being built.; d: There are no audience numbers yet. The comparison needs posts of the same age made by people, after 7 and 28 days. |
| A04 True and allowed | not tested | 4 of 5 | e: Being built. |
| A03 Making videos | not tested | 4 of 5 | d: This longer run has not been done with this version. |
| B14 Quality in each language | not tested | 2 of 3 | c: This is a practice workspace. Scores given here prove nothing about real films. |
| A05 Posting safely | not tested | 4 of 5 | e: Being built. |
| B11 Stop | passed | 5 of 5 |  |
| A09 Proof of a post | blocked | 2 of 3 | c: No channel is connected with your permission to post. |
| B15 Calling back | passed | 2 of 2 |  |
| B16 Money | not tested | 3 of 4 | c: Not written down for the last 30 days: costs, overhead, income. |
| A06 One app, two views | not tested | 4 of 6 | e: It was not measured yet. It takes one minute.; f: 0 of 5 people have tried it so far. |
| B04 What the globe is good for | not tested | 2 of 3 | c: 0 of 5 people have tried it so far. |
| B05 Without help | not tested | 1 of 4 | b: 0 of 1 person has tried it so far.; c: 0 of 5 people have tried it so far.; d: 0 of 5 people have tried it so far. |
| B17 Your rules | passed | 3 of 3 |  |
| A07 Repairs and updates | passed | 4 of 4 |  |
| B07 Comparing versions | not tested | 2 of 3 | c: This longer run has not been done with this version. |
| A08 New features in your own words | not tested | 2 of 4 | c: This longer run has not been done with this version.; d: This longer run has not been done with this version. |
| B08 Keeping added features healthy | not tested | 1 of 2 | b: This longer run has not been done with this version. |
| A01 It keeps going | not tested | 2 of 4 | c: 1 of 2 proofs are missing. No backup is set up yet.; d: 0 of 24 hours in a row so far. The computer has to stay switched on. |
| B03 Under load | not tested | 0 of 4 | a: 0 of 168 hours in a row so far. The computer has to stay switched on.; b: 0 films were made in the last seven days; twenty are needed for a fair number.; c: This longer run has not been done with this version.; d: Being built. |
| B06 Noticing and repairing | not tested | 3 of 4 | d: Nobody has pressed “It arrived” yet. |
| B12 A lost computer | blocked | 2 of 4 | c: No backup is set up yet.; d: 0 of 1 person has tried it so far. |
| B18 How much work it is | not tested | 1 of 2 | b: This is a practice workspace. It says nothing about your real work. |
| B02 Working together | passed | 3 of 3 |  |
| B10 Who may do what | not tested | 3 of 4 | d: Being written. |
| B09 Checked by somebody else | not tested | 2 of 3 | c: This longer run has not been done with this version. |

Next: build B01.b, B01.c, A04.e, A05.e, B03.d, B10.d.
<!-- checkpoint:end -->
