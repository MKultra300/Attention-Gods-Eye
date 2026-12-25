"""Local, point-in-time opportunity ranking and predeclared paired evaluations."""

from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from hashlib import sha256
import json
from math import isfinite, log2
from random import Random
from statistics import mean, median
from zoneinfo import ZoneInfo

WINDOWS = {
    k: timedelta(hours=h)
    for k, h in dict(
        hour=1, day=24, week=168, month=720, quarter=2160, year=8760
    ).items()
}
DIMENSIONS = ("platform", "category", "language", "market")
PLATFORMS = ("YouTube", "TikTok", "Instagram", "Facebook", "Podcast", "Other")
METHOD = (
    "Trailing view increments against the previous equal window, "
    "smoothed with 10 views. Score = {}% momentum + {}% editorial fit "
    "+ 20% unsaturated share. Not a probability."
)


def _time(value):
    dt = datetime.fromisoformat(value)
    if dt.utcoffset() is None:
        raise ValueError("An explicit UTC offset is required")
    return dt.astimezone(UTC)


def _iso(dt):
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _number(value, upper=float("inf")):
    if (
        type(value) not in (float, int)
        or not isfinite(value)
        or not 0 <= value <= upper
    ):
        raise ValueError("Expected a nonnegative finite metric within range")
    return value


def _digest(record):
    return sha256(
        json.dumps(record, sort_keys=True, allow_nan=False).encode()
    ).hexdigest()


def _resolve(events, cutoff, uses, excluded):
    """Corrections replace entire increments. Tombstones win over data."""
    latest = defaultdict(list)
    denied = set()
    for row in events:
        if not row.get("source_id"):
            raise ValueError("Each event needs a source")
        if _time(row["received_at"]) > cutoff:
            excluded["not_yet_received"] += 1
        elif _time(row["event_at"]) > cutoff:
            excluded["future"] += 1
        elif row.get("op", "observe") in {"delete", "revoke", "expire"}:
            denied.add(row["source_id"])
        elif row.get("op", "observe") == "observe":
            if (
                not row.get("id")
                or not row.get("event_id")
                or type(row.get("revision")) is not int
            ):
                raise ValueError("An observation needs IDs and an integer revision")
            latest[row["source_id"], row["event_id"]].append(row)
        else:
            raise ValueError("Unknown observation operation")

    for key, rows in sorted(latest.items()):
        if key[0] in denied:
            excluded["withdrawn"] += len(rows)
            continue
        revision = max(_number(r["revision"]) for r in rows)
        current = [r for r in rows if r["revision"] == revision]
        excluded["superseded"] += len(rows) - len(current)
        if (
            len(
                {
                    _digest({k: v for k, v in r.items() if k != "received_at"})
                    for r in current
                }
            )
            > 1
        ):
            excluded["conflict"] += len(current)
            continue
        excluded["duplicate"] += len(current) - 1
        row = min(current, key=lambda r: _time(r["received_at"]))
        if not isinstance(row.get("allowed_uses"), list) or not uses.issubset(
            row["allowed_uses"]
        ):
            excluded["disallowed"] += 1
        elif not row.get("expires_at") or _time(row["expires_at"]) <= cutoff:
            excluded["expired"] += 1
        else:
            yield row


