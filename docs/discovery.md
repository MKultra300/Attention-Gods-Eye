# Discovery and forecast evaluation

Run `python3 -m unittest -v tests.test_discovery` from the project root. Test fixtures are fictional. `discovery.demo()` returns seven eligible topics, one duplicate, one stale topic, a restricted source record and a correction that arrives after cutoff. Filtering to Facebook returns zero. The replay has no outcomes. There is no live audience measurement, verified improvement or global feed.

## Local ranking

Use `discovery.rank(events, as_of, platform=None, category=None, language=None, market=None, window="hour", timezone="UTC")`. Supply UTC or offset-bearing ISO timestamps. The clock passed as `as_of` is the observation cutoff. All dimensions use exact case-insensitive matches. The returned local time uses the IANA timezone. Durations remain fixed across daylight-saving transitions.

Each observation is a dictionary with these fields.

| Fields | Meaning |
| --- | --- |
| `source_id`, `event_id`, `revision` | Unique source and observation keys, plus a nonnegative integer revision. A correction replaces the full increment. |
| `id`, `title` | Stable canonical topic ID across sources and a display title. The data owner must reconcile aliases and overlapping measurements before ingestion. |
| `platform`, `category`, `language`, `market` | Display labels and selection dimensions. Expected sources include YouTube, TikTok, Instagram, Facebook, Podcast and Other. |
| `event_at`, `received_at`, `expires_at` | Event time, arrival and rights expiry. No inferred timezones. |
| `allowed_uses` | A list with both `discovery` and `forecast`. Missing permission or expiry excludes the event. |
| `views` | Nonnegative new views during one disjoint interval. Convert cumulative counters and harmonize units before ingestion. Do not equate downloads with views. |
| `fit`, `saturation` | Supplied editorial ratings from 0 to 100 for audience relevance and existing coverage. Neither is independently measured here. |
| `question`, `angle`, optional `hypothesis` | An open question, proposed original treatment and tentative audience motivation. Verify originality before production. |

For withdrawal, supply `source_id`, `op` of `revoke`, `expire` or `delete`, `event_at` and `received_at`. The entire source is excluded once the action is known and effective. Remove records from the original file and derived downstream stores when required. Historical reconstruction for authorized audits must never override a current rights decision. The input owner controls the event file and is responsible for its access, retention and deletion.

1. Exclude future or late observations until their event and receipt times pass. Retain the latest visible revision, merge identical replays and quarantine conflicting same-revision records. A correction with withdrawn rights cannot reactivate an older version.
2. Aggregate by canonical topic after filtering. The latest event supplies editorial fields, with source and event ID as stable tie breakers. A topic needs activity within the selected window and within six hours. A prior interval may be missing even when the current one is fresh.
3. Compare trailing hour, day, week, 30-day month, 90-day quarter and 365-day year with the preceding equal span. Each interval excludes its start and includes its end. Compute momentum as 50 + 20 × log₂((new views + 10) / (prior views + 10)), clamped to 0–100. The default score weights momentum 50%, fit 30% and unsaturated share 20%. Ties favor higher current views then ascending topic ID.
4. Show up to ten items, original source IDs, freshness, interval, missing platforms within scope, an uncertainty note and expiry. A score is a heuristic. Raw observations, forecasts and motive hypotheses are separate fields. Recompute at the next slot or sooner on rights changes. Filters cannot establish unobserved coverage.

## Prospective evaluation

Use `preregister(hypothesis, at)` before collecting outcomes. Defaults specify one hypothesis, 30 independent paired units, a 24-hour horizon, 10,000 incremental views to break out, a five-percentage-point hit lift and an extra hour of lead. These are experimental choices for this prototype. Choose units and thresholds before deployment using power analysis and the actual audience. Avoid reusing overlapping cohorts as independent tests.

Call `freeze(report, plan, unit)` before each horizon begins. It records issue time, eligibility pool, ranked IDs, current-popularity baseline, method and stopping rules. Store the resulting JSON in a trusted append-only system before outcomes become available. Checksums detect accidental edits. The library cannot establish registration time, independence, provenance or trusted custody on its own.

For `evaluate_forecasts(records, as_of)`, each record has a frozen `forecast`, `observed_through`, `received_at` and a `crossings` mapping for **every** eligible ID. The mapping holds independently measured first crossing timestamps, or null for verified non-crossings across the full horizon. Never treat missing reports as misses. Partial coverage, insufficient sample size, missing lead times or immature horizons are inconclusive. The demo cannot be promoted.

Hit rate averages each unit's fraction of selected topics breaking out. Median lead pools hours from issue to crossing among hits. The two arms share the same pool and cutoff. If ten or fewer topics qualify, both arms select the same set. Misses distinguish overlooked breakouts from forecasts failing to cross and show baseline membership. They cannot establish causes. Evaluate once at the fixed sample. Paired percentile intervals resample units 1,000 times with seed 23. Both lower bounds must meet the registered improvements. A negative upper bound signals regression. These are exploratory intervals without repeated-testing or multiple-comparison corrections.

For `evaluate_creators(pairs, plan, as_of)`, match one experiment to one human release per unit on platform, category, language and market. Supply the registered hypothesis, both publication timestamps and snapshots keyed by `"7"` and `"28"` with exact `measured_at` times at the respective elapsed ages. Retention and completion are fractions. Returning viewers, signed net followers and distribution use comparable counts. Delay is in seconds and cost in cents of the same currency. Results give experiment-minus-human means and paired intervals. Lower cost or delay is preferable. Missing ages or a small sample are inconclusive. These descriptive outcomes do not establish causality.

`review_weight` is a local trial helper. The caller must authenticate the reviewer, supply a trusted allowlist, and retain the returned history entries. It evaluates one registered trial, limits momentum to 45–55% and each change to five points, compensates in fit, and records the prior and next settings. A regression of the active trial reverts to 50%. Use the returned value as `momentum_weight` only after review. No live configuration changes occur. The examples in `tests/test_discovery.py` exercise synthetic improvement, denied review and regression. No real lift has been demonstrated.
