# ATTENTION · God’s Eye

A local, single-operator review studio for the Dallas eclipse explainer. **Pilot, changes, live distribution, unattended operation and business advantage are all on HOLD.** No external write or spending adapter is installed.

## Open on an Apple silicon Mac

1. Extract the Mac ZIP. Drag **ATTENTION God’s Eye.app** onto the Desktop. Double-click the icon to open the workspace in your default browser. The package includes an ARM64 Python runtime.
2. If macOS blocks this development build, keep it closed. It lacks a Developer ID signature and notarization. Request a trusted signed release before installation where required. The separate **ATTENTION-Screening-Room.html** file can play the five drafts offline. It has no service or controls over the studio.
3. Choose a market on the globe or use **2D**. Press Play, then choose **Save MP4** to keep the original sample file. Use the on-screen Operator guide or the [operator walkthrough](docs/operator.md).
4. Closing the tab leaves the local worker running while its host is awake. Double-click again to open a new operator session. Signing out of macOS ends the service. A sleeping or powered-off Mac cannot provide continuous operation.

The desktop launcher uses a private data folder under `~/Library/Application Support/ATTENTION Gods Eye`. The Mac user owns local operator access. Never share the folder, secrets or computer account. Use the original signed and approved software on an isolated machine before considering real accounts.

## What you can verify

- [Original 37-second English film](media/en.mp4), [Korean](media/ko.mp4), [Vietnamese](media/vi.mp4), [Japanese](media/ja.mp4) and [Hindi](media/hi.mp4). All are silent, have embedded captions and are awaiting human review. See [sampled frames](media/cuts.jpg), [method and timing](media/README.md) and the [two astronomical calculations](evidence/story.json).
- Local controls for holds, corrections, shared recall, edition verification, emergency Stop, snapshots, role sessions, a limited caption rule editor and a [durable caption audit](docs/audit.md). See [safety boundaries](docs/safety.md) and [release rehearsal](docs/releases.md).
- A [local ranking and evaluation library](docs/discovery.md) and [hourly collector](docs/worker.md). No external sources are configured. The synthetic replay is separate. No provider, business or audience outcomes are claimed.
- [Verification status](docs/validation.md), [provider matrix](docs/routes.md), [security and accessibility review](docs/governance.md), [recovery](docs/recovery.md), [architecture and deployment](docs/architecture.md). The **Checks & proof** screen lists all 27 requirements and all 25 intended destination combinations. Exported proof is self-generated.

## Source installation and independent rerun

Use a private, trusted machine with Python 3.12. From the repository root run `python3 server.py --open`. The default loopback port is 3000. Pass `--port 0` to request a free port. Select the operator file in the printed data directory (`.runtime/studio-operator.key` by default). The source-only convenience scripts instead use the folder named `Private studio`. The local web host requires only the standard library. Extra dependencies enable rendering, recomputation and development checks. The Python source launcher is separate from the packaged Mac app.

A reviewer can unpack the source archive into a new directory and run the following on Linux x86-64. Use Chromium on PATH, OpenSSL 3, ffmpeg with libx264, ffprobe, Noto Sans, Noto CJK and Noto Devanagari at the paths in [the media guide](media/README.md). No owner secrets or network accounts are needed. Installing the test dependencies requires PyPI access.

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r verification-requirements.txt
.venv/bin/python verify.py --full
```

A shorter `python3 verify.py` runs the local core suites and rehearsal with Linux OpenSSL 3. Both commands use disposable fixtures and write output to `.runtime/verification`. Neither accepts a live target. A real independent reviewer must also control the expected answers, hidden tests and release identity. The contents of this repository cannot grant independent approval.