def rank(
    events,
    as_of,
    *,
    platform=None,
    category=None,
    language=None,
    market=None,
    window="hour",
    timezone="UTC",
    limit=10,
    max_age_hours=6,
    momentum_weight=50,
):
    """Rank distinct canonical opportunity IDs using only available observations."""
    if window not in WINDOWS or type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError("Choose a supported window and a limit in 1..10")
    if type(momentum_weight) is not int or not 45 <= momentum_weight <= 55:
        raise ValueError("Momentum weight must stay within five points of baseline")
    cutoff = _time(as_of)
    local = ZoneInfo(timezone)
    filters = dict(zip(DIMENSIONS, (platform, category, language, market)))
    freshness = timedelta(hours=_number(max_age_hours))
    excluded = Counter()
    groups = defaultdict(list)
    span = WINDOWS[window]
    for row in _resolve(events, cutoff, {"discovery", "forecast"}, excluded):
        if any(
            v is not None and row[k].casefold() != v.casefold()
            for k, v in filters.items()
        ):
            excluded["filtered"] += 1
            continue
        age = cutoff - _time(row["event_at"])
        if age < max(2 * span, WINDOWS["year"]):
            groups[row["id"]].append(row)
        else:
            excluded["outside_history"] += 1

    items = []
    covered = set()
    for key, records in sorted(groups.items()):
        last = max(
            records, key=lambda r: (_time(r["event_at"]), r["source_id"], r["event_id"])
        )
        latest = _time(last["event_at"])
        if cutoff - latest >= freshness or cutoff - latest >= span:
            excluded["stale"] += 1
            continue
        increments = [
            (cutoff - _time(r["event_at"]), _number(r["views"])) for r in records
        ]
        totals = {
            name: sum(v for age, v in increments if age < duration)
            for name, duration in WINDOWS.items()
        }
        now = totals[window]
        prior = sum(v for age, v in increments if span <= age < span * 2)
        growth = log2((now + 10) / (prior + 10))
        momentum = round(min(100, max(0, 50 + 20 * growth)), 2)
        fit = _number(last["fit"], 100)
        saturation = _number(last["saturation"], 100)
        score = round(
            (
                momentum_weight * momentum
                + (80 - momentum_weight) * fit
                + 20 * (100 - saturation)
            )
            / 100,
            2,
        )
        expiry = min(
            [latest + min(freshness, span)] + [_time(r["expires_at"]) for r in records]
        )
        current = [
            r for r in records if cutoff - _time(r["event_at"]) < min(freshness, span)
        ]
        covered.update(r["platform"].casefold() for r in current)
        items.append(
            {
                **{k: last[k] for k in (*DIMENSIONS, "title", "question", "angle")},
                "id": key,
                "score": score,
                "views": totals,
                "prior_views": prior,
                "momentum": momentum,
                "fit": fit,
                "saturation": saturation,
                "uncertainty": "No prior activity"
                if not prior
                else "Sparse comparison"
                if min(now, prior) < 100
                else "Uncalibrated",
                "last_event": _iso(latest),
                "expires_at": _iso(expiry),
                "age_minutes": (cutoff - latest).total_seconds() // 60,
                "observation": f"{now} views in selected window vs {prior} previously",
                "prediction": f"Opportunity score {score}/100, expires {_iso(expiry)}",
                "hypothesis": last.get("hypothesis", "Audience motives unknown"),
                "platforms": sorted({r["platform"] for r in current}),
                "source_ids": sorted({r["source_id"] for r in records}),
            }
        )
    items.sort(key=lambda x: (-x["score"], -x["views"][window], x["id"]))
    popular = sorted(items, key=lambda x: (-x["views"][window], x["id"]))
    return {
        "as_of": _iso(cutoff),
        "local_time": cutoff.astimezone(local).isoformat(),
        "timezone": timezone,
        "filters": filters,
        "window": window,
        "limit": limit,
        "window_start": _iso(cutoff - span),
        "method": METHOD.format(momentum_weight, 80 - momentum_weight),
        "momentum_weight": momentum_weight,
        "coverage": "Supplied, authorized observations only. Never global.",
        "coverage_gaps": [
            p
            for p in ([platform] if platform else PLATFORMS)
            if p.casefold() not in covered
        ],
        "eligible": len(items),
        "pool": sorted(i["id"] for i in items),
        "popularity": [i["id"] for i in popular[:limit]],
        "items": [dict(i, rank=n) for n, i in enumerate(items[:limit], 1)],
        "excluded": {k: v for k, v in sorted(excluded.items()) if v},
    }


