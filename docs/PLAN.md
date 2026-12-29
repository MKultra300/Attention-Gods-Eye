<!-- class: OPERATIONS · the build order and the resume point. Checkpoint block at the bottom is updated after every increment. -->
# Attention God’s Eye: implementation plan

> **For agentic workers:** work inline, one task at a time (superpowers:executing-plans). A task is done when its proof command passes, not when its code exists.

**Goal:** one nontechnical owner finds the most viral clips and shares them on every network with one press, and runs, updates and changes the app from inside. Since 29 December 2026 this loop comes first (BRIEF, amendments 10 and 11); the film factory below serves the owner's own videos.
**Architecture:** `docs/ARCHITECTURE.md`. **Spec:** `docs/BRIEF.md` (27 checks).
**Stack:** Python ≥3.12 standard library + `cryptography`; SQLite; media venv (skia-python, numpy, sherpa-onnx, FFmpeg); plain JS + vendored Three.js.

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
Revision: none yet. Working path: not built. Next: T1.
<!-- checkpoint:end -->
