# Local preview rendering

The review host can rebuild a short from the five bundled, pinned eclipse scripts and the illustrated renderer. Each result is a **silent review copy** at 360 × 640, 12 frames per second and 37 seconds. A successful encode cannot change publication authority or the final 720 × 1280 exports. Title edits in the desk do not alter the pinned script.

## Availability

Use Linux with Python 3.11+, the versions in `media/requirements.txt`, Pillow with complex-script shaping, Noto fonts at the system paths in `media/render.py`, FFmpeg with libx264 and ffprobe in `/usr/bin`. The app can serve the existing editions without the optional rendering stack. Availability checks for modules, tools and representative fonts. Encoding failures such as a missing codec or incomplete font installation leave a failed job.

## Controls and limits

- The queue stores at most five editions in each of two workspaces. One worker lock serializes active renders across both. The preview starts from the beginning after worker loss. The next worker reclaims unfinished work once the worker and rendering process release their lock.
- A request is keyed to workspace, language, renderer bytes, script bytes and encoder profile. Identical requests share the same job. A failed job can be requested again. Each job has at most four attempts, counting interruptions. Keep a persistently failing job isolated while inspecting the environment.
- A render has a 180-second wall limit under its supervisor. Verification has a separate 20-second limit. The verifier requires one H.264 video stream, 444 decoded frames, 37 seconds and the specified dimensions and frame rate. SQLite commits verified bytes and their SHA-256 together. Every download requires current inputs and matching bytes.
- Shared recall permanently freezes that workspace's preview queue. It cancels outstanding jobs, clears stored previews and prevents a late result from becoming available. An existing copy on another device, an interrupted temporary directory and external backups need separate handling.
- The worker copies only the digest-pinned Python renderer and one script to a fresh temporary directory. Its isolated Python interpreter receives a small allowlisted environment, disconnected standard streams and only the worker lock as an extra descriptor. No credentials, HTTP context, user text or arbitrary scripts are supplied. The native toolchain and OS account remain trusted. There is no separate kernel sandbox here. Never run unreviewed templates, plug-ins or customer material through this path. Keep new code and untrusted workloads on a separately provisioned machine without production credentials.

## Evidence

Run `python -m unittest -v tests.test_render_queue` for controlled tests covering duplicate requests, mutual exclusion, workspace isolation, restart, cancellation, altered bytes, missing tools, pinned inputs, timeouts, retry caps and process environment. Unit tests substitute the encoder or its subprocess and cannot establish real video quality.

A separate disposable fixture ran the real English queue from scratch on the shared Linux host. It rendered on the first attempt and returned 1,393,871 verified bytes in 20.327 seconds including startup and retrieval. The database and temporary work were discarded. The first job started at 2026-12-25 02:20:11 UTC and reached ready at 02:20:31 UTC. Its MP4 SHA-256 was `ecdfa7e2cf255db98bef3167ac5173789e554a5b013094c5ebadee649a1e7460`. This observation cannot establish service latency percentiles, spend, human review, simultaneous workload throughput or external delivery.

A separate fresh run at 02:21:07 UTC with lock inheritance enabled took 21.310 seconds and produced identical verified bytes.