def demo(window="hour", platform=None, category=None, language=None, market=None):
    """Fixed fictional data. Never called from the worker."""
    cutoff = _time("2026-06-01T12:00:00Z")
    topics = [
        (
            "Balcony basil in a heatwave",
            "YouTube",
            "Garden",
            "en",
            "US",
            "When is shade more useful than water?",
            "Compare two identical pots for a week.",
        ),
        (
            "The night train desk",
            "TikTok",
            "Travel",
            "en",
            "GB",
            "Can a sleeper double as an office?",
            "Measure usable space with a paper laptop.",
        ),
        (
            "A quieter city walk",
            "Instagram",
            "Travel",
            "es",
            "ES",
            "Which streets avoid peak noise?",
            "Map one route with two different start times.",
        ),
        (
            "Repair a loose notebook spine",
            "YouTube",
            "Craft",
            "en",
            "CA",
            "How long will a paper hinge last?",
            "Film a repeated opening test.",
        ),
        (
            "The sound of a bread crust",
            "Podcast",
            "Food",
            "fr",
            "FR",
            "Does crackle predict texture?",
            "Pair a blind listening test with crumb notes.",
        ),
        (
            "A pocket weather station",
            "TikTok",
            "Science",
            "en",
            "US",
            "Does a tree cool the sidewalk?",
            "Log temperatures at three matched sites.",
        ),
        (
            "One pot, three leftovers",
            "Instagram",
            "Food",
            "en",
            "US",
            "What freezes well after reheating?",
            "Compare texture on day one and day four.",
        ),
    ]
    signals = []
    for index, (title, provider, subject, lang, region, question, angle) in enumerate(
        topics
    ):
        topic = f"demo-{index + 1}"
        for offset, value in [
            (15 + index, 350 - 24 * index),
            (75, 75 + 30 * index),
            (1500, 550),
            (11000, 1000),
            (50000, 2600),
            (150000, 5200),
        ]:
            event = cutoff - timedelta(minutes=offset)
            signals.append(
                dict(
                    id=topic,
                    title=title,
                    platform=provider,
                    category=subject,
                    language=lang,
                    market=region,
                    source_id=f"fixture-{provider}",
                    event_id=f"{topic}-{offset}",
                    revision=1,
                    event_at=_iso(event),
                    received_at=_iso(event + timedelta(minutes=1)),
                    expires_at=_iso(cutoff + timedelta(days=1)),
                    allowed_uses=["discovery", "forecast"],
                    views=value,
                    fit=92 - index * 4,
                    saturation=22 + index * 7,
                    question=question,
                    angle=angle,
                    hypothesis="A practical comparison may help viewers decide. Untested.",
                )
            )
    signals += [
        signals[0].copy(),
        dict(signals[2], id="old", event_id="stale"),
        dict(signals[0], id="restricted", event_id="restricted", allowed_uses=[]),
        dict(signals[0], revision=2, received_at=_iso(cutoff + timedelta(minutes=1))),
    ]
    report = rank(
        signals,
        _iso(cutoff),
        window=window,
        platform=platform,
        category=category,
        language=language,
        market=market,
    )
    report.update(
        simulated=True,
        coverage="Synthetic replay only. No provider connections or global coverage.",
        evaluation={"status": "inconclusive", "reason": "No observed outcomes"},
    )
    return report


def _seal(fields):
    return dict(fields, checksum=_digest(fields))


def _checked(frozen):
    if frozen["checksum"] != _digest(
        {k: v for k, v in frozen.items() if k != "checksum"}
    ):
        raise ValueError("Frozen record was changed")
    return frozen


