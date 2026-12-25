# Deployment decisions and rollback

The deliverable is a single-user local review application. The supplied checkouts were Graphify, Claude Code, Open Agent, Spec Kit, BMAD-METHOD and Superpowers. No ATTENTION or Intelligence 28 implementation was identified there. The new repository leaves those six checkouts unchanged. Revisit reuse only after the relevant sources, license and tests are available.

| Choice | Evidence and limits | Reversal |
| --- | --- | --- |
| Python standard library, loopback HTTP, SQLite | One process for the review API, a thread per local worker, no outgoing provider clients. Atomic SQLite ledgers and epochs cover one host. Separate stores may conservatively invalidate an epoch on partial failure. A hosted queue and PostgreSQL add deployment, privacy and operations costs. No comparative availability benchmark was run. | Stop writes. Snapshot editorial state. Reconcile latches and all unknown operations before migrating. Retain old store read-only. |
| Canvas globe with CPU projection and a 2D table | Local Natural Earth geometry, no map API or GPU requirement. 2D works without acceleration. Only five markets. Missing dense-scene, human and reference-hardware comparisons. | Use 2D. No server migration. |
| Procedural illustrations and authored localized scripts | Original explanatory artwork and no downloaded clips. Scientific actors are geometric models. No media training, voice cloning or external generation API. No cost or quality comparison with real narration or licensed commercial models. | Keep the approved source digest for each cut. Replace just the affected sample after new review. |
| libx264 veryfast | See media/benchmark.json for 20 matched profile pairs. Ultrafast saved 0.89 seconds at median with about 4.1× the bytes. Both passed the local stream and similarity limits. | Keep the smaller current profile. Rebuild review previews locally on Linux. No recompression of existing releases. |
| Apple silicon launcher and local browser | Native ARM64 entry point and CPython runtime packaged together. No hosted tenant or external service. Native signing, Gatekeeper, playback on Safari and Mac hardware have not been tested. | Quit the local user session and remove the app bundle. Keep the separate private records folder until retention and recovery are resolved. The screening-room HTML remains independent. |
| Signed lab rehearsal, zero delivery adapters | Ed25519 role keys and migrations use throwaway stores. No arbitrary build execution or transferred credentials. A distributed TUF root, SLSA provenance, protected builder and external reviewer are absent. | Reject a proposal, undo local config or isolate the rehearsal. No production rollback command exists. |

## Storage and trust

The user account that owns the private directory is the local security boundary. The web app checks origin, host, role, workspace, session expiry, stale version and control epoch. Privileged local changes require a fresh owner key. Operator launches use a single-use random ticket that expires after 60 seconds. The browser removes the fragment and exchanges it locally for an eight-hour HttpOnly cookie. Keys are generated at first run and never included in distribution. Cookies are scoped by host, so use only a trusted OS and browser profile. Do not expose the HTTP server or forward it to a shared network. Access to real third-party accounts requires an independent secure service boundary.

The application keeps the desk, safety ledger, audit, previews and per-workspace worker timing in separate SQLite files. A snapshot captures editorial history only. Never import old role keys or permission state into recovery. Stop is workspace-wide. A confirmed Stop cannot prove a provider cancellation. External actions cannot be submitted by this build. See [data and access controls](governance.md).

## Optional Linux host

Use a dedicated, trusted Linux user if a machine must remain awake during further tests. The reviewed unit template in `deploy/attention.service` expects the project at `%h/attention`, an existing private `%h/.local/state/attention` directory, Python 3.11 or newer at /usr/bin/python3, and compatible user systemd sandbox support. Check the template on that host before enabling it. Only loopback traffic is allowed. It makes three restart attempts after the initial start in five minutes. The host must stay awake. This template has not been installed on a production machine. It is a separate local workspace and does not synchronize with a Mac.

## Rebuild the Mac package

The build host used uv, the Zig 0.14.1 Python distribution, CairoSVG 2.9.1, and the 20260929 Astral Python standalone release. Request the exact interpreter with `uv python install --no-bin --install-dir /path/to/runtime cpython-3.12.14-macos-aarch64-none`. The install-only stripped archive has SHA-256 `1bb3e53d231ee2c8881e8daf6426f4dd95bff0dda496af0f3af300357aa998d0`. Extract python/licenses from the corresponding verified pgo+lto full distribution with SHA-256 `332588681afefc98045995122657a64f8e708d0fb56e683733b1f7cc42157f97`. Build from a clean, committed checkout.

```sh
python -m ziglang cc -target aarch64-macos.12.0 -Os -s -o /path/to/Attention deploy/mac_launcher.c
python deploy/package_mac.py /path/to/Attention.zip /path/to/runtime/cpython-3.12.14-macos-aarch64-none /path/to/python/licenses /path/to/Attention
python deploy/review_html.py /path/to/Screening-Room.html
```

The packer verifies the plist, native executable architecture and permission bits, code signature load commands, package contents, five films and ZIP checksums. Those checks do not establish trust in a developer identity. Apple signing, notarization and target-Mac installation remain owner-controlled release tasks. No private signing key is included.

Bundled assets include Inter variable from @fontsource-variable/inter 5.3.2, Lucide icons 1.96.0, simplified Natural Earth land data via world-atlas 2.0.2, and the original scripts and movies. See the notices in docs and the Mac runtime licenses in Resources. The FFmpeg encoder, fonts used to render the films and external AI or voice models are not bundled. Review commercial clearance, local licensing and disclosures before any deployment.
