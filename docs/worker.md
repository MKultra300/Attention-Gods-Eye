# Hourly collection and operating limits

Run `python3 -m unittest -v tests.test_worker` from the project root. The desk supervisor calls `worker.tick` every 30 seconds for each workspace, independently of browser tabs. This requires a running host and desk process. A sleeping host cannot collect data. No unattended service registration, provider connection or external alert destination is included.

## Standalone local operation

Use an isolated SQLite file per input and workspace. Keep the desk databases separate. Run only one scheduler per file.

```sh
python3 worker.py --db .runtime/worker.sqlite --once
python3 worker.py --db .runtime/worker.sqlite --interval 30
```

In another shell, `python3 worker.py --db .runtime/worker.sqlite --stop` latches collection off. `--resume` clears that latch. Terminate the polling process separately if desired. This controls observation only. The desk's publishing Stop remains independent. The worker contains no publishing, credential, spending, network or notification client.

A run without a provider records a blocked slot. For separately authorized local data, start a separate collector with `--input` pointing to a local UTF-8 JSON object with `licensed` set to true, `simulated` set to false and an `events` array following [the discovery schema](discovery.md). The file owner must verify permission and supply an updated file by atomic replacement. Declaration checks cannot authenticate a source. Do not use customer data or secrets. The supplied fixture identifiers are rejected. The default desk never imports this file.

| Limit | Local choice |
| --- | --- |
| Sources | One explicit file. Look for YouTube, TikTok, Instagram, Facebook, Podcast and Other as separate coverage categories. No outbound request quota is allocated. |
| Volume | At most 1,000 records and 1 MiB per file. At most ten distinct topics. One hourly UTC slot and one pending retry per worker. |
| Languages | Source-supplied labels, filterable without translation. The separate synthetic replay has en, es and fr. No provider or market is guaranteed. |
| Minimum coverage | At least one authorized fresh topic to display. All six categories for full coverage. Missing categories remain gaps. All automation stays disabled. |
| Rendering | Real collector runs zero renderers. The queue model separately assumes two simulated workers and 40 seconds per preview. |
| Retry budget | At most three transient retries after 30, 60 and 120 seconds. Never cross into the next hour. Invalid and unlicensed inputs are held immediately. |

SQLite retains timing, source path, content digest and incident type. It does not cache raw events or titles. Inputs are rechecked against the digest for display. Changed, missing or expired results are withheld. Protect and remove the original input separately on withdrawal. Polling the same hour suppresses duplicate starts. A later start records skipped hours and recovers at the current slot. No historical success is invented. Restarts preserve the latch, completed slots and retry deadlines.

## Evidence and recovery

Call `worker.state(path)` for heartbeat, last run, coverage, incident, gaps, suppressed polls, recoveries and rolling 24-hour and 168-hour accounting. A scheduled start and a successful collection are separate events. The timing table records first start per slot and the latest outcome as successful, partial, failed or unconfigured. A successful result means all expected categories were represented by the local file. It makes no assertion about external provider uptime. Check at least 167 starts within five minutes per 168 actual UTC slots and zero duplicate runs. The test with an injected clock uses a separate database and records 168 unconfigured synthetic starts. It supplies no wall-clock continuity evidence. The real preview p95 remains unknown.

1. Inspect health every 30 seconds from an independent monitor. At 90 seconds without heartbeat, state reports lost. A stale, missing or changed feed also closes display. Inspect the input permission, expiry, filesystem and worker logs without exposing source content.
2. Keep publishing held. For a stopped process restart the same command against the same database within five minutes. Confirm a fresh heartbeat and inspect skipped hours. Check any retry deadline before attempting repairs. A persistent failure is isolated for the rest of that slot.
3. Escalate a missed deadline or persistent failure to the authorized duty operator. Record detection, receipt, acknowledgement, intervention and recovery times. Confirm fresh coverage and review holds before resuming. No alert is sent by this prototype. An independent monitor, authorized delivery receipt and a timed closed-app failure drill are still required to validate this procedure.

## Simulated load and staffing

`worker.replay_load(rate)` models 30 virtual minutes of arrivals with a read-only dispatch pause from second 900 to 930. The model assumes normal peak demand of two jobs per minute. A waiting capacity of 64 prevents unbounded growth. Overflow raises an error. Each job consumes no actual resources beyond test execution and incurs no provider charges.

| Virtual jobs/min | Unique jobs completed | Peak waiting | Modeled preview p95 | Drain after arrivals |
| --- | --- | --- | --- | --- |
| 2 | 60 of 60 | 1 | 40 s | 10 s |
| 4 | 120 of 120 | 30 | 610 s | 615 s |

These are deterministic scheduling calculations. Measure actual rendering time, cost, Stop latency and durability separately at normal and double load. The stress p95 exceeds ten minutes. No real preview benchmark is inferred from the model.

A separate `replay_outage` groups fifty affected jobs by one dependency, tracks per-job attempts and isolation, and records an owner, next action and simulated restoration. For source-to-edition trace and cost accounting see [the offline safety simulation](safety.md). The two rehearsals are independent. `operator_load` accepts one complete day's edition count, interventions with work and decision-age minutes, and staffing limits. It reports intervention rate per 100 editions, total work minutes and maximum decision age against the limits. Real interventions, staffing limits, cost and audience outcomes remain unknown.