def preregister(
    hypothesis,
    at,
    *,
    sample=30,
    horizon_hours=24,
    breakout_views=10000,
    minimum_hit_lift=0.05,
    minimum_lead_hours=1,
):
    """One hypothesis and a fixed number of independent paired units."""
    if (
        not isinstance(hypothesis, str)
        or not hypothesis.strip()
        or type(sample) is not int
        or sample < 30
    ):
        raise ValueError("Specify one hypothesis and at least 30 units")
    for value in (horizon_hours, breakout_views, minimum_hit_lift, minimum_lead_hours):
        if not _number(value):
            raise ValueError("Thresholds must be positive")
    return _seal(
        dict(
            hypothesis=hypothesis,
            at=_iso(_time(at)),
            sample=sample,
            horizon_hours=horizon_hours,
            breakout_views=breakout_views,
            definition="First cumulative new-view threshold crossing after issue",
            minimum_hit_lift=minimum_hit_lift,
            minimum_lead_hours=minimum_lead_hours,
            uncertainty="Paired 95% bootstrap percentile intervals, 1000 draws, seed 23",
            stopping="Once at registered sample after all horizons mature. No early wins.",
        )
    )


def freeze(report, plan, unit):
    start = _time(report["as_of"])
    if _time(_checked(plan)["at"]) > start or not unit or report["limit"] != 10:
        raise ValueError(
            "Register before issuing a top-ten forecast with a distinct unit ID"
        )
    selected = [i["id"] for i in report["items"]]
    if not selected:
        raise ValueError("No eligible opportunities")
    return _seal(
        dict(
            plan=plan.copy(),
            unit=unit,
            issued_at=_iso(start),
            ends_at=_iso(start + timedelta(hours=plan["horizon_hours"])),
            pool=report["pool"].copy(),
            predicted=selected,
            popularity=report["popularity"].copy(),
            method=report["method"],
            momentum_weight=report["momentum_weight"],
            filters=report["filters"].copy(),
            window=report["window"],
            simulated=report.get("simulated", False),
        )
    )


def _interval(values, statistic=mean):
    rng = Random(23)
    draws = sorted(statistic(rng.choices(values, k=len(values))) for _ in range(1000))
    return [draws[24], draws[974]]


def evaluate_forecasts(records, as_of):
    """Use complete independently measured first-crossing times, not guessed zeros."""
    result = dict(status="inconclusive", sample=len(records), misses=[])
    if not records:
        return result
    plan = _checked(records[0]["forecast"]["plan"])
    method = records[0]["forecast"]["method"]
    units, paired = set(), []
    for record in records:
        f = _checked(record["forecast"])
        if (
            f["unit"] in units
            or f["plan"] != plan
            or f.get("simulated")
            or f["method"] != method
        ):
            raise ValueError("Need unique, non-demo units from one preregistration")
        units.add(f["unit"])
        start, end = _time(f["issued_at"]), _time(f["ends_at"])
        if (
            not end
            <= _time(record["observed_through"])
            <= _time(record["received_at"])
            <= _time(as_of)
        ):
            return dict(result, reason="Horizon or reporting window incomplete")
        crossings = record["crossings"]
        if set(crossings) != set(f["pool"]):
            return dict(result, reason="Incomplete eligible-pool coverage")
        leads = {}
        for key, time in crossings.items():
            if time is not None:
                event = _time(time)
                if not start < event <= end:
                    raise ValueError("Breakout must be within the forecast horizon")
                leads[key] = (event - start).total_seconds() / 3600
        for key in f["pool"]:
            if (key in leads) != (key in f["predicted"]):
                result["misses"].append(
                    dict(
                        unit=f["unit"],
                        id=key,
                        reason="Breakout ranked below ten"
                        if key in leads
                        else "No threshold crossing by deadline",
                        popular=key in f["popularity"],
                    )
                )
        pair = []
        for arm in ("predicted", "popularity"):
            times = [leads[k] for k in f[arm] if k in leads]
            pair.append((len(times) / len(f[arm]), times))
        paired.append(pair)
    for i, arm in enumerate(("predicted", "popularity")):
        times = [t for pair in paired for t in pair[i][1]]
        result[arm] = dict(
            hit_rate=mean(pair[i][0] for pair in paired),
            median_lead_hours=median(times) if times else None,
        )
    if len(paired) != plan["sample"] or not all(
        all(a[1] for a in pair) for pair in paired
    ):
        return dict(result, reason="Fixed sample incomplete or lead time unavailable")
    hit = _interval([p[0] - b[0] for p, b in paired])
    lead = _interval(
        paired,
        lambda sample: (
            median(t for p, _ in sample for t in p[1])
            - median(t for _, b in sample for t in b[1])
        ),
    )
    if hit[0] >= plan["minimum_hit_lift"] and lead[0] >= plan["minimum_lead_hours"]:
        result["status"] = "improved"
    elif hit[1] < 0 or lead[1] < 0:
        result["status"] = "regression"
    return dict(result, hit_lift_interval=hit, lead_hours_interval=lead)


def review_weight(history, records, as_of, *, actor, reviewers):
    """Local trial log. Caller supplies a trusted identity and persists returned entries."""
    if not actor or actor not in reviewers:
        raise PermissionError("An authorized reviewer is required")
    result = evaluate_forecasts(records, as_of)
    current = _checked(history[-1])["after"] if history else 50
    proposal = records[0]["forecast"]["momentum_weight"] if records else current
    after = current
    if result["status"] == "regression" and proposal == current:
        after = 50
    elif result["status"] == "improved":
        if abs(current - proposal) > 5 or not 45 <= proposal <= 55:
            raise ValueError("Exceeds approval bounds")
        after = proposal
    history.append(
        _seal(
            dict(
                at=_iso(_time(as_of)),
                reviewer=actor,
                before=current,
                after=after,
                result=result["status"],
                experiment=_digest(records),
                previous=history[-1]["checksum"] if history else None,
            )
        )
    )
    return after


METRICS = (
    "retention",
    "completion",
    "returning_viewers",
    "net_followers",
    "distribution",
    "delay_seconds",
    "cost_cents",
)


def evaluate_creators(pairs, plan, as_of):
    """Compare matched equal-age snapshots. These descriptive outcomes do not authorize promotion."""
    _checked(plan)
    units = set()
    result = {"status": "inconclusive", "sample": len(pairs), "days": {}}
    if not pairs:
        return result
    values = {str(age): defaultdict(list) for age in (7, 28)}
    for pair in pairs:
        if pair["unit"] in units or pair["hypothesis"] != plan["hypothesis"]:
            raise ValueError("Require one hypothesis and unique matched units")
        units.add(pair["unit"])
        experiment, human = pair["experiment"], pair["human"]
        if any(experiment[k] != human[k] for k in DIMENSIONS):
            raise ValueError("Unmatched audiences")
        for age, metrics in values.items():
            for arm in (experiment, human):
                published = _time(arm["published_at"])
                if published < _time(plan["at"]):
                    raise ValueError("Late registration")
                expected = published + timedelta(days=int(age))
                snapshot = arm.get(age)
                if not snapshot or expected > _time(as_of):
                    return dict(result, reason="Waiting for both ages")
                if _time(snapshot["measured_at"]) != expected:
                    raise ValueError("Unequal measurement ages")
                for key in METRICS:
                    if key == "net_followers":
                        if type(snapshot[key]) is not int:
                            raise ValueError("Net followers must be a signed integer")
                    else:
                        _number(
                            snapshot[key],
                            1 if key in ("retention", "completion") else float("inf"),
                        )
            for key in METRICS:
                metrics[key].append(experiment[age][key] - human[age][key])
    for age, metrics in values.items():
        result["days"][age] = {
            k: {"mean_delta": mean(d), "interval": _interval(d)}
            for k, d in metrics.items()
        }
    if len(pairs) == plan["sample"]:
        result["status"] = "descriptive"
    return result
